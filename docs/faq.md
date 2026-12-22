# Frequently asked questions

## The status is UNKNOWN with "must not be run as the root user"

```{literalinclude} /_generated/examples/output-unknown.txt
:language: console
```

Since version 2.59.0, pgBackRest refuses to run most of its commands as root. Run the plugin as the user running
pgBackRest, or give it `--prefix="sudo -u postgres"` with the `sudo` rule of the
[installation page](installation.md#monitoring-user): the monitoring user itself does not have to read the
repository. Before check_pgbackrest 2.5, the same situation ended with `pgBackRest output was not valid JSON`.

## Does it work with S3, Azure, a repository host or an encrypted repository?

Yes: whatever pgBackRest can reach, since the plugin only asks pgBackRest. Nothing has to be installed or configured
for a type of repository.

## The archives service reports missing files which are in the repository

Run the service with `--debug --output=human`: the debug messages give the pgBackRest commands which were run, the
WAL segments which were ignored and the ones which are missing, and the details give the first and last segments of
the check. Then look at:

* `--repo`: with it, a segment has to be in that repository, even when another one holds it;
* `--ignore-archived-before`: before check_pgbackrest 2.5, a backup which ended in the checked period could raise a
  false alert;
* the size of the WAL segments, when the missing files have names PostgreSQL never used: an instance whose segments
  are not 16MB large needs [`--wal-segsize`](guide/archives.md#wal-segment-size).

## "latest backup is on timeline 1, but WAL archives exist on timeline 2 which forked before it"

```{literalinclude} /_generated/examples/archives-forked.txt
:language: console
```

Another instance archived WAL segments to the same repository, on a timeline which starts before the backups: the
usual cause is a copy of the instance which was restored and started without its archiving being turned off. The
backups of the stanza are not affected, but the WAL segments of that timeline are not part of their history.
`--debug --list-boundaries` prints where each timeline ended.

Before check_pgbackrest 2.5, the service did not stop there: it kept looking for the end of the timeline, using
more and more memory.

## A warning is raised for WAL segments pgBackRest removed on purpose

The service checks every WAL segment from the oldest backup on. When pgBackRest is told to only keep the WAL
segments of some backups, the segments between the other ones are missing by design, and point-in-time recovery from
these backups is not possible: this is what the `WARNING` tells. The service stays `WARNING`, not `CRITICAL`, as
long as nothing is missing for the latest backup.

## The archives service takes a long time, or a lot of memory

The service reads the list of every archived WAL segment, which takes longer as the repository grows:

* install JSON::XS, which decodes that list several times faster (see the
  [installation page](installation.md#jsonxs));
* run the service once a day, which is enough, and keep the timeout of the monitoring system above the time it
  takes: `--debug` prints the time of each step;
* set `--max-archives-check-number` as a limit;
* to check more often, add a second service with `--from-latest-backup`, which only lists what was archived since
  the latest backup: see the [best practices](best-practices.md#checking-the-latest-archives-more-often).

## Does the retention service check that the backups can be restored?

No. It checks what pgBackRest reports about them, that the directory of each backup is in the repository, and that
pgBackRest detected no error while taking them. It does not read the files of a backup.

## The monitoring system complains about invalid performance data

Some details are text, such as the label of the latest backup, and some systems only take numbers as performance
data. Use `--output=nagios_strict`, which leaves the other ones out.
