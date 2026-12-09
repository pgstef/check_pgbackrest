#!/usr/bin/env python3
"""Entry point of the check_pgbackrest test suite.

    tests/run.py unit                 fast tests using a fake pgbackrest command, no docker needed
    tests/run.py up [options]         deploy a cluster (primary, standby, optional repository host) in docker
    tests/run.py test                 run the end-to-end tests against a deployed cluster
    tests/run.py down                 remove a cluster
    tests/run.py all [options]        up + test + down, as done by the CI
    tests/run.py shell HOST           open a shell on a host of a deployed cluster (pg1, pg2, repo)

Run `tests/run.py COMMAND --help` for the options of a command. Only Python 3 and docker are required.
"""

import argparse
import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from harness import docker  # noqa: E402
from harness.cluster import Cluster  # noqa: E402
from harness.config import (  # noqa: E402
    DISTROS,
    FLAVORS,
    PLUGIN_SOURCES,
    REPO_TYPES,
    TDE_WAL_MODES,
    TESTS_DIR,
    ClusterConfig,
)


def add_name_option(parser):
    parser.add_argument("--name", default="default", help="cluster name, to deploy several clusters side by side")


def add_cluster_options(parser):
    """Options describing what to deploy. Defaults come from ClusterConfig."""
    defaults = ClusterConfig()

    add_name_option(parser)
    parser.add_argument("--distro", default=defaults.distro, choices=DISTROS, help="distribution of the hosts")
    parser.add_argument("--pg", default=defaults.pg_version, metavar="VERSION", help="PostgreSQL major version")
    parser.add_argument("--flavor", default=defaults.flavor, choices=FLAVORS, help="PostgreSQL packages to install")
    parser.add_argument("--tde", action="store_true", help="encrypt tables with pg_tde (percona flavor)")
    parser.add_argument(
        "--tde-wal",
        nargs="?",
        choices=TDE_WAL_MODES,
        const="wrapper",
        default="",
        metavar="MODE",
        help="also encrypt WAL with pg_tde (implies --tde). MODE is how it is archived: 'wrapper' (default) through"
        " pg_tde_archive_decrypt and pg_tde_restore_encrypt, 'direct' by pgBackRest alone, still encrypted, which"
        " needs PostgreSQL and pg_tde branches not released yet (--postgres, --pg-tde)",
    )
    parser.add_argument("--repo-host", action="store_true", help="add a dedicated repository host, reached over TLS")
    parser.add_argument(
        "--backup-standby",
        action="store_true",
        help="copy the data files from the standby when taking a backup (needs --repo-host)",
    )
    parser.add_argument(
        "--icinga2",
        action="store_true",
        help="add an Icinga 2 host running check_pgbackrest on every host over SSH",
    )
    parser.add_argument(
        "--repos",
        default=",".join(defaults.repos),
        metavar="TYPES",
        help=f"comma-separated repository types ({', '.join(REPO_TYPES)}), one per repository: 'posix,s3' creates"
        " repo1 as posix and repo2 in S3",
    )
    parser.add_argument(
        "--pgbackrest",
        default=defaults.pgbackrest,
        metavar="SOURCE",
        help="'package' (default), a local source directory, or a git URL optionally followed by #branch, for"
        " example https://github.com/pgbackrest/pgbackrest.git#integration",
    )
    parser.add_argument(
        "--postgres",
        default=defaults.postgres,
        metavar="SOURCE",
        help="'package' (default), or a source directory or git URL[#branch] of PostgreSQL to build, for example"
        " https://github.com/percona/postgres.git#PSP_REL_18_STABLE",
    )
    parser.add_argument(
        "--pg-tde",
        default=defaults.pg_tde,
        metavar="SOURCE",
        help="'package' (default), or a source directory or git URL[#branch] of pg_tde to build (percona flavor)",
    )
    parser.add_argument(
        "--plugin",
        default=defaults.plugin,
        choices=PLUGIN_SOURCES,
        help="'dev' tests check_pgbackrest from this working tree, 'package' the one installed from PGDG",
    )


def add_activity_options(parser):
    parser.add_argument(
        "--activity-time",
        type=int,
        default=5,
        metavar="SECONDS",
        help="duration of each pgbench run simulating activity (default: 5)",
    )
    parser.add_argument(
        "--activity-scale",
        type=int,
        default=10,
        metavar="SCALE",
        help="scale factor of the pgbench tables (default: 10, about 150MB)",
    )


def config_from_options(options):
    config = ClusterConfig(
        name=options.name,
        distro=options.distro,
        pg_version=options.pg,
        flavor=options.flavor,
        tde=options.tde or bool(options.tde_wal),
        tde_wal=options.tde_wal,
        repo_host=options.repo_host,
        backup_standby=options.backup_standby,
        icinga2=options.icinga2,
        repos=[repo.strip() for repo in options.repos.split(",") if repo.strip()],
        pgbackrest=options.pgbackrest,
        postgres=options.postgres,
        pg_tde=options.pg_tde,
        plugin=options.plugin,
    )
    config.validate()
    return config


# Devel::Cover database and report written by `unit --coverage`
COVER_DB = os.path.join(TESTS_DIR, ".coverage")
# Test files run when --pattern is not given
ALL_TESTS = "test_*.py"


def run_tests(directory, pattern):
    """Run the unittest test cases found in a directory. Returns True when all passed."""
    suite = unittest.TestLoader().discover(directory, pattern=pattern, top_level_dir=TESTS_DIR)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


