"""A backup taken while PostgreSQL is stopped: it has no WAL position."""

from e2e.base import ClusterTestCase


class OfflineBackupTest(ClusterTestCase):
    def test_offline_backup(self):
        """The archives service leaves an offline backup out, and the retention service counts it.

        The backup is removed at the end: the next tests expect every backup to have a WAL position.
        """
        if self.plugin_version() < (2, 5):
            self.skipTest("check_pgbackrest older than 2.5 takes an offline backup for a missing WAL segment")

        cluster = self.cluster
        cluster.pg_stop("pg1")

        try:
            cluster.pgbackrest("backup --type=full --repo=1 --no-online")
        finally:
            cluster.pg_start("pg1")
            cluster.wait_for_standby()

        offline = self.backups(repo=1)[-1]
        self.addCleanup(cluster.pgbackrest, f"expire --repo=1 --set={offline['label']}")

        # pgBackRest gives no WAL position for it
        self.assertEqual(offline["archive"], {"start": None, "stop": None})

        online = [backup for backup in self.backups(repo=1, current=True) if backup["archive"]["start"]]
        cluster.switch_wal()

        result = self.check("--service=archives", "--output=json", *self.repo1)
        self.assertEqual((result.rc, result.stderr), (0, ""), result)
        details = result.json[0]["long_message"]
        self.assertEqual(details["latest_bck"], online[-1]["label"], result)
        self.assertEqual(details["latest_bck_archive_start"], online[-1]["archive"]["start"], result)
        self.assertEqual(details["oldest_bck"], online[0]["label"], result)

        result = self.check("--service=retention", *self.repo1)
        self.assertStatus(result, "OK")
        self.assertEqual(result.perfdata["latest_bck"], offline["label"], result)
