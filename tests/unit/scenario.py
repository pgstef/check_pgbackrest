"""Builder of scenarios for the fake pgbackrest command.

A scenario describes what the repositories contain: backups, archived WAL segments and timeline history files.
Everything is expressed relative to "now", so that ages are stable whenever the tests run.

Example, a full backup followed by ten archived WAL segments:

    scenario = Scenario()
    scenario.add_archives(timeline=1, first=10, last=20)
    scenario.add_backup("full", start=10, stop=10)
"""

import hashlib
import json
import re
import time


# The time it is for the scenarios, and for check_pgbackrest when the unit tests run it (see FixedTime.pm): a fixed
# date, 2026-01-01 12:00:00 UTC, so that backup labels and ages are the same on every run.
NOW = 1767268800


class Scenario:
    def __init__(self, stanza="demo", version="2.60.1", pg_version="19", segment_size_mb=16, repos=(1,)):
        self.stanza = stanza
        self.version = version
        self.pg_version = pg_version
        # Databases the stanza has known, as (id, PostgreSQL version): upgrade() adds one, like stanza-upgrade does
        self.databases = [(1, pg_version)]
        # Size of a WAL segment in the fake PostgreSQL instance (initdb --wal-segsize)
        self.segment_size_mb = segment_size_mb
        self.repos = list(repos)
        self.now = NOW
        self.backups = []
        # Repository content: {repo key: {path: details}} and {repo key: {path: text}}
        self.files = {str(repo): {} for repo in self.repos}
        self.content = {str(repo): {} for repo in self.repos}
        # To make a pgBackRest command print something else than its normal answer, or fail:
        # {command: (output, exit code)}, for example {"info": ("ERROR: [041]: unable to open file", 41)}
        self.raw = {}
        # Status reported by `pgbackrest info` for the stanza, and for a repository: {repo key: (code, message)}
        # None stands for what pgBackRest reports by itself: see stanza_status()
        self.status = None
        self.repo_status = {}
        # To make `pgbackrest info` disagree with the content of a repository: {repo key: (min, max)} replaces the
        # first and last archived WAL segments it reports, {repo key: id} the system identifier of the database,
        # {repo key: version} its PostgreSQL version
        self.archive_range = {}
        self.system_id = {}
        self.db_version = {}
        # What pgBackRest reports about a backup in progress, for example {"held": True, "size": 1000, "size-cplt": 420}
        self.backup_lock = {"held": False}

    # ------------------------------------------------------------------------------------------------------------------
    # WAL arithmetic
    # ------------------------------------------------------------------------------------------------------------------
    @property
    def segments_per_log(self):
        """Number of WAL segments sharing the same 'log' part (the middle 8 hex digits of the file name)."""
        return 0x100000000 // (self.segment_size_mb * 1024 * 1024)

    def wal(self, timeline, number):
        """Name of the WAL segment with the given absolute number on a timeline."""
        return f"{timeline:08X}{number // self.segments_per_log:08X}{number % self.segments_per_log:08X}"

    def lsn(self, number, offset=0x60):
        """LSN located `offset` bytes after the start of a WAL segment, formatted as in a history file."""
        position = number * self.segment_size_mb * 1024 * 1024 + offset
        return f"{position >> 32:X}/{position & 0xFFFFFFFF:X}"

    @property
    def db_id(self):
        """Id of the current database of the stanza."""
        return self.databases[-1][0]

    @property
    def archive_id(self):
        return f"{self.pg_version}-{self.db_id}"

    @property
    def archive_path(self):
        return f"archive/{self.stanza}/{self.archive_id}"

    # ------------------------------------------------------------------------------------------------------------------
    # Repository content
    # ------------------------------------------------------------------------------------------------------------------
    def upgrade(self, pg_version):
        """Upgrade PostgreSQL and the stanza: archives and backups added from now on belong to a new database."""
        self.pg_version = pg_version
        self.databases.append((self.db_id + 1, pg_version))

    def add_archives(self, timeline, first, last, repo=1, age=60, compress="zst", skip=(), partial=False):
        """Archive the WAL segments numbered first..last of a timeline, except the numbers listed in `skip`.

        With `partial` they are unfinished segments (`.partial`), as a promoted standby archives the last one of its
        previous timeline: pgBackRest leaves them out of the range of archives it reports.
        """
        for number in range(first, last + 1):
            if number in skip:
                continue

            name = self.wal(timeline, number)
            checksum = hashlib.sha1(name.encode()).hexdigest()
            extension = f".{compress}" if compress else ""
            suffix = ".partial" if partial else ""
            path = f"{self.archive_path}/{name[:16]}/{name}{suffix}-{checksum}{extension}"
            self.files[str(repo)][path] = {"type": "file", "size": 1024, "time": self.now - age}

    def add_history(self, timeline, switches, repo=1):
        """Archive the history file of a timeline.

        `switches` lists the previous timelines as (timeline, WAL segment number where it ended) tuples.
        """
        lines = [f"{parent}\t{self.lsn(number)}\tno recovery target specified\n" for parent, number in switches]
        path = f"{self.archive_path}/{timeline:08X}.history"
        self.files[str(repo)][path] = {"type": "file", "size": 64, "time": self.now - 60}
        self.content[str(repo)][path] = "".join(lines)

    def fulls(self, repo):
        return [
            backup for backup in self.backups if backup["type"] == "full" and backup["database"]["repo-key"] == repo
        ]

    def label(self, backup_type, age, repo):
        """The label pgBackRest gives to a backup which ended `age` seconds ago."""
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(self.now - age))

        if backup_type == "full":
            return f"{stamp}F"

        return f"{self.fulls(repo)[-1]['label']}_{stamp}{'D' if backup_type == 'diff' else 'I'}"

    def add_backup_directory(self, backup_type, age, repo=1):
        """Add the directory of a backup which `pgbackrest info` does not report, and return its label.

        This is what an expired backup which could not be removed leaves in a repository, and also what a running
        backup, or an interrupted one, looks like.
        """
        label = self.label(backup_type, age, repo)
        path = f"backup/{self.stanza}/{label}/backup.manifest.copy"
        self.files[str(repo)][path] = {"type": "file", "size": 2048, "time": self.now - age}

        return label

    def add_backup(
        self, backup_type, start, stop, timeline=1, age=3600, duration=10, repo=1, error=False, in_repo=True
    ):
        """Add a backup which started and stopped at the given WAL segment numbers, and ended `age` seconds ago.

        Returns its label. `in_repo=False` leaves the backup in `pgbackrest info` but removes its directory.
        `start=None` is a backup taken offline (--no-online), which has no WAL position and no backup history file.

        As PostgreSQL does at the end of a backup, the backup history file, named after the segment where the backup
        started, is archived in every repository.
        """
        fulls = self.fulls(repo)
        label = self.label(backup_type, age, repo)

        self.backups.append(
            {
                "archive": {
                    "start": None if start is None else self.wal(timeline, start),
                    "stop": None if start is None else self.wal(timeline, stop),
                },
                "backrest": {"format": 5, "version": self.version},
                "database": {"id": self.db_id, "repo-key": repo},
                "error": error,
                # Size of the database, of what the backup copied and of what it uses in the repository; then the
                # size in the repository of everything needed to restore it, which pgBackRest does not always give
                "info": {"delta": 1024, "repository": {"delta": 512, "size": 2048}, "size": 4096},
                "label": label,
                "prior": None if backup_type == "full" else fulls[-1]["label"],
                "reference": None if backup_type == "full" else [fulls[-1]["label"]],
                "timestamp": {"start": self.now - age - duration, "stop": self.now - age},
                "type": backup_type,
            }
        )

        if in_repo:
            path = f"backup/{self.stanza}/{label}/backup.manifest"
            self.files[str(repo)][path] = {"type": "file", "size": 2048, "time": self.now - age}

        if start is None:
            return label

        name = self.wal(timeline, start)

        for files in self.files.values():
            path = f"{self.archive_path}/{name[:16]}/{name}.00000028.backup"
            files[path] = {"type": "file", "size": 400, "time": self.now - age}

        return label

    # ------------------------------------------------------------------------------------------------------------------
    # Output
    # ------------------------------------------------------------------------------------------------------------------
    def stanza_status(self):
        """Status of the stanza: the one set by the test, or the one pgBackRest gives.

        When the current database is not the same in every repository, pgBackRest reports the stanza in error while
        the status of each repository stays "ok".
        """
        if self.status is not None:
            return self.status

        current = {
            (self.system_id.get(repo, 7000000000000000000 + self.db_id), self.db_version.get(repo, self.pg_version))
            for repo in self.repos
        }

        return (5, "database mismatch across repos") if len(current) > 1 else (0, "ok")

    def info(self):
        """What `pgbackrest info --output=json` prints for this scenario."""
        archive = []

        for repo in self.repos:
            for db_id, pg_version in self.databases:
                archive_id = f"{pg_version}-{db_id}"
                # Only WAL segments count: not the history files of timelines and backups
                names = sorted(
                    path.split("/")[-1][:24]
                    for path in self.files[str(repo)]
                    if path.startswith(f"archive/{self.stanza}/{archive_id}/")
                    and re.search(r"/[0-9A-F]{24}-[0-9a-f]{40}[^/]*$", path)
                )
                # pgBackRest gives the current database even without any WAL segment, with null as range
                if names or db_id == self.db_id:
                    first, last = (names[0], names[-1]) if names else (None, None)

                    if db_id == self.db_id:
                        first, last = self.archive_range.get(repo, (first, last))

                    archive.append(
                        {"database": {"id": db_id, "repo-key": repo}, "id": archive_id, "max": last, "min": first}
                    )

        repos = []
        for repo in self.repos:
            code, message = self.repo_status.get(repo, (0, "ok"))
            repos.append({"cipher": "none", "key": repo, "status": {"code": code, "message": message}})

        status = self.stanza_status()

        return [
            {
                "archive": archive,
                "backup": sorted(self.backups, key=lambda backup: backup["timestamp"]["stop"]),
                "cipher": "none",
                "db": [
                    {
                        "id": db_id,
                        "repo-key": repo,
                        # pg_upgrade gives a new system identifier to the instance
                        "system-id": (
                            self.system_id.get(repo, 7000000000000000000 + db_id)
                            if db_id == self.db_id
                            else 7000000000000000000 + db_id
                        ),
                        "version": self.db_version.get(repo, pg_version) if db_id == self.db_id else pg_version,
                    }
                    for repo in self.repos
                    for db_id, pg_version in self.databases
                ],
                "name": self.stanza,
                "repo": repos,
                "status": {
                    "code": status[0],
                    "lock": {"backup": self.backup_lock, "restore": {"held": False}},
                    "message": status[1],
                },
            }
        ]

    def write(self, path):
        """Write the scenario file read by the fake pgbackrest command."""
        scenario = {
            "version": self.version,
            "info": self.info(),
            "files": self.files,
            "content": self.content,
            "raw": self.raw,
        }

        with open(path, "w") as file:
            json.dump(scenario, file, indent=2)
