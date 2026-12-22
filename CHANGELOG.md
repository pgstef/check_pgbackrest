Changelog
=========

v2.6 (under development):

  - New `--from-latest-backup` option of the archives service, to start the
  check at the latest backup instead of the oldest one. Only the directories
  of the WAL archives which follow that backup are listed in the repository,
  which makes a frequent check of the latest archives cheap. Not allowed with
  `--ignore-archived-after`, `--ignore-archived-before` and `--extended-check`.
  - ...

2026-12-14 v2.5:

  - Only support pgBackRest **2.55.0** and above. All the supported versions
  now have three numbers, and so must the `--target-version` given to the
  `pgbackrest_version` service (eg. `2.55.0`).
  - Fix the archives service which took the backup history files (`.backup`)
  for WAL segments. A missing WAL segment where a backup started was not
  detected, and `--ignore-archived-before` could wrongly report missing
  archives when a backup ended in the checked period. (Reported by Ozano Neto)
  - Use `--wal-segsize` to find the boundary WAL of a timeline switch in the
  history files. It was computed for 16MB segments, leading to an endless WAL
  archives check with other segment sizes. (Reported and fix suggested by
  vsuchard)
  - Compare the pgBackRest version with the minimum supported one number by
  number. Versions were compared as text, so that pgBackRest `2.100.0` would
  have been refused as too old.
  - Fix the comparison of the databases across repositories in the archives
  service. Repository keys which do not follow each other (eg. `repo1` and
  `repo3`) raised a false "database mismatch across repos" alert, and
  repositories with a key of two digits were not always compared.
  - Fix the detection of the current database of a stanza once its history
  holds ten of them: the tenth one was ignored.
  - The retention service now fails when a repository holds no backup for the
  current database, for example after a successful `stanza-upgrade` and before
  the next backup: the backups of the previous database can't be used to
  restore the current one.
  - Fix Perl warnings about uninitialized values in the archives service, when
  no archived WAL is found, in the stanza or in one of its repositories, or
  when there is no backup for the current database.
  - When a pgBackRest command fails, the services now end with the `UNKNOWN`
  status and the error message of pgBackRest, printed on the standard output
  in the chosen output format. The exit code used to be the one of a `WARNING`
  or an arbitrary one, with a message on the standard error only, such as the
  misleading "pgBackRest output was not valid JSON" when run as root: since
  version 2.59.0, pgBackRest refuses to run as root unless its `allow-root`
  option is set. The plugin has to be executed by the user running pgBackRest,
  or by another one, like the monitoring user, with `--prefix` (eg.
  `--prefix="sudo -u postgres"`).
  - The services also end with the `UNKNOWN` status, rather than with a
  message on the standard error and an arbitrary exit code, when pgBackRest is
  older than the oldest supported version, when the
  `--max-archives-check-number` limit is exceeded and when the plugin is
  terminated by a signal.
  - Fix the intervals holding a zero, eg. `0h 90m` or `1h0m30s`: what
  followed the zero was ignored, `--retention-age="0h 90m"` meaning 0 second.
  - Write the intervals with the largest units possible: `1h` rather than
  `60m`, `1d` rather than `24h`, `1h1m` rather than `1h60s`, and `1w` rather
  than `7d` followed by a space.
  - Remove the WAL segments arithmetic of PostgreSQL 9.2 and older, which
  pgBackRest does not support anymore. It was applied to a stanza whose history
  started with such a version, where a missing segment `FF` of the current
  database went unnoticed.
  - Check the intervals given to the options when the plugin starts: a
  malformed one, eg. `--retention-age=abc`, is answered as the other wrong
  options are, with a `FATAL` message followed by the usage and the exit code
  127. The exit code was 255, with a message printed once pgBackRest had run.
  - Check the `--wal-segsize` value: as for PostgreSQL, it must be a power of
  two between 1MB and 1GB, with the b, k, m or g units. Other values ended in
  Perl errors, or were accepted and gave wrong results.
  - Ignore the log messages pgBackRest prints before its output, eg. the
  warning about an invalid option in its configuration file.
  - Fix the `pgbackrest_version` service when `--config` is used: the option
  is not valid for `pgbackrest version`, and is not passed to it anymore.
  - The alert messages of the retention service now name the option which
  raised them, eg. `backups are too old (--retention-age)`. Monitoring rules
  matching the previous text have to be adapted. (Contributed by Christophe
  Courtois)
  - The archives service now detects when the highest timeline found in the
  repository forked before the backups, which go on on the previous timeline.
  This happens when another instance archives to the same repository, eg.
  after a restore. It fails early with "latest backup is on timeline 2, but WAL
  archives exist on timeline 3 which forked before it", rather than looking for
  the end of the timeline until all the memory is used, or leaving out the WAL
  segments needed by the latest backup.
  - Follow the ancestors of the latest timeline as listed in its history file,
  rather than expecting timeline ids to follow each other: a timeline 4 coming
  from timeline 2 raised a false "00000003 boundary WAL not determined" alert.
  - Fix the retention and archives services, which were `OK` when the current
  database was not the same in every repository, eg. when `stanza-upgrade` did
  not reach one of them: pgBackRest then reports the stanza in error
  ("database mismatch across repos") and each repository as ok. The error of
  the stanza is now reported as `CRITICAL` when no repository is in error.
  - Escape the messages in the output: in the `nagios` and `nagios_strict`
  formats a message is written on one line and a `|`, which starts the
  performance data, is replaced by a space; in the `prtg` format `&`, `<` and
  `>` are escaped. These characters can be found in the error messages of
  pgBackRest.
  - Check that the `--max-archives-check-number` value is a number: anything
  else gave a Perl warning and a wrong "limit exceeded" answer.
  - Quote the values used in the pgBackRest commands: the stanza name, the
  configuration file and the repository given to the plugin, and the names of
  the files found in a repository. With characters meaning something to a
  shell, a part of such a value could be run as a command. The `--prefix` and
  `--command` values are still used as they are given.
  - Remove the Perl modules which were loaded without being used: JSON is the
  only module needed which does not come with Perl, and Data::Dumper is not
  required anymore. The directory of the plugin is no longer added to `PATH`.
  - Fix `--help` where `perldoc` is not installed, eg. on Debian and Ubuntu
  without the `perl-doc` package: the source code of the plugin was printed
  instead of its documentation. The plugin doesn't call `perldoc` anymore.
  - The `--debug` messages are now printed on the standard error. They were
  mixed with the result of the service on the standard output, which was not
  valid JSON or XML anymore with `--output=json` or `--output=prtg`.
  - Read the repositories in the order of their keys in the archives service.
  The order changed from one run to the next: so did the repository where a
  WAL archive found in several of them was taken, and with it the age of the
  latest archive.
  - New performance data in the retention service: the duration of the latest
  backup (`latest_bck_duration`), the size of the database it saved
  (`latest_bck_db_size`), the size of what it had to copy (`latest_bck_size`)
  and the space it uses in the repository (`latest_bck_repo_size`), as well as
  the space used by all the backups (`backups_repo_size`).
  - New performance data in the archives service: the space used in the
  repository by the WAL archives found (`archives_size`).
  - The retention service tells when a backup is running: the message of an
  `OK` result ends with `backup in progress (42%)`, and the percentage already
  copied is added to the performance data (`backup_progress`). The status of
  the service is never changed by it. The message is `backup or expire in
  progress` when pgBackRest gives no progress.
  - Sizes are given in bytes in the `nagios`, `nagios_strict` and `prtg` output
  formats (eg. `1536B`), and with larger units in the `human` and `json` ones
  (eg. `1.5KB`), as durations already are.
  - Fix the archives service when the stanza holds a backup taken offline
  (`--no-online`): such a backup has no WAL position, which raised a false
  "wrong sequence, 1 missing file(s)" alert and Perl warnings. Offline backups
  are now left out of the WAL archives check.
  - New `--orphans` option, to warn about what the `expire` command of
  pgBackRest should have removed from a repository: with the retention service,
  the directory of a backup which pgBackRest does not know anymore, and with
  the archives service, WAL archives older than the oldest backup.
  - Follow the rules of PRTG for the message of the `prtg` output format: a
  `#`, where PRTG clips a message, is replaced by a space, and a message longer
  than the 2000 characters PRTG takes is cut. The documentation now describes
  this output format.

