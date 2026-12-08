"""Description of a test cluster: what to deploy, and where its state is saved."""

import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass, field

TESTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_DIR = os.path.dirname(TESTS_DIR)
STATE_DIR = os.path.join(TESTS_DIR, ".clusters")

# Supported distributions: name -> (family, base image). The family selects the install scripts in docker/scripts.
DISTROS = {
    "el9": ("rhel", "rockylinux/rockylinux:9"),
    "el10": ("rhel", "rockylinux/rockylinux:10"),
    "debian12": ("debian", "debian:12"),
    "debian13": ("debian", "debian:13"),
    "ubuntu2404": ("debian", "ubuntu:24.04"),
    "ubuntu2604": ("debian", "ubuntu:26.04"),
}

FLAVORS = ("pgdg", "percona")
REPO_TYPES = ("posix", "s3", "azure")
PLUGIN_SOURCES = ("dev", "package")
# How WAL segments encrypted by pg_tde are archived: see "Percona Distribution and pg_tde" in README.md
TDE_WAL_MODES = ("wrapper", "direct")

S3_IMAGE = "chrislusf/seaweedfs:4.41"
AZURE_IMAGE = "mcr.microsoft.com/azure-storage/azurite"
ICINGA_IMAGE = "icinga/icinga2:2.16"


@dataclass
class ClusterConfig:
    """Everything that defines a test cluster. One instance is one row of the test matrix."""

    name: str = "default"
    distro: str = "debian13"
    pg_version: str = "19"
    flavor: str = "pgdg"
    # Encrypt tables with pg_tde (percona flavor only)
    tde: bool = False
    # Also encrypt WAL with pg_tde, when not empty. "wrapper": WAL segments are archived and restored through
    # pg_tde_archive_decrypt and pg_tde_restore_encrypt, as documented by Percona. "direct": pgBackRest archives the
    # segments as PostgreSQL wrote them, still encrypted by pg_tde, in repositories it does not encrypt itself.
    tde_wal: str = ""
    # Dedicated repository host reached over TLS; without it the PostgreSQL hosts access the repositories directly
    repo_host: bool = False
    # Backups copy the data files from the standby instead of the primary (backup-standby=y). Needs the repository
    # host, which is the one knowing both PostgreSQL hosts.
    backup_standby: bool = False
    # Add an Icinga 2 host, which runs check_pgbackrest on every pgBackRest host over SSH
    icinga2: bool = False
    # One entry per pgBackRest repository, in order: repo1, repo2...
    repos: list = field(default_factory=lambda: ["posix"])
    # Each of these is "package", a local directory, or a git URL optionally followed by #reference (a branch, a tag,
    # a full commit id or pull/NUMBER/head). Anything else than "package" is built from sources while building the
    # image.
    pgbackrest: str = "package"
    postgres: str = "package"
    pg_tde: str = "package"
    # "dev" tests check_pgbackrest from this working tree, "package" the one installed from the PGDG repositories
    plugin: str = "dev"
    stanza: str = "demo"

    def validate(self):
        """Raise ValueError when the combination of settings is not supported."""
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", self.name):
            raise ValueError("cluster name must contain only lowercase letters, digits and dashes")
        if self.distro not in DISTROS:
            raise ValueError(f"unknown distro '{self.distro}', expected one of: {', '.join(DISTROS)}")
        if self.flavor not in FLAVORS:
            raise ValueError(f"unknown flavor '{self.flavor}', expected one of: {', '.join(FLAVORS)}")
        if self.plugin not in PLUGIN_SOURCES:
            raise ValueError(f"unknown plugin source '{self.plugin}', expected one of: {', '.join(PLUGIN_SOURCES)}")
        if not self.repos:
            raise ValueError("at least one repository is required")
        for repo_type in self.repos:
            if repo_type not in REPO_TYPES:
                raise ValueError(f"unknown repository type '{repo_type}', expected one of: {', '.join(REPO_TYPES)}")
        if self.backup_standby and not self.repo_host:
            raise ValueError("backups from the standby require the repository host (--repo-host)")
        if self.tde and self.flavor != "percona":
            raise ValueError("pg_tde requires the percona flavor")
        if self.tde_wal and not self.tde:
            raise ValueError("WAL encryption requires pg_tde")
        if self.tde_wal and self.tde_wal not in TDE_WAL_MODES:
            raise ValueError(
                f"unknown WAL archiving mode '{self.tde_wal}', expected one of: {', '.join(TDE_WAL_MODES)}"
            )
        if self.pg_tde != "package" and self.flavor != "percona":
            raise ValueError("building pg_tde requires the percona flavor")
        if self.tde and self.postgres != "package" and self.pg_tde == "package":
            raise ValueError(
                "the packaged pg_tde cannot be loaded by a PostgreSQL built from sources: build pg_tde too (--pg-tde)"
            )
        if self.plugin == "package" and self.flavor != "pgdg":
            raise ValueError("the packaged check_pgbackrest is only installed with the pgdg flavor")
        for name, source in self.sources.items():
            if self.source_type(source) == "path" and not os.path.isdir(source):
                raise ValueError(f"{name} source directory '{source}' does not exist")

    # ------------------------------------------------------------------------------------------------------------------
    # Derived values
    # ------------------------------------------------------------------------------------------------------------------
    @property
    def family(self):
        return DISTROS[self.distro][0]

    @property
    def base_image(self):
        return DISTROS[self.distro][1]

    @property
    def sources(self):
        """Where each component comes from, by name of the matching build stage in docker/Dockerfile."""
        return {"postgres": self.postgres, "pgtde": self.pg_tde, "pgbackrest": self.pgbackrest}

    @staticmethod
    def source_type(source):
        """Kind of a component source: 'package', 'git' or 'path'."""
        if source == "package":
            return "package"
        if re.match(r"^(https?|git|ssh)://|^git@", source):
            return "git"
        return "path"

    @property
    def image(self):
        """Tag of the docker image used by the hosts of this cluster."""
        tag = f"{self.distro}-{self.flavor}-pg{self.pg_version}"
        built = [f"{name}={source}" for name, source in self.sources.items() if source != "package"]

        if built:
            # Each combination of sources gets its own image
            tag += "-src-" + hashlib.sha1(" ".join(built).encode()).hexdigest()[:8]

        return f"cpgbr-test:{tag}"

    @property
    def state_file(self):
        return os.path.join(STATE_DIR, f"{self.name}.json")

    # ------------------------------------------------------------------------------------------------------------------
    # State file: lets `run.py test` and `run.py down` find a cluster created earlier by `run.py up`
    # ------------------------------------------------------------------------------------------------------------------
    def save(self):
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(self.state_file, "w") as file:
            json.dump(asdict(self), file, indent=4)

    @classmethod
    def load(cls, name):
        path = os.path.join(STATE_DIR, f"{name}.json")
        if not os.path.exists(path):
            raise FileNotFoundError(f"no cluster named '{name}', deploy it first with: tests/run.py up --name {name}")
        with open(path) as file:
            return cls(**json.load(file))

    def forget(self):
        if os.path.exists(self.state_file):
            os.remove(self.state_file)
