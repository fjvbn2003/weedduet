# Operating weedduet

[Rolling reboot on two guests](../test/results/operations.md#rolling-reboot) · [Observations](../test/results/rolling-reboot.json)

[한국어](operations.ko.md) · [Quick start](../README.md#quick-start) · [Security](../SECURITY.md) · [S3 access and handoff](s3.md)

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

The probe lists `/.weedduet/tick/` on both filers and requires the same two distinct source names. Set different `--node-id` values during setup. Both filers can answer HTTP while synchronization is stuck.

- `heartbeat_age_seconds` measures the oldest of the four observations. The default ceiling is 30 seconds. Leave room for your tick interval, clock error and ordinary transfer time.
- More than five seconds into the future is a `clock_skew` fault. Keep both servers and the observer synchronized.
- The check reads only existing marker metadata. Two aliases of the same server can look healthy. Use independent addresses and confirm both directions with `status` when a write is appropriate.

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

Checksums come from filer metadata. Copying checks the length and, when available, a whole-file MD5 or inline digest. Chunk tags alone do not verify a same-size change during transfer. Leave space on the observer for the largest file. ACLs, version history and S3 metadata need their own recovery plan.

## Rehearse first

Run `./duet-lab run seaweedfs --report report.html` inside [Duet Lab](https://github.com/fjvbn2003/duet-lab) to see a disposable pair disconnect, disagree and converge. This rehearsal creates its own Docker containers and uses no production addresses.

## Stopping and restarting a node

`down` checks the name and container layout, stops by ID and only removes a
stopped container. It accepts an absent container. A failed runtime query
or an unconfirmed stop returns an error. Do not move traffic on the strength
of a failed stop. Isolate existing writers and check the runtime and service
manager before continuing.

Use `systemctl --user` for systemd-managed services. Coordinate restarts
with the service manager so it cannot recreate a container while the CLI is
working on it. Run `systemctl --user daemon-reload` after replacing a unit.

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
