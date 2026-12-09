"""The pgBackRest versions the plugin accepts. The messages of the services about versions are in test_messages.py."""

from unit.base import PluginTestCase
from unit.scenario import Scenario


def scenario(version):
    result = Scenario(version=version)
    result.add_archives(timeline=1, first=10, last=20)
    result.add_backup("full", start=10, stop=10)
    return result


class VersionTest(PluginTestCase):
    def test_supported_versions(self):
        """The numbers of a version are compared one by one: 2.100.0 is newer than 2.55.0."""
        for version in ("2.55.0", "2.55.1", "2.60.1", "2.61.0dev", "2.100.0", "3.0.0", "10.0.0"):
            with self.subTest(version=version):
                result = self.check(scenario(version), "--service=retention", "--retention-full=1")
                self.assertStatus(result, "OK")

    def test_unsupported_versions(self):
        for version in ("1.99.0", "2.09", "2.32", "2.52", "2.52.1", "2.54.2", "2.54.2dev"):
            with self.subTest(version=version):
                result = self.check(scenario(version), "--service=retention", "--retention-full=1")
                self.assertStatus(
                    result, "UNKNOWN", f"pgBackRest {version} is not supported: 2.55.0 or above is required"
                )
