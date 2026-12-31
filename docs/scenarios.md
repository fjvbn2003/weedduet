# Measured scenarios

The historical results below come from the [recorded runs](../test/results/).
For current `t02` results and the limits of each comparison, see
[the separate DNS and address trials](../test/results/partition-rejoin.md).
Both modes now require a verified split before reconnecting and full reads against the same client digest afterwards.

## Test hosts

| | x86_64, Podman | arm64, Docker | x86_64, Docker (GitHub Actions) |
|---|---|---|---|
| Machine | one KVM virtual machine, 2 vCPU, 3.6 GiB RAM | one Mac (Apple silicon); containers run in the Docker Desktop Linux VM, 10 CPU, 7.7 GiB RAM | GitHub-hosted runner `ubuntu-latest` (image `ubuntu-26.04`, version 20261207.23.1); the log does not print CPU count or memory |
| OS | Rocky Linux 9.8, kernel 5.14.0-687.10.1.el9_8, SELinux enforcing | macOS 26.5.2; the VM runs kernel 7.0.12-linuxkit | Ubuntu 26.04.1 LTS, kernel 7.0.0-1024-azure |
| Runtime | Podman 5.8.2, rootless | Docker 29.7.2 (Docker Desktop) | Docker 29.4.2, build 055a478 |
| Python | 3.9.25 | 3.9.6 | 3.14.4 |
| SeaweedFS | `chrislusf/seaweedfs:3.85`, `30GB 3.85 7d7e06681 linux amd64` | `chrislusf/seaweedfs:3.85`, `30GB 3.85 7d7e06681 linux arm64` | `chrislusf/seaweedfs:3.85`, `30GB 3.85 7d7e06681 linux amd64` |
| Image | id `sha256:44f6b5f27b1ac51becdf6ff85f314a54b04af46a48ab953fec7f5cc71f2351d1` (loaded from a tar) | digest `sha256:49312939c00c01e5ee6afbd7d728b18027821d3764c35a797a72acd4fdf3296a` (pulled) | digest `sha256:49312939c00c01e5ee6afbd7d728b18027821d3764c35a797a72acd4fdf3296a` (pulled) |
| Runs | two, 2026-12-10 (UTC) | two, 2026-12-10 (UTC) | one, 2026-12-10 (UTC), the first run of the workflow ([run 48620691607](https://github.com/fjvbn2003/weedduet/actions/runs/48620691607)) |
| Result | 32 ok, 0 failed, 380 s and 379 s | 28 ok, 0 failed, 336 s and 338 s | 28 ok, 0 failed, 343 s |

In all three cases the two nodes are containers on that one host, each on its
own network, joined by a third network that the tests disconnect to cut the
link. The first two columns are runs made by hand. The third is the CI
workflow: one run on a shared runner of unknown size, so its times are in its
log (`test/results/x86_64-docker-20261210-ci.log`) and not in the results
table below. Its lint job passed as well.

Read the times with this in mind:

- Both nodes share one host. The times contain no real network delay, and the
  two nodes compete for the same CPUs and the same disk.
- On the arm64 host, containers that have nothing to do with the test were
  running in the same Docker VM during both runs. Their load was not recorded.
- On the x86_64 host nothing else ran on the machine during the two runs used
  here. That was checked at the start of each run, every 30 s while it ran and
  at its end, and after the run against the machine's own records of container
  events and started jobs for the whole run. The records are the two
  `-guard.log` files in `test/results/`.
- The x86_64 numbers published with 0.1.0 came from a run that shared the
  machine with another test job for about its first two minutes (set-up, t01,
  t02 and t03). The check used then looked for one kind of job only. That run
  passed all 32 checks, its log is kept as
  `test/results/x86_64-podman-20261210-overlapped.log`, and its times are not
  used. In the seven values it printed during the overlap it differs from the
  two runs used here by at most 18 ms; the whole run took 374 s against 380 s
  and 379 s. The comparison is in `test/results/README.md`.
- An earlier run of that day, also with nothing else running and with the code
  as it was before t06 checked `down`, needed 45.9 s in t06 where the runs
  used here needed 38.8 s (both runs). Whether that difference comes from the
  change or from chance was not investigated. Its log is
  `test/results/x86_64-podman-20261210-earlier.log`. The two runs used here
  differ from each other by at most 5.9 s (t04 B identical after it started).
  One run is one sample.
- Three more runs on the x86_64 host that day passed every check while another
  job was running, or had just started, on the same 2-vCPU machine. Their
  times are not used and their logs are not included.
- The hosts differ in almost everything (CPU, runtime, kernel, file system
  under the volumes), so the two columns are two measurements, not a
  comparison of Podman with Docker.

The x86_64 image was checked against the registry on 2026-12-11: its id is
the config digest of the linux/amd64 manifest
(`sha256:d67f9b5586f7...`) of the tag, and the arm64 host's digest is the
digest of the tag itself.

A later [two-VM trial](../test/results/operations.md) used a third observer
to distinguish stale replication from unreachable filers. The timing tables
on this page describe the original rigs.

## Authenticated bucket access

The current suite also tests a [same-size overwrite](../test/results/verify-scope.md)
on both sides in t01. In t07 it requires at least 2,000 files per side.
On Docker the shared link is an internal network so the client LAN keeps
its gateway during isolation. In t10 the isolated client must reach both
the Filer and the S3 service, and anonymous access must still be denied.

Run `make test T=t10` to exercise the [S3 handoff](s3.md). The test
provisions distinct keys, disconnects the reader, checks signed requests,
freezes both writers and compares file contents before reopening writes
on B. The tables below predate this scenario.

## Metadata of copied files

The current t03 and t11 give one file a mode, a TTL, headers, an object tag
and a content type with a Korean file name. After `repair` or `restore-missing` and after `filer.sync` ran again,
both filers must still have all of them. t11 also requires that `repair`
creates an empty directory with its mode. The tables below predate this.

## Server process restart

`make test T=t12` sends SIGTERM to the server process on B and lets Docker
restart the container. A file then written to A must reach B, and `check` and
`verify` must pass, with no command run on the sync container. The scenario
is skipped with Podman. The tables below predate it.

On the arm64 Docker host (2026-12-25, Docker 29.7.2) the file arrived 14.2 s
and 7.2 s after it was written, in two runs. With the previous sync script in
the same scenario it had not arrived after 120 s.

## A server under a new name

`make test T=t13` replaces node B by an empty one with another `--node-id`.
`check` and `status` must name the old source. `forget-node` must refuse a live
name, and any name while the link is cut, and must then remove the old one.
After that B gets its first name back on the same volume, and the second name
is removed in the same way. The tables below predate this scenario.

It passed its 10 checks on an x86_64 virtual machine with Docker 29.10.2
(2026-12-31, [log](../test/results/x86_64-docker-20261231-replaced-node.log)).
It was not run with Podman there.

## Not measured
- SeaweedFS newer than 3.85.
- Multipart uploads, bucket versioning, files with a TTL, `security.toml`.
- Trees larger than a few thousand files, files larger than 20 MB.
- Clock skew between the nodes.
- How many acknowledged writes are lost when a node is killed under load.
- Rootless Docker, Podman on arm64, Podman on macOS. Docker on x86_64 was
  only run by the CI workflow, not by hand.
- A bundle made with one runtime and loaded with the other, or made for a
  CPU architecture other than the host's.
- A reboot of a node (containers started by systemd or by the Docker daemon).
- How large the GitHub Actions runner was: its log does not print the CPU
  count or the memory, so the times of that run cannot be put next to the
  others.

## The scenarios

| | What it does | Checks |
|---|---|---|
| t01 | create, overwrite, delete, rename, a 20 MB file; `status`, `verify` | 8 |
| t02 | cut the link, write 50 different files on each side, reconnect | 4 |
| t03 | cut the link, change the same paths on both sides (later write, same second, delete against update, both delete, file against directory), reconnect, `verify`, `repair` | 2, plus the printed outcome of each case |
| t04 | stop node B, 200 writes and 20 deletes on A, start B | 3 |
| t05 | kill B's sync container in the middle of 300 writes, start it again | 1 |
| t06 | remove node B with `down`, remove its data volume, start an empty B | 3 |
| t07 | 2000 small files to A with 8 parallel writers | 1 |
| t08 | run node B from the generated Quadlet units under systemd (Podman on Linux only) | 4 |
| t09 | `bundle`, compare `SHA256SUMS` with the host's own tool, run the bundled copy, `load`, then change the tar and `load` again | 6 |

That is 32 checks with Podman on Linux and 28 where t08 skips itself.

## Results

| | x86_64, Podman run 1 | x86_64, Podman run 2 | arm64, Docker run 1 | arm64, Docker run 2 |
|---|---|---|---|---|
| t01 A to B create | 4 ms | 4 ms | 16 ms | 15 ms |
| t01 B to A create | 3 ms | 3 ms | 15 ms | 15 ms |
| t01 overwrite | 3 ms | 3 ms | 15 ms | 15 ms |
| t01 delete | 3 ms | 3 ms | 14 ms | 15 ms |
| t01 rename | 3 ms | 3 ms | 15 ms | 15 ms |
| t01 20 MB file, same SHA-256 on B | 317 ms | 314 ms | 629 ms | 716 ms |
| t02 identical after the link came back | 1060 ms | 1060 ms | 25665 ms | 24576 ms |
| t04 A alone: 200 writes, 20 deletes | 799 ms | 810 ms | 2694 ms | 2646 ms |
| t04 B identical after it started | 22655 ms | 16708 ms | 26875 ms | 26751 ms |
| t06 files copied to the empty B | 586 | 586 | 586 | 586 |
| t06 B identical after it started | 38791 ms | 38812 ms | 39195 ms | 39546 ms |
| t06 write on the rebuilt B reaches A | 3 ms | 3 ms | 14 ms | 17 ms |
| t07 2000 files written | 6174 ms | 6075 ms | 7674 ms | 6733 ms |
| t07 identical on B after the last write | 92 ms | 94 ms | 327 ms | 293 ms |
| t08 A to B, B to A under systemd | 4 ms, 4 ms | 4 ms, 4 ms | skipped | skipped |
| t09 image tar | 119 MB | 119 MB | 49 MB | 49 MB |
| Whole run | 380 s | 379 s | 336 s | 338 s |

The outcome of every conflict case in t03 was the same in all runs; it is the
table "What happens when both sides change the same path" in the README.

The times of the small operations in t01 are measured by polling every 0.1 s
with `curl`, so they are an upper bound on the replication delay, not the
delay itself.

## Seen along the way

- **A reconnecting sync can sit idle until the source changes again.** On the
  x86_64 Podman host, before the heartbeat was added (2026-12-10), node B came
  back after A had taken 200 writes alone and received none of them. One probe
  counted 0 files on B 25 s after the restart, then wrote one ordinary file on
  A and found all 200 at the next look, one second later. Another probe
  counted 0 files for 3.5 minutes. A full run of that day failed t04 the same
  way (182 files were still only on A when the scenario gave up).
  The same probe on the arm64 Docker host, with the sync containers replaced
  by plain `weed filer.sync` without a heartbeat, did not show it: all 200
  files were on B at the first look, 5 s after B's sync started, in two tries
  with two different start orders. What makes the difference is not known.
  With the heartbeat (a small file written every 5 s on each node) the same
  situation is t04, which passed in every run on both hosts. See
  [design.md](design.md).
- **How long the nodes need after the link returns depends on how long it was
  gone.** In t02 the link stays down while 100 files are written and `status` and
  `verify` run once (the script does not print how long that is). The Docker
  host needed 25.7 s and 24.6 s to be identical again, the Podman host
  1.1 s (both runs). A probe on the Docker host with five files per side gave:

  | Link down for | Identical after the link came back |
  |---|---|
  | 2.1 s | 1.3 s |
  | 10.1 s | 11.4 s |
  | 30.0 s | 4.3 s |
  | 60.1 s | 0.3 s |

  So after the link returns, replication resumes at the sync's next
  reconnection attempt, and that can be a fraction of a second or more than
  20 s away. Which timer decides it was not investigated, and the probe was
  not run on the Podman host. Plan for tens of seconds, and use
  `weedduet verify --wait N` rather than a fixed sleep.
- **`weed server` did not stop on SIGTERM within 30 s.** Podman printed
  `StopSignal SIGTERM failed to stop container wd-b in 30 seconds, resorting
  to SIGKILL` each time node B was stopped (t04, t06, t08). On the Docker
  host an idle node was timed once: `docker stop -t 30` returned after 10.2 s
  with exit code 0, so there it stopped by itself. The node started again
  without data loss every time. The [current shutdown check](operations.md#did-seaweedfs-finish-shutting-down)
  shows how to verify the exit code on a systemd host. New units allow the
  server 60 seconds. The times above describe the original run.
- **Rootless Podman needs lingering.** Without `loginctl enable-linger` the
  containers were stopped when the SSH session that started them ended.
- **`docker rm` has no `-t`.** Docker 29.7.2 answers `unknown shorthand flag:
  't' in -t` and removes nothing, so `weedduet down` stops and then removes
  when the runtime is Docker.
- **A bundle survives a real round trip.** On the Docker host the image was
  removed after `bundle` and loaded again with `load`. It came back with the
  same image id and the same repo digest, and t01 passed with it (8 of 8). On
  the Podman host `load` only ran against an image that was already present
  (t09); removing the image first was not tried there.
- **The same tag has different ids under the two runtimes.** Podman showed
  the config digest of the amd64 image, Docker (containerd image store) the
  digest of the multi-platform index. Compare ids only within one runtime.

The output of the probes mentioned above is in
[`test/results/arm64-docker-20261210-probes.log`](../test/results/arm64-docker-20261210-probes.log).
