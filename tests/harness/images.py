"""Build of the docker image used by the hosts of a cluster."""

import os
import time

from . import docker
from .config import TESTS_DIR


def build(config):
    """Build the image described by the cluster configuration and return its tag.

    Docker's build cache makes this fast when nothing changed. The build is always attempted, so that new commits of a
    branch, or local changes, are picked up when a component is built from sources.
    """
    built = ", ".join(f"{name} from {source}" for name, source in config.sources.items() if source != "package")
    docker.log(f"build image {config.image}" + (f" ({built})" if built else ""))

    args = [
        "build",
        "--tag", config.image,
        "--build-arg", f"BASE_IMAGE={config.base_image}",
        "--build-arg", f"FAMILY={config.family}",
        "--build-arg", f"FLAVOR={config.flavor}",
        "--build-arg", f"PG_VERSION={config.pg_version}",
    ]  # fmt: skip

    for name, source in config.sources.items():
        if source == "package":
            continue

        if config.source_type(source) == "path":
            source = os.path.abspath(source)

        # The Dockerfile copies the sources from a named build context, which can be a directory or a git URL
        args += ["--build-arg", f"{name.upper()}_SOURCE=source", "--build-context", f"{name}-src={source}"]

    # In the CI, the output of the build goes to the log of the job, folded in a group. Each line has its time there:
    # this is what tells which step, or which download, made a build slow. Elsewhere it is only shown when the build
    # fails.
    in_ci = os.environ.get("GITHUB_ACTIONS") == "true"
    start = time.monotonic()

    if in_ci:
        print("::group::docker build output", flush=True)

    try:
        docker.docker(*args, os.path.join(TESTS_DIR, "docker"), capture=not in_ci)
    finally:
        if in_ci:
            print("::endgroup::", flush=True)

    docker.log(f"image built in {round(time.monotonic() - start)}s")

    return config.image
