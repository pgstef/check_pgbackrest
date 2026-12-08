#!/bin/sh
# Build pg_tde from the sources in /usr/local/src/pg_tde and install it in the PostgreSQL pointed to by /opt/pgbin,
# over the packaged pg_tde if there is one.
set -eu

# The KMIP client library is a git submodule
if [ ! -f /usr/local/src/pg_tde/subprojects/libkmip/CMakeLists.txt ]; then
    echo "subprojects/libkmip is missing: run 'git submodule update --init' in the pg_tde source directory" >&2
    exit 1
fi

meson setup --buildtype=debugoptimized -Dpg_config=/opt/pgbin/pg_config /tmp/pgtde-build /usr/local/src/pg_tde
meson install -C /tmp/pgtde-build
rm -rf /tmp/pgtde-build

ls -l "$(/opt/pgbin/pg_config --pkglibdir)/pg_tde.so" /opt/pgbin/pg_tde_archive_decrypt /opt/pgbin/pg_tde_restore_encrypt
