#!/bin/sh
# Packages needed to build a component from sources on RHEL-compatible distributions: postgres, pgtde or pgbackrest.
set -eu

COMPONENT="$1"

if [ "$PG_FLAVOR" = "percona" ]; then
    PG_DEVEL="percona-postgresql$PG_VERSION-devel"
else
    PG_DEVEL="postgresql$PG_VERSION-devel"
fi

case "$COMPONENT" in
    postgres)
        PACKAGES="gcc make bison flex perl pkgconf-pkg-config readline-devel zlib-devel openssl-devel libicu-devel
            lz4-devel libzstd-devel libxml2-devel"
        ;;

    pgtde)
        PACKAGES="meson ninja-build cmake gcc gcc-c++ pkgconf-pkg-config libcurl-devel openssl-devel lz4-devel
            libzstd-devel zlib-devel"

        # Headers and pg_config of the packaged PostgreSQL, unless PostgreSQL was built from sources
        [ -x /opt/postgres/bin/pg_config ] || PACKAGES="$PACKAGES $PG_DEVEL"
        ;;

    pgbackrest)
        # libpq.pc of the PostgreSQL packages requires libcurl
        PACKAGES="meson gcc python3-pyyaml $PG_DEVEL openssl-devel libxml2-devel lz4-devel libzstd-devel bzip2-devel
            zlib-devel libyaml-devel libssh2-devel libcurl-devel"
        ;;

    *)
        echo "unknown component '$COMPONENT'" >&2
        exit 1
        ;;
esac

# shellcheck disable=SC2086
dnf install -y $PACKAGES
dnf clean all
