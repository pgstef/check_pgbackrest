"""Deployment and control of a test cluster.

A cluster is made of docker containers attached to a dedicated docker network:

    pg1     PostgreSQL primary
    pg2     PostgreSQL standby, created from a pgBackRest backup and kept in sync by streaming replication
    repo    dedicated pgBackRest repository host, reached over TLS (optional)
    s3      SeaweedFS, when one of the repositories is stored in S3
    azure   Azurite, when one of the repositories is stored in Azure
    icinga  Icinga 2, running check_pgbackrest on the hosts above over SSH (optional)

Without a repository host, pg1 and pg2 access the repositories directly: posix repositories are then stored on a
docker volume shared by both.

There is no systemd in the containers: PostgreSQL is started with pg_ctl and the pgBackRest TLS server is started
directly.
"""

import base64
import email.utils
import hashlib
import hmac
import json
import os
import tempfile
import time

from . import docker, images
from .config import AZURE_IMAGE, ICINGA_IMAGE, PROJECT_DIR, S3_IMAGE, TESTS_DIR
from .plugin import PluginResult

PGDATA = "/var/lib/pgdata"
PG_LOG = "/var/log/postgresql/postgresql.log"
CERTS_DIR = "/etc/pgbackrest/certs"
PGBACKREST_CONF = "/etc/pgbackrest/pgbackrest.conf"
REPO_DIR = "/var/lib/pgbackrest"

# Where check_pgbackrest is found in the containers
PLUGIN_DEV = "/opt/check_pgbackrest/check_pgbackrest"
PLUGIN_PACKAGE = "/usr/bin/check_pgbackrest"

# Throwaway credentials, only valid inside the test network
S3_BUCKET = "bucket"
S3_KEY = "accessKey1"
S3_KEY_SECRET = "verySecretKey1"
AZURE_ACCOUNT = "pgbackrest"
AZURE_KEY = base64.b64encode(b"check_pgbackrest-test-azure-key").decode()
AZURE_CONTAINER = "container"
CIPHER_PASS = "check_pgbackrest-test-cipher-pass"
REPLICATION_USER = "replicator"
# User a monitoring system logs in as to run check_pgbackrest. It is allowed to run pgBackRest through sudo as the
# user owning it: this is what the --prefix option of check_pgbackrest is for. Created in docker/scripts.
MONITORING_USER = "monitoring"
ICINGA_API_USER = "cpgbr"
ICINGA_API_PASSWORD = "check_pgbackrest-test-icinga"
ICINGA_SSH_KEY = "/etc/icinga2/cpgbr_ssh_key"
ICINGA_LOG = "/var/log/icinga2/icinga2.log"
# Metrics sent by the Graphite writer of Icinga 2, as received by docker/scripts/icinga-graphite-sink.pl
ICINGA_METRICS = "/var/log/icinga2/cpgbr-graphite-metrics.log"
# Database of the pgbench tables, used by the tests to simulate activity
BENCH_DATABASE = "bench"

# pg_tde key provider storing the keys in a plain file: only acceptable for tests
TDE_KEYRING = "/var/lib/pg_tde/keyring.file"


