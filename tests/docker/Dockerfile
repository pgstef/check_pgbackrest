# syntax=docker/dockerfile:1
#
# Image used for every host of a test cluster (PostgreSQL primary, standby and repository host).
#
# Build arguments:
#   BASE_IMAGE          distribution image, e.g. debian:13 or rockylinux/rockylinux:9
#   FAMILY              "debian" or "rhel", selects the install scripts
#   FLAVOR              "pgdg" (community packages) or "percona" (Percona Distribution, needed for pg_tde)
#   PG_VERSION          PostgreSQL major version
#   POSTGRES_SOURCE     "package" keeps the packaged PostgreSQL, "source" builds the tree passed with
#                       `docker build --build-context postgres-src=<path or git url>` and installs it in /opt/postgres
#   PGTDE_SOURCE        same for pg_tde, with the build context pgtde-src
#   PGBACKREST_SOURCE   same for pgBackRest, with the build context pgbackrest-src
#
# The packages are always installed first: they provide the users, the directories and the dependencies. What is built
# from sources then takes over, in this order: PostgreSQL, pg_tde (built against that PostgreSQL), pgBackRest.
#
# Images are built by tests/run.py, there is normally no need to call docker build directly.

ARG BASE_IMAGE=debian:13
ARG POSTGRES_SOURCE=package
ARG PGTDE_SOURCE=package
ARG PGBACKREST_SOURCE=package

# ----------------------------------------------------------------------------------------------------------------------
# Packaged PostgreSQL, pgBackRest and check_pgbackrest
# ----------------------------------------------------------------------------------------------------------------------
FROM ${BASE_IMAGE} AS base

ARG FAMILY
ARG FLAVOR=pgdg
ARG PG_VERSION

COPY scripts/${FAMILY}-install.sh /usr/local/src/install.sh
RUN sh /usr/local/src/install.sh "${FLAVOR}" "${PG_VERSION}"

COPY scripts/common-setup.sh /usr/local/src/common-setup.sh
RUN sh /usr/local/src/common-setup.sh

# /opt/pgbin is a symlink to the PostgreSQL bin directory, created by the install script. PGHOST is the socket directory:
# the packages and a PostgreSQL built from sources do not have the same default.
ENV PG_VERSION=${PG_VERSION} \
    PG_FLAVOR=${FLAVOR} \
    PGDATA=/var/lib/pgdata \
    PGHOST=/run/postgresql \
    PATH=/opt/pgbin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    LANG=C.UTF-8

COPY scripts/${FAMILY}-build-deps.sh /usr/local/src/build-deps.sh

# ----------------------------------------------------------------------------------------------------------------------
# PostgreSQL: packaged, or built from the given tree and installed in /opt/postgres
# ----------------------------------------------------------------------------------------------------------------------
FROM base AS postgres-package

FROM base AS postgres-source

RUN sh /usr/local/src/build-deps.sh postgres

COPY --from=postgres-src . /usr/local/src/postgres
COPY scripts/common-build-postgres.sh /usr/local/src/build-postgres.sh
RUN sh /usr/local/src/build-postgres.sh

FROM postgres-${POSTGRES_SOURCE} AS with-postgres

# ----------------------------------------------------------------------------------------------------------------------
# pg_tde: packaged, or built from the given tree against the PostgreSQL chosen above
# ----------------------------------------------------------------------------------------------------------------------
FROM with-postgres AS pgtde-package

FROM with-postgres AS pgtde-source

RUN sh /usr/local/src/build-deps.sh pgtde

COPY --from=pgtde-src . /usr/local/src/pg_tde
COPY scripts/common-build-pgtde.sh /usr/local/src/build-pgtde.sh
RUN sh /usr/local/src/build-pgtde.sh

FROM pgtde-${PGTDE_SOURCE} AS with-pgtde

# ----------------------------------------------------------------------------------------------------------------------
# pgBackRest: packaged, or built from the given tree, replacing the packaged binary
# ----------------------------------------------------------------------------------------------------------------------
FROM with-pgtde AS pgbackrest-package

FROM with-pgtde AS pgbackrest-source

RUN sh /usr/local/src/build-deps.sh pgbackrest

COPY --from=pgbackrest-src . /usr/local/src/pgbackrest
COPY scripts/common-build-pgbackrest.sh /usr/local/src/build-pgbackrest.sh
RUN sh /usr/local/src/build-pgbackrest.sh

# ----------------------------------------------------------------------------------------------------------------------
FROM pgbackrest-${PGBACKREST_SOURCE}

# Monitoring user, sudo and SSH server. Kept last: changing it does not rebuild what is above.
COPY scripts/common-monitoring.sh /usr/local/src/monitoring.sh
RUN sh /usr/local/src/monitoring.sh

CMD ["sleep", "infinity"]
