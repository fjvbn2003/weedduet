# A write across a broken link

[Evidence in JSON](two-guest.json) · [Operations guide](../../docs/operations.md) · [한국어 운영 가이드](../../docs/operations.ko.md)

On 2026-12-14 UTC we wrote `v1` on A, waited for B to see it,
interrupted traffic between the guests and wrote `v2` on A. We read
the contents of a small file from both nodes at every step. Once traffic resumed, the
last value reached B without a promotion or a repair.

| Link | Read on A | Read on B | Check exit | Report |
| --- | --- | --- | --- | --- |
| Connected | `v1` | `v1` | 0 | Healthy |
| Partitioned | `v2` | `v1` | 1 | `heartbeat_stale` |
| Reconnected | `v2` | `v2` | 0 | Healthy |

A third guest on Ubuntu 24.04 could reach both HTTP filers during the split. Each node wrote a heartbeat every second. The observer used `--max-age-seconds 5`. Both probes stayed up, yet an old heartbeat identified a stale copy.

## How we checked

- Two x86-64 KubeVirt guests on separate workers, each with 4 vCPUs and
  5 GiB provisioned memory, Rocky Linux 9.8, SELinux enforcing and
  rootless Podman 5.8.2. Both used `docker.io/chrislusf/seaweedfs:3.85`. The
  recording includes the container image ID and SHA-256 of the code.
- A temporary rule inside guest B dropped traffic to and from A.
  An independent management path stayed available. The observer ran
  `weedduet check --json --timeout 3` on third guest with the pair settings.
  It waited for each row of the table above, then ran `verify --wait 60`.
- Prometheus 3.5.0 `promtool check metrics` accepted both the direct
  `check --prometheus` output and the textfile from `duet-lab collect`.

After verification, `down` succeeded twice on each guest. We checked
that the container was gone and the named data volume still existed.

This is a functional trial with one writer. Timing includes polling and
command startup. It cannot establish a loss bound, a latency target or a
guarantee of convergence after conflicting writes.

## Try the same sequence locally

From [Duet Lab](https://github.com/fjvbn2003/duet-lab), run the following
with a local Docker engine. The disposable Docker networks reproduce the
three observations using containers on one machine. See the [differences
between the two rigs](https://github.com/fjvbn2003/duet-lab/blob/main/docs/validation.md).

```sh
./duet-lab run seaweedfs --json evidence.json --report report.html
```

## One S3 writer

[Raw observations](s3-access.json) · [Repeat the drill](../../docs/s3.md) · [한국어 절차](../../docs/s3.ko.md)

In a separate run, the two Rocky hosts used WireGuard and distinct S3
keys. We signed the requests to each gateway with its own key. A wrote a
second object while disconnected. B could still read the first, returned
404 for the second and denied PUT and DELETE with 403. We reconnected,
verified both file bodies and compared the bucket with
[s3duet](https://github.com/fjvbn2003/s3duet) using one key per page.

We moved both services to Quadlet. Changing a single newline in the
approved B policy prevented the server from starting. After restoring
the original file we replaced A's key with a read-only key and confirmed
that both gateways denied writes and deletes. Only then did we issue
a writer key to B. Both previous keys were refused and all three objects
matched on both sides. The filer interfaces were confined to the test link.
S3 permissions apply only at the gateways.

The full single-host suite, including the [S3 scenario](../scenarios.sh),
passed 44 checks on Rocky Linux 9.8 with rootless Podman 5.8.2 and 40
on Ubuntu 24.04 with Docker 29.1.3. The four Quadlet assertions require
Podman. The handoff alone passed all six checks on Ubuntu with rootless
Podman 4.9.3 and on macOS with Docker 29.7.2.

## Rolling reboot

[Machine-readable observations and source hashes](rolling-reboot.json)

On 2026-12-14 UTC we used two Rocky Linux 9.8 KubeVirt guests
on separate workers, rootless Podman 5.8.2, SELinux enforcing and lingering
user sessions. After moving the services to systemd with the generated units,
we rebooted B and then A. We required a changed kernel boot ID for each
restart and checked systemd, the read-only probe, both copies and `verify`.
The writer was idle during each reboot.

| Operation | Both read before the next write | Both read after |
| --- | --- | --- |
| Move to Quadlet | `v1` | `v2` |
| Reboot B | `v2` | `v3` |
| Reboot A | `v3` | `v4` |

We also restarted the filer services and observed the sync container IDs change with them. The write fixture used the same file path throughout.

These are orderly guest restarts with intact disks. They do not establish
availability under load, safety after a simultaneous outage or recovery
from lost storage. No role change is authorized by a restart.
