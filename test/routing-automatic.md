# Why B answered in the automatic routing experiment

[한국어](routing-automatic.ko.md) · [Operator approval](../docs/routing.md#haproxy)

> **Disposable tests only.** The [earlier configuration](routing-automatic.cfg)
> redirects connections without waiting for an operator. These notes cover
> `test/routing.sh haproxy` and the commands for the old fixture. Never use
> them against a live application.

## Which filer did HAProxy check?

On macOS with Docker Desktop both data ports use `127.0.0.1`. The probes use
`127.0.0.1` for A and `[::1]` for B. Previously HAProxy asked A about both
nodes. With A answering 200 and B answering 503, A saw nine requests and B
saw none. Both were marked `UP`.

The fixture now [sets `addr` for B's checks](https://docs.haproxy.org/3.2/configuration.html#5.2-addr).
With HAProxy 3.2.31 and two loopback HTTP responders, only A was `UP` when
only A returned 200. Swapping the responses left only B `UP`. Linux already
used separate IPv4 addresses. This change is confined to the test harness.

## Earlier behavior

- **The filer has no login.** HAProxy passes everyone on who reaches its port.
  Run it on the application host, bound to loopback, and let the firewalls of the
  two servers admit only that host and the peer.
- **Bind one address, not `*:8888`.** The key of the table is the address the client
  connected to, so each address has an active server of its own. Clients of two
  addresses could write to different nodes.
- **Keep the table larger than `maxconn`.** HAProxy takes a new place in the table for
  every connection, also when the address is known. With `size 1 nopurge` there is no
  place left after the first one, so a move is not remembered. In a test with HAProxy
  2.8.30 the writes went back to `node_a` as soon as HAProxy called it up again.
- Clients go to `node_a`. When it fails they go to `node_b` and **stay there**
  after `node_a` returns, because a node that has just returned may lack the newer
  files. The table remembers the active server.
- **Before you stop a node on purpose, stop its `serve`** and wait until the clients
  have moved. SeaweedFS keeps answering while it shuts down, and writes hang during
  that time. In one trial with a client that kept writing, `docker restart -t 30`
  took the whole 30 s, and `/filer` became 503 only after 11 s.
- To send clients back, pause the writers, run `weedduet verify --wait 60`, and
  restart HAProxy. It starts with an empty table and chooses `node_a`. **Any other
  restart or reload of HAProxy does the same**, so do neither while `node_a` is
  behind. After a reload the old process also keeps its open sessions to `node_b`.
- Each HAProxy has a table of its own. Two of them can choose different nodes. Use
  one, or share the table with a `peers` section. That was not tested.
- `on-marked-down shutdown-sessions` closes the open sessions to the failed node. A
  client whose write was under way has to treat it as unknown and check.
- Keep `fall 2` or more. A single lost probe of a healthy node is a short 503.
