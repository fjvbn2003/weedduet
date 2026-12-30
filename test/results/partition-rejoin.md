# File 29 arrived. File 28 was missing.

[한국어](#한국어) · [Measurements](partition-rejoin.json) · [Test](../scenarios.sh) · [What to do first](../../docs/operations.md#after-a-link-outage)

During a network cut, A accepted 50 files and B accepted 50 others. Two minutes after reconnecting, **A held 81 files and B held all 100**. We read each path on both sites. All the files we could read had the expected contents.

Here are the 50 files written on B. Each square shows the HTTP response when we tried to read that file on A. Look at 28, then at 29 through 32.

![A returned 404 for file 28 and files 33 through 50. All other files from B returned 200 with the expected bytes.](partition-rejoin.svg)

A's pull worker had logged a chunk warning for **each of those same 19 paths**. All 19 requests for the contents failed to resolve B's container name. A second scan found the same gap. A check on the newest file, or a retry on a new directory, could miss a hole in the middle.

## How we checked

On 2026-12-30 we ran two containerized sites on one Ubuntu 24.04.5 VM, using rootless Podman 4.9.3 with CNI and SeaweedFS 3.85. We used [this revision](https://github.com/fjvbn2003/weedduet/tree/747bd786fc6e648b7a646ddaa58ad0ef5e67e244). We disabled DNS on the two client networks so only the shared link answered for peer names. Otherwise A could ask its private LAN for B and fail **before** the cut. We added a direct read of every client path and repeated the cut on ten new directories.

| How the worker found its peer | First directory, A | First directory, B | Ten new directories |
| --- | ---: | ---: | --- |
| Container name | 81 | 100 | All ten matched |
| Fixed address on a fresh pair | 100 | 100 | All ten matched |

Each new directory had its own 100 files and content digest. The later cuts used a 14-second comparison window. The first directory had a 120-second limit. The original failure still counted. These few runs cannot establish a failure rate.

We repeated the address test on another Ubuntu VM without the CNI DNS plugin.
The first directory and eight new ones matched on both sites. This was another pair of containers on one host.

In 3.85, the [chunk-copy error path](https://github.com/seaweedfs/seaweedfs/blob/7d7e06681dd40b3fd48be7d66b179ecdb31218e8/weed/replication/sink/filersink/filer_sink.go#L129-L135) can return without creating the entry. The [metadata processor](https://github.com/seaweedfs/seaweedfs/blob/7d7e06681dd40b3fd48be7d66b179ecdb31218e8/weed/command/filer_sync_jobs.go#L40-L69) can move on. Restoring name resolution alone does not prove an earlier file arrived.

Two other results are easy to confuse with this one.

- In the [public Podman run](https://github.com/fjvbn2003/weedduet/actions/runs/52767007679/job/163321838995), A had 56 files and B had 100. The guard stopped the disk-loss test. The log counted 44 warning paths and 44 missing files. It lacked the full path comparison and the underlying errors, so we cannot assign a cause.
- In the [28-file recovery exercise](partial-transfer.md), we deliberately blocked the worker's HTTP reads. It has a different starting point and a known copy budget.

## What if the file count and size both match?

We put one site on each of two Ubuntu VMs on different KubeVirt workers. This time the sites used fixed addresses over WireGuard. We blocked the tunnel for 9.6 seconds. Each client wrote 50 distinct files and got 50 HTTP 201 responses. While the link was down, each site could read only its own 50. A reported `b_unavailable`.

After reconnecting, we read all 100 files on each site. Both matched the [client record](../file_receipts.py). We left the servers alone and changed **one byte in a separate offline copy** of `a-1.txt`, from `a1` to `x1`. Then we generated a second reference with [review_tree.py](../../examples/review_tree.py).

| Reference given to `duet-lab collect` on each VM | Files | Bytes | Result on both VMs |
| --- | ---: | ---: | --- |
| One byte changed offline | 100 | 282 | `tree_mismatch`, exit 1 |
| Original client record | 100 | 282 | `duet_weedduet_tree_verified=1`, exit 0 |

Both checks completed (`duet_collector_success=1`). If you see a mismatch, keep both copies and check where the reference came from before deciding which file to restore. We knew which copy was right because we had recorded the writes independently.

[Two-VM measurements and both digests](ubuntu/partition-pair.json) · [Rebuild the two references locally](../test_partial_transfer.py)

## Repeat on a disposable host

Use a dedicated Docker or Podman host with the [test prerequisites](partial-transfer.md#try-this-on-a-disposable-host). Run one exercise at a time. Both commands write test data, disconnect the shared network, restore the same address and remove the pair on exit.

```sh
test/scenarios.sh t01 t02
make partition-names
```

The first command uses the two reserved link addresses. The second uses the container names and can fail. With Podman it checks DNS on the new link before starting the servers. For CNI on our Ubuntu guest, the missing packages were `dnsmasq-base` and `golang-github-containernetworking-plugin-dnsname`. Check the backend with `podman info --format '{{.Host.NetworkBackend}}'`. The address test needs no DNS plugin.

Both runs require all 100 files and their expected bytes. If `t02` fails, look at `missing`, `also_warned` and `missing_with_lookup_failure` for each pull worker. These refer to the original failed comparison. Log rotation can hide warnings. An incomplete report cannot establish which paths overlap. Neither test repairs its files.

## 한국어

### 29번은 왔는데 28번이 없었다

두 사이트 사이의 연결을 끊고 A와 B에 서로 다른 파일을 50개씩 썼습니다. 연결을 복구하고 120초를 기다렸더니 **A에는 81개, B에는 100개**가 있었습니다. 양쪽에 100개 경로를 하나씩 요청했습니다. 읽을 수 있었던 파일은 모두 원래 내용과 같았습니다.

아래는 B에서 쓴 파일 50개를 A에 요청한 결과입니다. 밑줄이 있는 칸에서 404 응답이 왔습니다.

![A에서 28번과 33~50번이 빠졌습니다. 29~32번은 모두 읽혔습니다.](partition-rejoin.svg)

28번은 없는데 29~32번은 있었습니다. 33번부터 다시 빠졌습니다. A의 동기화 로그를 보니 **빠진 19개 경로 모두** 본문을 가져올 때 B의 컨테이너 이름을 주소로 바꾸지 못했습니다. 두 번째로 읽었을 때도 같은 파일이 없었습니다.

### 이름과 고정 주소를 각각 써 봤습니다

2026년 12월 30일, Ubuntu 24.04.5 VM 한 대에 컨테이너로 두 사이트를 구성했습니다. SeaweedFS 3.85, 루트리스 Podman 4.9.3과 CNI를 썼습니다. [시험 코드](https://github.com/fjvbn2003/weedduet/tree/747bd786fc6e648b7a646ddaa58ad0ef5e67e244)에서 두 클라이언트용 네트워크의 DNS를 끄고 공유망에서만 상대 이름을 찾게 했습니다. 그 전에는 A가 자기 쪽 네트워크에 B의 이름을 물어봐서 시험을 시작하기도 전에 연결이 실패했습니다.

| 상대를 찾는 방법 | 첫 디렉터리의 A | 첫 디렉터리의 B | 새 디렉터리 10개 |
| --- | ---: | ---: | --- |
| 컨테이너 이름 | 81개 | 100개 | 모두 일치 |
| 새 시험 환경에서 고정 주소 사용 | 100개 | 100개 | 모두 일치 |

첫 시험의 비교 시간은 최대 120초였습니다. 이어 새 디렉터리에서 같은 방식으로 통신을 열 번 끊고 복구했습니다. 회차별로 14초까지 기다리고, 그때 쓴 파일 100개의 내용과 경로를 대조했습니다. 뒤의 열 번이 성공해도 처음 빠진 파일이 복구됐다는 뜻은 아닙니다. 이 결과만으로 장애 빈도를 추정할 수도 없습니다.

CNI의 DNS 플러그인이 없는 다른 Ubuntu VM에서도 고정 주소를 시험했습니다. 첫 디렉터리와 새로 만든 여덟 디렉터리 모두 양쪽이 일치했습니다. 이때도 호스트 한 대에 두 사이트를 띄웠습니다.

3.85에서는 [파일 본문을 복사할 때 오류가 나면](https://github.com/seaweedfs/seaweedfs/blob/7d7e06681dd40b3fd48be7d66b179ecdb31218e8/weed/replication/sink/filersink/filer_sink.go#L129-L135) 항목을 만들지 않고 돌아올 수 있습니다. [변경 내역을 처리하는 코드](https://github.com/seaweedfs/seaweedfs/blob/7d7e06681dd40b3fd48be7d66b179ecdb31218e8/weed/command/filer_sync_jobs.go#L40-L69)는 다음 작업으로 넘어갈 수 있습니다. 이름 조회가 정상으로 돌아와도 앞서 쓴 파일을 다시 읽어야 합니다.

### 44개와 28개가 빠진 시험은 따로 했습니다

- [공개 Podman 시험](https://github.com/fjvbn2003/weedduet/actions/runs/52767007679/job/163321838995)에서는 A에 56개, B에 100개가 남아 디스크 손실 시험을 중단했습니다. 누락 수와 경고가 난 경로 수가 각각 44개였습니다. 경로 전체를 대조한 기록이나 개별 오류가 없어 원인은 알 수 없습니다.
- [28개 파일 복구 훈련](partial-transfer.md#한국어)에서는 동기화 프로세스가 HTTP로 본문을 읽지 못하도록 일부러 막았습니다. 실제 장애에 이 훈련의 복사 한도를 그대로 쓰면 안 됩니다.

### 파일 수와 크기가 같으면 안심해도 될까요?

이번에는 서로 다른 KubeVirt 워커에 Ubuntu VM을 한 대씩 만들고 각 VM에 사이트를 하나씩 띄웠습니다. 두 사이트는 WireGuard 안에서 고정 주소를 썼습니다. 통신을 9.6초간 막고 양쪽에 서로 다른 파일을 50개씩 썼습니다. 모두 HTTP 201 응답을 받았지만 각 사이트에서는 그쪽에 쓴 50개만 읽을 수 있었습니다. A에서 확인하니 `b_unavailable`이 나왔습니다.

다시 연결한 뒤 양쪽에서 파일 100개를 모두 읽어 [쓰기를 보낸 쪽의 기록](../file_receipts.py)과 대조했습니다. 전부 일치했습니다. 서버는 그대로 두고 **따로 보관한 사본**에서 `a-1.txt`의 내용만 `a1`에서 `x1`로 한 바이트 바꿨습니다. [review_tree.py](../../examples/review_tree.py)로 새 대조 목록을 만들었습니다.

| 각 VM에서 `duet-lab collect`에 건넨 대조 목록 | 파일 수 | 바이트 | 양쪽 검사 결과 |
| --- | ---: | ---: | --- |
| 사본에서 한 바이트 변경 | 100 | 282 | `tree_mismatch`, 종료 코드 1 |
| 처음 쓴 내용으로 만든 목록 | 100 | 282 | `duet_weedduet_tree_verified=1`, 종료 코드 0 |

두 경우 모두 수집은 성공했습니다(`duet_collector_success=1`). 이번에는 쓰기 기록을 별도로 보관해 두어 어느 쪽이 맞는지 알 수 있었습니다. 운영 중에 불일치가 나오면 양쪽 사본을 보존하고 대조 목록의 출처부터 확인하세요.

[두 VM의 측정값과 해시](ubuntu/partition-pair.json) · [대조 목록 두 개를 다시 만드는 시험](../test_partial_transfer.py)

### 직접 확인하기

[준비 사항](partial-transfer.md#한국어)을 확인한 뒤 격리된 시험 호스트에서 한 번에 하나씩 실행하세요. 두 명령 모두 새 시험용 데이터를 쓰고 통신을 끊었다가 같은 주소로 다시 연결합니다. 기본 설정에서는 종료할 때 시험 환경을 지웁니다.

```sh
test/scenarios.sh t01 t02
make partition-names
```

첫 명령은 공유망의 고정 주소를 씁니다. 두 번째는 이름을 쓰므로 실패할 수 있습니다. Podman에서는 서버를 시작하기 전에 새 공유망의 DNS 설정을 확인합니다. `podman info --format '{{.Host.NetworkBackend}}'`로 백엔드를 확인하세요. CNI를 쓴 이번 Ubuntu VM에서는 `dnsmasq-base`와 `golang-github-containernetworking-plugin-dnsname`이 빠져 있었습니다. 주소로 시험할 때는 DNS 플러그인이 없어도 됩니다.

두 시험 모두 원래 쓴 100개 파일의 경로와 내용이 일치해야 통과합니다. 실패하면 각 동기화 프로세스의 `missing`(이쪽에 없는 파일), `also_warned`(그중 경고가 있는 파일), `missing_with_lookup_failure`(그중 이름 조회가 실패한 파일)를 확인하세요. 처음 실패한 비교 결과를 씁니다. 로그가 오래되어 사라지면 경고가 안 보일 수 있습니다. 비교 결과가 불완전하면 경로 일치 여부를 판단할 수 없습니다. 두 시험 모두 자동으로 파일을 복구하지 않습니다.

[측정값](partition-rejoin.json) · [실제 장애에서 먼저 할 일](../../docs/operations.ko.md#연결이-끊긴-뒤)
