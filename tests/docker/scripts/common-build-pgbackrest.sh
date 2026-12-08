#!/bin/sh
# Build pgBackRest from the sources in /usr/local/src/pgbackrest and replace the packaged binary.
set -eu

# libpq.pc is not in the default pkg-config path with the RHEL packages
export PKG_CONFIG_PATH="/usr/pgsql-$PG_VERSION/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"

meson setup /tmp/pgbackrest-build /usr/local/src/pgbackrest
ninja -C /tmp/pgbackrest-build
install -m 755 /tmp/pgbackrest-build/src/pgbackrest /usr/bin/pgbackrest
rm -rf /tmp/pgbackrest-build

pgbackrest version
