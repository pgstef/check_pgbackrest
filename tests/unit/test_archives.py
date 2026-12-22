"""The archives service, from scenarios served by the fake pgbackrest command.

The plain cases (complete archives, missing segments, no archive) are in test_messages.py, with the whole line the
plugin prints for each.
"""

import json
import os
import tempfile

from unit.base import PluginTestCase
from unit.scenario import Scenario


class ArchivesTest(PluginTestCase):
    def test_segments_before_the_oldest_backup_are_ignored(self):
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=1, last=20, skip=[5])
        scenario.add_backup("full", start=10, stop=10)

        result = self.check(scenario, "--service=archives")
        self.assertStatus(result, "OK", "11 unique WAL archived")

    def test_log_rollover(self):
        """Segment FF is followed by segment 00 of the next log with the default 16MB segments."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=250, last=260)
        scenario.add_backup("full", start=250, stop=250)

        self.assertEqual(scenario.wal(1, 255), "0000000100000000000000FF")
        self.assertEqual(scenario.wal(1, 256), "000000010000000100000000")
        self.assertStatus(self.check(scenario, "--service=archives"), "OK", "11 unique WAL archived")

    def test_log_rollover_after_an_old_postgresql(self):
        """The history of the stanza starts with PostgreSQL 9.2, which had no segment FF.

        That used to be applied to the current database too, where a missing segment FF went unnoticed.
        """
        scenario = Scenario(pg_version="9.2")
        scenario.upgrade("17")
        scenario.add_archives(timeline=1, first=250, last=260, skip=[255])
        scenario.add_backup("full", start=250, stop=250)
        missing = scenario.wal(1, 255)

        result = self.check(scenario, "--service=archives")
        self.assertStatus(result, "CRITICAL", f"wrong sequence, 1 missing file(s) ({missing} / {missing})")

    def test_compression_types(self):
        for compress in ("gz", "lz4", "zst", "xz", "bz2", None):
            with self.subTest(compress=compress):
                scenario = Scenario()
                scenario.add_archives(timeline=1, first=10, last=20, compress=compress)
                scenario.add_backup("full", start=10, stop=10)

                self.assertStatus(self.check(scenario, "--service=archives"), "OK", "11 unique WAL archived")

    def test_missing_segment_needed_by_a_backup(self):
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20, skip=[15])
        scenario.add_backup("full", start=10, stop=10, age=7200)
        scenario.add_backup("full", start=14, stop=16, age=3600)

        result = self.check(scenario, "--service=archives")
        self.assertStatus(result, "CRITICAL", "wrong sequence, 1 missing file(s)")

    def test_latest_archive_age_alert(self):
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20, age=1800)
        scenario.add_backup("full", start=10, stop=10)

        self.assertStatus(self.check(scenario, "--service=archives", "--latest-archive-age-alert=1h"), "OK")
        self.assertStatus(
            self.check(scenario, "--service=archives", "--latest-archive-age-alert=10m"),
            "CRITICAL",
            "latest_archive_age (30m",
        )

    def test_ignore_archived_after(self):
        """Segments archived while the check runs can be ignored, to avoid false alerts on busy systems."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20, age=3600)
        scenario.add_archives(timeline=1, first=22, last=22, age=5)
        scenario.add_backup("full", start=10, stop=10, age=7200)

        self.assertStatus(self.check(scenario, "--service=archives"), "CRITICAL", "wrong sequence")
        self.assertStatus(
            self.check(scenario, "--service=archives", "--ignore-archived-after=1m"), "OK", "11 unique WAL archived"
        )

    def test_every_archive_ignored(self):
        """Nothing is left to check when the ignored period covers every archived segment."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20, age=120)
        scenario.add_backup("full", start=10, stop=10, age=3600)

        for option in ("--ignore-archived-after=1h", "--ignore-archived-before=1m"):
            with self.subTest(option=option):
                result = self.check(scenario, "--service=archives", option)
                self.assertStatus(result, "UNKNOWN", "no archived WAL found")

    def test_ignore_archived_after_with_a_recent_backup(self):
        """A backup which ended in the ignored period is ignored with its segments."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20, age=7200)
        scenario.add_backup("full", start=10, stop=10, age=10800)
        scenario.add_archives(timeline=1, first=21, last=30, age=60, skip=[25])
        scenario.add_backup("full", start=22, stop=22, age=30)

        self.assertStatus(self.check(scenario, "--service=archives"), "CRITICAL", "1 missing file(s)")
        self.assertStatus(
            self.check(scenario, "--service=archives", "--ignore-archived-after=10m"), "OK", "11 unique WAL archived"
        )

    def test_ignore_archived_before(self):
        """To only check the latest archives: older segments are ignored, with the backups started back then."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=1, last=10, age=2 * 86400, skip=[5])
        scenario.add_backup("full", start=1, stop=1, age=2 * 86400)
        scenario.add_archives(timeline=1, first=11, last=20, age=600)
        scenario.add_backup("full", start=12, stop=12, age=300)

        self.assertStatus(self.check(scenario, "--service=archives"), "WARNING", "1 missing file(s)")

        result = self.check(scenario, "--service=archives", "--ignore-archived-before=1d", "--output=json")
        self.assertStatus(result, "OK")
        self.assertEqual(result.json[0]["long_message"]["num_unique_archives"], "10")
        # The first segment to check is then the oldest one which is not ignored
        self.assertEqual(result.json[0]["long_message"]["min_wal"], scenario.wal(1, 11))

    def test_segments_archived_after_pgbackrest_info(self):
        """Segments archived between `pgbackrest info` and the listing of the repository are ignored."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20)
        scenario.add_backup("full", start=10, stop=10)
        scenario.archive_range[1] = (scenario.wal(1, 10), scenario.wal(1, 18))

        self.assertStatus(self.check(scenario, "--service=archives"), "OK", "9 unique WAL archived")

    def test_list_archives(self):
        """--list-archives prints every segment found, in the debug output."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20)
        scenario.add_backup("full", start=10, stop=10)

        result = self.check(scenario, "--service=archives", "--debug", "--list-archives")
        self.assertStatus(result, "OK", "11 unique WAL archived", debug=True)
        self.assertEqual(
            [line for line in result.stderr.splitlines() if line.startswith("DEBUG: found ")],
            [f"DEBUG: found {scenario.wal(1, number)}" for number in range(10, 21)],
        )

    def test_debug_and_output_formats(self):
        """The debug messages go to the standard error: the standard output is still JSON or XML."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20)
        scenario.add_backup("full", start=10, stop=10)

        result = self.check(scenario, "--service=archives", "--debug", "--output=json")
        self.assertStatus(result, "OK", debug=True)
        self.assertEqual(result.json[0]["message"], "11 unique WAL archived, latest archived since 1m")

        result = self.check(scenario, "--service=archives", "--debug", "--output=prtg")
        self.assertStatus(result, "OK", debug=True)
        self.assertEqual(result.prtg["num_unique_archives"], "11")

    def test_multiple_repositories(self):
        """A segment missing from one repository is not missing when the other one has it."""
        scenario = Scenario(repos=(1, 2))
        scenario.add_archives(timeline=1, first=10, last=20, repo=1, skip=[15])
        scenario.add_archives(timeline=1, first=10, last=20, repo=2)
        scenario.add_backup("full", start=10, stop=10, repo=1)

        self.assertStatus(self.check(scenario, "--service=archives"), "OK", "11 unique WAL archived")
        self.assertStatus(self.check(scenario, "--service=archives", "--repo=1"), "CRITICAL", "1 missing file(s)")
        self.assertStatus(self.check(scenario, "--service=archives", "--repo=2"), "OK")

    def test_archive_range_across_repositories(self):
        """The check goes up to the latest segment of all the repositories, whichever holds it.

        The second repository has older and newer segments than the first one. The older ones come before the
        backup and are left out.
        """
        scenario = Scenario(repos=(1, 2))
        scenario.add_archives(timeline=1, first=10, last=20, repo=1)
        scenario.add_archives(timeline=1, first=8, last=22, repo=2)
        scenario.add_backup("full", start=10, stop=10, repo=1)

        result = self.check(scenario, "--service=archives", "--output=json")
        self.assertStatus(result, "OK")
        details = result.json[0]["long_message"]
        self.assertEqual(details["min_wal"], scenario.wal(1, 10))
        self.assertEqual(details["max_wal"], scenario.wal(1, 22))
        self.assertEqual(details["num_unique_archives"], "13")

        # Without --extended-check the segments older than the backup are not looked at: with it, they are reported
        result = self.check(scenario, "--service=archives", "--extended-check")
        self.assertStatus(result, "WARNING", "min WAL is not the oldest archive")
        self.assertEqual(result.perfdata["num_unique_archives"], "15")

    def test_repository_without_archive(self):
        """A repository without any WAL segment does not hide the archives of the other ones.

        pgBackRest reports it with null as oldest and latest segments.
        """
        for empty, other in ((2, 1), (1, 2)):
            with self.subTest(empty=empty):
                scenario = Scenario(repos=(1, 2))
                scenario.add_archives(timeline=1, first=10, last=20, repo=other)
                scenario.add_backup("full", start=10, stop=10, repo=other)
                scenario.add_backup("full", start=12, stop=12, repo=empty)

                self.assertStatus(self.check(scenario, "--service=archives"), "OK", "11 unique WAL archived")
                self.assertStatus(self.check(scenario, "--service=archives", f"--repo={other}"), "OK")
                self.assertStatus(
                    self.check(scenario, "--service=archives", f"--repo={empty}"), "UNKNOWN", "no archived WAL found"
                )

    def test_archives_size(self):
        """archives_size adds up the size of the archived WAL segments, each one counted once.

        A segment which is in several repositories counts for its size in the first of them.
        """
        scenario = Scenario(repos=(1, 2))
        scenario.add_archives(timeline=1, first=10, last=20, repo=1, skip=[15])
        scenario.add_archives(timeline=1, first=10, last=20, repo=2)
        scenario.add_backup("full", start=10, stop=10, repo=1)

        for path, details in scenario.files["2"].items():
            if "/0000000100000000/" in path and not path.endswith(".backup"):
                details["size"] = 2000

        for arguments, status, size in (
            ((), "OK", 10 * 1024 + 2000),
            (("--repo=1",), "CRITICAL", 10 * 1024),
            (("--repo=2",), "OK", 11 * 2000),
        ):
            with self.subTest(arguments=arguments):
                result = self.check(scenario, "--service=archives", *arguments)

                self.assertStatus(result, status)
                self.assertEqual(result.perfdata["archives_size"], f"{size}B")

        result = self.check(scenario, "--service=archives", "--output=human")
        self.assertStatus(result, "OK")
        self.assertIn("Long message   : archives_size=12KB\n", result.stdout)

    def repositories(self, *repos):
        """The same archives in every repository, and a backup in the first one."""
        scenario = Scenario(repos=repos)

        for repo in repos:
            scenario.add_archives(timeline=1, first=10, last=20, repo=repo)

        scenario.add_backup("full", start=10, stop=10, repo=repos[0])
        return scenario

    def test_repository_keys_with_a_gap(self):
        """repo1 and repo3 are configured, without a repo2.

        Each repository used to be compared with the one of the next key, which does not exist here: a false
        "database mismatch across repos" alert, and a Perl warning.
        """
        result = self.check(self.repositories(1, 3), "--service=archives")
        self.assertStatus(result, "OK", "11 unique WAL archived")
        self.assertEqual(result.stderr, "")

    def test_database_mismatch_across_repositories(self):
        """Repositories holding different PostgreSQL instances, eg. when stanza-upgrade did not reach one of them.

        pgBackRest reports the stanza in error, and each repository as ok: the service used to be OK.
        """
        for mismatch in ("system_id", "db_version"):
            with self.subTest(mismatch=mismatch):
                scenario = self.repositories(1, 2)
                getattr(scenario, mismatch)[2] = {"system_id": 7000000000000000099, "db_version": "18"}[mismatch]
                status = scenario.info()[0]["status"]
                self.assertEqual((status["code"], status["message"]), (5, "database mismatch across repos"))

                result = self.check(scenario, "--service=archives")
                self.assertStatus(result, "CRITICAL")
                self.assertEqual(result.message, "database mismatch across repos")

                # A repository is fine on its own
                self.assertStatus(self.check(scenario, "--service=archives", "--repo=1"), "OK")

    def test_database_comparison_across_repositories(self):
        """The plugin also compares the databases itself when pgBackRest reports the stanza as ok, whatever the keys.

        The keys used to be sorted as text, so that repo2 and repo10 were never compared.
        """
        for repos in ((1, 2), (1, 3), (2, 10), (1, 2, 3)):
            with self.subTest(repos=repos):
                scenario = self.repositories(*repos)
                scenario.status = (0, "ok")
                self.assertStatus(self.check(scenario, "--service=archives"), "OK", "11 unique WAL archived")

                scenario.system_id[repos[-1]] = 7000000000000000099
                result = self.check(scenario, "--service=archives")
                self.assertStatus(result, "CRITICAL", "database mismatch across repos")

    def test_postgresql_version_comparison_across_repositories(self):
        """The comparison made by the plugin is also about the PostgreSQL versions."""
        scenario = self.repositories(1, 2)
        scenario.status = (0, "ok")
        scenario.db_version[2] = "18"

        self.assertStatus(self.check(scenario, "--service=archives"), "CRITICAL", "database mismatch across repos")

    def test_max_archives_check_number(self):
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20)
        scenario.add_backup("full", start=10, stop=10)

        result = self.check(scenario, "--service=archives", "--max-archives-check-number=5")
        self.assertStatus(result, "UNKNOWN", "max-archives-check-number limit exceeded")

        # The limit is the number of segments to check
        result = self.check(scenario, "--service=archives", "--max-archives-check-number=11")
        self.assertStatus(result, "OK")


