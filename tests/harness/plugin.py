"""Result of a check_pgbackrest run, parsed for easy assertions in the tests."""

import json
import re
import xml.etree.ElementTree
import xml.sax.saxutils
from dataclasses import dataclass

# Nagios exit codes
STATUS = {0: "OK", 1: "WARNING", 2: "CRITICAL", 3: "UNKNOWN"}


# What PRTG accepts from an "EXE/Script Advanced" or "SSH Script Advanced" sensor, as its manual tells it
# (https://www.paessler.com/manuals/prtg/custom_sensors). There is no PRTG server to try the output on: it only runs
# on Windows and is not free software.
PRTG_UNITS = {
    "BytesBandwidth",
    "BytesDisk",
    "Temperature",
    "Percent",
    "TimeResponse",
    "TimeSeconds",
    "Custom",
    "Count",
    "CPU",
    "BytesFile",
    "SpeedDisk",
    "SpeedNet",
    "TimeHours",
}
# Elements of a <result>, in lower case: PRTG does not look at the case of the names
PRTG_RESULT_TAGS = {
    "channel",
    "value",
    "unit",
    "customunit",
    "speedsize",
    "volumesize",
    "speedtime",
    "mode",
    "float",
    "decimalmode",
    "warning",
    "showchart",
    "showtable",
    "limitmaxerror",
    "limitmaxwarning",
    "limitminwarning",
    "limitminerror",
    "limiterrormsg",
    "limitwarningmsg",
    "limitmode",
    "valuelookup",
    "notifychanged",
}
PRTG_MAX_CHANNELS = 50
PRTG_MAX_TEXT = 2000


def prtg_problems(output):
    """What is wrong with the output of --output=prtg according to the PRTG manual: an empty list when it is valid."""
    try:
        root = xml.etree.ElementTree.fromstring(output)
    except xml.etree.ElementTree.ParseError as error:
        return [f"not XML ({error})"]

    if root.tag.lower() != "prtg":
        return [f"the root element is <{root.tag}>, not <prtg>"]

    problems = []
    results = [child for child in root if child.tag.lower() == "result"]
    texts = [child for child in root if child.tag.lower() == "text"]
    errors = [child for child in root if child.tag.lower() == "error"]

    for child in root:
        if child.tag.lower() not in ("result", "text", "error"):
            problems.append(f"unknown element <{child.tag}>")

    # A sensor returns channels, or an error which cannot come with any channel
    if results and errors:
        problems.append("<error> and <result> in the same answer")
    if not results and not errors:
        problems.append("no <result>")
    if len(results) > PRTG_MAX_CHANNELS:
        problems.append(f"{len(results)} channels, more than {PRTG_MAX_CHANNELS}")
    if len(texts) > 1:
        problems.append("more than one <text>")

    for text in texts:
        message = text.text or ""
        # The manual does not tell whether an escaped character counts for one: the limit is checked on the text as
        # it is written in the XML, which is never shorter
        length = len(xml.sax.saxutils.escape(message))

        if length > PRTG_MAX_TEXT:
            problems.append(f"<text> of {length} characters, more than {PRTG_MAX_TEXT}")
        # PRTG cuts the message at a number sign
        if "#" in message:
            problems.append("# in <text>")

    channels = []

    for result in results:
        fields = {}

        for child in result:
            name = child.tag.lower()

            if name not in PRTG_RESULT_TAGS:
                problems.append(f"unknown element <{child.tag}> in a <result>")
            if name in fields:
                problems.append(f"<{child.tag}> twice in a <result>")

            fields[name] = child.text or ""

        channel = fields.get("channel", "")
        channels.append(channel)

        if not channel:
            problems.append("<result> without a channel name")
        if "value" not in fields:
            problems.append(f"channel {channel}: no <value>")
            continue

        # A value is an integer, unless the channel is declared as a float
        if fields.get("float", "0") not in ("0", "1"):
            problems.append(f"channel {channel}: <Float> is {fields['float']}")

        number = r"-?[0-9]+(\.[0-9]+)?" if fields.get("float") == "1" else r"-?[0-9]+"

        if not re.fullmatch(number, fields["value"]):
            problems.append(f"channel {channel}: the value {fields['value']!r} is not a number PRTG reads")
        if "unit" in fields and fields["unit"] not in PRTG_UNITS:
            problems.append(f"channel {channel}: unknown unit {fields['unit']}")

        for name in ("limitmaxerror", "limitmaxwarning", "limitminwarning", "limitminerror"):
            if name in fields and not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", fields[name]):
                problems.append(f"channel {channel}: the limit {fields[name]!r} is not a number")

        for name in ("limitmode", "warning", "showchart", "showtable"):
            if name in fields and fields[name] not in ("0", "1"):
                problems.append(f"channel {channel}: <{name}> is {fields[name]!r}, not 0 or 1")

    for channel in sorted(set(channels)):
        if channel and channels.count(channel) > 1:
            problems.append(f"channel {channel} given {channels.count(channel)} times")

    return problems


@dataclass
class PluginResult:
    """Exit code and output of one check_pgbackrest execution."""

    rc: int
    stdout: str
    stderr: str

    @property
    def status(self):
        """Nagios status matching the exit code, or 'ERROR' when the plugin died."""
        return STATUS.get(self.rc, "ERROR")

    @property
    def message(self):
        """Message part of the default (nagios) output: 'SERVICE STATUS - message | perfdata'."""
        text = self.stdout.split(" | ", 1)[0]
        return text.split(" - ", 1)[1] if " - " in text else ""

    @property
    def perfdata(self):
        """Values after the '|' of the default (nagios) output, as a dictionary of strings."""
        if " | " not in self.stdout:
            return {}

        values = {}

        for item in self.stdout.split(" | ", 1)[1].split():
            if "=" in item:
                key, value = item.split("=", 1)
                values[key] = value

        return values

    @property
    def json(self):
        """Decoded output of a run using --output=json."""
        return json.loads(self.stdout)

    @property
    def prtg(self):
        """Channels of a run using --output=prtg, as {name: value}. Raises when PRTG would not accept the output."""
        problems = prtg_problems(self.stdout)

        if problems:
            raise AssertionError("not a valid PRTG result: " + "; ".join(problems) + f"\n{self}")

        root = xml.etree.ElementTree.fromstring(self.stdout)
        return {result.findtext("channel"): result.findtext("value") for result in root.iter("result")}

    @property
    def prtg_text(self):
        """Message of a run using --output=prtg."""
        return xml.etree.ElementTree.fromstring(self.stdout).findtext("text")

    def __str__(self):
        return f"exit code {self.rc} ({self.status})\n--- stdout ---\n{self.stdout}\n--- stderr ---\n{self.stderr}"
