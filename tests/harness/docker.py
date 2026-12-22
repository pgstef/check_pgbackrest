"""Thin wrappers around the docker command line.

Everything the harness does to containers goes through this file, so reading it is enough to know how
commands are executed.
"""

import shlex
import subprocess
import sys
from dataclasses import dataclass

# Set by run.py --verbose: print every command before running it
VERBOSE = False


class CommandError(Exception):
    """A command returned a non-zero exit code."""


@dataclass
class Result:
    """Outcome of a command."""

    rc: int
    stdout: str
    stderr: str


def log(message):
    """Print a progress message."""
    print(f"==> {message}", flush=True)


def run(argv, input=None, check=True, capture=True):
    """Run a command on the machine running the tests and capture its output.

    Without capture, the command writes to the output of the tests as it runs, and the result holds empty strings.
    """
    if VERBOSE:
        print("    $ " + " ".join(shlex.quote(arg) for arg in argv), file=sys.stderr, flush=True)

    process = subprocess.run(argv, input=input, capture_output=capture, text=True)
    result = Result(process.returncode, process.stdout or "", process.stderr or "")

    if check and result.rc != 0:
        message = f"command failed with exit code {result.rc}: {' '.join(shlex.quote(arg) for arg in argv)}"

        if capture:
            message += f"\n--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"

        raise CommandError(message)

    return result


def docker(*args, input=None, check=True, capture=True):
    """Run `docker <args>`."""
    return run(["docker", *args], input=input, check=check, capture=capture)


def execute(container, argv, user="root", input=None, check=True):
    """Run a command, given as a list of arguments, inside a container."""
    options = ["-u", user]

    if input is not None:
        options.append("-i")

    return docker("exec", *options, container, *argv, input=input, check=check)


def shell(container, command, user="root", input=None, check=True):
    """Run a shell command line inside a container."""
    return execute(container, ["bash", "-c", command], user=user, input=input, check=check)


def shell_detached(container, command, user="root"):
    """Start a long-running shell command inside a container without waiting for it."""
    return docker("exec", "-d", "-u", user, container, "bash", "-c", command)


def write_file(container, path, content, owner="root", mode="0644"):
    """Create a file inside a container."""
    quoted = shlex.quote(path)
    shell(container, f"cat > {quoted} && chown {owner}: {quoted} && chmod {mode} {quoted}", input=content)


def read_file(container, path):
    """Return the content of a file inside a container."""
    return execute(container, ["cat", path]).stdout


def exists(kind, name):
    """Tell if a docker object (container, network, volume, image) exists."""
    return docker(kind, "inspect", name, check=False).rc == 0
