## Manual installation

check_pgbackrest is a single Perl script: copy it on a host where pgBackRest
(2.55.0 and above) is configured for the stanza to monitor, and make it
executable.

To handle the json output format of the pgBackRest info command, you need to
install the following module:

- on RedHat-like: `perl-JSON`
- on Debian-like: `libjson-perl`

It is the only module needed which does not come with Perl.

### JSON::XS

With a lot of archived WAL segments, the archives service spends most of its
time decoding the list of the files of the repository. The JSON module does it
several times faster when JSON::XS is installed too:

- on RedHat-like: `perl-JSON-XS` (CRB repository, PowerTools on EL 8)
- on Debian-like: `libjson-xs-perl`, which is installed together with
`libjson-perl` unless the recommended packages are left out

It is optional: the results of the plugin are the same without it. This also
applies to the PGDG packages below, which do not require it.

-----

## Monitoring user

The pgBackRest commands have to be run by the user running pgBackRest: usually
`postgres` on a database host and `pgbackrest` on a repository host. When the
plugin is executed by another user, like the one of the monitoring system, use
its `--prefix` option to run them through `sudo`:

```
check_pgbackrest --stanza=my_stanza --service=retention --prefix="sudo -u postgres"
```

That user only needs to be allowed to run pgBackRest. For a monitoring user
called `nagios`, create `/etc/sudoers.d/check_pgbackrest` with `visudo -f`:

```
nagios ALL=(postgres) NOPASSWD: /usr/bin/pgbackrest
```

- The path is the one given by `command -v pgbackrest`. When the `--command`
option of the plugin is used, give it the same path.
- Replace `postgres` by `pgbackrest` on a repository host.
- With this rule, `sudo -iu postgres` asks for a password: `-i` starts a shell,
which the rule does not allow. Use `sudo -u postgres`.
- The rule allows every pgBackRest command to be run as `postgres`, not only
the ones the plugin needs (`info`, `repo-ls`, `repo-get` and `version`). Do not
use `NOPASSWD: ALL`, which would allow any command.

-----

## PGDG packages

### RPM

To install check_pgbackrest using the
[PGDG yum repository](https://yum.postgresql.org):

```
dnf install -y epel-release
dnf install -y nagios-plugins-pgbackrest
```

The rpm requires the `nagios-plugins` package, which comes from EPEL: that's
why the epel-release package is needed too. The script is installed with the
other Nagios plugins, in `/usr/lib64/nagios/plugins/check_pgbackrest`.

### DEB

To install check_pgbackrest using the
[PGDG apt repository](https://apt.postgresql.org):

```
apt-get -y install check-pgbackrest
```

The script is installed in `/usr/bin/check_pgbackrest`.
