---
myst:
  html_meta:
    description: check_pgbackrest is a monitoring plugin for pgBackRest backups and archives, which follows the
      conventions of the Nagios plugins. It monitors the backups retention and the consistency of the archived WAL
      segments.
---

# check_pgbackrest

check_pgbackrest is a monitoring plugin for [pgBackRest](https://pgbackrest.org) backups and archives. It follows the
conventions of the Nagios plugins, so that it can be used with Nagios and the systems able to run its plugins. Its
results can also be given as JSON or in a human-readable form.

It allows to monitor the backups retention and the consistency of the archived WAL segments.

It is a single Perl script, which gets its information from pgBackRest commands. pgBackRest 2.55.0 and above is
supported.

| Service | What it checks |
|---|---|
| [`retention`](guide/retention.md) | the number and the age of the backups |
| [`archives`](guide/archives.md) | the archived WAL segments needed by the backups, and the age of the latest one |
| [`pgbackrest_version`](guide/versions.md) | the version of pgBackRest |
| [`check_pgb_version`](guide/versions.md) | the version of check_pgbackrest itself |

```{literalinclude} /_generated/examples/retention-progress.txt
:language: console
```

```{literalinclude} /_generated/examples/archives.txt
:language: console
```

Where to go from here:

* [Installation](installation.md), and the user to run the plugin as;
* each service with its options and examples, starting with [retention](guide/retention.md);
* [Best practices](best-practices.md): which checks to schedule, and with which thresholds;
* [Frequently asked questions](faq.md), when a result is not the expected one;
* the [command reference](reference.md), which is the documentation printed by `check_pgbackrest --help`.

The examples of these pages are not written by hand: each time the documentation is built, the plugin is run against
simulated repositories and its output is copied here.

This is an open project, licensed under the PostgreSQL license. Any contribution to improve it is welcome: the
sources, the {repo}`releases <releases>` and the {repo}`issues <issues>` are on GitHub.

```{toctree}
:hidden:
:caption: Using the plugin

installation
guide/retention
guide/archives
guide/versions
guide/output
best-practices
faq
```

```{toctree}
:hidden:
:caption: Reference

reference
changelog
```

```{toctree}
:hidden:
:caption: Project

design
tests
```
