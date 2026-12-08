#!/bin/sh
# What a monitoring system needs to run check_pgbackrest on a host: a dedicated user, allowed to run pgBackRest as the
# user owning it through sudo (check_pgbackrest --prefix), and an SSH server to log in. The SSH server is only started
# on clusters deployed with --icinga2.
set -eu

if command -v apt-get >/dev/null 2>&1; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    apt-get install -y --no-install-recommends openssh-server sudo
    apt-get clean
    rm -rf /var/lib/apt/lists/*
else
    dnf install -y openssh-server openssh-clients sudo
    dnf clean all
fi

useradd --create-home --shell /bin/bash monitoring
# No password, but not locked either: sshd refuses the keys of a locked account
usermod --password '*' monitoring

# The rule of INSTALL.md: pgBackRest and nothing else
echo 'monitoring ALL=(postgres,pgbackrest) NOPASSWD: /usr/bin/pgbackrest' > /etc/sudoers.d/monitoring
chmod 0440 /etc/sudoers.d/monitoring

# Host keys and runtime directory, which the systemd unit would normally take care of
ssh-keygen -A
mkdir -p /run/sshd
