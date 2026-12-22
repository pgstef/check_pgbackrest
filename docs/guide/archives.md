# Archives service

The `archives` service tells whether the WAL segments needed to restore the backups, and to recover up to the latest
archive, are all in the repository. pgBackRest only reports the oldest and the latest WAL segments it holds: the
service lists the repository to find each segment in between.

```{literalinclude} /_generated/examples/archives.txt
:language: console
```

The examples of this page are the output of the plugin for a stanza backed up every night since
{{ examples_first_backup }}, where a WAL segment is archived every 30 minutes. It is {{ examples_today }}, 12:00
UTC. Some of them use `--output=human`: see [Output formats](output.md).

## What is checked

The check goes from the WAL segment where the oldest backup started (`min_wal`) to the latest WAL segment pgBackRest
reports (`max_wal`):

```{literalinclude} /_generated/examples/archives-human.txt
:language: console
```

Each WAL segment between them has to be archived. The status depends on where a missing one is:

| Status | Missing WAL segment | What it means |
|---|---|---|
| `CRITICAL` | after the start of the latest backup, or between the start and the end of any backup | the latest backup cannot be recovered up to the latest archive, or a backup cannot be restored at all |
| `WARNING` | before the latest backup, and outside of every backup | the older backups cannot be recovered past it, the latest one is not affected |

A WAL segment missing since this morning, after the latest backup:

```{literalinclude} /_generated/examples/archives-missing.txt
:language: console
```

Three WAL segments missing since last Monday, between two backups:

```{literalinclude} /_generated/examples/archives-missing-before.txt
:language: console
```

The message gives the first and the last missing segments. `--debug` lists them all, on the standard error:

```{literalinclude} /_generated/examples/archives-debug.txt
:language: console
```

## Age of the latest archive

With `--latest-archive-age-alert`, the service is `CRITICAL` when the latest WAL segment was archived longer ago
than the interval given. Here nothing was archived for two and a half hours:

```{literalinclude} /_generated/examples/archives-age.txt
:language: console
```

An interval is a number followed by a unit, `s`, `m`, `h` or `d`, and several of them can be given together:
`1h30m`. A number without unit is a number of seconds.

## WAL segment size

The names of the WAL segments depend on their size, which the service cannot read from the repository: it is 16MB
unless `--wal-segsize` says otherwise. With another size and without the option, the service looks for segments
PostgreSQL never wrote. Here the segments are 64MB large:

```{literalinclude} /_generated/examples/archives-segsize-default.txt
:language: console
```

```{literalinclude} /_generated/examples/archives-segsize.txt
:language: console
```

The size is a power of two between `1MB` and `1GB`, as for PostgreSQL.

## Timelines

A promotion or a restore starts a new timeline, which is the first part of the name of a WAL segment. When the
archives are on several timelines, the service reads the history file of the latest one to know where each of its
ancestors ended, and follows them. Here a standby was promoted last Monday:

```{literalinclude} /_generated/examples/archives-timeline.txt
:language: console
```

`--list-boundaries`, with `--debug`, prints the WAL segment where each timeline ended:

```{literalinclude} /_generated/examples/archives-boundaries.txt
:language: console
```

The service is `CRITICAL` when the backups are not on the latest timeline or on one of its ancestors. WAL segments
then exist on a timeline which left the one of the backups before them: another instance archives to the same
repository, for example a copy which was restored and started.

```{literalinclude} /_generated/examples/archives-forked.txt
:language: console
```

## Archives outside of the check

The WAL segments older than the oldest backup, and the ones newer than the latest segment pgBackRest reported, are
ignored: the latter are the segments archived while the service runs. With two days of WAL segments older than the
oldest backup, the result is the same as without them:

```{literalinclude} /_generated/examples/archives-older.txt
:language: console
```

Two options look at them:

* `--extended-check` takes every WAL segment found into account, in the check and in the details, and the service is
  `WARNING` when some are older than the oldest backup (`min WAL is not the oldest archive`) or newer than the
  latest one reported (`max WAL is not the latest archive`);

  ```{literalinclude} /_generated/examples/archives-extended.txt
  :language: console
  ```

