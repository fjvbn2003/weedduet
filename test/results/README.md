# Test logs

The complete output of the `test/scenarios.sh` runs behind the numbers in the
README and in `docs/scenarios.md`.

| File | Host | Runtime | Result |
|---|---|---|---|
| `x86_64-podman-20261210.log` | Rocky Linux 9.8, x86_64, KVM guest, 2 vCPU, 3.6 GiB | Podman 5.8.2, rootless | 32 ok, 0 failed, 374 s |
| `x86_64-podman-20261210-earlier.log` | same | same | 31 ok, 0 failed, 365 s. An earlier run of the same day; see below |
| `arm64-docker-20261210-run1.log` | macOS 26.5.2, arm64, Docker Desktop | Docker 29.7.2 | 28 ok, 0 failed, 336 s |
| `arm64-docker-20261210-run2.log` | same | same | 28 ok, 0 failed, 338 s |
| `arm64-docker-20261210-probes.log` | same | same | three probes that are not part of `scenarios.sh`; see below |

The first lines of each scenario log name what was tested: the weedduet
version, Python, the host, the runtime and its engine, the image reference,
image id, repo digest and platform, and the output of `weed version` inside
the image. The date in a file name is the UTC date of the run.

## What was changed in these files

- The wrapper around each run added a line with the exit status and, on the
  x86_64 host, lines about other jobs on the machine. Those lines are not
  output of `scenarios.sh` and were removed.
- Nothing else. The logs contain no host name, user name or address other
  than the loopback address and the rig's own container network
  (10.99.0.0/24), because `scenarios.sh` and `weedduet version` do not print
  any, and the temporary directory in the t09 line is printed as `DIR` by the
  script itself.

The Podman warnings (`StopSignal SIGTERM failed to stop container wd-b in 30
seconds, resorting to SIGKILL`) are part of the run and were kept.

## The earlier x86_64 run

`x86_64-podman-20261210-earlier.log` is a run that started nine minutes before the
one in the first row (18:21 against 18:30 UTC), with nothing else running on the machine either. The code
differed in one place: `down` did not yet remove the anonymous volume of the
sync container, and t06 did not yet check `down`, so it has 31 checks instead
of 32. It is kept because its t06 time differs from the later run (45.9 s
against 38.8 s to refill the empty node), which says something about how much
one run can differ from the next.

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
