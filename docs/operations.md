# Operating weedduet

[Rolling reboot on two guests](../test/results/operations.md#rolling-reboot) · [Observations](../test/results/rolling-reboot.json)

[한국어](operations.ko.md) · [Quick start](../README.md#quick-start) · [Security](../SECURITY.md) · [S3 access and handoff](s3.md) · [Load balancers](routing.md)

## Is replication healthy?

Set `WEEDDUET_A_URL` and `WEEDDUET_B_URL` or pass `--a` and `--b`. Use separate filer addresses such as `http://a:8888` and `http://b:8888` on a trusted private network.

```sh
bin/weedduet check --json --timeout 5
bin/weedduet check --prometheus --max-age-seconds 30
```

`check` reads existing state. Use `status` when an actual test write is acceptable. Run `verify` separately to compare data. It can be expensive. Plan for a quiet interval.

| Signal | Interpretation |
| --- | --- |
| Exit 0 | The probe passed with the chosen threshold. |
| Exit 1 | Inspect the fault list. A valid degraded report is useful monitoring data. |
| Other exit, missing or invalid report | Treat monitoring as failed and inspect the configuration, permissions and runtime. |
| JSON schema 1 | `tool`, `healthy`, `nodes` (`a`, `b`), `reasons` and numeric `metrics`. Missing measurements are unknown. |
| Prometheus | `duet_healthy{tool="weedduet"}` is 1 or 0. `duet_node_up` records probe responses. `duet_fault` appears only for active reasons. Tool measurements start with `duet_weedduet_`. |

The threshold above is an example. `--timeout` accepts 1 to 999 seconds per probe, default 5. Use a separate deadline for the whole command. A missing response can also mean that the probe lacks access.

The probe lists `/.weedduet/tick/` on both filers and requires the same two distinct source names. Set different `--node-id` values during setup. Both filers can answer HTTP while synchronization is stuck. For any other list the reason is `heartbeat_sources`. The text output and `status` then name the sources. See [Replacing a server](#replacing-a-server).

- `heartbeat_age_seconds` measures the oldest of the four observations. The default ceiling is 30 seconds. Leave room for your tick interval, clock error and ordinary transfer time.
- More than five seconds into the future is a `clock_skew` fault. Keep both servers and the observer synchronized.
- The check reads only existing marker metadata. Two aliases of the same server can look healthy. Use independent addresses and confirm both directions with `status` when a write is appropriate.

A healthy heartbeat cannot rule out older transfer gaps. Look for `replicate entry chunks` in each
pull worker's logs, then [read the files against a reviewed inventory](#compare-against-a-reviewed-record).
In one [controlled exercise](../test/results/partial-transfer.md), 28 files were missing while the
heartbeats were fresh. Retain both copies and block writes until the discrepancy is explained.

## After a link outage

Keep both sites. Stop application writes and both pull workers before reconciling a closed directory. Preserve the logs and the client record. Do not replace a volume to fix a missing file.

1. Check the peer address from each worker's network. If the worker uses a name, check resolution as well as the HTTP and gRPC ports. In [one Podman run](../test/results/partition-rejoin.md), A missed 19 files even though it could fetch later ones. Each missing path had a name lookup error.
2. Use [full reads and an independent digest](#compare-against-a-reviewed-record). A successful probe today cannot verify a file accepted yesterday. If a deletion or overwrite is unexplained, stop.
3. Check the [copy preview](#restore-only-missing-files). After any approved recovery, resume synchronization with writes still blocked. Check the same directory against the same record. An operator decides when to reopen writes.

On a private network with reserved addresses, give `--peer` the other server's stable address. Confirm the address still belongs to that server. Never pin a transient container address. Changing the address does not backfill an earlier gap.

## Collect from a scheduler

With [Duet Lab](https://github.com/fjvbn2003/duet-lab) checked out alongside this repository, run the following once a minute as the same operator. Use a private writable directory already configured in node_exporter and readable by the exporter.

```sh
../duet-lab/duet-lab collect --pair west --directory /var/lib/node_exporter/textfile_collector \
  bin/weedduet --max-age-seconds 30
```

[Collector setup and alert rules](https://github.com/fjvbn2003/duet-lab/tree/main/monitoring) cover failed probes, missing files and stale samples. Treat an alert as a request to investigate. Never automate a role change or repair from this signal.

## Recovery checklist

The CLI serializes local changes for one OS account and container name. A repair uses the normalized filer addresses as its local lock key. Other machines or aliases can still race. Coordinate across sites before acting. Retain independent backups and record both nodes' roles and the last application writes you can confirm.

1. Inspect the two filer and `filer.sync` logs, heartbeat sources, clocks, free space and the HTTP and gRPC paths between sites. A recent heartbeat can arrive before a large file.
2. Pause writers, including S3 clients. Save independent copies of both versions. Let replication settle. Compare a user directory and review the preview, including paths present on only one side.
3. A preview does no marker writes and exits 1 if work remains. The real repair tests both directions with a marker and compares twice. A changed difference or a plan above the limit stops the copy. File versus directory conflicts need a human decision.
4. Only remove `--dry-run` after review. Repair copies missing files in either direction, so a delete can be undone. By default it picks the newer modification time, then the larger signature on ties. Use `--prefer a` or `--prefer b` only when that choice applies to every conflicting file in scope. Check again after writing.

```sh
bin/weedduet verify --path /documents --wait 60
bin/weedduet repair --path /documents --dry-run --max-paths 50
```

Checksums come from filer metadata. Copying checks the length and, when available, a whole-file MD5 or inline digest. Chunk tags alone do not verify a same-size change during transfer. Leave space on the observer for the largest file. ACLs, bucket policies and version history need their own recovery plan.

### Metadata of a copied file

`repair` and `restore-missing` copy the body with the content type, the mode,
the TTL, `Seaweed-*` and `x-amz-meta-*` headers, S3 object tags, the storage
class, `Cache-Control`, `Content-Disposition`, `Content-Encoding` and
`Expires`. A missing directory gets the mode of the original.

Before a copy the tool checks that a PUT can store all of this. If not, it
leaves that file as it is. `filer.sync` or the next repair would carry the
poorer copy back to the complete one. After each copy it compares the
metadata of both files and reports a difference as a failure.

These files are refused:

- a file whose owner or group is not the user that the target filer runs
  as, such as a file written through a mount by another user
- a symbolic link, a header that an HTTP request cannot carry, an object tag
  with `&` or `=`, or a TTL that is not a count up to 255 with one unit

`repair --dry-run` marks them with `cannot copy`, and `repair` copies the
rest. `restore-missing` lists them with `CANNOT COPY` and copies nothing.
Upload such a file by hand, to both sites while the sync is stopped. Then
run the command again.

TTL:

- The TTL of a new copy starts again. When the original has expired, a
  repair before the end of the copy would bring the file back.
- Overwriting a file keeps its old creation time, and SeaweedFS 3.85 counts
  the TTL from there. `repair` refuses the copy if it would expire at once
  or earlier than the source by more than a tenth of the TTL. Save the
  version you want, delete the path on both sites and upload it again.
- In a test with 3.85, `filer.sync` did not carry the TTL of a new file to
  the other site. A file restored from that site has no TTL.

Other limits:

- A new directory gets the mode only. If the original has another owner, a
  content type or headers, the tool creates the directory and reports what
  differs. The next run does not report it again. An empty folder made
  through S3 has a content type: create it on the other site through S3.
- The upload ID of a multipart upload is not copied.
- Python refuses an HTTP response with more than 100 headers or a header
  over 64 KiB. Such a file cannot be read, and the preview of `repair` does
  not show it.

## Rehearse first

Run `./duet-lab run seaweedfs --report report.html` inside [Duet Lab](https://github.com/fjvbn2003/duet-lab) to see a disposable pair disconnect, disagree and converge. This rehearsal creates its own Docker containers and uses no production addresses.

## Stopping and restarting a node

Stop application writes and block direct connections first. With the
[operator-controlled proxy](routing.md#haproxy), issue `duet hold` and
verify that existing sessions have ended. Stopping `serve` first could
redirect clients to B under the old automatic configuration. Reopen only
after checking both servers and comparing the files to the approved list.

`down` checks the name and container layout, stops by ID and only removes a
stopped container. It accepts an absent container. A failed runtime query
or an unconfirmed stop returns an error. Do not move traffic on the strength
of a failed stop. Isolate existing writers and check the runtime and service
manager before continuing.

Use `systemctl --user` for systemd-managed services. Coordinate restarts
with the service manager so it cannot recreate a container while the CLI is
working on it. Run `systemctl --user daemon-reload` after replacing a unit.

### Did SeaweedFS finish shutting down?

On both [test hosts](../test/results/ubuntu/quadlet-start.json), `systemctl --user stop`
returned zero, but the server exited with **137**. The journal explained why.
Podman sent SIGKILL after ten seconds. The service still had time left on
its own timer.

![Podman now allows 60 seconds instead of 10. The systemd limit went from 60 to 90 seconds.](stop-windows.svg)

We [timed the stop command](../test/results/ubuntu/quadlet-start.json) twice
per host with the server running on its own. It took 29.3 and 10.4 seconds on
A, 15.3 and 12.4 seconds on B. We could still read the file for order 42
after restarting each server.

With sync enabled, we rebooted each guest in turn and measured another stop.
A took 10.6 seconds. **B took 47.4 seconds.** Both servers exited with code 0.
Before scheduling maintenance, time a stop with a similar data set and I/O load.

Check this **before** starting the service again. Use the name from your
`.container` file in place of `weedduet`.

```sh
systemctl --user show weedduet.service -p ActiveState -p Result -p ExecMainStatus
journalctl --user -b -u weedduet.service --no-pager -n 60
```

Look for `ActiveState=inactive`, `Result=success` and `ExecMainStatus=0`.
If you see `137`, save the journal and check for a stop timeout or a
memory limit. The number alone won’t tell you which. Quadlet may already
have removed the container. Keep writes closed and compare the two files
with the last acknowledged copy before planning a repair.

New units give [Podman](https://docs.podman.io/en/v4.9.3/markdown/podman-run.1.html#stop-timeout-seconds)
60 seconds to stop the server and systemd 90 seconds for the stop job.
Regenerate both units during a maintenance window. Replacing the CLI alone
leaves the old timers in place.

For containers started with `up`, `down` allows 30 seconds for sync and 60
for the server. If it finds a server with exit 137 or `OOMKilled=true`, it
returns 1 and keeps the container, even on a second attempt. Save the
container ID, mount details and logs. Check which data belongs to this node
before removing anything. A different server called `weedduet-sync` is
never a valid substitute for the sync process.

### The sync service keeps restarting just after boot

Read the counter with `systemctl --user show weedduet-sync.service -p NRestarts`.
Our [journal counts](../test/results/ubuntu/quadlet-start.json) showed five restarts
on A and four on B. Each time, the local filer refused a
`GetFilerConfiguration` call before sync could reach the peer.

Both `up` and newly generated Quadlet units now check ports 8888 and 18888 on
`127.0.0.1` in the shared network namespace before starting sync. A failed check
adds a two-second pause, up to 30 pauses plus the checks themselves. If the
image has no `nc` or the wait runs out, `weed filer.sync` starts so its own
diagnostics can reach the logs. Heartbeats begin only after this wait.

We [rebooted B, then A](../test/results/ubuntu/rolling-reboot.json) again.
Neither journal showed a refused local connection or a sync restart. After reading the new boot
ID over SSH, we started the file check. **The last two columns share a start time.**

| VM rebooted | Reboot prep to SSH | Old value on both | New value verified |
| --- | ---: | ---: | ---: |
| B | 166.1 s | 108.4 s (`v2`) | 109.5 s (`v3`) |
| A | 41.6 s | 25.5 s (`v3`) | 25.9 s (`v4`) |

We waited for the health check to pass before reading from both guests.
For B, the 108.4 s includes that wait and the read. The file might have
been readable sooner.

An open port tells you little about replication. Check both directions
with `check --json`, then compare the files you need with `verify`.

## When the server container restarts

The sync container shares the network of the server container. If the server
process exits and the runtime restarts that container, it gets a new network
and the sync container is left in the old one. The sync container started by
`up` checks its local filer at every heartbeat. After about 30 seconds of
failures it exits and the restart policy starts it in the new network. With
`--tick-seconds` above 5 it waits for six failures, which takes longer.
`check` reports `heartbeat_stale` or an unavailable node in the meantime.

Docker does not retry a sync container that exits while the server container
is stopped. After a longer stop, a crash loop or a reboot, check that both
containers are running. If the sync container is not, start it once the filer
answers, then confirm both directions.

```sh
docker restart weedduet-sync
bin/weedduet check
```

The same command recovers a node created by a version without this check.
Quadlet units restart the sync service with the server.

### Podman reports a dependent container after reboot

On Ubuntu 24.04 with rootless Podman 4.9.3, we found the server in `created`
and `weedduet-sync` in `exited`. The stopped sync still referred to the old
server's network. Podman refused to replace the server. Both services had
passed a normal restart before we rebooted the host.

Keep writes isolated. Run these checks as the service account. Use the names
you set when generating the units.

```sh
systemctl --user status weedduet.service weedduet-sync.service
journalctl --user -b -u weedduet.service -u weedduet-sync.service
podman --remote=false ps -a --format '{{.Names}} {{.Status}}'
bin/weedduet quadlet-check --name weedduet
```

The last command checks whether the names are clear for a **start**. It does
not stop or remove anything. A running service fails this check by design.
Use `check --json` to monitor an active pair.

When you generate **both** units with this version, the server's `ExecStartPre`
runs `quadlet-check --remove-stopped-sync`. It can remove a stopped sync by
its full container ID only when both stopped containers have the expected
roles, unit labels, commands and image, and the sync has no mounts and depends
on this exact server. The sync shares the server's network. It needs no
storage, so its unit [ignores image volumes](https://docs.podman.io/en/v4.9.3/markdown/podman-run.1.html).
The check never removes the server or passes force or volume deletion flags to
[Podman](https://docs.podman.io/en/v4.9.3/markdown/podman-rm.1.html).

Keep the generating CLI and Python interpreter at their original paths.
Reserve both names for one service account and avoid concurrent runtime changes.
Older units lack the role labels. If old containers remain, **stop here**.
Save the journal and inspect the data mounts and both owners. Arrange a
supervised stop with the original units and preserve the volumes. Once the
names are free, regenerate both files with the original storage and peer
settings, reload systemd and start both units. Confirm both heartbeat sources
and compare the trees with writers paused before restoring traffic.

## Replacing a server

Each node writes its heartbeat to `/.weedduet/tick/tick-NODE-ID`, and that file
is replicated. `up` does not save its options. Without `--node-id` the name is
the host name.

Start the new server with the `--node-id` of the old one. The pair then has two
heartbeat files again and nothing else is needed.

With another name the old file stays on both filers. `check` and `/health` of
`serve` report `heartbeat_sources` until it is removed, and they give no
heartbeat age in the meantime. The same happens on one host when `--node-id` is
left out or changed at a later `up`. `up` prints a note when its data has
heartbeats of two other names.

```text
$ bin/weedduet check
DEGRADED heartbeat_sources
3 heartbeat sources: a, b (old, 65 s), b2. A replaced or renamed node leaves its old name behind, see `weedduet forget-node`
```

Remove the old name with both nodes running:

```sh
bin/weedduet forget-node b          # lists the files and checks, changes nothing, exit 1
bin/weedduet forget-node b --yes    # removes tick-b on both filers
bin/weedduet check
```

`forget-node` deletes this one file and nothing else. It waits up to 30 seconds
(`--wait`) for new heartbeats of two other nodes, and each of them has to reach
both filers. It refuses in these cases:

- A filer does not answer.
- The named node wrote a heartbeat in the last 60 seconds, or its file changes
  during the wait.
- The link is cut. Each filer then gets the heartbeats of its own node only.
- One of the two nodes is down. An old heartbeat alone does not show that a
  server is gone for good, so `check` keeps reporting it.

With `--tick-seconds` above 20 set a longer `--wait`. If the command stops after
the first filer, run it again. When the removal has already been replicated, it
says that there is no such file.

## Comparing topics

If just one filer has written its first local metadata log, the directory
`/topics` may exist only on that side. A root comparison excludes the
parent only if the entire listing contains just the `.system` directory.
To check for the parent itself, use `verify --path /topics`. A user topic
or a conflicting file is still visible in a root comparison. Never copy
the filer's internal log to resolve a difference.

## Verify the actual files

A successful directory listing alone cannot prove recoverability. During
a [delete/update conflict](https://github.com/fjvbn2003/weedduet/actions/runs/49349069315)
on SeaweedFS 3.85, one entry advertised nine bytes but returned an empty
HTTP 200 response. The other filer returned 404. No copy was safe.

1. Pause client writes on both sides and prevent the old writer from returning.
2. Read the full contents of a bounded directory. The default budget is
   1 GiB summed across both listings. Increase it explicitly or split the scan.
3. Review `unreadable_a`, `unreadable_b`, missing entries and conflicting
   contents. Check volume health and your backup. Never use an empty response
   as a replacement for a missing file.
4. Restore a known version to a separate path first. Compare it against the
   application's expected hash and get operator approval before copying.
   Recheck both trees after settling and before reopening one writer.

```sh
bin/weedduet verify --path /documents --read-data --max-bytes 1073741824 --json
bin/weedduet repair --path /documents --dry-run --max-paths 20 --max-bytes 8388608
```

Full reads compare SHA-256 of both bodies and validate the size and available
filer checksums. Chunk tags alone cannot authenticate content. A changed
listing invalidates the scan. This is a sequential observation and requires
quiet writers. Identical damage on both sides may need an independent hash
to detect it. The byte budget covers listed payload sizes. Protocol overhead
and the extra byte used to detect oversized responses are outside it.
A live repair checks the planned byte and path totals before data copies.
It can run replication probes and successful earlier copies can remain if a
later source fails. Inspect a fresh preview before retrying.

## Compare against a reviewed record

If both servers lose the same file, comparing them can still succeed.
While clients are stopped, verify the manifest against independent
application receipts. Pick a meaningful minimum for your collection
(100 is only an example). The minimum counts files, including empty
files. Directories do not count.

```sh
bin/weedduet verify --path /documents --min-files 100 --read-data --summary --json
```

Keep the `tree_sha256` from a successful, reviewed run in a protected
record outside both servers with the directory, expected count and
recovery point. Retain an independent copy of the files. For a restore
of that exact point, set `REVIEWED_SHA256` from that record. Never use a
digest calculated from the suspect restore as its own reference.

```sh
bin/weedduet verify --path /documents --min-files 100 --read-data \
  --summary --json --expect-sha256 "${REVIEWED_SHA256:?}"
```

The 64 lowercase hex digits bind the directory, paths, empty directories,
file lengths and file bytes after [local exclusions](design.md#verify).
A legitimate change requires a new review. Permissions, bucket policies,
retention, timestamps and historical versions require separate checks.
A digest cannot restore bytes or prove that a record is the latest one.
`--summary` reports counts instead of names, including with `--json`.
A digest can still identify a known data set. Keep reports private.

On exit 1, look for conflicting, unreadable or changing files, the read
budget or `tree_mismatch`. Exit 2 includes `below_min_files` on a matching
short tree, unavailable listings, an ambiguous endpoint or invalid input.
Stop on either. A timeout on `--wait` limits polling for listing equality
and minimum count. The full read and network operations take additional time.

Use direct routes to separate Filers, without HTTP redirects. If two
names use the same port, overlapping DNS answers or failed resolution
prevent verification. Different ports or proxy addresses can still reach
the same store. Confirm both backends, bypass proxies and check inventory
independently before relying on the result.

[See the same overwrite on both sides](../test/results/verify-scope.md).

## Restore only missing files

Use `restore-missing` when you can independently identify **the entire
intended tree** at one recovery point. Both sites must contain the same
directories. Each expected file must survive somewhere. Pause application
writes and deletes and stop any other writers, including synchronization
jobs that might change this directory. Preserve both originals. A missing
file may be an intentional deletion.

Get `REVIEWED_SHA256` from the reviewed record above. Alternatively, for
an immutable, trusted local source of truth, compute it without contacting
either site. This example reads up to 512 MiB of local files.

```sh
python3 examples/review_tree.py /mnt/approved/documents \
  --path /documents --min-files 100 --max-bytes 536870912
```

The [offline reader](../examples/review_tree.py) checks regular files,
directories and a second metadata pass. It rejects links to other paths
(symbolic links), special files and weedduet's internal paths. Use a
trusted parent directory and a frozen POSIX snapshot. Verify the identity
and age of this backup against current application receipts. Using a
reference from before an authorized deletion can resurrect that file.

Preview with the approved digest. Read the listed directions and names
locally. Exit 1 may mean work is pending **or** validation failed. Check
the output. Never turn exit 1 into an automatic retry with `--apply`.

```sh
bin/weedduet restore-missing --path /documents \
  --expect-sha256 "$REVIEWED_SHA256" --max-paths 30
```

The preview reads the contents and checks the combined tree against the
digest. It stops on conflicting contents, an unreadable file, a missing
directory, a different set of files or a changing listing. The default
limits allow 100 missing files and 1 GiB for two complete copies together.
The byte limit describes stored data. Network traffic can be larger because
files are rechecked. After a human approves the recovery and confirms
that other writers are stopped, repeat the same command with `--apply`.

```sh
bin/weedduet restore-missing --path /documents \
  --expect-sha256 "$REVIEWED_SHA256" --max-paths 30 --apply
bin/weedduet verify --path /documents --read-data --min-files 100 \
  --expect-sha256 "$REVIEWED_SHA256" --summary
```

The tool checks staged bytes and requires HTTP 404 at the destination
before each PUT. It sends `If-None-Match: *`. Do **not** rely on atomic
create-only behavior from the [Filer API](https://github.com/seaweedfs/seaweedfs/wiki/Filer-Server-API).
A writer could still race the check. It reads back each restored file,
then rechecks both full trees. Exit 0 means both matched at the check.
If a step fails, earlier copies may remain or the outcome of the last
write may be unknown. Keep the freeze, inspect both sides and preview
again. Restart synchronization under observation, verify again and only
then return traffic. File permissions, versions, bucket policies, object
metadata and deletion history are outside the digest. A restored file gets
[the metadata of the surviving copy](#metadata-of-a-copied-file).

See [the 27-file recovery test](../test/results/restore-missing.md).
