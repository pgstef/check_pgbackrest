# Retention service

The `retention` service tells whether the backups of a stanza are the expected ones: how many there are, and how old.
It reads what `pgbackrest info` reports, and looks for the directory of each backup in the repository.

```{literalinclude} /_generated/examples/retention.txt
:language: console
```

Without any other option, the service only alerts on [what is always checked](#what-is-always-checked). The options
below add the thresholds of a backup policy. What follows the `|` are the details of the result: see
[Details](#details).

The examples of this page are the output of the plugin for a stanza backed up every night since
{{ examples_first_backup }}, with a full backup on Sunday and a differential one the other days. It is
{{ examples_today }}, 12:00 UTC. Most of them use `--output=human`, which is easier to read: see
[Output formats](output.md).

## Number of backups

`--retention-full`, `--retention-diff` and `--retention-incr` give the smallest number of full, differential and
incremental backups the stanza must hold. The service is `CRITICAL` below it.

## Age of the backups

The age of a backup is counted from the time it ended.

| Option | The service is `CRITICAL` when |
|---|---|
| `--retention-age` | the latest backup, whatever its type, is older |
| `--retention-age-to-full` | the latest full backup is older |
| `--retention-age-to-oldest` | the oldest backup is not that old yet |

An age is a number followed by a unit, `s`, `m`, `h` or `d`, and several of them can be given together: `24h`,
`1d12h`. A number without unit is a number of seconds.

```{literalinclude} /_generated/examples/retention-thresholds.txt
:language: console
```

The same check when the backup of last night did not run:

```{literalinclude} /_generated/examples/retention-age.txt
:language: console
```

Each message names the option which raised it. Several of them are separated by commas:

```{literalinclude} /_generated/examples/retention-several.txt
:language: console
```

## What is always checked

The service is `CRITICAL`, whatever the options, when:

* a backup reported by pgBackRest has no directory in the repository;

  ```{literalinclude} /_generated/examples/retention-missing.txt
  :language: console
  ```

* pgBackRest detected an error during a backup: `error(s) detected during backup 20251228-014000F (repo1)`;
* a repository holds no backup of the current database, for example after a successful `stanza-upgrade` and before
  the next backup: the backups of the previous database cannot restore the current one;

  ```{literalinclude} /_generated/examples/retention-upgrade.txt
  :language: console
  ```

* pgBackRest reports the stanza, or one of its repositories, in error: the message is the one of pgBackRest.

This is not a verification of the backups: the service does not read their files.

## Backup in progress

While a backup is running, the message of an `OK` result ends with its progress, which is also in the details
(`backup_progress`). The status of the service does not change.

```{literalinclude} /_generated/examples/retention-progress.txt
:language: console
```

The message is `backup or expire in progress` when pgBackRest gives no progress, which is the case when a backup
starts and while the `expire` command runs.

A backup in progress is only seen from the host taking the backup, and from the hosts which reach the repository
through it.

## Backups which should have been removed

With `--orphans`, the service is `WARNING` when a repository holds the directory of a backup which pgBackRest does
not know anymore, and which its `expire` command should have removed.

```{literalinclude} /_generated/examples/retention-orphans.txt
:language: console
```

Nothing is reported while a backup or the `expire` command is running. A directory newer than the latest backup is
left out: it may belong to a backup which is running, or to one which will be resumed.

## Several repositories

Without `--repo`, the backups of all the repositories are counted together, and the details are about all of them.
Here the second repository gets a full backup on Sunday, and nothing else:

```{literalinclude} /_generated/examples/retention-repos.txt
:language: console
```

With `--repo`, the service only looks at one repository, which can have its own thresholds:

```{literalinclude} /_generated/examples/retention-repo2.txt
:language: console
```

## Details

| Detail | What it is |
|---|---|
| `full`, `diff`, `incr` | number of backups of each type |
| `latest_bck`, `latest_bck_type` | label and type of the latest backup |
| `latest_bck_age` | time since the latest backup ended |
| `latest_bck_duration` | time the latest backup took |
| `latest_bck_db_size` | size of the database the latest backup saved |
| `latest_bck_size` | size of what the latest backup had to copy |
| `latest_bck_repo_size` | space the latest backup uses in the repository |
| `latest_full`, `latest_full_age` | label and age of the latest full backup, with `--retention-age-to-full` |
| `oldest_bck`, `oldest_bck_age` | label and age of the oldest backup |
| `backups_repo_size` | space used in the repository by all the backups |
| `backup_progress` | percentage already copied by the backup in progress |
