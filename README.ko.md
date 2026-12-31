# weedduet

[English](README.md) · [그림으로 보기](#하트비트가-돌아온-뒤에도-빠진-파일-28개) · [빠른 시작](#빠른-시작) · [모니터링과 복구](docs/operations.ko.md) · [Wiki](https://github.com/fjvbn2003/weedduet/wiki) · [기여 안내](CONTRIBUTING.ko.md) · [보안 제보](SECURITY.md) · [![CI](https://github.com/fjvbn2003/weedduet/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/fjvbn2003/weedduet/actions/workflows/ci.yml)

**두 사업장에 SeaweedFS 파일을 한 벌씩 두고, 연결이 끊겨도 로컬에서 읽습니다.**
[S3 쓰기 권한](docs/s3.ko.md)을 한쪽에만 주고, 장애 후 두 사본을 바이트 단위로
비교하세요. 복구 전에 변경 경로와 전송량을 제한할 수 있습니다.
루트리스 Podman 또는 Docker에서 실행합니다.

[하트비트가 정상인데 파일 100개 중 28개가 없었던 실험](https://fjvbn2003.github.io/duet-lab/cases/ko/weedduet.html). 파일 본문 전송을 의도적으로 끊었습니다. 양쪽 사본을 보존하고 독립된 기록과 실제 본문을 대조한 뒤 복구를 결정하세요. [전송 중단 재현 절차](test/results/partial-transfer.md)를 확인하세요. [설치 없이 재생](https://fjvbn2003.github.io/duet-lab/?engine=seaweedfs&lang=ko).

## 두 서버가 응답해도 늦어지는 하트비트

`main`에서 **Code → Download ZIP**을 선택하고 압축을 푼 `weedduet-main` 폴더에서 실행하세요. Git으로 받았다면 저장소 최상위 폴더를 사용하세요.

[별도 시험](test/results/two-guest.json)에서 두 VM 사이의 연결을 끊고 A에 `v2`를 썼습니다. Python 3.9 이상으로 양쪽에서 파일 하나를 읽은 기록을 재생합니다. 서버 접속이나 설정 변경은 없습니다.

```sh
python3 -I -B test/replay.py --lang ko
```

예상 출력

```text
weedduet  기록 재생
연결  A=v1  B=v1  검사 통과
단절  A=v2  B=v1  heartbeat_stale
재연결  A=v2  B=v2  검사 통과
```

관측 요청에는 두 서버 모두 응답했지만 하트비트는 늦었습니다. 재연결 뒤에 대조한 파일은 한 개입니다. 복구 전에 쓰기를 멈추고 보관한 파일 목록과 실제 내용을 대조하세요.

### 하트비트가 돌아온 뒤에도 빠진 파일 28개

[![B의 파일 100개 중 A에 도착한 본문은 72개입니다. 양쪽 하트비트는 계속 갱신됩니다.](docs/recovery.ko.svg)](https://fjvbn2003.github.io/duet-lab/flow.html?tool=weedduet&lang=ko&step=1)

위 실험에서는 하트비트가 늦었습니다. 아래 실험에서는 B에서 A로 파일을 보냈고, 하트비트가 돌아온 뒤에도 A에는 100개 중 72개만 있었습니다. 쓰기와 동기화를 멈춘 뒤 빠진 경로와 파일 내용을 별도 목록과 대조했습니다.

[직접 조작하기](https://fjvbn2003.github.io/duet-lab/flow.html?tool=weedduet&lang=ko&step=1) · [짧은 GIF 보기](https://fjvbn2003.github.io/duet-lab/animations/weedduet.ko.gif) · [복구 전 확인 순서](https://github.com/fjvbn2003/duet-lab/wiki/Recovery-decisions-KO)

## 배포 전 확인 사항

하트비트가 돌아와도 이전 파일이 빠져 있을 수 있습니다. 복구할 때는 앱이 저장을
확인한 경로와 실제로 읽을 수 있는 파일을 대조하세요. 도구는 Python 표준 라이브러리만 씁니다.

- `up`과 `down`은 노드마다 컨테이너 두 개를 시작하고 중지합니다.
  `quadlet`은 같은 구성을 Podman 유닛으로 만듭니다.
- `status`는 시험 파일이 상대 노드에 도착하는지 확인합니다.
- 두 트리를 비교할 때 [미리 기록한 해시](test/results/verify-scope.md#한국어)가 있으면
  양쪽의 같은 파일이 똑같이 잘못 덮어써진 경우도 찾을 수 있습니다.
- `repair`는 누락됐거나 오래된 파일을 복사합니다. 기존 파일을 덮어쓸 수 있습니다.
  먼저 `--dry-run`으로 방향과 경로를 확인하세요. `--max-paths`나 `--max-bytes`
  한도를 넘으면 복사 전에 전체 계획을 거부합니다.
- `version`으로 실행 환경과 이미지 버전을 확인합니다. 외부망에 접속할 수 없다면
  `bundle`로 만든 묶음을 대상 서버에서 `load`로 불러옵니다.

[설계 노트](docs/design.md) · [실측한 시나리오](docs/scenarios.md) · [예시](examples/README.md) · [변경 기록](CHANGELOG.md)

> **중요한 파일을 저장하기 전** 한쪽에서만 쓰기를 허용하고 별도 백업을 복원해 보세요.
> 두 파일러 모두 통신이 끊겨도 쓰기를 받을 수 있습니다. 나중에 쓴 내용이 상대의
> 사본을 보관하지 않고 덮어쓸 수 있고, 복제 전에 장애가 나면 응답을 받은 쓰기도
> 유실될 수 있습니다. 자동 승격이나 이전 쓰기 노드 차단 기능은 없습니다.
> 목록이 남아 있어도 파일을 읽지 못할 수 있습니다. 쓰기를 멈추고
> [실제 데이터를 검증](docs/operations.ko.md#파일-내용-검증)한 뒤 복구할 버전을 직접 결정하세요.

## 잃을 수 있는 것

복제는 동기가 아니라 비동기입니다. 노드는 쓰기가 자기 쪽에 기록되는 즉시
응답합니다. 상대 노드는 그 뒤에 당겨 갑니다. 두 번째 사본을 기다리는 단계는
없습니다.

| 상황 | 잃는 것 | 실측 여부 |
|---|---|---|
| 쓰기에 응답한 직후 그 노드가 망가짐 | 상대 노드가 아직 당겨 가지 못한 쓰기 전부 | 작은 파일이 상대 노드에 생길 때까지 걸린 시간은 3~4 ms(x86_64, Podman), 14~16 ms(arm64, Docker)였습니다. 20 MB 파일은 0.31~0.32초, 0.6~0.7초였습니다. 부하 중에 노드를 죽였을 때 실제로 몇 건을 잃는지는 미실측입니다. |
| 회선이 끊긴 채로, 다시 이어지기 전에 한 노드가 망가짐 | 회선이 끊긴 뒤 그 노드에 쓴 것 전부 | 설계에서 따라 나오는 결과입니다. 시나리오로 재지는 않았습니다(미실측). |
| 서로 닿지 않는 동안 양쪽이 같은 경로를 바꿈 | 먼저 쓴 쪽. 수정 시각이 늦은 쪽이 양쪽에 남고, 덮어쓴 파일의 이전 버전은 남지 않습니다 | t03 |
| 한쪽은 지우고 다른 쪽은 고침 | 수정본을 읽을 수 있으면 삭제가 되돌아갑니다. 수정본도 손상됐으면 별도 백업이 필요합니다 | t03 |
| 같은 초에 양쪽이 같은 경로에 씀 | 둘 중 한 판. `repair`가 체크섬이 큰 쪽을 고릅니다 | t03 |

쓰기 한 건도 잃으면 안 되는 데이터(잔액, 원장처럼 뒤로 돌아가면 안 되는 값)에는
이 비동기 복제 구성으로 무손실을 보장할 수 없습니다. 두 노드의 상태를 운영자가
대조하고 정리할 때까지 애플리케이션의 쓰기를 중지하세요.

<a id="실측으로-확인한-함정-셋"></a>

## 복제 시험에서 발견한 문제 세 가지

셋 모두 SeaweedFS 3.85에서 확인했습니다. 앞의 둘은 두 시험 호스트에서 똑같이
나타났고, 셋째는 한 호스트에서만 나타났습니다.

1. **같은 초에 쓴 두 쓰기는 저절로 맞춰지지 않습니다.** `filer.sync`는 수정
   시각을 비교하는데, 수정 시각은 초 단위입니다. 끊긴 동안 양쪽이 같은 경로에
   같은 초에 쓰면, 회선이 돌아온 뒤에도 각자 자기 판을 그대로 갖고 있습니다.
   `verify`는 `content differs`로 알려 주고, `repair`는 체크섬이 큰 판을
   반대쪽에 복사합니다. 어느 쪽 운영자가 돌려도 결과가 같습니다.
2. **삭제와 수정이 엇갈리면 파일이 한쪽에만 남습니다.** A가 지우고 B가 나중에
   고치면 A에는 B의 수정본이 있고 B에는 아무것도 없습니다. A가 고치고 B가
   나중에 지우면 그 반대입니다. `repair`를 돌리기 전까지 이 상태로 남고,
   `repair`는 파일을 다시 복사합니다. `repair`는 지우지 않으므로 지운 파일이
   돌아올 수 있습니다. 한 [CI 실행](https://github.com/fjvbn2003/weedduet/actions/runs/49349069315)에서는
   남은 파일이 목록에 9바이트로 표시됐으나 GET 응답은 0바이트였습니다.
   이때 `repair`는 복사를 거부했습니다. `verify --read-data`로 확인하세요.
3. **다시 붙은 동기화가 원본에 새 변경이 생길 때까지 멈춰 있을 수 있습니다.**
   x86_64 Podman 호스트에서, weedduet에 심박이 없던 때의 일입니다. 노드 B가
   꺼진 사이 A에 쓴 파일 200개가 B를 다시 켠 뒤에 하나도 오지 않았습니다. 한
   번은 25초 뒤에 0개였고, 다른 한 번은 3분 30초 뒤에도 0개였습니다. A에
   평범한 쓰기를 한 번 하자 1초 뒤 첫 확인에서 200개가 모두 와 있었습니다.
   arm64 Docker 호스트에서는 같은 실험(심박 없는 `filer.sync`)을 두 번 했는데
   이 현상이 나오지 않았고, 200개가 5초 안에 B에 도착했습니다. 무엇이 차이를
   만드는지는 모릅니다. weedduet은 새 변경이 늘 생기도록 노드마다 5초에 한 번
   작은 심박 파일을 씁니다. 끄지 마십시오.

[파일은 양쪽에 4개씩인데 5개 경로가 달랐던 실험](test/results/conflict-repair.md#한국어)에서
`filer.sync`와 수리가 끝난 뒤에도 남은 충돌을 확인하세요. 양쪽 파일이 똑같이
잘못 바뀌었을 때는 따로 보관한 [파일 트리 해시](test/results/verify-scope.md#한국어)로
대조할 수 있습니다.

[누락된 파일만 복구](docs/operations.ko.md#누락된-파일만-복구)할 때는 따로 승인한
해시를 `restore-missing`에 넣어 두 서버를 대조하세요. 기본 미리보기는 쓰지
않고, 충돌이 있으면 복사 전에 중단합니다. [27개 파일 복구 시험](test/results/restore-missing.md#한국어).

**하트비트가 정상인데도 파일이 빠질 수 있을까요?** [두 사이트 실습](test/results/partial-transfer.md#한국어)에서
A에는 72개, B에는 100개가 있었습니다. 격리된 시험 호스트에서 `make partial`로
28건의 복구 계획을 확인하세요. `make partial-restore`는 새 시험 환경에서
복구까지 진행합니다. 두 명령 모두 시험용 파일을 생성합니다.

**29번은 왔는데 28번은 없었습니다.** [B에서 쓴 파일 50개를 A에서 다시 읽었더니](test/results/partition-rejoin.md#한국어)
28번과 33~50번에서 404 응답이 왔습니다. 19개 모두 A의 동기화 로그에 이름 조회 오류가 남았습니다.

## 시험한 환경

**장애 때 왜 다른 코드가 나올까요?** 이 페이지 위쪽의 기록에서는
하트비트가 늦어져 `heartbeat_stale`이 나옵니다. [Ubuntu 시험](test/results/ubuntu/two-guest.json)에서는
A에서 B로 접속할 수 없어 `b_unavailable`이 나왔습니다. 각 서버에서 파일을 직접
읽으니 A는 `v2`, B는 `v1`이었습니다. 한 곳에서만 읽으면 이 차이를 알 수 없습니다.

[재시작 시험](test/results/ubuntu/rolling-reboot.json)에서는 서버를 다시 시작할 때마다
동기화 컨테이너도 교체되는지 확인했습니다. 각 VM을 재부팅한 뒤에는 두 곳에서
파일을 읽고 다음 버전을 썼습니다.

서비스를 재시작할 때는 잘 되다가 [B를 재부팅하자 서버가 뜨지 않았습니다](test/results/ubuntu/quadlet-start.json).
이미 멈춘 동기화 컨테이너가 이전 서버의 네트워크를 계속 참조하고 있었습니다.
[같은 오류가 나면](docs/operations.ko.md#재부팅-후-dependent-containers-오류가-날-때)
먼저 어느 서비스가 만든 컨테이너인지 확인하세요. 예전 유닛에는 이번 검사에 필요한
라벨이 없습니다. 유닛 두 개를 함께 다시 만들고, 그때 쓴 Python과 실행 파일은
같은 경로에 두세요.

시험을 마치고 서버를 멈출 때는 양쪽 모두 종료 코드가 **137**이었습니다.
Podman의 제한 시간을 10초에서 60초로, systemd는 60초에서 90초로 늘려 다시 시험하니
[두 서버 모두 정상 종료했습니다](docs/operations.ko.md#서버가-정상-종료됐는지-확인하기).

상태: 실험 단계(0.1.0)입니다. 아래의 모든 실행은 `test/scenarios.sh`이고, 두
노드는 **한 대의 기계** 안에서 컨테이너로 흉내 냈습니다. [별도의 VM 두 대 시험](test/results/operations.md)에서는
세 번째 VM에서 두 파일 서버에 각각 접속할 수 있었습니다. 서버 간 복제만 끊었을 때
하트비트가 늦어지는 현상을 감지했습니다. [시나리오 세부 내용](docs/scenarios.md).

| 환경 | 날짜(UTC) | weedduet | 런타임 | SeaweedFS 이미지 | 결과 | 로그 |
|---|---|---|---|---|---|---|
| Rocky Linux 9.8, x86_64, 커널 5.14.0-687.10.1.el9_8. KVM 게스트 한 대, 2 vCPU, 3.6 GiB | 2026-12-10 | 0.1.0 | Podman 5.8.2, rootless | `chrislusf/seaweedfs:3.85` (`30GB 3.85 7d7e06681`, linux/amd64), 이미지 id `sha256:44f6b5f27b1a…51d1` | 검사 32개 가운데 32개 통과를 두 번, t01~t09, 380초와 379초 | [1회차](test/results/x86_64-podman-20261210-rerun1.log), [2회차](test/results/x86_64-podman-20261210-rerun2.log) |
| macOS 26.5.2, arm64. Docker Desktop(리눅스 VM, 커널 7.0.12, CPU 10개, 7.7 GiB) | 2026-12-10 | 0.1.0 | Docker 29.7.2 | `chrislusf/seaweedfs:3.85` (`30GB 3.85 7d7e06681`, linux/arm64), 인덱스 digest `sha256:49312939c00c…296a` | 검사 28개 가운데 28개 통과를 두 번, 336초와 338초. t08은 스스로 건너뜁니다(Quadlet은 Podman 기능) | [1회차](test/results/arm64-docker-20261210-run1.log), [2회차](test/results/arm64-docker-20261210-run2.log) |
| Ubuntu 26.04.1, x86_64, 커널 7.0.0-1024-azure. GitHub Actions 러너 `ubuntu-latest`(이미지 `ubuntu-26.04` 20261207.23.1) | 2026-12-10 | 0.1.0 | Docker 29.4.2 | `chrislusf/seaweedfs:3.85` (`30GB 3.85 7d7e06681`, linux/amd64), 인덱스 digest `sha256:49312939c00c…296a` | 검사 28개 가운데 28개 통과, 343초. lint 작업도 통과. t08은 스스로 건너뜁니다 | [CI 실행](test/results/x86_64-docker-20261210-ci.log) |

로그마다 맨 위에 전체 판 번호와 digest가 찍혀 있습니다. Podman 호스트의 이미지
id는 레지스트리에 있는 그 태그의 linux/amd64 이미지 config digest와 같고,
arm64의 digest는 레지스트리의 태그 digest와 같습니다(2026-12-11에 Docker Hub
와 대조). CI 러너가 태그를 받을 때 찍은 digest는 arm64 호스트의 것과 같습니다.
두 런타임이 보여 주는 이미지 id는 서로 비교할 수 없습니다.
[설계 노트](docs/design.md#bundle-and-load)에 이유가 있습니다.

x86_64 Podman의 수치는 0.1.0을 공개한 뒤에 다시 잰 값입니다. 처음 수치를 낸
실행은 앞쪽 약 2분 동안 같은 2 vCPU 기계에서 돌던 다른 시험 작업과 겹쳤는데,
그때 쓰던 확인 절차가 이를 잡지 못했습니다. 검사 32개는 모두 통과했지만 그
실행의 시간값은 이제 쓰지 않습니다. 표의 두 실행은 다른 작업이 없는
상태에서 쟀고, 시작할 때와 실행 중 30초마다, 그리고 끝난 뒤에 확인했습니다.
무엇이 얼마나 달랐는지는 [test/results/README.md](test/results/README.md)에
있습니다.

마지막 행은 이 저장소의 GitHub Actions 워크플로가 처음 돈 결과입니다
([실행 48620691607](https://github.com/fjvbn2003/weedduet/actions/runs/48620691607),
0.1.0을 push 했을 때). lint 작업이 통과했고 시나리오 작업은 검사 28개 가운데
28개를 통과했습니다. 여럿이 함께 쓰는 러너에서 한 번 돈 값이고 로그에 CPU 수와
메모리가 찍히지 않으므로, 시간값은 그 로그에만 두고 아래 표에는 넣지 않았습니다.
위의 배지가 지금의 결과입니다.

라이선스는 [MIT No Attribution](LICENSE)입니다.

<a id="왜-한-클러스터를-두-서버에-걸치지-않는가"></a>

## 두 서버에 독립된 클러스터를 두는 이유

[B를 멈추고 같은 파일을 올린 시험](test/results/conflict-repair.md#b가-멈췄을-때-a는-새-파일을-받을까요)에서
마스터가 A에 있는 단일 클러스터는 기존 파일을 계속 읽을 수 있었지만
`001` 사본을 둘 볼륨이 부족해 새 파일을 거부했습니다. 독립된 두 사이트에서는
A가 파일을 받았고 B가 복귀한 뒤 양쪽에서 읽을 수 있었습니다.
`make compare`로 재현할 수 있습니다. 기본 복제 시험에서는 3.85의
[초기 쓰기 가능 볼륨 6개](https://github.com/seaweedfs/seaweedfs/blob/3.85/weed/topology/volume_growth.go#L50-L56)가
**양쪽에 모두** 등록된 뒤에 B를 멈추고 각 볼륨의 위치를 다시 확인합니다.
첫 파일이 양쪽에 있어도 다른 볼륨은 생성 중일 수 있습니다. 시간이 초과되면
비교 결과를 판정할 수 없습니다. 복제 불가 오류를 받고 해당 경로가 없을 때만
쓰기 거부로 판정합니다.

업로드 성공 전에 사본이 두 개 필요하면 기본 복제 정책을 우선 검토하세요.
마스터가 한 대인 구성의 가용성은 별도로 검토해야 합니다. 독립 사이트는
연결이 끊겨도 쓰기를 받는 대신 복제 전에는 사본이 하나뿐일 수 있고,
동시에 편집한 내용은 직접 대조해야 합니다.

## 빠른 시작

처음에는 실제 계정과 데이터가 없는 시험용 노드 두 대를 사용하세요. [설치와 롤백](https://github.com/fjvbn2003/duet-lab/blob/main/docs/deployment.ko.md)에서 검증한 클라이언트를 준비하는 방법을 확인하세요. 도구를 이전 버전으로 돌려도 파일 변경은 그대로 남습니다.

두 서버에 Podman(4.9.3 및 5.8.2에서 검증) 또는 Docker(29.7.2에서 검증),
Python 3.6 이상(3.9에서 검증), SeaweedFS 이미지가 있어야 합니다.
기본 설정은 로컬 루프백에서만 파일러를 열고 S3를 끕니다. 아래 두 IP를 각자
암호화한 전용망 주소로 바꾸고, 양쪽 방화벽에서 상대 서버만 8888·18888에
접속할 수 있게 하세요. 서비스 계정이 쓸 수 있는 데이터 디렉터리를 준비합니다.

`--peer`에는 상대 호스트에 예약한 전용망 주소를 넣습니다. 재시작하면 바뀌는 컨테이너 IP는 피하세요.
이름을 쓴다면 재연결할 때 양쪽 동기화 프로세스에서 이름이 풀리는지 확인하고 [이전에 쓴 파일도 대조](docs/operations.ko.md#연결이-끊긴-뒤)하세요.

```sh
# node-a 에서
bin/weedduet up --peer 10.52.0.2 --data /srv/weedduet --node-id node-a \
  --publish 10.52.0.1:8888:8888 --publish 10.52.0.1:18888:18888
# node-b 에서
bin/weedduet up --peer 10.52.0.1 --data /srv/weedduet --node-id node-b \
  --publish 10.52.0.2:8888:8888 --publish 10.52.0.2:18888:18888

# 두 filer 에 모두 닿는 곳에서
export WEEDDUET_A_URL=http://10.52.0.1:8888 WEEDDUET_B_URL=http://10.52.0.2:8888
bin/weedduet status
bin/weedduet verify --wait 60
```

```text
A http://127.0.0.1:18888       up, SeaweedFS 30GB 3.85 7d7e06681
B http://127.0.0.1:28888       up, SeaweedFS 30GB 3.85 7d7e06681
replication A -> B: ok, 56 ms
replication B -> A: ok, 59 ms
HEALTHY
A http://127.0.0.1:18888: 0 files   B http://127.0.0.1:28888: 0 files
IDENTICAL
```

(arm64 Docker 시험 호스트에서 시험 장치를 막 띄운 직후의 출력입니다. 시험 장치는
두 filer를 로컬 포트로 열어 둡니다.)

기본 런타임은 Podman입니다. Docker를 쓰려면 `--runtime docker`를 주거나
`WEEDDUET_RUNTIME=docker`를 설정합니다.

파일러는 인증 없이 파일을 수정하고 삭제할 수 있습니다. 애플리케이션에는
[인증된 S3 접속 방법](docs/s3.ko.md)을 사용하고 포트 8333만 허용하세요.
쓰기 권한에는 삭제도 포함됩니다. 장애 중에는 읽기 노드에 쓰기를 열지 않습니다.
[배포 예시](examples/README.md)도 참고하세요.

### 인터넷이 없는 서버

이미지가 있고 서버와 CPU 아키텍처가 같은 기계에서 묶음을 만듭니다.

```sh
bin/weedduet bundle --out weedduet-bundle
```

```text
wrote weedduet-bundle: seaweedfs-3.85-amd64.tar (119 MB, linux/amd64), weedduet, bundle.json, SHA256SUMS
next: copy the directory to both servers and run `./weedduet load .` inside it
```

폴더를 서버마다 가져간 뒤 다음을 실행합니다.

```sh
cd weedduet-bundle
./weedduet load .       # SHA256SUMS 를 확인한 다음 podman load(또는 docker load)
./weedduet version      # 이미지 id 와, 실제로 돌게 될 SeaweedFS 판
```

`load`는 `SHA256SUMS`와 맞지 않는 파일과, CPU 아키텍처가 다른 이미지를
거부합니다. `bundle`은 이미지를 내려받지 않습니다. 이 호스트에 이미 있는 이미지를
저장할 뿐입니다. arm64 tar는 49 MB였습니다.

<a id="up-으로-띄운-노드-업그레이드"></a>

### `up`으로 시작한 노드 업그레이드

실행 중인 컨테이너는 처음 만들 때의 스크립트를 계속 씁니다. 한 번에 한 노드씩
`down`을 실행한 뒤 원래 옵션 그대로 `up`을 다시 실행하십시오. 데이터는 남습니다.
`status`가 `HEALTHY`를 보고하면 다른 노드로 넘어갑니다.

<a id="systemd-로-띄우기-rootless-podman"></a>

### rootless Podman 컨테이너를 systemd로 시작하기

업그레이드한 뒤에는 **유닛 두 개를 모두 다시 생성**하고 systemd를
다시 읽어 들이세요. 파일러가 정상이어도 복제 서비스는 멈춰 있을 수 있습니다.
Ubuntu 24.04의 Podman 4.9.3과 Rocky Linux 9.8의 Podman 5.8.2에서
`t08`로 두 서비스의 기동, 양방향 파일 복제와 트리 일치를 확인했습니다.

```sh
bin/weedduet quadlet --peer 10.52.0.2 --data /srv/weedduet --node-id node-a \
  --publish 10.52.0.1:8888:8888 --publish 10.52.0.1:18888:18888
systemctl --user daemon-reload
systemctl --user start weedduet weedduet-sync
loginctl enable-linger "$USER"     # 켜지 않으면 로그아웃할 때 컨테이너가 함께 멈춥니다
```

## 운영 상태 확인

설정이 끝나면 주기적인 점검에는 읽기 전용 `check`를 사용합니다.
두 파일러에 복제된 하트비트의 경과 시간을 확인합니다. `status`는 기본적으로 실제 쓰기를 시도합니다.

```sh
bin/weedduet check --json
bin/weedduet check --prometheus --max-age-seconds 30
```

정상은 종료 코드 0, 이상 감지는 1입니다. 위 기준값은 예시입니다.
표시 파일도 남기지 않는 `repair --dry-run --max-paths 50`으로 계획을 보고, 쓰기를 멈춘 뒤 삭제된 파일이 되살아나지 않는지 확인합니다.

[HAProxy 예제](docs/routing.ko.md#haproxy)는 A의 파일러만 앱에 연결합니다.
한쪽이 끊긴 뒤에는 두 서버가 정상으로 돌아와도 운영자의 승인을 기다립니다.
이전 자동 전환 예제와 포트가 다릅니다. 직접 접속은 따로 차단하세요.

[운영 가이드](docs/operations.ko.md)에서 지표와 복구 순서를 확인하거나
[Duet Lab](https://github.com/fjvbn2003/duet-lab/blob/main/README.ko.md)에서
`./duet-lab run seaweedfs --report replay.html`로 임시 노드 두 대의 통신 단절을 재현할 수 있습니다.

## 명령

| 명령 | 하는 일 |
|---|---|
| `up --peer HOST` | 이 노드를 띄웁니다. SeaweedFS 컨테이너 하나, 상대의 변경을 당겨 오면서 심박을 쓰는 컨테이너 하나입니다. `--dry-run`은 `run` 두 줄을 찍기만 합니다. |
| `quadlet --peer HOST` | 같은 컨테이너 둘을 Podman Quadlet 유닛으로 씁니다. |
| `s3-config --bucket NAME --access MODE --out FILE` | 새 비공개 파일에 버킷 한 개의 키와 권한을 생성합니다. |
| `s3-check --s3-config FILE --s3-access MODE` | 파일과 권한을 검사합니다. `--probe IP:PORT`를 추가하면 익명 목록 조회 거부도 확인합니다. |
| `down` | 컨테이너 둘과 동기화 컨테이너의 익명 볼륨을 지웁니다. 데이터 볼륨이나 디렉터리는 남습니다. |
| `check [--json] [--max-age-seconds N]` | 읽기 전용 복제 상태 점검. `--prometheus` 출력도 지원합니다. |
| `serve --node a\|b [--s3 IP:PORT]` | [로드 밸런서](docs/routing.ko.md)가 묻는 `/filer`, `/s3`, `/health`, `/state`에 HTTP로 답합니다. 새 하트비트가 없으면 작은 파일 하나를 직접 씁니다. |
| `forget-node NAME [--yes]` | [교체했거나 이름을 바꾼 노드](docs/operations.ko.md#서버-교체)의 하트비트 파일을 양쪽 파일러에서 지웁니다. `--yes`가 없으면 확인만 합니다. 살아 있는 노드이거나 회선이 끊긴 동안에는 거부합니다. |
| `status` | 두 filer를 확인한 뒤, 노드마다 표시 파일을 쓰고 반대쪽에 도착하는 시간을 잽니다. 정상이면 0, 아니면 1로 끝납니다. |
| `verify [--wait N] [--path /dir] [--min-files N] [--read-data] [--max-bytes N] [--expect-sha256 HEX] [--summary]` | 이름·크기와 체크섬을 비교합니다. [전체 파일을 읽고 이전 기록과 비교하기](docs/operations.ko.md#검토한-기록과-비교하기). 0은 일치, 0 이외의 값은 중단 신호입니다. |
| `restore-missing --path /dir --expect-sha256 HEX [--apply]` | 승인한 해시와 누락 목록을 대조합니다. 모든 쓰기 차단 후 명시적으로 복사를 승인합니다. |
| `repair [--dry-run] [--max-paths N] [--max-bytes N]` | 없거나 오래된 쪽에 복사해서 두 트리를 맞춥니다. 아래 설명을 보십시오. |
| `version` | weedduet, Python, 호스트, 런타임, 이미지(id, digest, 플랫폼), 이미지 안의 SeaweedFS 판을 찍습니다. 호스트 이름과 주소는 찍지 않습니다. |
| `bundle [--out DIR]` | 이미지, 이 스크립트, `bundle.json`, `SHA256SUMS`를 한 폴더에 저장합니다. |
| `load DIR` | 묶음의 체크섬과 CPU 아키텍처를 확인한 뒤 이미지를 올립니다. |
| `--version` | `weedduet 0.1.0`을 찍습니다. |

`up`과 `quadlet`은 `--data`(이름 있는 볼륨 또는 호스트 디렉터리),
`--publish`(기본은 루프백 8888·18888, S3 설정 시 8333 추가), `--network`, `--image`,
`--server-arg` / `--sync-arg`(`weed server` / `weed filer.sync`에 그대로 전달),
`--node-id`, `--tick-seconds`를 받습니다. `up`, `down`, `version`, `bundle`,
`load`는 `--runtime podman|docker`를 받습니다. 옵션은 저장되지 않으므로 `up`을 실행할
때마다 같은 `--node-id`를 지정합니다.

## 양쪽이 같은 경로를 바꾸면

`test/scenarios.sh`의 t03에서 실측했습니다. 회선을 끊고, 양쪽을 바꾸고, 다시
이었습니다. 아래 표는 파일 내용을 읽을 수 있는 경우입니다. 손상된 원본만
남아 있으면 검증한 백업에서 복구하세요.

| 분할 중에 | 회선이 돌아온 뒤 | `weedduet repair` 뒤 |
|---|---|---|
| A가 쓰고 2초 뒤 B가 씀 | 양쪽 모두 B의 내용 | (할 일 없음) |
| 같은 초에 양쪽이 씀 | **A는 A 것, B는 B 것** | 체크섬이 큰 쪽으로 양쪽이 같아짐 |
| A가 지우고, 나중에 B가 고침 | **A에는 B의 수정본, B에는 없음** | 양쪽 모두 B의 수정본 |
| A가 고치고, 나중에 B가 지움 | **A에는 없음, B에는 A의 수정본** | 양쪽 모두 A의 수정본 |
| 양쪽이 지움 | 양쪽에서 사라짐 | (할 일 없음) |
| 같은 이름으로 A는 파일, B는 디렉터리 | **계속 다름** | 보고만 하고 건드리지 않음. 사람이 정합니다 |

남은 수정본이 정상일 때는 수정이 삭제를 이기고, 동률이면 `repair`를 어디서 돌리든 같은 쪽이
이깁니다. 수정 시각은 1초 단위이고 각 노드의 시계에서 나옵니다. 두 노드의
시계를 맞춰 두십시오(chrony). 시계가 어긋났을 때 이 규칙이 어떻게 되는지는
미실측입니다.

사본은 원본의 모드, TTL, 헤더, 객체 태그를 그대로 가집니다. 메타데이터를 옮길 수 없는 파일은
[알려 주고 그대로 둡니다](docs/operations.ko.md#복사한-파일의-메타데이터).

<a id="repair-는-삭제를-조심해서-다룹니다"></a>

### 복구 전에 확인할 삭제 내역

한쪽에만 파일이 있으면 복사가 늦은 건지, 삭제가 전파되지 않은 건지,
충돌 뒤에 한 사본만 남은 건지 목록만 보고 판단할 수 없습니다.

1. 쓰기를 멈추고 두 버전을 따로 보관하세요. `repair --dry-run`으로 복사 방향,
   경로와 사유를 읽으세요. 복사할 파일이 있는 미리보기는 1로 종료됩니다.
   미리보기는 복제 확인용 파일을 쓰지 않으므로 이 결과만으로 복제 상태를 판단할 수 없습니다.
2. 실제 복사 전에는 양방향 복제를 확인합니다. `--force`는 이 검사를 건너뜁니다.
   경로가 두 번의 비교 사이에 바뀌면 복사를 중단합니다. `--max-paths`와
   `--max-bytes`는 작업을 시작하기 전 계획 전체에 적용됩니다.
3. 삭제한 파일이 다시 생기거나 기존 파일이 덮어써질 수 있습니다. 파일과 디렉터리가
   같은 경로에서 충돌하면 직접 판단하세요. 작업을 마치고 양쪽에서 파일을 열어
   내용과 앱의 기록이 일치하는지 확인하세요.

## 장애 시나리오

지금은 `test/scenarios.sh t01 t02`로 고정 주소를, `make partition-names`로 이름을 써서 단절 시험을 합니다.
[두 시험 모두 100개 파일을 대조합니다](test/results/partition-rejoin.md#한국어).

아래 표는 이전 버전에서 호스트마다 두 번씩 측정한 시나리오 아홉 가지입니다.
[전체 출력](test/results/)과 [시험 환경](docs/scenarios.md)을 함께 참고하세요.

| 시나리오 | x86_64, Podman 5.8.2 | arm64, Docker 29.7.2 |
|---|---|---|
| t01 평상시: 생성·덮어쓰기·삭제·이름 바꾸기가 반대쪽에 도착 | 3~4 ms | 14~16 ms |
| t01 20 MB 파일의 SHA-256이 반대쪽에서 같아짐 | 0.32초, 0.31초 뒤 | 0.6초, 0.7초 뒤 |
| t02 회선 절단, 양쪽에 서로 다른 파일 50개씩 | 양쪽 모두 쓰기를 계속 받음. 회선 복구 1.1초(두 번 모두) 뒤 동일 | 양쪽 모두 쓰기를 계속 받음. 회선 복구 25.7초, 24.6초 뒤 동일 |
| t03 회선 절단, 양쪽이 같은 경로를 바꿈 | 위 표와 같음. `repair` 뒤에는 파일 대 디렉터리 경로만 남음 | 같음 |
| t04 노드 B 정지, A 혼자 쓰기 200건·삭제 20건 | A는 0.8초 걸림. B를 다시 켠 지 22.7초, 16.7초 뒤 동일 | A는 2.7초, 2.6초 걸림. B를 다시 켠 지 26.9초, 26.8초 뒤 동일 |
| t05 쓰기 300건 도중 동기화 프로세스 강제 종료 | 재시작 뒤 동일 | 재시작 뒤 동일 |
| t06 노드 B가 디스크를 잃고 빈 상태로 시작 | `down`이 컨테이너를 지우고 데이터는 남김. 그 뒤 파일 586개를 다시 받아 38.8초 뒤 동일. 새 B에 쓴 파일도 A에 도착 | 같음. 39.2초, 39.5초 뒤 동일 |
| t07 작은 파일 2000개를 A에 씀(동시 8개) | 쓰는 데 6.2초, 6.1초. 마지막 쓰기 0.1초 뒤 B와 동일 | 쓰는 데 7.7초, 6.7초. 마지막 쓰기 0.3초 뒤 B와 동일 |
| t08 생성한 Quadlet 유닛으로 systemd가 노드 B를 실행 | 양방향 복제 동작, 트리 동일 | 건너뜀: Quadlet은 Podman 기능 |
| t09 `bundle`, `load`, 그리고 바뀐 tar의 `load` | tar 119 MB. 체크섬 확인. 바뀐 tar는 거부 | tar 49 MB. 체크섬 확인. 바뀐 tar는 거부 |

t02의 값이 이렇게 다른 까닭: 회선이 돌아온 뒤 복제는 동기화 프로세스가 다음에
다시 연결을 시도하는 순간에 재개되는데, 그 순간이 바로일 수도 있고 수십 초 뒤일
수도 있습니다. Docker 호스트에서 따로 한 실험에서는 회선을 2초, 10초, 30초,
60초 끊었을 때 다시 이은 뒤 양쪽이 같아지기까지 1.3초, 11.4초, 4.3초, 0.3초가
걸렸고, t02에서는 25.7초, 24.6초였습니다. Podman 호스트에서는 t02만 쟀습니다. 두 열을
Podman 대 Docker의 비교로 읽지 마십시오. 두 호스트는 거의 모든 것이 다릅니다.
자세한 내용은 [docs/scenarios.md](docs/scenarios.md)에 있습니다.

## 알려진 한계

- **정족수와 자동 격리가 없습니다.** 통신이 끊기면 [잃을 수 있는 파일](#잃을-수-있는-것)을 확인하고 운영자가 쓰기 경로를 차단하세요.
- **덮어쓴 파일의 사본은 자동으로 남지 않습니다.** 충돌 기록이 없으므로 두 버전이 모두 필요하면
  미리 스냅샷을 만들거나 앱에서 버전을 관리하세요.
- **지운 파일이 돌아올 수 있습니다.** 한쪽의 삭제와 다른 쪽의 수정이 엇갈리면
  (`repair` 뒤에) 양쪽에 파일이 남습니다.
- **상대 노드의 사본은 늦습니다.** 평상시에는 밀리초 단위입니다. 다시 연결된
  뒤 양쪽이 같아질 때까지는 시험에서 0.3초에서 26.4초가 걸렸습니다.
- **아직 검증하지 않은 범위**에는 3.85보다 새로운
  SeaweedFS, 멀티파트 업로드와 버킷 버전 관리, TTL이 걸린 파일, `security.toml`을 켠
  SeaweedFS, 시계 어긋남, 파일 수천 개를 넘는 트리, 20 MB보다 큰 파일, rootless
  Docker, arm64의 Podman, 한 런타임으로 만든
  묶음을 다른 런타임으로 올리는 일이 포함됩니다.
- **서버가 오래 멈춰 있으면 동기화 컨테이너도 멈춥니다.** `up`으로 띄운 노드는
  서버가 짧게 재시작한 경우 복제를 스스로 재개합니다. 더 오래 멈췄다면
  [동기화 컨테이너를 다시 시작](docs/operations.ko.md#서버-컨테이너가-재시작됐을-때)하십시오.
- **파일러에는 인증이 없습니다.** 포트를 열기 전에
  [SECURITY.md](SECURITY.md)를 읽어 주십시오.
- 이전 시험에서는 `weed server`가 30초 안에 멈추지 않아 Podman이 강제로 종료했습니다.
  지금은 [60초까지 기다리고 서버의 종료 코드도 확인합니다](docs/operations.ko.md#서버가-정상-종료됐는지-확인하기).
  기존 유닛은 새로 생성해야 변경 사항이 적용됩니다.

## 관련 프로젝트

서비스 노드는 두 대입니다. 자동 승격은 없습니다. 쓰기 역할을 바꿀 때는 기존 쓰기 경로가 차단됐는지 먼저 확인하세요.

[두 VM 시험 결과](test/results/operations.md) · [S3 쓰기 권한과 인계](docs/s3.ko.md)

[백업 복원 실험](https://fjvbn2003.github.io/duet-lab/recovery.html?engine=seaweedfs&lang=ko) · [기존 방식과 비교](https://fjvbn2003.github.io/duet-lab/compare.html?tool=weedduet&lang=ko) · [도구 안내](https://fjvbn2003.github.io/duet-lab/tools.html?tool=weedduet&lang=ko) · [복구 사례 12개](https://fjvbn2003.github.io/duet-lab/cases/ko/)

같은 시리즈의 두 노드 도구: [pgduet](https://github.com/fjvbn2003/pgduet/blob/main/README.ko.md) (PostgreSQL) · [mariaduet](https://github.com/fjvbn2003/mariaduet/blob/main/README.ko.md) (MariaDB) · [valkeyduet](https://github.com/fjvbn2003/valkeyduet/blob/main/README.ko.md) (Valkey) · [clickduet](https://github.com/fjvbn2003/clickduet/blob/main/README.ko.md) (ClickHouse) · [etcdduet](https://github.com/fjvbn2003/etcdduet/blob/main/README.ko.md) (etcd) · [sqliteduet](https://github.com/fjvbn2003/sqliteduet/blob/main/README.ko.md) (SQLite) · [couchduet](https://github.com/fjvbn2003/couchduet/blob/main/README.ko.md) (CouchDB) · [natsduet](https://github.com/fjvbn2003/natsduet/blob/main/README.ko.md) (NATS JetStream) · [s3duet](https://github.com/fjvbn2003/s3duet/blob/main/README.ko.md) (S3) · [ociduet](https://github.com/fjvbn2003/ociduet/blob/main/README.ko.md) (OCI 이미지) · [gitduet](https://github.com/fjvbn2003/gitduet/blob/main/README.ko.md) (Git). [Duet Lab](https://github.com/fjvbn2003/duet-lab/blob/main/README.ko.md)에서 전체 도구를 비교하고 오프라인 묶음을 받을 수 있습니다.

[문제 제보와 시험 결과 공유](https://github.com/fjvbn2003/weedduet/issues/new/choose) · [브랜치 전략](BRANCHING.md#한국어) · [비공개 보안 제보](SECURITY.md)
