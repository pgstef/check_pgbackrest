#!/bin/sh
# Build PostgreSQL from the sources in /usr/local/src/postgres and install it in /opt/postgres.
#
# The packaged PostgreSQL stays installed but is not used anymore: /opt/pgbin, first in the PATH, points to the new one.
set -eu

cd /usr/local/src/postgres

# A local source directory may have been built already, for another prefix
[ ! -f GNUmakefile ] || make distclean

# Debug symbols and assertions: this build is there to test development branches
./configure --prefix=/opt/postgres --enable-debug --enable-cassert --with-openssl --with-icu --with-lz4 --with-zstd \
    --with-libxml

# Everything but the documentation: server, client tools and contrib modules
make -j"$(nproc)" world-bin
make install-world-bin
make distclean

ln -sfn /opt/postgres/bin /opt/pgbin

# Tools built later against this PostgreSQL (pg_tde) must find its libpq
echo /opt/postgres/lib > /etc/ld.so.conf.d/00-cpgbr-postgres.conf
ldconfig

/opt/pgbin/postgres --version
/opt/pgbin/pg_config --configure
