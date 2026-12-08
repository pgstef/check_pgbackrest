"""Build of the docker image used by the hosts of a cluster."""

import os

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

    docker.docker(*args, os.path.join(TESTS_DIR, "docker"))

    return config.image