2024-07-05 v2.4:

  - Only support pgBackRest **2.52** and above to fix issue with new pgBackRest
  versioning policy since `2.52.1`. (Reported by netphantm)
  - Add new `pgbackrest_version` service, in order to check for a specific
  pgBackRest target version.

2022-05-31 v2.3:

  - In case of pgBackRest db history change (after a successful `stanza-upgrade`),
  only the latest database system/version will be checked.
  (Reported by Hendrik Schöffmann)
  - Check if boundary WALs could be defined from history files in case of
  timeline switches.
  - Fix timeline switch detection from history files. (Reported by martindomeij)
  - Add `list-boundaries` option to debug print the boundary WALs fetched from
  the history files.
  - Eval pgBackRest JSON output in case of invalid config option would trigger
  warnings. (Reported by Manuel Alonso)

2021-12-06 v2.2:

  - The retention service will check if any error was detected during the backup
  (reported since pgBackRest 2.36).
  - Add nagios_strict output format to filter out unsupported types of values
  from performance data. (Reported by netphantm and Adrien Nayrat)
  - Support uncompressed files in the archives service. (Suggested by
  Jean-Philippe Guérard)
  - Add `retention-diff` and `retention-incr` options in the retention service.
  (Contributed by devopstales).
  - Add `retention-age-to-oldest` option in the retention service. (Suggested by
  Hendrik Schöffmann)

