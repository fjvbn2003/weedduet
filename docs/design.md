# Design notes

## The shape

```
        node A                                   node B
 +---------------------+                 +---------------------+
 | weedduet            |  8888 / 18888   | weedduet            |
 |  weed server        |<--------------->|  weed server        |
 |  master volume      |                 |  master volume      |
 |  filer  optional S3 |                 |  filer  optional S3 |
 +---------------------+                 +---------------------+
 | weedduet-sync       |                 | weedduet-sync       |
 |  filer.sync B -> A  |                 |  filer.sync A -> B  |
 |  heartbeat writer   |                 |  heartbeat writer   |
 +---------------------+                 +---------------------+
```

Two complete, independent SeaweedFS clusters of one node each. Nothing is
shared: not a master, not a volume, not a metadata store. Each node runs a
second container that shares the first one's network namespace and pulls the
peer's changes into the local filer:

```
weed filer.sync -a PEER:8888 -b localhost:8888 -isActivePassive -a.filerProxy -b.filerProxy
```

### Why each node pulls

`weed filer.sync -a A -b B` without `-isActivePassive` syncs both directions
from one process. That process would have to live on one of the two nodes, and
the pair would then depend on that node for both directions. With one pulling
process per node the two nodes are symmetric: whichever node is alive runs the
half that matters to it.

Loops are prevented by SeaweedFS itself: every change carries the signatures
of the filers it has passed through, and `filer.sync` skips a change that
already carries the target's signature.

### Why `-a.filerProxy -b.filerProxy`

Without them `filer.sync` reads file chunks from the source's volume server
and writes them to the target's volume server, so the volume ports and the
addresses the masters advertise would have to be reachable across the link.
With them the chunks are relayed by the two filers and only the filer's HTTP
port (8888) and gRPC port (18888) cross the link. That is also why
`weed server` can run with `-ip=localhost`: nothing outside the container needs
a volume server address. The test rig runs exactly this configuration, so the
scenarios would fail if a chunk needed a direct volume connection.

### Why a heartbeat

Seen with SeaweedFS 3.85 on the x86_64 Podman host: a `filer.sync` that
reconnected and asked the source for older changes received nothing until the
next change happened on the source. In one probe, 200 files written while
node B was down had not arrived 25 s after B was back; after one ordinary
write on A all 200 were there at the next look, one second later. In another
probe nothing had arrived after 3.5 minutes. A node that comes back to a quiet
peer would stay behind until somebody writes.

So the sync container also runs a loop that writes a small file,
`/.weedduet/tick/tick-<node>`, to the local filer every 5 seconds
(`--tick-seconds`). That write is the "next change". With it, the same
situation is scenario t04, which passed in every run on both test hosts; the
measured times are in [scenarios.md](scenarios.md).

