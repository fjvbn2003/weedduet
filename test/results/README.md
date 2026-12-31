# Test logs

[Two-guest trial](operations.md) · [Machine-readable evidence](two-guest.json)

[After reconnection](partition-rejoin.md) compares the [recorded 19-file gap](partition-rejoin.json)
with a separate public CI failure. The two runs have different evidence.

The complete output of the `test/scenarios.sh` runs behind the numbers in the
README and in `docs/scenarios.md`.

| File | Host | Runtime | Result |
|---|---|---|---|
| `x86_64-podman-20261210-rerun1.log` | Rocky Linux 9.8, x86_64, KVM guest, 2 vCPU, 3.6 GiB | Podman 5.8.2, rootless | 32 ok, 0 failed, 380 s |
| `x86_64-podman-20261210-rerun2.log` | same | same | 32 ok, 0 failed, 379 s |
| `x86_64-podman-20261210-overlapped.log` | same | same | 32 ok, 0 failed, 374 s. Measured while another test job ran on the same machine for about two minutes; its times are not used. See below |
| `x86_64-podman-20261210-earlier.log` | same | same | 31 ok, 0 failed, 365 s. An earlier run of the same day; see below |
| `arm64-docker-20261210-run1.log` | macOS 26.5.2, arm64, Docker Desktop | Docker 29.7.2 | 28 ok, 0 failed, 336 s |
| `arm64-docker-20261210-run2.log` | same | same | 28 ok, 0 failed, 338 s |
| `arm64-docker-20261210-probes.log` | same | same | three probes that are not part of `scenarios.sh`; see below |
| `x86_64-docker-20261210-ci.log` | Ubuntu 26.04.1, x86_64, GitHub Actions runner `ubuntu-latest` | Docker 29.4.2 | 28 ok, 0 failed, 343 s |
| `x86_64-podman-20261210-rerun1-guard.log`, `x86_64-podman-20261210-rerun2-guard.log` | the x86_64 Podman host | | not output of `scenarios.sh`: the record that nothing else ran during the two reruns; see below |
| `arm64-docker-20261225-routing.log` | macOS 26.5.2, arm64, Docker Desktop | Docker 29.7.2 | `test/routing.sh`, not `scenarios.sh`: 48 ok, 0 failed, 738 s. HAProxy and systemd were not installed, so it ended with status 77. The unreleased version with `serve` |
| `arm64-docker-20261225-routing-earlier.log` | same | same | the same script before `serve` kept the name of its file and before the check for that: 44 ok, 0 failed, 759 s, status 77 |
| `arm64-docker-20261225-serve-probes.log` | same | same | eight single trials of `serve` that are not part of `test/routing.sh`. The text above each block says what was done |
| `x86_64-docker-20261226-routing-ci.log` | Ubuntu 24.04, x86_64, GitHub Actions | Docker 28.0.4 | `test/routing.sh` with HAProxy 2.8.30 and systemd 255: 63 ok, 1 failed, 831 s, and 7 ok, 0 failed. The failed check expected B back 60 s after the restart that follows the full disk |
| `x86_64-podman-20261226-routing-ci.log` | same | Podman 4.9.3 | `test/routing.sh haproxy`: 60 ok, 0 failed, 509 s. Without the full disk |
| `x86_64-docker-20261231-replaced-node.log` | Ubuntu 24.04, x86_64, virtual machine | Docker 29.10.2 | only t13, with the unreleased `forget-node`: 10 ok, 0 failed, 283 s. Tests of other projects ran on the same machine |
| `x86_64-docker-20261226-full-disk.log` | same | Docker 28.0.4 | the full-disk step of three more runs with more output: how the volume files of B grow, and B after a restart |

The first lines of each scenario log name what was tested: the weedduet
version, Python, the host, the runtime and its engine, the image reference,
image id, repo digest and platform, and the output of `weed version` inside
the image. The date in a file name is the UTC date of the run.

## What was changed in these files

- The wrapper around each run added a line with the exit status and, on the
  x86_64 host, lines about other jobs on the machine. Those lines are not
  output of `scenarios.sh` and were removed. For the two reruns the lines
  about other jobs are kept in the two `-guard.log` files.
