# Security policy

Only the latest release is supported. weedduet is experimental (0.x); fixes go
into a new release rather than being backported.

## Reporting a vulnerability

Please do not open a public issue for a security problem. Report it privately
through GitHub: open the repository's **Security** tab and choose
**Report a vulnerability**. Include the weedduet version, the SeaweedFS
version, the container runtime, and the steps to reproduce.

## What weedduet protects and what it does not

The filer has **no authentication**. A client with access to port 8888
can read, overwrite and delete every file. New deployments publish filer
ports on loopback by default and disable S3. Regenerate existing containers
and unit files to apply these defaults.

- Put filer HTTP and gRPC (8888 and 18888) on an encrypted link limited to
  the two servers. Block the clients at the network boundary. Isolate the
  container networks and the service account from untrusted processes.
- Provision [S3 credentials](docs/s3.md) for applications, one key per site.
  Only expose the gateway to those clients. SigV4 authenticates requests.
  You still need transport encryption. Neither the CLI nor a private IP
  configures TLS, packet filtering or authenticated replication.
- The S3 role controls only requests to that gateway. An administrator,
  someone with filer access, a compromised peer, a modified image or a
  container operator can override it. Protect the credential directory
  and the unit files. Do not submit credentials, command environments or
  raw server logs with a report. Revoke disclosed keys immediately.
- `--server-arg` passes arguments to SeaweedFS. It does not mount files.
  Configure and test any native `security.toml` deployment separately.

- `serve` has no login and no TLS. It shows whether the two nodes work, but no
  address, path or key. Its default is loopback. For another host, use a private
  address and admit only the balancer. A balancer in front of a filer port gives
  everyone who reaches it full access to the files.
- The peer is trusted completely. A compromised peer can rewrite or delete
  every file on this node, as with any replication.
- `restore-missing` trusts the operator's digest and requires external
  exclusion of concurrent writes. Protect the independent record. Check
  for later deletions, freeze sync jobs and recheck after restarting them.
  A conditional PUT header alone does not provide a distributed lock.
- `weedduet repair` copies files with the access the filer URL gives it. It
  never deletes, and it refuses to run while replication is broken unless
  `--force` is given.
- `weedduet load` checks every file of a bundle against its `SHA256SUMS`
  before it loads the image. That detects a damaged or altered copy; it does
  not prove where the bundle came from, because the checksums travel with it.
  Compare `SHA256SUMS` with the one you kept on the machine that made the
  bundle if that matters to you.
