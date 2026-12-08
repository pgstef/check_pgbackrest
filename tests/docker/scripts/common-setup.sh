#!/bin/sh
# Setup shared by all distributions: users and directories used by the test harness.
set -eu

# Dedicated user owning the repository on the repository host
id pgbackrest >/dev/null 2>&1 || useradd --system --create-home --shell /bin/bash pgbackrest

mkdir -p /etc/pgbackrest/certs /var/log/pgbackrest /var/lib/pgbackrest /var/spool/pgbackrest

# There is no systemd in the containers, so the directories it would normally create must exist already
mkdir -p /var/lib/pgdata /run/postgresql /var/log/postgresql /opt/check_pgbackrest
chown postgres: /var/lib/pgdata /run/postgresql /var/log/postgresql
chmod 700 /var/lib/pgdata

# Same path for the packaged check_pgbackrest on every distribution
[ -e /usr/bin/check_pgbackrest ] || [ ! -e /usr/lib64/nagios/plugins/check_pgbackrest ] ||
    ln -s /usr/lib64/nagios/plugins/check_pgbackrest /usr/bin/check_pgbackrest

# Packaged configuration files would shadow /etc/pgbackrest/pgbackrest.conf written by the harness
rm -f /etc/pgbackrest.conf

# Sanity checks: fail the image build early if something is missing
/opt/pgbin/postgres --version
pgbackrest version
perl -MJSON -e 'print "Perl $^V, JSON $JSON::VERSION\n"'
