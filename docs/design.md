# Design choices

## pgBackRest commands, and nothing else

The plugin runs four pgBackRest commands: `info`, `repo-ls`, `repo-get` and `version`. It never opens a file of the
repository by itself.

Before version 2.0 it did: it read the directories of a local repository, and needed more Perl modules and more
options to reach a repository host or an object store. Asking pgBackRest instead means that:

* every type of repository pgBackRest supports works, encrypted or not, without anything to install or to configure;
* JSON is the only Perl module needed which does not come with Perl;
* the plugin needs the same rights as pgBackRest, and no other.

The price is the oldest version of pgBackRest supported, which follows the commands and the output the plugin relies
on: see the [supported versions](guide/versions.md#supported-versions-of-pgbackrest).

## A second opinion on what pgBackRest reports

`pgbackrest info` is where everything starts, but the plugin does not stop at it:

* `info` only gives the oldest and the latest archived WAL segments: the `archives` service lists the repository to
  find every segment in between;
* `info` reads the backups from its own records: the `retention` service looks for the directory of each of them.

Both are cheap compared to reading the files, which the plugin leaves to pgBackRest.

## Thresholds given to the plugin

The plugin does not read the retention settings of pgBackRest. They can be set in several places, for several
repositories and hosts, and above all a check must not get its thresholds from the configuration it verifies: given
on the command line, they also tell when that configuration changed by mistake.

## Finding the WAL segments which should be there

The names of the WAL segments follow each other, so the service builds the list of the segments it expects from the
first one to the last one, and compares it with what the repository holds. Two things make it less simple:

* the size of a WAL segment, on which the names depend, and which the repository does not tell: hence
  `--wal-segsize`;
* the timelines. A promotion or a restore starts a new timeline at some point of the previous one. The service reads
  the history file of the latest timeline, which lists its ancestors and where each of them ended, and follows that
  path. When the backups are not on that path, it stops with an alert rather than looking for segments which do not
  exist.

By default the check starts at the oldest backup: older WAL segments are of no use to restore anything. With
`--from-latest-backup` it starts at the latest one.

## WARNING or CRITICAL for a missing WAL segment

What matters most is the latest backup: with it and every WAL segment which follows, the instance can be recovered
up to the latest archive. A WAL segment missing there is `CRITICAL`, and so is one missing between the start and the
end of any backup, which cannot be restored without it.

A WAL segment missing before the latest backup, between two backups, limits how far the older backups can be
recovered. That is a loss, but not one which prevents a restore: it is a `WARNING`.

## UNKNOWN when the service cannot answer

When a pgBackRest command fails, when pgBackRest is too old or when the plugin is stopped, the service knows nothing
about the backups: saying `OK` or `CRITICAL` would be wrong either way. The status is `UNKNOWN`, with the error
message of pgBackRest, printed in the chosen output format so that the monitoring system shows it.

## A report, not a real-time monitor

The plugin tells what a repository holds at the time it runs. Listing the archived WAL segments has a cost which
grows with the repository, so the `archives` service is made to run once a day rather than every minute. With
`--from-latest-backup` that cost follows what was archived since the latest backup, for a check run more often. The
running state of the archiving and of the backups is better watched where it happens, in PostgreSQL and in the logs
of pgBackRest.

## One file

The plugin is a single Perl script, with its documentation inside: `--help` prints it. It can be copied on a host
and run, and what a host runs can be read.