class BackupHistoryFileTest(PluginTestCase):
    """When a backup ends, PostgreSQL archives a backup history file named after the segment where it started.

    For example 00000001000000000000000E.00000028.backup. The scenarios add one for every backup. The plugin used to
    take this file for the WAL segment itself.
    """

    def test_missing_segment_where_a_backup_started(self):
        """The backup history file does not make up for the segment."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20, skip=[14])
        scenario.add_backup("full", start=10, stop=10, age=7200)
        scenario.add_backup("full", start=14, stop=15, age=3600)

        result = self.check(scenario, "--service=archives")
        self.assertStatus(result, "CRITICAL", "wrong sequence, 1 missing file(s)")
        self.assertEqual(result.perfdata["num_unique_archives"], "10")

    def test_ignore_archived_before_with_a_long_backup(self):
        """The backup started before the period to check and ended in it, as in the issue.

        Its first segments are ignored, but its history file is recent: taken for the first segment, it would make
        the ignored ones look missing.
        """
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=1, last=15, age=3 * 3600)
        scenario.add_archives(timeline=1, first=16, last=20, age=3000)
        scenario.add_backup("full", start=10, stop=16, age=3600, duration=2 * 3600)

        result = self.check(scenario, "--service=archives", "--ignore-archived-before=2h")
        self.assertStatus(result, "OK", "5 unique WAL archived")


class OfflineBackupTest(PluginTestCase):
    """A backup taken while PostgreSQL is stopped (`pgbackrest backup --no-online`) has no WAL position.

    pgBackRest reports its archive start and stop as null. It needs no WAL segment to be restored, and is left out of
    the check: it used to raise "wrong sequence, 1 missing file(s) (000000000000000000000000 / ...)" and Perl
    warnings.
    """

    def scenario(self, *offline, skip=()):
        """Archives 10..20, and three full backups starting at segments 10, 14 and 18, some of them offline."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20, skip=skip)

        for number, (start, age) in enumerate(((10, 7200), (14, 3600), (18, 1800))):
            position = None if number in offline else start
            scenario.add_backup("full", start=position, stop=position, age=age)

        return scenario

    def details(self, scenario):
        result = self.check(scenario, "--service=archives", "--output=json")
        self.assertStatus(result, "OK")
        return result.json[0]["long_message"]

    def test_offline_backup_between_online_ones(self):
        details = self.details(self.scenario(1))

        self.assertEqual(details["num_unique_archives"], "11")
        self.assertEqual(details["oldest_bck_archive_start"], "00000001000000000000000A")
        self.assertEqual(details["latest_bck_archive_start"], "000000010000000000000012")

    def test_oldest_backup_is_offline(self):
        """The check starts at the oldest backup which has a WAL position."""
        scenario = self.scenario(0)
        details = self.details(scenario)

        self.assertEqual(details["min_wal"], "00000001000000000000000E")
        self.assertEqual(details["oldest_bck"], scenario.backups[1]["label"])
        self.assertEqual(details["num_unique_archives"], "7")

    def test_latest_backup_is_offline(self):
        """A segment missing after the latest online backup is still an alert."""
        scenario = self.scenario(2)
        details = self.details(scenario)

        self.assertEqual(details["latest_bck"], scenario.backups[1]["label"])
        self.assertEqual(details["latest_bck_archive_start"], "00000001000000000000000E")

        result = self.check(self.scenario(2, skip=[19]), "--service=archives")
        self.assertStatus(result, "CRITICAL", "wrong sequence, 1 missing file(s)")
        self.assertEqual(result.perfdata["oldest_missing_archive"], "000000010000000000000013")

    def test_only_offline_backups(self):
        """Without any online backup, every archived segment is checked, as when there is no backup at all."""
        details = self.details(self.scenario(0, 1, 2))

        self.assertEqual(details["min_wal"], "00000001000000000000000A")
        self.assertEqual(details["num_unique_archives"], "11")
        self.assertNotIn("latest_bck", details)
        self.assertNotIn("oldest_bck", details)

        result = self.check(self.scenario(0, 1, 2, skip=[15]), "--service=archives")
        self.assertStatus(result, "CRITICAL", "wrong sequence, 1 missing file(s)")

    def test_retention_counts_offline_backups(self):
        """The retention service does not look at WAL positions: an offline backup is a backup."""
        result = self.check(self.scenario(1, 2), "--service=retention", "--retention-full=3")

        self.assertStatus(result, "OK", "backups policy checks ok")
        self.assertEqual(result.perfdata["full"], "3")


