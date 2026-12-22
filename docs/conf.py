"""Configuration of the documentation site, built with Sphinx from the Markdown files of this directory.

    docs/preview.py                                           in a container
    sphinx-build -W --keep-going -b html docs docs/_build     with Sphinx installed

The site is published by the CI with GitHub Pages (see README.md).
"""

import glob
import os
import re
import shutil
import subprocess
import sys

from sphinx.errors import ConfigError

DOCS_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(DOCS_DIR)
PLUGIN = os.path.join(PROJECT_DIR, "check_pgbackrest")

# Pages written by this file on each build, and included by the pages of the site
GENERATED_DIR = os.path.join(DOCS_DIR, "_generated")
# Report written by `tests/run.py unit --coverage`
COVERAGE_DIR = os.path.join(PROJECT_DIR, "tests", ".coverage")
# Directory of the report in the site
COVERAGE_URL = "coverage-report"
# Where the links to the sources go: the repository the site is built from when the CI builds it
REPOSITORY = "https://github.com/" + os.environ.get("GITHUB_REPOSITORY", "pgstef/check_pgbackrest")


def plugin_version():
    with open(PLUGIN) as file:
        return re.search(r"^our \$VERSION = '(.+)';$", file.read(), re.MULTILINE).group(1)


def generate_reference():
    """The documentation inside the plugin, which is also what --help prints, as a Markdown file."""
    try:
        pod = subprocess.run(["pod2markdown", PLUGIN], check=True, capture_output=True, text=True)
    except FileNotFoundError:
        raise ConfigError("pod2markdown is required: install libpod-markdown-perl (or perl-Pod-Markdown)") from None

    with open(os.path.join(GENERATED_DIR, "reference.md"), "w") as file:
        file.write(pod.stdout)


def generate_coverage():
    """The coverage table of the unit tests with a link to the line by line report, when they were measured."""
    summary = os.path.join(COVERAGE_DIR, "summary.txt")

    if os.path.exists(summary):
        with open(summary) as file:
            table = file.read()

        # A link written in HTML: the report is copied once the site is built, Sphinx does not know its pages
        text = f'```text\n{table}```\n\n<a href="{COVERAGE_URL}/coverage.html">Line by line report</a>\n'
    else:
        text = "The coverage was not measured for this build: run `tests/run.py unit --coverage` before building.\n"

    with open(os.path.join(GENERATED_DIR, "coverage.md"), "w") as file:
        file.write(text)


def copy_coverage_report(app, exception):
    """Copy the pages of the coverage report in the site, leaving the Devel::Cover database out."""
    if exception is not None or app.builder.format != "html":
        return

    files = [file for extension in ("html", "css", "js") for file in glob.glob(f"{COVERAGE_DIR}/*.{extension}")]

    if files:
        target = os.path.join(app.outdir, COVERAGE_URL)
        os.makedirs(target, exist_ok=True)

        for file in files:
            shutil.copy(file, target)


def setup(app):
    app.connect("build-finished", copy_coverage_report)


def generate_examples():
    """The examples of the pages: the output of the plugin, run against the repositories of examples.py.

    Return the dates of the examples, for the pages which give them.
    """
    # Without the files Python keeps next to the modules it loads, here and in the tests
    sys.dont_write_bytecode = True
    sys.path.insert(0, DOCS_DIR)

    import examples

    try:
        examples.generate(os.path.join(GENERATED_DIR, "examples"))
    except RuntimeError as error:
        raise ConfigError(str(error)) from None

    return examples.dates()


os.makedirs(GENERATED_DIR, exist_ok=True)
generate_reference()
generate_coverage()
example_dates = generate_examples()

project = "check_pgbackrest"
author = "Stefan Fercot"
copyright = "2018-2020, Dalibo / 2020-2026, Stefan Fercot"
release = version = plugin_version()

extensions = ["myst_parser", "sphinx.ext.extlinks"]
# {repo}`text <path>` links to a page of the repository, {source}`path` to one of its files
extlinks = {"repo": (REPOSITORY + "/%s", None), "source": (REPOSITORY + "/blob/main/%s", "%s")}
# README.md tells how to build the site: it is not one of its pages
exclude_patterns = ["_build", "_generated", "_extra", "README.md"]

# Anchors on the titles, to link to a section of a page
myst_heading_anchors = 3
# {{ examples_today }} and {{ examples_first_backup }} in a page are the dates of the examples (see examples.py)
myst_enable_extensions = ["substitution"]
myst_substitutions = example_dates
# Options and quoted commands are kept as written: "--service" must not become a dash followed by "service"
smartquotes = False

html_theme = "furo"
html_title = f"check_pgbackrest {release}"
html_static_path = ["img", "_static"]
html_css_files = ["custom.css"]
html_favicon = "img/logo.png"
# The logo without background, for the light and the dark modes: the "white" files have a white background
html_logo = "img/logo-horizontal.png"
# Files copied as they are at the root of the site
html_extra_path = ["_extra"]
html_theme_options = {
    # The name is part of the logo
    "sidebar_hide_name": True,
    # Link of each page to its source
    "source_repository": REPOSITORY + "/",
    "source_branch": "main",
    "source_directory": "docs/",
    # The green of the logo, darker on a light background to keep the links readable
    "light_css_variables": {"color-brand-primary": "#2f7d52", "color-brand-content": "#2f7d52"},
    "dark_css_variables": {"color-brand-primary": "#5fb486", "color-brand-content": "#5fb486"},
}