On the arm64 Docker host the same probe without a heartbeat did not show the
problem (all 200 files arrived within 5 s, twice). We do not know which
difference between the two hosts matters, so the heartbeat stays on
everywhere. Whether newer SeaweedFS versions still need it has not been
measured. What the heartbeat costs (one small write per node every 5 s in the
filer's metadata log) has not been measured either.

## Who wins

`filer.sync` applies a change from the peer like this (SeaweedFS 3.85,
`weed/replication/sink/filersink/filer_sink.go`):

- create: skipped if the local entry has the same ETag, or a modification
  time that is the same or later;
- update: skipped if the local entry's modification time is later;
- delete: always applied.

Modification times are whole seconds. That gives the table in the README:
later write wins; a tie leaves each side with its own version; a delete
crossing an update leaves the file on exactly one side. weedduet does not
change these rules. It adds `verify` to find what they leave behind and
`repair` to settle it the same way every time: an existing file beats a
missing one, the later modification time beats the earlier, and on a tie the
larger content signature wins.

## verify

Each directory must return its own `Path`, a consistent `EmptyFolder`,
an explicit `ShouldDisplayLoadMore` and the final child's name as
`LastFileName` on nonempty pages. The root also accepts an empty `Path`
from [SeaweedFS 3.85](https://github.com/seaweedfs/seaweedfs/tree/3.85/weed/server).
Duplicate JSON fields, duplicate or non-child paths, redirects and
unexpected responses invalidate the walk. The comparison is limited to
entries the servers actually disclose.

For a successful full read, hash the ASCII line `weedduet-tree-v1`,
then a JSON array `["root",scope]`, then, in Unicode path order, one array
`[kind,absolute_path,byte_count,file_sha256]` per entry. Every line including
the last ends in LF. Use Python `json.dumps` with `ensure_ascii=True` and
`separators=(",",":")`. Normalize the root by dropping a trailing slash
except at `/`. A `dir` record uses zero bytes and an empty hash string.
A `file` record uses its SHA-256 in lowercase hex. The digest excludes
modification times, access control and the local paths described below.

The comparison walks the filer's paginated JSON listings. It compares
size and content signature, using the filer's MD5, ordered chunk ETags or
a SHA-256 digest of inline content. An empty file may have no checksum.
The walker rejects malformed metadata, missing signatures on nonempty files
and repeated or stalled pages. An explicit directory missing on both
filers is an error. Missing on only one side, the directory itself is
included even if it is empty. The tool excludes `/topics/.system/` and
`/.weedduet/`, which hold local change logs, heartbeats and test markers.
SeaweedFS 3.85 [stores the filer log below /topics/.system/log](https://github.com/seaweedfs/seaweedfs/blob/3.85/weed/filer/topics.go).
One side may create the parent first. On a whole-tree scan, if only one
filer has `/topics` and its only child is the `.system` directory, omit
that parent from the difference and the repair plan. Keep walking every
other topic and reporting empty directories, explicit scopes and kind
conflicts. A plain empty `/topics` without the local log is still compared.

A repair preview skips the write probes. With a real repair the tool checks
both directions unless `--force` is set. It compares twice and refuses a
changing plan. `--max-paths` counts the directories and files to copy in
both directions together. The tool downloads each file into a temporary
file, checks its expected size and any available whole-file digest, then
uploads it. A failure can leave previously copied paths in place.
Keep writers paused and verify afterwards. See the [runbook](operations.md).

## bundle and load

The servers this tool is written for often have no route to a registry.
`weedduet bundle` therefore writes one directory to carry over:

| File | What it is |
|---|---|
| `seaweedfs-3.85-<arch>.tar` | the image, written by `podman save` or `docker save` |
| `weedduet` | a copy of the script that made the bundle |
| `bundle.json` | image reference, image id, repo digests, platform, the runtime that saved it, the time |
| `SHA256SUMS` | SHA-256 of the three files above, in the format `sha256sum -c` reads |

`bundle` does not pull. It saves the image as this host has it and stops with
a message if the image is not there, so what is carried is what was looked at.

`weedduet load DIR` does three things in this order and stops at the first
that fails:

1. recomputes every checksum in `SHA256SUMS` (a file name with a path in it
   is refused);
2. compares the platform recorded in `bundle.json` with the architecture the
   local runtime reports and refuses a mismatch (`--force` overrides). What
   the runtimes themselves do with an image for another architecture was not
   measured;
3. runs `podman load` or `docker load` and checks that the image is listed.

The checksums detect a damaged or altered copy. They do not prove origin: the
file that holds them travels in the same directory.

The image id is only comparable within one runtime. On the two test hosts the
same tag showed up as `sha256:44f6b5f2...` under Podman (the digest of the
image config, amd64) and as `sha256:49312939...` under Docker with the
containerd image store (the digest of the multi-platform index). `load` prints
the id it sees and, when it differs from the recorded one, says so without
failing.

Loading a bundle made with Docker into Podman, or the other way round, has
not been measured. Neither has a bundle for a CPU architecture other than the
one of the machine that made it.

## Podman and Docker

The tool builds the same two containers for both. Three places differ:

- `down`: `podman rm -f -v -t 30` stops and removes in one step. Docker's `rm`
  has no `-t` (Docker 29.7.2 answers "unknown shorthand flag: 't'" and
  removes nothing), so with Docker it is `docker stop -t 30`, then
  `docker rm -f -v`. The `-v` is there because the image declares
  `VOLUME /data`: the sync container, which mounts nothing on `/data`, gets an
  anonymous volume from the runtime, and without `-v` every `up` and `down`
  left one behind (53 of them had piled up on the Podman test host). `-v`
  does not remove a named volume or a host directory, which t06 checks.
- `quadlet` is a Podman feature. With Docker, `up` starts the containers with
  `--restart always` and the Docker daemon brings them back after a reboot
  (the reboot itself was not part of the measured scenarios).
- The sync container joins the server's network namespace. A restarted server
  container gets a new one, and `weed filer.sync` retries in the dead one
  without exiting. With `up`, the heartbeat loop therefore counts heartbeats
  that could not be copied while nothing listened on port 8888. At six in a
  row it stops PID 1 of the sync container and the restart policy joins the
  new namespace. With `--tick-seconds` below 5 it takes more of them, so that
  the wait stays about 30 s. With six heartbeats of 1 s, a 12 s stop of the
  server left the sync container stopped. A copy that fails on a listening
  filer, on a full disk for example, does not count. If the server container
  is not running when the sync exits, Docker 29.7.2 leaves the sync container
  stopped with "cannot join network namespace of a non running container".
  Quadlet units have no such loop because `PartOf=` restarts the sync service.
- A network with a fixed address is written `--network name:ip=ADDR` for
  Podman and `--network name=NAME,ip=ADDR` for Docker. Only the test rig
  needs this.

## What weedduet deliberately does not do

- Elect anything, fence anything, or move a virtual IP.
- Keep the losing side of a conflict.
- Delete files during `repair`.
- Pull images. `bundle` stops if the image is not on the host.