2021-09-21 v2.1:

  - Only support pgBackRest **2.33** and above in order to add support for the
  multi-repository feature.
  Introduce the `--repo` option to set the repository index to operate on.
  When multiple repositories will be found, if the `--repo` argument is not
  provided, the services will operate on all repositories defined, checking for
  inconsistencies across multiple repositories.
  It is however recommended to also define checks using the `--repo` argument to
  verify the sanity of each repository separately. (Reviewed by Adrien Nayrat)
  - Add a new `max-archives-check-number` option for the archives service.
  This is intended to use in case of timeline switch and when boundary WAL can't
  be detected properly, in order to prevent infinite WAL archives check.
  - Add `prtg` output format (Hans-Peter Zahno).

2021-02-10 v2.0:

  - Only support pgBackRest **2.32** and above in order to only use its internal
  commands. This remove Perl dependencies no-longer needed to reach repository 
  hosts or S3 compatible object stores.
  This also brings Azure compatible object stores support.
  The `repo-*` arguments have then been deprecated.
  - Support non-gz compressed files in the archives check (Magnus Hagander).
  - Fix the `ignore-archived-*` features when using pgBackRest internal commands 
  (Magnus Hagander).
  - Improve `ignore-archived-*` features to skip WAL consistency check for backups
  involving ignored archives.
  - Skip unneeded boundary WAL check on TL switch (reported by sebastienruiz). 
  - The retention service will now check that at least the backup directory exists,
  not only trusting the pgBackRest info command output (suggested by Michael Banck).

2020-07-28 v1.9:

  - The archives service will now only look at the archives listed between 
  the oldest backup start archive and the max WAL returned by the pgBackRest 
  info command. This should avoid unnecessary alerts. 
  To extend the check to all the archives found, the new --extended-check 
  argument has been implemented (suggested by blogh).
  - Remove refresh of pgBackRest info return after getting the archives list. 
  That avoids CRITICAL alert if an archive is generated between those two steps. 
  Instead, a WARNING message "max WAL is not the latest archive" will be 
  displayed (suggested by blogh).
  - Fix S3 archives detection (reported by khadijahvf).
  - New enable-internal-pgbr-cmds argument, for pgBackRest >= 2.28. Internal
  pgBackRest commands will then be used to list and get the content of files
  in the repository instead of Perl specific drivers. This is, for instance,
  needed to access encrypted repositories. This should become the default and
  only access method in the next release, removing some Perl dependencies.

2020-03-16 v1.8:

  - Change output of missing archives. The complete list is now only shown in 
  --debug mode (suggested by Guillaume Lelarge).
  - Add --list-archives argument to print the list of all the archived WAL 
  segments.

2020-01-14 v1.7:

  - Rename --format argument to --output.
  - Add json output format.
  - Add timing debug information.
  - Improve performance of the needed wal list check.

2019-11-14 v1.6:

  - Check for each backup its needed archived WALs based on wal start/stop 
  information given by the pgBackRest "info" command.
  - Return WARNING instead of CRITICAL in case of missing archived WAL prior 
  to latest backup, regardless its type.
  - Add ignore-archived-before argument to ignore the archived WALs before the 
  provided interval.
  - Rename ignore-archived-since argument to ignore-archived-after.
  - Add --retention-age-to-full argument to check the latest full backup age.
  - Fix bad behavior on CIFS mount (reported by `renesepp`).
  - Add Amazon s3 support for archives service (Andrew E. Bruno).
  - Avoid chdir when scanning a directory to avoid some problems with 
  `sudo -u` (Christophe Courtois).
  - New check_pgb_version service (suggested by Christophe Courtois).

2019-03-18 v1.5:

  - Order archived WALs list by filename to validate if none is missing.
  - Add --debug option to print some debug messages.
  - Add ignore-archived-since argument to ignore the archived WALs since the 
  provided interval.
  - Add --latest-archive-age-alert to define the max age of the latest 
  archived WAL before raising a critical alert.
