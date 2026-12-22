# Version services

Two services compare a version with the one expected, given with `--target-version`. They need no stanza.

## pgBackRest

`pgbackrest_version` is `CRITICAL` when the `pgbackrest` command of the host is not the version expected, written
with its three numbers:

```{literalinclude} /_generated/examples/version-pgbackrest.txt
:language: console
```

```{literalinclude} /_generated/examples/version-pgbackrest-other.txt
:language: console
```

## check_pgbackrest

`check_pgb_version` does the same for the plugin itself:

```{literalinclude} /_generated/examples/version-plugin.txt
:language: console
```

## Supported versions of pgBackRest

Each version of check_pgbackrest works with pgBackRest from a version on:

| check_pgbackrest | pgBackRest |
|---|---|
| 2.5 and later | 2.55.0 and above |
| 2.4 | 2.52 and above |
| 2.1 to 2.3 | 2.33 and above |
| 2.0 | 2.32 and above |

The `retention` and `archives` services end with the `UNKNOWN` status when pgBackRest is older:

```{literalinclude} /_generated/examples/version-unsupported.txt
:language: console
```