class Cluster:
    """A deployed (or about to be deployed) test cluster."""

    def __init__(self, config):
        self.config = config

    # ------------------------------------------------------------------------------------------------------------------
    # Names
    # ------------------------------------------------------------------------------------------------------------------
    @property
    def pg_hosts(self):
        return ["pg1", "pg2"]

    @property
    def hosts(self):
        """Hosts running pgBackRest."""
        return self.pg_hosts + (["repo"] if self.config.repo_host else [])

    @property
    def backup_host(self):
        """Host where backups are started from."""
        return "repo" if self.config.repo_host else "pg1"

    @property
    def copy_host(self):
        """PostgreSQL host a backup copies the data files from."""
        return "pg2" if self.config.backup_standby else "pg1"

    @property
    def uses_s3(self):
        return "s3" in self.config.repos

    @property
    def uses_azure(self):
        return "azure" in self.config.repos

    @property
    def storage_hosts(self):
        """Hosts emulating object storage."""
        return (["s3"] if self.uses_s3 else []) + (["azure"] if self.uses_azure else [])

    @property
    def repo_encrypted(self):
        """Repositories are encrypted by pgBackRest, unless data pages and WAL reach them encrypted by pg_tde."""
        return self.config.tde_wal != "direct"

    @property
    def uses_shared_volume(self):
        """Posix repositories must be visible from pg1 and pg2 when there is no repository host."""
        return "posix" in self.config.repos and not self.config.repo_host

    @property
    def label(self):
        """Label set on every docker object of the cluster, used to find them again."""
        return f"cpgbr.cluster={self.config.name}"

    @property
    def network(self):
        return f"cpgbr-{self.config.name}"

    @property
    def plugin_path(self):
        return PLUGIN_DEV if self.config.plugin == "dev" else PLUGIN_PACKAGE

    def container(self, host):
        return f"cpgbr-{self.config.name}-{host}"

    def user(self, host):
        """Operating system user running pgBackRest, and check_pgbackrest, on a host."""
        if host == "icinga":
            return "icinga"

        return "pgbackrest" if host == "repo" else "postgres"

    def prefix(self, host):
        """Value of the --prefix option of check_pgbackrest when it is run by the monitoring user on a host."""
        return f"--prefix=sudo -u {self.user(host)}"

    # ------------------------------------------------------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------------------------------------------------------
    def sh(self, host, command, user=None, check=True):
        """Run a shell command on a host, by default as the user running pgBackRest there."""
        return docker.shell(self.container(host), command, user=user or self.user(host), check=check)

    def psql(self, sql, host="pg1", database="postgres"):
        """Run a SQL statement and return its output."""
        argv = ["psql", "-X", "-A", "-t", "-q", "-v", "ON_ERROR_STOP=1", "-d", database, "-c", sql]
        return docker.execute(self.container(host), argv, user="postgres").stdout.strip()

    def pgbackrest(self, arguments, host=None, check=True):
        """Run `pgbackrest --stanza=<stanza> <arguments>`, by default on the host where backups are taken."""
        return self.sh(host or self.backup_host, f"pgbackrest --stanza={self.config.stanza} {arguments}", check=check)

    def info(self, host=None):
        """Return the decoded output of `pgbackrest info --output=json` for the stanza."""
        return json.loads(self.pgbackrest("info --output=json", host=host).stdout)[0]

    def check_pgbackrest(self, *arguments, host="pg1", stanza=True, user=None):
        """Run check_pgbackrest on a host and return a PluginResult. Never raises on a non-zero exit code.

        By default it runs as the user owning pgBackRest on that host.
        """
        argv = [self.plugin_path]

        if stanza:
            argv.append(f"--stanza={self.config.stanza}")

        argv += list(arguments)
        result = docker.execute(self.container(host), argv, user=user or self.user(host), check=False)

        return PluginResult(result.rc, result.stdout, result.stderr)

    def switch_wal(self, count=1):
        """Force PostgreSQL to switch to a new WAL segment, and wait until the previous one is archived."""
        for _ in range(count):
            segment = self.psql("SELECT pg_walfile_name(pg_current_wal_lsn())")
            self.psql("SELECT pg_create_restore_point('check_pgbackrest test')")
            self.psql("SELECT pg_switch_wal()")
            self.wait_for(
                lambda: self.psql(f"SELECT last_archived_wal >= '{segment}' FROM pg_stat_archiver") == "t",
                f"WAL segment {segment} to be archived",
            )

    def pgbench_init(self, scale):
        """Create the pgbench tables in their own database, replacing the existing ones.

        Loading them already generates a good amount of WAL. With pg_tde the tables are encrypted.
        """
        if self.psql(f"SELECT count(*) FROM pg_database WHERE datname = '{BENCH_DATABASE}'") == "0":
            self.psql(f"CREATE DATABASE {BENCH_DATABASE}")

            if self.config.tde:
                self.psql(f"ALTER DATABASE {BENCH_DATABASE} SET default_table_access_method = tde_heap")

        self.sh("pg1", f"pgbench --initialize --scale={scale} --foreign-keys --quiet {BENCH_DATABASE}")

    def pgbench(self, seconds, scale):
        """Write to the primary for a number of seconds. The pgbench tables are created first when missing."""
        if self.psql(f"SELECT count(*) FROM pg_database WHERE datname = '{BENCH_DATABASE}'") == "0":
            self.pgbench_init(scale)

        self.sh("pg1", f"pgbench --time={seconds} --client=4 --jobs=2 --no-vacuum {BENCH_DATABASE}")

    def pg_start(self, host):
        self.sh(host, f"pg_ctl -D {PGDATA} -l {PG_LOG} -w start", user="postgres")

    def pg_stop(self, host):
        self.sh(host, f"pg_ctl -D {PGDATA} -m fast -w stop", user="postgres")

    def wait_for(self, condition, description, timeout=90):
        """Call `condition` every second until it returns a true value."""
        deadline = time.time() + timeout
        error = None

        while time.time() < deadline:
            try:
                if condition():
                    return
            except docker.CommandError as exception:
                error = exception
            time.sleep(1)

        raise TimeoutError(f"timeout waiting for {description}" + (f"\nlast error: {error}" if error else ""))

    def wait_for_standby(self):
        """Wait until the standby is streaming from the primary."""
        self.wait_for(
            lambda: self.psql("SELECT count(*) FROM pg_stat_replication WHERE state = 'streaming'") == "1",
            "the standby to start streaming",
        )

    def wait_for_replay(self):
        """Wait until the standby has replayed everything written on the primary so far."""
        lsn = self.psql("SELECT pg_current_wal_lsn()")
        self.wait_for(
            lambda: self.psql(f"SELECT pg_last_wal_replay_lsn() >= '{lsn}'", host="pg2") == "t",
            f"the standby to replay WAL up to {lsn}",
        )

    # ------------------------------------------------------------------------------------------------------------------
    # Deployment
    # ------------------------------------------------------------------------------------------------------------------
    def check_new(self):
        """Refuse options which do not go together, and a cluster which is already deployed."""
        self.config.validate()

        if docker.exists("network", self.network):
            raise RuntimeError(
                f"cluster '{self.config.name}' already exists, remove it first with: tests/run.py down"
                f" --name {self.config.name}"
            )

    def up(self):
        """Build the image and deploy the whole cluster."""
        self.check_new()
        images.build(self.config)

        # Saved first so that `run.py down` can clean up after a failed deployment
        self.config.save()

        docker.log(f"create network {self.network}")
        docker.docker("network", "create", "--label", self.label, self.network)

        self._start_hosts()
        certificates = self._create_certificates()

        if self.uses_s3:
            self._start_s3(certificates)

        if self.uses_azure:
            self._start_azure(certificates)

        for host in self.hosts:
            docker.write_file(
                self.container(host), PGBACKREST_CONF, self.pgbackrest_conf(host), owner=self.user(host), mode="0640"
            )

        # Before PostgreSQL, whose archiver must be able to reach the repository host
        if self.config.repo_host:
            self._start_tls_servers()

        self._init_primary()
        self._create_stanza()
        self.create_standby()
        self.install_plugin()

        if self.config.icinga2:
            self._start_icinga()

        docker.log(f"cluster '{self.config.name}' is ready")

    def down(self):
        """Remove every docker object of the cluster."""
        docker.log(f"remove cluster '{self.config.name}'")
        label_filter = ["--filter", f"label={self.label}"]

        containers = docker.docker("ps", "--all", "--quiet", *label_filter).stdout.split()
        if containers:
            docker.docker("rm", "--force", "--volumes", *containers)

        volumes = docker.docker("volume", "ls", "--quiet", *label_filter).stdout.split()
        if volumes:
            docker.docker("volume", "rm", "--force", *volumes)

        networks = docker.docker("network", "ls", "--quiet", *label_filter).stdout.split()
        if networks:
            docker.docker("network", "rm", *networks)

        self.config.forget()

    def print_logs(self, lines=40):
        """Print the end of the PostgreSQL and pgBackRest logs of every host, to investigate failures."""
        for host in self.hosts:
            result = docker.shell(
                self.container(host),
                f"tail -n {lines} {PG_LOG} /var/log/pgbackrest/*.log 2>/dev/null",
                check=False,
            )
            print(f"\n########## logs of {host} ##########\n{result.stdout}", flush=True)

    def install_plugin(self):
        """Copy check_pgbackrest from the working tree to the hosts (does nothing when testing the package)."""
        if self.config.plugin != "dev":
            return

        docker.log("install check_pgbackrest from the working tree")

        for host in self.hosts:
            docker.docker("cp", os.path.join(PROJECT_DIR, "check_pgbackrest"), f"{self.container(host)}:{PLUGIN_DEV}")
            docker.shell(self.container(host), f"chown root: {PLUGIN_DEV} && chmod 755 {PLUGIN_DEV}")

    def _start_hosts(self):
        """Start one container per host. They only run `sleep`, services are started later."""
        if self.uses_shared_volume:
            docker.docker("volume", "create", "--label", self.label, f"{self.network}-repo")

        for host in self.hosts:
            docker.log(f"start host {host}")
            options = [
                "--detach",
                "--init",
                "--name",
                self.container(host),
                "--hostname",
                host,
                "--network",
                self.network,
                "--network-alias",
                host,
                "--label",
                self.label,
            ]

            if self.uses_shared_volume:
                options += ["--volume", f"{self.network}-repo:{REPO_DIR}"]

            docker.docker("run", *options, self.config.image)

            # pgBackRest directories belong to the user running it on this host
            docker.shell(
                self.container(host),
                f"chown -R {self.user(host)}: /etc/pgbackrest /var/log/pgbackrest /var/spool/pgbackrest {REPO_DIR}",
            )

    def _create_certificates(self):
        """Create a throwaway certificate authority and one certificate per host.

        Returns a dictionary {file name: content}. Host certificates are installed in /etc/pgbackrest/certs.
        """
        docker.log("create TLS certificates")
        names = self.hosts + self.storage_hosts

        script = [
            "set -e",
            "mkdir /tmp/certs && cd /tmp/certs",
            "openssl req -new -x509 -days 30 -nodes -out ca.crt -keyout ca.key -subj '/CN=check_pgbackrest-test-ca'",
        ]

        for name in names:
            script += [
                f"openssl req -new -nodes -out {name}.csr -keyout {name}.key -subj '/CN={name}'"
                f" -addext 'subjectAltName=DNS:{name}'",
                f"openssl x509 -req -in {name}.csr -days 30 -CA ca.crt -CAkey ca.key -CAcreateserial"
                f" -copy_extensions copy -out {name}.crt",
            ]

        generator = self.container("pg1")
        docker.shell(generator, "\n".join(script))

        certificates = {}
        for file in ["ca.crt"] + [f"{name}.{extension}" for name in names for extension in ("crt", "key")]:
            certificates[file] = docker.read_file(generator, f"/tmp/certs/{file}")

        docker.shell(generator, "rm -rf /tmp/certs")

        for host in self.hosts:
            for file in ("ca.crt", f"{host}.crt", f"{host}.key"):
                docker.write_file(
                    self.container(host), f"{CERTS_DIR}/{file}", certificates[file], owner=self.user(host), mode="0600"
                )

        return certificates

    def _start_s3(self, certificates):
        """Start SeaweedFS as S3 server, with TLS, and create the bucket."""
        docker.log("start S3 server (SeaweedFS)")
        container = self.container("s3")

        docker.docker(
            "create",
            "--name", container,
            "--hostname", "s3",
            "--network", self.network,
            "--network-alias", "s3",
            "--label", self.label,
            # The default entrypoint drops privileges and then cannot listen on port 443
            "--entrypoint", "/usr/bin/weed",
            S3_IMAGE,
            "server", "-dir=/data", "-ip=0.0.0.0", "-s3", "-s3.port=8333", "-s3.port.https=443", "-s3.port.iceberg=0",
            "-s3.cert.file=/root/s3.crt", "-s3.key.file=/root/s3.key", "-s3.config=/root/s3.json",
        )  # fmt: skip

        # Files must be in place before the server starts
        self._copy_certificate(certificates, "s3")
        docker.docker("cp", os.path.join(TESTS_DIR, "docker", "seaweedfs-s3.json"), f"{container}:/root/s3.json")
        docker.docker("start", container)

        def create_bucket():
            # `weed shell` exits with 0 even when the server is not ready yet, so check that the bucket is listed
            commands = f"s3.bucket.create -name {S3_BUCKET}\ns3.bucket.list\n"
            output = docker.docker("exec", "-i", container, "weed", "shell", input=commands, check=False).stdout
            return f"  {S3_BUCKET}\t" in output

        self.wait_for(create_bucket, "the S3 server to accept the bucket creation")

    def _start_azure(self, certificates):
        """Start Azurite as Azure blob storage server, with TLS, and create the container."""
        docker.log("start Azure server (Azurite)")
        container = self.container("azure")

        docker.docker(
            "create",
            "--name", container,
            "--hostname", "azure",
            "--network", self.network,
            "--network-alias", "azure",
            "--label", self.label,
            "--env", f"AZURITE_ACCOUNTS={AZURE_ACCOUNT}:{AZURE_KEY}",
            AZURE_IMAGE,
            "azurite-blob", "--blobPort", "443", "--blobHost", "0.0.0.0", "--cert=/root/azure.crt",
            "--key=/root/azure.key", "--skipApiVersionCheck", "--disableProductStyleUrl",
        )  # fmt: skip

        self._copy_certificate(certificates, "azure")
        docker.docker("start", container)

        def create_container():
            # Azure requests are signed with the account key: see "Authorize with Shared Key" in the Azure
            # documentation. The signature is computed here and the request sent by curl from pg1.
            date = email.utils.formatdate(usegmt=True)
            version = "2021-06-08"
            path = f"/{AZURE_ACCOUNT}/{AZURE_CONTAINER}"
            to_sign = (
                "PUT"
                + "\n" * 12
                + f"x-ms-date:{date}\nx-ms-version:{version}\n"
                # The account appears twice: once as account, once as first part of the path-style URL
                f"/{AZURE_ACCOUNT}{path}\nrestype:container"
            )
            signature = base64.b64encode(
                hmac.new(base64.b64decode(AZURE_KEY), to_sign.encode(), hashlib.sha256).digest()
            ).decode()

            status = docker.execute(
                self.container("pg1"),
                [
                    "curl", "--silent", "--output", "/dev/null", "--write-out", "%{http_code}",
                    "--cacert", f"{CERTS_DIR}/ca.crt", "--request", "PUT",
                    "--header", f"x-ms-date: {date}",
                    "--header", f"x-ms-version: {version}",
                    "--header", f"Authorization: SharedKey {AZURE_ACCOUNT}:{signature}",
                    "--header", "Content-Length: 0",
                    f"https://azure{path}?restype=container",
                ],
                check=False,
            ).stdout  # fmt: skip

            # 201: created, 409: already there
            return status in ("201", "409")

        self.wait_for(create_container, "the Azure server to accept the container creation")

    def _copy_certificate(self, certificates, name):
        """Copy the certificate and key of a storage server into its (not yet started) container, in /root."""
        with tempfile.TemporaryDirectory() as directory:
            for file in (f"{name}.crt", f"{name}.key"):
                with open(os.path.join(directory, file), "w") as output:
                    output.write(certificates[file])
                docker.docker("cp", os.path.join(directory, file), f"{self.container(name)}:/root/{file}")

    def _init_primary(self):
        """Create and start the PostgreSQL primary."""
        docker.log("initialize the primary on pg1")
        container = self.container("pg1")

        docker.shell(
            container,
            f"initdb -D {PGDATA} --data-checksums --encoding=UTF8 --locale=C.UTF-8"
            " --auth-local=peer --auth-host=scram-sha-256",
            user="postgres",
        )

        settings = [
            "",
            "# Added by the check_pgbackrest test harness",
            "listen_addresses = '*'",
            "unix_socket_directories = '/run/postgresql'",
            "archive_mode = on",
            f"archive_command = '{self.archive_command}'",
            "log_line_prefix = '%m [%p] '",
            # Everything goes to the file given to pg_ctl, whatever the packaging default is
            "logging_collector = off",
        ]

        if self.config.tde:
            settings += ["shared_preload_libraries = 'pg_tde'"]

        docker.shell(container, f"cat >> {PGDATA}/postgresql.conf", user="postgres", input="\n".join(settings) + "\n")

        # Streaming replication from the standby: trusted, the test network is private
        docker.shell(
            container,
            f"echo 'host replication {REPLICATION_USER} samenet trust' >> {PGDATA}/pg_hba.conf",
            user="postgres",
        )

        self.pg_start("pg1")
        self.psql(f"CREATE ROLE {REPLICATION_USER} REPLICATION LOGIN")

        if self.config.tde:
            self._setup_tde()

    def reinit_primary(self):
        """Replace the primary with a new, empty instance, and remove the standby.

        PostgreSQL gives the new instance another system identifier, as pg_upgrade does: pgBackRest refuses its WAL
        segments until `stanza-upgrade` is run. The standby has to be created again from a backup of the new
        instance, with create_standby().
        """
        docker.log("replace the primary with a new instance")

        for host in ("pg2", "pg1"):
            self.pg_stop(host)
            docker.shell(self.container(host), f"find {PGDATA} -mindepth 1 -delete")

            if self.config.tde:
                # The keys are created again with the instance
                docker.shell(self.container(host), f"rm -f {TDE_KEYRING}")

        self._init_primary()

    def _setup_tde(self):
        """Enable pg_tde on the primary: key provider, principal key, an encrypted table and, when asked for, WAL
        encryption."""
        wal = f"tables and WAL, {self.config.tde_wal} archiving" if self.config.tde_wal else "tables only"
        docker.log(f"enable pg_tde ({wal})")
        keyring_dir = os.path.dirname(TDE_KEYRING)

        for host in self.pg_hosts:
            docker.shell(
                self.container(host),
                f"mkdir -p {keyring_dir} && chown postgres: {keyring_dir} && chmod 700 {keyring_dir}",
            )

        # In template1 too, so that databases created later can use encrypted tables
        for database in ("template1", "postgres"):
            self.psql("CREATE EXTENSION pg_tde", database=database)

        self.psql(f"SELECT pg_tde_add_global_key_provider_file('test-keyring', '{TDE_KEYRING}')")
        self.psql("SELECT pg_tde_create_key_using_global_key_provider('test-key', 'test-keyring')")
        self.psql("SELECT pg_tde_set_default_key_using_global_key_provider('test-key', 'test-keyring')")

        self.psql("CREATE TABLE tde_test (id int, payload text) USING tde_heap")
        self.psql("INSERT INTO tde_test SELECT i, md5(i::text) FROM generate_series(1, 10000) i")

        if self.psql("SELECT pg_tde_is_encrypted('tde_test')") != "t":
            raise RuntimeError("pg_tde is not encrypting the test table")

        if self.config.tde_wal:
            # WAL is encrypted with its own key, and only after a restart
            self.psql("SELECT pg_tde_create_key_using_global_key_provider('server-key', 'test-keyring')")
            self.psql("SELECT pg_tde_set_server_key_using_global_key_provider('server-key', 'test-keyring')")
            self.psql("ALTER SYSTEM SET pg_tde.wal_encrypt = on")
            self.pg_stop("pg1")
            self.pg_start("pg1")

            if self.psql("SHOW pg_tde.wal_encrypt") != "on":
                raise RuntimeError("pg_tde is not encrypting WAL")

        # The standby needs the same keys, and they are not part of the backup
        docker.shell(
            self.container("pg2"),
            f"base64 -d > {TDE_KEYRING} && chown postgres: {TDE_KEYRING} && chmod 600 {TDE_KEYRING}",
            input=docker.shell(self.container("pg1"), f"base64 -w0 {TDE_KEYRING}").stdout,
        )

    def _start_tls_servers(self):
        """Start the pgBackRest TLS server on every host, they all talk to each other."""
        docker.log("start pgBackRest TLS servers")

        for host in self.hosts:
            docker.shell_detached(self.container(host), "pgbackrest server", user=self.user(host))

        for host in self.hosts:
            self.wait_for(lambda: self.sh(host, "pgbackrest server-ping"), f"the pgBackRest TLS server on {host}")

    # ------------------------------------------------------------------------------------------------------------------
    # Icinga 2
    # ------------------------------------------------------------------------------------------------------------------
    @property
    def icinga_services(self):
        """Services Icinga 2 checks on every pgBackRest host: name -> (check_pgbackrest arguments, expected status)."""
        repo = ["--repo=1"] if len(self.config.repos) > 1 else []
        retention = ["--service=retention", "--retention-full=1", *repo]
        archives = ["--service=archives", *repo]

        return {
            "pgbackrest_retention": (retention, "OK"),
            "pgbackrest_archives": (archives, "OK"),
            # Performance data limited to what the Nagios plugin guidelines allow
            "pgbackrest_retention_strict": ([*retention, "--output=nagios_strict"], "OK"),
            "pgbackrest_archives_strict": ([*archives, "--output=nagios_strict"], "OK"),
            # Never satisfied: a problem reported by the plugin must reach Icinga 2 as such
            "pgbackrest_retention_critical": (["--service=retention", "--retention-full=99", *repo], "CRITICAL"),
        }

    def icinga_conf(self):
        """Icinga 2 configuration: the pgBackRest hosts and their services, checked over SSH."""

        def array(values):
            return "[ " + ", ".join(json.dumps(value) for value in values) + " ]"

        lines = [
            f'object ApiUser "{ICINGA_API_USER}" {{',
            f'  password = "{ICINGA_API_PASSWORD}"',
            '  permissions = [ "*" ]',
            "}",
            "",
            # Makes Icinga 2 parse the performance data, and warn about the values it cannot use as metrics
            'object GraphiteWriter "graphite" {',
            '  host = "127.0.0.1"',
            '  port = "2003"',
            "}",
            "",
            'object CheckCommand "check_pgbackrest" {',
            '  import "by_ssh"',
            f'  vars.by_ssh_logname = "{MONITORING_USER}"',
            f'  vars.by_ssh_identity = "{ICINGA_SSH_KEY}"',
            "  vars.by_ssh_quiet = true",
            '  vars.by_ssh_options = [ "StrictHostKeyChecking=no", "UserKnownHostsFile=/dev/null" ]',
            "}",
        ]

        for host in self.hosts:
            lines += [
                "",
                f'object Host "{host}" {{',
                f'  address = "{host}"',
                '  check_command = "ssh"',
                "}",
            ]

            for name, (arguments, _) in self.icinga_services.items():
                command = [self.plugin_path, f"--stanza={self.config.stanza}", self.prefix(host), *arguments]
                lines += [
                    "",
                    f'object Service "{name}" {{',
                    f'  host_name = "{host}"',
                    '  check_command = "check_pgbackrest"',
                    "  check_interval = 1m",
                    "  max_check_attempts = 1",
                    f"  vars.by_ssh_command = {array(command)}",
                    "}",
                ]

        return "\n".join(lines) + "\n"

    def icinga_api(self, path, data=None):
        """Call the Icinga 2 API, from pg1, and return the decoded answer. A POST request when data is given."""
        argv = ["curl", "--silent", "--show-error", "--fail", "--insecure"]
        argv += ["--user", f"{ICINGA_API_USER}:{ICINGA_API_PASSWORD}", "--header", "Accept: application/json"]

        if data is not None:
            argv += ["--data", json.dumps(data)]

        argv.append(f"https://icinga:5665/v1/{path}")

        return json.loads(docker.execute(self.container("pg1"), argv, user="postgres").stdout)

    def icinga_log(self):
        """Content of the log of Icinga 2."""
        return docker.read_file(self.container("icinga"), ICINGA_LOG)

    def icinga_metrics(self):
        """Metrics Icinga 2 sent to Graphite so far: a list of (path, value, timestamp)."""
        lines = docker.read_file(self.container("icinga"), ICINGA_METRICS).splitlines()

        return [tuple(line.split()) for line in lines if not line.startswith("#")]

    def _start_icinga(self):
        """Start Icinga 2, and the SSH server it uses to run check_pgbackrest on every pgBackRest host."""
        docker.log("start Icinga 2 and the SSH servers of the hosts")
        container = self.container("icinga")
        pg1 = self.container("pg1")

        # Key pair of Icinga 2, generated on a host which has ssh-keygen
        docker.shell(
            pg1, "rm -f /tmp/icinga /tmp/icinga.pub && ssh-keygen -q -t ed25519 -N '' -C icinga -f /tmp/icinga"
        )
        private_key = docker.read_file(pg1, "/tmp/icinga")
        public_key = docker.read_file(pg1, "/tmp/icinga.pub")
        docker.shell(pg1, "rm -f /tmp/icinga /tmp/icinga.pub")

        for host in self.hosts:
            ssh_dir = f"/home/{MONITORING_USER}/.ssh"
            docker.shell(
                self.container(host), f"install -d -o {MONITORING_USER} -g {MONITORING_USER} -m 0700 {ssh_dir}"
            )
            docker.write_file(
                self.container(host), f"{ssh_dir}/authorized_keys", public_key, owner=MONITORING_USER, mode="0600"
            )
            # /run/nologin is left by the packages on some distributions and keeps regular users out
            docker.shell(self.container(host), "rm -f /run/nologin && /usr/sbin/sshd")

        docker.docker(
            "run",
            "--detach",
            "--name", container,
            "--hostname", "icinga",
            "--network", self.network,
            "--network-alias", "icinga",
            "--label", self.label,
            # Makes the image set up the API and its certificates on first start
            "--env", "ICINGA_MASTER=1",
            ICINGA_IMAGE,
        )  # fmt: skip

        # Replace the example hosts and services of the image, then restart with ours
        self.wait_for(
            lambda: docker.shell(container, "test -f /etc/icinga2/conf.d/api-users.conf"), "Icinga 2 to be set up"
        )
        docker.shell(container, "find /etc/icinga2/conf.d -name '*.conf' ! -name app.conf -delete")
        docker.write_file(container, "/etc/icinga2/conf.d/cpgbr.conf", self.icinga_conf(), owner="icinga")
        docker.write_file(container, ICINGA_SSH_KEY, private_key, owner="icinga", mode="0600")
        docker.shell(container, "icinga2 daemon --validate", user="icinga")
        docker.docker("restart", container)

        # Something to receive the metrics of the Graphite writer
        sink = "/etc/icinga2/cpgbr-graphite-sink.pl"
        docker.docker(
            "cp", os.path.join(TESTS_DIR, "docker", "scripts", "icinga-graphite-sink.pl"), f"{container}:{sink}"
        )
        docker.shell_detached(container, f"perl {sink} {ICINGA_METRICS}", user="icinga")

        self.wait_for(lambda: self.icinga_api("status/IcingaApplication"), "the Icinga 2 API")
        self.wait_for(
            lambda: "# connected" in docker.read_file(container, ICINGA_METRICS), "Icinga 2 to connect to Graphite"
        )

    def _create_stanza(self):
        docker.log(f"create stanza '{self.config.stanza}' and take a first full backup")
        # The standby does not exist yet: it is created from this backup
        from_primary = " --backup-standby=n" if self.config.backup_standby else ""

        self.pgbackrest("stanza-create")
        self.pgbackrest(f"check{from_primary}")
        self.pgbackrest(f"backup --type=full{from_primary}")

    def create_standby(self):
        """Create the standby from the backup, as recommended in the pgBackRest user guide."""
        docker.log("create the standby on pg2")
        self.pgbackrest("restore --type=standby", host="pg2")
        self.pg_start("pg2")
        self.wait_for_standby()

    # ------------------------------------------------------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------------------------------------------------------
    @property
    def archive_command(self):
        command = f"pgbackrest --stanza={self.config.stanza} archive-push"

        if self.config.tde_wal == "wrapper":
            # pg_tde decrypts the segment into a temporary file, %%p, and gives it to pgBackRest: the archive only
            # depends on the encryption of the repository
            return f'/opt/pgbin/pg_tde_archive_decrypt %f %p "{command} %%p"'

        return f"{command} %p"

    @property
    def restore_command(self):
        """restore_command replacing the one `pgbackrest restore` writes, or None to keep it."""
        if self.config.tde_wal == "wrapper":
            # The other way around: pg_tde encrypts again what pgBackRest fetched from the archive
            command = f'pgbackrest --stanza={self.config.stanza} archive-get %%f \\"%%p\\"'
            return f'/opt/pgbin/pg_tde_restore_encrypt %f %p "{command}"'

        return None

    def pgbackrest_conf(self, host):
        """Content of /etc/pgbackrest/pgbackrest.conf for a host."""
        stanza = self.config.stanza
        global_options = []
        stanza_options = []

        def tls_client(prefix):
            """Options to reach another host over TLS, for example prefix 'repo1-host' or 'pg1-host'."""
            return [
                f"{prefix}-type=tls",
                f"{prefix}-cert-file={CERTS_DIR}/{host}.crt",
                f"{prefix}-key-file={CERTS_DIR}/{host}.key",
                f"{prefix}-ca-file={CERTS_DIR}/ca.crt",
            ]

        # Repositories: defined where they are accessed from, the other hosts only point to the repository host
        for index, repo_type in enumerate(self.config.repos, start=1):
            repo = f"repo{index}"

            if self.config.repo_host and host != "repo":
                global_options += [f"{repo}-host=repo"] + tls_client(f"{repo}-host")
                continue

            if repo_type == "posix":
                global_options += [f"{repo}-path={REPO_DIR}/{repo}"]
            elif repo_type == "s3":
                global_options += [
                    f"{repo}-type=s3",
                    f"{repo}-path=/{repo}",
                    f"{repo}-s3-endpoint=s3",
                    f"{repo}-s3-bucket={S3_BUCKET}",
                    f"{repo}-s3-region=us-east-1",
                    f"{repo}-s3-key={S3_KEY}",
                    f"{repo}-s3-key-secret={S3_KEY_SECRET}",
                    f"{repo}-s3-uri-style=path",
                    f"{repo}-storage-ca-file={CERTS_DIR}/ca.crt",
                ]
            elif repo_type == "azure":
                global_options += [
                    f"{repo}-type=azure",
                    f"{repo}-path=/{repo}",
                    f"{repo}-storage-host=azure",
                    f"{repo}-azure-account={AZURE_ACCOUNT}",
                    f"{repo}-azure-key={AZURE_KEY}",
                    f"{repo}-azure-container={AZURE_CONTAINER}",
                    f"{repo}-azure-uri-style=path",
                    f"{repo}-storage-ca-file={CERTS_DIR}/ca.crt",
                ]

            global_options += [f"{repo}-retention-full=2", f"{repo}-bundle=y", f"{repo}-block=y"]

            if self.repo_encrypted:
                global_options += [f"{repo}-cipher-type=aes-256-cbc", f"{repo}-cipher-pass={CIPHER_PASS}"]

        global_options += [
            "compress-type=zst",
            "process-max=2",
            "start-fast=y",
            "delta=y",
            "log-level-console=info",
            "log-level-file=detail",
        ]

        if self.config.backup_standby and host == "repo":
            global_options += ["backup-standby=y"]

        if self.config.tde:
            # pgBackRest cannot validate the checksums of encrypted data pages
            global_options += ["checksum-page=n"]

        if self.config.tde_wal == "wrapper":
            # Required by Percona with WAL encryption, together with the wrappers and without archive-async. Not set
            # in direct mode, which is about pgBackRest handling the encrypted segments like any other.
            global_options += ["archive-header-check=n"]

        if self.config.repo_host:
            # Every host runs a TLS server, and only accepts the hosts it needs to hear from
            clients = self.pg_hosts if host == "repo" else ["repo"]
            global_options += [
                "tls-server-address=*",
                f"tls-server-cert-file={CERTS_DIR}/{host}.crt",
                f"tls-server-key-file={CERTS_DIR}/{host}.key",
                f"tls-server-ca-file={CERTS_DIR}/ca.crt",
            ] + [f"tls-server-auth={client}={stanza}" for client in clients]

        if host == "repo":
            for index, pg_host in enumerate(self.pg_hosts, start=1):
                stanza_options += [f"pg{index}-host={pg_host}"] + tls_client(f"pg{index}-host")
                stanza_options += [f"pg{index}-path={PGDATA}"]
        else:
            stanza_options += [f"pg1-path={PGDATA}"]

        if self.config.flavor == "percona":
            # Percona Server for PostgreSQL is not recognized as a known PostgreSQL version by pgBackRest
            stanza_options += [f"pg-version-force={self.config.pg_version}"]

        if host != "repo" and self.restore_command:
            stanza_options += [f"recovery-option=restore_command={self.restore_command}"]

        if host == "pg2":
            stanza_options += [
                f"recovery-option=primary_conninfo=host=pg1 user={REPLICATION_USER} application_name=pg2"
            ]

        return "\n".join(["[global]"] + global_options + ["", f"[{stanza}]"] + stanza_options) + "\n"
