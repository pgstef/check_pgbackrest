# Test suite

Two kinds of tests, both started with `tests/run.py`. Only Python 3 and Docker are needed (plus Perl with the JSON
module for the unit tests).

| | What it runs against | Needs |
|---|---|---|
| **Unit tests** | a fake `pgbackrest` command answering from a scenario | Perl, `libjson-perl` |
| **End-to-end tests** | PostgreSQL and pgBackRest deployed in containers | Docker |

## What to install

The suite installs nothing on the machine running it: PostgreSQL, pgBackRest and everything else the end-to-end
tests need are installed in containers. Here is what the machine itself needs, by task:

| To | Debian, Ubuntu | EL, Fedora |
|---|---|---|
| run the unit tests | `python3`, `perl`, `libjson-perl` | `python3`, `perl`, `perl-JSON` |
| report the coverage of the unit tests (`unit --coverage`) | `libdevel-cover-perl`, `libtemplate-perl` | `perl-Devel-Cover`, `perl-Template-Toolkit` (EPEL) |
| check the code of the plugin (`perlcritic check_pgbackrest`) | `libperl-critic-perl` | `perl-Perl-Critic` (EPEL) |
| check or apply the layout of the plugin (`perltidy`) | `perltidy` | `perltidy` (EPEL) |
| run the end-to-end tests | `python3`, Docker | `python3`, Docker |
| generate `README` and `README.pod` again | `perl`, `libpod-parser-perl` | `perl-podlators`, `perl-Pod-Parser` (CRB) |
| preview the documentation site (`docs/preview.py`, see [docs/README.md](../docs/README.md)) | `python3`, Docker | `python3`, Docker |

Everything at once on Debian and Ubuntu, Docker aside:

```bash
sudo apt install python3 perl libjson-perl libdevel-cover-perl libtemplate-perl libperl-critic-perl perltidy \
    libpod-parser-perl
```

A few notes:

* **Python**: only the standard library is used, there is nothing to install with `pip`.
* **Docker**: the user running the tests must be able to run `docker` without `sudo`. The images are built on first
  use from the distribution images and the PGDG or Percona repositories, which needs Internet access; an image takes
  from 400MB to 2.5GB, the largest ones being those with PostgreSQL or pgBackRest built from sources.
* `README` and `README.pod` are generated from the documentation inside `check_pgbackrest` (see `RELEASING.md`). A
  unit test compares the output of `--help` with `README`, and fails until the file is generated again.

To check that everything is in place, and before sending a change to the plugin:

```bash
perlcritic check_pgbackrest                                 # check_pgbackrest source OK
perltidy --assert-tidy -st check_pgbackrest > /dev/null     # no output: the layout is the expected one
tests/run.py unit --coverage                                # every unit test, and the whole plugin run by them
tests/run.py all                                            # one cluster: deploy, run the end-to-end tests, remove
```

The first three are what the `unit` job of the CI runs:

