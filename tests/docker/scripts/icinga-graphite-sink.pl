#!/usr/bin/perl
# Stands in for a Graphite server in the Icinga 2 container of the test clusters (--icinga2): listens where the
# GraphiteWriter of Icinga 2 sends its metrics and appends them, as received, to the file given as argument.
#
# The metrics are not used for anything: the point is to have Icinga 2 parse the performance data of
# check_pgbackrest, which it only does when a metric writer is enabled.
use strict;
use warnings;
use IO::Handle;
use IO::Socket::INET;

my $file = shift or die "usage: $0 FILE\n";
my $server = IO::Socket::INET->new(LocalAddr => '127.0.0.1', LocalPort => 2003, Listen => 5, ReuseAddr => 1)
    or die "cannot listen: $!\n";

open(my $output, '>>', $file) or die "cannot open $file: $!\n";
$output->autoflush(1);

# Icinga 2 keeps a single connection open, and opens a new one when it is lost
while (my $client = $server->accept) {
    print $output "# connected\n";

    while (my $line = <$client>) {
        print $output $line;
    }
}
