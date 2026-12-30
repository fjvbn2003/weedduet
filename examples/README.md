# Examples

[review_tree.py](review_tree.py) computes a reference from a trusted
local snapshot without contacting the two servers. Follow the
[operator procedure](../docs/operations.md#restore-only-missing-files)
before reviewing any missing-file copy. [한국어](../docs/operations.ko.md#누락된-파일만-복구).

The addresses below are documentation addresses (192.0.2.0/24, RFC 5737).
Replace them with the addresses your two servers use on the link between them.

| | node-a | node-b |
|---|---|---|
| Address on the link | 192.0.2.11 | 192.0.2.12 |
| Data directory | /srv/weedduet | /srv/weedduet |

The [two-VM experiment](../test/results/operations.md) uses a
dedicated address on each host. The [S3 drill](../docs/s3.md) adds an
application gateway on a protected link, with credentials scoped to one bucket.
The single-host rig in [test/lib.sh](../test/lib.sh) uses container networks.

[routing/](routing/) contains an HAProxy configuration and a service unit for `weedduet serve`.
The proxy requires the approval script from Duet Lab and starts closed.
Read [Sending clients to one of the two nodes](../docs/routing.md) first. [한국어](../docs/routing.ko.md).

## 1. Servers without internet access: carry a bundle

On a machine that has the image and the same CPU architecture as the servers:

```sh
podman pull docker.io/chrislusf/seaweedfs:3.85    # or docker pull
bin/weedduet bundle --out weedduet-bundle         # image tar, weedduet, bundle.json, SHA256SUMS
```

Copy `weedduet-bundle/` to both servers (USB disk, scp through a jump host,
whatever your site allows), then on each server:

```sh
cd weedduet-bundle
./weedduet load .          # checks SHA256SUMS first, then podman load
./weedduet version         # the image id and the SeaweedFS version that will run
```

`load` refuses a file that does not match `SHA256SUMS` and an image built for
another CPU architecture (an arm64 laptop cannot make the bundle for x86_64
servers unless it pulled the amd64 image on purpose; that case was not
measured).

## 2. Start both nodes

The filer port (8888) and its gRPC port (18888) are published on the link
address only. S3 is disabled. Restrict the filers to the peer on a private,
encrypted network before starting either server. Applications should use
the [separate S3 configuration](../docs/s3.md).

```sh
# on node-a
weedduet up --peer 192.0.2.12 --data /srv/weedduet --node-id node-a \
  --publish 192.0.2.11:8888:8888 --publish 192.0.2.11:18888:18888

# on node-b
weedduet up --peer 192.0.2.11 --data /srv/weedduet --node-id node-b \
  --publish 192.0.2.12:8888:8888 --publish 192.0.2.12:18888:18888
```

With Docker instead of Podman, add `--runtime docker` (or set
`WEEDDUET_RUNTIME=docker`). Add `--dry-run` to see the two `run` commands
without starting anything.

Each node's sync container restarts until the other node answers, so the
order in which the two servers are started does not matter.

## 3. Let systemd start them (rootless Podman)

`quadlet/node-a/` and `quadlet/node-b/` hold the unit files that
`weedduet quadlet` writes for the two commands above. Generate them on each host using the appropriate
addresses. Choose either Quadlet or direct startup. Stop direct containers
with `weedduet down` before switching to units.

```sh
weedduet quadlet --peer 192.0.2.12 --data /srv/weedduet --node-id node-a \
  --publish 192.0.2.11:8888:8888 --publish 192.0.2.11:18888:18888
systemctl --user daemon-reload
systemctl --user start weedduet weedduet-sync
loginctl enable-linger "$USER"     # without this the containers stop when you log out
```

## 4. Allow only the peer through the firewall

Nothing but 8888 and 18888 has to cross the link. With firewalld on node-a
(mirror it on node-b with the other address):

```sh
firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=192.0.2.12 port port=8888 protocol=tcp accept'
firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=192.0.2.12 port port=18888 protocol=tcp accept'
firewall-cmd --reload
```

These rules add permission. They assume all other sources are already
blocked and have not been tested here. Verify the actual published ports
from an application network and the peer before admitting clients.

## 5. Check

From one of the two servers, using both private addresses

```sh
cp examples/weedduet.env.example weedduet.env    # edit the two addresses
set -a; . ./weedduet.env; set +a
weedduet status            # both up? does a write on one arrive on the other?
weedduet verify --wait 60  # same names, sizes and checksums on both?
```

After a partition or an outage, run `weedduet verify`. If it prints
`DIFFERENT`, look at `weedduet repair --dry-run` before running
`weedduet repair`.
