"""A backup during which pgBackRest detects an invalid page checksum.

The damaged table and the backup are removed at the end.
"""

from e2e.base import ClusterTestCase
from harness.cluster import PGDATA

TABLE = "cpgbr_corrupted"


class BackupErrorTest(ClusterTestCase):
    def repair(self, label=None):
        """Drop the damaged table, and remove the backup which contains it."""
        self.cluster.psql(f"DROP TABLE IF EXISTS {TABLE}")

        if label in [backup["label"] for backup in self.backups()]:
            self.cluster.pgbackrest(f"expire --set={label} --repo=1")

    def test_page_checksum_error(self):
        cluster = self.cluster

        if cluster.config.tde:
            self.skipTest("pgBackRest does not validate page checksums with pg_tde (checksum-page=n)")

        # A table of one page, written to disk by the checkpoint
        self.addCleanup(self.repair)
        cluster.psql(f"DROP TABLE IF EXISTS {TABLE}")
        cluster.psql(f"CREATE TABLE {TABLE} AS SELECT 1 AS id")
        cluster.psql("CHECKPOINT")
        path = cluster.psql(f"SELECT pg_relation_filepath('{TABLE}')")

        # The damage is done on the host the backup copies the data files from
        host = cluster.copy_host

        if host == "pg2":
            # On the standby, the page is written to disk by the restart point of the checkpoint it just replayed
            cluster.wait_for_replay()
            cluster.psql("CHECKPOINT", host=host)

        # Overwrite a few bytes in the middle of the page: its checksum is not valid anymore
        cluster.sh(host, f"printf check_pgbackrest | dd of={PGDATA}/{path} bs=1 seek=4096 conv=notrunc status=none")

        self.backup("incr")
        backup = self.backups()[-1]
        label = backup["label"]
        self.addCleanup(self.repair, label)
        self.assertTrue(backup.get("error"), f"pgBackRest did not report an error for backup {label}")

        message = f"error(s) detected during backup {label} (repo1)"
        self.assertStatus(self.check("--service=retention", "--retention-full=1", *self.repo1), "CRITICAL", message)

        if self.multi_repo:
            self.assertStatus(self.check("--service=retention", "--retention-full=1"), "CRITICAL", message)

        self.repair(label)
        self.assertStatus(self.check("--service=retention", "--retention-full=1", *self.repo1), "OK")
