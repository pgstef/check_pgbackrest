"""Examples shown in the pages: what check_pgbackrest prints for a repository.

Nothing is written by hand: each example is the plugin itself, run against a repository played by the fake pgbackrest
command of the unit tests (see tests/unit/scenario.py). They are run on each build of the site (see conf.py), which
fails when one of them does not end with the status it is expected to: a change to the plugin which changes an
example is seen there.

    docs/examples.py             print every example
"""

import datetime
import hashlib
import os
import re
import shlex
import subprocess
import sys
import tempfile

DOCS_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(DOCS_DIR)

sys.path.insert(0, os.path.join(PROJECT_DIR, "tests"))

from unit.base import FAKE_PGBACKREST, PLUGIN, plugin_command  # noqa: E402
from unit.scenario import Scenario  # noqa: E402

STATUS = {0: "OK", 1: "WARNING", 2: "CRITICAL", 3: "UNKNOWN"}

MINUTE, HOUR, DAY = 60, 3600, 86400
MB, GB = 1024**2, 1024**3


def reference_day(today=None):
    """The day it is in the examples: the first Thursday of the month, the latest one which is not after today.

    The dates of the examples then stay close to the day the site is built, and only change once a month. It is
    always a Thursday because the pages name days of the week: the full backup of Sunday, last Monday.
    """
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    first = today.replace(day=1)

    while True:
        # Monday is 0 and Thursday is 3
        thursday = first + datetime.timedelta(days=(3 - first.weekday()) % 7)

        if thursday <= today:
            return thursday

        # The first day of the previous month
        first = (first - datetime.timedelta(days=1)).replace(day=1)


# The repository of the examples. It is Thursday (see reference_day), 12:00 UTC. A backup is taken every night at
# 01:00, full on Sunday and differential the other days, since the Sunday 11 days before. A WAL segment is archived
# every 30 minutes, the latest one 4 minutes ago.
TODAY = reference_day()
NOW = int(datetime.datetime.combine(TODAY, datetime.time(12), datetime.timezone.utc).timestamp())
NIGHTS = range(11, -1, -1)
FULL_NIGHTS = (11, 4)
BACKUP_HOUR = 11 * HOUR
WAL_INTERVAL = 30 * MINUTE
LATEST_ARCHIVE_AGE = 4 * MINUTE
FIRST_SEGMENT = 10000
LAST_SEGMENT = FIRST_SEGMENT + (NIGHTS[0] * DAY + BACKUP_HOUR - LATEST_ARCHIVE_AGE) // WAL_INTERVAL


def archive_age(segment):
    """Seconds since a WAL segment was archived."""
    return (LAST_SEGMENT - segment) * WAL_INTERVAL + LATEST_ARCHIVE_AGE


def segment_at(age):
    """The WAL segment PostgreSQL was writing `age` seconds ago."""
    return LAST_SEGMENT - (age - LATEST_ARCHIVE_AGE) // WAL_INTERVAL