* `--orphans` is `WARNING` when a repository holds WAL segments older than its oldest backup, which the `expire`
  command of pgBackRest should have removed. This is expected as long as pgBackRest has not expired anything, for
  example with a new stanza. Nothing is reported while a backup or the `expire` command is running.

  ```{literalinclude} /_generated/examples/archives-orphans.txt
  :language: console
  ```

## Starting at the latest backup

`--from-latest-backup` starts the check at the WAL segment where the latest backup started, instead of the oldest
backup. The older backups and the WAL segments which come before are left out:

```{literalinclude} /_generated/examples/archives-from-latest.txt
:language: console
```

The service then only lists the directories of the repository which hold the WAL segments of that range, instead of
every archived WAL segment: this is the check to
[run more often](../best-practices.md#checking-the-latest-archives-more-often) than the one of every backup, which it
does not replace. `--debug` tells what was left out:

```{literalinclude} /_generated/examples/archives-recent-debug.txt
:language: console
```

With this option:

* a missing WAL segment is always `CRITICAL`: none of them comes before the latest backup;
* the details are about the range checked. `min_wal` and `oldest_archive` are the WAL segment where the latest
  backup started, `num_unique_archives` and `archives_size` count the WAL segments found from there on, and start
  again with each backup. `oldest_bck` is still the oldest backup pgBackRest reports, which is not checked;
* the timelines are followed from the latest backup on: a timeline switch which came before it is not looked at, and
  the service is still `CRITICAL` when the latest archive is on a timeline that backup cannot reach;
* without a backup to start from, as with a new stanza, the check is the same as without the option;
* `--ignore-archived-before`, `--ignore-archived-after` and `--extended-check`, which also set what is checked, are
  refused. `--orphans` reports the same as without the option.

## Checking a part of the archives

`--ignore-archived-before` leaves out the WAL segments archived longer ago than the interval given, and
`--ignore-archived-after` the ones archived since. The backups taken in the period which is left out are not checked
either.

```{literalinclude} /_generated/examples/archives-ignore.txt
:language: console
```

`--max-archives-check-number` stops the service when it has more WAL segments to check than the number given. The
status is then `UNKNOWN`:

```{literalinclude} /_generated/examples/archives-limit.txt
:language: console
```

## Several repositories

Without `--repo`, a WAL segment is looked for in every repository, and has to be in one of them: it counts once in
the details. With `--repo`, each segment has to be in that repository.

`--from-latest-backup` follows the same rule: without `--repo` the check starts at the latest backup of all the
repositories, with it at the latest backup of that repository.

## What is not checked

* After a successful `stanza-upgrade`, only the WAL segments and the backups of the current database are checked.
* A backup taken offline (`--no-online`) needs no WAL segment to be restored: the service does not look at it.
* The service does not read the WAL segments: it only looks for their files.

When pgBackRest reports no WAL segment for the current database, as with a stanza which was just created, there is
nothing to check and the status is `UNKNOWN`:

```{literalinclude} /_generated/examples/archives-none.txt
:language: console
```

## Details

| Detail | What it is |
|---|---|
| `latest_archive_age` | time since the latest WAL segment was archived |
| `num_unique_archives` | number of WAL segments found |
| `archives_size` | space they use in the repository |
| `num_missing_archives` | number of missing WAL segments, when the service is `CRITICAL` because of them |
| `oldest_missing_archive`, `latest_missing_archive` | first and last missing WAL segments |

The `human` and `json` output formats also give:

| Detail | What it is |
|---|---|
| `min_wal`, `max_wal` | first and last WAL segments of the check: `min_wal` is where the oldest backup started or, with `--from-latest-backup`, the latest one |
| `oldest_archive`, `latest_archive` | first and last WAL segments found |
| `oldest_bck`, `oldest_bck_type`, `oldest_bck_archive_start` | oldest backup, and the WAL segment where it started |
| `latest_bck`, `latest_bck_type`, `latest_bck_archive_start` | latest backup, and the WAL segment where it started |
