"""check_pgbackrest run by a real Icinga 2 (--icinga2): skipped on the other clusters.

Icinga 2 logs in on every pgBackRest host over SSH and runs the plugin with --prefix, as a monitoring user allowed to
run pgBackRest through sudo. The tests then ask the Icinga 2 API what it made of the exit code and of the output.
"""

import re
import time
import unittest

from e2e.base import ClusterTestCase
from harness.plugin import STATUS

# Performance data as the Nagios plugin guidelines define it: label=value[unit][;warn[;crit[;min[;max]]]]
NUMBER = r"-?\d+(\.\d+)?"
STRICT_PERFDATA = re.compile(rf"^[^=' ]+={NUMBER}(s|us|ms|%|B|KB|MB|GB|TB|c)?(;({NUMBER})?){{0,4}}$")


class Icinga2Test(ClusterTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        if not cls.cluster.config.icinga2:
            raise unittest.SkipTest("Icinga 2 is not deployed on this cluster")

        cls.results = cls.check_now()

    @classmethod
    def check_now(cls):
        """Make Icinga 2 run every service now, and return its last check results by (host, service)."""
        cluster = cls.cluster
        expected = len(cluster.hosts) * len(cluster.icinga_services)
        start = cls.start = time.time()
        results = {}

        def done():
            for service in cluster.icinga_api("objects/services")["results"]:
                result = service["attrs"]["last_check_result"]

                if result and result["execution_start"] >= start:
                    results[(service["attrs"]["host_name"], service["attrs"]["name"])] = service["attrs"]

            return len(results) == expected

        cluster.icinga_api("actions/reschedule-check", {"type": "Service", "filter": "true", "force": True})
        cluster.wait_for(done, f"Icinga 2 to check its {expected} services")

        return results

    def each_service(self):
        """Yield every service of every host with what Icinga 2 knows about it, one subtest each."""
        for host in self.cluster.hosts:
            for name, (arguments, status) in self.cluster.icinga_services.items():
                with self.subTest(host=host, service=name):
                    yield host, name, arguments, status, self.results[(host, name)]

    def test_status(self):
        """The state of each service in Icinga 2 is the status the plugin exited with."""
        for host, name, arguments, status, attrs in self.each_service():
            result = attrs["last_check_result"]

            self.assertEqual(STATUS.get(int(result["exit_status"])), status, result)
            self.assertEqual(STATUS.get(int(attrs["state"])), status, attrs)
            # Icinga 2 ran what was configured, with the prefix
            self.assertIn(self.cluster.prefix(host), " ".join(result["command"]), result)

    def test_output(self):
        """Icinga 2 shows the message of the plugin, without the performance data."""
        for host, name, arguments, status, attrs in self.each_service():
            output = attrs["last_check_result"]["output"]
            service = "BACKUPS_RETENTION" if "retention" in name else "WAL_ARCHIVES"

            self.assertRegex(output, rf"^{service} {status} - \S")
            self.assertNotIn("|", output)
            self.assertEqual(len(output.splitlines()), 1, output)

            if status == "CRITICAL":
                self.assertIn("not enough full backups: 99 required", output)

    def test_performance_data(self):
        """Icinga 2 splits the performance data into the same values as the plugin printed."""
        for host, name, arguments, status, attrs in self.each_service():
            perfdata = attrs["last_check_result"]["performance_data"]
            direct = self.cluster.check_pgbackrest(*arguments, self.cluster.prefix(host), host=host, user="monitoring")

            self.assertEqual(direct.status, status, direct)
            self.assertTrue(perfdata, "no performance data")
            self.assertEqual(sorted(item.split("=", 1)[0] for item in perfdata), sorted(direct.perfdata))

            if name.endswith("_strict"):
                for item in perfdata:
                    self.assertRegex(item, STRICT_PERFDATA)

    def test_metrics(self):
        """Icinga 2 turns every value of the nagios_strict output into a metric, and refuses none.

        Its metric writers only take numbers and warn about the rest in the log of Icinga 2. The default output still
        has such values: this is what nagios_strict is for.
        """
        cluster = self.cluster

        def exported(host, name):
            """Labels of the metrics Icinga 2 sent to Graphite for a service since the checks were rescheduled."""
            prefix = f"icinga2.{host}.services.{name}.check_pgbackrest.perfdata."

            return {
                path[len(prefix) :].split(".")[0]
                for path, value, timestamp in cluster.icinga_metrics()
                if path.startswith(prefix) and int(timestamp) >= int(self.start)
            }

        def refused(host, name):
            """Values of a service Icinga 2 could not use as metrics, from its log."""
            marker = f"Ignoring invalid perfdata for checkable '{host}!{name}'"

            return [line.split("with value: ")[-1] for line in cluster.icinga_log().splitlines() if marker in line]

        for host, name, arguments, status, attrs in self.each_service():
            if not name.endswith("_strict"):
                continue

            labels = {item.split("=", 1)[0] for item in attrs["last_check_result"]["performance_data"]}
            cluster.wait_for(lambda: exported(host, name) == labels, f"the metrics of {name} on {host}", timeout=30)
            self.assertEqual(refused(host, name), [])

        # The same check on the default output finds something: the log is where such values are reported
        for host in cluster.hosts:
            with self.subTest(host=host, service="pgbackrest_retention"):
                cluster.wait_for(lambda: refused(host, "pgbackrest_retention"), "refused values", timeout=30)
