"""Base class of the unit tests."""

import os
import subprocess
import tempfile
import unittest

from harness.config import PROJECT_DIR, TESTS_DIR
from harness.plugin import PluginResult

PLUGIN = os.path.join(PROJECT_DIR, "check_pgbackrest")
UNIT_DIR = os.path.join(TESTS_DIR, "unit")
# Set by `tests/run.py unit --coverage`: the plugin then runs under Devel::Cover, which adds what every run covers
# to the database in this directory
COVER_DB = os.environ.get("CPGBR_COVER_DB")
FAKE_PGBACKREST = os.path.join(TESTS_DIR, "unit", "fake_pgbackrest")


def plugin_command(*arguments):
    """The command running check_pgbackrest with these arguments, the way the unit tests run it."""
    # FixedTime sets the clock of the plugin to the time of the scenario: its output is then the same on every run,
    # and can be compared as a whole
    command = ["perl", "-I", UNIT_DIR, "-MFixedTime", PLUGIN, *arguments]

    if COVER_DB:
        command.insert(1, f"-MDevel::Cover=-db,{COVER_DB},-silent,1,+ignore,FixedTime")

    return command


class PluginTestCase(unittest.TestCase):
    """Test case running check_pgbackrest against a scenario served by the fake pgbackrest command."""

    def check(self, scenario, *arguments, stanza=True, env=None):
        """Run check_pgbackrest for the stanza of a scenario and return a PluginResult.

        `env` adds variables to the environment of the plugin.
        """
        command = plugin_command(f"--command={FAKE_PGBACKREST}")

        if stanza:
            command.append(f"--stanza={scenario.stanza}")

        with tempfile.TemporaryDirectory() as directory:
            scenario_file = os.path.join(directory, "scenario.json")
            scenario.write(scenario_file)

            process = subprocess.run(
                [*command, *arguments],
                capture_output=True,
                text=True,
                timeout=60,
                env={
                    **os.environ,
                    "FAKE_PGBACKREST_SCENARIO": scenario_file,
                    "CPGBR_FIXED_TIME": str(scenario.now),
                    "TZ": "UTC",
                    **(env or {}),
                },
            )

        return PluginResult(process.returncode, process.stdout, process.stderr)

    def assertDebugOnly(self, result):
        """The standard error of a run with --debug holds debug messages, and nothing else (eg. a Perl warning)."""
        lines = result.stderr.splitlines()

        self.assertTrue(lines, f"no debug message\n{result}")
        self.assertEqual([line for line in lines if not line.startswith("DEBUG: ")], [], f"not only debug\n{result}")
        self.assertNotIn("DEBUG: ", result.stdout, f"debug messages on stdout\n{result}")

    def assertStatus(self, result, status, message=None, debug=False):
        """Check the Nagios status of a plugin run, and optionally that its message contains a text.

        `debug` tells that the plugin ran with --debug: the standard error then holds debug messages, and only them.
        """
        self.assertEqual(result.status, status, f"unexpected status\n{result}")

        if debug:
            self.assertDebugOnly(result)
        else:
            self.assertEqual(result.stderr, "", f"unexpected output on stderr\n{result}")

        if message is not None:
            self.assertIn(message, result.message, f"unexpected message\n{result}")
