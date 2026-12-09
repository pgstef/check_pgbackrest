"""The retention service, from scenarios served by the fake pgbackrest command.

The plain cases (enough backups or not, too old, too young, in error) are in test_messages.py, with the whole line
the plugin prints for each.
"""

from unit.base import PluginTestCase
from unit.scenario import Scenario


def scenario_with_backups():
    """A full backup taken 3 hours ago, then a differential and an incremental one."""
    scenario = Scenario()
    scenario.add_archives(timeline=1, first=10, last=30)
    scenario.add_backup("full", start=10, stop=10, age=3 * 3600)
    scenario.add_backup("diff", start=15, stop=15, age=2 * 3600)
    scenario.add_backup("incr", start=20, stop=20, age=1 * 3600)
    return scenario


class RetentionTest(PluginTestCase):
    def test_interval_units(self):
        """Days, hours, minutes and seconds, in upper or lower case; a number without unit is in seconds.

        The latest backup is one hour old, and the check fails when its age reaches the limit. A value of zero used
        to end the interval: "0h 90m" was 0 second, and "1h0m1s" one hour.
        """
        scenario = scenario_with_backups()

        for interval, status in (
            ("3600", "CRITICAL"),
            ("3601", "OK"),
            ("3601s", "OK"),
            ("60m", "CRITICAL"),
            ("61m", "OK"),
            ("1h", "CRITICAL"),
            ("1h 1s", "OK"),
            ("1h1s", "OK"),
            ("1H1S", "OK"),
            ("59m 60", "CRITICAL"),
            ("59m 61", "OK"),
            ("1d", "OK"),
            ("0h 60m", "CRITICAL"),
            ("0h 61m", "OK"),
            ("0d 0h 61m", "OK"),
            ("1h0m0s", "CRITICAL"),
            ("1h0m1s", "OK"),
            ("0", "CRITICAL"),
        ):
            with self.subTest(interval=interval):
                result = self.check(scenario, "--service=retention", f"--retention-age={interval}")
                self.assertStatus(result, status)

    def test_latest_backup_and_space_used_across_repositories(self):
        """The latest backup is the latest of all the repositories, and backups_repo_size adds them all up.

        With --repo, only the backups of that repository count.
        """
        scenario = Scenario(repos=(1, 2))
        scenario.add_archives(timeline=1, first=10, last=30, repo=1)
        scenario.add_archives(timeline=1, first=10, last=30, repo=2)
        scenario.add_backup("full", start=10, stop=10, age=3 * 3600, repo=1)
        scenario.add_backup("full", start=15, stop=15, age=2 * 3600, repo=2, duration=20)
        scenario.add_backup("incr", start=20, stop=20, age=1 * 3600, repo=1, duration=30)

        for backup, size in zip(scenario.backups, (1000, 200, 30)):
            backup["info"]["repository"]["delta"] = size

        for arguments, duration, latest, total in (
            ((), "30s", "30B", "1230B"),
            (("--repo=1",), "30s", "30B", "1030B"),
            (("--repo=2",), "20s", "200B", "200B"),
        ):
            with self.subTest(arguments=arguments):
                result = self.check(scenario, "--service=retention", *arguments)

                self.assertStatus(result, "OK", "backups policy checks ok")
                self.assertEqual(result.perfdata["latest_bck_duration"], duration)
                self.assertEqual(result.perfdata["latest_bck_repo_size"], latest)
                self.assertEqual(result.perfdata["backups_repo_size"], total)

    def test_multiple_repositories(self):
        scenario = Scenario(repos=(1, 2))
        scenario.add_archives(timeline=1, first=10, last=20, repo=1)
        scenario.add_archives(timeline=1, first=10, last=20, repo=2)
        scenario.add_backup("full", start=10, stop=10, age=7200, repo=1)
        scenario.add_backup("full", start=12, stop=12, age=3600, repo=2)

        # Backups of all repositories are counted together, unless one is selected
        self.assertStatus(self.check(scenario, "--service=retention", "--retention-full=2"), "OK")
        self.assertStatus(self.check(scenario, "--service=retention", "--retention-full=2", "--repo=1"), "CRITICAL")
        self.assertStatus(self.check(scenario, "--service=retention", "--retention-full=1", "--repo=1"), "OK")

    def test_repository_keys_with_a_gap(self):
        """repo1 and repo3 are configured, without a repo2."""
        scenario = Scenario(repos=(1, 3))
        scenario.add_archives(timeline=1, first=10, last=20, repo=1)
        scenario.add_backup("full", start=10, stop=10, repo=1)
        scenario.add_backup("full", start=10, stop=10, repo=3)

        result = self.check(scenario, "--service=retention", "--retention-full=2")
        self.assertStatus(result, "OK")
        self.assertEqual(result.stderr, "")
        self.assertStatus(self.check(scenario, "--service=retention", "--retention-full=2", "--repo=3"), "CRITICAL")

    def test_no_backup_for_the_current_database(self):
        """After a stanza upgrade, the backups of the previous database cannot restore the current one."""
        scenario = Scenario(pg_version="18")
        scenario.add_archives(timeline=1, first=10, last=20)
        scenario.add_backup("full", start=10, stop=10, age=7200)
        self.assertStatus(self.check(scenario, "--service=retention", "--retention-full=1"), "OK")

        scenario.upgrade("19")
        result = self.check(scenario, "--service=retention", "--retention-full=1")
        self.assertStatus(result, "CRITICAL", "repo1: no backup for the current database")
        # The backups of the previous database are still counted
        self.assertEqual(result.perfdata["full"], "1")

        scenario.add_archives(timeline=1, first=1, last=8)
        scenario.add_backup("full", start=3, stop=3, age=3600)
        result = self.check(scenario, "--service=retention", "--retention-full=2")
        self.assertStatus(result, "OK")
        self.assertEqual(result.perfdata["full"], "2")

    def test_no_backup_for_the_current_database_in_one_repository(self):
        """Each repository needs its own backup of the current database."""
        scenario = Scenario(pg_version="18", repos=(1, 2))
        scenario.add_backup("full", start=10, stop=10, age=7200, repo=1)
        scenario.add_backup("full", start=12, stop=12, age=7000, repo=2)
        scenario.upgrade("19")
        scenario.add_backup("full", start=3, stop=3, age=3600, repo=1)

        result = self.check(scenario, "--service=retention")
        self.assertStatus(result, "CRITICAL")
        self.assertEqual(result.message, "repo2: no backup for the current database")
        self.assertStatus(self.check(scenario, "--service=retention", "--repo=1"), "OK")
        self.assertStatus(
            self.check(scenario, "--service=retention", "--repo=2"),
            "CRITICAL",
            "repo2: no backup for the current database",
        )


