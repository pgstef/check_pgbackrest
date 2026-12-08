"""The stanza after `pgbackrest stanza-upgrade`: a new database, which has no backup at first.

The primary is replaced by a new, empty instance: PostgreSQL gives it another system identifier, as pg_upgrade does,
and pgBackRest needs `stanza-upgrade` to accept it. Runs after the tests which use the data of the instance.

Skipped with a check_pgbackrest older than 2.5 (`--plugin package`), which does not report the missing backup.
"""

import unittest

from e2e.base import ClusterTestCase
from harness.cluster import PGBACKREST_CONF


class StanzaUpgradeTest(ClusterTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        if cls.plugin_version() < (2, 5):
            raise unittest.SkipTest("check_pgbackrest older than 2.5 does not report the missing backup")

    def databases(self):
        """Number of databases in the history of the stanza, in the first repository."""
        return len([database for database in self.cluster.info()["db"] if database["repo-key"] == 1])

    def archives(self, *arguments):
        """Run the archives service, which must be OK without anything on stderr. Returns its details."""
        result = self.check("--service=archives", "--output=json", *arguments)
        self.assertEqual((result.rc, result.stderr), (0, ""), result)

        return result.json[0]["long_message"]

    def database_mismatch(self):
        """Upgrade the stanza in the first repository only: the others still hold the previous database."""
        cluster = self.cluster
        host = cluster.backup_host
        conf = "/tmp/cpgbr-repo1-only.conf"

        cluster.sh(host, f"grep -v '^repo[2-9][0-9]*-' {PGBACKREST_CONF} > {conf}")
        cluster.sh(host, f"pgbackrest --config={conf} --stanza={cluster.config.stanza} stanza-upgrade")
        cluster.sh(host, f"rm {conf}")

        # pgBackRest reports the stanza in error, and each repository as ok
        info = cluster.info()
        self.assertEqual((info["status"]["code"], info["status"]["message"]), (5, "database mismatch across repos"))
        self.assertEqual({repo["status"]["code"] for repo in info["repo"]}, {0})

        for service in ("retention", "archives"):
            with self.subTest(service=service):
                result = self.check(f"--service={service}")
                self.assertStatus(result, "CRITICAL")
                self.assertEqual(result.message, "database mismatch across repos")

    def test_stanza_upgrade(self):
        cluster = self.cluster
        repos = range(1, len(cluster.config.repos) + 1)
        # The standby is created again at the end only: until then backups copy the files from the primary
        from_primary = " --backup-standby=n" if cluster.config.backup_standby else ""
        databases = self.databases()

        # Every repository holds a backup of the database which is about to become the previous one
        for repo in repos:
            if not self.backups(repo):
                self.backup("full", repo)

        cluster.reinit_primary()

        if self.multi_repo:
            self.database_mismatch()

        cluster.pgbackrest("stanza-upgrade")
        cluster.switch_wal(3)

        # pgBackRest still reports the stanza as ok: the backups of the previous database are there
        self.assertEqual(self.databases(), databases + 1)
        self.assertEqual(cluster.info()["status"]["code"], 0)

        # The archives of the new database are checked, and nothing is said about backups
        for arguments in ([*self.repo1], []):
            with self.subTest(arguments=arguments):
                details = self.archives(*arguments)
                self.assertNotIn("latest_bck", details)
                self.assertNotIn("oldest_bck", details)

        # None of the backups can restore the new database
        result = self.check("--service=retention")
        self.assertStatus(result, "CRITICAL")
        self.assertEqual(
            result.message, ", ".join(f"repo{repo}: no backup for the current database" for repo in repos)
        )
        self.assertEqual(result.stderr, "")

        # Each repository needs its own backup of the new database
        for repo in repos:
            cluster.pgbackrest(f"backup --type=full --repo={repo}{from_primary}")
            result = self.check("--service=retention")

            if repo < len(repos):
                self.assertStatus(result, "CRITICAL")
                self.assertEqual(result.message, f"repo{repo + 1}: no backup for the current database")

        self.assertStatus(result, "OK")
        self.assertEqual(result.stderr, "")

        # The standby comes back from a backup of the new instance
        cluster.create_standby()
        cluster.switch_wal()
        cluster.wait_for_replay()

        for arguments in ([*self.repo1], []):
            with self.subTest(arguments=arguments):
                self.assertIn("latest_bck", self.archives(*arguments))
