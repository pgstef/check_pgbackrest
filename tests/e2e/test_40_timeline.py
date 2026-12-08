"""WAL archives spread over two timelines, after a point-in-time recovery of the primary.

pgbench writes to the primary before and after each step.
"""

from e2e.base import ClusterTestCase
from harness.cluster import BENCH_DATABASE


class TimelineTest(ClusterTestCase):
    def timeline(self):
        return int(self.cluster.psql("SELECT timeline_id FROM pg_control_checkpoint()"))

    def transactions(self, host="pg1"):
        """Number of transactions pgbench has run, as seen by a host."""
        return int(self.cluster.psql("SELECT count(*) FROM pgbench_history", host=host, database=BENCH_DATABASE))

    def test_timeline_switch(self):
        cluster = self.cluster
        timeline = self.timeline()
        restore_point = f"before_timeline_{timeline + 1}"

        # Some activity to keep, a restore point, and some activity the recovery must leave out
        self.activity()
        kept = self.transactions()
        cluster.psql(f"SELECT pg_create_restore_point('{restore_point}')")
        self.activity()
        self.assertGreater(self.transactions(), kept)
        cluster.switch_wal()

        # Restore the primary to the restore point: PostgreSQL then continues on a new timeline
        cluster.pg_stop("pg2")
        cluster.pg_stop("pg1")
        cluster.pgbackrest(f"restore --delta --type=name --target={restore_point} --target-action=promote", host="pg1")
        cluster.pg_start("pg1")
        cluster.wait_for(lambda: cluster.psql("SELECT pg_is_in_recovery()") == "f", "the primary to be promoted")
        cluster.psql("CHECKPOINT")
        self.assertEqual(self.timeline(), timeline + 1)
        self.assertEqual(self.transactions(), kept)

        # Activity on the new timeline, archived. This must happen before rebuilding the standby: it needs the
        # segment where the timelines fork as written by the new timeline, not the copy archived by the old one.
        self.activity()
        cluster.switch_wal()

        # Rebuild the standby, which was ahead of the restore point
        cluster.pgbackrest("restore --delta --type=standby", host="pg2")
        cluster.pg_start("pg2")
        cluster.wait_for_standby()

        # The standby follows the primary on the new timeline
        self.activity()
        cluster.switch_wal()
        cluster.wait_for_replay()
        self.assertEqual(self.transactions("pg2"), self.transactions())

        for arguments in ([*self.repo1], []):
            with self.subTest(arguments=arguments):
                result = self.check("--service=archives", "--output=json", *arguments)
                self.assertEqual(result.rc, 0, result)

                details = result.json[0]["long_message"]
                # The oldest backup may be older than the previous timeline, when the tests ran before
                self.assertLessEqual(int(details["min_wal"][:8], 16), timeline, result)
                self.assertEqual(details["max_wal"][:8], f"{timeline + 1:08X}", result)

        # The WAL segment where the timelines fork is read from the history file of the new timeline
        result = self.check("--service=archives", "--debug", "--list-boundaries", *self.repo1)
        debug = result.stdout if self.plugin_version() < (2, 5) else result.stderr
        self.assertIn(f"history file to open : archive/{cluster.config.stanza}", debug, result)
        self.assertRegex(debug, rf"pushed '{timeline:08X}[0-9A-F]{{16}}' to boundary list", str(result))
