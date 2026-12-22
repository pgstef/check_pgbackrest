"""The exact text check_pgbackrest prints, for every message it has.

Monitoring rules and dashboards match on these lines: a change in their wording must show up here. The clock of the
plugin is fixed (see FixedTime.pm), so the whole output can be compared, performance data included. Nothing is
expected on stderr unless the test says so.

In the common scenario, 11 WAL segments were archived 2 minutes ago, and there is a full backup taken 3 hours ago,
a differential one 2 hours ago and an incremental one 1 hour ago.
"""

import json
import os
import signal
import stat
import subprocess
import tempfile
import time
from xml.etree import ElementTree

from harness.config import PROJECT_DIR
from unit.base import PLUGIN, PluginTestCase, plugin_command
from unit.scenario import Scenario

# "check_pgbackrest version 2.5dev, Perl 5.38.2": both versions are part of some messages
PLUGIN_VERSION, PERL_VERSION = (
    subprocess.run(["perl", PLUGIN, "--version"], capture_output=True, text=True)
    .stdout.strip()
    .replace("check_pgbackrest version ", "")
    .split(", Perl ")
)

FULL = "20260101-090000F"
INCR = "20260101-090000F_20260101-110000I"
# Performance data of the retention service for the common scenario
# Duration and sizes of the latest backup, as the scenarios create every backup
LATEST = "latest_bck_duration=10s latest_bck_db_size=4096B latest_bck_size=1024B latest_bck_repo_size=512B"
RETENTION = (
    f"full=1 diff=1 incr=1 latest_bck={INCR} latest_bck_type=incr latest_bck_age=3600s {LATEST}"
    f" oldest_bck={FULL} oldest_bck_age=10800s backups_repo_size=1536B"
)
RETENTION_WITH_FULL = RETENTION.replace(
    f" oldest_bck={FULL}", f" latest_full={FULL} latest_full_age=10800s oldest_bck={FULL}"
)
# Same for a scenario with a single full backup taken 1 hour ago
SINGLE = "20260101-110000F"
RETENTION_SINGLE = (
    f"full=1 diff=0 incr=0 latest_bck={SINGLE} latest_bck_type=full latest_bck_age=3600s {LATEST}"
    f" oldest_bck={SINGLE} oldest_bck_age=3600s backups_repo_size=512B"
)


def common():
    scenario = Scenario()
    scenario.add_archives(timeline=1, first=10, last=20, age=120)
    scenario.add_backup("full", start=10, stop=10, age=10800)
    scenario.add_backup("diff", start=13, stop=13, age=7200)
    scenario.add_backup("incr", start=16, stop=16, age=3600)
    return scenario


def single(skip=(), **backup):
    """One full backup taken 1 hour ago, and the same archives, without the segments listed in `skip`."""
    scenario = Scenario()
    scenario.add_archives(timeline=1, first=10, last=20, age=120, skip=skip)
    scenario.add_backup("full", start=10, stop=10, age=3600, **backup)
    return scenario


class MessageTestCase(PluginTestCase):
    maxDiff = None

    def assertOutput(self, result, status, stdout):
        """The plugin printed exactly this, nothing on stderr, and exited with this status."""
        self.assertEqual((result.status, result.stdout, result.stderr), (status, stdout, ""))

        # A line expected in the prtg format is also one PRTG can read
        if stdout.startswith("<prtg>"):
            self.assertIsNotNone(result.prtg)

    def assertFatal(self, result, rc, message, usage=True):
        """The plugin printed nothing, wrote this message first on stderr, and exited with this code."""
        self.assertEqual((result.rc, result.stdout), (rc, ""), result)
        self.assertEqual(result.stderr[: len(message)], message, result)
        # Wrong options are answered with the message followed by the usage
        self.assertEqual("Usage:" in result.stderr, usage, result)

        if not usage:
            self.assertEqual(result.stderr, message)


