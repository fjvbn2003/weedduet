# Sending clients to one of the two nodes

[한국어](routing.ko.md) · [Monitoring and recovery](operations.md) · [S3 access and handoff](s3.md) · [Overview](../README.md)

`weedduet serve` answers HTTP health checks about one node, so that a load
balancer knows whether that node can store files. It never starts, stops or
repairs anything.

## One active node

Both filers accept writes. The [HAProxy example](#haproxy) admits clients
only to the approved server. A cut link interrupts application access. Any
client that can reach the filer directly can bypass this control.

> - **The other node may show older files.** It pulls changes after the first
>   node has acknowledged them. After a move, files can be missing or old until
>   the first node is back and has sent them. If its disk is lost, they stay lost.
> - **The last write to a path wins, on both nodes, and the other version is not
>   kept.** Two clients that write the same path through different nodes lose one
>   of the two writes. [What happens in detail](../README.md#what-happens-when-both-sides-change-the-same-path).
> - **Routing is not fencing.** A 503 stops new connections at the balancer. A
>   client that knows the address of a filer can still write there.
> - **A frozen node can finish an old write later.** In the test below a client
>   gave up on a write to the frozen node A, and a newer version was then written
>   on B. When A continued it completed the old write, and the old content replaced
>   the newer file on B. If a node hangs, kill it before you rely on the other one,
>   and read the files that were written around that time.
> - An answer is about `--interval` old, and never older than `--stale-after`.

## Start it

Run one `serve` on each server. `--node` says which of the two filers is the one
on this server. The addresses are those of `check`.

```sh
export WEEDDUET_A_URL=http://192.0.2.11:8888 WEEDDUET_B_URL=http://192.0.2.12:8888
bin/weedduet serve --node a                              # answers on 127.0.0.1:8889
bin/weedduet serve --node a --listen 192.0.2.11:8889     # for a balancer on another host
curl -i http://127.0.0.1:8889/filer
```

There is no login and no TLS. Anyone who reaches the port can read the state.
Use loopback or a private address and let the firewall admit the balancer only.
An IPv6 address goes in brackets, `--listen '[::1]:8889'`.

| Path | 200 when | Otherwise |
| --- | --- | --- |
| `/filer` | The filer of this node answers and has stored a file lately. The peer does not matter. | 503 |
| `/s3` | The same, and the gateway named with `--s3 IP:PORT` denies an anonymous listing. | 503 |
| `/health` | Both nodes pass the same checks as `weedduet check`, and this node stores files. Also checked on both sides by the proxy. | 503 |
| `/state` | Always. JSON with all reasons and the age of each answer. | |

When replication breaks, `/filer` may still return 200 on both nodes. A 503
from `/health` closes the sample route. Both nodes must pass the checks
again and an operator must approve before clients can connect.

`GET`, `HEAD` and `OPTIONS` get the same status. Another path is 404, another
method 405, a request above 8 KiB 431, and one that takes longer than 5 s 408.
At most 64 connections are open at a time. More are closed at once, also those of
the balancer. Whoever can hold 64 connections open can therefore make this node
look dead, which is one more reason to admit the balancer only.

### How it knows that a node stores files

The filer can list files while the master or the volume server behind it refuses
to store any. The sync container writes a heartbeat every 5 s, and each one is a
stored file. `serve` looks for a new heartbeat in the local listing. It compares
no clocks.

Without a new heartbeat for 10 s, for example because the sync container is
stopped, `serve` writes a file of 32 bytes next to the heartbeats, in
`/.weedduet/tick/`, and reads it back. It does the same once when it starts. The
file is replicated like any other, `verify` and `repair` skip it, and `serve`
removes it when it stops. A `serve` that was killed leaves its file behind, and
the next one with the same `--node` and `--listen` on this server uses it again.

A 503 names its reasons in the body and in `/state`.

| Reason | Meaning |
| --- | --- |
| `local_unavailable` | The filer of this node did not answer the last probe. |
| `local_stale` | No probe finished within `--stale-after`. |
| `writes_failed` | The filer answers, but the file was not stored or did not come back within 3 s. Look at the free disk space first. |
| `s3_not_configured` | `serve` was started without `--s3`. |
| `s3_unavailable` | The gateway did not answer, or answered an anonymous listing with something other than `AccessDenied`. |
| `s3_stale` | No probe of the gateway finished within `--stale-after`. |

The other reasons in `/health` are those of [`check`](operations.md#is-replication-healthy).

A lost probe is repeated once, at once. The node answers 503 until the repeated
probe has succeeded.

A node with a full disk gets no clients at all, not even for reads. The two disks
hold the same files, so **they tend to fill at the same time, and then both nodes
answer 503**. Watch the free space.

**A node whose disk was full may have to start again empty.** Free space, restart
its server container (`weedduet`, then `weedduet-sync`) and look at the free space
again some minutes later. There are two reasons why this can fail with SeaweedFS 3.85:

- While the filer cannot write its metadata it stores the same part of its change log
  again on every retry. Nothing refers to these copies and nothing removes them. In
  three CI runs with a disk of 150 MB the volume files grew from 1 MB to 120 MB or
  more in two to three minutes. Of 94 MB that were freed, 1 to 4 MB were left. A restart brought the node
  back in one run. In the other two it took writes for a while and then refused them
  again ([log](../test/results/x86_64-docker-20261226-full-disk.log)). SeaweedFS 4.53
  and later remove the copies ([change](https://github.com/seaweedfs/seaweedfs/pull/12455)).
  weedduet was not tested with those versions.
- The metadata of different directories is in different stores. In a trial some of
  them went on refusing writes after there was space again, until the restart. `serve`
  notices this only for the directory of the heartbeats.

If the space does not come back, stop `serve` on that node and find out with
[`verify`](operations.md#verify-the-actual-files) which files only this node has. **They
are lost in the next step**, so copy them first. Then run `weedduet down` there, remove
its data and run `weedduet up` with the options it had. It copies all files from the
other node.

### What it does not see

- A failure of writes at once. While heartbeats were new, it takes up to about
  15 s to notice that the node stopped storing files. A disk that fills up takes
  longer, 7 to 69 s in our tests. Heartbeats can still be stored while the writes
  of clients already fail.
- Files that are missing or differ on this node. `/filer` says 200 for a node that
  has just come back and has not caught up. Use [`verify`](operations.md#verify-the-actual-files).
- One damaged volume, an unreadable file, or a directory that refuses writes.
- An S3 bucket without room. Every directory below `/buckets/` gets volumes of its
  own. When all volume slots are in use, writes to a new bucket fail with 500 while
  `/filer`, `/s3` and `/health` stay 200. `--volume-max` sets the number of slots,
  which otherwise follows from the free disk space.
- Whether an S3 key works. `/s3` never signs a request.

| Option | Default | |
| --- | --- | --- |
| `--node a\|b` | required | The filer on this server. |
| `--listen HOST:PORT` | `127.0.0.1:8889` | |
| `--s3 IP:PORT` | none | The S3 gateway on this server, for `/s3`. |
| `--interval S` | 2 | Seconds between probes. |
| `--stale-after S` | 10 | An older answer counts as none. At least twice `--interval` and at least 1 s above it, at most 300. |
| `--max-age-seconds N` | 30 | For `/health`, as in `check`. |

## As a systemd user unit

Copy [weedduet-serve.service](../examples/routing/weedduet-serve.service) to
`~/.config/systemd/user/` and put in your own path, node and address. The
environment file is [weedduet.env](../examples/weedduet.env.example) with the
addresses of both filers.

```ini
[Unit]
Description=weedduet health checks for a load balancer

[Service]
EnvironmentFile=%h/weedduet/weedduet.env
ExecStart=/usr/bin/python3 %h/weedduet/bin/weedduet serve --node a --listen 192.0.2.11:8889
Restart=on-failure
RestartSec=2

[Install]
WantedBy=default.target
```

```sh
systemctl --user daemon-reload
systemctl --user enable --now weedduet-serve
loginctl enable-linger "$USER"
journalctl --user -u weedduet-serve     # one line each time an answer changes
```

The unit may start at boot. It answers 503 until the node runs, and it does not
start the node.

## HAProxy

Does reading file 32 mean that file 28 arrived? In the
[path-by-path check](https://fjvbn2003.github.io/duet-lab/cases/weedduet.html#rejoin),
B had all 100 files. On A, file 32 from B was readable. Two reads of file 28
on A both returned 404.

[This configuration](../examples/routing/haproxy.cfg) sends clients on
`127.0.0.1:18888` **only to A's filer**. HAProxy uses B for health checks
alone. It expects `200` and `yes` on `/filer` and `/health` on both servers.
A failed check on either side closes existing sessions and refuses new ones.
The route stays `HELD` after both respond again. Maintenance on B also takes
this route out of service.

1. The filer has no login. Block direct writes from applications and workers
   while keeping replication between filers available.
2. Quiesce writers and [compare both copies](operations.md#compare-against-a-reviewed-record)
   with the approved list. The same names and lengths can hide
   [a one-byte change](https://fjvbn2003.github.io/duet-lab/cases/weedduet.html#one-byte).
   Account for writes that received no reply.
3. If a file is missing or different, stay closed. Preserve the original content
   and both copies. Never regenerate the reference from the current files to
   make the check pass.

### Rehearse the decision

Tested with HAProxy 3.2.31 and Lua 5.4.9. Follow the [Duet Lab setup and operator steps](https://github.com/fjvbn2003/duet-lab/blob/957ee88004d012a9788ded8b22fd4506c4ae1f8b/examples/approved_route/README.md).
Run these from the root of that checkout. The first command simulates the
servers. The second prints a configuration. Neither alters a running service.

```sh
python3 -B examples/approved_route/rehearse.py weedduet A --expiry
python3 -B examples/approved_route/config.py weedduet A --a 192.0.2.11 --b 192.0.2.12
```

The exercise waits 61 seconds after issuing a review number. Stop if the
expired number opens the route, or if the same client session still works
after the peer disappears and comes back.

On a separate test host, replace the example addresses with your two server
addresses. Verify the [approval script](https://github.com/fjvbn2003/duet-lab/blob/957ee88004d012a9788ded8b22fd4506c4ae1f8b/examples/approved_route/approval.lua) against the
SHA-256 at the top of the configuration. Place it at `/etc/duet-route/approval.lua`.
Limit access to `/run/duet-route` to the proxy and its administrators. HAProxy
needs to create its socket there. Run `haproxy -c -f haproxy.cfg`. A missing
script must fail validation. Keep the approval check in place.

```text
# Start closed. Select one application destination. Only probe B, never route to it.
# Setup and the rehearsal are in docs/routing.md and docs/routing.ko.md.
# Requires HAProxy with Lua and the reviewed script from Duet Lab.
# https://github.com/fjvbn2003/duet-lab/blob/957ee88004d012a9788ded8b22fd4506c4ae1f8b/examples/approved_route/approval.lua
# SHA256  567e439a2966afe48dc30358a87c5b510eb0655d84bcc94ab2ea41a03daf4318
global
    stats socket /run/duet-route/weedduet.sock mode 600 level admin
    tune.lua.bool-sample-conversion normal
    lua-load /etc/duet-route/approval.lua weedduet

defaults
    mode tcp
    retries 0
    timeout connect 2s
    timeout check 2s
    timeout client 1h
    timeout server 1h

frontend application
    bind 127.0.0.1:18888
    tcp-request content reject unless { lua.duet-approved -m bool }
    default_backend weedduet

backend weedduet
    option httpchk
    http-check connect addr 192.0.2.12 port 8889
    http-check send meth GET uri /health
    http-check expect status 200
    http-check expect hdr name content-length value -m str 4
    http-check expect string "yes\n"
    http-check connect addr 192.0.2.12 port 8889
    http-check send meth GET uri /filer
    http-check expect status 200
    http-check expect hdr name content-length value -m str 4
    http-check expect string "yes\n"
    http-check connect port 8889
    http-check send meth GET uri /health
    http-check expect status 200
    http-check expect hdr name content-length value -m str 4
    http-check expect string "yes\n"
    http-check connect port 8889
    http-check send meth GET uri /filer
    http-check expect status 200
    http-check expect hdr name content-length value -m str 4
    http-check expect string "yes\n"
    server A 192.0.2.11:8888 check init-state fully-down inter 2s fall 1 rise 2 on-marked-down shutdown-sessions
```

Send `duet status` to the admin socket at `/run/duet-route/weedduet.sock`.
In `HELD weedduet A 192.0.2.11:8888 healthy`, `healthy` reports the
checks and `HELD` still refuses clients. After the checks above, the operator
can request `duet review`. Read back the destination. Only if it matches,
send `duet approve weedduet A <new number>` within 60 seconds. An open
route stays open past 60 seconds. Use `duet hold` to close it.

The example has no TLS. Checks may miss a short outage between samples.
Start a fresh review after a restart. Overlapping proxy processes were
outside this test.

To move to B, stop the old proxy, drain all sessions and verify that writes
are blocked. Select B in the generator and check the address and both copies
again before approval. Keep clients on B when A first returns.

### If you already use the earlier file

The earlier example sent connections to B when A stopped answering.
`test/routing.sh haproxy` still reproduces that behavior with the
[automatic routing fixture](../test/routing-automatic.cfg). It does not wait
for approval. The HAProxy 2.8.30 results below refer to that experiment. [Reading the old logs](../test/routing-automatic.md)

The new listener uses port **18888** in place of 8888. Updating a checkout will not replace a
running proxy. Pause writes and inventory the old listeners, sockets and
sessions first. If validation fails, stay closed and investigate. Restoring
the previous file would also restore automatic redirection.

### S3 clients

With the [profile in s3.md](s3.md) each site has its own key and B is read-only.
**A balancer cannot move those clients:** the key of A is refused on B. Use the
[handoff](s3.md#plan-a-handoff), which also decides who may write. `/s3` then tells
a balancer or a monitor whether the gateway of one site is up.

## What was tested

`test/routing.sh` runs two real nodes and one `serve` for each, with the default
intervals. `test/test_serve.py` covers every reason above without a container.

[One run](../test/results/arm64-docker-20261225-routing.log) on one arm64 machine
with Docker 29.7.2 and SeaweedFS 3.85, both nodes as containers. The last column is
[an earlier run](../test/results/arm64-docker-20261225-routing-earlier.log) on the
same machine.

| Step | What `serve` said | Earlier |
| --- | --- | --- |
| Healthy pair, asked for 25 s | `/filer` 200 on both, 434 times each. `serve` wrote nothing. | 459 times |
| `serve` of B killed three times and started again | 200 again with the next answer. Its file was used again. | not tried |
| A stopped, a file changed on B, A started | `/filer` of A was 503 when the stop had ended, and 200 again 23.5 s after the start. **A then still had the old file** and got the new one 2.7 s later. | 22.1 s, 4.2 s |
| A frozen (`docker pause`) | `/filer` of A was 503 after 4.1 s. | 4.7 s |
| Link between the nodes cut | `/health` 503 on both after 26.7 s. `/filer` stayed 200 on both, and B still had the older file. | 26.9 s |
| Both sync containers stopped for 45 s | `/filer` stayed 200 on both, `/health` was 503. | the same |
| B with a really full disk | `/filer` of B was 503 after 43 s. | 69 s |
| 60 s after the disk of B had space again | `/filer` of B was still 503. A restart of B ended it in these two runs, but not always, see above. | 200 before the restart |

After the freeze the two versions had crossed in both runs: A had the newer file and
B the old one, while `/health` said yes. `/health` does not compare files. `verify` does.

[Single trials](../test/results/arm64-docker-20261225-serve-probes.log) on the same machine:

- With 24 parallel uploads of 8 MB to A for 40 s, all 375 answers of `/filer` were 200.
- A was restarted while a client kept writing. Every write hung from the start of the
  stop, and `/filer` became 503 after 11 s.
- On a full disk every write of a client failed from 3 s on. `/filer` became 503 after 28 s.
  With space again, 9 of 40 directories refused every write until the restart.
- 64 idle connections closed the port of `serve` to everyone else for 5 s.

**HAProxy and the systemd unit were not part of these runs.** They were not installed
on that machine. CI ran the automatic routing fixture with HAProxy 2.8.30 on Ubuntu 24.04, x86_64, one
trial each ([Docker 28.0.4](../test/results/x86_64-docker-20261226-routing-ci.log),
[Podman 4.9.3](../test/results/x86_64-podman-20261226-routing-ci.log)). A client opened
a new connection for every write:

| Step | Without an accepted write, Docker | Podman | Clients afterwards |
| --- | --- | --- | --- |
| A stopped, `docker stop -t 30` | 14.2 s | 12.7 s | stayed on B when A returned |
| A frozen | 7.1 s | 7.2 s | stayed on B when A continued |
| Planned stop of B, its `serve` first | 0.05 s | 0.05 s | moved to A |

The Docker run has one failed check. It expected B to be back 60 s after the restart
that followed the full disk, see [above](#how-it-knows-that-a-node-stores-files). The systemd unit
started with systemd 255. Nothing ran on two separate servers.

```sh
test/routing.sh                  # both parts
test/routing.sh haproxy          # one part
```

A part whose program is missing is skipped, and the script then ends with status
77. Without HAProxy the first part still checks what `serve` tells a balancer.
