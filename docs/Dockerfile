# Image used by docs/preview.py to build the documentation site: the packages of the docs job of the CI, on the
# distribution of its runner
FROM ubuntu:24.04

RUN apt-get update && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        python3-sphinx python3-myst-parser furo libpod-markdown-perl libjson-perl && \
    rm -rf /var/lib/apt/lists/*