class RetentionMessagesTest(MessageTestCase):
    def retention(self, scenario, *arguments):
        return self.check(scenario, "--service=retention", *arguments)

    def test_ok(self):
        result = self.retention(common(), "--retention-full=1", "--retention-diff=1", "--retention-incr=1")
        self.assertOutput(result, "OK", f"BACKUPS_RETENTION OK - backups policy checks ok | {RETENTION}")

    def test_ok_with_latest_full(self):
        """--retention-age-to-full adds the latest full backup to the performance data."""
        result = self.retention(
            common(), "--retention-age=2h", "--retention-age-to-full=4h", "--retention-age-to-oldest=2h"
        )
        self.assertOutput(result, "OK", f"BACKUPS_RETENTION OK - backups policy checks ok | {RETENTION_WITH_FULL}")

    def test_not_enough_backups(self):
        result = self.retention(common(), "--retention-full=2", "--retention-diff=2", "--retention-incr=2")
        self.assertOutput(
            result,
            "CRITICAL",
            "BACKUPS_RETENTION CRITICAL - not enough full backups: 2 required (--retention-full),"
            " not enough differential backups: 2 required (--retention-diff),"
            " not enough incremental backups: 2 required (--retention-incr)"
            f" | {RETENTION}",
        )

    def test_backups_too_old(self):
        result = self.retention(common(), "--retention-age=30m")
        self.assertOutput(
            result, "CRITICAL", f"BACKUPS_RETENTION CRITICAL - backups are too old (--retention-age) | {RETENTION}"
        )

    def test_full_backups_too_old(self):
        result = self.retention(common(), "--retention-age-to-full=2h")
        self.assertOutput(
            result,
            "CRITICAL",
            f"BACKUPS_RETENTION CRITICAL - full backups are too old (--retention-age-to-full) | {RETENTION_WITH_FULL}",
        )

    def test_backups_too_young(self):
        result = self.retention(common(), "--retention-age-to-oldest=1d")
        self.assertOutput(
            result,
            "CRITICAL",
            f"BACKUPS_RETENTION CRITICAL - backups are too young (--retention-age-to-oldest) | {RETENTION}",
        )

    def test_backup_directory_missing(self):
        result = self.retention(single(in_repo=False), "--retention-full=1")
        self.assertOutput(
            result,
            "CRITICAL",
            f"BACKUPS_RETENTION CRITICAL - {SINGLE} directory missing in repo1 | {RETENTION_SINGLE}",
        )

    def test_orphaned_backup(self):
        """With --orphans, the directory of a backup taken a day ago is still in the repository."""
        scenario = single()
        scenario.add_backup_directory("full", age=86400)

        self.assertOutput(
            self.retention(scenario, "--orphans"),
            "WARNING",
            "BACKUPS_RETENTION WARNING - repo1: backup 20251231-120000F is not known to pgBackRest"
            f" | {RETENTION_SINGLE}",
        )

    def test_backup_with_errors(self):
        result = self.retention(single(error=True), "--retention-full=1")
        self.assertOutput(
            result,
            "CRITICAL",
            f"BACKUPS_RETENTION CRITICAL - error(s) detected during backup {SINGLE} (repo1) | {RETENTION_SINGLE}",
        )

    def test_no_backup_for_the_current_database(self):
        """After a stanza upgrade, until the next backup."""
        scenario = single()
        scenario.upgrade("20")

        self.assertOutput(
            self.retention(scenario, "--retention-full=1"),
            "CRITICAL",
            f"BACKUPS_RETENTION CRITICAL - repo1: no backup for the current database | {RETENTION_SINGLE}",
        )

    def test_repository_in_error(self):
        """The message of pgBackRest for the repository is passed on, in both services."""
        scenario = Scenario(repos=(1, 2))
        scenario.add_archives(timeline=1, first=10, last=20)
        scenario.add_backup("full", start=10, stop=10)
        scenario.status = (4, "different across repos")
        scenario.repo_status[2] = (2, "no valid backups")

        result = self.retention(scenario, "--retention-full=1")
        self.assertOutput(result, "CRITICAL", "BACKUPS_RETENTION CRITICAL - repo2: no valid backups")
        result = self.check(scenario, "--service=archives")
        self.assertOutput(result, "CRITICAL", "WAL_ARCHIVES CRITICAL - repo2: no valid backups")

    def test_size_format(self):
        """How a size is written for people (human and json outputs). The performance data stays in bytes.

        The largest unit which keeps the number above 1 is used, the factor between units being 1024, with one
        decimal unless it is zero.
        """
        for size, text in (
            (0, "0B"),
            (1, "1B"),
            (1023, "1023B"),
            (1024, "1KB"),
            (1536, "1.5KB"),
            (1075, "1KB"),
            (1076, "1.1KB"),
            (1048575, "1MB"),
            (1048576, "1MB"),
            (23907533, "22.8MB"),
            (1024**3, "1GB"),
            (5 * 1024**4 + 1024**3 * 512, "5.5TB"),
            (1024**5, "1PB"),
            (2048 * 1024**5, "2048PB"),
        ):
            with self.subTest(size=size):
                scenario = single()
                scenario.backups[-1]["info"]["size"] = size

                result = self.retention(scenario, "--output=human")
                self.assertEqual((result.status, result.stderr), ("OK", ""))
                self.assertIn(f"Long message   : latest_bck_db_size={text}\n", result.stdout)

                result = self.retention(scenario)
                self.assertEqual((result.status, result.stderr), ("OK", ""))
                self.assertIn(f" latest_bck_db_size={size}B ", result.stdout)

    def test_latest_backup_duration_and_sizes(self):
        """The duration and the three sizes of the latest backup, and the space all the backups use."""
        scenario = common()
        scenario.add_backup("incr", start=18, stop=19, age=600, duration=5400)
        # A backup with block incremental: pgBackRest does not give the size of what is needed to restore it
        scenario.backups[-1]["info"] = {"delta": 3 * 1024**2, "repository": {"delta": 1024**2}, "size": 2 * 1024**3}
        label = scenario.backups[-1]["label"]

        self.assertOutput(
            self.retention(scenario),
            "OK",
            "BACKUPS_RETENTION OK - backups policy checks ok"
            f" | full=1 diff=1 incr=2 latest_bck={label} latest_bck_type=incr latest_bck_age=600s"
            " latest_bck_duration=5400s latest_bck_db_size=2147483648B latest_bck_size=3145728B"
            f" latest_bck_repo_size=1048576B oldest_bck={FULL} oldest_bck_age=10800s backups_repo_size=1050112B",
        )
        self.assertOutput(
            self.retention(scenario, "--output=human"),
            "OK",
            "Service        : BACKUPS_RETENTION\n"
            "Returns        : 0 (OK)\n"
            "Message        : backups policy checks ok\n"
            "Long message   : full=1\n"
            "Long message   : diff=1\n"
            "Long message   : incr=2\n"
            f"Long message   : latest_bck={label}\n"
            "Long message   : latest_bck_type=incr\n"
            "Long message   : latest_bck_age=10m\n"
            "Long message   : latest_bck_duration=1h30m\n"
            "Long message   : latest_bck_db_size=2GB\n"
            "Long message   : latest_bck_size=3MB\n"
            "Long message   : latest_bck_repo_size=1MB\n"
            f"Long message   : oldest_bck={FULL}\n"
            "Long message   : oldest_bck_age=3h\n"
            "Long message   : backups_repo_size=1MB\n",
        )

    def test_backup_in_progress(self):
        """While a backup runs, the message tells it and its progress is in the performance data."""
        scenario = common()
        scenario.backup_lock = {"held": True, "size": 1000, "size-cplt": 429}

        self.assertOutput(
            self.retention(scenario, "--retention-full=1"),
            "OK",
            "BACKUPS_RETENTION OK - backups policy checks ok, backup in progress (42%)"
            f" | {RETENTION} backup_progress=42%",
        )

    def test_backup_in_progress_from_start_to_end(self):
        """The progress is rounded down: 100% is only shown once everything is copied."""
        for done, progress in ((0, 0), (9, 0), (10, 1), (999, 99), (1000, 100)):
            with self.subTest(done=done):
                scenario = common()
                scenario.backup_lock = {"held": True, "size": 1000, "size-cplt": done}

                self.assertOutput(
                    self.retention(scenario),
                    "OK",
                    f"BACKUPS_RETENTION OK - backups policy checks ok, backup in progress ({progress}%)"
                    f" | {RETENTION} backup_progress={progress}%",
                )

    def test_backup_or_expire_in_progress(self):
        """Without sizes, the lock is held by a backup which is starting, or by the expire command."""
        for lock in ({"held": True}, {"held": True, "size": 0, "size-cplt": 0}):
            with self.subTest(lock=lock):
                scenario = common()
                scenario.backup_lock = lock

                self.assertOutput(
                    self.retention(scenario),
                    "OK",
                    f"BACKUPS_RETENTION OK - backups policy checks ok, backup or expire in progress | {RETENTION}",
                )

    def test_backup_in_progress_during_an_alert(self):
        """The message of an alert does not change with the progress, which stays in the performance data."""
        scenario = common()
        scenario.backup_lock = {"held": True, "size": 1000, "size-cplt": 420}

        self.assertOutput(
            self.retention(scenario, "--retention-age=30m"),
            "CRITICAL",
            f"BACKUPS_RETENTION CRITICAL - backups are too old (--retention-age) | {RETENTION} backup_progress=42%",
        )

    def test_first_backup_in_progress(self):
        """The stanza has no backup yet, and the first one is running."""
        scenario = Scenario()
        scenario.status = (2, "no valid backups")
        scenario.repo_status[1] = (2, "no valid backups")
        scenario.backup_lock = {"held": True, "size": 1000, "size-cplt": 420}

        self.assertOutput(
            self.retention(scenario, "--retention-full=1"),
            "CRITICAL",
            "BACKUPS_RETENTION CRITICAL - repo1: no valid backups | backup_progress=42%",
        )

    def test_backup_in_progress_in_every_format(self):
        scenario = common()
        scenario.backup_lock = {"held": True, "size": 1000, "size-cplt": 420}
        message = "backups policy checks ok, backup in progress (42%)"

        self.assertOutput(
            self.retention(scenario, "--output=nagios_strict"),
            "OK",
            f"BACKUPS_RETENTION OK - {message}"
            f" | full=1 diff=1 incr=1 latest_bck_age=3600s {LATEST} oldest_bck_age=10800s backups_repo_size=1536B"
            " backup_progress=42%",
        )

        result = self.retention(scenario, "--output=human")
        self.assertEqual((result.status, result.stderr), ("OK", ""))
        # One line for each part of the message
        self.assertIn(
            "Message        : backups policy checks ok\nMessage        : backup in progress (42%)\n", result.stdout
        )
        self.assertTrue(result.stdout.endswith("Long message   : backup_progress=42%\n"), result)

        result = self.retention(scenario, "--output=json")
        self.assertEqual((result.status, result.stderr), ("OK", ""))
        document = json.loads(result.stdout)[0]
        self.assertEqual(document["message"], message)
        self.assertEqual(document["long_message"]["backup_progress"], "42%")

        result = self.retention(scenario, "--output=prtg")
        self.assertEqual((result.status, result.stderr), ("OK", ""))
        self.assertIn(
            "<result><channel>backup_progress</channel><value>42</value><Unit>Percent</Unit></result>"
            f"<text>BACKUPS_RETENTION OK - {message} - ",
            result.stdout,
        )


