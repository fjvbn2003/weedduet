# Changelog

All notable changes to weedduet are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/). While the version is 0.x, any
release may change behaviour.

## [Unreleased]

- Added `forget-node NAME`. When a server is replaced under a new `--node-id`, or the
  option is left out at a later `up`, the heartbeat file of the old name stays on both
  filers and `check` reports `heartbeat_sources` without end. `forget-node NAME --yes`
  removes that file. It first waits until new heartbeats of two other nodes have reached
  both filers, so it refuses for a live node, while the link is cut and while a node is
  down. Without `--yes` it changes nothing.
  [Replacing a server](docs/operations.md#replacing-a-server).
- `check` in text form and `status` name the heartbeat sources when there are not two, and
  `up` prints a note when its data has heartbeats of two other names. The JSON and
  Prometheus reports, the exit codes and the verdict of `status` are unchanged.

- `repair` and `restore-missing` keep the metadata of a file: mode, TTL, `Seaweed-*`
  and `x-amz-meta-*` headers, object tags, storage class and `Cache-Control`,
  `Content-Disposition`, `Content-Encoding` and `Expires`. Before, they uploaded the
  body and the content type only, and `filer.sync` then removed the metadata from the
  complete copy too. A file whose metadata cannot be copied is now left as it is and
  the command exits 1. `repair --dry-run` marks such a file, and `restore-missing`
  lists all of them before it copies anything. [What is copied](docs/operations.md#metadata-of-a-copied-file).
- `repair` creates a missing directory. The 3.85 filer answered HTTP 500 to the
  request it sent before. The directory gets the mode of the original.

- On Docker Desktop for Mac, the automatic routing experiment now checks
  each filer on its own loopback address. A healthy A could mask a failed B.

- The [HAProxy example](docs/routing.md#haproxy) starts closed. It checks
  both servers and requires explicit approval to send traffic to A. It
  uses port `18888` instead of `8888` and requires Duet Lab's Lua script.
  [The earlier file](test/routing-automatic.cfg) remains a test fixture.
  Review the migration notes before changing an existing proxy.

- The partition test now uses the two reserved link addresses from the test
  network. `make partition-names` exercises dynamic DNS with the same checks.
  A [19-file gap](test/results/partition-rejoin.md) shows why successful
  later writes can miss an earlier transfer failure. The CLI still uses the
  address or name supplied by the operator.
- Check the server exit after a planned test stop. Do not start a simulated
  disk loss if shutdown or removal cannot be confirmed.
- Added `serve`, HTTP health checks for load balancers. `/filer` is 200 while the
  local filer answers and the node has stored a file lately, `/s3` also asks the
  local S3 gateway, `/health` runs the checks of `check`, and `/state` shows all
  reasons. Broken replication changes `/health` only. The guide prefers one active
  node, explains that clients can see older files after a move, and ships a
  HAProxy file and a systemd unit. [Sending clients to one of the two nodes](docs/routing.md).
  Existing commands and containers are unchanged.
- `make routing` runs `serve` and both files against two nodes. A CI job does it with
  the haproxy package of Ubuntu 24.04.

- Resume replication when the server container started by `up` restarts. Its
  sync container shared the old network namespace and kept retrying there, so
  the peer's changes stopped until somebody restarted it. The sync container
  now exits after about 30 seconds of heartbeats with no listener on the filer
  port, or longer with `--tick-seconds` above 5. Its restart policy then joins
  the new namespace.
  An existing node keeps its old script. Run `down`, then `up` again with the
  same options. Quadlet units are unchanged. [Remaining manual case](docs/operations.md#when-the-server-container-restarts).
  Measured with Docker in the new scenario `t12`, not with Podman.

- Reproduce a fresh heartbeat with missing payloads on an isolated SeaweedFS
  3.85 pair. [Preview and rehearse a 28-file recovery](test/results/partial-transfer.md).
  A failed partition check reports recent fixture warning counts without server log contents.
- Wait for all six initial `001` volumes on both servers before the comparison
  stops B. Check all six locations again after shutdown. A timeout remains a
  failure. The client and the runtime's restart policy are unchanged.
- Exercise S3 Quadlet previews from an installed copy even when a contributor's
  checkout includes spaces. Check the refusal of unsafe installation paths.

- Added `restore-missing`. Preview missing files against an independent
  tree digest, require an explicit `--apply` and read both copies again.
  [Limits and operator steps](docs/operations.md#restore-only-missing-files).
- Check fixture receipts against file contents after a cut and before
  replacing the test disk. Refuse to simulate disk loss on unequal sites.

- Compare a native two-volume `001` cluster with two independent sites
  under the same upload and outage in `make compare`. Verify accepted
  payloads again after B returns.

- Reject an unknown scenario before starting any containers. Count an
  incomplete run or an empty scenario as a test failure. Return 77 when
  all requested scenarios are explicitly skipped.

### Verification

- `verify --read-data` reports a tree SHA-256 after a matching full read.
  Check it against `--expect-sha256` to detect even a simultaneous change.
  Set `--min-files` to reject a short tree and `--summary` to omit paths.
- Reject overlapping Filer addresses, redirects and inconsistent SeaweedFS
  3.85 pagination. Check the operator's [routing assumptions](docs/operations.md#compare-against-a-reviewed-record)
  before upgrading a deployment behind a proxy.

### Changes to network defaults

- **Breaking**. Publish the filer on loopback by default. Disable S3 unless
  configured. Existing containers and units need to be recreated. Specify
  both private filer mappings for a two-host deployment.
- Add `s3-config` and `s3-check`, a bucket-scoped read-only or read-write
  gateway and Quadlet startup checks. Deny extra server arguments in S3 mode.
  [Rehearse a handoff](docs/s3.md) with `make test T=t10`.
- Run the integration suite with Docker and Podman in GitHub Actions.

- Keep the directory created for the first local filer log out of a root
  comparison or repair. Preserve user topics, ordinary empty directories,
  file/directory conflicts and explicit `--path /topics` checks.

- Isolate test containers, volumes, networks and files by run. `make clean`
  lists runs. Use `make clean RUN=<run-id>` to remove one inactive run.

- Verify the bytes on both filers with `verify --read-data`. Bound reads and repair plans with `--max-bytes`.

- Record a rolling reboot on two guests, with checks and two-sided reads before and after every write.
- Add English and Korean contributor instructions, branch guidelines and issue templates.

### Fixed

- Start the sync container on Podman 4.9 with an explicit entrypoint
  passed through `PodmanArgs`. A running filer alone cannot replicate.
- Scope systemd tests to the units linked from the run directory. Clean
  up interrupted tests even when the Quadlet generator never loaded a unit.
- Repair previews skip marker writes. Recheck changed paths and validate copied
  content. Reject ambiguous roots, invalid pagination and identical endpoints.
- Readiness finds port 8888 in any position. Restarting a Quadlet server
  also restarts its sync service.
- Publish complete Quadlet files atomically. Check container identity before
  shutdown. `down` now fails when the runtime cannot confirm a stop.

### Changed

- The x86_64 measurements were replaced by two runs made with nothing else
  running on the test machine. The run behind the x86_64 numbers of 0.1.0
  shared the 2-vCPU machine with another test job for about its first two
  minutes, which the check used at the time did not notice. It passed all 32
  checks; its log is kept as
  `test/results/x86_64-podman-20261210-overlapped.log` and its times are no
  longer used. README, README.ko, `docs/scenarios.md` and CONTRIBUTING now
  give the values of `x86_64-podman-20261210-rerun1.log` and
  `x86_64-podman-20261210-rerun2.log`. What differed is listed in
  `test/results/README.md`. No code changed.

### Added

- Read-only `check` with JSON schema 1, Prometheus gauges and per-probe timeouts.
  See the [operations guide](docs/operations.md) and [two-guest trial](test/results/operations.md).
- Detect a silent replication break from the age and origin of both heartbeats.
- Bound the entire repair plan with `--max-paths`. Preview both service units
  using `quadlet --dry-run`.
- A per-user operation lock prevents overlapping local changes to the same target.

- A row for the GitHub Actions runner under "Tested with": the first run of
  the CI workflow (Docker 29.4.2 on `ubuntu-latest`, x86_64) passed the lint
  job and 28 of 28 scenario checks. Its output is
  `test/results/x86_64-docker-20261210-ci.log`. The sentences that said the
  workflow had not run were corrected.

## [0.1.0] - 2026-12-11

First release. Experimental.

### Added

- `up`, `down`: start and remove one node. A node is two containers: a
  complete single-node SeaweedFS (master, volume, filer, S3), and a sync
  container that pulls the peer's changes with `weed filer.sync` and writes a
  heartbeat file every 5 seconds. `down` also removes the anonymous volume
  the runtime gives the sync container and keeps the data.
- `quadlet`: write the same two containers as Podman Quadlet units so that
  systemd starts them.
- `status`: check both filers, then write a marker file on each node and time
  its arrival on the other.
- `verify`: compare the two file trees by name, kind, size and checksum,
  without downloading file contents.
- `repair`: copy what is missing or older so that both trees match. It never
  deletes, refuses to run while replication is not working, and only touches
  paths that differ the same way in two comparisons.
- `version`: print the tool, Python, host, runtime, image id and digest, and
  the SeaweedFS version inside the image.
- `bundle`, `load`: save the image and the tool into a directory with
  `SHA256SUMS` for servers without internet access, and load it there after
  checking the checksums and the CPU architecture.
- `test/scenarios.sh`: nine failure scenarios (t01 to t09) on two nodes run as
  containers on one machine. Each run prints the versions it tested.
- Podman and Docker are both supported as the runtime, on x86_64 and arm64.

### Tested with

See "Tested with" in the README and the logs in `test/results/`.

### Known limitations

- No quorum and no fencing: both nodes accept writes while they cannot reach
  each other. Conflicting writes to the same path are settled after the fact
  and the losing write is not kept.
- Two cases do not converge without `repair`: writes to the same path within
  the same second, and a delete on one side against an update on the other.
- Replication is asynchronous.
- Not measured between two real servers. The full list is under "Not
  measured" in `docs/scenarios.md`.

[Unreleased]: https://github.com/fjvbn2003/weedduet/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/fjvbn2003/weedduet/releases/tag/v0.1.0