def add_backup(scenario, backup_type, start_age, repo=1, switch=None):
    """Add a backup which started `start_age` seconds ago, with the sizes of a database of about 40GB."""
    duration = 40 * MINUTE if backup_type == "full" else 6 * MINUTE
    start, stop = segment_at(start_age), segment_at(start_age - duration)
    timeline = 2 if switch and start >= switch else 1
    label = scenario.add_backup(
        backup_type, start, stop, timeline=timeline, age=start_age - duration, duration=duration, repo=repo
    )

    # A size which is not the same for every backup, but is the same on every build of the month
    variation = int(hashlib.sha1(label.encode()).hexdigest()[:4], 16)
    database = 42 * GB + start * MB
    copied = database if backup_type == "full" else 1 * GB + variation * 16384
    scenario.backups[-1]["info"] = {
        "delta": copied,
        "repository": {"delta": copied // 4, "size": database // 4},
        "size": database,
    }

    return label


def new_scenario(**options):
    """A scenario where it is the time of the examples, and not the one of the unit tests."""
    scenario = Scenario(**options)
    scenario.now = NOW

    return scenario


def dates():
    """The dates the pages give for the examples, as text: today, and the day of the oldest backup."""
    first_backup = TODAY - datetime.timedelta(days=NIGHTS[0])

    return {
        "examples_today": TODAY.strftime("%A %Y-%m-%d"),
        "examples_first_backup": first_backup.strftime("%A %Y-%m-%d"),
    }


def repository(nights=NIGHTS, skip=(), last=LAST_SEGMENT, older=0, switch=None, repos=(1,), **options):
    """The repository of the examples, which the parameters change.

    nights    the nights with a backup, as a number of days before today
    skip      WAL segments which are not archived
    last      latest WAL segment archived
    older     number of WAL segments archived before the oldest backup
    switch    WAL segment where timeline 1 ended and timeline 2 started
    repos     keys of the repositories: the second one only gets the full backups, two hours later
    options   see Scenario: stanza, pgBackRest and PostgreSQL versions, size of a WAL segment
    """
    scenario = new_scenario(repos=repos, **options)

    for segment in range(FIRST_SEGMENT - older, last + 1):
        if segment in skip:
            continue

        timeline = 2 if switch and segment >= switch else 1

        for repo in repos:
            scenario.add_archives(timeline, segment, segment, repo=repo, age=archive_age(segment), compress="zst")

    if switch:
        for repo in repos:
            scenario.add_history(timeline=2, switches=[(1, switch)], repo=repo)

    for night in nights:
        backup_type = "full" if night in FULL_NIGHTS else "diff"
        add_backup(scenario, backup_type, night * DAY + BACKUP_HOUR, switch=switch)

        if backup_type == "full" and 2 in repos:
            add_backup(scenario, "full", night * DAY + BACKUP_HOUR - 2 * HOUR, repo=2, switch=switch)

    # A compressed WAL segment takes a few megabytes
    for files in scenario.files.values():
        for path, details in files.items():
            if re.search(r"/[0-9A-F]{24}-[0-9a-f]{40}", path):
                details["size"] = 2 * MB + int(path[-12:-4], 16) % (3 * MB)

    return scenario


class Example:
    """A run of the plugin: its name, the repository, the arguments and the status it ends with.

    `debug` keeps the debug messages matching this regular expression, which are shown before the result.
    """

    def __init__(self, name, scenario, *arguments, status, debug=None, stanza=True):
        self.name = name
        self.scenario = scenario
        self.arguments = list(arguments)
        self.status = status
        self.debug = debug

        if stanza:
            self.arguments.insert(0, f"--stanza={scenario.stanza}")

    def run(self):
        """Run the plugin and return the example as text: the command, then what it printed."""
        with tempfile.TemporaryDirectory() as directory:
            scenario_file = os.path.join(directory, "scenario.json")
            self.scenario.write(scenario_file)

            process = subprocess.run(
                plugin_command(f"--command={FAKE_PGBACKREST}", *self.arguments),
                capture_output=True,
                text=True,
                timeout=60,
                env={
                    **os.environ,
                    "FAKE_PGBACKREST_SCENARIO": scenario_file,
                    "CPGBR_FIXED_TIME": str(self.scenario.now),
                    "TZ": "UTC",
                    # The keys of the JSON output are then in the same order on every build
                    "PERL_HASH_SEED": "0",
                },
            )

        status = STATUS.get(process.returncode, process.returncode)
        messages = process.stderr.splitlines()

        if status != self.status or (messages and self.debug is None):
            raise RuntimeError(
                f"example {self.name}: {status} instead of {self.status}\n{process.stdout}\n{process.stderr}"
            )

        lines = ["$ check_pgbackrest " + " ".join(shlex.quote(argument) for argument in self.arguments)]
        lines += [line for line in messages if re.search(self.debug, line)]
        lines.append(process.stdout.rstrip("\n"))

        return "\n".join(lines) + "\n"


def plugin_version():
    with open(PLUGIN) as file:
        return re.search(r"^our \$VERSION = '(.+)';$", file.read(), re.MULTILINE).group(1)


def retention_examples():
    fine = repository()
    yield Example("retention", fine, "--service=retention", status="OK")
    yield Example(
        "retention-thresholds",
        fine,
        "--service=retention",
        "--retention-full=2",
        "--retention-age=24h",
        "--retention-age-to-full=7d",
        "--output=human",
        status="OK",
    )

    # The backup of last night failed
    yield Example(
        "retention-age",
        repository(nights=NIGHTS[:-1]),
        "--service=retention",
        "--retention-age=24h",
        "--output=human",
        status="CRITICAL",
    )
    yield Example(
        "retention-several",
        fine,
        "--service=retention",
        "--retention-full=3",
        "--retention-age-to-oldest=14d",
        status="CRITICAL",
    )

    # The directory of the latest full backup was removed from the repository
    missing = repository()
    del missing.files["1"][f"backup/{missing.stanza}/{missing.fulls(1)[-1]['label']}/backup.manifest"]
    yield Example("retention-missing", missing, "--service=retention", status="CRITICAL")

    upgraded = repository(pg_version="18")
    upgraded.upgrade("19")
    yield Example("retention-upgrade", upgraded, "--service=retention", status="CRITICAL")

    running = repository()
    running.backup_lock = {"held": True, "size": 45 * GB, "size-cplt": 19 * GB}
    yield Example("retention-progress", running, "--service=retention", "--retention-age=24h", status="OK")

    # A full backup of the week before, which expired but whose directory is still there
    orphan = repository()
    orphan.add_backup_directory("full", 18 * DAY + BACKUP_HOUR - 40 * MINUTE)
    yield Example("retention-orphans", orphan, "--service=retention", "--orphans", status="WARNING")

    two = repository(repos=(1, 2))
    yield Example("retention-repos", two, "--service=retention", "--output=human", status="OK")
    yield Example(
        "retention-repo2",
        two,
        "--service=retention",
        "--repo=2",
        "--retention-full=2",
        "--retention-age-to-full=7d",
        "--output=human",
        status="OK",
    )


def archives_examples():
    fine = repository()
    yield Example("archives", fine, "--service=archives", status="OK")
    yield Example("archives-human", fine, "--service=archives", "--output=human", status="OK")

    # A WAL segment of this morning is not in the repository: it comes after the latest backup
    after = repository(skip=[segment_at(6 * HOUR)])
    yield Example("archives-missing", after, "--service=archives", "--output=human", status="CRITICAL")

    # Three WAL segments of last Monday are not in the repository: backups were taken since
    before = repository(skip=range(segment_at(3 * DAY), segment_at(3 * DAY) + 3))
    yield Example("archives-missing-before", before, "--service=archives", status="WARNING")
    yield Example("archives-debug", before, "--service=archives", "--debug", status="WARNING", debug="missing")

    # Nothing was archived for three hours
    stopped = repository(last=segment_at(3 * HOUR))
    yield Example("archives-age", stopped, "--service=archives", "--latest-archive-age-alert=1h", status="CRITICAL")

    yield Example(
        "archives-ignore", fine, "--service=archives", "--ignore-archived-before=2d", "--output=human", status="OK"
    )

    # What was archived since the latest backup started, last night
    yield Example(
        "archives-recent",
        fine,
        "--service=archives",
        "--from-latest-backup",
        "--latest-archive-age-alert=1h",
        status="OK",
    )
    yield Example(
        "archives-from-latest", fine, "--service=archives", "--from-latest-backup", "--output=human", status="OK"
    )
    # The WAL segments of last Monday, before the latest backup, are left to the check of every backup
    yield Example("archives-recent-before", before, "--service=archives", "--from-latest-backup", status="OK")
    yield Example(
        "archives-recent-debug",
        fine,
        "--service=archives",
        "--from-latest-backup",
        "--debug",
        status="OK",
        debug="not listed",
    )

    older = repository(older=96)
    yield Example("archives-older", older, "--service=archives", status="OK")
    yield Example("archives-extended", older, "--service=archives", "--extended-check", status="WARNING")
    yield Example("archives-orphans", older, "--service=archives", "--orphans", status="WARNING")

    # The standby was promoted on Monday morning
    promoted = repository(switch=segment_at(3 * DAY + 2 * HOUR))
    yield Example("archives-timeline", promoted, "--service=archives", "--output=human", status="OK")
    yield Example(
        "archives-boundaries",
        promoted,
        "--service=archives",
        "--debug",
        "--list-boundaries",
        status="OK",
        debug="boundary list|reached",
    )

    # A copy restored on Tuesday archived a few WAL segments to the same repository
    fork = segment_at(2 * DAY + 3 * HOUR)
    forked = repository()
    forked.add_archives(2, fork, fork + 5, age=2 * DAY)
    forked.add_history(timeline=2, switches=[(1, fork)])
    yield Example("archives-forked", forked, "--service=archives", status="CRITICAL")

    large = repository(segment_size_mb=64)
    yield Example("archives-segsize-default", large, "--service=archives", status="WARNING")
    yield Example("archives-segsize", large, "--service=archives", "--wal-segsize=64MB", status="OK")

    yield Example("archives-limit", fine, "--service=archives", "--max-archives-check-number=500", status="UNKNOWN")

    # A stanza which was just created
    yield Example("archives-none", new_scenario(), "--service=archives", status="UNKNOWN")


def version_examples():
    fine = repository()
    version = plugin_version()
    yield Example(
        "version-pgbackrest",
        fine,
        "--service=pgbackrest_version",
        f"--target-version={fine.version}",
        status="OK",
        stanza=False,
    )
    yield Example(
        "version-pgbackrest-other",
        fine,
        "--service=pgbackrest_version",
        "--target-version=2.61.0",
        status="CRITICAL",
        stanza=False,
    )
    yield Example(
        "version-plugin", fine, "--service=check_pgb_version", f"--target-version={version}", status="OK", stanza=False
    )
    yield Example("version-unsupported", repository(version="2.54.0"), "--service=retention", status="UNKNOWN")


def output_examples():
    fine = repository()

    for output in ("nagios", "nagios_strict", "human", "json", "prtg"):
        yield Example(f"output-{output}", fine, "--service=retention", f"--output={output}", status="OK")

    # What pgBackRest answers to root
    root = repository()
    root.raw["info"] = (
        "ERROR: [031]: the 'info' command must not be run as the root user\n"
        "       HINT: running as root can create files that the regular user cannot access, causing later commands"
        " to fail.\n"
        "       HINT: set the 'allow-root' option to allow running this command as root.",
        31,
    )
    yield Example("output-unknown", root, "--service=retention", status="UNKNOWN")


def examples():
    yield from retention_examples()
    yield from archives_examples()
    yield from version_examples()
    yield from output_examples()


def generate(directory):
    """Run every example and write each of them in a file of the directory, named after it."""
    os.makedirs(directory, exist_ok=True)
    written = set()

    for example in examples():
        written.add(f"{example.name}.txt")

        with open(os.path.join(directory, f"{example.name}.txt"), "w") as file:
            file.write(example.run())

    # An example which was removed or renamed must not be left for a page to include
    for name in set(os.listdir(directory)) - written:
        os.remove(os.path.join(directory, name))


if __name__ == "__main__":
    for example in examples():
        print(f"--- {example.name}\n{example.run()}")