class WalSegmentSizeTest(PluginTestCase):
    """PostgreSQL instances initialized with a WAL segment size other than 16MB."""

    def scenario(self, segment_size_mb):
        scenario = Scenario(segment_size_mb=segment_size_mb)
        # Enough segments to cross a log boundary (there are only 4 segments per log with 1GB segments)
        first = scenario.segments_per_log * 3 - 5
        scenario.add_archives(timeline=1, first=first, last=first + 10)
        scenario.add_backup("full", start=first, stop=first)
        return scenario

    def test_wal_segsize_option(self):
        for size in (1, 32, 64, 128, 1024):
            with self.subTest(size=size):
                unit = "GB" if size == 1024 else "MB"
                value = f"{size // 1024 if size == 1024 else size}{unit}"
                result = self.check(self.scenario(size), "--service=archives", f"--wal-segsize={value}")

                self.assertStatus(result, "OK", "11 unique WAL archived")

    def test_units(self):
        """The size is in bytes, or in kilobytes, megabytes or gigabytes of 1024, whatever the case of the unit."""
        for value in ("67108864", "67108864b", "65536k", "65536kB", "65536ko", "64M", "64mb", "64Mo"):
            with self.subTest(value=value):
                result = self.check(self.scenario(64), "--service=archives", f"--wal-segsize={value}")
                self.assertStatus(result, "OK", "11 unique WAL archived")

        for value in ("1g", "1Go"):
            with self.subTest(value=value):
                result = self.check(self.scenario(1024), "--service=archives", f"--wal-segsize={value}")
                self.assertStatus(result, "OK", "11 unique WAL archived")

    def test_without_the_option(self):
        """Without --wal-segsize, 16MB segments are assumed and segments that never existed are reported missing."""
        result = self.check(self.scenario(64), "--service=archives")

        self.assertStatus(result, "CRITICAL", "wrong sequence")


