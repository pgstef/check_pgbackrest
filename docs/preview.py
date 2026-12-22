#!/usr/bin/env python3
"""Preview of the documentation site, built in docker: only Python 3 and docker are required.

    docs/preview.py              build the site, serve it and build it again each time a file changes
    docs/preview.py --check      build the site once as the CI does, and fail on a warning

The site is served on http://localhost:8099/check_pgbackrest/, below the path it has once published.
"""

import argparse
import functools
import http.server
import os
import subprocess
import sys
import tempfile
import threading
import time

DOCS_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(DOCS_DIR)
BUILD_DIR = os.path.join(DOCS_DIR, "_build")

IMAGE = "cpgbr-docs"
# Where the project is mounted in the container
MOUNT = "/source"
# Path of the site once published, which GitHub Pages names after the repository: the root is not part of it
PREFIX = "/check_pgbackrest"

# What the site is made of, beside the files of docs/: see conf.py
SOURCES = [
    "check_pgbackrest",
    "INSTALL.md",
    "CHANGELOG.md",
    os.path.join("tests", ".coverage", "summary.txt"),
    os.path.join("tests", "unit", "scenario.py"),
]
# Directories of docs/ written by a build
BUILT = ["_build", "_generated"]


def start_container(options):
    """Build the image, then run this script again in a container, as the current user."""
    with open(os.path.join(DOCS_DIR, "Dockerfile")) as dockerfile:
        subprocess.run(["docker", "build", "--tag", IMAGE, "-"], stdin=dockerfile, check=True)

    command = ["docker", "run", "--rm", "--init", "--volume", f"{PROJECT_DIR}:{MOUNT}"]
    # The files written in docs/ belong to the user, who has no home directory in the container
    command += ["--user", f"{os.getuid()}:{os.getgid()}", "--env", "HOME=/tmp"]

    if sys.stdin.isatty():
        command += ["--interactive", "--tty"]

    arguments = ["--inside", "--port", str(options.port)]

    if options.check:
        arguments.append("--check")
    else:
        command += ["--publish", f"127.0.0.1:{options.port}:{options.port}"]

    command += [IMAGE, "python3", f"{MOUNT}/docs/preview.py", *arguments]

    # The docker command takes the place of this script: it gets Ctrl-C and the signals, and stops the container
    sys.stdout.flush()
    os.execvp("docker", command)


def build(target, *options):
    """Run Sphinx, which only prints warnings and errors. Returns True when the site was built without any."""
    command = ["sphinx-build", "-q", "-W", "--keep-going", *options, "-b", "html", DOCS_DIR, target]
    success = subprocess.run(command).returncode == 0

    if not success:
        print("error: the warnings and errors above have to be fixed, the CI fails on them", flush=True)

    return success


def snapshot():
    """Modification time and size of each file the site is built from."""
    paths = [os.path.join(PROJECT_DIR, source) for source in SOURCES]

    for directory, subdirectories, files in os.walk(DOCS_DIR):
        if directory == DOCS_DIR:
            subdirectories[:] = [name for name in subdirectories if name not in BUILT]

        paths += [os.path.join(directory, file) for file in files]

    state = {}

    for path in paths:
        try:
            stat = os.stat(path)
            state[path] = (stat.st_mtime_ns, stat.st_size)
        except FileNotFoundError:
            # A file an editor is replacing, or a coverage which was not measured
            pass

    return state


class Handler(http.server.SimpleHTTPRequestHandler):
    """Serve the site as GitHub Pages does: below a path, and with its own page for a missing address."""

    def translate_path(self, path):
        return super().translate_path(path[len(PREFIX) :])

    def serve(self, method):
        if self.path in ("/", PREFIX):
            self.send_response(302)
            self.send_header("Location", PREFIX + "/")
            self.end_headers()
        elif not self.path.startswith(PREFIX + "/"):
            # A link starting with "/" instead of a relative one: once published, it leaves the documentation
            self.send_error(404, "Outside of the site", f"The site is below {PREFIX}/")
        else:
            method()

    def do_GET(self):
        self.serve(super().do_GET)

    def do_HEAD(self):
        self.serve(super().do_HEAD)

    def send_error(self, code, message=None, explain=None):
        try:
            if code != 404 or not self.path.startswith(PREFIX + "/"):
                raise FileNotFoundError

            with open(os.path.join(self.directory, "404.html"), "rb") as file:
                page = file.read()
        except FileNotFoundError:
            return super().send_error(code, message, explain)

        self.send_response(404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()

        if self.command != "HEAD":
            self.wfile.write(page)

    def end_headers(self):
        # The browser must not keep a page which is built again
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_request(self, code="-", size="-"):
        # Only the requests which failed: the addresses to fix
        if str(code).startswith(("4", "5")):
            super().log_request(code, size)


def check():
    """A build from scratch failing on a warning, as the docs job of the CI."""
    with tempfile.TemporaryDirectory() as target:
        if build(target):
            print("The site builds without warning.")
            return 0

    return 1


def preview(port):
    """Build the site in docs/_build, serve it, and build it again when one of its files changes."""
    state = snapshot()
    # -E: nothing is kept from a build made outside of the container
    build(BUILD_DIR, "-E")

    handler = functools.partial(Handler, directory=BUILD_DIR)
    server = http.server.ThreadingHTTPServer(("0.0.0.0", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"Open http://localhost:{port}{PREFIX}/ (Ctrl-C to stop)", flush=True)

    try:
        while True:
            time.sleep(0.5)
            current = snapshot()

            if current == state:
                continue

            # Several files saved together make one build: wait until nothing changes anymore
            time.sleep(0.3)

            if snapshot() != current:
                continue

            state = current

            if build(BUILD_DIR):
                print("Site built again: refresh the page.", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()

    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="build once as the CI does, and fail on a warning")
    parser.add_argument("--port", type=int, default=8099, help="port of the preview on this machine (default: 8099)")
    # Given by this script to itself, once in the container
    parser.add_argument("--inside", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args()

    if not options.inside:
        return start_container(options)

    if options.check:
        return check()

    return preview(options.port)


if __name__ == "__main__":
    sys.exit(main())
