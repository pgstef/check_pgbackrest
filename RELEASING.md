# Releasing

## Checks

The `main` branch must pass the tests of [tests/README.md](tests/README.md), on
your computer and in the GitHub workflow:

```bash
perlcritic check_pgbackrest
perltidy --assert-tidy -st check_pgbackrest > /dev/null
tests/run.py unit --coverage
```

## Source code

Edit variable `$VERSION` in `check_pgbackrest`, and update the version field 
at the end of the in-line documentation in this script.

Use date format `LC_TIME=C date +"%a %b %d %Y"`.

Update the `CHANGELOG.md` file too: the title of its section, eg.
`v2.6 (under development):`, becomes the date of the release followed by the
version, eg. `2027-03-01 v2.6:`.

## Documentation

Generate updated documentation:

```bash
pod2text check_pgbackrest > README
podselect check_pgbackrest > README.pod
```

Commit these changes as "X.Y release", push them, and wait for the GitHub
workflow to pass on this commit before tagging it.

## Tagging and building tar file

```bash
TAG=REL2_6
git tag -a $TAG -m "Release $TAG"
git tag
git push --tags
git archive --prefix=check_pgbackrest-$TAG/ -o /tmp/check_pgbackrest-2.6.tar.gz $TAG
```

## Release on github

  - Go to https://github.com/pgstef/check_pgbackrest/releases
  - Draft a new release for the new tag
  - Set "check_pgbackrest $VERSION" as title, eg. "check_pgbackrest 2.6"
  - Here is the format of the release notes:
    YYYY-MM-DD - Version X.Y
    
    Changelog:
      * item 1
      * item 2
      * ...
      
  - When the changelog is long, summarize it instead (new features, changes to
    be aware of when upgrading, fixes) and link to the changelog of the tag,
    eg. https://github.com/pgstef/check_pgbackrest/blob/REL2_6/CHANGELOG.md
  - Upload the tar file
  - Save
  - Check or update https://github.com/pgstef/check_pgbackrest/releases
  - Close the milestone of the release

## Next version

Commit as "prepare X.Ydev": the next version followed by `dev` in `$VERSION`,
a new section at the top of `CHANGELOG.md`, titled
`vX.Y (under development):`, and the next version numbers in this file.

## Community

### Tell the packagers

The PGDG packages are not built from this repository. Open an issue for each
of them, with the link to the release and what changes for the packaging (the
pgBackRest version required, the Perl modules needed, the files to install):

* RPM (`nagios-plugins-pgbackrest`):
  https://github.com/pgdg-packaging/pgdg-rpms/issues
* DEB (`check-pgbackrest`):
  https://github.com/pgdg-packaging/apt.postgresql.org-issues/issues

The new packages then show up in the repositories:

* https://download.postgresql.org/pub/repos/yum/common/redhat/ (eg.
  `rhel-9-x86_64`)
* https://apt.postgresql.org/pub/repos/apt/pool/main/c/check-pgbackrest/

The two "packaged check_pgbackrest" jobs of the GitHub workflow test them.

### Submit a news on postgresql.org

* Title: "check_pgbackrest 2.6 has been released"
* Content:
  
```
_Town, Country, Month xx, 2027_

`check_pgbackrest` is a monitoring plugin for
[pgBackRest](https://pgbackrest.org) backups and archives. It follows the
conventions of the Nagios plugins, so that it can be used with Nagios and the
systems able to run its plugins. Its results can also be given as JSON or in a
human-readable form.

It allows to monitor the backups retention and the consistency of the archived 
WAL segments.

Changes in check_pgbackrest 2.6
--------------------------------------------------------------------------------

  * ...
  * ...

Links & Credits
--------------------------------------------------------------------------------
This is an open project, licensed under the PostgreSQL license. 
Any contribution to improve it is welcome.

Links:

  * Download: https://github.com/pgstef/check_pgbackrest/releases
  * Support: https://github.com/pgstef/check_pgbackrest/issues
```
  
* check "Related Open Source"
