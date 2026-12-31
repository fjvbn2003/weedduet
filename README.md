# weedduet

[한국어](README.ko.md) · [Illustrated drill](#28-files-missing-after-heartbeats-resumed) · [Quick start](#quick-start) · [Monitoring and recovery](docs/operations.md) · [Wiki](https://github.com/fjvbn2003/weedduet/wiki) · [Contribute](CONTRIBUTING.md) · [Security](SECURITY.md) · [![CI](https://github.com/fjvbn2003/weedduet/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/fjvbn2003/weedduet/actions/workflows/ci.yml)

**Keep files readable at two sites with SeaweedFS.** Give one site
[S3 write access](docs/s3.md). After an outage, compare file contents,
preview conflicts and limit how much a repair can change. Run the pair
with rootless Podman or Docker.

[Healthy heartbeats, 28 of 100 files missing](https://fjvbn2003.github.io/duet-lab/cases/weedduet.html). We interrupted file transfers in a controlled trial. Preserve both copies and compare file bodies with an independent record before approving a repair. [Reproduce the controlled interruption](test/results/partial-transfer.md). [Replay the outage](https://fjvbn2003.github.io/duet-lab/?engine=seaweedfs).

## Both sites reply while the heartbeat stalls

On `main`, choose **Code → Download ZIP**. Open the extracted `weedduet-main` directory or the root of your clone.

In a [separate trial](test/results/two-guest.json), we cut the link between two VMs and wrote `v2` to A. Use Python 3.9+ to replay both reads of the contents of one file at each step. This example never contacts a server or changes settings.

```sh
python3 -I -B test/replay.py
```

Expected output

```text
weedduet  recorded trial
connected  A=v1  B=v1  check passed
partitioned  A=v2  B=v1  heartbeat_stale
reconnected  A=v2  B=v2  check passed
```

Both sites answered the observer, but the heartbeat was stale. The final check covers one file. Pause writes and compare the file bodies with a trusted inventory before a repair.

### 28 files missing after heartbeats resumed

[![B holds 100 files. Only 72 bodies reached A even though heartbeats advanced.](docs/recovery.svg)](https://fjvbn2003.github.io/duet-lab/flow.html?tool=weedduet&lang=en&step=1)

The replay shows a stale heartbeat. In this separate test, files travelled from B to A. Both heartbeats advanced, yet A had only 72 of 100 files. We paused writes and sync, then checked paths and contents against an independent inventory.

[Interactive walkthrough](https://fjvbn2003.github.io/duet-lab/flow.html?tool=weedduet&lang=en&step=1) · [Watch the GIF](https://fjvbn2003.github.io/duet-lab/animations/weedduet.gif) · [Recovery checklist](https://github.com/fjvbn2003/duet-lab/wiki/Recovery-decisions)

## Before you deploy

weedduet is one Python file (standard library only) that

- starts the two containers per node, or writes Podman Quadlet units for them
  (`up`, `quadlet`, `down`),
- tells you whether a write on one node really arrives on the other (`status`),
- compares both trees and can [detect the same overwrite on both sides](test/results/verify-scope.md) using a previously saved digest,
- copies missing or older files with `repair`. Existing contents can be
  overwritten. Preview the paths and direction with `--dry-run`. Exceeding
  `--max-paths` or `--max-bytes` rejects the entire plan before copying,
- prints exactly which versions are in use (`version`),
- packs the image and itself for servers without internet access and loads
  them there (`bundle`, `load`).

[Design notes](docs/design.md) · [Measured scenarios](docs/scenarios.md) · [Examples](examples/README.md) · [Changelog](CHANGELOG.md)

> **Before storing critical files**, restrict writes to one side and keep an
> independent, tested backup. Each of the two filers can accept writes during
> a partition. A later edit can overwrite the other copy without saving it.
> An acknowledged write can be lost before replication. No probe promotes a
> writer or fences a host. Pause writes, verify the bytes and decide manually
> which version to recover. A listing can survive even when the file cannot
> be read. See the [recovery procedure](docs/operations.md#verify-the-actual-files).

## What you can lose

Replication is asynchronous, not synchronous. A node answers a write as soon
as the write is on that node. The other node pulls it afterwards. Nothing
waits for the second copy.

| Situation | What is lost | Measured? |
|---|---|---|
| A node is destroyed right after it acknowledged a write | every write the other node had not pulled yet | The delay until the other node has a small file was 3 to 4 ms (x86_64, Podman) and 14 to 16 ms (arm64, Docker); for a 20 MB file 0.31 to 0.32 s and 0.6 to 0.7 s. How many writes are really lost when a node is killed under load: not measured. |
| The link is down and a node is destroyed before the link returns | everything written on that node since the link went down | Follows from the design. Not a measured scenario. |
| Both sides change the same path while they cannot reach each other | the earlier write. The later modification time wins on both sides and no copy of the loser is kept | t03 |
| One side deletes a file, the other side updates it | the delete if the surviving update is readable. A damaged copy needs independent recovery | t03 |
| Both sides write the same path in the same second | one of the two versions, chosen by `repair` (the larger checksum wins) | t03 |

If acknowledged writes must never be lost, this asynchronous setup cannot
provide that guarantee. Keep the two endpoints isolated from client writes
until an operator has verified and reconciled their state.

## Three traps we measured

All three were seen with SeaweedFS 3.85. The first two behaved the same on
both test hosts; the third was seen on one of them.

1. **Two writes in the same second do not converge.** `filer.sync` compares
   modification times, and they are whole seconds. When both sides write the
   same path within one second while they are cut off, each side keeps its own
   version after the link returns, and stays that way. `verify` reports
   `content differs`; `repair` copies the version with the larger checksum to
   the other side, so both operators get the same answer wherever they run it.
2. **A delete against an update leaves the file on one side only.** A deletes
   and B updates later: A ends up with B's update and B with nothing. A
   updates and B deletes later: the mirror image. It stays that way until
   `repair`, which copies the file back. `repair` never deletes, so a deleted
   file can come back. On another [CI run](https://github.com/fjvbn2003/weedduet/actions/runs/49349069315),
   the surviving listing reported nine bytes while GET returned zero.
   `repair` refused the copy. Use `verify --read-data` to detect this case.
3. **A reconnecting sync can sit idle until the source changes again.** On the
   x86_64 Podman host, before weedduet had a heartbeat, node B came back after
   A had taken 200 writes alone and received none of them: 0 files after 25 s
   in one run, still 0 after 3.5 minutes in another, and all 200 at the next
   look, one second after one ordinary write on A. On the arm64 Docker host
   the same probe (plain `filer.sync`, no heartbeat) did not show it: all 200
   files were on B within 5 s, in two tries. What makes the difference is not
   known. weedduet writes a small heartbeat file on each node every 5 seconds
   so that a next change always comes. Leave it on.

[Four files on each side, five paths to inspect](test/results/conflict-repair.md)
shows what `filer.sync` left behind, what a repair copied and which paths
needed an operator. To detect the same bad change on both sites, compare
the [tree digest](test/results/verify-scope.md) with a trusted earlier one.

If a site is missing files, use [restore-missing](docs/operations.md#restore-only-missing-files)
to check both trees against an independently approved digest. The preview
writes nothing. A conflict blocks the entire plan. [See the recovery test](test/results/restore-missing.md).

**Can both heartbeats be fresh while files are missing?** In a [two-site drill](test/results/partial-transfer.md)
A held 72 files and B held all 100. Use `make partial` on an isolated test host
to see the 28 proposed copies. `make partial-restore` rehearses the recovery
on a fresh pair. Both commands write only synthetic fixtures on new test sites.

**File 29 arrived but file 28 did not.** We [checked all 50 files from B](test/results/partition-rejoin.md).
A returned 404 for number 28 and numbers 33–50. All 19 paths had a name lookup error in A's sync log.

## Tested with

**Why did the error code change?** The replay near the top
of this page shows `heartbeat_stale`. In the [Ubuntu trial](test/results/ubuntu/two-guest.json)
the check on A could not reach B at all, so it reported `b_unavailable`.
Reading each local copy showed `v2` on A and `v1` on B. A successful read on
one host tells you little about the file on the other.

In the [restart test](test/results/ubuntu/rolling-reboot.json) we checked
that restarting each server also replaced its sync container. After each
guest reboot we read the file on both sides before writing the next version.

A normal restart missed [a problem on the first reboot](test/results/ubuntu/quadlet-start.json).
On B, a stopped sync container still referenced the old server. If Podman
[reports a dependent container](docs/operations.md#podman-reports-a-dependent-container-after-reboot),
check which service owns it. Older units lack the labels the new check
needs. Regenerate both units together. Leave Python and the CLI at the paths
used to generate them.

Both servers exited with **137** during cleanup. After we changed the Podman
stop limit from 10 to 60 seconds and the systemd limit from 60 to 90,
[the server exit code](docs/operations.md#did-seaweedfs-finish-shutting-down)
was zero on each host.

Status: experimental (0.1.0). Every run below is `test/scenarios.sh` with both
nodes as containers on **one** machine. A separate [two-VM trial](test/results/operations.md)
kept both filers reachable from a third VM, broke the replication link and
detected the stale copy by heartbeat age. [Scenario details](docs/scenarios.md).

| Environment | Date (UTC) | weedduet | Runtime | SeaweedFS image | Result | Log |
|---|---|---|---|---|---|---|
| Rocky Linux 9.8, x86_64, kernel 5.14.0-687.10.1.el9_8. One KVM guest, 2 vCPU, 3.6 GiB | 2026-12-10 | 0.1.0 | Podman 5.8.2, rootless | `chrislusf/seaweedfs:3.85` (`30GB 3.85 7d7e06681`, linux/amd64), image id `sha256:44f6b5f27b1a…51d1` | 32 of 32 checks twice, t01 to t09, 380 s and 379 s | [run 1](test/results/x86_64-podman-20261210-rerun1.log), [run 2](test/results/x86_64-podman-20261210-rerun2.log) |
| macOS 26.5.2, arm64. Docker Desktop (Linux VM, kernel 7.0.12, 10 CPU, 7.7 GiB) | 2026-12-10 | 0.1.0 | Docker 29.7.2 | `chrislusf/seaweedfs:3.85` (`30GB 3.85 7d7e06681`, linux/arm64), index digest `sha256:49312939c00c…296a` | 28 of 28 checks twice, 336 s and 338 s. t08 skips itself (Quadlet is a Podman feature) | [run 1](test/results/arm64-docker-20261210-run1.log), [run 2](test/results/arm64-docker-20261210-run2.log) |
| Ubuntu 26.04.1, x86_64, kernel 7.0.0-1024-azure. GitHub Actions runner `ubuntu-latest` (image `ubuntu-26.04` 20261207.23.1) | 2026-12-10 | 0.1.0 | Docker 29.4.2 | `chrislusf/seaweedfs:3.85` (`30GB 3.85 7d7e06681`, linux/amd64), index digest `sha256:49312939c00c…296a` | 28 of 28 checks, 343 s, and the lint job. t08 skips itself | [CI run](test/results/x86_64-docker-20261210-ci.log) |

Each log starts with the full versions and digests. The Podman host's image
id is the config digest of the registry's linux/amd64 image of that tag, and
the arm64 digest is the registry's digest of the tag (both checked against
Docker Hub on 2026-12-11). The CI runner printed the same digest as the arm64
host when it pulled the tag. The image ids of the two runtimes are not
comparable with each other; see [design notes](docs/design.md#bundle-and-load).

The x86_64 Podman numbers were measured again after 0.1.0 was published. The
run they first came from shared the 2-vCPU machine with another test job for
about its first two minutes, and the check used at the time did not notice.
It passed all 32 checks, but its times are no longer used. The two runs in
the table were made with nothing else running on the machine, checked at the
start, every 30 s during the run and at the end. What differed is in
[test/results/README.md](test/results/README.md).

The last row is the first run of the GitHub Actions workflow in this
repository ([run 48620691607](https://github.com/fjvbn2003/weedduet/actions/runs/48620691607),
the push of 0.1.0): the lint job passed and the scenarios job passed 28 of 28
checks. It is one run on a shared runner whose CPU count and memory the log
does not print, so its times are in its log and not in the tables below. The
badge above shows what the workflow does now.

Released under the [MIT No Attribution](LICENSE) license.

## Why not one SeaweedFS cluster across the two servers?

[The same upload with B stopped](test/results/conflict-repair.md#can-a-still-take-a-file-when-b-stops)
had different outcomes. A single SeaweedFS cluster with one master on A
and volume placement `001` could still read the existing file. It refused
the new upload when the second copy could not be placed. With two
independent sites, A accepted it and B received it after restart.
Run `make compare` to reproduce both cases. The native control waits for the
[first six writable volumes](https://github.com/seaweedfs/seaweedfs/blob/3.85/weed/topology/volume_growth.go#L50-L56)
in the pinned 3.85 test cluster to register on **both** servers. It then stops
B and checks every placement again. A matching first file alone can arrive
while other volumes are still being created. A timeout leaves the comparison
inconclusive. Only an explicit replication error and an absent path count as
a refused write.

If you need two copies before accepting an upload, the native policy
may be preferable. Plan separately for the single master's availability.
The independent sites can accept disconnected writes. Until sync catches
up a file can have only one copy. Conflicting edits need review.

## Quick start

Use two disposable nodes with synthetic data and dedicated test credentials.
[Install and roll back](https://github.com/fjvbn2003/duet-lab/blob/main/docs/deployment.md) covers the verified client bundle. Rolling the client back does not undo file changes.

Both servers need Podman (tested with 4.9.3 and 5.8.2) or
Docker (measured with 29.7.2), Python 3.6 or later (measured with 3.9), and
the SeaweedFS image. By default, the filer binds to loopback and S3 is
off. Substitute the addresses on your encrypted, private link below.
Allow only the peer through each firewall on TCP 8888 and 18888. Prepare
a data directory writable by the service account on each host.

Give `--peer` the other host's reserved private address. A container IP that changes after a restart is unsuitable.
If you use a name, test it from both workers during reconnection and [recheck earlier files](docs/operations.md#after-a-link-outage).

```sh
# on node-a
bin/weedduet up --peer 10.52.0.2 --data /srv/weedduet --node-id node-a \
  --publish 10.52.0.1:8888:8888 --publish 10.52.0.1:18888:18888
# on node-b
bin/weedduet up --peer 10.52.0.1 --data /srv/weedduet --node-id node-b \
  --publish 10.52.0.2:8888:8888 --publish 10.52.0.2:18888:18888

# from anywhere that reaches both filers
export WEEDDUET_A_URL=http://10.52.0.1:8888 WEEDDUET_B_URL=http://10.52.0.2:8888
bin/weedduet status
bin/weedduet verify --wait 60
```

```text
A http://127.0.0.1:18888       up, SeaweedFS 30GB 3.85 7d7e06681
B http://127.0.0.1:28888       up, SeaweedFS 30GB 3.85 7d7e06681
replication A -> B: ok, 56 ms
replication B -> A: ok, 59 ms
HEALTHY
A http://127.0.0.1:18888: 0 files   B http://127.0.0.1:28888: 0 files
IDENTICAL
```

(Output from the test rig on the arm64 Docker host, right after it started.
The rig publishes the two filers on local ports.)

The default runtime is Podman. For Docker pass `--runtime docker` or set
`WEEDDUET_RUNTIME=docker`.

Anyone who reaches the filer can modify and delete files. For clients,
[configure authenticated S3 access](docs/s3.md) and expose only port 8333
to them. Write access includes deletion. Keep the second gateway read-only
through an outage. See the [deployment examples](examples/README.md).

### Servers without internet access

On a machine that has the image and the same CPU architecture as the servers:

```sh
bin/weedduet bundle --out weedduet-bundle
```

```text
wrote weedduet-bundle: seaweedfs-3.85-amd64.tar (119 MB, linux/amd64), weedduet, bundle.json, SHA256SUMS
next: copy the directory to both servers and run `./weedduet load .` inside it
```

Carry the directory to each server, then:

```sh
cd weedduet-bundle
./weedduet load .       # checks SHA256SUMS, then podman load (or docker load)
./weedduet version      # image id and the SeaweedFS version that will run
```

`load` refuses a file that does not match `SHA256SUMS` and an image for
another CPU architecture. `bundle` does not pull: it saves the image this host
already has. The arm64 tar was 49 MB.

### Upgrading a node started by `up`

The running containers keep the script they were created with. On one node
at a time, run `down` and then `up` with the original options. The data stays.
Check that `status` reports `HEALTHY` before you continue with the other node.

### Started by systemd (rootless Podman)

After an upgrade, regenerate **both** units before reloading systemd.
A healthy filer alone does not show that replication is running.
Scenario `t08` started both services, copied a file in each direction
and verified identical trees on Ubuntu 24.04 with Podman 4.9.3 and
Rocky Linux 9.8 with Podman 5.8.2.

```sh
bin/weedduet quadlet --peer 10.52.0.2 --data /srv/weedduet --node-id node-a \
  --publish 10.52.0.1:8888:8888 --publish 10.52.0.1:18888:18888
systemctl --user daemon-reload
systemctl --user start weedduet weedduet-sync
loginctl enable-linger "$USER"     # without this the containers stop when you log out
```

## Monitor an existing pair

Use `check` for periodic, read-only monitoring of age of the two replicated heartbeats on both filers.
`status` attempts a real test write by default.

```sh
bin/weedduet check --json
bin/weedduet check --prometheus --max-age-seconds 30
```

A healthy check exits 0. A degraded check exits 1. The threshold above is an example.
Use `repair --dry-run --max-paths 50` to inspect a plan without even a marker write. Stop writers and review deletes before copying.

See the [operations guide](docs/operations.md) for metrics and recovery steps.

The [HAProxy example](docs/routing.md#haproxy) connects applications
only to A's filer. Recovery on both sides still requires operator approval
to resume traffic. The listening port has changed since the automatic
routing example. Block direct connections separately.

To try a partition on a disposable pair, run
`./duet-lab run seaweedfs --report replay.html` in [Duet Lab](https://github.com/fjvbn2003/duet-lab).

## Commands

| Command | What it does |
|---|---|
| `up --peer HOST` | Starts this node: one container with SeaweedFS, one that pulls the peer's changes and writes a heartbeat. `--dry-run` prints the two `run` lines. |
| `quadlet --peer HOST` | Writes the same two containers as Podman Quadlet units. |
| `s3-config --bucket NAME --access MODE --out FILE` | Generate a private key pair and policy for one bucket in a new file. |
| `s3-check --s3-config FILE --s3-access MODE` | Validate the file and access mode. Add `--probe IP:PORT` to check that anonymous listing is denied. |
| `down` | Removes the two containers and the anonymous volume of the sync container. The data volume or directory stays. |
| `check [--json] [--max-age-seconds N]` | Read-only replication checks. Also accepts `--prometheus`. |
| `serve --node a\|b [--s3 IP:PORT]` | Answers `/filer`, `/s3`, `/health` and `/state` over HTTP for a [load balancer](docs/routing.md). It writes one small file when there is no new heartbeat. |
| `forget-node NAME [--yes]` | Removes the heartbeat file of a [replaced or renamed node](docs/operations.md#replacing-a-server) from both filers. Without `--yes` it only checks. It refuses for a live node and while the link is cut. |
| `status` | Checks both filers, then writes a marker file on each node and times its arrival on the other. Exit 0 healthy, 1 degraded. |
| `verify [--wait N] [--path /dir] [--min-files N] [--read-data] [--max-bytes N] [--expect-sha256 HEX] [--summary]` | Compare listings or [read both copies and check a reviewed digest](docs/operations.md#compare-against-a-reviewed-record). Exit 0 for a match. Stop on any other result. |
| `restore-missing --path /dir --expect-sha256 HEX [--apply]` | Preview missing files against a trusted digest. Explicit apply requires all other writers to be stopped. |
| `repair [--dry-run] [--max-paths N] [--max-bytes N]` | Copies what is missing or older so both trees match. See below. |
| `version` | Prints the versions of weedduet, Python, the host, the runtime, the image (id, digest, platform) and the SeaweedFS inside it. No host name, no address. |
| `bundle [--out DIR]` | Saves the image, this script, `bundle.json` and `SHA256SUMS` into a directory. |
| `load DIR` | Checks a bundle's checksums and CPU architecture, then loads its image. |
| `--version` | Prints `weedduet 0.1.0`. |

`up` and `quadlet` take `--data` (named volume or host directory), `--publish`
(loopback 8888 and 18888 by default, plus 8333 when S3 is configured), `--network`, `--image`,
`--server-arg` / `--sync-arg` (passed to `weed server` / `weed filer.sync`),
`--node-id` and `--tick-seconds`. `up`, `down`, `version`, `bundle` and `load`
take `--runtime podman|docker`. Options are not saved. Give the same `--node-id`
at every `up`.

## What happens when both sides change the same path

Measured in `test/scenarios.sh` (t03): the link is cut, both sides are changed,
the link comes back. The table assumes readable source files. If the only
remaining file is unreadable, recover it from a verified backup.

| During the partition | After the link is back | After `weedduet repair` |
|---|---|---|
| A writes, B writes 2 s later | both have B's version | (nothing to do) |
| both write in the same second | **A keeps A's, B keeps B's** | both have the version with the larger checksum |
| A deletes, B updates later | **A has B's update, B has nothing** | both have B's update |
| A updates, B deletes later | **A has nothing, B has A's update** | both have A's update |
| both delete | gone on both | (nothing to do) |
| A creates a file, B a directory with the same name | **stays different** | reported, never touched: decide by hand |

When the surviving update is readable, it beats a delete. On a tie the same side wins wherever
`repair` runs. The modification time has one-second resolution and comes from
each node's clock: keep the clocks in sync (chrony). What clock skew does to
these rules was not measured.

A copy keeps the mode, the TTL, the headers and the object tags of its source. A file whose
metadata cannot be copied is [reported and left as it is](docs/operations.md#metadata-of-a-copied-file).

### repair is careful with deletes

A path present on only one side can mean a delayed copy, a pending
deletion or a conflict. The listing alone cannot tell you which.

1. Freeze writes and keep both versions. Review the direction, path and
   reason in `repair --dry-run`. A preview with copies to make returns 1.
   It skips marker writes, so a successful preview cannot establish that
   replication works.
2. Before applying changes, the tool tests both directions unless you
   pass `--force`. Paths still changing between scans stop the copy.
   `--max-paths` and `--max-bytes` limit the whole plan before it starts.
3. Copying can restore a deleted file or overwrite an existing one.
   File versus directory conflicts need a manual decision. Read the
   files on both sides and reconcile them with the application records.

## Failure scenarios

For the current partition test, run `test/scenarios.sh t01 t02` with fixed link addresses or
`make partition-names` with DNS. [Both require all 100 files](test/results/partition-rejoin.md).

These are nine scenarios from two earlier runs per host. [Logs](test/results/) and [host details](docs/scenarios.md)
describe the versions used then.

| Scenario | x86_64, Podman 5.8.2 | arm64, Docker 29.7.2 |
|---|---|---|
| t01 Normal operation: create, overwrite, delete, rename reach the other node | 3 to 4 ms | 14 to 16 ms |
| t01 A 20 MB file has the same SHA-256 on the other node | after 0.32 s and 0.31 s | after 0.6 s and 0.7 s |
| t02 Link cut, 50 different files written on each side | both sides kept accepting writes; identical 1.1 s (both runs) after the link came back | both sides kept accepting writes; identical 25.7 s and 24.6 s after the link came back |
| t03 Link cut, both sides change the same paths | as in the table above; `repair` leaves only the file-versus-directory path | same |
| t04 Node B stopped, A takes 200 writes and 20 deletes alone | A needed 0.8 s; B identical 22.7 s and 16.7 s after it was started again | A needed 2.7 s and 2.6 s; B identical 26.9 s and 26.8 s after it was started again |
| t05 The sync process killed in the middle of 300 writes | identical after it restarted | identical after it restarted |
| t06 Node B loses its disk and starts empty | `down` removed the containers and kept the data; then 586 files copied back, identical after 38.8 s; writes on the rebuilt B reach A | same; identical after 39.2 s and 39.5 s |
| t07 2000 small files written to A (8 writers) | written in 6.2 s and 6.1 s, identical on B 0.1 s after the last write | written in 7.7 s and 6.7 s, identical on B 0.3 s after the last write |
| t08 Node B run by systemd from the generated Quadlet units | both directions replicate, trees identical | skipped: Quadlet is a Podman feature |
| t09 `bundle`, `load`, and `load` of a changed tar | 119 MB tar; checksums verified; changed tar refused | 49 MB tar; checksums verified; changed tar refused |

Why t02 differs so much: after the link returns, replication resumes at the
sync's next reconnection attempt, and that attempt can be a moment or many
seconds away. In a separate probe on the Docker host, cuts of 2, 10, 30 and
60 s were followed by 1.3, 11.4, 4.3 and 0.3 s until both sides were identical;
in t02 it was 25.7 s and 24.6 s. On the Podman host only t02 was measured. Do not read the
two columns as Podman against Docker: the two hosts differ in almost
everything. Details are in [docs/scenarios.md](docs/scenarios.md).

## Known limitations

- **No quorum or automatic fencing.** Pause writes during a partition and
  review [which copies may be missing](#what-you-can-lose).
- **The losing write is not kept.** There is no conflict log. If you need the
  loser, take snapshots or keep versions in the application.
- **Deleted files can come back.** A delete on one side against an update on
  the other ends with the file present on both (after `repair`).
- **The other node's copy lags.** Milliseconds in normal operation. After a
  reconnect it took between 0.3 s and 26.4 s in the tests until both sides
  were identical again.
- **Still untested** — SeaweedFS newer than 3.85, multipart uploads, bucket versioning, files with TTL,
  SeaweedFS with `security.toml`, clock skew, trees larger than a few thousand
  files, files larger than 20 MB, rootless Docker, Podman on arm64,
  a bundle made with one runtime and loaded with
  the other.
- **A server that stays down stops its sync container too.** With `up`,
  replication resumes by itself after a short restart of the server. After a
  longer stop, [start the sync container again](docs/operations.md#when-the-server-container-restarts).
- **The filer is unauthenticated.** See [SECURITY.md](SECURITY.md) before
  exposing any port.
- Older tests sometimes killed `weed server` after 30 seconds. The current
  [stop procedure](docs/operations.md#did-seaweedfs-finish-shutting-down)
  allows 60 seconds and checks the server exit. Regenerate old units to pick up that change.

## Related

Two service nodes. No automatic promotion. Check the old writer is isolated before changing who can write.

[Two-VM trial](test/results/operations.md) · [S3 access and handoff](docs/s3.md)

[Restore drill](https://fjvbn2003.github.io/duet-lab/recovery.html?engine=seaweedfs) · [Compare alternatives](https://fjvbn2003.github.io/duet-lab/compare.html?tool=weedduet&lang=en) · [Tool guide](https://fjvbn2003.github.io/duet-lab/tools.html?tool=weedduet&lang=en) · [12 recovery cases](https://fjvbn2003.github.io/duet-lab/cases/)

Two-node tools in the same series: [pgduet](https://github.com/fjvbn2003/pgduet) (PostgreSQL) · [mariaduet](https://github.com/fjvbn2003/mariaduet) (MariaDB) · [valkeyduet](https://github.com/fjvbn2003/valkeyduet) (Valkey) · [clickduet](https://github.com/fjvbn2003/clickduet) (ClickHouse) · [etcdduet](https://github.com/fjvbn2003/etcdduet) (etcd) · [sqliteduet](https://github.com/fjvbn2003/sqliteduet) (SQLite) · [couchduet](https://github.com/fjvbn2003/couchduet) (CouchDB) · [natsduet](https://github.com/fjvbn2003/natsduet) (NATS JetStream) · [s3duet](https://github.com/fjvbn2003/s3duet) (S3) · [ociduet](https://github.com/fjvbn2003/ociduet) (OCI images) · [gitduet](https://github.com/fjvbn2003/gitduet) (Git). [Duet Lab](https://github.com/fjvbn2003/duet-lab) compares them and ships the offline kit.

[Report a problem or share a trial](https://github.com/fjvbn2003/weedduet/issues/new/choose) · [Branches](BRANCHING.md) · [Security](SECURITY.md)
