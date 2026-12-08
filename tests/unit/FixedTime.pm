# Loaded before check_pgbackrest by the unit tests (perl -MFixedTime): makes time() return the value of the
# CPGBR_FIXED_TIME environment variable, so that the ages printed by the plugin are the same on every run.
package FixedTime;

use strict;
use warnings;

if (defined $ENV{CPGBR_FIXED_TIME}) {
    my $now = int($ENV{CPGBR_FIXED_TIME});

    # Replaces the builtin for the code compiled after this module, which is all of check_pgbackrest
    *CORE::GLOBAL::time = sub () { $now };
}

1;
