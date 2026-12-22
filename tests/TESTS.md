# What the tests cover

An overview of the tests of this directory, file by file. The detail is in the files: the name of a test, and its
docstring when the name is not enough, tell what it checks. [README.md](README.md) explains how to run the tests
and how the clusters are deployed.

In both suites a test runs `check_pgbackrest` and asserts on its exit code (the Nagios status), its message and, where
it matters, its performance data. It also requires an empty stderr: a Perl warning fails the test, even when the
status and the message are the expected ones.

## Unit tests

Each test builds a scenario with `unit/scenario.py`: backups, archived WAL segments, timeline history files,
repositories, stanza upgrades. `unit/fake_pgbackrest` then answers the pgBackRest commands the plugin runs, or fails
when the scenario says so. The clock of the plugin is set to the time of the scenario, so its output is the same on
every run.

Together these tests run every statement, branch, condition and subroutine of the plugin:
`tests/run.py unit --coverage` fails otherwise.

### `unit/test_messages.py`

The exact text of every message the plugin has. Each test compares the whole output, performance data included, with
the expected text: monitoring rules and dashboards match on these lines, so a change of wording has to show up here.

* the messages of the `retention` and `archives` services, in every status, with the format of sizes and intervals
  and the progress of a running backup;
* the services about versions, `--version`, `--list`, and `--help`, which must print the same text as `README`;
* the errors which stop the plugin before it gives a status: wrong options and values, with their exit codes;
* the checks which cannot be completed: pgBackRest too old, `--max-archives-check-number` exceeded, plugin
  terminated by a signal;
* pgBackRest failing, or answering something the plugin cannot use: its error is the message, on one line, without
  its warnings, cut when too long, with special characters handled for each output format;
* the same results in the `nagios_strict`, `human`, `json` and `prtg` formats.

The plain cases of each service are checked here, and only here. The other files hold what goes beyond a message.

### `unit/test_retention.py`

* several repositories: backups counted together or for one `--repo`, latest backup and space used across them,
  repository keys with a gap (`repo1` and `repo3`);
* the units accepted for the ages (`--retention-age` and the like);
* a stanza upgrade: the alert stays until every repository has a backup of the current database;
* `--orphans`: a backup directory pgBackRest does not know is reported for its repository, unless it comes after the
  latest backup or the backup lock is held.

### `unit/test_archives.py`

* the sequence of WAL segments: gaps before the oldest backup, inside the range of a backup and after it, the end
  of a log file, the compression types;
* the options: `--latest-archive-age-alert`, `--ignore-archived-after`, `--ignore-archived-before`,
  `--max-archives-check-number`, `--extended-check`, `--list-archives`, and `--debug` with the json and prtg formats;
* several repositories: a segment missing from one of them only, the size of the archives, repositories which do
  not hold the same range of segments, or not the same PostgreSQL instance;
* backup history files, which are not WAL segments;
* backups taken offline, which have no WAL position;
* `--wal-segsize`, from 1MB to 1GB, and the units it accepts;
* timeline switches, followed through the history files, with every segment size, and the `.partial` segment a
  promotion leaves behind, which only `--extended-check` sees;
* diverged timelines, when the highest timeline of the repository is not the one the backups are on: an alert, not
  a check which never ends;
* stanza upgrades: only the archives of the current database are checked, also before its first backup;
* `--orphans`: segments older than the oldest backup of a repository are reported, unless the backup lock is held, and
  only once with `--extended-check`, which keeps its own warning for what `--orphans` does not report;
* `--from-latest-backup`: the check starts at the latest backup, and the commands recorded by the fake `pgbackrest`
  show that only the directories from the one of that backup on are listed, in each repository; without a backup to
  start from, the check and its commands are the ones made without the option; timelines which changed before or
  after the latest backup; `--orphans` and `--max-archives-check-number` with it.

### `unit/test_versions.py`

The pgBackRest versions which are accepted and refused: the numbers of a version are compared one by one, not as text.

### `unit/test_prtg.py`

