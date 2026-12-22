"""The pgBackRest commands the plugin runs, the options which change them (--prefix, --config) and what they print."""

import contextlib
import json
import os
import stat
import tempfile

from unit.base import PluginTestCase
from unit.scenario import Scenario

# Options running the four pgBackRest commands the plugin uses, all services together
SERVICES = (
    ["--service=retention", "--retention-full=1"],
    ["--service=archives"],
    ["--service=archives", "--from-latest-backup"],
    ["--service=pgbackrest_version", "--target-version=2.60.1"],
)
COMMANDS = ("version", "info", "repo-ls", "repo-get")


class CommandsTest(PluginTestCase):
    def scenario(self):
        """Archives on two timelines, so that the plugin also has to read a history file with repo-get."""
        result = Scenario()
        result.add_archives(timeline=1, first=10, last=14)
        result.add_archives(timeline=2, first=14, last=20)
        result.add_history(timeline=2, switches=[(1, 14)])
        result.add_backup("full", start=10, stop=10)
        return result

    @contextlib.contextmanager
    def logging_prefix(self):
        """A prefix command which writes down what it is asked to run, then runs it.

        Gives the prefix and the list the commands are added to once the block ends.
        """
        commands = []

        with tempfile.TemporaryDirectory() as directory:
            log = os.path.join(directory, "commands.log")
            prefix = os.path.join(directory, "prefix")

            with open(prefix, "w") as file:
                file.write(f'#!/bin/sh\necho "$@" >> {log}\nexec "$@"\n')

            os.chmod(prefix, stat.S_IRWXU)

            yield prefix, commands

            with open(log) as file:
                commands.extend(file.read().splitlines())

    def test_every_command_is_prefixed(self):
        with self.logging_prefix() as (prefix, commands):
            for arguments in SERVICES:
                with self.subTest(arguments=arguments):
                    self.assertStatus(self.check(self.scenario(), f"--prefix={prefix}", *arguments), "OK")

        for command in COMMANDS:
            with self.subTest(command=command):
                self.assertTrue([line for line in commands if f" {command}" in line], commands)

    def test_config(self):
        """--config gives the configuration file to every pgBackRest command but version, which refuses it."""
        with self.logging_prefix() as (prefix, commands):
            for arguments in SERVICES:
                with self.subTest(arguments=arguments):
                    result = self.check(
                        self.scenario(), f"--prefix={prefix}", "--config=/etc/pgbackrest/other.conf", *arguments
                    )
                    self.assertStatus(result, "OK")

        for command in COMMANDS:
            with self.subTest(command=command):
                self.assertTrue([line for line in commands if f" {command}" in line], commands)

        for line in commands:
            with self.subTest(line=line):
                self.assertEqual(" --config=/etc/pgbackrest/other.conf" in line, " version" not in line)

    def test_log_messages_are_ignored(self):
        """pgBackRest can print log messages before its answer, in several formats, and still succeed."""
        messages = (
            "ERROR: [056]: something went wrong",
            "P00   WARN: configuration file contains invalid option 'foo'",
            "2026-01-01 12:00:00.000 P00   WARN: unable to open log file '/var/log/pgbackrest/all-info.log'\n"
            "                                    NOTE: process will continue without log file.",
        )

        for message in messages:
            with self.subTest(message=message):
                noisy = self.scenario()
                noisy.raw["info"] = (message + "\n" + json.dumps(noisy.info()), 0)

                self.assertStatus(self.check(noisy, "--service=retention", "--retention-full=1"), "OK")

    def test_without_config(self):
        """Without --config, pgBackRest is left to use its default configuration file."""
        with self.logging_prefix() as (prefix, commands):
            self.assertStatus(self.check(self.scenario(), f"--prefix={prefix}", "--service=archives"), "OK")

        self.assertNotIn("--config", "\n".join(commands))


class QuotingTest(PluginTestCase):
    """Values given to pgBackRest reach it as they are, whatever they hold: a shell must not interpret them.

    Each value tries to create a file, named by the CPGBR_MARKER environment variable.
    """

    def scenario(self):
        """Archives on two timelines, so that the plugin also has to read a history file with repo-get."""
        result = Scenario()
        result.add_archives(timeline=1, first=10, last=14)
        result.add_archives(timeline=2, first=14, last=20)
        result.add_history(timeline=2, switches=[(1, 14)])
        result.add_backup("full", start=10, stop=10)
        return result

    def run_plugin(self, scenario, *arguments):
        """Run the plugin: return its result and the arguments of each pgBackRest command, {command: [arguments]}.

        Fails when the file the values try to create exists afterwards.
        """
        with tempfile.TemporaryDirectory() as directory:
            log = os.path.join(directory, "commands.log")
            marker = os.path.join(directory, "marker")
            result = self.check(
                scenario, *arguments, stanza=False, env={"FAKE_PGBACKREST_LOG": log, "CPGBR_MARKER": marker}
            )

            self.assertFalse(os.path.exists(marker), f"a value was run as a command\n{result}")

            with open(log) as file:
                commands = [json.loads(line) for line in file]

        return result, {command[0]: command[1:] for command in commands}

    def test_stanza_with_shell_characters(self):
        for stanza in (
            "demo; touch $CPGBR_MARKER",
            "$(touch $CPGBR_MARKER)",
            "`touch $CPGBR_MARKER`",
            "demo\ntouch $CPGBR_MARKER\n",
            "demo\n",
            "it's a stanza",
        ):
            with self.subTest(stanza=stanza):
                result, commands = self.run_plugin(self.scenario(), "--service=archives", f"--stanza={stanza}")

                self.assertIn(f"--stanza={stanza}", commands["info"])
                # The fake pgbackrest only knows the stanza of the scenario
                self.assertStatus(result, "UNKNOWN", "pgbackrest info did not return the stanza")

    def test_config_with_shell_characters(self):
        config = "/etc/pgbackrest/my file.conf $(touch $CPGBR_MARKER)"
        result, commands = self.run_plugin(self.scenario(), "--service=archives", "--stanza=demo", f"--config={config}")

        self.assertStatus(result, "OK")

        for command in ("info", "repo-ls", "repo-get"):
            with self.subTest(command=command):
                self.assertIn(f"--config={config}", commands[command])

    def test_repo_with_shell_characters(self):
        repo = "1; touch $CPGBR_MARKER"
        _, commands = self.run_plugin(self.scenario(), "--service=archives", "--stanza=demo", f"--repo={repo}")

        self.assertIn(f"--repo={repo}", commands["info"])

    def test_file_name_of_the_repository(self):
        """The name of a history file comes from the repository: whoever can write there chooses it."""
        scenario = self.scenario()
        path = f"{scenario.archive_path}/00000002.history"
        renamed = f"{scenario.archive_path}/$(touch $CPGBR_MARKER)00000002.history"

        for store in (scenario.files["1"], scenario.content["1"]):
            store[renamed] = store.pop(path)

        result, commands = self.run_plugin(scenario, "--service=archives", "--stanza=demo")

        self.assertStatus(result, "OK")
        self.assertIn(renamed, commands["repo-get"])

    def test_usual_values_are_not_quoted(self):
        """The command is the same as before for the values everybody uses: it is run without a shell."""
        scenario = self.scenario()
        result = self.check(scenario, "--service=archives", "--config=/etc/pgbackrest/pgbackrest.conf", "--debug")

        self.assertIn(
            f"info --stanza=demo --output=json --log-level-console=error --config=/etc/pgbackrest/pgbackrest.conf'\n",
            result.stderr,
        )
        self.assertIn(f"repo-get --stanza=demo {scenario.archive_path}/00000002.history ", result.stderr)
