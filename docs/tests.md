# Tests and coverage

Two test suites are run on every change, and once a week:

* the **unit tests** run the plugin against a fake `pgbackrest` command, which answers from a scenario;
* the **end-to-end tests** run it against PostgreSQL and pgBackRest deployed in containers, on several distributions
  and repository types.

{source}`tests/README.md` tells how to run them, and {source}`tests/TESTS.md` what each test file covers.

## Coverage of the unit tests

The unit tests have to run every statement, branch, condition and subroutine of `check_pgbackrest`: the continuous
integration fails otherwise.

```{include} _generated/coverage.md
```