There is no PRTG server to give the output to. What its manual asks from the sensors reading XML
([Custom Sensors](https://www.paessler.com/manuals/prtg/custom_sensors)) stands for it, as rules in
`harness/plugin.py` which are applied to every prtg output the two suites read.

* the rules themselves, against documents PRTG would refuse and documents it would read;
* the channels of each service, in each status;
* very large sizes, a `#` in the message and messages longer than the 2000 characters PRTG reads.

### `unit/test_commands.py`

* the pgBackRest commands the plugin runs, with `--prefix` and `--config`;
* the log messages pgBackRest may print before its JSON output, which are ignored;
* quoting: a stanza, a configuration file, a repository or a file name holding characters which mean something to
  a shell reaches pgBackRest as it is, and runs nothing.

## End-to-end tests

The files run in name order against the same deployed cluster, and can run several times against it: the expected
values come from `pgbackrest info`, not from constants. After deployment the cluster holds one full backup, in the
first repository only, and a standby in streaming replication.

| File | What it does to the cluster | What is checked |
|---|---|---|
| `test_10_basics.py` | nothing | `--version`, `--help`, `--config`; `--prefix` as the `monitoring` user, with the `sudo` rule of `INSTALL.md`, and as root; a stanza name holding shell characters; the same pgBackRest version on every host |
| `test_15_multi_repo.py` | a full backup in the second repository | an empty repository is CRITICAL; backups and archives of every repository, together and with `--repo` |
| `test_20_retention.py` | a differential and an incremental backup; a made-up backup directory in a posix repository | counts, ages and sizes against `pgbackrest info`; a backup in progress; `--orphans` until `expire` removes the directory; the same answer from every host and in every output format |
| `test_30_archives.py` | two WAL switches | the range checked, the number and size of the segments against `pgbackrest repo-ls`, the options of the service, what `--from-latest-backup` lists, the prtg format |
| `test_32_offline_backup.py` | a backup with PostgreSQL stopped | the `archives` service leaves it out, the `retention` service counts it |
| `test_35_activity.py` | pgbench runs; a full, a differential and an incremental backup under load | no backup in error, archives complete up to the last segment written, standby in sync |
| `test_40_timeline.py` | point-in-time recovery of the primary, promotion, standby rebuilt with `restore --delta` | the archives are OK across both timelines |
| `test_45_diverged_timeline.py` | the standby is promoted while the primary keeps running, and archives to the same repositories | the `archives` service is CRITICAL and names both timelines; OK again once the repositories are cleaned and the standby rebuilt |
| `test_50_tde.py` | nothing | tables and WAL are encrypted as asked, on both instances and, in `direct` mode, in the repositories |
| `test_60_backup_error.py` | a table damaged on disk, then an incremental backup | the `retention` service is CRITICAL for the backup pgBackRest flagged; OK again once it is expired |
| `test_70_icinga2.py` | nothing | the status, output and performance data Icinga 2 kept for five services run over SSH; every value reaches Graphite |
| `test_80_stanza_upgrade.py` | the primary is replaced by a new, empty instance, then `stanza-upgrade` | database mismatch while only one repository is upgraded; no backup for the current database until each repository has one |
| `test_90_missing_archive.py` | an archived segment removed from the first repository | CRITICAL with its name for that repository, OK when another one has it; OK again once new backups expire the gap |

Some of them only run on some clusters:

* `test_15_multi_repo.py` needs two repositories, `test_50_tde.py` needs `--tde` or `--tde-wal`, and
  `test_70_icinga2.py` needs `--icinga2`;
* the page checksum test of `test_60_backup_error.py` is skipped with pg_tde, where pgBackRest cannot validate them;
* with the packaged plugin (`--plugin package`), the tests of what changed since that release are skipped.

`test_40_timeline.py` is also the hardest test for the deployment: both a point-in-time recovery and a standby rebuild
must work, with real WAL volume in between.

## Clusters used by the continuous integration

The same end-to-end tests run on every row of the matrix in
[`.github/workflows/main.yml`](../.github/workflows/main.yml). Each row is a set of `tests/run.py all` options:

| Row | What it adds |
|---|---|
| el9, s3 | single S3 repository, no repository host |
| el10, repo host, posix + s3, Icinga 2 | repository host over TLS, two repositories, checks run by Icinga 2 |
| debian13, repo host, s3 + posix, backups from the standby | S3 as first repository, `backup-standby=y` |
| ubuntu2404, posix + azure | Azure as second repository, shared posix volume |
| debian13 and el9, packaged check_pgbackrest | the plugin released in the PGDG repositories instead of this commit |
| debian13, pgBackRest integration branch | pgBackRest built from its development branch; allowed to fail |
| debian13, percona with pg_tde | Percona Distribution, encrypted tables |
| el9, percona with pg_tde and WAL encryption | encrypted tables and WAL, archived through the pg_tde wrappers |
