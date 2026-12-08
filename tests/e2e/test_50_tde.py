"""Clusters encrypted with pg_tde (--tde and --tde-wal): skipped on the other ones.

These tests are more about pg_tde and pgBackRest working together than about check_pgbackrest: they are there to
validate a pg_tde or Percona Server for PostgreSQL branch (--postgres and --pg-tde) before trusting the result of the
other tests on it.
"""

import unittest
import uuid

from e2e.base import ClusterTestCase
from harness.cluster import PGDATA


class TdeTest(ClusterTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        if not cls.cluster.config.tde:
            raise unittest.SkipTest("pg_tde is not enabled on this cluster")

    def setUp(self):
        # "wrapper", "direct", or empty when WAL is not encrypted
        self.wal_mode = self.cluster.config.tde_wal
        self.wal_encrypted = bool(self.wal_mode)

    def test_encrypted_table_on_standby(self):
        """Rows written to an encrypted table reach the standby, which was restored from a backup."""
        cluster = self.cluster

        cluster.psql("INSERT INTO tde_test SELECT i, md5(i::text) FROM generate_series(1, 1000) i")
        expected = cluster.psql("SELECT count(*) FROM tde_test")
        cluster.wait_for_replay()

        self.assertEqual(cluster.psql("SELECT pg_tde_is_encrypted('tde_test')", host="pg2"), "t")
        self.assertEqual(cluster.psql("SELECT count(*) FROM tde_test", host="pg2"), expected)

    def test_wal_encryption_settings(self):
        """WAL encryption is on, or off, on both instances, with the matching archive and restore commands."""
        cluster = self.cluster
        wrappers = self.wal_mode == "wrapper"

        for host in cluster.pg_hosts:
            with self.subTest(host=host):
                self.assertEqual(
                    cluster.psql("SHOW pg_tde.wal_encrypt", host=host), "on" if self.wal_encrypted else "off"
                )
                self.assertEqual("pg_tde_archive_decrypt" in cluster.psql("SHOW archive_command", host=host), wrappers)

        self.assertEqual("pg_tde_restore_encrypt" in cluster.psql("SHOW restore_command", host="pg2"), wrappers)

    def write_marker(self):
        """Write a recognizable WAL record and get its segment archived. Returns the segment name and the marker."""
        if not self.wal_encrypted:
            self.skipTest("WAL encryption is not enabled on this cluster")

        marker = f"cpgbr-{uuid.uuid4().hex}"
        segment = self.cluster.psql("SELECT pg_walfile_name(pg_current_wal_insert_lsn())")
        self.cluster.psql(f"SELECT pg_logical_emit_message(false, 'check_pgbackrest', '{marker}')")
        self.cluster.switch_wal()

        return segment, marker

    def test_wal_encrypted_on_disk(self):
        """The content of a WAL record cannot be read in pg_wal."""
        segment, marker = self.write_marker()

        found = self.cluster.sh("pg1", f"grep --count --text {marker} {PGDATA}/pg_wal/{segment}", check=False)
        self.assertEqual(found.stdout.strip(), "0", f"marker found in clear text in pg_wal/{segment}")

    def test_wal_encrypted_in_archive(self):
        """In direct mode, the content of a WAL record cannot be read in the segment pgBackRest gives back either.

        The repositories are not encrypted by pgBackRest in this mode: the segment left PostgreSQL encrypted by pg_tde
        and is stored as it is.
        """
        if self.wal_mode != "direct":
            self.skipTest("only for the direct WAL archiving mode")

        cluster = self.cluster
        segment, marker = self.write_marker()
        directory = "/tmp/cpgbr-tde-test"

        for repo in range(1, len(cluster.config.repos) + 1):
            with self.subTest(repo=repo):
                cluster.sh("pg1", f"rm -rf {directory} && mkdir {directory}")
                cluster.pgbackrest(f"archive-get --repo={repo} {segment} {directory}/{segment}", host="pg1")
                found = cluster.sh("pg1", f"grep --count --text {marker} {directory}/{segment}", check=False)
                self.assertEqual(found.stdout.strip(), "0", f"marker found in clear text in {segment} from repo{repo}")

        cluster.sh("pg1", f"rm -rf {directory}")