* **perlcritic** follows `.perlcriticrc`: severity 3 and above, without any policy turned off.
* **perltidy** follows `.perltidyrc`. `perltidy -b -bext='/' check_pgbackrest` applies the layout in place.
* **Coverage**: `unit --coverage` fails when a part of the plugin is not run by the tests (see
  [Coverage](#coverage)). The CI shows the coverage table on the page of the run, and keeps the line by line report
  as an artifact named `coverage-report`.

## Unit tests

```bash
tests/run.py unit
```

`check_pgbackrest` only runs four pgBackRest commands (`version`, `info`, `repo-ls`, `repo-get`). The script
`unit/fake_pgbackrest` answers them from a scenario, and `unit/scenario.py` builds scenarios: backups, archived WAL
segments, timeline history files, several repositories, non-default WAL segment sizes, stanza upgrades, and
pgBackRest commands which fail (`scenario.raw`).

```python
scenario = Scenario()
scenario.add_archives(timeline=1, first=10, last=20, skip=[15])
scenario.add_backup("full", start=10, stop=10)

result = self.check(scenario, "--service=archives")
self.assertStatus(result, "CRITICAL", "1 missing file(s)")
```

This is the place to reproduce a bug report: most of them only depend on what pgBackRest returned.
[TESTS.md](TESTS.md) tells what each test file of both suites covers.

The plugin runs with its clock set to the time of the scenario (`unit/FixedTime.pm`), so its output is the same on
every run. `unit/test_messages.py` uses that to compare the whole output with the expected text, for every message
the plugin has: when the wording of a message changes on purpose, the expected text there has to change with it.

### Coverage

```
tests/run.py unit --coverage
```

runs the plugin under [Devel::Cover](https://metacpan.org/pod/Devel::Cover), prints how much of `check_pgbackrest`
the unit tests run and writes a line by line report in `tests/.coverage/coverage.html`. The command fails when a
statement, a branch, a condition or a subroutine is left out: a change to the plugin comes with the tests which run
it.

## End-to-end tests

```bash
# Deploy a cluster, run the tests, remove the cluster
tests/run.py all --distro el9 --repo-host --repos posix,s3

# Or step by step, to keep the cluster while working on the plugin
tests/run.py up --distro debian13 --repo-host --repos posix,s3
tests/run.py test                   # as many times as needed, the plugin is copied again each time
tests/run.py shell pg1              # look around: pg1, pg2, repo or icinga
tests/run.py down
```

A cluster is a set of containers on a dedicated Docker network:

| Host | Role |
|---|---|
| `pg1` | PostgreSQL primary |
| `pg2` | standby, created with `pgbackrest restore --type=standby` and kept in sync by streaming replication |
| `repo` | dedicated repository host reached over TLS (`--repo-host`) |
| `s3` | SeaweedFS, when a repository is stored in S3 |
| `azure` | Azurite, when a repository is stored in Azure |
| `icinga` | Icinga 2, running `check_pgbackrest` on the hosts above over SSH (`--icinga2`) |

Without `--repo-host`, `pg1` and `pg2` access the repositories directly
([shared storage](../docs/img/shared-storage.svg)); with it, backups are taken from `repo`
([repository host](../docs/img/with-repo-host.svg)). There is no systemd in the
containers: PostgreSQL is started with `pg_ctl` and the TLS servers with `pgbackrest server`. pgBackRest and
`check_pgbackrest` run as `postgres` on the PostgreSQL hosts and as `pgbackrest` on the repository host. Every host
also has a `monitoring` user, allowed to run pgBackRest as these users through sudo: it is used to test
`--prefix="sudo -u postgres"`, and by Icinga 2.

### Options of `up` and `all`

| Option | Values | Default |
|---|---|---|
| `--name` | cluster name, to run several clusters side by side | `default` |
| `--distro` | `el9`, `el10`, `debian12`, `debian13`, `ubuntu2404`, `ubuntu2604` | `debian13` |
| `--pg` | PostgreSQL major version | `19` |
| `--flavor` | `pgdg` (community packages) or `percona` (Percona Distribution) | `pgdg` |
| `--tde` | encrypt tables with pg_tde (`percona` flavor) | off |
| `--tde-wal [MODE]` | also encrypt WAL with pg_tde, implies `--tde`. `MODE` is `wrapper` (default) or `direct`, see [pg_tde](#percona-distribution-and-pg_tde) | off |
| `--repo-host` | add the dedicated repository host | off |
| `--backup-standby` | backups copy the data files from the standby, `backup-standby=y` (needs `--repo-host`). Not with pg_tde, see [below](#percona-distribution-and-pg_tde) | off |
| `--icinga2` | add the Icinga 2 host | off |
| `--repos` | repository types, one per repository: `posix`, `s3`, `azure`, `posix,s3`, `azure,posix`... | `posix` |
| `--pgbackrest` | `package`, a local source directory, or a git URL optionally followed by `#branch` | `package` |
| `--postgres` | same, for PostgreSQL | `package` |
| `--pg-tde` | same, for pg_tde (`percona` flavor) | `package` |
| `--plugin` | `dev` (this working tree) or `package` (the one from the PGDG repositories) | `dev` |

`all` also accepts `--keep` to leave the cluster in place. `tests/run.py --verbose COMMAND` prints every docker
command.

### Simulated activity

The end-to-end tests write to the primary with pgbench while backups are taken, and around the point-in-time recovery
and the standby rebuild of the timeline test. By default each pgbench run lasts 5 seconds on tables of scale 10. To
put more load on a pgBackRest or pg_tde branch under test, `test` and `all` accept:

```bash
tests/run.py test --activity-time 60 --activity-scale 50
```

### Testing a pgBackRest fork or branch

```bash
# A branch or tag of a git repository
tests/run.py all --pgbackrest 'https://github.com/pgbackrest/pgbackrest.git#integration'

# The head of a pull request
tests/run.py all --pgbackrest 'https://github.com/pgbackrest/pgbackrest.git#pull/NUMBER/head'

# A local checkout, uncommitted changes included
tests/run.py all --pgbackrest ~/src/pgbackrest
```

pgBackRest is built once while building the image, so every host of the cluster runs the same binary. Building again
only takes time when the sources changed. Docker fetches the git URL: what follows `#` can also be a full commit id.

### Icinga 2

```bash
tests/run.py up --repo-host --repos posix,s3 --icinga2
tests/run.py test
```

`--icinga2` adds a container running the [official Icinga 2 image](https://hub.docker.com/r/icinga/icinga2), and
starts an SSH server on every pgBackRest host. Icinga 2 logs in as `monitoring` with the `by_ssh` check command and
runs, for example on `pg1`:

```
check_pgbackrest --stanza=demo --prefix="sudo -u postgres" --service=archives
```

Five services are defined on every host: `retention` and `archives` with the default output, the same two with
`--output=nagios_strict`, and a `retention` which is always CRITICAL. The tests in `e2e/test_70_icinga2.py` reschedule
them through the Icinga 2 API, then compare the state, the output and the performance data Icinga 2 kept with what
the plugin printed. The configuration is generated by `icinga_conf()` in [`harness/cluster.py`](harness/cluster.py).

To look at it by hand:

```bash
tests/run.py shell icinga
cat /etc/icinga2/conf.d/cpgbr.conf

# The API, from a host of the cluster
tests/run.py shell pg1
curl -sk -u cpgbr:check_pgbackrest-test-icinga https://icinga:5665/v1/objects/services
```

Icinga 2 also has its Graphite writer enabled. Metric writers only take numbers, and warn in the log of Icinga 2
about the performance data they cannot use: the tests check that nothing of the `nagios_strict` output is refused.
There is no Graphite: `docker/scripts/icinga-graphite-sink.pl` listens in its place and keeps what it receives.

```bash
tests/run.py shell icinga
grep 'invalid perfdata' /var/log/icinga2/icinga2.log       # what Icinga 2 refused
cat /var/log/icinga2/cpgbr-graphite-metrics.log            # what it sent to Graphite
```

With the default output, the backup labels and the backup type of the `retention` service are refused
(`latest_bck`, `latest_bck_type`, `oldest_bck`). Nothing is refused for the `archives` service.

There is no Icinga Web 2 and no Director: only the Icinga 2 daemon and its API.

### Repository types

Each value of `--repos` is one repository, `repo1` first. All of them use file bundling and block incremental backups,
and are encrypted by pgBackRest (`aes-256-cbc`) except with `--tde-wal direct`.

| Type | Storage |
|---|---|
| `posix` | a directory of the repository host, or a Docker volume shared by `pg1` and `pg2` without repository host |
| `s3` | a bucket in [SeaweedFS](https://github.com/seaweedfs/seaweedfs), over TLS |
| `azure` | a container in [Azurite](https://github.com/Azure/Azurite), over TLS |

### Percona Distribution and pg_tde

```bash
tests/run.py all --flavor percona --tde --repo-host               # encrypted tables
tests/run.py all --flavor percona --tde-wal --repo-host           # encrypted tables and WAL
```

`--tde` loads pg_tde, creates a key provider storing its keys in a file (acceptable for tests only), copies that file
to the standby and creates an encrypted table. The pgbench tables of the tests are encrypted too. pgBackRest is
configured with `checksum-page=n`, since it cannot validate the checksums of encrypted pages, and with
`pg-version-force` for the `percona` flavor.

`--tde-wal` also sets a server key and `pg_tde.wal_encrypt = on`. Its value is how the WAL segments are archived:

| Mode | `archive_command` and `restore_command` | Repositories | Works with |
|---|---|---|---|
| `wrapper`, the default | pgBackRest called through `pg_tde_archive_decrypt` and `pg_tde_restore_encrypt`, with `archive-header-check=n`, as Percona documents | encrypted by pgBackRest | the released packages |
| `direct` | plain `pgbackrest archive-push` and `archive-get`: the segments stay encrypted by pg_tde | not encrypted by pgBackRest | PostgreSQL and pg_tde branches which are not released yet, built with `--postgres` and `--pg-tde` |

The CI only runs what works with the released packages: `--tde`, and `--tde-wal` in its default mode. The `direct`
mode is there to try development branches by hand: with the released pg_tde, the cluster does not deploy.

`e2e/test_50_tde.py` only runs on these clusters, and tells that tables and WAL are encrypted as asked. Two things
differ from the other clusters:

* the page checksum test is skipped, because of `checksum-page=n`;
* `--backup-standby` is not to be used: the instance restored from such a backup cannot read the encrypted tables
  created after the standby was built, and the timeline test fails (seen with pg_tde 2.3.0).

### Testing a PostgreSQL or pg_tde fork or branch

`--postgres` and `--pg-tde` take the same values as `--pgbackrest`. The packages are still installed, for the users,
directories and dependencies, then:

* PostgreSQL is built with `--enable-debug --enable-cassert` and installed in `/opt/postgres`, which replaces the
  packaged one in the `PATH`;
* pg_tde is built against the PostgreSQL in use, packaged or not. A PostgreSQL built from sources cannot load the
  packaged pg_tde: with `--tde` or `--tde-wal`, build both.

```bash
# A pull request spanning Percona Server for PostgreSQL and pg_tde, from the branches of its author
tests/run.py all --pg 18 --flavor percona --tde-wal direct --repo-host --repos posix,s3 \
    --postgres 'https://github.com/USER/postgres.git#BRANCH' \
    --pg-tde 'https://github.com/USER/pg_tde.git#BRANCH'

# Local checkouts (pg_tde needs its submodule: git submodule update --init)
tests/run.py all --pg 18 --flavor percona --tde-wal direct --postgres ~/src/postgres --pg-tde ~/src/pg_tde
```

`--pg` must be the major version of the sources: it selects the packages installed first and `pg-version-force`.
PostgreSQL is only built again when the branch or the directory changed: Docker's cache is used otherwise.
`tests/run.py up` followed by `tests/run.py shell pg1` gives a cluster to experiment with by hand.

### Next PostgreSQL major version

`--pg` accepts any version the package repositories provide for the distribution. The beta packages of the next
major version are published in separate repositories (`pgdgNN-updates-testing` for yum, the `NN` component for apt):
the install scripts in `docker/scripts` have to enable them when the time comes, together with a pgBackRest built
from a branch supporting that version.

### Writing end-to-end tests

Tests are in `e2e/test_*.py` and run in file name order. They share the deployed cluster, so:

* do not assume a fresh cluster, `tests/run.py test` may run many times: compute the expected values from
  `pgbackrest info` (see `backups()` in `e2e/base.py`);
* after a first run the stanza holds backups of a previous database (see `e2e/test_80_stanza_upgrade.py`), which the
  `retention` service counts and the `archives` service ignores: `backups(current=True)` leaves them out;
* when there are several repositories, limit a check to the first one with `*self.repo1` unless the test is about
  all of them;
* a test damaging the repository must repair it (see `e2e/test_90_missing_archive.py`).

## Layout

```
tests/
  run.py                 command line
  TESTS.md               what the tests cover, file by file
  harness/               deployment code: docker wrappers, image build, cluster, plugin result parsing
  docker/                Dockerfile and install scripts, one pair per distribution family
  e2e/                   end-to-end tests
  unit/                  unit tests, fake pgbackrest and scenario builder
```

## Continuous integration

[GitHub Actions](../.github/workflows/main.yml) run the checks of the code, the unit tests with their coverage and a
set of clusters on every push to `main`, on pull requests and once a week. [TESTS.md](TESTS.md) lists the clusters.
Started manually, the workflow takes a pgBackRest git URL to test a fork or a branch on every cluster.

The workflow also builds the [documentation site](../docs/README.md) with the coverage report of the unit tests, and
publishes it on every push to `main`.

## Cleaning up

`tests/run.py down --name NAME` removes the containers, network and volume of a cluster. The images are kept as a
cache; remove them with:

```bash
docker rmi $(docker images --quiet cpgbr-test)
```
