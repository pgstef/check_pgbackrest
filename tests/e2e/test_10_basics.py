"""Options that do not depend on the content of the repositories."""

from e2e.base import ClusterTestCase
from harness.cluster import MONITORING_USER, PGBACKREST_CONF


class BasicsTest(ClusterTestCase):
    def test_version(self):
        result = self.cluster.check_pgbackrest("--version", stanza=False)

        self.assertEqual(result.rc, 0, result)
        self.assertRegex(result.stdout, r"^check_pgbackrest version \S+, Perl \d+\.\d+\.\d+$")

    def test_help(self):
        """--help prints the documentation on every host, whether perldoc is installed or not."""
        if self.plugin_version() < (2, 5):
            self.skipTest("check_pgbackrest 2.4 needs perldoc")

        for host in self.cluster.hosts:
            with self.subTest(host=host):
                result = self.cluster.check_pgbackrest("--help", stanza=False, host=host)

                self.assertEqual((result.rc, result.stderr), (1, ""), result)
                self.assertTrue(result.stdout.startswith("NAME\n    check_pgbackrest - "), result)
                self.assertIn("--retention-age-to-oldest", result.stdout)

    def test_stanza_with_shell_characters(self):
        """A stanza name is given to pgBackRest as it is: nothing in it is run as a command."""
        if self.plugin_version() < (2, 5):
            self.skipTest("check_pgbackrest 2.4 gives its values to a shell")

        marker = "/tmp/cpgbr-marker"

        for host in self.cluster.hosts:
            with self.subTest(host=host):
                result = self.cluster.check_pgbackrest(
                    "--service=retention", f"--stanza=nope; touch {marker}", *self.repo1, stanza=False, host=host
                )

                # pgBackRest does not know that stanza, and a repository host refuses it to the other hosts
                self.assertStatus(result, "CRITICAL")
                self.assertRegex(result.message, "missing stanza path|access denied")
                self.assertEqual(self.cluster.sh(host, f"ls {marker} 2>/dev/null | wc -l").stdout.strip(), "0")

    def test_pgbackrest_version_service(self):
        installed = self.cluster.sh("pg1", "pgbackrest version").stdout.split()[1]

        self.assertStatus(self.check("--service=pgbackrest_version", f"--target-version={installed}"), "OK", installed)
        self.assertStatus(
            self.check("--service=pgbackrest_version", "--target-version=1.0.0"),
            "CRITICAL",
            "pgBackRest version should be 1.0",
        )

    def test_sudo_rule(self):
        """The sudo rule of INSTALL.md lets the monitoring user run pgBackRest as its owner, and nothing else."""
        cluster = self.cluster

        for host in cluster.hosts:
            with self.subTest(host=host):
                sudo = f"sudo -n -u {cluster.user(host)}"

                self.assertIn("pgBackRest", cluster.sh(host, f"{sudo} pgbackrest version", user=MONITORING_USER).stdout)

                for command in ("id", "sh -c id", "-i pgbackrest version"):
                    result = cluster.sh(host, f"{sudo} {command}", user=MONITORING_USER, check=False)
                    self.assertNotEqual(result.rc, 0, f"{command}: {result}")

    def test_prefix(self):
        """Run by a monitoring user, the plugin needs --prefix to call pgBackRest as the user owning it."""
        cluster = self.cluster

        for host in cluster.hosts:
            for service in (["--service=retention", "--retention-full=1"], ["--service=archives"]):
                with self.subTest(host=host, service=service):
                    result = cluster.check_pgbackrest(
                        *service, *self.repo1, cluster.prefix(host), host=host, user=MONITORING_USER
                    )
                    self.assertStatus(result, "OK")

        # Without it, that user cannot read the pgBackRest configuration
        result = cluster.check_pgbackrest("--service=archives", *self.repo1, user=MONITORING_USER)

        if self.plugin_version() < (2, 5):
            self.assertNotEqual(result.rc, 0, result)
        else:
            # The error of pgBackRest is the message
            self.assertStatus(result, "UNKNOWN", "pgbackrest info failed: ERROR: [")
            self.assertIn(f"unable to open file '{PGBACKREST_CONF}' for read", result.message)
            self.assertEqual(result.stderr, "")

    def test_root(self):
        """Run by root, the plugin needs --prefix too: pgBackRest 2.59.0 and later refuse to run as root."""
        cluster = self.cluster

        for host in cluster.hosts:
            with self.subTest(host=host):
                result = cluster.check_pgbackrest(
                    "--service=archives", *self.repo1, cluster.prefix(host), host=host, user="root"
                )
                self.assertStatus(result, "OK")

        pgbackrest = cluster.sh("pg1", "pgbackrest version").stdout.split()[1]

        if self.plugin_version() < (2, 5) or tuple(int(number) for number in pgbackrest.split(".")[:2]) < (2, 59):
            return

        # Without it, the error of pgBackRest is the message
        result = cluster.check_pgbackrest("--service=archives", *self.repo1, user="root")
        self.assertStatus(result, "UNKNOWN", "the 'info' command must not be run as the root user")
        self.assertIn("set the 'allow-root' option", result.message)

    def test_config(self):
        """--config names the configuration file of pgBackRest, for the commands which take that option."""
        services = [["--service=retention", "--retention-full=1", *self.repo1], ["--service=archives", *self.repo1]]

        if self.plugin_version() >= (2, 5):
            # `pgbackrest version` refuses the option: the plugin must not give it
            installed = self.cluster.sh("pg1", "pgbackrest version").stdout.split()[1]
            services.append(["--service=pgbackrest_version", f"--target-version={installed}"])

        for host in self.cluster.hosts:
            for service in services:
                with self.subTest(host=host, service=service):
                    self.assertStatus(self.check(*service, f"--config={PGBACKREST_CONF}", host=host), "OK")

        result = self.check("--service=archives", "--config=/nonexistent.conf")

        if self.plugin_version() < (2, 5):
            self.assertNotEqual(result.rc, 0, result)
        else:
            self.assertStatus(result, "UNKNOWN", "unable to open missing file '/nonexistent.conf' for read")

    def test_same_version_everywhere(self):
        """pgBackRest refuses to talk to a different version, so the harness must install the same one on all hosts."""
        versions = {self.cluster.sh(host, "pgbackrest version").stdout.strip() for host in self.cluster.hosts}

        self.assertEqual(len(versions), 1, versions)
