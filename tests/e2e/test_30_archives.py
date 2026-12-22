"""The archives service: continuity and age of the archived WAL segments."""

import json
import re
import time

from e2e.base import ClusterTestCase


class ArchivesTest(ClusterTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cluster.switch_wal(2)

    def archive_info(self):
        """WAL archive of repo1 for the current PostgreSQL version, as reported by `pgbackrest info`."""
        return [item for item in self.cluster.info()["archive"] if item["database"]["repo-key"] == 1][-1]

    def test_ok(self):
        result = self.check("--service=archives", *self.repo1)

        self.assertStatus(result, "OK", "unique WAL archived, latest archived since")
        self.assertGreaterEqual(int(result.perfdata["num_unique_archives"]), 2, result)

    def test_archives_size(self):
        """archives_size is the space used in the repository by the WAL segments the service counted."""
        if self.plugin_version() < (2, 5):
            self.skipTest("the size of the archives came with check_pgbackrest 2.5")

        cluster = self.cluster
        details = self.check("--service=archives", "--output=json", *self.repo1).json[0]["long_message"]
        result = self.check("--service=archives", *self.repo1)
        self.assertStatus(result, "OK")

        directory = f"archive/{cluster.config.stanza}/{self.archive_info()['id']}"
        command = f"pgbackrest repo-ls --repo=1 --recurse --output=json {directory}"
        listing = json.loads(cluster.sh(cluster.backup_host, command).stdout)
        sizes = [
            file["size"]
            for path, file in listing.items()
            if re.match(r"^[0-9A-F]{16}/[0-9A-F]{24}-", path)
            and details["min_wal"] <= path[17:41] <= details["max_wal"]
        ]

        self.assertEqual(result.perfdata["num_unique_archives"], str(len(sizes)), result)
        self.assertEqual(result.perfdata["archives_size"], f"{sum(sizes)}B", result)

    def test_boundaries(self):
        """The check starts at the oldest backup and ends at the latest archived WAL segment."""
        details = self.check("--service=archives", "--output=json", *self.repo1).json[0]["long_message"]
        backups = self.backups(repo=1, current=True)

        self.assertEqual(details["min_wal"], backups[0]["archive"]["start"])
        self.assertEqual(details["oldest_bck_archive_start"], backups[0]["archive"]["start"])
        self.assertEqual(details["latest_bck_archive_start"], backups[-1]["archive"]["start"])
        self.assertGreaterEqual(details["max_wal"], self.archive_info()["max"])

    def test_from_every_host(self):
        for host in self.cluster.hosts:
            with self.subTest(host=host):
                self.assertStatus(self.check("--service=archives", *self.repo1, host=host), "OK")

    def test_extended_check(self):
        """With --extended-check, WAL segments older than the oldest backup are looked at too, and reported."""
        result = self.check("--service=archives", "--extended-check", *self.repo1)

        if self.archive_info()["min"] < self.backups(repo=1, current=True)[0]["archive"]["start"]:
            self.assertStatus(result, "WARNING", "min WAL is not the oldest archive")
        else:
            self.assertStatus(result, "OK")

    def test_orphans(self):
        """With --orphans, WAL segments older than the oldest backup are reported.

        A new stanza has some: pgBackRest keeps what was archived before the first backup until its archives expire.
        """
        if self.plugin_version() < (2, 5):
            self.skipTest("--orphans came with check_pgbackrest 2.5")

        result = self.check("--service=archives", "--orphans", *self.repo1)
        oldest_start = min(backup["archive"]["start"] for backup in self.backups(repo=1, current=True))

        if self.archive_info()["min"] < oldest_start:
            self.assertStatus(result, "WARNING", "repo1: WAL archives older than the oldest backup")
        else:
            self.assertStatus(result, "OK")

    def test_from_latest_backup(self):
        """With --from-latest-backup, the check starts at the latest backup and lists the directories from there on."""
        if self.plugin_version() < (2, 6):
            self.skipTest("--from-latest-backup came with check_pgbackrest 2.6")

        cluster = self.cluster
        # A backup taken offline has no WAL position
        latest = [backup for backup in self.backups(repo=1, current=True) if backup["archive"]["start"]][-1]

        result = self.check("--service=archives", "--from-latest-backup", "--output=json", "--debug", *self.repo1)
        self.assertStatus(result, "OK", debug=True)
        details = result.json[0]["long_message"]
        self.assertEqual(details["min_wal"], latest["archive"]["start"])
        self.assertEqual(details["oldest_archive"], latest["archive"]["start"])
        self.assertEqual(details["latest_bck"], latest["label"])

        # One listing of the directory of the archives, then one for each directory of WAL segments
        directory = f"archive/{cluster.config.stanza}/{self.archive_info()['id']}"
        commands = [line for line in result.stderr.splitlines() if "pgBackRest ls command was" in line]
        listed = [re.search(rf" ({directory}\S*) ", command).group(1) for command in commands]
        self.assertEqual(listed[0], directory, result)
        self.assertGreaterEqual(len(listed), 2, result)
        self.assertEqual([command for command in commands if "--recurse" in command], [], result)

        for path in listed[1:]:
            with self.subTest(path=path):
                self.assertRegex(path, rf"^{directory}/[0-9A-F]{{16}}$")
                self.assertGreaterEqual(path[-16:], details["min_wal"][:16])
                self.assertLessEqual(path[-16:], details["max_wal"][:16])

        # The segments found are the ones a listing of everything holds for that range
        command = f"pgbackrest repo-ls --repo=1 --recurse --output=json {directory}"
        listing = json.loads(cluster.sh(cluster.backup_host, command).stdout)
        segments = [
            path
            for path in listing
            if re.match(r"^[0-9A-F]{16}/[0-9A-F]{24}-", path)
            and details["min_wal"] <= path[17:41] <= details["max_wal"]
        ]
        self.assertEqual(details["num_unique_archives"], str(len(segments)), result)

    def test_from_latest_backup_usage(self):
        """--from-latest-backup is refused with the other options which set what is checked."""
        if self.plugin_version() < (2, 6):
            self.skipTest("--from-latest-backup came with check_pgbackrest 2.6")

        for option in ("--extended-check", "--ignore-archived-after=1m", "--ignore-archived-before=1d"):
            with self.subTest(option=option):
                result = self.check("--service=archives", "--from-latest-backup", option, *self.repo1)
                self.assertEqual(result.rc, 127, result)
                self.assertIn('is not allowed with "from-latest-backup"', result.stderr)

    def test_ignore_archived_before(self):
        # Everything was archived more than a second ago
        time.sleep(2)
        result = self.check("--service=archives", "--ignore-archived-before=1s", *self.repo1)

        self.assertStatus(result, "UNKNOWN", "no archived WAL found")

    def test_ignore_archived_after(self):
        # Every segment the service looks at was archived after the oldest backup started
        age = int(time.time()) - self.backups(repo=1)[0]["timestamp"]["start"] + 3600
        result = self.check("--service=archives", f"--ignore-archived-after={age}s", *self.repo1)

        self.assertStatus(result, "UNKNOWN", "no archived WAL found")

    def test_latest_archive_age_alert(self):
        self.assertStatus(self.check("--service=archives", "--latest-archive-age-alert=1h", *self.repo1), "OK")

        time.sleep(2)
        result = self.check("--service=archives", "--latest-archive-age-alert=1s", *self.repo1)
        self.assertStatus(result, "CRITICAL", "latest_archive_age")
        self.assertIn("exceeded", result.message)

    def test_output_prtg(self):
        """The prtg output follows the rules of the PRTG manual, and carries the same numbers as the default one."""
        nagios = self.check("--service=archives", *self.repo1)
        result = self.check("--service=archives", "--output=prtg", *self.repo1)

        self.assertEqual(result.rc, 0, result)
        channels = result.prtg
        self.assertEqual(channels["status"], "0", result)
        self.assertEqual(channels["num_unique_archives"], nagios.perfdata["num_unique_archives"], result)

        if self.plugin_version() >= (2, 5):
            self.assertEqual(channels["archives_size"] + "B", nagios.perfdata["archives_size"], result)
