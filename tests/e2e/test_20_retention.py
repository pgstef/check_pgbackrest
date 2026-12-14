"""The retention service: number and age of the backups."""

import time
from concurrent.futures import ThreadPoolExecutor

from e2e.base import ClusterTestCase
from harness.cluster import REPO_DIR


class RetentionTest(ClusterTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        # Make sure there is at least one backup of each type in repo1
        cls.cluster.pgbackrest("backup --type=diff --repo=1")
        cls.cluster.pgbackrest("backup --type=incr --repo=1")

    def count(self, backup_type):
        return len([backup for backup in self.backups(repo=1) if backup["type"] == backup_type])

    def test_enough_backups(self):
        full, diff, incr = self.count("full"), self.count("diff"), self.count("incr")

        result = self.check(
            "--service=retention",
            f"--retention-full={full}",
            f"--retention-diff={diff}",
            f"--retention-incr={incr}",
            *self.repo1,
        )

        self.assertStatus(result, "OK", "backups policy checks ok")
        self.assertEqual(result.perfdata["full"], str(full), result)
        self.assertEqual(result.perfdata["diff"], str(diff), result)
        self.assertEqual(result.perfdata["incr"], str(incr), result)
        self.assertEqual(result.perfdata["latest_bck"], self.backups(repo=1)[-1]["label"], result)
        self.assertEqual(result.perfdata["oldest_bck"], self.backups(repo=1)[0]["label"], result)

    def option(self, name):
        """The option a message names as the one which raised the alert, since check_pgbackrest 2.5."""
        return f" (--{name})" if self.plugin_version() >= (2, 5) else ""

    def older_than(self, backup):
        """An interval one hour longer than the age of a backup: the cluster may have been deployed long ago."""
        return f"{int(time.time()) - backup['timestamp']['stop'] + 3600}s"

    def test_backup_age(self):
        backups = self.backups(repo=1)
        latest_full = [backup for backup in backups if backup["type"] == "full"][-1]
        age, to_full = self.older_than(backups[-1]), self.older_than(latest_full)

        self.assertStatus(self.check("--service=retention", f"--retention-age={age}", *self.repo1), "OK")
        self.assertStatus(self.check("--service=retention", f"--retention-age-to-full={to_full}", *self.repo1), "OK")

        # Let the backups get older than the limit
        time.sleep(2)

        result = self.check("--service=retention", "--retention-age=1s", "--retention-age-to-full=1s", *self.repo1)
        self.assertStatus(
            result,
            "CRITICAL",
            f"backups are too old{self.option('retention-age')},"
            f" full backups are too old{self.option('retention-age-to-full')}",
        )

    def test_oldest_backup_age(self):
        to_oldest = self.older_than(self.backups(repo=1)[0])

        self.assertStatus(
            self.check("--service=retention", f"--retention-age-to-oldest={to_oldest}", *self.repo1),
            "CRITICAL",
            f"backups are too young{self.option('retention-age-to-oldest')}",
        )

        time.sleep(2)
        self.assertStatus(self.check("--service=retention", "--retention-age-to-oldest=1s", *self.repo1), "OK")

    def test_latest_backup_details(self):
        """Duration and sizes of the latest backup, and space used by all of them, as `pgbackrest info` gives them."""
        if self.plugin_version() < (2, 5):
            self.skipTest("the performance data on the latest backup came with check_pgbackrest 2.5")

        info = self.cluster.info()
        cases = [([*self.repo1], self.backups(repo=1))]

        # All the repositories together, once each of them has a backup (see the multi-repository tests)
        if all(repo["status"]["code"] == 0 for repo in info["repo"]):
            cases.append(([], sorted(info["backup"], key=lambda backup: backup["timestamp"]["stop"])))

        for arguments, backups in cases:
            with self.subTest(arguments=arguments):
                latest = backups[-1]
                result = self.check("--service=retention", *arguments)

                self.assertStatus(result, "OK", "backups policy checks ok")
                self.assertEqual(
                    {key: value for key, value in result.perfdata.items() if "size" in key or "duration" in key},
                    {
                        "latest_bck_duration": f"{latest['timestamp']['stop'] - latest['timestamp']['start']}s",
                        "latest_bck_db_size": f"{latest['info']['size']}B",
                        "latest_bck_size": f"{latest['info']['delta']}B",
                        "latest_bck_repo_size": f"{latest['info']['repository']['delta']}B",
                        "backups_repo_size": f"{sum(backup['info']['repository']['delta'] for backup in backups)}B",
                    },
                    result,
                )

    def test_orphaned_backup(self):
        """With --orphans, a backup directory pgBackRest does not know is reported until expire removes it."""
        if self.plugin_version() < (2, 5):
            self.skipTest("--orphans came with check_pgbackrest 2.5")

        cluster = self.cluster
        posix = [key for key, repo_type in enumerate(cluster.config.repos, start=1) if repo_type == "posix"]

        if not posix:
            self.skipTest("the test can only add a directory to a posix repository")

        repo = posix[0]
        # Older than every backup: pgBackRest keeps the latest directory, which may be a backup to resume
        orphan = "20200101-000000F"
        directory = f"{REPO_DIR}/repo{repo}/backup/{cluster.config.stanza}/{orphan}"
        arguments = ["--service=retention", f"--repo={repo}"]

        if not self.backups(repo=repo):
            cluster.pgbackrest(f"backup --type=full --repo={repo}")

        self.assertStatus(self.check(*arguments, "--orphans"), "OK")
        cluster.sh(cluster.backup_host, f"mkdir {directory} && touch {directory}/backup.manifest.copy")

        try:
            for host in cluster.hosts:
                with self.subTest(host=host):
                    result = self.check(*arguments, "--orphans", host=host)
                    self.assertStatus(result, "WARNING", f"repo{repo}: backup {orphan} is not known to pgBackRest")

            self.assertStatus(self.check(*arguments), "OK")
            cluster.pgbackrest(f"expire --repo={repo}")
            self.assertStatus(self.check(*arguments, "--orphans"), "OK")
        finally:
            cluster.sh(cluster.backup_host, f"rm -rf {directory}")

    def lock_held(self):
        return self.cluster.info()["status"]["lock"]["backup"]["held"]

    def test_backup_in_progress(self):
        """While a backup runs, the retention service tells it in its message, and stays OK.

        The backup is started without start-fast: it holds the lock while it waits for PostgreSQL to end a checkpoint
        spread over several minutes, until the test asks for an immediate one. Without a repository host, only the
        host taking the backup knows about it.
        """
        if self.plugin_version() < (2, 5):
            self.skipTest("the backup in progress is reported since check_pgbackrest 2.5")

        cluster = self.cluster
        arguments = ["--service=retention", "--retention-full=1", *self.repo1]
        # Something to write for the checkpoint, which ends at once otherwise
        cluster.psql("DROP TABLE IF EXISTS in_progress; CREATE TABLE in_progress AS SELECT generate_series(1, 100000)")

        with ThreadPoolExecutor(max_workers=1) as executor:
            backup = executor.submit(cluster.pgbackrest, "backup --type=incr --repo=1 --no-start-fast")

            try:
                # Not at once: `pgbackrest info` locks the lock file for an instant to tell whether it is held, and a
                # backup which starts at that very moment fails ("unable to acquire lock")
                time.sleep(1)
                cluster.wait_for(self.lock_held, "the backup to take its lock")

                for host in cluster.hosts:
                    with self.subTest(host=host):
                        result = self.check(*arguments, host=host)

                        self.assertStatus(result, "OK")

                        # The lock is a file on the host taking the backup: pgBackRest sees it from there, and from
                        # the hosts which reach the repositories through that host
                        if not (cluster.config.repo_host or host == cluster.backup_host):
                            self.assertEqual(result.message, "backups policy checks ok", result)
                            continue

                        self.assertRegex(
                            result.message,
                            r"^backups policy checks ok, backup (or expire in progress|in progress \(\d+%\))$",
                            result,
                        )
                        self.assertEqual("backup_progress" in result.perfdata, "%" in result.message, result)
            finally:
                cluster.psql("CHECKPOINT")
                # Raises when the backup failed
                backup.result()

        cluster.psql("DROP TABLE in_progress")
        cluster.wait_for(lambda: not self.lock_held(), "the backup to release its lock")

        result = self.check(*arguments)
        self.assertStatus(result, "OK")
        self.assertEqual(result.message, "backups policy checks ok", result)
        self.assertNotIn("backup_progress", result.perfdata, result)

    def test_from_every_host(self):
        """The check gives the same answer from the PostgreSQL hosts and from the repository host."""
        for host in self.cluster.hosts:
            with self.subTest(host=host):
                self.assertStatus(self.check("--service=retention", "--retention-full=1", *self.repo1, host=host), "OK")

    def test_output_formats(self):
        arguments = ["--service=retention", "--retention-full=1", *self.repo1]
        label = self.backups(repo=1)[-1]["label"]

        with self.subTest(output="json"):
            result = self.check(*arguments, "--output=json")
            self.assertEqual(result.rc, 0, result)
            self.assertEqual(result.json[0]["status"], {"code": 0, "message": "OK"}, result)
            self.assertEqual(result.json[0]["long_message"]["latest_bck"], label, result)

        with self.subTest(output="human"):
            result = self.check(*arguments, "--output=human")
            self.assertEqual(result.rc, 0, result)
            self.assertRegex(result.stdout, r"(?m)^Service +: BACKUPS_RETENTION$")
            self.assertRegex(result.stdout, r"(?m)^Returns +: 0 \(OK\)$")
            self.assertRegex(result.stdout, rf"(?m)^Long message +: latest_bck={label}$")

        with self.subTest(output="nagios_strict"):
            result = self.check(*arguments, "--output=nagios_strict")
            self.assertStatus(result, "OK", "backups policy checks ok")

            # Only numeric values are allowed as performance data in this format
            for key, value in result.perfdata.items():
                self.assertRegex(value, r"^\d+[sB%]?$", f"{key} is not numeric\n{result}")

        with self.subTest(output="prtg"):
            result = self.check(*arguments, "--output=prtg")
            self.assertEqual(result.rc, 0, result)
            channels = result.prtg
            self.assertEqual(channels["status"], "0", result)
            self.assertEqual(channels["full"], str(self.count("full")), result)
