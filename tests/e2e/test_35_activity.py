"""Backups and WAL archiving while pgbench writes to the primary.

The pgbench tables are loaded, then a backup of each type is taken while pgbench runs. The timeline test continues with
a point-in-time recovery under the same activity.

The duration of each pgbench run and the size of the tables are set with `tests/run.py test --activity-time` and
`--activity-scale`.
"""

from concurrent.futures import ThreadPoolExecutor

from e2e.base import ACTIVITY_SCALE, ClusterTestCase
from harness.cluster import BENCH_DATABASE


class ActivityTest(ClusterTestCase):
    def current_segment(self):
        return self.cluster.psql("SELECT pg_walfile_name(pg_current_wal_lsn())")

    def assertArchived(self, segment):
        """The archives service is OK and has seen the WAL segments up to this one, in repo1 and in all of them."""
        for arguments in ([*self.repo1], []):
            with self.subTest(arguments=arguments):
                result = self.check("--service=archives", "--output=json", *arguments)

                self.assertEqual(result.rc, 0, result)
                self.assertGreaterEqual(result.json[0]["long_message"]["max_wal"], segment, result)

    def test_1_load(self):
        """Loading the pgbench tables fills several WAL segments, which are all archived."""
        cluster = self.cluster

        cluster.pgbench_init(ACTIVITY_SCALE)
        segment = self.current_segment()
        cluster.switch_wal()

        self.assertArchived(segment)

    def test_2_backups_under_load(self):
        """A full, a differential and an incremental backup, each taken while pgbench is running.

        With --backup-standby, the data files are copied from the standby while it replays that activity.
        """
        cluster = self.cluster
        types = ["full", "diff", "incr"]

        for backup_type in types:
            with ThreadPoolExecutor(max_workers=1) as executor:
                load = executor.submit(self.activity)
                output = self.backup(backup_type)
                # Raises when pgbench failed
                load.result()

            if cluster.config.backup_standby:
                self.assertIn("replay on the standby reached", output, "the backup did not use the standby")

        segment = self.current_segment()
        cluster.switch_wal()
        backups = self.backups()[-3:]

        self.assertEqual([backup["type"] for backup in backups], types)
        self.assertFalse([backup["label"] for backup in backups if backup.get("error")], "backups with errors")
        self.assertArchived(segment)

        result = self.check("--service=retention", "--retention-full=1", *self.repo1)
        self.assertStatus(result, "OK")
        self.assertEqual(result.perfdata["latest_bck"], backups[-1]["label"], result)

        for host in cluster.hosts:
            with self.subTest(host=host):
                self.assertStatus(self.check("--service=archives", host=host), "OK")

    def test_3_standby_in_sync(self):
        """The standby has replayed all the transactions of pgbench."""
        cluster = self.cluster
        query = "SELECT count(*), sum(delta) FROM pgbench_history"

        cluster.wait_for_replay()
        primary = cluster.psql(query, database=BENCH_DATABASE)

        self.assertNotEqual(primary.split("|")[0], "0", "pgbench did not run any transaction")
        self.assertEqual(cluster.psql(query, host="pg2", database=BENCH_DATABASE), primary)

        if cluster.config.tde:
            for host in cluster.pg_hosts:
                with self.subTest(host=host):
                    encrypted = cluster.psql(
                        "SELECT pg_tde_is_encrypted('pgbench_accounts')", host=host, database=BENCH_DATABASE
                    )
                    self.assertEqual(encrypted, "t", "the pgbench tables are not encrypted by pg_tde")
