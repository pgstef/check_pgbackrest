# Best practices

What follows is a starting point: which checks to schedule, and with which thresholds. The pages of each service
describe the options.

## Where and as which user

Run the plugin on a host where pgBackRest is configured for the stanza: a database host or the repository host. It
never reads the repository itself, it asks pgBackRest: the repository can be anywhere pgBackRest can reach.

The pgBackRest commands have to be run by the user running pgBackRest, usually `postgres` on a database host and
`pgbackrest` on a repository host. When the monitoring system runs the plugin as another user, give it
`--prefix="sudo -u postgres"`: the [installation page](installation.md#monitoring-user) has the `sudo` rule it
needs. Do not run the plugin as root.

A backup in progress is only reported from the host which takes the backups.

## Which checks to schedule

| Check | What it tells |
|---|---|
| `retention`, with the thresholds of the backup policy | the backups run, and the repository keeps as many of them as expected |
| `archives`, with `--latest-archive-age-alert` | the WAL segments are archived, and none is missing to restore the backups |
| `pgbackrest_version`, with the version in use | a host was left out of an upgrade of pgBackRest, which wants the same version on the database and repository hosts |

Once a day is enough for each of them:

* run `retention` once the backup of the day, or of the night, is supposed to be finished: the check then tells
  about that backup, and not about the one of the day before. When backups are taken more often, run it after each
  of them;
* run `archives` once a day too. It asks pgBackRest for the list of every archived WAL segment, which takes longer as
  the repository grows: run it with `--debug` to see how long each step takes, and keep the timeout of the monitoring
  system above it. A second check can look at the
  [latest archives more often](#checking-the-latest-archives-more-often);
* the version checks only run `pgbackrest version`.

The plugin reports on the content of a repository. It is not meant to run every minute, and does not replace the
monitoring of the archiving in PostgreSQL itself.

## Thresholds of the retention service

Take them from the backup policy, not from what the repository holds today: the check is there to tell when both
do not match anymore.

| Option | Value to start with | With a full backup a week and another backup every night |
|---|---|---|
| `--retention-age` | time between two backups | `24h` |
| `--retention-age-to-full` | time between two full backups | `7d` |
| `--retention-full` | number of full backups the repository always holds | `2`, when two are kept |
| `--retention-age-to-oldest` | period over which a restore must be possible | `7d`, when two are kept |

The two ages go with a check run once the backup is supposed to be finished: the latest backup has then just
ended, and when it failed, the previous one is older than the time between two backups. A check which may run while
a backup is being taken needs a margin on top of it, for the time a backup takes.

`--retention-age-to-oldest` raises an alert with a new stanza, until its first backup is old enough.

Use `--retention-diff` and `--retention-incr` when a number of differential or incremental backups is part of the
policy.

## Thresholds of the archives service

* `--latest-archive-age-alert`: longer than the time PostgreSQL may take to archive a WAL segment, which depends on
  its activity and on its `archive_timeout` setting. An instance with no activity and no `archive_timeout` archives
  nothing, and raises an alert.
* `--wal-segsize`: always, when the WAL segments of the instance are not 16MB large.
* `--max-archives-check-number`: well above the number of WAL segments the repository holds, for example twice as
  many. It is a limit to the time and the memory a check can take, not a threshold.

Keep `--ignore-archived-before`, `--ignore-archived-after` and `--extended-check` for the cases they are made for.
A check with `--ignore-archived-before` no longer tells whether the older backups can be restored, and should not be
combined with `--extended-check`.

## Checking the latest archives more often

Once a day is usually enough. To be told sooner about a WAL segment missing since the latest backup, a second
`archives` check can run more often with
[`--from-latest-backup`](guide/archives.md#starting-at-the-latest-backup). It only looks at what was archived since
the latest backup, so the time it takes does not follow the size of the repository:

```{literalinclude} /_generated/examples/archives-recent.txt
:language: console
```

Run it as often as a missing WAL segment has to be known, every hour for example, with the
`--latest-archive-age-alert` of the daily check.

It does not replace the daily check, which is the only one to look at the older backups and at the WAL segments
between them. Here three WAL segments are missing since last Monday: the daily check
[reports them](guide/archives.md#what-is-checked), this one does not.

```{literalinclude} /_generated/examples/archives-recent-before.txt
:language: console
```

## Several repositories

Schedule each check once per repository, with `--repo`, and once without it:

* with `--repo`, each repository has to be complete on its own, and can have its own thresholds;
* without it, the check also tells when the repositories do not hold the same database.

A WAL segment missing in one repository and found in another one is only reported by the check of that repository.

## What the expire command left behind

Add `--orphans` to both services to be warned about the backups and the WAL segments pgBackRest should have removed,
which take space in the repository. With a new stanza, the `archives` service raises this warning until pgBackRest
expires something for the first time.

## Output format

* `nagios` is what Nagios and the systems compatible with it expect.
* `nagios_strict` is for the systems which store the performance data and refuse the values which are not numbers.
* `json` is for anything else which can run a command and read its output.

Whatever the monitoring system reads, keep `human` in mind for the terminal. Run on the host, without any threshold,
a service tells what the repository holds, with readable durations and sizes: this is the quickest way to understand
an alert, or to look at the backups and the archives without opening the monitoring system.

```{literalinclude} /_generated/examples/archives-human.txt
:language: console
```

## Large repositories

With a lot of archived WAL segments, most of the time of the `archives` service goes to decoding the list of the
files. Install JSON::XS (see the [installation page](installation.md#jsonxs)), which makes it several times faster.
