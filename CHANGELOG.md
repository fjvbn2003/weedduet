# Changelog

All notable changes to weedduet are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/). While the version is 0.x, any
release may change behaviour.

## [Unreleased]

Nothing yet.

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
