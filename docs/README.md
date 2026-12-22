# Documentation site

The Markdown files of this directory are the pages of the documentation site, built with
[Sphinx](https://www.sphinx-doc.org) and published by the CI with GitHub Pages on every push to `main`.

```bash
docs/preview.py
```

builds the site in a container and serves it on <http://localhost:8099/check_pgbackrest/>, then builds it again each
time a file changes: only Python 3 and Docker are needed. `docs/preview.py --check` builds it once as the CI does,
and fails on a warning, such as a link to a page which does not exist. The image is kept as a cache: remove it with
`docker rmi cpgbr-docs`.

Without Docker, on Debian and Ubuntu:

```bash
sudo apt install python3-sphinx python3-myst-parser furo libpod-markdown-perl libjson-perl
sphinx-build -W --keep-going -b html docs docs/_build
```

Some pages are not written here:

* the examples are the output of the plugin, run on each build against the repositories described in `examples.py`
  and played by the fake `pgbackrest` command of the unit tests. The build fails when an example does not end with
  the status it is expected to. `docs/examples.py` prints them all. Their dates follow the day of the build: it is
  always the first Thursday of the current month in the examples, so they change once a month;
* the command reference is the documentation inside `check_pgbackrest`, converted on each build;
* the installation page and the changelog are `INSTALL.md` and `CHANGELOG.md`;
* the coverage table and the line by line report are the ones written by `tests/run.py unit --coverage`, when it was
  run before the build.

```
docs/
  conf.py                configuration of Sphinx, and the code generating the pages above
  examples.py            the examples of the pages: repositories, arguments and expected status
  preview.py             preview of the site, built with the image of Dockerfile
  index.md               home page and table of contents
  guide/                 one page per service, and the output formats
  img/                   logos and diagrams
  _static/               style added to the one of the theme
  _extra/                files copied as they are at the root of the site
```

GitHub Pages serves the site below `/check_pgbackrest/`, and the root of the domain is not part of it: a link
starting with `/` leaves the documentation. Link to a page with its relative path (`[text](guide/archives.md)`), and
to the repository with `` {repo}`text <path>` `` or `` {source}`path` ``, which follow the repository the site is
built from.
