# Security policy

Only the latest release is supported. weedduet is experimental (0.x); fixes go
into a new release rather than being backported.

## Reporting a vulnerability

Please do not open a public issue for a security problem. Report it privately
through GitHub: open the repository's **Security** tab and choose
**Report a vulnerability**. Include the weedduet version, the SeaweedFS
version, the container runtime, and the steps to reproduce.

## What weedduet protects and what it does not

weedduet starts SeaweedFS with SeaweedFS's defaults, and by default a SeaweedFS
filer has **no authentication**: anyone who can reach port 8888 can read,
overwrite and delete every file, and the S3 port accepts anonymous requests
until identities are configured.

- Publish the ports only where they are needed. `--publish 192.0.2.11:8888:8888`
  (a documentation address; use your own) binds the filer to the address on
  the link between the two servers instead of every interface.
- Allow ports 8888 and 18888 from the peer's address only (firewalld rich rule
  or nftables). Nothing else needs to cross the link: file data is relayed by
  the two filers.
- For anything beyond a private link, give SeaweedFS a `security.toml` (JWT
  signing keys for the filer, mutual TLS for gRPC) and S3 identities, and mount
  it with `--server-arg`. weedduet does not generate these yet.
- The peer is trusted completely. A compromised peer can rewrite or delete
  every file on this node, as with any replication.
- `weedduet repair` copies files with the access the filer URL gives it. It
  never deletes, and it refuses to run while replication is broken unless
  `--force` is given.
- `weedduet load` checks every file of a bundle against its `SHA256SUMS`
  before it loads the image. That detects a damaged or altered copy; it does
  not prove where the bundle came from, because the checksums travel with it.
  Compare `SHA256SUMS` with the one you kept on the machine that made the
  bundle if that matters to you.