class ArchivesMessagesTest(MessageTestCase):
    def archives(self, scenario, *arguments):
        return self.check(scenario, "--service=archives", *arguments)

    def test_ok(self):
        self.assertOutput(
            self.archives(common()),
            "OK",
            "WAL_ARCHIVES OK - 11 unique WAL archived, latest archived since 2m"
            " | latest_archive_age=120s num_unique_archives=11 archives_size=11264B",
        )

    def test_latest_archive_too_old(self):
        self.assertOutput(
            self.archives(common(), "--latest-archive-age-alert=1m"),
            "CRITICAL",
            "WAL_ARCHIVES CRITICAL - latest_archive_age (2m) exceeded"
            " | latest_archive_age=120s num_unique_archives=11 archives_size=11264B",
        )

    def test_interval_format(self):
        """How the age of the latest archive is written in the message. The performance data stays in seconds.

        The largest units possible are used, and weeks and days are followed by a space when something comes after.
        """
        for age, text in (
            (0, "0s"),
            (59, "59s"),
            (60, "1m"),
            (61, "1m1s"),
            (3600, "1h"),
            (3601, "1h1s"),
            (3660, "1h1m"),
            (86400, "1d"),
            (86401, "1d 1s"),
            (90000, "1d 1h"),
            (604800, "1w"),
            (604801, "1w 1s"),
            (788645, "1w 2d 3h4m5s"),
        ):
            with self.subTest(age=age):
                scenario = Scenario()
                scenario.add_archives(timeline=1, first=10, last=20, age=age)
                scenario.add_backup("full", start=10, stop=10, age=3600)

                self.assertOutput(
                    self.archives(scenario),
                    "OK",
                    f"WAL_ARCHIVES OK - 11 unique WAL archived, latest archived since {text}"
                    f" | latest_archive_age={age}s num_unique_archives=11 archives_size=11264B",
                )

    def test_missing_segments(self):
        self.assertOutput(
            self.archives(single(skip=[18, 19])),
            "CRITICAL",
            "WAL_ARCHIVES CRITICAL - wrong sequence, 2 missing file(s)"
            " (000000010000000000000012 / 000000010000000000000013)"
            " | latest_archive_age=120s num_unique_archives=9 archives_size=9216B num_missing_archives=2"
            " oldest_missing_archive=000000010000000000000012 latest_missing_archive=000000010000000000000013",
        )

    def test_missing_segment_between_backups(self):
        """A WARNING: unlike the CRITICAL one, it has no performance data about the missing segments."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20, age=120, skip=[12])
        scenario.add_backup("full", start=10, stop=10, age=7200)
        scenario.add_backup("full", start=14, stop=14, age=3600)

        self.assertOutput(
            self.archives(scenario),
            "WARNING",
            "WAL_ARCHIVES WARNING - wrong sequence, 1 missing file(s)"
            " (00000001000000000000000C / 00000001000000000000000C)"
            " | latest_archive_age=120s num_unique_archives=10 archives_size=10240B",
        )

    def test_from_latest_backup(self):
        """With --from-latest-backup, the segment missing before the latest backup is not looked for."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20, age=120, skip=[12])
        scenario.add_backup("full", start=10, stop=10, age=7200)
        scenario.add_backup("full", start=14, stop=14, age=3600)

        self.assertOutput(
            self.archives(scenario, "--from-latest-backup"),
            "OK",
            "WAL_ARCHIVES OK - 7 unique WAL archived, latest archived since 2m"
            " | latest_archive_age=120s num_unique_archives=7 archives_size=7168B",
        )

    def test_missing_segments_before_and_after_the_latest_backup(self):
        """CRITICAL for the segment missing after the latest backup, and the one missing before it is counted too."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20, age=120, skip=[12, 18])
        scenario.add_backup("full", start=10, stop=10, age=7200)
        scenario.add_backup("full", start=14, stop=14, age=3600)

        self.assertOutput(
            self.archives(scenario),
            "CRITICAL",
            "WAL_ARCHIVES CRITICAL - wrong sequence, 2 missing file(s)"
            " (00000001000000000000000C / 000000010000000000000012)"
            " | latest_archive_age=120s num_unique_archives=9 archives_size=9216B num_missing_archives=2"
            " oldest_missing_archive=00000001000000000000000C latest_missing_archive=000000010000000000000012",
        )

    def test_no_archive(self):
        scenario = Scenario()
        scenario.add_backup("full", start=10, stop=10)

        self.assertOutput(self.archives(scenario), "UNKNOWN", "WAL_ARCHIVES UNKNOWN - no archived WAL found")

    def test_min_wal_not_found(self):
        """The first segment `pgbackrest info` reports is not in the repository."""
        scenario = single(skip=[11])
        scenario.archive_range[1] = (scenario.wal(1, 11), scenario.wal(1, 20))

        self.assertOutput(
            self.archives(scenario), "CRITICAL", "WAL_ARCHIVES CRITICAL - min WAL not found: 00000001000000000000000B"
        )

    def test_max_wal_not_found(self):
        """The last segment `pgbackrest info` reports is not in the repository."""
        scenario = common()
        scenario.archive_range[1] = (scenario.wal(1, 10), scenario.wal(1, 25))

        self.assertOutput(
            self.archives(scenario), "CRITICAL", "WAL_ARCHIVES CRITICAL - max WAL not found: 000000010000000000000019"
        )

    def test_min_wal_is_not_the_oldest_archive(self):
        """With --extended-check, segments older than the oldest backup are still in the repository."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=5, last=20, age=120)
        scenario.add_backup("full", start=10, stop=10, age=3600)

        self.assertOutput(
            self.archives(scenario, "--extended-check"),
            "WARNING",
            "WAL_ARCHIVES WARNING - min WAL is not the oldest archive"
            " | latest_archive_age=120s num_unique_archives=16 archives_size=16384B",
        )

    def test_orphaned_archives(self):
        """With --orphans, segments older than the oldest backup are still in the repository."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=5, last=20, age=120)
        scenario.add_backup("full", start=10, stop=10, age=3600)

        self.assertOutput(
            self.archives(scenario, "--orphans"),
            "WARNING",
            "WAL_ARCHIVES WARNING - repo1: WAL archives older than the oldest backup"
            " | latest_archive_age=120s num_unique_archives=11 archives_size=11264B",
        )

    def test_max_wal_is_not_the_latest_archive(self):
        """With --extended-check, the repository has segments newer than the last one `pgbackrest info` reports."""
        scenario = common()
        scenario.archive_range[1] = (scenario.wal(1, 10), scenario.wal(1, 18))

        self.assertOutput(
            self.archives(scenario, "--extended-check"),
            "WARNING",
            "WAL_ARCHIVES WARNING - max WAL is not the latest archive"
            " | latest_archive_age=120s num_unique_archives=11 archives_size=11264B",
        )

    def test_boundary_wal_not_determined(self):
        """Archives on two timelines, without the history file telling where the first one ended."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=14, age=120)
        scenario.add_archives(timeline=2, first=14, last=20, age=120)
        scenario.add_backup("full", start=10, stop=10, age=3600)

        self.assertOutput(
            self.archives(scenario), "CRITICAL", "WAL_ARCHIVES CRITICAL - 00000001 boundary WAL not determined"
        )

    def test_diverged_timeline(self):
        """Timeline 3 left timeline 2 at segment 14, and the backup was taken on timeline 2 after that."""
        scenario = Scenario()
        scenario.add_archives(timeline=2, first=10, last=40, age=120)
        scenario.add_archives(timeline=3, first=14, last=16, age=120)
        scenario.add_history(timeline=3, switches=[(1, 5), (2, 14)])
        scenario.add_backup("full", start=20, stop=21, timeline=2, age=3600)

        self.assertOutput(
            self.archives(scenario),
            "CRITICAL",
            "WAL_ARCHIVES CRITICAL - latest backup is on timeline 2, but WAL archives exist on timeline 3"
            " which forked before it (at 00000002000000000000000E)",
        )

    def test_database_mismatch_across_repositories(self):
        scenario = Scenario(repos=(1, 2))
        scenario.add_archives(timeline=1, first=10, last=20, repo=1)
        scenario.add_archives(timeline=1, first=10, last=20, repo=2)
        scenario.add_backup("full", start=10, stop=10)
        scenario.system_id[2] = 7000000000000000002

        self.assertOutput(self.archives(scenario), "CRITICAL", "WAL_ARCHIVES CRITICAL - database mismatch across repos")
        self.assertOutput(
            self.check(scenario, "--service=retention"),
            "CRITICAL",
            "BACKUPS_RETENTION CRITICAL - database mismatch across repos",
        )


