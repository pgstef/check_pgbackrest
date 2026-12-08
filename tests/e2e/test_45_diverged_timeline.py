"""Two instances archive to the same repositories, each on its own timeline.

The standby is promoted while the primary keeps running, as in a split brain, or as when a restored instance is started
with the archiving configuration of the primary. The timeline of the promoted instance has the highest id: pgBackRest
reports its WAL segments as the latest archived ones, although the backups go on on the timeline of the primary. The
check of the archives then never ended.

The test removes that timeline from the repositories and rebuilds the standby. Skipped with a check_pgbackrest older
than 2.5 (`--plugin package`).
"""

import json
import unittest

from e2e.base import ClusterTestCase
from harness.cluster import PGDATA


class DivergedTimelineTest(ClusterTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        if cls.plugin_version() < (2, 5):
            raise unittest.SkipTest("check_pgbackrest older than 2.5 does not detect a diverged timeline")

    def setUp(self):
        self.repaired = False

    def archive_path(self, repo):
        """Path of the archives of the current database in a repository."""
        archives = [item for item in self.cluster.info()["archive"] if item["database"]["repo-key"] == repo]

        return f"archive/{self.cluster.config.stanza}/{archives[-1]['id']}"

    def repair(self, timeline):
        """Stop the promoted instance, remove what it archived on its timeline, and make it a standby again."""
        if self.repaired:
            return

        cluster = self.cluster
        # It is already stopped unless the test failed halfway
        cluster.sh("pg2", f"pg_ctl -D {PGDATA} -m fast -w stop", user="postgres", check=False)

        for repo in range(1, len(cluster.config.repos) + 1):
            path = self.archive_path(repo)
            listing = json.loads(cluster.pgbackrest(f"repo-ls --repo={repo} --output=json {path}").stdout)

            # Its history file, and the directories of its WAL segments
            for name, details in listing.items():
                if name.startswith(f"{timeline:08X}"):
                    recurse = " --recurse" if details["type"] == "path" else ""
                    cluster.pgbackrest(f"repo-rm --repo={repo}{recurse} {path}/{name}")

        cluster.pgbackrest("restore --delta --type=standby", host="pg2")
        cluster.pg_start("pg2")
        cluster.wait_for_standby()
        self.repaired = True

    def test_diverged_timeline(self):
        cluster = self.cluster
        timeline = int(cluster.psql("SELECT timeline_id FROM pg_control_checkpoint()"))
        from_primary = " --backup-standby=n" if cluster.config.backup_standby else ""

        cluster.switch_wal()
        cluster.wait_for_replay()

        # The standby leaves the primary and archives on a new timeline
        self.addCleanup(self.repair, timeline + 1)
        cluster.psql("SELECT pg_promote()", host="pg2")
        cluster.wait_for(lambda: cluster.psql("SELECT pg_is_in_recovery()", host="pg2") == "f", "pg2 to be promoted")
        cluster.psql("SELECT pg_create_restore_point('diverged timeline')", host="pg2")
        segment = cluster.psql("SELECT pg_walfile_name(pg_current_wal_lsn())", host="pg2")
        cluster.psql("SELECT pg_switch_wal()", host="pg2")
        cluster.wait_for(
            lambda: cluster.psql(f"SELECT last_archived_wal >= '{segment}' FROM pg_stat_archiver", host="pg2") == "t",
            f"WAL segment {segment} to be archived by pg2",
        )
        self.assertEqual(segment[:8], f"{timeline + 1:08X}")
        cluster.pg_stop("pg2")

        # The primary goes on its own timeline: activity, a backup, and more WAL segments
        self.activity()
        cluster.pgbackrest(f"backup --type=incr --repo=1{from_primary}")
        cluster.switch_wal(2)
        self.assertEqual(int(cluster.psql("SELECT timeline_id FROM pg_control_checkpoint()")), timeline)

        # For pgBackRest the latest archived WAL segment is the one of the highest timeline
        archive = [item for item in cluster.info()["archive"] if item["database"]["repo-key"] == 1][-1]
        self.assertEqual(archive["max"][:8], f"{timeline + 1:08X}", archive)

        for arguments in ([*self.repo1], []):
            with self.subTest(arguments=arguments):
                result = self.check("--service=archives", *arguments)
                self.assertStatus(result, "CRITICAL")
                self.assertRegex(
                    result.message,
                    rf"^latest backup is on timeline {timeline}, but WAL archives exist on timeline {timeline + 1}"
                    rf" which forked before it \(at {timeline:08X}[0-9A-F]{{16}}\)$",
                )
                self.assertEqual(result.stderr, "")

        # Without the other timeline the archives are fine again
        self.repair(timeline + 1)
        cluster.switch_wal()
        cluster.wait_for_replay()

        for arguments in ([*self.repo1], []):
            with self.subTest(arguments=arguments):
                self.assertStatus(self.check("--service=archives", *arguments), "OK")