class OrphanedBackupsTest(PluginTestCase):
    """--orphans: the backup directories of a repository which `pgbackrest info` does not report."""

    def scenario(self):
        """Two backups in the first repository, taken 2 hours and 1 hour ago, and one in the second, 30 minutes ago."""
        scenario = Scenario(repos=(1, 2))

        for repo in scenario.repos:
            scenario.add_archives(timeline=1, first=10, last=30, repo=repo)
            # What every repository holds next to the directories of its backups
            scenario.files[str(repo)]["backup/demo/backup.info"] = {"type": "file", "size": 1024, "time": scenario.now}
            scenario.files[str(repo)]["backup/demo/backup.history/2026/a"] = {"type": "file", "size": 1, "time": 0}

        scenario.add_backup("full", start=10, stop=10, age=7200, repo=1)
        scenario.add_backup("incr", start=12, stop=12, age=3600, repo=1)
        scenario.add_backup("full", start=14, stop=14, age=1800, repo=2)
        return scenario

    def test_expired_backup_left_in_a_repository(self):
        """The directory is reported for its repository, and only when asked for."""
        scenario = self.scenario()
        orphan = scenario.add_backup_directory("full", age=86400, repo=2)
        message = f"repo2: backup {orphan} is not known to pgBackRest"

        self.assertStatus(self.check(scenario, "--service=retention"), "OK")
        self.assertStatus(self.check(scenario, "--service=retention", "--orphans"), "WARNING", message)
        self.assertStatus(self.check(scenario, "--service=retention", "--orphans", "--repo=1"), "OK")
        self.assertStatus(self.check(scenario, "--service=retention", "--orphans", "--repo=2"), "WARNING", message)

    def test_backup_known_in_another_repository(self):
        """Each repository is compared with its own backups: labels can be the same in two repositories."""
        scenario = self.scenario()
        orphan = scenario.add_backup_directory("full", age=7200, repo=2)
        self.assertEqual(orphan, scenario.backups[0]["label"])

        result = self.check(scenario, "--service=retention", "--orphans")
        self.assertStatus(result, "WARNING", f"repo2: backup {orphan} is not known to pgBackRest")
        self.assertNotIn("repo1", result.message)

    def test_several_directories(self):
        scenario = self.scenario()
        full = scenario.add_backup_directory("full", age=86400, repo=1)
        incr = f"{full}_20251231-180000I"
        scenario.files["1"][f"backup/demo/{incr}/backup.manifest"] = {"type": "file", "size": 1, "time": 0}

        result = self.check(scenario, "--service=retention", "--orphans")
        self.assertStatus(result, "WARNING")
        self.assertEqual(
            result.message,
            f"repo1: backup {full} is not known to pgBackRest, repo1: backup {incr} is not known to pgBackRest",
        )

    def test_directory_newer_than_the_latest_backup(self):
        """pgBackRest keeps the latest directory when it does not know it: a running backup, or one to resume."""
        for backup_type in ("full", "incr"):
            with self.subTest(backup_type=backup_type):
                scenario = self.scenario()
                scenario.add_backup_directory(backup_type, age=60, repo=1)

                self.assertStatus(self.check(scenario, "--service=retention", "--orphans"), "OK")

    def test_backup_or_expire_running(self):
        """Nothing is reported while the lock is held: expire may be removing the directory right now."""
        scenario = self.scenario()
        scenario.add_backup_directory("full", age=86400, repo=1)
        scenario.backup_lock = {"held": True}

        result = self.check(scenario, "--service=retention", "--orphans")
        self.assertStatus(result, "OK", "backups policy checks ok, backup or expire in progress")

    def test_alert_first(self):
        """A CRITICAL result is not turned into a WARNING one, and does not tell about these directories."""
        scenario = self.scenario()
        scenario.add_backup_directory("full", age=86400, repo=1)

        result = self.check(scenario, "--service=retention", "--orphans", "--retention-full=5")
        self.assertStatus(result, "CRITICAL", "not enough full backups")
        self.assertNotIn("not known", result.message)