- `x86_64-docker-20261210-ci.log` is the output of the step "Failure
  scenarios" in the job log of
  [workflow run 48620691607](https://github.com/fjvbn2003/weedduet/actions/runs/48620691607),
  with the time stamp that GitHub puts in front of every line removed.
- Nothing else. The logs contain no host name, user name or address other
  than the loopback address and the rig's own container network
  (10.99.0.0/24), because `scenarios.sh` and `weedduet version` do not print
  any, and the temporary directory in the t09 line is printed as `DIR` by the
  script itself.

The Podman warnings (`StopSignal SIGTERM failed to stop container wd-b in 30
seconds, resorting to SIGKILL`) are part of the run and were kept.

## The overlapped x86_64 run

`x86_64-podman-20261210-overlapped.log` was published with 0.1.0 under the
name `x86_64-podman-20261210.log`, and the x86_64 numbers of 0.1.0 came from
it. It started at 18:30:28 UTC. Another test job had started on the same
2-vCPU machine four seconds before and ran until about 18:32:42, which covers
the set-up, t01, t02 and t03 of this run; t04 began at about that time. The
check used at the time looked for one kind of job only and did not see this
one. The run passed all 32 checks. Its times are not used any more. The file
is unchanged apart from its name.

What it printed, next to the two runs made without overlap:

| | overlapped | rerun 1 | rerun 2 |
|---|---|---|---|
| t01 A to B create | 3 ms | 4 ms | 4 ms |
| t01 B to A create | 4 ms | 3 ms | 3 ms |
| t01 overwrite | 3 ms | 3 ms | 3 ms |
| t01 delete | 3 ms | 3 ms | 3 ms |
| t01 rename | 5 ms | 3 ms | 3 ms |
| t01 20 MB file, same SHA-256 on B | 332 ms | 317 ms | 314 ms |
| t02 identical after the link came back | 1060 ms | 1060 ms | 1060 ms |
| t04 A alone: 200 writes, 20 deletes | 830 ms | 799 ms | 810 ms |
| t04 B identical after it started | 22654 ms | 22655 ms | 16708 ms |
| t06 B identical after it started | 38794 ms | 38791 ms | 38812 ms |
| t06 write on the rebuilt B reaches A | 4 ms | 3 ms | 3 ms |
| t07 2000 files written | 5994 ms | 6174 ms | 6075 ms |
| t07 identical on B after the last write | 93 ms | 92 ms | 94 ms |
| t08 A to B under systemd | 3 ms | 4 ms | 4 ms |
| t08 B to A under systemd | 3 ms | 4 ms | 4 ms |
| Whole run | 374 s | 380 s | 379 s |

The first seven rows were printed while the other job was running. In those
rows the overlapped run differs from a clean run by at most 18 ms (t01 20 MB
file, same SHA-256 on B), and the two clean runs differ from each other by at
most 3 ms (t01 20 MB file, same SHA-256 on B). In the rows after that the
largest difference from a clean run is 5.9 s (t04 B identical after it
started), and between the two clean runs 5.9 s, in the same row. The whole run
took 374 s with the overlap and 380 s and 379 s without. The times between the
printed values (starting the containers, the waits inside the scenarios) are
not printed, so what the overlap did to them is not known.

## The guard files

`x86_64-podman-20261210-rerun1-guard.log` and
`x86_64-podman-20261210-rerun2-guard.log` are what the wrapper recorded around
the two reruns on the x86_64 host. A line with `pre`, `during` or `post` is one
look at the machine, at the start, every 30 s during the run and at the end:
the number of other jobs (systemd user units that are not part of the test),
the number of running containers that are not part of the test, and the load
average. The `window` line is written after the run from the machine's own
records for the whole run: how many container events there were, how many of
them came from something else, and how many jobs something else started. All
counts of other jobs, containers and events are 0 in both files.

The first line of each file is a checksum of the tested files as they were on
the machine (the `sha256sum` of the sorted `sha256sum` list of all files; it
is the same value for a checkout of the commit tagged `v0.1.0`) and the free
disk space.

One more attempt at the second rerun passed all 32 checks, but another job
started on the machine about a minute before it ended. The same check reported
it, the attempt was discarded, and its log is not included.

## The earlier x86_64 run

`x86_64-podman-20261210-earlier.log` is a run that started at 18:21 UTC, nine
minutes before the overlapped one. Nothing else was running on the machine:
the job before it had ended four seconds earlier, and the machine's records of
container events and started jobs show nothing from another job between its
start and its end (looked up afterwards, together with the reruns). The code
differed in one place: `down` did not yet remove the anonymous volume of the
sync container, and t06 did not yet check `down`, so it has 31 checks instead
of 32. It is kept because its t06 time differs from the later runs: 45.9 s to
refill the empty node against 38.8 s (both runs) in the two reruns. Whether
that comes from the change to t06 or from one run differing from the next was
not investigated. Its other printed times differ from the reruns by at most
5.9 s (t04 B identical after it started); the two reruns differ from each
other by at most 5.9 s, in the same row.

## The probes file

`arm64-docker-20261210-probes.log` holds the output of three one-off
experiments on the Docker host. The scripts that produced them are not in the
repository; what each one did is written above its output. They ran before
the change to `down` described above, so the checksum of `weedduet` printed
in the third probe is not that of the released file.

## Adding a log

Run `test/scenarios.sh > my-run.log 2>&1` with no arguments, check the file
for anything you would not publish, name it
`<arch>-<runtime>-<UTC date>[-runN].log`, and add a row to "Tested with" in
both READMEs.