class VersionMessagesTest(MessageTestCase):
    def test_pgbackrest_version(self):
        result = self.check(common(), "--service=pgbackrest_version", "--target-version=2.60.1")
        self.assertOutput(result, "OK", f"PGBACKREST_VERSION OK - pgBackRest version 2.60.1, Perl {PERL_VERSION}")

    def test_pgbackrest_version_mismatch(self):
        result = self.check(common(), "--service=pgbackrest_version", "--target-version=2.59.0")
        self.assertOutput(
            result,
            "CRITICAL",
            "PGBACKREST_VERSION CRITICAL - pgBackRest version should be 2.59.0"
            f" | pgBackRest version 2.60.1, Perl {PERL_VERSION}",
        )

    def test_check_pgb_version(self):
        result = self.check(common(), "--service=check_pgb_version", f"--target-version={PLUGIN_VERSION}")
        self.assertOutput(
            result,
            "OK",
            f"CHECK_PGBACKREST_VERSION OK - check_pgbackrest version {PLUGIN_VERSION}, Perl {PERL_VERSION}",
        )

    def test_check_pgb_version_without_stanza(self):
        """The services about versions do not need a stanza."""
        result = self.check(
            common(), "--service=check_pgb_version", f"--target-version={PLUGIN_VERSION}", stanza=False
        )
        self.assertOutput(
            result,
            "OK",
            f"CHECK_PGBACKREST_VERSION OK - check_pgbackrest version {PLUGIN_VERSION}, Perl {PERL_VERSION}",
        )

    def test_check_pgb_version_mismatch(self):
        result = self.check(common(), "--service=check_pgb_version", "--target-version=0.1")
        self.assertOutput(
            result,
            "CRITICAL",
            "CHECK_PGBACKREST_VERSION CRITICAL - check_pgbackrest version should be 0.1"
            f" | check_pgbackrest version {PLUGIN_VERSION}, Perl {PERL_VERSION}",
        )

    def test_version_option(self):
        result = self.check(common(), "--version", stanza=False)
        self.assertOutput(result, "OK", f"check_pgbackrest version {PLUGIN_VERSION}, Perl {PERL_VERSION}\n")

    def test_list_option(self):
        result = self.check(common(), "--list", stanza=False)
        self.assertOutput(
            result,
            "OK",
            "List of available services:\n\n"
            "\tarchives         \tCheck WAL archives.\n"
            "\tcheck_pgb_version\tCheck the version of this check_pgbackrest script.\n"
            "\tpgbackrest_version\tCheck the version of pgBackRest.\n"
            "\tretention        \tCheck the retention policy.\n",
        )

    def test_help_option(self):
        """--help prints the documentation, which is also the README file, without the help of perldoc."""
        with open(os.path.join(PROJECT_DIR, "README")) as readme:
            documentation = readme.read()

        for option in ("--help", "-?"):
            with self.subTest(option=option):
                result = self.check(common(), option, stanza=False)
                self.assertEqual((result.rc, result.stdout, result.stderr), (1, documentation, ""))