class TimelineTest(PluginTestCase):
    """Archives spread over several timelines: the plugin reads where they fork from the history files."""

    def scenario(self, segment_size_mb=16):
        scenario = Scenario(segment_size_mb=segment_size_mb)
        # Timeline 1 ends in segment 45, where timeline 2 starts, which itself ends in segment 50
        scenario.add_archives(timeline=1, first=40, last=45)
        scenario.add_archives(timeline=2, first=45, last=50)
        scenario.add_archives(timeline=3, first=50, last=55)
        scenario.add_history(timeline=2, switches=[(1, 45)])
        scenario.add_history(timeline=3, switches=[(1, 45), (2, 50)])
        scenario.add_backup("full", start=40, stop=40)
        return scenario

    def test_timeline_switches(self):
        result = self.check(self.scenario(), "--service=archives")

        self.assertStatus(result, "OK", "18 unique WAL archived")

    def test_boundaries(self):
        scenario = self.scenario()
        result = self.check(scenario, "--service=archives", "--debug", "--list-boundaries")

        self.assertStatus(result, "OK", debug=True)
        self.assertIn(f"pushed '{scenario.wal(1, 45)}' to boundary list", result.stderr)
        self.assertIn(f"pushed '{scenario.wal(2, 50)}' to boundary list", result.stderr)

    def test_history_file_with_other_lines(self):
        """Empty lines and comments are allowed in a history file."""
        scenario = self.scenario()

        for path in scenario.content["1"]:
            scenario.content["1"][path] = "# comment\n\n" + scenario.content["1"][path]

        self.assertStatus(self.check(scenario, "--service=archives"), "OK", "18 unique WAL archived")

    def test_single_timeline_left(self):
        """Once the archives of the previous timeline have expired, the history file is not read anymore."""
        scenario = Scenario()
        scenario.add_archives(timeline=2, first=50, last=60)
        scenario.add_history(timeline=2, switches=[(1, 45)])
        scenario.add_backup("full", start=50, stop=50, timeline=2)
        # Reading it would fail
        scenario.raw["repo-get"] = ("ERROR: [055]: unable to open missing file '00000002.history' for read", 55)

        self.assertStatus(self.check(scenario, "--service=archives"), "OK", "11 unique WAL archived")

    def test_partial_segment_of_the_previous_timeline(self):
        """pgBackRest leaves a .partial segment out of the range it reports: --extended-check still sees it."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=9, last=9, partial=True)
        scenario.add_archives(timeline=2, first=10, last=20)
        scenario.add_history(timeline=2, switches=[(1, 9)])
        scenario.add_backup("full", start=10, stop=10, timeline=2)
        message = "min WAL is not the oldest archive"

        self.assertEqual(scenario.info()[0]["archive"][0]["min"], scenario.wal(2, 10))
        self.assertStatus(self.check(scenario, "--service=archives"), "OK", "11 unique WAL archived")
        self.assertStatus(self.check(scenario, "--service=archives", "--extended-check"), "WARNING", message)

        # --orphans has nothing to report here, and takes nothing away
        result = self.check(scenario, "--service=archives", "--extended-check", "--orphans")
        self.assertStatus(result, "WARNING")
        self.assertEqual(result.message, message)

    def test_ignore_archived_after_a_timeline_switch(self):
        """The ignored period can hold a timeline switch and the latest backup: the check ends before them."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20, age=7200)
        scenario.add_backup("full", start=10, stop=10, age=7200)
        scenario.add_archives(timeline=2, first=20, last=25, age=60)
        scenario.add_history(timeline=2, switches=[(1, 20)])
        scenario.add_backup("full", start=22, stop=22, timeline=2, age=30)

        self.assertStatus(self.check(scenario, "--service=archives"), "OK", "17 unique WAL archived")

        result = self.check(scenario, "--service=archives", "--ignore-archived-after=10m", "--output=json")
        self.assertStatus(result, "OK")
        self.assertEqual(result.json[0]["long_message"]["max_wal"], scenario.wal(1, 20))
        self.assertEqual(result.json[0]["long_message"]["num_unique_archives"], "11")

    def test_missing_after_a_timeline_switch(self):
        scenario = self.scenario()
        missing = scenario.wal(2, 47)
        scenario.files["1"] = {path: details for path, details in scenario.files["1"].items() if missing not in path}

        result = self.check(scenario, "--service=archives")
        self.assertStatus(result, "CRITICAL")
        self.assertIn(f"1 missing file(s) ({missing} / {missing})", result.message)

    def test_timeline_switches_with_wal_segsize(self):
        """The segment where a timeline ends depends on the WAL segment size.

        It used to be computed for 16MB segments.
        """
        for size in (1, 64, 128, 1024):
            with self.subTest(size=size):
                result = self.check(
                    self.scenario(segment_size_mb=size),
                    "--service=archives",
                    f"--wal-segsize={size}MB",
                    "--max-archives-check-number=1000",
                )

                self.assertStatus(result, "OK", "18 unique WAL archived")

    def test_boundaries_with_wal_segsize(self):
        """The history file of the issue, for 128MB segments, and the segments PostgreSQL gives for these LSN."""
        scenario = self.scenario(segment_size_mb=128)
        switches = ("1DF/4E9DC688", "1DF/580000A0", "1F8/300000A0", "22E/E00000A0", "242/580000A0", "242/700000A0")
        history = "".join(
            f"{timeline}\t{lsn}\tno recovery target specified\n" for timeline, lsn in enumerate(switches, start=1)
        )

        for path in scenario.content["1"]:
            scenario.content["1"][path] = history

        result = self.check(
            scenario,
            "--service=archives",
            "--wal-segsize=128MB",
            "--max-archives-check-number=1000",
            "--debug",
            "--list-boundaries",
        )

        self.assertEqual(
            [line for line in result.stderr.splitlines() if "to boundary list" in line],
            [
                f"DEBUG: pushed '{boundary}' to boundary list"
                for boundary in (
                    "00000001000001DF00000009",
                    "00000002000001DF0000000B",
                    "00000003000001F800000006",
                    "000000040000022E0000001C",
                    "00000005000002420000000B",
                    "00000006000002420000000E",
                )
            ],
        )


