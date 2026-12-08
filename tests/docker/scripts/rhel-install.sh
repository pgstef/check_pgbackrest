#!/bin/sh
# Install PostgreSQL, pgBackRest and check_pgbackrest on RHEL-compatible distributions.
set -eu

FLAVOR="$1"
PG_VERSION="$2"

EL_VERSION="$(rpm -E '%{rhel}')"
ARCH="$(uname -m)"

dnf install -y dnf-plugins-core epel-release
dnf config-manager --set-enabled crb
dnf install -y --allowerasing openssl procps-ng less glibc-langpack-en curl

# The distribution PostgreSQL module (EL 9) would hide the packages of the other repositories
dnf -qy module disable postgresql 2>/dev/null || true

case "$FLAVOR" in
    pgdg)
        dnf install -y \
            "https://download.postgresql.org/pub/repos/yum/reporpms/EL-$EL_VERSION-$ARCH/pgdg-redhat-repo-latest.noarch.rpm"
        dnf install -y "postgresql$PG_VERSION-server" "postgresql$PG_VERSION-contrib" pgbackrest nagios-plugins-pgbackrest
        ;;

    percona)
        dnf install -y https://repo.percona.com/yum/percona-release-latest.noarch.rpm
        percona-release setup "ppg-$PG_VERSION"
        dnf install -y "percona-postgresql$PG_VERSION-server" "percona-postgresql$PG_VERSION-contrib" \
            "percona-pg_tde$PG_VERSION" percona-pgbackrest

        # check_pgbackrest is not installed from packages with this flavor, only the modules it loads
        dnf install -y perl-interpreter perl-JSON perl-Getopt-Long perl-Pod-Usage perl-Scalar-List-Utils
        ;;

    *)
        echo "unknown flavor '$FLAVOR'" >&2
        exit 1
        ;;
esac

ln -s "/usr/pgsql-$PG_VERSION/bin" /opt/pgbin

dnf clean all