class FatalMessagesTest(MessageTestCase):
    """Errors which stop the plugin before it can give a status: a message on stderr and its own exit codes."""

    def test_unknown_option(self):
        result = self.check(common(), "--service=retention", "--nope")
        self.assertFatal(result, 127, "Unknown option: nope\n")

    def test_number_expected(self):
        """Options taking a number refuse anything else."""
        for service, option in (
            ("archives", "max-archives-check-number"),
            ("retention", "retention-full"),
            ("retention", "retention-diff"),
            ("retention", "retention-incr"),
        ):
            with self.subTest(option=option):
                result = self.check(common(), f"--service={service}", f"--{option}=abc")
                self.assertFatal(result, 127, f'Value "abc" invalid for option {option} (number expected)\n')

    def test_service_is_required(self):
        """Without a service, the usage is printed on stdout and the exit code is 1."""
        result = self.check(common())

        self.assertEqual(
            (result.rc, result.stdout, result.stderr),
            (
                1,
                "Usage:\n"
                "      check_pgbackrest [-s|--service SERVICE] [-S|--stanza NAME]\n"
                "      check_pgbackrest [-l|--list]\n"
                "      check_pgbackrest [--help]\n\n",
                "",
            ),
        )

    def test_unknown_service(self):
        result = self.check(common(), "--service=nope")
        self.assertFatal(
            result, 127, "FATAL: service nope does not exist.\n    Use --list to show the available services.\n"
        )

    def test_stanza_is_required(self):
        result = self.check(common(), "--service=retention", stanza=False)
        self.assertFatal(
            result, 127, "FATAL: you must specify a stanza name.\n    See -S or --stanza command line option.\n"
        )

    def test_option_of_another_service(self):
        result = self.check(common(), "--service=archives", "--retention-full=1")
        self.assertFatal(result, 127, 'FATAL: "retention-full" is only allowed with "retention" service.\n')

        result = self.check(common(), "--service=retention", "--latest-archive-age-alert=1h")
        self.assertFatal(result, 127, 'FATAL: "latest-archive-age-alert" is only allowed with "archives" service.\n')

        result = self.check(common(), "--service=archives", "--list-boundaries")
        self.assertFatal(
            result, 127, 'FATAL: "list-boundaries" is only allowed with "archives" service and "debug" option.\n'
        )

        result = self.check(common(), "--service=retention", "--debug", "--list-archives")
        self.assertFatal(
            result, 127, 'FATAL: "list-archives" is only allowed with "archives" service and "debug" option.\n'
        )

        result = self.check(common(), "--service=retention", "--target-version=1")
        self.assertFatal(
            result,
            127,
            'FATAL: "target-version" is only allowed with "check_pgb_version" and "pgbackrest_version" service.\n',
        )

        result = self.check(common(), "--service=pgbackrest_version", "--target-version=2.60.1", "--orphans")
        self.assertFatal(result, 127, 'FATAL: "orphans" is only allowed with "retention" and "archives" services.\n')

        result = self.check(common(), "--service=retention", "--from-latest-backup")
        self.assertFatal(result, 127, 'FATAL: "from-latest-backup" is only allowed with "archives" service.\n')

    def test_options_which_do_not_go_together(self):
        """--from-latest-backup sets what is checked: the other options which do so are refused with it."""
        for option in ("--extended-check", "--ignore-archived-after=1m", "--ignore-archived-before=1d"):
            with self.subTest(option=option):
                name = option[2:].split("=")[0]
                result = self.check(common(), "--service=archives", "--from-latest-backup", option)
                self.assertFatal(result, 127, f'FATAL: "{name}" is not allowed with "from-latest-backup".\n')

    def test_target_version_is_required(self):
        for service in ("pgbackrest_version", "check_pgb_version"):
            with self.subTest(service=service):
                result = self.check(common(), f"--service={service}")
                self.assertFatal(result, 127, "FATAL: you must provide --target-version.\n")

    def test_target_version_format(self):
        # The versions of pgBackRest have three numbers
        for version in ("latest", "2.60"):
            with self.subTest(version=version):
                result = self.check(common(), "--service=pgbackrest_version", f"--target-version={version}")
                self.assertFatal(result, 127, "FATAL: given version does not look like a pgBackRest version!\n")

        # The versions of check_pgbackrest have two numbers
        result = self.check(common(), "--service=check_pgb_version", "--target-version=2.5.0")
        self.assertFatal(result, 127, "FATAL: given version does not look like a check_pgbackrest version!\n")

    def test_unknown_output_format(self):
        result = self.check(common(), "--service=retention", "--output=xml")
        self.assertFatal(result, 127, 'FATAL: unrecognized output format "xml" (see "--output")\n')

    def test_malformed_interval(self):
        """Every option taking an interval refuses anything else, before pgBackRest is run."""
        options = {
            "retention": ("retention-age", "retention-age-to-full", "retention-age-to-oldest"),
            "archives": ("ignore-archived-after", "ignore-archived-before", "latest-archive-age-alert"),
        }

        for service, names in options.items():
            for name in names:
                for value in ("abc", " ", "1w", "1.5h", "-1h", "h"):
                    with self.subTest(option=name, value=value):
                        result = self.check(common(), f"--service={service}", f"--{name}={value}")
                        self.assertFatal(
                            result,
                            127,
                            f'FATAL: "{name}" must be an interval with the s, m, h or d units (eg. 1h30m).\n',
                        )

    def test_wal_segment_size(self):
        """PostgreSQL only accepts a power of two between 1MB and 1GB for its WAL segments."""
        for value in ("abc", "MB", "0", "0MB", "-16MB", "1.5MB", "16x", "16 MB", "50%", "10MB", "512kB", "2GB", "1TB"):
            with self.subTest(value=value):
                result = self.check(common(), "--service=archives", f"--wal-segsize={value}")
                self.assertFatal(result, 127, 'FATAL: "wal-segsize" must be a power of two between 1MB and 1GB.\n')

    def test_missing_perl_module(self):
        """The JSON module (libjson-perl, perl-JSON) is the only one which does not come with Perl."""
        with tempfile.TemporaryDirectory() as directory:
            # A JSON module which cannot be loaded, found before the real one
            with open(os.path.join(directory, "JSON.pm"), "w") as file:
                file.write("die;\n")

            result = self.check(common(), "--service=retention", env={"PERL5LIB": directory})

        self.assertEqual((result.rc, result.stdout), (255, ""), result)
        self.assertEqual(result.stderr.splitlines()[0], "JSON module(s) not loaded.", result)


class IncompleteCheckMessagesTest(MessageTestCase):
    """The service cannot be completed, for another reason than a failure of pgBackRest: UNKNOWN."""

    def test_unsupported_pgbackrest_version(self):
        scenario = common()
        scenario.version = "2.54.2"

        self.assertOutput(
            self.check(scenario, "--service=retention", "--retention-full=1"),
            "UNKNOWN",
            "BACKUPS_RETENTION UNKNOWN - pgBackRest 2.54.2 is not supported: 2.55.0 or above is required",
        )
        self.assertOutput(
            self.check(scenario, "--service=archives"),
            "UNKNOWN",
            "WAL_ARCHIVES UNKNOWN - pgBackRest 2.54.2 is not supported: 2.55.0 or above is required",
        )

    def test_max_archives_check_number(self):
        result = self.check(common(), "--service=archives", "--max-archives-check-number=5")
        self.assertOutput(result, "UNKNOWN", "WAL_ARCHIVES UNKNOWN - max-archives-check-number limit exceeded")

    def test_terminated(self):
        """The plugin is asked to stop while pgBackRest does not answer, as a monitoring system can do on timeout."""
        for name in ("TERM", "INT", "HUP", "QUIT"):
            with self.subTest(signal=name), tempfile.TemporaryDirectory() as directory:
                # A pgbackrest command which does not answer
                started = os.path.join(directory, "started")
                command = os.path.join(directory, "pgbackrest")

                with open(command, "w") as file:
                    file.write(f"#!/bin/sh\ntouch {started}\nexec sleep 60\n")

                os.chmod(command, stat.S_IRWXU)

                process = subprocess.Popen(
                    plugin_command(f"--command={command}", "--stanza=demo", "--service=retention"),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    start_new_session=True,
                )

                try:
                    deadline = time.monotonic() + 30

                    while not os.path.exists(started):
                        self.assertLess(time.monotonic(), deadline, "the plugin did not run pgbackrest")
                        time.sleep(0.01)

                    process.send_signal(getattr(signal, f"SIG{name}"))
                    process.wait(timeout=30)
                finally:
                    # The plugin leaves the pgbackrest command running, which keeps its output open
                    os.killpg(process.pid, signal.SIGKILL)
                    stdout, stderr = process.communicate()

                self.assertEqual(
                    (process.returncode, stdout, stderr),
                    (3, f"BACKUPS_RETENTION UNKNOWN - terminated by signal {name}", ""),
                )


