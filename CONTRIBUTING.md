# Contributing to weedduet

[한국어](CONTRIBUTING.ko.md) · [Branches and releases](BRANCHING.md) · [Security](SECURITY.md)

Both servers list the same files. If the same file is missing on both, what
would you compare them with?

## Build a reference from the original writes

Run the [tree checks](test/test_review_tree.py) from the repository root
with Python 3.9+ on Linux or macOS. They work in a temporary directory
without contacting a filer.

```sh
python3 -B test/test_review_tree.py -v -k two_writer_receipt_set -k change_after_read
```

The `t11` test starts from a [list of intended writes](test/file_receipts.py).
File `a-1.txt` contains `a1` and `b-50.txt` contains `b50`.
The `tree_sha256` from an [independent read](examples/review_tree.py)
must match the reference.

The second test changes a file just after reading it. It passes only if
the code raises an error containing `changed`. A file that changed during
review cannot serve as the reference for recovery.

The [missing file 28](https://fjvbn2003.github.io/duet-lab/cases/weedduet.html#rejoin)
and [one-byte difference](https://fjvbn2003.github.io/duet-lab/cases/weedduet.html#one-byte)
exercises use `/t02`. The digest includes the root path, so a digest for
`/t11` cannot stand in for it.

Changes to `serve` need the [earlier automatic routing test](test/routing-automatic.md).
For `examples/routing/haproxy.cfg`, run the [approval and restart exercise](docs/routing.md#haproxy).
The route should stay closed after the peer returns.

## Start with a small reproduction

1. Check the [issues](https://github.com/fjvbn2003/weedduet/issues) for related work.
   Include the command, versions, expected behavior and the smallest
   synthetic fixture that demonstrates the problem.
2. Fork the project and create a short-lived branch from current `main`.
3. Run the offline checks below. For a bug, reproduce it in a test first,
   then run the checks again after the fix. Exercise the changed behavior on a disposable host.
4. Open a focused pull request against `main`. Describe the risk to existing
   data, test output, compatibility and how an operator can roll back.
   Drafts are welcome for early feedback.

### Offline

```sh
make lint unit
```

To check just the first example with Python 3.9+, run `python3 -B test/test_replay.py`.
It runs both [English](README.md) and [Korean](README.ko.md) commands,
compares their output and checks that an incomplete record stops the replay.
If you collect a new [two-host trial](test/results/two-guest.json), review
each read and the probe result before updating the example. Preserve any
unexpected outcome in the test notes. Remove host details and secrets.

### Small live test

Use a disposable account and host with Python 3.9+, Make and a local
container engine. Keep production data and credentials off the host.
Run one suite at a time because the ports and subnets are shared.

```sh
test/scenarios.sh t01
```

For gateway or startup changes also run [`make test T=t10`](docs/s3.md).
A directory retained with `KEEP=1` can contain disposable S3 credentials.
Review the console output before sharing it. Never attach policy files or
raw service logs.

### Cleaning up after a test

Each local run prints a random ID. It uses the ID for container and network
names, volumes and a private directory under `.work/`. Set `WEEDDUET_TEST_DIR`
to choose a different parent. Use a checkout and a test path without spaces
or shell metacharacters. The test root may contain unrelated files.

The exit handler removes the test resources by default. `KEEP=1` retains
the scratch directory and any resources the scenario left running.
An interrupted run can contain credentials. Never upload its directory.
After the shell exits, use the same account, runtime context and test root.

```sh
make clean                 # list test IDs without deleting anything
make clean RUN="$run_id"   # set run_id to the exact ID you inspected
```

Cleanup checks the owner record, directory identity and original process.
It refuses an active run or a changed directory. If an old run predates
the IDs, inspect its resources manually. Review any test systemd units
left after an abrupt stop before cleaning up.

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
  test/routing.sh haproxy                        # earlier automatic routing experiment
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
