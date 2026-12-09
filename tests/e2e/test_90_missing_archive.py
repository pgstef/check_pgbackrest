"""A WAL segment missing from the archive. Runs last: it damages the repository, then repairs it."""

import json

from e2e.base import ClusterTestCase


class MissingArchiveTest(ClusterTestCase):
    def repair(self):
        """Take enough full backups for pgBackRest to expire everything older than the gap."""
        self.backup("full")
        self.backup("full")

    def test_missing_archive(self):
        cluster = self.cluster
        stanza = cluster.config.stanza
        cluster.switch_wal(3)

        # Find the archived segments of the current timeline in repo1
        archive_id = [item for item in cluster.info()["archive"] if item["database"]["repo-key"] == 1][-1]["id"]
        archive_path = f"archive/{stanza}/{archive_id}"
        listing = json.loads(cluster.pgbackrest(f"repo-ls --repo=1 --recurse --output=json {archive_path}").stdout)
        timeline = cluster.psql("SELECT lpad(upper(to_hex(timeline_id)), 8, '0') FROM pg_control_checkpoint()")
        segments = sorted(
            path
            for path, details in listing.items()
            if details["type"] == "file" and path.split("/")[-1].startswith(timeline) and ".history" not in path
        )

        # Remove one that has segments before and after it
        removed = segments[-2]
        segment = removed.split("/")[-1][:24]
        self.addCleanup(self.repair)
        cluster.pgbackrest(f"repo-rm --repo=1 {archive_path}/{removed}")

        result = self.check("--service=archives", "--repo=1")
        self.assertStatus(result, "CRITICAL", f"wrong sequence, 1 missing file(s) ({segment} / {segment})")

        if self.multi_repo:
            # The segment is still in the other repository, the archive is complete when both are considered
            self.assertStatus(self.check("--service=archives"), "OK")

        self.repair()
        self.assertStatus(self.check("--service=archives", "--repo=1"), "OK")