class DivergedTimelineTest(PluginTestCase):
    """The highest timeline of the repository is not always the one the backups are on.

    pgBackRest reports its latest WAL segment as the latest archived one, and the plugin looks for a way from the
    oldest backup to that segment through the history file. It used to look for it forever when there is none.
    """

    def scenario(self, fork):
        """Timeline 2 is archived from segment 10 to 40. Timeline 3 left it at segment `fork`, for 3 segments."""
        scenario = Scenario()
        scenario.add_archives(timeline=2, first=10, last=40)
        scenario.add_archives(timeline=3, first=fork, last=fork + 2)
        scenario.add_history(timeline=3, switches=[(1, 5), (2, fork)])
        return scenario

    def assertDiverged(self, scenario, what, fork, *arguments):
        result = self.check(scenario, "--service=archives", *arguments)

        self.assertStatus(result, "CRITICAL")
        self.assertEqual(
            result.message,
            f"{what} is on timeline 2, but WAL archives exist on timeline 3 which forked before it"
            f" (at {scenario.wal(2, fork)})",
        )
        self.assertEqual(result.stderr, "")

    def test_fork_before_the_oldest_backup(self):
        """The situation of the issue: no backup can reach timeline 3, and the backups go on on timeline 2."""
        scenario = self.scenario(fork=14)
        scenario.add_backup("full", start=20, stop=21, timeline=2, age=7200)
        scenario.add_backup("full", start=30, stop=31, timeline=2, age=3600)

        self.assertDiverged(scenario, "latest backup", 14)

    def test_fork_between_two_backups(self):
        """The segments the latest backup needs are on timeline 2, after the fork: they used not to be checked."""
        scenario = self.scenario(fork=25)
        scenario.add_backup("full", start=20, stop=21, timeline=2, age=7200)
        scenario.add_backup("full", start=30, stop=31, timeline=2, age=3600)

        self.assertDiverged(scenario, "latest backup", 25)

    def test_backup_ending_after_the_fork(self):
        """A backup which started before the fork and ended after it is not on the way to timeline 3 either."""
        scenario = self.scenario(fork=25)
        scenario.add_backup("full", start=24, stop=26, timeline=2)

        self.assertDiverged(scenario, "latest backup", 25)

    def test_backup_ending_at_the_fork(self):
        """The segment where the timelines fork is common to both: the backup is on the way to timeline 3."""
        scenario = self.scenario(fork=25)
        scenario.add_backup("full", start=24, stop=25, timeline=2)

        # Segment 24 of timeline 2, then 25 to 27 of timeline 3
        self.assertStatus(self.check(scenario, "--service=archives"), "OK")

    def test_oldest_backup_after_the_fork(self):
        """The latest backup is on timeline 3, but an older one was taken on timeline 2 after the fork."""
        scenario = self.scenario(fork=25)
        scenario.add_backup("full", start=30, stop=31, timeline=2, age=7200)
        scenario.add_backup("full", start=26, stop=27, timeline=3, age=3600)

        self.assertDiverged(scenario, "oldest backup", 25)

    def test_no_backup(self):
        """Without backup for the current database, the check starts at the oldest archived segment."""
        scenario = Scenario(pg_version="18")
        scenario.add_archives(timeline=1, first=10, last=20, age=90000)
        scenario.add_backup("full", start=10, stop=10, age=86400)
        scenario.upgrade("19")
        scenario.add_archives(timeline=2, first=10, last=40)
        scenario.add_archives(timeline=3, first=5, last=7)
        scenario.add_history(timeline=3, switches=[(1, 2), (2, 5)])

        self.assertDiverged(scenario, "min WAL", 5)

    def test_timeline_from_another_ancestor(self):
        """Timeline 3 comes from timeline 1, not from timeline 2 where the backups are."""
        scenario = Scenario()
        scenario.add_archives(timeline=2, first=10, last=40)
        scenario.add_archives(timeline=3, first=8, last=12)
        scenario.add_history(timeline=3, switches=[(1, 8)])
        scenario.add_backup("full", start=20, stop=21, timeline=2)

        result = self.check(scenario, "--service=archives")
        self.assertStatus(result, "CRITICAL", "00000002 boundary WAL not determined")

    def test_timeline_ids_with_a_gap(self):
        """Timeline 4 follows timeline 2: timeline 3 was created at another point, and abandoned.

        The plugin used to look for the end of timeline 3: "00000003 boundary WAL not determined".
        """
        scenario = Scenario()
        scenario.add_archives(timeline=2, first=10, last=20)
        scenario.add_archives(timeline=4, first=20, last=30)
        scenario.add_history(timeline=3, switches=[(1, 5), (2, 15)])
        scenario.add_history(timeline=4, switches=[(1, 5), (2, 20)])
        scenario.add_backup("full", start=12, stop=13, timeline=2)

        result = self.check(scenario, "--service=archives", "--output=json")
        self.assertStatus(result, "OK")
        self.assertEqual(result.json[0]["long_message"]["min_wal"], scenario.wal(2, 12))
        self.assertEqual(result.json[0]["long_message"]["max_wal"], scenario.wal(4, 30))

        # A segment missing on each timeline is noticed
        for timeline, number in ((2, 17), (4, 25)):
            with self.subTest(timeline=timeline):
                missing = scenario.wal(timeline, number)
                broken = Scenario()
                broken.add_archives(timeline=2, first=10, last=20, skip=[17] if timeline == 2 else [])
                broken.add_archives(timeline=4, first=20, last=30, skip=[25] if timeline == 4 else [])
                broken.add_history(timeline=4, switches=[(1, 5), (2, 20)])
                broken.add_backup("full", start=12, stop=13, timeline=2)

                result = self.check(broken, "--service=archives")
                self.assertStatus(result, "CRITICAL", f"1 missing file(s) ({missing} / {missing})")

    def test_history_file_with_a_timeline_twice(self):
        """A history file which makes no sense does not keep the plugin busy forever: its last lines win."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=10, last=20)
        scenario.add_archives(timeline=3, first=20, last=30)
        scenario.add_history(timeline=3, switches=[(1, 20), (2, 25), (1, 30)])
        scenario.add_backup("full", start=12, stop=13)

        # Timeline 1 is expected up to segment 30
        result = self.check(scenario, "--service=archives")
        self.assertStatus(result, "CRITICAL", "wrong sequence, 9 missing file(s)")


class StanzaUpgradeTest(PluginTestCase):
    """After a PostgreSQL major upgrade and `pgbackrest stanza-upgrade`, only the new version is checked."""

    def scenario(self):
        """PostgreSQL 18, with a full backup and a WAL segment missing after it."""
        scenario = Scenario(pg_version="18")
        scenario.add_archives(timeline=1, first=10, last=20, age=90000, skip=[15])
        scenario.add_backup("full", start=10, stop=10, age=86400)
        return scenario

    def test_previous_version_is_ignored(self):
        scenario = self.scenario()
        self.assertStatus(self.check(scenario, "--service=archives"), "CRITICAL", "1 missing file(s)")

        # The upgraded instance starts again from the first WAL segments
        scenario.upgrade("19")
        scenario.add_archives(timeline=1, first=1, last=8, age=120)
        scenario.add_backup("full", start=3, stop=3, age=3600)

        result = self.check(scenario, "--service=archives", "--debug")
        self.assertStatus(result, "OK", debug=True)
        self.assertIn("DEBUG: ignoring archives for db id 1 in repo 1\n", result.stderr)
        self.assertIn("DEBUG: repo1, archives_dir: archive/demo/19-2\n", result.stderr)
        self.assertNotIn("archive/demo/18-1", result.stderr)

        result = self.check(scenario, "--service=archives", "--output=json")
        self.assertStatus(result, "OK")
        self.assertEqual(result.json[0]["long_message"]["num_unique_archives"], "6")
        self.assertEqual(result.json[0]["long_message"]["oldest_bck_archive_start"], scenario.wal(1, 3))

    def test_databases_listed_in_any_order(self):
        """The current database is the one with the highest id, wherever `pgbackrest info` lists it."""
        scenario = self.scenario()
        scenario.upgrade("19")
        scenario.add_archives(timeline=1, first=1, last=8, age=120)
        scenario.add_backup("full", start=3, stop=3, age=3600)

        info = scenario.info()
        info[0]["db"].reverse()
        self.assertEqual([database["id"] for database in info[0]["db"]], [2, 1])
        scenario.raw["info"] = (json.dumps(info), 0)

        result = self.check(scenario, "--service=archives", "--output=json")
        self.assertStatus(result, "OK")
        self.assertEqual(result.json[0]["long_message"]["num_unique_archives"], "6")
        self.assertStatus(self.check(scenario, "--service=retention"), "OK")

    def test_ten_databases(self):
        """After nine upgrades the database ids go from 1 to 10: they used to be compared as text, 9 winning."""
        scenario = Scenario(pg_version="10")

        for pg_version in range(11, 20):
            scenario.upgrade(str(pg_version))

        scenario.add_archives(timeline=1, first=1, last=8, age=120)
        scenario.add_backup("full", start=3, stop=3, age=3600)

        result = self.check(scenario, "--service=archives", "--debug")
        self.assertStatus(result, "OK", debug=True)
        self.assertIn("DEBUG: repo1, archives_dir: archive/demo/19-10\n", result.stderr)

    def upgraded_without_backup(self, skip=()):
        """Between stanza-upgrade and the first backup of the new version."""
        scenario = self.scenario()
        scenario.upgrade("19")
        scenario.add_archives(timeline=1, first=1, last=8, age=120, skip=skip)
        return scenario

    def test_no_backup_yet(self):
        """The archives of the new version are already checked, and nothing is said about backups.

        Perl used to warn about uninitialized values.
        """
        result = self.check(self.upgraded_without_backup(), "--service=archives")
        self.assertStatus(result, "OK", "8 unique WAL archived")
        self.assertEqual(result.stderr, "")

        result = self.check(self.upgraded_without_backup(), "--service=archives", "--output=json")
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            sorted(result.json[0]["long_message"]),
            [
                "archives_size",
                "latest_archive",
                "latest_archive_age",
                "max_wal",
                "min_wal",
                "num_unique_archives",
                "oldest_archive",
            ],
        )

    def test_missing_segment_without_backup(self):
        result = self.check(self.upgraded_without_backup(skip=[5]), "--service=archives")

        self.assertStatus(result, "CRITICAL", "wrong sequence, 1 missing file(s)")
        self.assertEqual(result.stderr, "")


class OrphanedArchivesTest(PluginTestCase):
    """--orphans: the WAL segments of a repository which are older than its oldest backup."""

    def scenario(self):
        """The first repository still has the segments 5 to 9, which no backup needs."""
        scenario = Scenario(repos=(1, 2))
        scenario.add_archives(timeline=1, first=5, last=20, repo=1)
        scenario.add_archives(timeline=1, first=10, last=20, repo=2)
        scenario.add_backup("full", start=10, stop=10, age=7200, repo=1)
        scenario.add_backup("full", start=10, stop=10, age=3600, repo=2)
        scenario.add_backup("incr", start=15, stop=15, age=1800, repo=1)
        return scenario

    def test_segments_older_than_the_oldest_backup(self):
        """They are reported for their repository, and only when asked for."""
        scenario = self.scenario()
        message = "repo1: WAL archives older than the oldest backup"

        self.assertStatus(self.check(scenario, "--service=archives"), "OK")

        result = self.check(scenario, "--service=archives", "--orphans")
        self.assertStatus(result, "WARNING")
        self.assertEqual(result.message, message)
        # The check itself is the same: the segments older than the backup are not counted
        self.assertEqual(result.perfdata["num_unique_archives"], "11")

        self.assertStatus(self.check(scenario, "--service=archives", "--orphans", "--repo=1"), "WARNING", message)
        self.assertStatus(self.check(scenario, "--service=archives", "--orphans", "--repo=2"), "OK")

    def test_with_extended_check(self):
        """--extended-check sees the same segments: they are counted, and reported once, for their repository."""
        scenario = self.scenario()

        result = self.check(scenario, "--service=archives", "--extended-check")
        self.assertStatus(result, "WARNING")
        self.assertEqual(result.message, "min WAL is not the oldest archive")

        result = self.check(scenario, "--service=archives", "--extended-check", "--orphans")
        self.assertStatus(result, "WARNING")
        self.assertEqual(result.message, "repo1: WAL archives older than the oldest backup")
        self.assertEqual(result.perfdata["num_unique_archives"], "16")

    def test_extended_check_keeps_its_warning(self):
        """What --orphans does not report, --extended-check still does: the lock held, a repository without backup."""
        arguments = ["--service=archives", "--extended-check", "--orphans"]
        message = "min WAL is not the oldest archive"

        scenario = self.scenario()
        scenario.backup_lock = {"held": True}
        self.assertStatus(self.check(scenario, *arguments), "WARNING", message)

        scenario = Scenario(repos=(1, 2))
        scenario.add_archives(timeline=1, first=10, last=20, repo=1)
        scenario.add_archives(timeline=1, first=5, last=20, repo=2)
        scenario.add_backup("full", start=10, stop=10, age=7200, repo=1)
        result = self.check(scenario, *arguments)
        self.assertStatus(result, "WARNING")
        self.assertEqual(result.message, message)

        # Both warnings when the first repository has older segments of its own, which --orphans reports
        scenario.add_archives(timeline=1, first=7, last=9, repo=1)
        result = self.check(scenario, *arguments)
        self.assertStatus(result, "WARNING")
        self.assertEqual(result.message, f"{message}, repo1: WAL archives older than the oldest backup")

    def test_no_backup_to_compare_with(self):
        """An offline backup has no WAL position: there is no oldest backup the segments could be older than."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=5, last=20)
        scenario.add_backup("full", start=None, stop=None)

        self.assertStatus(self.check(scenario, "--service=archives", "--orphans"), "OK")

    def test_backup_or_expire_running(self):
        """Nothing is reported while the lock is held: expire may be removing the segments right now."""
        scenario = self.scenario()
        scenario.backup_lock = {"held": True}

        self.assertStatus(self.check(scenario, "--service=archives", "--orphans"), "OK")

    def test_alert_first(self):
        """A segment a backup needs is missing: still CRITICAL, without a word about the older ones."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=5, last=20, skip=[15])
        scenario.add_backup("full", start=10, stop=10, age=7200)
        scenario.add_backup("incr", start=15, stop=15, age=1800)

        result = self.check(scenario, "--service=archives", "--orphans")
        self.assertStatus(result, "CRITICAL", "missing file(s)")
        self.assertNotIn("older than", result.message)


class FromLatestBackupTest(PluginTestCase):
    """--from-latest-backup: the check starts at the latest backup, and what comes before is not listed.

    The segments of a log are in one directory of the repository, named after the timeline and the log: 256 of them
    with the default 16MB segments. Here the segments 200 to 1100 are spread over five directories.
    """

    def scenario(self, skip=(), **options):
        """A full backup in the first directory and a differential one, the latest, in the third directory."""
        scenario = Scenario(**options)
        scenario.add_archives(timeline=1, first=200, last=1100, skip=skip)
        scenario.add_backup("full", start=210, stop=211, age=7200)
        scenario.add_backup("diff", start=600, stop=601, age=3600)
        return scenario

    def archives(self, scenario, *arguments):
        """Run the service: return its result and what it listed in the repositories.

        A listing is given as "repo1:" followed by the path, and by "/**" when it is recursive.
        """
        with tempfile.TemporaryDirectory() as directory:
            log = os.path.join(directory, "commands.log")
            result = self.check(scenario, "--service=archives", *arguments, env={"FAKE_PGBACKREST_LOG": log})

            with open(log) as file:
                commands = [json.loads(line) for line in file]

        listed = []

        for command in commands:
            if command[0] == "repo-ls":
                options = [argument for argument in command[1:] if argument.startswith("--")]
                path = next(argument for argument in command[1:] if argument not in options)
                repo = next(option for option in options if option.startswith("--repo=")).replace("--repo=", "repo")
                listed.append(f"{repo}:{path}" + ("/**" if "--recurse" in options else ""))

        # The history files which were read
        self.history = [command[2] for command in commands if command[0] == "repo-get"]

        return result, listed

    def directories(self, scenario, *names, repo=1):
        """What is listed to check these directories: the directory of the archives, then each of them."""
        top = f"repo{repo}:{scenario.archive_path}"
        return [top, *(f"{top}/{name}" for name in names)]

    def test_older_backups_and_archives_are_left_out(self):
        """A segment missing before the latest backup is a warning of the whole check, and not of this one."""
        scenario = self.scenario(skip=[300])

        result, listed = self.archives(scenario)
        self.assertStatus(result, "WARNING", "wrong sequence, 1 missing file(s)")
        self.assertEqual(result.perfdata["num_unique_archives"], "890")
        # Without the option, everything is listed at once
        self.assertEqual(listed, [f"repo1:{scenario.archive_path}/**"])

        result, listed = self.archives(scenario, "--from-latest-backup")
        self.assertStatus(result, "OK", "501 unique WAL archived")
        self.assertEqual(result.perfdata["num_unique_archives"], "501")
        self.assertEqual(result.perfdata["archives_size"], f"{501 * 1024}B")
        self.assertEqual(listed, self.directories(scenario, "0000000100000002", "0000000100000003", "0000000100000004"))

    def test_details(self):
        """The check goes from the segment where the latest backup started: the details are about that range."""
        scenario = self.scenario()
        result, _ = self.archives(scenario, "--from-latest-backup", "--output=json")
        self.assertStatus(result, "OK")
        details = result.json[0]["long_message"]

        self.assertEqual(details["min_wal"], scenario.wal(1, 600))
        self.assertEqual(details["max_wal"], scenario.wal(1, 1100))
        self.assertEqual(details["oldest_archive"], scenario.wal(1, 600))
        self.assertEqual(details["latest_archive"], scenario.wal(1, 1100))
        self.assertEqual(details["num_unique_archives"], "501")
        self.assertEqual(details["archives_size"], "501KB")
        self.assertEqual(details["latest_bck"], scenario.backups[1]["label"])
        self.assertEqual(details["latest_bck_archive_start"], scenario.wal(1, 600))
        # The oldest backup is still the one pgBackRest reports, which is not checked
        self.assertEqual(details["oldest_bck"], scenario.backups[0]["label"])
        self.assertEqual(details["oldest_bck_archive_start"], scenario.wal(1, 210))

    def test_same_result_as_with_the_latest_backup_alone(self):
        """The result is the one of a repository which only holds the latest backup and what was archived since."""
        for skip in ((), (700,)):
            with self.subTest(skip=skip):
                alone = Scenario()
                alone.add_archives(timeline=1, first=600, last=1100, skip=skip)
                alone.add_backup("full", start=600, stop=601, age=3600)

                result, _ = self.archives(self.scenario(skip=skip), "--from-latest-backup")
                expected, _ = self.archives(alone)
                self.assertEqual(result.stdout, expected.stdout)
                self.assertEqual(result.stderr, "")

    def test_missing_segments(self):
        """Every segment missing since the latest backup started is critical."""
        for skip, count in (([700], 1), ([601], 1), (range(768, 1024), 256)):
            with self.subTest(skip=skip):
                scenario = self.scenario(skip=skip)
                result, _ = self.archives(scenario, "--from-latest-backup")
                missing = f"({scenario.wal(1, skip[0])} / {scenario.wal(1, skip[-1])})"

                self.assertStatus(result, "CRITICAL")
                self.assertEqual(result.message, f"wrong sequence, {count} missing file(s) {missing}")

    def test_segment_where_the_latest_backup_started_is_missing(self):
        scenario = self.scenario(skip=[600])
        result, _ = self.archives(scenario, "--from-latest-backup")

        self.assertStatus(result, "CRITICAL")
        self.assertEqual(result.message, f"min WAL not found: {scenario.wal(1, 600)}")

    def test_directories_after_the_latest_archive(self):
        """A directory which came after `pgbackrest info` gave the latest segment is not listed either."""
        scenario = self.scenario()
        scenario.archive_range[1] = (scenario.wal(1, 200), scenario.wal(1, 1000))

        result, listed = self.archives(scenario, "--from-latest-backup", "--debug")
        self.assertStatus(result, "OK", "401 unique WAL archived", debug=True)
        self.assertEqual(listed, self.directories(scenario, "0000000100000002", "0000000100000003"))

        for name in ("0000000100000000", "0000000100000001", "0000000100000004"):
            with self.subTest(name=name):
                self.assertIn(f"DEBUG: repo1, directory not listed: {scenario.archive_path}/{name}\n", result.stderr)

    def test_wal_segment_size(self):
        """The directory of a segment does not depend on the segment size: with 1GB segments it holds four of them."""
        scenario = Scenario(segment_size_mb=1024)
        scenario.add_archives(timeline=1, first=10, last=30)
        scenario.add_backup("full", start=10, stop=10, age=7200)
        scenario.add_backup("full", start=22, stop=22, age=3600)

        result, listed = self.archives(scenario, "--from-latest-backup", "--wal-segsize=1GB")
        self.assertStatus(result, "OK", "9 unique WAL archived")
        self.assertEqual(listed, self.directories(scenario, "0000000100000005", "0000000100000006", "0000000100000007"))

    def test_no_backup_to_start_from(self):
        """Without a backup with a WAL position for the current database, the check is the one without the option.

        This is a new stanza, a stanza which was upgraded, or one with offline backups only: every archived segment
        is checked, and listed as without the option.
        """
        new = Scenario()
        new.add_archives(timeline=1, first=200, last=300)

        upgraded = self.scenario(pg_version="18")
        upgraded.upgrade("19")
        upgraded.add_archives(timeline=1, first=1, last=300, skip=[150])

        offline = Scenario()
        offline.add_archives(timeline=1, first=200, last=300)
        offline.add_backup("full", start=None, stop=None)

        for name, scenario, status in (
            ("new", new, "OK"),
            ("upgraded", upgraded, "CRITICAL"),
            ("offline", offline, "OK"),
        ):
            with self.subTest(scenario=name):
                expected, expected_listed = self.archives(scenario)
                result, listed = self.archives(scenario, "--from-latest-backup")

                self.assertStatus(result, status)
                self.assertEqual(result.stdout, expected.stdout)
                self.assertEqual(listed, expected_listed)
                self.assertEqual(listed, [f"repo1:{scenario.archive_path}/**"])

    def test_latest_backup_is_offline(self):
        """An offline backup has no WAL position: the check starts at the latest backup which has one."""
        scenario = self.scenario()
        scenario.add_backup("full", start=None, stop=None, age=1800)

        result, listed = self.archives(scenario, "--from-latest-backup", "--output=json")
        self.assertStatus(result, "OK")
        self.assertEqual(result.json[0]["long_message"]["min_wal"], scenario.wal(1, 600))
        self.assertEqual(result.json[0]["long_message"]["latest_bck"], scenario.backups[1]["label"])
        self.assertEqual(
            listed[1:], self.directories(scenario, "0000000100000002", "0000000100000003", "0000000100000004")[1:]
        )

    def test_orphans(self):
        """--orphans compares what `pgbackrest info` reports: its warning is the same, and nothing more is listed."""
        scenario = self.scenario()
        message = "repo1: WAL archives older than the oldest backup"

        result, _ = self.archives(scenario, "--orphans")
        self.assertStatus(result, "WARNING")
        self.assertEqual(result.message, message)

        result, listed = self.archives(scenario, "--from-latest-backup", "--orphans")
        self.assertStatus(result, "WARNING")
        self.assertEqual(result.message, message)
        self.assertEqual(result.perfdata["num_unique_archives"], "501")
        self.assertEqual(listed, self.directories(scenario, "0000000100000002", "0000000100000003", "0000000100000004"))

    def test_max_archives_check_number(self):
        """The limit is about the segments to check: the ones since the latest backup."""
        scenario = self.scenario()

        result, _ = self.archives(scenario, "--max-archives-check-number=600")
        self.assertStatus(result, "UNKNOWN", "max-archives-check-number limit exceeded")

        result, _ = self.archives(scenario, "--from-latest-backup", "--max-archives-check-number=600")
        self.assertStatus(result, "OK", "501 unique WAL archived")

    def promoted(self, switch, skip=(), backup_timeline=1):
        """Timeline 2 started in segment `switch`, before or after the latest backup which starts in segment 600."""
        scenario = Scenario()
        scenario.add_archives(timeline=1, first=200, last=switch)
        scenario.add_archives(timeline=2, first=switch, last=900, skip=skip)
        scenario.add_history(timeline=2, switches=[(1, switch)])
        scenario.add_backup("full", start=210, stop=211, age=7200)
        scenario.add_backup("diff", start=600, stop=601, age=3600, timeline=backup_timeline)
        return scenario

    def test_timeline_switch_after_the_latest_backup(self):
        """The latest archive is on a later timeline than the latest backup: the history file tells the way.

        The directories of both timelines are listed from the log of the backup on.
        """
        scenario = self.promoted(switch=700)
        result, listed = self.archives(scenario, "--from-latest-backup")

        # Segments 600 to 700 of timeline 1, where it ended, and 700 to 900 of timeline 2
        self.assertStatus(result, "OK", "302 unique WAL archived")
        self.assertEqual(listed, self.directories(scenario, "0000000100000002", "0000000200000002", "0000000200000003"))
        self.assertEqual(self.history, [f"{scenario.archive_path}/00000002.history"])

        missing = scenario.wal(2, 800)
        result, _ = self.archives(self.promoted(switch=700, skip=[800]), "--from-latest-backup")
        self.assertStatus(result, "CRITICAL", f"wrong sequence, 1 missing file(s) ({missing} / {missing})")

    def test_timeline_switch_before_the_latest_backup(self):
        """The previous timeline is not part of the check: its directories are not listed, its history is not read."""
        scenario = self.promoted(switch=400, backup_timeline=2)

        result, _ = self.archives(scenario)
        self.assertStatus(result, "OK")
        self.assertEqual(self.history, [f"{scenario.archive_path}/00000002.history"])

        result, listed = self.archives(scenario, "--from-latest-backup")
        self.assertStatus(result, "OK", "301 unique WAL archived")
        self.assertEqual(listed, self.directories(scenario, "0000000200000002", "0000000200000003"))
        self.assertEqual(self.history, [])

    def test_timeline_which_forked_before_the_latest_backup(self):
        """Archives on a timeline the latest backup cannot reach are an alert, as without the option."""
        scenario = Scenario()
        scenario.add_archives(timeline=2, first=200, last=900)
        scenario.add_archives(timeline=3, first=300, last=302)
        scenario.add_history(timeline=3, switches=[(1, 5), (2, 300)])
        scenario.add_backup("full", start=210, stop=211, timeline=2, age=7200)
        scenario.add_backup("diff", start=600, stop=601, timeline=2, age=3600)

        result, _ = self.archives(scenario)
        expected = (
            "latest backup is on timeline 2, but WAL archives exist on timeline 3 which forked before it"
            f" (at {scenario.wal(2, 300)})"
        )
        self.assertStatus(result, "CRITICAL")
        self.assertEqual(result.message, expected)

        result, _ = self.archives(scenario, "--from-latest-backup")
        self.assertStatus(result, "CRITICAL")
        self.assertEqual(result.message, expected)

    def test_timeline_unknown_to_the_history_file(self):
        """The latest timeline does not come from the one of the latest backup: an alert, as without the option."""
        scenario = Scenario()
        scenario.add_archives(timeline=2, first=200, last=900)
        scenario.add_archives(timeline=3, first=100, last=102)
        scenario.add_history(timeline=3, switches=[(1, 100)])
        scenario.add_backup("full", start=210, stop=211, timeline=2, age=7200)
        scenario.add_backup("diff", start=600, stop=601, timeline=2, age=3600)

        result, _ = self.archives(scenario, "--from-latest-backup")
        self.assertStatus(result, "CRITICAL")
        self.assertEqual(result.message, "00000002 boundary WAL not determined")

    def test_older_backup_on_an_abandoned_timeline(self):
        """The alert about an older backup which the latest timeline left behind is for the whole check."""
        scenario = Scenario()
        scenario.add_archives(timeline=2, first=200, last=700)
        scenario.add_archives(timeline=3, first=500, last=800)
        scenario.add_history(timeline=3, switches=[(1, 5), (2, 500)])
        scenario.add_backup("full", start=600, stop=601, timeline=2, age=7200)
        scenario.add_backup("full", start=510, stop=511, timeline=3, age=3600)

        result, _ = self.archives(scenario)
        self.assertStatus(result, "CRITICAL", "oldest backup is on timeline 2, but WAL archives exist on timeline 3")

        result, listed = self.archives(scenario, "--from-latest-backup")
        self.assertStatus(result, "OK", "291 unique WAL archived")
        self.assertEqual(listed, self.directories(scenario, "0000000300000001", "0000000300000002", "0000000300000003"))

    def repositories(self):
        """Two repositories with the same archives but one segment each, and their own backups.

        The latest backup is in the second repository. The segment missing there comes before it.
        """
        scenario = Scenario(repos=(1, 2))
        scenario.add_archives(timeline=1, first=200, last=1100, repo=1, skip=[700])
        scenario.add_archives(timeline=1, first=200, last=1100, repo=2, skip=[500])
        scenario.add_backup("full", start=210, stop=211, age=14400, repo=1)
        scenario.add_backup("diff", start=400, stop=401, age=10800, repo=1)
        scenario.add_backup("full", start=300, stop=301, age=9000, repo=2)
        scenario.add_backup("full", start=600, stop=601, age=3600, repo=2)
        return scenario

    def test_several_repositories(self):
        """Without --repo the check starts at the latest backup of all the repositories, and lists each of them.

        A segment has to be in one of them, as without the option.
        """
        scenario = self.repositories()
        result, listed = self.archives(scenario, "--from-latest-backup", "--output=json")
        names = ("0000000100000002", "0000000100000003", "0000000100000004")

        self.assertStatus(result, "OK")
        self.assertEqual(result.json[0]["long_message"]["min_wal"], scenario.wal(1, 600))
        self.assertEqual(result.json[0]["long_message"]["num_unique_archives"], "501")
        self.assertEqual(
            listed, self.directories(scenario, *names, repo=1) + self.directories(scenario, *names, repo=2)
        )

    def test_one_repository(self):
        """With --repo the check starts at the latest backup of that repository, the only one which is listed."""
        scenario = self.repositories()

        result, listed = self.archives(scenario, "--from-latest-backup", "--repo=1")
        missing = scenario.wal(1, 700)
        self.assertStatus(result, "CRITICAL", f"wrong sequence, 1 missing file(s) ({missing} / {missing})")
        self.assertEqual(
            listed,
            self.directories(
                scenario, "0000000100000001", "0000000100000002", "0000000100000003", "0000000100000004", repo=1
            ),
        )

        result, _ = self.archives(scenario, "--repo=2")
        self.assertStatus(result, "WARNING", "wrong sequence, 1 missing file(s)")

        result, listed = self.archives(scenario, "--from-latest-backup", "--repo=2", "--output=json")
        self.assertStatus(result, "OK")
        self.assertEqual(result.json[0]["long_message"]["min_wal"], scenario.wal(1, 600))
        self.assertEqual(
            listed, self.directories(scenario, "0000000100000002", "0000000100000003", "0000000100000004", repo=2)
        )

    def test_repository_without_archive(self):
        """A repository without any WAL segment of the current database is not listed."""
        scenario = Scenario(repos=(1, 2))
        scenario.add_archives(timeline=1, first=200, last=700, repo=2)
        scenario.add_backup("full", start=210, stop=211, age=7200, repo=2)
        scenario.add_backup("full", start=600, stop=601, age=3600, repo=1)

        result, listed = self.archives(scenario, "--from-latest-backup")
        self.assertStatus(result, "OK", "101 unique WAL archived")
        self.assertEqual(listed, self.directories(scenario, "0000000100000002", repo=2))

        result, listed = self.archives(scenario, "--from-latest-backup", "--repo=1")
        self.assertStatus(result, "UNKNOWN", "no archived WAL found")
        self.assertEqual(listed, [])
