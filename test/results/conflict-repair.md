# Four files on each side, five paths to inspect

[Observations and source hashes](conflict-repair.json) · [Scenario t03](../scenarios.sh) · [한국어](#한국어)

We used SeaweedFS 3.85 with two independent sites and its built-in
[filer.sync](https://github.com/seaweedfs/seaweedfs/wiki/Active-Active-Cross-Cluster-Continuous-Synchronization).
The test makes conflicting edits on a disconnected pair, reconnects and
waits for synchronization. We ran the same test on Docker on macOS arm64
and Ubuntu amd64, and on rootless Podman on Rocky Linux amd64.
Each run used one host. This isolates the difference
between automatic propagation, a comparison and a repair on the same
trees. It does not test volume replication inside one cluster.

| Edit | After the link returns | After operator-requested repair |
| --- | --- | --- |
| Write on A, then B two seconds later | Both contain B's later text | No change |
| Different text in the same second | A and B still disagree | One version copied to both sites |
| Delete on A, update on B | Only A has the updated file | Both contain the update |
| Update on A, delete on B | Only B has the updated file | Both contain the update |
| Delete on both | Absent | Absent |
| A has a file at `x` and B has `x/y.txt` | A file and a directory collide | Both paths skipped |

At the first comparison each tree contained four files. `verify` reported
five differences including the descendant. Repair copied three files and
skipped two paths. In this disposable fixture we removed both conflicting
test paths by hand, read back both recovered payloads and compared all
remaining bytes. A real incident requires preserving both originals and
confirming the intended version with the application owner before changing
either site. An apparently successful copy can bring back deleted data.

**A listed file can still be unreadable.** In earlier runs on Ubuntu and
Rocky Linux, B listed nine bytes for `f4` but returned zero during repair.
The tool copied two files and reported one failure. The test restored
the third file from a separately saved fixture, then rechecked the bytes
on both sites. In the three recorded reruns all three sources were
readable. For a different case where the approved files are completely
absent from one site, see [Recovery from an approved file list](restore-missing.md).

Repeat on a dedicated test host using `test/scenarios.sh t03`. Compare the
bytes against an [independent inventory](verify-scope.md) as well. A
successful two-way comparison cannot reveal a change made on both sides.

## 한국어

같은 두 파일 트리에서 내장 동기화가 끝난 직후, 운영자가 수리를 실행한 직후,
경로 충돌을 수동으로 해소한 뒤를 비교했습니다. macOS, Ubuntu, Rocky Linux에서 각각
양쪽 파일 수는 각각 4개였지만 내용이 다른 파일, 한쪽에만 남은 파일과
디렉터리 충돌까지 5개 경로가 달랐습니다. 수리 후에는 3개가 복사됐고
파일과 디렉터리가 충돌한 2개 경로는 건너뛰었습니다.

이전 Ubuntu와 Rocky Linux 시험에서는 B가 `f4`의 크기를 9바이트로
표시했지만 실제 읽은 내용은 0바이트였습니다. 두 파일만 복사되고 한 파일은
실패해 별도로 보관한 원본에서 복구한 다음 양쪽 본문을 다시 확인했습니다.
이후 기록한 세 번의 실행에서는 세 파일 모두 읽을 수 있었습니다.
[승인한 목록에서 누락된 파일 복원](restore-missing.md)은 별도 시험입니다.

수리하면 삭제한 파일이 되살아나거나 한쪽 수정본을 잃을 수 있습니다.
실제 복구에서는 양쪽 원본을 별도로 보관하고 업무 담당자가 기준 버전을
결정한 뒤 진행하세요. 실험에서는 충돌한 테스트 경로를 양쪽에서 직접 정리하고
나머지 본문을 전부 읽어 확인했습니다. 한 클러스터 안에서 볼륨을 복제하는
구성과의 성능 비교는 포함하지 않았습니다.

## Can A still take a file when B stops?

[Recorded results and hashes](volumes.json) · [Test code](../compare_volumes.py) · [한국어](#b가-멈췄을-때-a는-새-파일을-받을까요)

We used the same SeaweedFS 3.85 image and three 256 KiB binary files.
Both configurations used two nodes on a disposable host. First we ran a
single cluster. A had the master, filer and one volume server. B had the
second volume server. We requested [placement 001](https://github.com/seaweedfs/seaweedfs/wiki/Replication)
for the two servers in the same rack. Next we ran two independent sites
with weedduet and `filer.sync`. All writes used A's filer.

| Check | One cluster, 001 | Independent sites |
| --- | --- | --- |
| Base file before stopping B | Same physical chunk on both volumes | Same bytes from both filers |
| Read base file from A with B stopped | Full contents | Full contents |
| PUT a new file to A while B is stopped | HTTP 500, no writable 001 volume | HTTP 201, local bytes verified |
| After restarting B on its original data | New path still absent | New bytes also readable on B |
| Upload a third file to A | Bytes on both volumes | Bytes on both sites |

On the single cluster we checked the two physical volume locations
reported by the master, then read the chunk from each volume server
directly. Filer metadata alone did not establish replication. We waited
until only A remained registered for the volume. We required a specific
allocation error for 001 and checked the missing path before and after
restarting B. A generic HTTP failure would fail the test. On the
independent sites we stopped B's sync process and server together and
checked each filer separately after B returned.

The cluster held the upload back when it could not place two copies.
On the independent sites the only immediate copy of the new file was
on A. Losing A's disk then could lose the file. This test does not cover
a master failure, simultaneous edits or S3 clients. See the conflicting
edits above and the [S3 access test](s3-access.json).

Run `WEEDDUET_RUNTIME=docker make compare` or
`WEEDDUET_RUNTIME=podman make compare` on an isolated test host with
Python 3.9+, curl and room for the pinned image. Run it separately from
the other scenarios. It requires their network range and local ports.
All fixtures are disposable.

## B가 멈췄을 때 A는 새 파일을 받을까요?

같은 SeaweedFS 3.85 이미지와 256 KiB 파일 세 개를 사용했습니다.
먼저 A에 마스터, 파일러, 볼륨 서버를 두고 B에 두 번째 볼륨 서버를 두었습니다.
같은 랙에 사본을 하나 더 두는 `001`을 요청하고 마스터가 알려 준 두 위치와
실제 양쪽 볼륨의 바이트를 확인했습니다. 이어서 동일한 시험 장비에서
weedduet으로 독립된 두 사이트를 만들고 각 파일러를 통해 내용을 확인했습니다.

| 시험 | 단일 클러스터 001 | 독립 사이트 두 곳 |
| --- | --- | --- |
| B 중지 후 A에서 기존 파일 읽기 | 원본과 일치 | 원본과 일치 |
| B 중지 중 A에 새 파일 쓰기 | HTTP 500, 쓸 수 있는 001 볼륨 없음 | HTTP 201, A에서 읽기 성공 |
| B 복구 후 해당 파일 | 여전히 없음 | 양쪽 모두 원본과 일치 |
| 세 번째 파일 쓰기 | 두 볼륨에 저장 | 두 사이트에서 읽기 성공 |

쓰기 성공 전에 두 사본이 필요하면 단일 클러스터에서 요청을 거부한 것이
의도에 맞습니다. 독립 사이트에서는 B가 없어도 A가 쓰기를 받지만 복제 전에
A의 디스크까지 잃으면 파일을 잃을 수 있습니다. 이 실험에서는 마스터 장애,
동시 편집, S3 요청을 다루지 않았습니다. 테스트 전용 호스트에서
`WEEDDUET_RUNTIME=docker make compare` 또는
`WEEDDUET_RUNTIME=podman make compare`로 재현하세요.
