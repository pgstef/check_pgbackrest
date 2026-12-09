#!/bin/sh
# Packages needed to build a component from sources on Debian and Ubuntu: postgres, pgtde or pgbackrest.
set -eu

COMPONENT="$1"

export DEBIAN_FRONTEND=noninteractive

case "$COMPONENT" in
    postgres)
        PACKAGES="gcc make bison flex perl pkg-config libreadline-dev zlib1g-dev libssl-dev libicu-dev liblz4-dev
            libzstd-dev libxml2-dev"
        ;;

    pgtde)
        PACKAGES="meson ninja-build cmake gcc g++ pkg-config libcurl4-openssl-dev libssl-dev liblz4-dev libzstd-dev
            zlib1g-dev"

        # Headers and pg_config of the packaged PostgreSQL, unless PostgreSQL was built from sources
        [ -x /opt/postgres/bin/pg_config ] || PACKAGES="$PACKAGES percona-postgresql-server-dev-$PG_VERSION"
        ;;

    pgbackrest)
        PACKAGES="meson gcc pkg-config python3-yaml libpq-dev libssl-dev libxml2-dev liblz4-dev libzstd-dev libbz2-dev
            zlib1g-dev libyaml-dev libssh2-1-dev"
        ;;

    *)
        echo "unknown component '$COMPONENT'" >&2
        exit 1
        ;;
esac

apt-get update
# shellcheck disable=SC2086
apt-get install -y --no-install-recommends $PACKAGES
apt-get clean
rm -rf /var/lib/apt/lists/*
