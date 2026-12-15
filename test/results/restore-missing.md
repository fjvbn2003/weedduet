# Recovering 27 missing files

[Recorded results and hashes](restore-missing.json) · [Scenarios](../scenarios.sh) · [Operating procedure](../../docs/operations.md) · [한국어](#한국어)

An earlier CI test cut the link and wrote 50 distinct files per site. We
still saw **27 paths only on B** after reconnecting and waiting over two
minutes. We could not establish the cause. In a separate diagnostic run,
we repeated a similar cut 20 times on each of two test hosts. Both trees
held the same 100 files in every round. That does not rule out a repeat
of the failure. The suite now checks the exact expected bytes for each
directory and reports a missed deadline without automatic repair.

## A controlled gap

In t11 we set up the same size gap deliberately. The sites were disconnected
and there were no other writers. This tests the recovery procedure without
depending on the original timing failure. A synthetic client records the
expected [paths and contents](../file_receipts.py) without listing either
server. The tree digest covers the directory name, relative names within
it and each file's size and SHA-256.

| Action | Result on each of three independent pairs |
| --- | --- |
| Preview | 27 missing files on A |
| Approve the same names and bytes under `/t02` instead of `/t11` | Refused |
| Limit to 26 copies | Refused. A still held 73 files and B held 100 |
| Supply the trusted `/t11` digest, limit 27 and `--apply` | 27 files copied and read back |
| Reconnect, read both trees and check the digest | All 100 files matched on each side |
| Apply again with a limit of zero | No copies needed |

`restore-missing` cannot recover a file missing everywhere or select the
correct version of an existing file. It cannot make conditional uploads
atomic across independent sites. Freeze writers and sync processes,
preserve both copies and use a trusted external inventory. Read the
[limits and restart procedure](../../docs/operations.md) before any real
recovery. Use the [offline reader](../../examples/review_tree.py) only with
a reviewed, immutable backup.

## Recovering files in both directions

A second test ran on two separate physical hosts. Each hosted one Rocky
Linux 9.8 VM with SELinux enforcing and rootless Podman 5.8.2. We used
WireGuard between them. Both sync processes were stopped. Only the
test client could write. We generated a separate reference directory
before uploading files and recorded its digest with `examples/review_tree.py`.

- Both sites received two anchors. A alone received 14 additional files
  and B alone received 13. The fixture included a zero-byte file, Korean
  names with spaces and a file of 6 MiB plus 13 bytes.
- The preview listed 27 copies. A wrong digest, a 26-file limit and a byte
  limit one byte below the two complete copies each failed. Direct GETs
  still found 16 files on A and 15 on B. Missing files returned HTTP 404.
- After operator approval, both sites contained all 29 files. A second
  apply with a zero-path limit required no copies. We restarted both sync
  processes, verified the two trees against the saved digest and read all
  58 payloads independently against the fixture again.

### Recreate the offline reference

Run the following with Python 3.9+ from this repository on Linux, using a
filesystem that preserves the UTF-8 names. It creates only a temporary
directory and reads no server state. The digest includes the exact path
bytes, so changing Unicode normalization can change the result.

```sh
python3 - <<'PYTHON'
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    (root / "2026").mkdir()
    for anchor in ("anchor", "2026/anchor"):
        (root / anchor).write_bytes(b"snapshot")
    for i in range(27):
        key = ("2026/주문 %02d.bin" if i % 3 else "part-%02d.bin") % i
        size = 6 * 1024 * 1024 + 13 if i == 26 else 997 * i
        payload = hashlib.shake_256(key.encode()).digest(size)
        (root / key).write_bytes(payload)
    output = subprocess.check_output([
        sys.executable, "examples/review_tree.py", directory,
        "--path", "/orders", "--min-files", "29",
    ])
    expected = json.loads(Path("test/results/restore-missing.json").read_text())
    if json.loads(output) != expected["two_hosts"]["reference"]:
        sys.exit("Reference differs")
    print(output.decode().strip())
PYTHON
```

Even indices were seeded on A, odd indices on B. The reference covered
6,615,510 bytes. The test allowed 13,231,020 bytes per full two-tree scan.
This artificial fixture cannot authorize repairs to another directory.

## Other scenarios in the same run

Each host ran two sites with SeaweedFS 3.85. The middle four columns show
**milliseconds from starting verification to a full match**, including
waiting for replication and reading both sites. They are neither pure
replication lag nor an objective for another deployment. The last two
columns count files and successful checks.

| Host | Runtime | t02 · 100 | t04 · 180 | t05 · 300 | t07 · 2,000 | t06 refill | Suite |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| macOS 26.5.2 | Docker 29.7.2 | 7627 | 4737 | 1185 | 8854 | 587 | 53 |
| Rocky Linux 9.8 | Podman 5.8.2 | 1224 | 333 | 516 | 3017 | 587 | 57 |
| Ubuntu 24.04.5 | Docker 29.1.3 | 3934 | 10555 | 8555 | 55696 | 587 | 53 |

t02 checks independent writes during partition. t04 restarts B after
200 writes and 20 deletes on A. t05 interrupts the sync process. t07
sends a burst of small files. Before removing a disposable volume in
t06 we require both full reads to agree and save the digest. The test
then checks the refilled volume against that digest.

Reproduce on an isolated test host with `test/scenarios.sh t11` or run
`test/scenarios.sh` for the entire suite. The latter removes a test data
volume. Read the separate [same-path conflict results](conflict-repair.md)
before considering unrestricted repair.

## 한국어

초기 CI에서는 두 사이트에 각 50개씩 쓴 뒤 연결을 복구하고 2분 넘게
기다렸지만 27개 경로가 B에만 있었습니다. 원인은 확인하지 못했습니다.
다른 두 장비에서 각각 20회씩 비슷한 장애를 일으켰을 때는 매번 양쪽
100개가 일치했습니다. 같은 문제가 다시 생길 수 있어 자동 수리를 하지
않고 각 디렉터리의 예상 내용과 다르면 시험이 실패하도록 했습니다.

t11은 복사가 끝나지 않은 상태를 의도적으로 만들었습니다. 쓰기와 동기화를
멈춘 뒤 A에는 73개, B에는 100개가 있는지 확인했습니다. 다른 경로로 승인한
해시와 26개 제한은 모두 거부됐습니다. 외부 기록과 일치하는 `/t11` 해시,
27개 한도, `--apply`를 함께 지정했을 때에만 27개를 복구했습니다.
재연결 후 두 곳의 100개를 전부 다시 읽었습니다. 같은 명령을 한도 0으로
재실행했을 때 추가 복사는 없었습니다.

표 가운데 네 열은 검사를 시작해 복제 대기와 양쪽 본문 읽기를 마칠 때까지
걸린 시간입니다. 단위는 밀리초입니다. 마지막 두 열은 빈 디스크에 다시
채운 파일 수와 전체 시험에서 통과한 검사 수입니다. 서버가 같은 환경에서도
부하에 따라 시간이 달라집니다.

양쪽에서 사라진 파일은 별도 백업이 필요합니다. 내용 충돌은 운영자가
검토해야 합니다. 다른 쓰기와의 경쟁을 원자적으로 막을 수 없으므로
[작업 순서와 중단 조건](../../docs/operations.ko.md)을 먼저 확인하세요.

## 두 호스트에서 양방향으로 복구한 결과

물리 호스트 두 대에서 각각 Rocky Linux 9.8 VM 하나를 실행했습니다.
두 쪽의 동기화를 멈추고 외부 쓰기를 차단했습니다. 업로드 전에 독립된
로컬 디렉터리에서 해시를 구했습니다. 공통 파일 두 개 외에 A에만 14개,
B에만 13개를 넣었습니다. 빈 파일, 공백이 있는 한글 파일명과 6 MiB를
넘는 파일을 포함했습니다.

잘못된 해시, 26개 한도, 양쪽 전체 크기보다 1바이트 적은 한도는 모두
거부됐습니다. 이때 A에는 16개, B에는 15개가 남아 있었습니다. 검토한
해시와 올바른 한도를 승인하자 두 쪽에 29개씩 복구됐습니다. 같은
명령을 한도 0으로 반복했을 때 추가 복사는 없었습니다. 동기화를
다시 시작한 뒤 58개 파일을 모두 원본과 대조했습니다.
[시험용 원본 만들기](#recreate-the-offline-reference)에서 별도 프로그램
설치 없이 Linux에서 6,615,510바이트 원본의 해시를 재현할 수 있습니다.
