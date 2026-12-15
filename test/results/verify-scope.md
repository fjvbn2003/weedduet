# Identical trees after a bad overwrite

[Operator steps](../../docs/operations.md) · [Scenario source](../scenarios.sh) · [한국어](#한국어)

Two identical copies can both be wrong. We wrote `first` to
`/orders/receipt` on A, waited for it on B, read the bytes from both
filers and saved the tree digest. We then replaced it with `other`,
another five bytes. We waited for the overwrite on B before checking.

Earlier measurement · 2026-12-15 UTC · macOS arm64 Docker Desktop 29.7.2 · SeaweedFS 3.85
· CLI SHA-256 `39f35324a22ddd972a7bf7ece9c315c286aa32005595770903b54b4bc7caa068`.

| Test on the disposable pair | Observed exit |
| --- | --- |
| Full read with the original digest before the edit | 0 |
| Compare A with B after both changed | 0 |
| Check the same pair against the saved digest | 1 with `tree_mismatch` |
| Require two files in the one-file tree | 2 |
| Use localhost and the loopback address for the same filer | 2 for verify, 1 for check |

We repeated t01 on Docker on macOS and Ubuntu and rootless Podman on
Rocky Linux. The [new records](restore-missing.json) include current CLI
hashes and the overwrite result for each host.

Scenario t01 also read a five-chunk file from both sides. Scenario t07
copied 2,000 small files. A count by itself would have missed the edit.
These measurements concern two containers on one host. See also the
[split between two hosts](operations.md).

## Reproduce

Run `test/scenarios.sh t01 t07` on an isolated test host. The harness
creates and removes a disposable pair. The test retrieves the digest
from `verify --read-data --path /orders --min-files 1 --json --summary`
and supplies it to `--expect-sha256`. Keep the trusted digest and scope
off both hosts. A digest replaces neither an independent copy nor access
controls. A proxy, DNS change or different address for a shared backend
can defeat a socket identity check. Verify actual failure domains.

A full scan is not an atomic snapshot. Stop writers during acceptance.
Follow the [operating limits](../../docs/operations.md) before scanning
a large tree or deciding which version to restore.

## 한국어

한 장비에서 SeaweedFS 3.85 컨테이너 두 개를 실행했습니다. 두 서버가
`/orders/receipt`에 `first`를 가진 상태에서 본문을 읽고 트리 해시를
따로 보관했습니다. 같은 길이의 `other`로 덮어쓴 뒤 두 사본이 일치하자
일반 비교는 통과했습니다. 이전 해시로 검사하면 `tree_mismatch`와 종료값
1을 반환했습니다. 파일이 한 개인데 두 개를 요구하거나 서로 다른 이름으로
같은 Filer를 두 번 가리키면 비교는 종료값 2로 중단됐습니다.

이후 macOS와 Ubuntu의 Docker, Rocky Linux의 루트리스 Podman에서 각각 같은
검사를 반복했습니다. [새 시험 기록](restore-missing.json)에 사용한 CLI의
해시와 덮어쓰기 감지 결과를 적었습니다.

신뢰할 수 있는 경로와 해시는 두 서버 밖에 보관하고 승인 검증 중에는 쓰기를
멈추세요. 프록시 뒤의 서버가 서로 독립적인지는 따로 확인해야 합니다.
이 검사는 이전 내용을 되돌리지 않습니다. [복구 절차](../../docs/operations.ko.md)를
검토하고 버전별 백업을 별도로 보관하세요.