class PgbackrestFailureMessagesTest(MessageTestCase):
    """pgBackRest fails, or answers something the plugin cannot use: UNKNOWN, with what pgBackRest said."""

    NO_CONFIG = "ERROR: [041]: unable to open file '/etc/pgbackrest/pgbackrest.conf' for read: [13] Permission denied"

    def failing(self, command, output, rc=0):
        """Archives on two timelines, so that the archives service runs the four commands, one of them failing."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=14)
        scenario.add_archives(timeline=2, first=14, last=20)
        scenario.add_history(timeline=2, switches=[(1, 14)])
        scenario.add_backup("full", start=10, stop=10)
        scenario.raw[command] = (output, rc)
        return scenario

    def test_pgbackrest_error(self):
        """The user running the plugin cannot read the configuration of pgBackRest."""
        scenario = self.failing("info", f"P00  {self.NO_CONFIG}", 41)

        result = self.check(scenario, "--service=retention")
        self.assertOutput(result, "UNKNOWN", f"BACKUPS_RETENTION UNKNOWN - pgbackrest info failed: {self.NO_CONFIG}")

        result = self.check(scenario, "--service=archives")
        self.assertOutput(result, "UNKNOWN", f"WAL_ARCHIVES UNKNOWN - pgbackrest info failed: {self.NO_CONFIG}")

    def test_pgbackrest_assertion(self):
        """pgBackRest stops on an assertion: the message it logs with the ASSERT level is reported as an error is."""
        message = "ASSERT: [025]: assertion 'this != NULL' failed"
        output = f"P00 {message}\n    HINT: please report this.\nP00   INFO: info command end"
        scenario = self.failing("info", output, 25)

        self.assertOutput(
            self.check(scenario, "--service=archives"),
            "UNKNOWN",
            f"WAL_ARCHIVES UNKNOWN - pgbackrest info failed: {message} HINT: please report this.",
        )

    def test_pgbackrest_error_with_hints(self):
        """pgBackRest 2.59 and later refuse to run as root: the hints follow the error, on one line."""
        scenario = self.failing(
            "info",
            "2026-01-01 12:00:00.000 P00  ERROR: [031]: the 'info' command must not be run as the root user\n"
            "                                    HINT: running as root can create files that the regular user cannot"
            " access, causing later commands to fail.\n"
            "                                    HINT: set the 'allow-root' option to allow running this command as"
            " root.",
            31,
        )

        self.assertOutput(
            self.check(scenario, "--service=retention"),
            "UNKNOWN",
            "BACKUPS_RETENTION UNKNOWN - pgbackrest info failed:"
            " ERROR: [031]: the 'info' command must not be run as the root user"
            " HINT: running as root can create files that the regular user cannot access, causing later commands to"
            " fail. HINT: set the 'allow-root' option to allow running this command as root.",
        )

    def test_warnings_are_left_out(self):
        """Only the errors of pgBackRest explain the failure."""
        scenario = self.failing(
            "info",
            "P00   WARN: configuration file contains invalid option 'foo'\n"
            "P00  ERROR: [032]: key '3' is not valid for 'repo' option",
            32,
        )

        self.assertOutput(
            self.check(scenario, "--service=retention", "--repo=3"),
            "UNKNOWN",
            "BACKUPS_RETENTION UNKNOWN - pgbackrest info failed: ERROR: [032]: key '3' is not valid for 'repo' option",
        )

    def test_failure_without_pgbackrest_error(self):
        """The command fails before pgBackRest runs: what it printed is the message, or else its exit code."""
        self.assertOutput(
            self.check(self.failing("info", "sudo: a password is required", 1), "--service=retention"),
            "UNKNOWN",
            "BACKUPS_RETENTION UNKNOWN - pgbackrest info failed: sudo: a password is required",
        )
        self.assertOutput(
            self.check(self.failing("info", "", 1), "--service=retention"),
            "UNKNOWN",
            "BACKUPS_RETENTION UNKNOWN - pgbackrest info failed: exit code 1",
        )

    def test_command_not_found(self):
        result = self.check(common(), "--service=retention", "--command=/nonexistent/pgbackrest")

        self.assertEqual((result.status, result.stderr), ("UNKNOWN", ""), result)
        self.assertEqual(
            result.stdout,
            "BACKUPS_RETENTION UNKNOWN - pgbackrest info failed:"
            " cannot execute /nonexistent/pgbackrest: No such file or directory",
        )

        # With a prefix needing a shell, the message comes from the shell
        result = self.check(common(), "--service=retention", "--prefix=cd /;", "--command=/nonexistent/pgbackrest")

        self.assertEqual((result.status, result.stderr), ("UNKNOWN", ""), result)
        self.assertRegex(
            result.stdout, r"^BACKUPS_RETENTION UNKNOWN - pgbackrest info failed: .*/nonexistent/pgbackrest.*not found$"
        )

    def test_killed(self):
        """pgBackRest is stopped by a signal, as the out-of-memory killer does."""
        with tempfile.TemporaryDirectory() as directory:
            command = os.path.join(directory, "pgbackrest")

            with open(command, "w") as file:
                file.write("#!/bin/sh\nkill -9 $$\n")

            os.chmod(command, stat.S_IRWXU)
            result = self.check(common(), "--service=retention", f"--command={command}")

        self.assertOutput(result, "UNKNOWN", "BACKUPS_RETENTION UNKNOWN - pgbackrest info failed: killed by signal 9")

    def test_long_message(self):
        """A message is cut after 500 characters."""
        result = self.check(self.failing("info", "x" * 600, 1), "--service=retention")

        self.assertOutput(
            result, "UNKNOWN", "BACKUPS_RETENTION UNKNOWN - " + ("pgbackrest info failed: " + "x" * 600)[:500] + "..."
        )

    def test_output_is_not_json(self):
        """pgBackRest succeeds but something else is printed, here by the prefix command. The first line is shown."""
        scenario = self.failing("info", "Last login: Thu Jan  1 12:00:00 2026\nWelcome!")

        self.assertOutput(
            self.check(scenario, "--service=retention"),
            "UNKNOWN",
            "BACKUPS_RETENTION UNKNOWN - pgbackrest info did not return valid JSON:"
            " Last login: Thu Jan  1 12:00:00 2026",
        )
        self.assertOutput(
            self.check(self.failing("info", ""), "--service=retention"),
            "UNKNOWN",
            "BACKUPS_RETENTION UNKNOWN - pgbackrest info did not return valid JSON",
        )

    def test_stanza_missing_from_info(self):
        scenario = common()
        scenario.raw["info"] = (json.dumps(Scenario(stanza="other").info()), 0)

        self.assertOutput(
            self.check(scenario, "--service=archives"),
            "UNKNOWN",
            'WAL_ARCHIVES UNKNOWN - pgbackrest info did not return the stanza "demo"',
        )

    def test_repository_cannot_be_listed(self):
        """`pgbackrest info` works but `repo-ls` fails, or prints something else than JSON."""
        error = "ERROR: [049]: unable to list file info for path '/var/lib/pgbackrest/backup'"

        self.assertOutput(
            self.check(self.failing("repo-ls", f"P00  {error}", 49), "--service=retention"),
            "UNKNOWN",
            f"BACKUPS_RETENTION UNKNOWN - pgbackrest repo-ls failed: {error}",
        )
        self.assertOutput(
            self.check(self.failing("repo-ls", "something unexpected"), "--service=archives"),
            "UNKNOWN",
            "WAL_ARCHIVES UNKNOWN - pgbackrest repo-ls did not return valid JSON: something unexpected",
        )

    def test_history_file_cannot_be_read(self):
        """`repo-get` fails for the history file of the second timeline."""
        error = "ERROR: [055]: unable to open missing file '00000002.history' for read"

        self.assertOutput(
            self.check(self.failing("repo-get", f"2026-01-01 12:00:00.000 P00  {error}", 55), "--service=archives"),
            "UNKNOWN",
            f"WAL_ARCHIVES UNKNOWN - pgbackrest repo-get failed: {error}",
        )

    def test_version_cannot_be_read(self):
        """`pgbackrest version` fails, or prints something else than a version."""
        scenario = self.failing("version", "sudo: a password is required", 1)

        self.assertOutput(
            self.check(scenario, "--service=retention"),
            "UNKNOWN",
            "BACKUPS_RETENTION UNKNOWN - pgbackrest version failed: sudo: a password is required",
        )
        self.assertOutput(
            self.check(scenario, "--service=pgbackrest_version", "--target-version=2.60.1", stanza=False),
            "UNKNOWN",
            "PGBACKREST_VERSION UNKNOWN - pgbackrest version failed: sudo: a password is required",
        )
        self.assertOutput(
            self.check(self.failing("version", "something unexpected"), "--service=archives"),
            "UNKNOWN",
            "WAL_ARCHIVES UNKNOWN - pgbackrest version did not return a version: something unexpected",
        )

    def test_every_format(self):
        scenario = self.failing("info", f"P00  {self.NO_CONFIG}", 41)
        message = f"pgbackrest info failed: {self.NO_CONFIG}"

        def retention(output):
            return self.check(scenario, "--service=retention", f"--output={output}")

        self.assertOutput(retention("nagios_strict"), "UNKNOWN", f"BACKUPS_RETENTION UNKNOWN - {message}")
        self.assertOutput(
            retention("human"),
            "UNKNOWN",
            f"Service        : BACKUPS_RETENTION\nReturns        : 3 (UNKNOWN)\nMessage        : {message}\n",
        )
        self.assertOutput(
            retention("prtg"),
            "UNKNOWN",
            "<prtg><result><channel>status</channel><value>3</value><LimitMaxWarning>0</LimitMaxWarning>"
            "<LimitMaxError>1</LimitMaxError><LimitMode>1</LimitMode></result>"
            f"<text>BACKUPS_RETENTION UNKNOWN - {message}</text></prtg>",
        )

        result = retention("json")
        self.assertEqual((result.status, result.stderr), ("UNKNOWN", ""), result)
        self.assertEqual(
            json.loads(result.stdout),
            [{"service": "BACKUPS_RETENTION", "status": {"code": 3, "message": "UNKNOWN"}, "message": message}],
        )

    def test_special_characters(self):
        """Characters of a pgBackRest message which mean something else in an output format."""
        error = "ERROR: [055]: unable to open 'a|b' <c> & \"d\""
        scenario = self.failing("info", f"P00  {error}", 55)
        message = f"pgbackrest info failed: {error}"

        def archives(output):
            return self.check(scenario, "--service=archives", f"--output={output}")

        # A "|" would start the performance data
        for output in ("nagios", "nagios_strict"):
            with self.subTest(output=output):
                self.assertOutput(archives(output), "UNKNOWN", f"WAL_ARCHIVES UNKNOWN - {message.replace('|', ' ')}")

        # The text must not be read as XML elements
        result = archives("prtg")
        self.assertOutput(
            result,
            "UNKNOWN",
            "<prtg><result><channel>status</channel><value>3</value><LimitMaxWarning>0</LimitMaxWarning>"
            "<LimitMaxError>1</LimitMaxError><LimitMode>1</LimitMode></result>"
            "<text>WAL_ARCHIVES UNKNOWN - pgbackrest info failed: ERROR: [055]: unable to open 'a|b'"
            ' &lt;c&gt; &amp; "d"</text></prtg>',
        )
        self.assertEqual(ElementTree.fromstring(result.stdout).findtext("text"), f"WAL_ARCHIVES UNKNOWN - {message}")

        # Nothing to change in the other formats
        self.assertOutput(
            archives("human"),
            "UNKNOWN",
            f"Service        : WAL_ARCHIVES\nReturns        : 3 (UNKNOWN)\nMessage        : {message}\n",
        )
        self.assertEqual(archives("json").json[0]["message"], message)

    def test_repository_error_on_several_lines(self):
        """The error pgBackRest reports for a repository can have a hint on a second line."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20)
        scenario.status = (99, "other")
        scenario.repo_status[1] = (99, "[CryptoError] unable to flush\nHINT: is or was the repo encrypted?")

        for service, label in (("retention", "BACKUPS_RETENTION"), ("archives", "WAL_ARCHIVES")):
            with self.subTest(service=service):
                self.assertOutput(
                    self.check(scenario, f"--service={service}"),
                    "CRITICAL",
                    f"{label} CRITICAL - repo1: [CryptoError] unable to flush HINT: is or was the repo encrypted?",
                )


