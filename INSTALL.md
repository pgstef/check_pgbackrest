## Manual installation

To handle the json output format of the pgBackRest info command, you need to
install the following module:

- on RedHat-like: `perl-JSON`
- on Debian-like: `libjson-perl` 

It is the only module needed which does not come with Perl.

With a lot of archived WAL segments, the archives service spends most of its
time decoding the list of the files of the repository. The JSON module does it
several times faster when JSON::XS is installed too:

- on RedHat-like: `perl-JSON-XS` (CRB repository)
- on Debian-like: `libjson-xs-perl`

-----

## PGDG packages

### RPM

To install check_pgbackrest using the PGDG repositories:

```
yum install -y epel-release
yum install -y nagios-plugins-pgbackrest
```

The rpm will also require nagios-plugins to be installed and put the 
`check_pgbackrest` script there. 
That's why the epel-release package is needed too.

### DEB

To install check_pgbackrest using the PGDG repositories (located in `/usr/bin`):

```
apt-get -y install check-pgbackrest
```
