#!/bin/sh
# Install PostgreSQL, pgBackRest and check_pgbackrest on Debian and Ubuntu.
set -eu

FLAVOR="$1"
PG_VERSION="$2"

export DEBIAN_FRONTEND=noninteractive

apt-get update
apt-get install -y --no-install-recommends ca-certificates curl gnupg lsb-release openssl procps less

case "$FLAVOR" in
    pgdg)
        # Official helper to enable apt.postgresql.org
        apt-get install -y --no-install-recommends postgresql-common
        /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y

        # The harness runs initdb itself
        sed -i "s/^#\?create_main_cluster.*/create_main_cluster = false/" /etc/postgresql-common/createcluster.conf

        apt-get install -y --no-install-recommends "postgresql-$PG_VERSION" pgbackrest check-pgbackrest
        ;;

    percona)
        curl -fsSL -o /tmp/percona-release.deb https://repo.percona.com/apt/percona-release_latest.generic_all.deb
        apt-get install -y /tmp/percona-release.deb
        rm /tmp/percona-release.deb
        percona-release setup "ppg-$PG_VERSION"

        apt-get install -y --no-install-recommends percona-postgresql-common
        sed -i "s/^#\?create_main_cluster.*/create_main_cluster = false/" /etc/postgresql-common/createcluster.conf

        apt-get install -y --no-install-recommends "percona-postgresql-$PG_VERSION" "percona-pg-tde$PG_VERSION" \
            percona-pgbackrest

        # check_pgbackrest is not installed from packages with this flavor, only the modules it loads
        apt-get install -y --no-install-recommends perl libjson-perl
        ;;

    *)
        echo "unknown flavor '$FLAVOR'" >&2
        exit 1
        ;;
esac

ln -s "/usr/lib/postgresql/$PG_VERSION/bin" /opt/pgbin

apt-get clean
rm -rf /var/lib/apt/lists/*
