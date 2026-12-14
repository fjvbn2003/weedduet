# Contributing to weedduet

[한국어](CONTRIBUTING.ko.md) · [Branches and releases](BRANCHING.md) · [Security](SECURITY.md)

A useful first contribution can be a failing test, clearer example,
translation or a brief account of a restore drill. Add a path encoding case or a repair preview that must leave both filers unchanged.

## Start with a small reproduction

1. Check the [issues](https://github.com/fjvbn2003/weedduet/issues) for related work.
   Include the command, versions, expected behavior and the smallest
   synthetic fixture that demonstrates the problem.
2. Fork the project and create a short-lived branch from current `main`.
3. Run the offline checks below, add a failing regression and run them again
   after the fix. Exercise the changed behavior on a disposable host.
4. Open a focused pull request against `main`. Describe the risk to existing
   data, test output, compatibility and how an operator can roll back.
   Drafts are welcome for early feedback.

### Offline

```sh
make lint unit
```

### Small live test

Use a clean test account and a separate host. Integration scripts can
create and remove containers, networks, volumes or local fixtures with
reserved names. Keep production credentials and data off this host.

```sh
test/scenarios.sh t01
```

## Safety and review

Keep exactly two service endpoints. A third host may observe a test.
A failed probe must never promote, replace, redirect or delete a writer.
Show both refused and successful operations when changing recovery behavior.
Cover a retry after interruption and preserve both originals on uncertainty.
Redact identifiers, secrets, local paths and private network details from
public output. Use [private reporting](SECURITY.md) for vulnerabilities.

## Project-specific notes

Bug reports with a reproducing scenario are the most useful contribution.

- The CLI is one Python file, standard library only (Python 3.6+). Keep it
  that way: the target is a server where nothing can be installed.
- Every behaviour claimed in the README has a check in `test/scenarios.sh`.
  A change in behaviour comes with a change to a scenario.
- Run the scenarios before sending a pull request:

  ```sh
  make lint                                      # syntax; shellcheck if it is installed
  make unit                 # offline checks and guard regressions, no containers
  test/scenarios.sh                              # all scenarios; Podman, or Docker where there is no Podman
  WEEDDUET_RUNTIME=docker test/scenarios.sh t01  # Docker, one scenario
  ```

  They start two SeaweedFS nodes (four containers) on the local machine. The
  image must already be there (`podman pull docker.io/chrislusf/seaweedfs:3.85`);
  a full run took about six minutes on the two test hosts (336 to 380 s).
- A run prints the versions it tested (tool, runtime, host, image id and
  digest, SeaweedFS) at the top. If you add a row to "Tested with" in the
  README, add the log to `test/results/` and remove host names, user names
  and addresses from it first.
- Changes go into `CHANGELOG.md` under "Unreleased".
- Numbers in the documentation are measured, and say where. Do not add a
  number that was not measured.
