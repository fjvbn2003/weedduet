# Both heartbeats arrived. Why are 28 files missing?

[한국어](#한국어) · [Test script](../partial-transfer.sh) · [How the preview is checked](../partial_transfer.py) · [Recovery checklist](../../docs/operations.md#recovery-checklist)

On SeaweedFS 3.85, two sites can exchange fresh heartbeat files while an earlier upload is still missing. In this exercise, a client has receipts for 100 files. The surviving copies on B are the only copies of 28 of them. Replacing B before reconciliation would lose those files.

## Try this on a disposable host

Use the [test setup](../../README.md) with Docker or Podman and the default 3.85 image. This test uses two containerized sites and their pull workers. It needs a private test directory with no spaces in its path, two free loopback ports (18888 and 28888) and the test subnet `10.99.0.0/24`. Run one test at a time. After pulling the image you can run the exercise offline.

From the repository root, choose one command. Each starts its own pair, writes synthetic files and removes the pair on exit by default.

```sh
make partial
```

This command stops after showing the 28 proposed copies. It makes no repairs. To rehearse the copy as well, start a **new** exercise.

```sh
make partial-restore
```

| Step | A | B | Evidence |
| --- | ---: | ---: | --- |
| Replicate the first files | 72 | 72 | Full reads agree |
| Send another 28 files to B | 72 | 100 | A's temporary worker sees the events but cannot fetch the contents |
| Restart the original worker | 72 | 100 | Heartbeats are fresh, yet the inventory differs |
| Stop both workers and preview | 72 | 100 | Exactly 28 paths, 84 bytes, B to A |
| Limit the exercise to 27 copies | 72 | 100 | Refused before the first copy. The same preview still matches |
| Allow the reviewed 28 on this disposable pair | 100 | 100 | A second apply with a zero-file limit copies nothing |
| Resume normal sync | 100 | 100 | Both trees match the client's SHA-256 digest |

The first four rows apply to both commands. The last three apply only to `make partial-restore`. The [client reference](../file_receipts.py) uses paths and bytes fixed before contacting either server. Changing the directory, copy direction or byte count invalidates the exercise.

### How this particular failure happens

The test stops A's usual pull worker. Its stand-in uses [separate HTTP and gRPC ports](https://github.com/seaweedfs/seaweedfs/blob/7d7e06681dd40b3fd48be7d66b179ecdb31218e8/weed/pb/server_address.go#L46-L77) on the same test peer. B's metadata port is available. The HTTP port used by that worker to read chunks is deliberately unused. Neither site changes roles. The test needs no firewall changes or extra container privileges.

On this version, a failed [chunk copy](https://github.com/seaweedfs/seaweedfs/blob/7d7e06681dd40b3fd48be7d66b179ecdb31218e8/weed/replication/sink/filersink/filer_sink.go#L129-L135) can log a warning and return without creating the entry. The [sync processor](https://github.com/seaweedfs/seaweedfs/blob/7d7e06681dd40b3fd48be7d66b179ecdb31218e8/weed/command/filer_sync_jobs.go#L40-L69) can continue advancing. The exercise requires a warning for every selected file and two subsequent progress reports. It fails if it cannot establish the expected state. We observed the gap even after the normal worker resumed.

In a **separate** partition test, each side accepted 50 distinct files. After a 120-second wait A held 72 and B held all 100. The check before simulating disk loss refused to discard B. The original cause remains unknown. If `t02` fails again, it reports counts of distinct fixture paths with recent chunk warnings. Log rotation can remove evidence. Zero warnings cannot prove delivery.

In a [later DNS test](partition-rejoin.md), a full path comparison tied 19 missing files to 19 failed lookups.
That finding applies to the later run only.

## When this happens outside the lab

1. Stop application writes and both sync processes. Preserve both sites, independent receipts and logs. A missing entry may be an intentional deletion.
2. Reconcile a closed directory against a reviewed, immutable source. Neither site alone establishes the expected file set. [Check both copies against that record](../../docs/operations.md#compare-against-a-reviewed-record).
3. Inspect a read-only [restore preview](../../docs/operations.md#restore-only-missing-files). Stop on a conflict, unreadable entry or unaccounted deletion. Recover files missing everywhere from an independent backup.
4. Review paths, direction, limits and digest before authorizing any copy. Recheck both sites after sync resumes. An operator must separately decide when to reopen client writes.

## 한국어

### 하트비트가 정상인데 왜 파일이 28개나 없을까요?

SeaweedFS 3.85에서 확인용 파일은 양쪽에 도착했지만 앞서 성공 응답을 받은 파일 28개가 A에 없었습니다. 이 상태에서 B를 초기화하면 그 파일들은 두 사이트 모두에서 사라집니다.

기본 이미지 3.85와 Docker 또는 Podman이 있는 격리된 시험 호스트를 사용하세요. 공백 없는 시험 경로, 비어 있는 루프백 포트 18888과 28888, 시험용 서브넷 `10.99.0.0/24`가 필요합니다. 이미지를 미리 받으면 외부 연결 없이 진행할 수 있습니다. 저장소 루트에서 아래 명령 중 하나를 실행하세요.

- `make partial`은 두 사이트를 새로 만들고 합성 파일을 씁니다. 복구 미리보기에서 멈추며 파일을 복구하지 않습니다.
- `make partial-restore`는 별도의 새 시험 환경에서 미리보기와 복구를 모두 연습합니다. 운영 서버 주소를 입력받지 않습니다.

한 번에 하나씩 실행합니다. 두 명령은 기본적으로 종료 시 자신이 만든 시험 환경을 정리합니다.

| 단계 | A | B | 확인한 내용 |
| --- | ---: | ---: | --- |
| 처음 72개를 복제 | 72 | 72 | 양쪽에서 파일을 읽고 대조 |
| B에 28개를 추가 | 72 | 100 | A의 임시 동기화 프로세스는 변경 내역을 받지만 본문은 읽을 수 없음 |
| 원래 동기화 프로세스를 재시작 | 72 | 100 | 하트비트는 정상, 파일 대조는 불일치 |
| 양쪽 동기화를 멈추고 미리보기 | 72 | 100 | B에서 A로 28개, 총 84바이트 |
| 최대 27개로 제한 | 72 | 100 | 복사 전 거부. 다시 확인한 미리보기도 동일 |
| 시험 데이터 28개를 승인하고 복사 | 100 | 100 | 두 번째 적용은 추가 복사 0건 |
| 동기화 재개 | 100 | 100 | 양쪽 파일을 다시 읽어 독립 장부의 해시와 대조 |

마지막 세 단계는 복구 연습에서만 실행합니다. 방화벽이나 호스트 네트워크 설정은 변경하지 않습니다. 임시 프로세스에서 같은 시험 서버의 gRPC 포트는 그대로 사용하고 본문을 가져올 HTTP 포트만 사용하지 않는 값으로 바꿉니다. 3.85에서는 복사 오류를 기록한 뒤 다음 변경으로 넘어갈 수 있습니다. 28개 경로 각각의 경고와 그 뒤 두 번의 진행 기록을 확인하지 못하면 시험은 실패합니다.

**별개의 단절 시험**에서도 각자 50건을 받은 뒤 회선을 복구하고 120초를 기다렸지만 A에 72건, B에 100건이 남았습니다. B의 디스크를 초기화하는 단계는 중단됐습니다. 처음 단절 시험의 원인은 확정하지 못했습니다. `t02`가 다시 실패하면 동기화 프로세스의 최근 로그에서 본문 복사 경고가 나온 시험 경로 수를 출력합니다. 로그 보존 기간이 짧을 수 있으므로 경고가 없어도 장부를 확인하세요.

[이후의 이름 조회 시험](partition-rejoin.md#한국어)에서는 누락된 19개 경로에서 모두 이름 조회 오류를 확인했습니다. 이 결과로 앞선 시험의 원인까지 알 수는 없습니다.

### 실제 장애에서 확인할 사항

1. 양쪽의 애플리케이션 쓰기와 동기화를 멈추고 사본과 로그를 보존합니다. 한쪽의 삭제 요청이 아직 반영되지 않았을 수도 있습니다.
2. 쓰기가 끝난 디렉터리를 [독립적으로 승인한 원본과 대조](../../docs/operations.ko.md#검토한-기록과-비교하기)합니다. 두 서버의 목록만으로 기대한 파일 전체를 알 수는 없습니다.
3. [누락 파일 복구 절차](../../docs/operations.ko.md#누락된-파일만-복구)에 따라 미리보기를 검토합니다. 내용 충돌, 읽기 실패, 확인되지 않은 삭제가 있으면 중단합니다. 양쪽 모두에 없는 파일은 따로 보관한 백업에서 복구해야 합니다.
4. 경로와 방향, 한도, 해시를 검토한 뒤에만 복사를 승인합니다. 동기화 재개 후 양쪽 본문을 다시 읽습니다. 서비스 쓰기 재개는 운영자가 별도로 결정합니다.
