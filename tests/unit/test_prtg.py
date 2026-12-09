"""The prtg output format, checked against the rules of the PRTG manual."""

import re

from harness.plugin import prtg_problems
from unit.base import PluginTestCase
from unit.scenario import Scenario


def scenario():
    result = Scenario()
    result.add_archives(timeline=1, first=10, last=20, age=120)
    result.add_backup("full", start=10, stop=10)
    return result


class PrtgRulesTest(PluginTestCase):
    """The prtg output against what the PRTG manual asks from the sensors reading XML (see harness/plugin.py).

    There is no PRTG server to give the output to: these rules stand for it.
    """

    def test_rules(self):
        """The rules do refuse what PRTG would not read, and accept what its manual allows."""
        channel = "<result><channel>{}</channel><value>{}</value>{}</result>"
        valid = channel.format("status", 0, "")

        for document, problem in (
            ("STATUS OK - not XML", "not XML"),
            (f"DEBUG: a message\n<prtg>{valid}</prtg>", "not XML"),
            (f"<prtg>{valid}</prtg><prtg>{valid}</prtg>", "not XML"),
            (f"<nagios>{valid}</nagios>", "the root element is <nagios>"),
            ("<prtg><text>OK</text></prtg>", "no <result>"),
            (f"<prtg>{valid}<error>1</error></prtg>", "<error> and <result> in the same answer"),
            (f"<prtg>{valid}<message>OK</message></prtg>", "unknown element <message>"),
            (f"<prtg>{valid}<text>a</text><text>b</text></prtg>", "more than one <text>"),
            (f"<prtg>{valid}<text>{'a' * 2001}</text></prtg>", "<text> of 2001 characters"),
            (f"<prtg>{valid}<text>{'&amp;' * 401}</text></prtg>", "<text> of 2005 characters"),
            (f"<prtg>{valid}<text>backup #2</text></prtg>", "# in <text>"),
            (f"<prtg>{valid * 2}</prtg>", "channel status given 2 times"),
            ("<prtg>" + "".join(channel.format(n, n, "") for n in range(51)) + "</prtg>", "51 channels"),
            ("<prtg><result><value>1</value></result></prtg>", "<result> without a channel name"),
            ("<prtg><result><channel>age</channel></result></prtg>", "channel age: no <value>"),
            (f"<prtg>{channel.format('age', '10s', '')}</prtg>", "the value '10s' is not a number"),
            (f"<prtg>{channel.format('age', '', '')}</prtg>", "the value '' is not a number"),
            (f"<prtg>{channel.format('age', 'inf', '')}</prtg>", "the value 'inf' is not a number"),
            (f"<prtg>{channel.format('size', '1e+20', '')}</prtg>", "the value '1e+20' is not a number"),
            (f"<prtg>{channel.format('size', '1.5', '')}</prtg>", "the value '1.5' is not a number"),
            (f"<prtg>{channel.format('age', 10, '<Unit>Seconds</Unit>')}</prtg>", "unknown unit Seconds"),
            (f"<prtg>{channel.format('size', 10, '<Unit>bytesdisk</Unit>')}</prtg>", "unknown unit bytesdisk"),
            (f"<prtg>{channel.format('age', 10, '<Units>Count</Units>')}</prtg>", "unknown element <Units>"),
            (f"<prtg>{channel.format('age', 10, '<LimitMode>yes</LimitMode>')}</prtg>", "<limitmode> is 'yes'"),
            (f"<prtg>{channel.format('age', 10, '<LimitMaxError>1h</LimitMaxError>')}</prtg>", "the limit '1h'"),
        ):
            with self.subTest(document=document[:60]):
                self.assertIn(problem, "; ".join(prtg_problems(document)))

        for document in (
            f"<prtg>{valid}</prtg>",
            f"<prtg>{valid}<text>OK</text></prtg>\n",
            f"<prtg>{valid}<text>{'&amp;' * 400}</text></prtg>",
            f'<?xml version="1.0" encoding="UTF-8" ?><prtg>{valid}</prtg>',
            "<prtg><error>1</error><text>an error</text></prtg>",
            "<PRTG><RESULT><CHANNEL>age</CHANNEL><VALUE>-1</VALUE><UNIT>TimeSeconds</UNIT></RESULT></PRTG>",
            f"<prtg>{channel.format('size', '1.5', '<Float>1</Float><Unit>BytesDisk</Unit>')}</prtg>",
            "<prtg>" + "".join(channel.format(n, n, "") for n in range(50)) + "</prtg>",
        ):
            with self.subTest(document=document[:60]):
                self.assertEqual(prtg_problems(document), [])

    def test_retention_channels(self):
        """Every channel the retention service can have, with the unit PRTG knows for it."""
        backups = Scenario()
        backups.add_archives(timeline=1, first=10, last=20)
        backups.add_backup("full", start=10, stop=10, age=7200)
        backups.add_backup("diff", start=12, stop=12, age=3600)
        backups.add_backup("incr", start=14, stop=14, age=1800)
        backups.backup_lock = {"held": True, "size": 1000, "size-cplt": 420}

        for arguments, status in ((["--retention-age-to-full=4h"], "OK"), (["--retention-age-to-full=1h"], "CRITICAL")):
            with self.subTest(status=status):
                result = self.check(backups, "--service=retention", "--output=prtg", *arguments)

                self.assertStatus(result, status)
                self.assertEqual(
                    list(result.prtg),
                    [
                        "status",
                        "full",
                        "diff",
                        "incr",
                        "latest_bck_age",
                        "latest_bck_duration",
                        "latest_bck_db_size",
                        "latest_bck_size",
                        "latest_bck_repo_size",
                        "latest_full_age",
                        "oldest_bck_age",
                        "backups_repo_size",
                        "backup_progress",
                    ],
                )
                self.assertEqual(
                    dict(re.findall(r"<channel>(\w+)</channel><value>\d+</value><Unit>(\w+)</Unit>", result.stdout)),
                    {
                        "full": "Count",
                        "diff": "Count",
                        "incr": "Count",
                        "latest_bck_age": "TimeSeconds",
                        "latest_bck_duration": "TimeSeconds",
                        "latest_bck_db_size": "BytesDisk",
                        "latest_bck_size": "BytesDisk",
                        "latest_bck_repo_size": "BytesDisk",
                        "latest_full_age": "TimeSeconds",
                        "oldest_bck_age": "TimeSeconds",
                        "backups_repo_size": "BytesDisk",
                        "backup_progress": "Percent",
                    },
                )
                # What is not a number goes to the message
                self.assertRegex(
                    result.prtg_text, r" - latest_bck=\S+, latest_bck_type=incr, latest_full=\S+, oldest_bck="
                )

    def test_archives_channels(self):
        """Every channel the archives service can have, in each status."""
        complete = scenario()
        missing = Scenario()
        missing.add_archives(timeline=1, first=10, last=20, skip=[15])
        missing.add_backup("full", start=10, stop=10)
        between = Scenario()
        between.add_archives(timeline=1, first=10, last=20, skip=[12])
        between.add_backup("full", start=10, stop=10, age=7200)
        between.add_backup("full", start=14, stop=14, age=3600)
        empty = Scenario()
        empty.add_backup("full", start=10, stop=10)
        common = ["status", "latest_archive_age", "num_unique_archives", "archives_size"]

        for archives, status, channels in (
            (complete, "OK", common),
            # A segment missing between two backups is not counted in the performance data
            (between, "WARNING", common),
            (missing, "CRITICAL", [*common, "num_missing_archives"]),
            (empty, "UNKNOWN", ["status"]),
        ):
            with self.subTest(status=status):
                result = self.check(archives, "--service=archives", "--output=prtg")

                self.assertStatus(result, status)
                self.assertEqual(list(result.prtg), channels)
                # The limits of the first channel turn the status into the one of the sensor: above 0 is a warning,
                # above 1 an error
                self.assertEqual(result.prtg["status"], str(result.rc))
                self.assertIn(
                    f"<result><channel>status</channel><value>{result.rc}</value><LimitMaxWarning>0</LimitMaxWarning>"
                    "<LimitMaxError>1</LimitMaxError><LimitMode>1</LimitMode></result>",
                    result.stdout,
                )

    def test_large_sizes(self):
        """Sizes of several petabytes stay whole numbers of bytes."""
        large = scenario()
        large.backups[-1]["info"] = {"delta": 2**52, "repository": {"delta": 2**51}, "size": 2**53 + 1}

        channels = self.check(large, "--service=retention", "--output=prtg").prtg

        self.assertEqual(channels["latest_bck_db_size"], str(2**53 + 1))
        self.assertEqual(channels["latest_bck_size"], str(2**52))
        self.assertEqual(channels["backups_repo_size"], str(2**51))

    def test_number_sign_in_the_message(self):
        """PRTG clips a message at a number sign: the prtg output has a space instead, the other formats keep it."""
        broken = scenario()
        broken.status = (99, "other")
        broken.repo_status[1] = (99, "[FileMissingError] unable to open '/backup#1/backup.info' #2")
        failing = scenario()
        failing.raw["info"] = ("P00  ERROR: [041]: unable to open '/backup#1/backup.info' #2", 41)

        for problem, status in ((broken, "CRITICAL"), (failing, "UNKNOWN")):
            with self.subTest(status=status):
                result = self.check(problem, "--service=retention", "--output=prtg")

                self.assertStatus(result, status)
                self.assertIn("unable to open '/backup 1/backup.info'  2", result.prtg_text)
                self.assertStatus(self.check(problem, "--service=retention"), status, "'/backup#1/backup.info' #2")

    def test_long_message(self):
        """PRTG does not take a message of more than 2000 characters: a longer one is cut, and ends with "..."."""
        many_errors = Scenario()
        many_errors.add_archives(timeline=1, first=10, last=60)

        for number in range(40):
            many_errors.add_backup("full", start=10 + number, stop=10 + number, age=4000 - 60 * number, error=True)

        nagios = self.check(many_errors, "--service=retention")
        result = self.check(many_errors, "--service=retention", "--output=prtg")

        self.assertStatus(result, "CRITICAL")
        self.assertGreater(len(nagios.message), 2000)
        self.assertEqual(len(result.prtg_text), 2000)
        # The message is the one of the default format, as far as it fits
        self.assertEqual(result.prtg_text, f"BACKUPS_RETENTION CRITICAL - {nagios.message}"[:1997] + "...")
        # The channels are all there
        self.assertEqual(result.prtg["full"], "40")

    def test_long_message_with_escaped_characters(self):
        """The cut of a long message leaves no part of an escaped character, wherever it falls."""
        for shift in range(5):
            with self.subTest(shift=shift):
                broken = scenario()
                broken.status = (99, "other")
                broken.repo_status[1] = (99, "a" * shift + "<&>" * 700)

                result = self.check(broken, "--service=retention", "--output=prtg")
                written = re.search(r"<text>(.*)</text>", result.stdout).group(1)

                # result.prtg tells that the output is XML which follows the rules, as for any other test
                self.assertEqual(result.prtg["status"], "2")
                self.assertRegex(written, r"(&lt;|&amp;|&gt;)\.\.\.$")
                self.assertLessEqual(len(written), 2000)
                self.assertGreater(len(written), 2000 - len("&amp;"))
                self.assertRegex(result.prtg_text, r"^BACKUPS_RETENTION CRITICAL - repo1: a*(<&>)+<?&?\.\.\.$")