class OutputFormatMessagesTest(MessageTestCase):
    """The other output formats, in full, for a check which is OK and for one which is not."""

    def retention(self, output):
        return self.check(common(), "--service=retention", "--retention-full=1", f"--output={output}")

    def archives(self, output):
        return self.check(single(skip=[18, 19]), "--service=archives", f"--output={output}")

    def warning(self, output):
        """A segment is missing between two backups."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20, age=120, skip=[12])
        scenario.add_backup("full", start=10, stop=10, age=7200)
        scenario.add_backup("full", start=14, stop=14, age=3600)

        return self.check(scenario, "--service=archives", f"--output={output}")

    def unknown(self, output):
        """No archived WAL segment."""
        scenario = Scenario()
        scenario.add_backup("full", start=10, stop=10)

        return self.check(scenario, "--service=archives", f"--output={output}")

    def test_nagios_strict(self):
        self.assertOutput(
            self.retention("nagios_strict"),
            "OK",
            "BACKUPS_RETENTION OK - backups policy checks ok"
            f" | full=1 diff=1 incr=1 latest_bck_age=3600s {LATEST} oldest_bck_age=10800s backups_repo_size=1536B",
        )
        self.assertOutput(
            self.archives("nagios_strict"),
            "CRITICAL",
            "WAL_ARCHIVES CRITICAL - wrong sequence, 2 missing file(s)"
            " (000000010000000000000012 / 000000010000000000000013)"
            " | latest_archive_age=120s num_unique_archives=9 archives_size=9216B num_missing_archives=2",
        )

    def test_human(self):
        self.assertOutput(
            self.retention("human"),
            "OK",
            "Service        : BACKUPS_RETENTION\n"
            "Returns        : 0 (OK)\n"
            "Message        : backups policy checks ok\n"
            "Long message   : full=1\n"
            "Long message   : diff=1\n"
            "Long message   : incr=1\n"
            f"Long message   : latest_bck={INCR}\n"
            "Long message   : latest_bck_type=incr\n"
            "Long message   : latest_bck_age=1h\n"
            "Long message   : latest_bck_duration=10s\n"
            "Long message   : latest_bck_db_size=4KB\n"
            "Long message   : latest_bck_size=1KB\n"
            "Long message   : latest_bck_repo_size=512B\n"
            f"Long message   : oldest_bck={FULL}\n"
            "Long message   : oldest_bck_age=3h\n"
            "Long message   : backups_repo_size=1.5KB\n",
        )
        self.assertOutput(
            self.archives("human"),
            "CRITICAL",
            "Service        : WAL_ARCHIVES\n"
            "Returns        : 2 (CRITICAL)\n"
            "Message        : wrong sequence, 2 missing file(s)"
            " (000000010000000000000012 / 000000010000000000000013)\n"
            "Long message   : latest_archive_age=2m\n"
            "Long message   : num_unique_archives=9\n"
            "Long message   : archives_size=9KB\n"
            "Long message   : num_missing_archives=2\n"
            "Long message   : oldest_missing_archive=000000010000000000000012\n"
            "Long message   : latest_missing_archive=000000010000000000000013\n"
            "Long message   : min_wal=00000001000000000000000A\n"
            "Long message   : max_wal=000000010000000000000014\n"
            "Long message   : latest_archive=000000010000000000000014\n"
            "Long message   : latest_bck_archive_start=00000001000000000000000A\n"
            f"Long message   : latest_bck={SINGLE}\n"
            "Long message   : latest_bck_type=full\n"
            "Long message   : oldest_archive=00000001000000000000000A\n"
            "Long message   : oldest_bck_archive_start=00000001000000000000000A\n"
            f"Long message   : oldest_bck={SINGLE}\n"
            "Long message   : oldest_bck_type=full\n",
        )

    def test_json(self):
        """The keys come in any order: the decoded documents are compared."""
        result = self.retention("json")
        self.assertEqual((result.status, result.stderr), ("OK", ""))
        self.assertEqual(
            json.loads(result.stdout),
            [
                {
                    "service": "BACKUPS_RETENTION",
                    "status": {"code": 0, "message": "OK"},
                    "message": "backups policy checks ok",
                    "long_message": {
                        "full": "1",
                        "diff": "1",
                        "incr": "1",
                        "latest_bck": INCR,
                        "latest_bck_type": "incr",
                        "latest_bck_age": "1h",
                        "latest_bck_duration": "10s",
                        "latest_bck_db_size": "4KB",
                        "latest_bck_size": "1KB",
                        "latest_bck_repo_size": "512B",
                        "oldest_bck": FULL,
                        "oldest_bck_age": "3h",
                        "backups_repo_size": "1.5KB",
                    },
                }
            ],
        )

        result = self.archives("json")
        self.assertEqual((result.status, result.stderr), ("CRITICAL", ""))
        self.assertEqual(
            json.loads(result.stdout),
            [
                {
                    "service": "WAL_ARCHIVES",
                    "status": {"code": 2, "message": "CRITICAL"},
                    "message": "wrong sequence, 2 missing file(s)"
                    " (000000010000000000000012 / 000000010000000000000013)",
                    "long_message": {
                        "latest_archive_age": "2m",
                        "num_unique_archives": "9",
                        "archives_size": "9KB",
                        "num_missing_archives": "2",
                        "oldest_missing_archive": "000000010000000000000012",
                        "latest_missing_archive": "000000010000000000000013",
                        "min_wal": "00000001000000000000000A",
                        "max_wal": "000000010000000000000014",
                        "latest_archive": "000000010000000000000014",
                        "latest_bck_archive_start": "00000001000000000000000A",
                        "latest_bck": SINGLE,
                        "latest_bck_type": "full",
                        "oldest_archive": "00000001000000000000000A",
                        "oldest_bck_archive_start": "00000001000000000000000A",
                        "oldest_bck": SINGLE,
                        "oldest_bck_type": "full",
                    },
                }
            ],
        )

    def test_prtg(self):
        status = (
            "<result><channel>status</channel><value>{}</value><LimitMaxWarning>0</LimitMaxWarning>"
            "<LimitMaxError>1</LimitMaxError><LimitMode>1</LimitMode></result>"
        )
        count = "<result><channel>{}</channel><value>{}</value><Unit>Count</Unit></result>"
        seconds = "<result><channel>{}</channel><value>{}</value><Unit>TimeSeconds</Unit></result>"
        size = "<result><channel>{}</channel><value>{}</value><Unit>BytesDisk</Unit></result>"

        self.assertOutput(
            self.retention("prtg"),
            "OK",
            "<prtg>"
            + status.format(0)
            + count.format("full", 1)
            + count.format("diff", 1)
            + count.format("incr", 1)
            + seconds.format("latest_bck_age", 3600)
            + seconds.format("latest_bck_duration", 10)
            + size.format("latest_bck_db_size", 4096)
            + size.format("latest_bck_size", 1024)
            + size.format("latest_bck_repo_size", 512)
            + seconds.format("oldest_bck_age", 10800)
            + size.format("backups_repo_size", 1536)
            + "<text>BACKUPS_RETENTION OK - backups policy checks ok"
            f" - latest_bck={INCR}, latest_bck_type=incr, oldest_bck={FULL}</text>"
            "</prtg>",
        )
        self.assertOutput(
            self.archives("prtg"),
            "CRITICAL",
            "<prtg>"
            + status.format(2)
            + seconds.format("latest_archive_age", 120)
            + count.format("num_unique_archives", 9)
            + size.format("archives_size", 9216)
            + count.format("num_missing_archives", 2)
            + "<text>WAL_ARCHIVES CRITICAL - wrong sequence, 2 missing file(s)"
            " (000000010000000000000012 / 000000010000000000000013)"
            " - oldest_missing_archive=000000010000000000000012,"
            " latest_missing_archive=000000010000000000000013</text>"
            "</prtg>",
        )

    def test_warning(self):
        """A status which is neither OK nor CRITICAL, in every format."""
        message = "wrong sequence, 1 missing file(s) (00000001000000000000000C / 00000001000000000000000C)"
        long_message = {
            "latest_archive_age": "2m",
            "num_unique_archives": "10",
            "archives_size": "10KB",
            "min_wal": "00000001000000000000000A",
            "max_wal": "000000010000000000000014",
            "latest_archive": "000000010000000000000014",
            "latest_bck_archive_start": "00000001000000000000000E",
            "latest_bck": "20260101-110000F",
            "latest_bck_type": "full",
            "oldest_archive": "00000001000000000000000A",
            "oldest_bck_archive_start": "00000001000000000000000A",
            "oldest_bck": "20260101-100000F",
            "oldest_bck_type": "full",
        }

        self.assertOutput(
            self.warning("nagios_strict"),
            "WARNING",
            f"WAL_ARCHIVES WARNING - {message} | latest_archive_age=120s num_unique_archives=10 archives_size=10240B",
        )
        self.assertOutput(
            self.warning("human"),
            "WARNING",
            "Service        : WAL_ARCHIVES\n"
            "Returns        : 1 (WARNING)\n"
            f"Message        : {message}\n"
            + "".join(f"Long message   : {key}={value}\n" for key, value in long_message.items()),
        )
        self.assertOutput(
            self.warning("prtg"),
            "WARNING",
            "<prtg>"
            "<result><channel>status</channel><value>1</value><LimitMaxWarning>0</LimitMaxWarning>"
            "<LimitMaxError>1</LimitMaxError><LimitMode>1</LimitMode></result>"
            "<result><channel>latest_archive_age</channel><value>120</value><Unit>TimeSeconds</Unit></result>"
            "<result><channel>num_unique_archives</channel><value>10</value><Unit>Count</Unit></result>"
            "<result><channel>archives_size</channel><value>10240</value><Unit>BytesDisk</Unit></result>"
            f"<text>WAL_ARCHIVES WARNING - {message}</text>"
            "</prtg>",
        )

        result = self.warning("json")
        self.assertEqual((result.status, result.stderr), ("WARNING", ""))
        self.assertEqual(
            json.loads(result.stdout),
            [
                {
                    "service": "WAL_ARCHIVES",
                    "status": {"code": 1, "message": "WARNING"},
                    "message": message,
                    "long_message": long_message,
                }
            ],
        )

    def test_unknown(self):
        self.assertOutput(self.unknown("nagios_strict"), "UNKNOWN", "WAL_ARCHIVES UNKNOWN - no archived WAL found")
        self.assertOutput(
            self.unknown("human"),
            "UNKNOWN",
            "Service        : WAL_ARCHIVES\n"
            "Returns        : 3 (UNKNOWN)\n"
            "Message        : no archived WAL found\n",
        )
        self.assertOutput(
            self.unknown("prtg"),
            "UNKNOWN",
            "<prtg>"
            "<result><channel>status</channel><value>3</value><LimitMaxWarning>0</LimitMaxWarning>"
            "<LimitMaxError>1</LimitMaxError><LimitMode>1</LimitMode></result>"
            "<text>WAL_ARCHIVES UNKNOWN - no archived WAL found</text>"
            "</prtg>",
        )

        result = self.unknown("json")
        self.assertEqual((result.status, result.stderr), ("UNKNOWN", ""))
        self.assertEqual(
            json.loads(result.stdout),
            [
                {
                    "service": "WAL_ARCHIVES",
                    "status": {"code": 3, "message": "UNKNOWN"},
                    "message": "no archived WAL found",
                }
            ],
        )
