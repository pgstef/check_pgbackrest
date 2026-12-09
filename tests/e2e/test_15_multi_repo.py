"""Behaviour with several repositories. Skipped when the cluster has only one.

After deployment only repo1 holds a backup. This module checks that state first, then takes a backup in repo2 so that
the checks covering all repositories pass in the following modules.
"""

import unittest

from e2e.base import ClusterTestCase


class MultiRepoTest(ClusterTestCase):
    def setUp(self):
        if not self.multi_repo:
            self.skipTest("single repository cluster")

    def test_1_repository_without_backup(self):
        if self.backups(repo=2):
            self.skipTest("repo2 already has a backup")

        # The repository without backup is reported, with or without selecting it
        self.assertStatus(
            self.check("--service=retention", "--retention-full=1"), "CRITICAL", "repo2: no valid backups"
        )
        self.assertStatus(
            self.check("--service=retention", "--retention-full=1", "--repo=2"), "CRITICAL", "repo2: no valid backups"
        )

        # The other repository is fine on its own
        self.assertStatus(self.check("--service=retention", "--retention-full=1", "--repo=1"), "OK")

        # WAL segments are archived in both repositories
        self.cluster.switch_wal()
        self.assertStatus(self.check("--service=archives", "--repo=1"), "OK")

    def test_2_backup_in_every_repository(self):
        if not self.backups(repo=2):
            self.backup("full", repo=2)

        total = len([backup for backup in self.backups(repo=1) + self.backups(repo=2) if backup["type"] == "full"])

        # Without --repo, backups of all repositories are counted together
        result = self.check("--service=retention", f"--retention-full={total}")
        self.assertStatus(result, "OK", "backups policy checks ok")
        self.assertEqual(result.perfdata["full"], str(total), result)

        self.assertStatus(self.check("--service=retention", f"--retention-full={total + 1}"), "CRITICAL")
        self.assertStatus(self.check("--service=retention", "--retention-full=1", "--repo=2"), "OK")

    def test_3_archives_in_every_repository(self):
        self.cluster.switch_wal()

        for arguments in (["--repo=1"], ["--repo=2"], []):
            with self.subTest(arguments=arguments):
                self.assertStatus(self.check("--service=archives", *arguments), "OK", "unique WAL archived")


if __name__ == "__main__":
    unittest.main()
