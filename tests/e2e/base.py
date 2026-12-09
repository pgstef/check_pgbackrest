"""Base class of the end-to-end tests."""

import os
import re
import unittest

from harness.cluster import Cluster
from harness.config import ClusterConfig

# Duration in seconds of each pgbench run simulating activity, and scale factor of the pgbench tables. Set by
# `tests/run.py test --activity-time` and `--activity-scale`.
ACTIVITY_TIME = int(os.environ.get("CPGBR_ACTIVITY_TIME", "5"))
ACTIVITY_SCALE = int(os.environ.get("CPGBR_ACTIVITY_SCALE", "10"))


class ClusterTestCase(unittest.TestCase):
    """Test case running against the cluster named by the CPGBR_CLUSTER environment variable.

    Tests must not assume a freshly deployed cluster: `tests/run.py test` can be run several times against the same
    one. Expected values are therefore computed from `pgbackrest info` rather than hardcoded.
    """

    # The plugin is the same for every test of a run: its version is asked once
    _plugin_version = None

    @classmethod
    def setUpClass(cls):
        cls.cluster = Cluster(ClusterConfig.load(os.environ.get("CPGBR_CLUSTER", "default")))

    # ------------------------------------------------------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------------------------------------------------------
    @property
    def multi_repo(self):
        return len(self.cluster.config.repos) > 1

    @property
    def repo1(self):
        """Plugin arguments limiting a check to the first repository, needed when there are several."""
        return ["--repo=1"] if self.multi_repo else []

    @classmethod
    def plugin_version(cls):
        """Version of the check_pgbackrest under test as numbers: (2, 4) for the one `--plugin package` installs."""
        if ClusterTestCase._plugin_version is None:
            # check_pgbackrest version 2.5dev, Perl v5.40.1
            version = cls.cluster.check_pgbackrest("--version", stanza=False).stdout.split()[2]
            ClusterTestCase._plugin_version = tuple(int(number) for number in re.findall(r"\d+", version)[:2])

        return ClusterTestCase._plugin_version

    def check(self, *arguments, host="pg1"):
        """Run check_pgbackrest on a host."""
        return self.cluster.check_pgbackrest(*arguments, host=host)

    def backup(self, backup_type, repo=1):
        """Take a backup and return the output of pgBackRest."""
        return self.cluster.pgbackrest(f"backup --type={backup_type} --repo={repo}").stdout

    def activity(self):
        """Simulate activity: write to the primary with pgbench for a few seconds."""
        self.cluster.pgbench(ACTIVITY_TIME, ACTIVITY_SCALE)

    def backups(self, repo=1, current=False):
        """Backups of a repository as reported by `pgbackrest info`, oldest first.

        `current=True` leaves out the backups of the previous databases of the stanza (see the stanza upgrade test),
        as the archives service does.
        """
        info = self.cluster.info()
        backups = [backup for backup in info["backup"] if backup["database"]["repo-key"] == repo]

        if current:
            database = max(database["id"] for database in info["db"] if database["repo-key"] == repo)
            backups = [backup for backup in backups if backup["database"]["id"] == database]

        return backups

    def assertStatus(self, result, status, message=None, debug=False):
        """Check the Nagios status of a plugin run, and optionally that its message contains a text.

        `debug` tells that the plugin ran with --debug: the standard error then holds debug messages, and only them.
        """
        self.assertEqual(result.status, status, f"unexpected status\n{result}")

        # Since 2.5 the plugin answers on stdout only, and a Perl warning is a bug
        if self.plugin_version() >= (2, 5):
            unexpected = [line for line in result.stderr.splitlines() if not (debug and line.startswith("DEBUG: "))]
            self.assertEqual(unexpected, [], f"unexpected output on stderr\n{result}")

        if message is not None:
            self.assertIn(message, result.message, f"unexpected message\n{result}")
