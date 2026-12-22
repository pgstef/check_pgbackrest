# Output formats

`--output` chooses how a result is printed. A result is made of the name of the service, its status, one or several
messages and details written as `key=value`. The examples below are the same result in each format.

## nagios

The default: one line, with the details as performance data after the `|`. Durations are in seconds and sizes in
bytes.

```{literalinclude} /_generated/examples/output-nagios.txt
:language: console
```

## nagios_strict

The same line with the details which are numbers only. Some monitoring systems refuse the other ones as performance
data, such as the label of a backup.

```{literalinclude} /_generated/examples/output-nagios_strict.txt
:language: console
```

## human

One line per message and per detail, with larger units for the durations and the sizes (the factor between size
units is 1024). The `archives` service gives [more details](archives.md#details) in this format and in the next one.

It is the format to use from a terminal, on the host itself: to understand an alert, or to see what the repository
holds without looking at the monitoring system.

```{literalinclude} /_generated/examples/output-human.txt
:language: console
```

## json

The content of the `human` format, to be read by a program:

```{literalinclude} /_generated/examples/output-json.txt
:language: console
```

## prtg

The XML read by the `EXE/Script Advanced` and `SSH Script Advanced` sensors of PRTG. The status is the value of the
`status` channel, each number is a channel, and the other details are added to the message.

```{literalinclude} /_generated/examples/output-prtg.txt
:language: console
```

## Status and exit code

| Exit code | Status | When |
|---|---|---|
| 0 | `OK` | nothing to report |
| 1 | `WARNING` | see each service |
| 2 | `CRITICAL` | see each service |
| 3 | `UNKNOWN` | the service could not be completed |
| 127 | | the options given to the plugin are wrong: a `FATAL` message and the usage are printed on the standard error |

A service is `UNKNOWN` when a pgBackRest command fails, with the error message of pgBackRest, when pgBackRest is
older than the [oldest supported version](versions.md#supported-versions-of-pgbackrest), when the
`--max-archives-check-number` limit is exceeded, or when the plugin is terminated by a signal. Here pgBackRest
refuses to be run by root:

```{literalinclude} /_generated/examples/output-unknown.txt
:language: console
```

## Debug messages

`--debug` prints what the plugin does on the standard error: the pgBackRest commands it runs, the time each step
takes, the WAL segments it ignores and the ones which are missing. The standard output only holds the result, in
the chosen format.