def command_unit(options):
    if not options.coverage:
        return run_tests(os.path.join(TESTS_DIR, "unit"), options.pattern)

    # Devel::Cover measures, and its HTML report needs the Template module, which its Debian package only recommends
    # Devel::Cover::DB comes with it, and does not start a measure which would leave a database behind
    modules = ["perl", "-MDevel::Cover::DB", "-MTemplate", "-e", "1"]

    if subprocess.run(modules, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0:
        sys.exit(
            "error: --coverage requires the Devel::Cover and Template Perl modules"
            " (libdevel-cover-perl and libtemplate-perl, or perl-Devel-Cover)"
        )

    # The test cases read this variable to run the plugin under Devel::Cover. Each run starts from an empty database
    shutil.rmtree(COVER_DB, ignore_errors=True)
    os.environ["CPGBR_COVER_DB"] = COVER_DB

    success = run_tests(os.path.join(TESTS_DIR, "unit"), options.pattern)

    # Print the coverage summary and write the line by line report in the database directory
    report = subprocess.run(["cover", "-report", "html_basic", COVER_DB], check=True, capture_output=True, text=True)
    print(report.stdout, end="")

    # The table alone, from its first line of dashes to the last one, kept next to the report: the CI shows it on the
    # page of the run
    lines = report.stdout.splitlines()
    dashes = [number for number, line in enumerate(lines) if line.startswith("---")]

    with open(os.path.join(COVER_DB, "summary.txt"), "w") as file:
        file.write("\n".join(lines[dashes[0] : dashes[-1] + 1]) + "\n")

    # Every statement, branch, condition and subroutine of the plugin is run by the whole suite: it has to stay so.
    # The last line of the summary is "Total  100.0  100.0  100.0  100.0  100.0  100.0", the fifth column being time
    if options.pattern == ALL_TESTS:
        totals = [line.split()[1:5] for line in report.stdout.splitlines() if line.startswith("Total")]

        if totals != [["100.0"] * 4]:
            print("error: the unit tests do not cover the whole plugin: see the report for what is left")
            return False

    return success


def command_up(options):
    Cluster(config_from_options(options)).up()
    return True


def command_test(options):
    cluster = Cluster(ClusterConfig.load(options.name))

    # Always test the current version of the script
    cluster.install_plugin()

    # The test cases load the cluster named by this variable
    os.environ["CPGBR_CLUSTER"] = options.name
    os.environ["CPGBR_ACTIVITY_TIME"] = str(options.activity_time)
    os.environ["CPGBR_ACTIVITY_SCALE"] = str(options.activity_scale)
    return run_tests(os.path.join(TESTS_DIR, "e2e"), options.pattern)


def command_down(options):
    try:
        config = ClusterConfig.load(options.name)
    except FileNotFoundError:
        # Clean up whatever is left of a cluster of that name
        config = ClusterConfig(name=options.name)

    Cluster(config).down()
    return True


def command_all(options):
    cluster = Cluster(config_from_options(options))
    success = False

    # Before the "try": a cluster which is already there is not the one of this run, and is left in place
    cluster.check_new()

    try:
        cluster.up()
        options.pattern = ALL_TESTS
        success = command_test(options)
        return success
    finally:
        if not success:
            # The cluster is about to be removed: show what could explain the failure
            cluster.print_logs()

        if options.keep:
            docker.log(f"cluster kept, remove it with: tests/run.py down --name {options.name}")
        else:
            cluster.down()


def command_shell(options):
    cluster = Cluster(ClusterConfig.load(options.name))
    user = options.user or cluster.user(options.host)
    os.execvp("docker", ["docker", "exec", "-it", "-u", user, cluster.container(options.host), "bash"])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-v", "--verbose", action="store_true", help="print every command run by the harness")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    unit = commands.add_parser("unit", help="run the tests using a fake pgbackrest command")
    unit.add_argument("--pattern", default=ALL_TESTS, help="only run the test files matching this pattern")
    unit.add_argument(
        "--coverage", action="store_true", help="report how much of the plugin the tests run (requires Devel::Cover)"
    )
    unit.set_defaults(function=command_unit)

    up = commands.add_parser("up", help="deploy a cluster")
    add_cluster_options(up)
    up.set_defaults(function=command_up)

    test = commands.add_parser("test", help="run the end-to-end tests against a deployed cluster")
    add_name_option(test)
    test.add_argument("--pattern", default=ALL_TESTS, help="only run the test files matching this pattern")
    add_activity_options(test)
    test.set_defaults(function=command_test)

    down = commands.add_parser("down", help="remove a cluster")
    add_name_option(down)
    down.set_defaults(function=command_down)

    everything = commands.add_parser("all", help="deploy a cluster, run the end-to-end tests and remove it")
    add_cluster_options(everything)
    everything.add_argument("--keep", action="store_true", help="do not remove the cluster at the end")
    add_activity_options(everything)
    everything.set_defaults(function=command_all)

    shell = commands.add_parser("shell", help="open a shell on a host of a deployed cluster")
    add_name_option(shell)
    shell.add_argument("host", help="pg1, pg2, repo or icinga")
    shell.add_argument("--user", help="operating system user (default: the user running pgBackRest on that host)")
    shell.set_defaults(function=command_shell)

    options = parser.parse_args()
    docker.VERBOSE = options.verbose

    try:
        success = options.function(options)
    except (ValueError, RuntimeError, FileNotFoundError, TimeoutError, docker.CommandError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(2)

    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
