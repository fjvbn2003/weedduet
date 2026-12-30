# 클라이언트를 두 노드 중 한쪽으로 보내기

[English](routing.md) · [모니터링과 복구](operations.ko.md) · [S3 쓰기 권한과 인계](s3.ko.md) · [처음으로](../README.ko.md)

`weedduet serve`는 노드 한 대의 상태를 HTTP로 알려 줍니다. 로드 밸런서는 이 응답으로 그
노드가 파일을 저장할 수 있는지 판단합니다. `serve`는 노드를 시작하거나 멈추거나 복구하지
않습니다.

## 활성 노드는 하나로

파일러는 양쪽 모두 쓰기를 받을 수 있습니다. [HAProxy 예제](#haproxy)는
운영자가 승인한 쪽으로만 앱을 연결합니다. 한쪽이 끊기면 앱은 기다립니다.

> - **다른 노드에는 예전 파일이 있을 수 있습니다.** 첫 노드가 쓰기에 응답한 뒤에야 변경을
>   가져오기 때문입니다. 클라이언트를 옮긴 뒤에는 첫 노드가 돌아와 변경을 보낼 때까지
>   파일이 없거나 예전 내용일 수 있습니다. 첫 노드의 디스크를 잃었다면 그 파일은 돌아오지
>   않습니다.
> - **같은 경로에는 마지막 쓰기가 양쪽에 남고, 다른 내용은 보관되지 않습니다.** 두
>   클라이언트가 서로 다른 노드에서 같은 경로에 쓰면 한쪽 쓰기를 잃습니다.
>   [자세한 동작](../README.ko.md#양쪽이-같은-경로를-바꾸면).
> - **라우팅은 격리가 아닙니다.** 503은 로드 밸런서가 새 연결을 보내지 않게 할 뿐입니다.
>   파일러 주소를 아는 클라이언트는 여전히 직접 쓸 수 있습니다.
> - **멈췄던 노드가 예전 쓰기를 나중에 끝낼 수 있습니다.** 아래 시험에서 클라이언트는 응답
>   없는 A에 보낸 쓰기를 포기했고, 그 뒤 B에 새 내용이 저장됐습니다. A는 다시 실행되자 예전
>   쓰기를 끝냈고, 예전 내용이 B의 새 파일을 덮어썼습니다. 노드가 응답하지 않으면 다른
>   노드에 의지하기 전에 그 노드를 강제로 종료하고, 그 무렵에 쓴 파일을 읽어 확인하세요.
> - 응답은 보통 `--interval`만큼 지난 상태이고, `--stale-after`보다 오래된 상태는 아닙니다.

## 실행하기

서버마다 `serve`를 하나씩 실행합니다. `--node`에는 두 파일러 중 이 서버에 있는 쪽을
지정합니다. 주소는 `check`에 쓰는 것과 같습니다.

```sh
export WEEDDUET_A_URL=http://192.0.2.11:8888 WEEDDUET_B_URL=http://192.0.2.12:8888
bin/weedduet serve --node a                              # 127.0.0.1:8889 에서 응답
bin/weedduet serve --node a --listen 192.0.2.11:8889     # 로드 밸런서가 다른 장비에 있을 때
curl -i http://127.0.0.1:8889/filer
```

로그인과 TLS가 없습니다. 이 포트에 닿는 사람은 누구나 상태를 볼 수 있습니다. 루프백이나
사설 주소를 쓰고 방화벽에서 로드 밸런서만 허용하세요. IPv6 주소는 `--listen '[::1]:8889'`처럼
대괄호로 묶습니다.

| 경로 | 200을 답하는 조건 | 그 밖에는 |
| --- | --- | --- |
| `/filer` | 이 노드의 파일러가 응답하고 최근에 파일을 저장했습니다. 상대 노드의 상태는 보지 않습니다. | 503 |
| `/s3` | `/filer` 조건을 만족하고, `--s3 IP:PORT`로 지정한 게이트웨이가 익명 목록 조회를 거부합니다. | 503 |
| `/health` | 두 노드가 `weedduet check`와 같은 검사를 통과하고, 이 노드가 파일을 저장합니다. 프록시가 양쪽을 확인할 때도 사용합니다. | 503 |
| `/state` | 항상 답합니다. 모든 원인과 응답이 지난 시간을 담은 JSON입니다. | |

복제가 끊겨도 `/filer`는 양쪽에서 200일 수 있습니다. `/health`가 503으로 바뀌면
예제 프록시는 양쪽의 상태를 확인할 수 있을 때까지 앱 연결을 차단합니다.
그 뒤에도 사람이 승인할 때까지 기다립니다.

`GET`, `HEAD`, `OPTIONS`의 상태 코드는 같습니다. 다른 경로는 404, 다른 메서드는 405, 8 KiB를
넘는 요청은 431, 5초 넘게 걸리는 요청은 408입니다. 동시에 64개까지 연결을 받고, 넘는 연결은
로드 밸런서의 것이라도 바로 닫습니다. 누군가 연결 64개를 붙잡고 있으면 이 노드가 죽은 것처럼
보일 수 있으므로, 방화벽에서 로드 밸런서만 허용해야 합니다.

### 파일을 저장하는지 확인하는 방법

뒤에 있는 마스터나 볼륨 서버가 저장을 거부해도 파일러는 목록을 보여 줄 수 있습니다. 동기화
컨테이너는 5초마다 하트비트를 쓰며, 하트비트 하나가 저장된 파일 하나입니다. `serve`는 로컬
목록에 새 하트비트가 나타났는지 봅니다. 시계는 비교하지 않습니다.

동기화 컨테이너가 멈춘 경우처럼 10초 동안 새 하트비트가 없으면, `serve`가 하트비트와 같은
`/.weedduet/tick/`에 32바이트 파일을 직접 쓰고 다시 읽습니다. 시작할 때도 한 번 씁니다. 이
파일도 상대 노드로 복제되며, `verify`와 `repair`는 이 파일을 건너뜁니다. `serve`는 종료할 때
파일을 지웁니다. 강제로 종료된 `serve`의 파일은 남고, 같은 서버에서 같은 `--node`와
`--listen`으로 다시 시작한 `serve`가 그 파일을 이어서 씁니다.

503의 원인은 본문과 `/state`에 나옵니다.

| 원인 | 의미 |
| --- | --- |
| `local_unavailable` | 이 노드의 파일러가 마지막 조회에 응답하지 않았습니다. |
| `local_stale` | `--stale-after` 안에 끝난 조회가 없습니다. |
| `writes_failed` | 파일러는 응답하지만 파일이 저장되지 않았거나 3초 안에 다시 읽히지 않았습니다. 디스크의 남은 공간부터 확인하세요. |
| `s3_not_configured` | `serve`를 `--s3` 없이 시작했습니다. |
| `s3_unavailable` | 게이트웨이가 응답하지 않았거나, 익명 목록 조회에 `AccessDenied`가 아닌 답을 했습니다. |
| `s3_stale` | `--stale-after` 안에 끝난 게이트웨이 조회가 없습니다. |

`/health`의 나머지 원인은 [`check`](operations.ko.md#복제가-정상인지-확인하기)와 같습니다.

실패한 조회는 곧바로 한 번 다시 합니다. 다시 한 조회가 성공할 때까지는 503을 답합니다.

디스크가 가득 찬 노드에는 클라이언트가 전혀 가지 않으므로 읽기도 막힙니다. 두 디스크에는
같은 파일이 있어서 **비슷한 때에 함께 차기 쉽고, 그러면 두 노드가 모두 503을 답합니다.**
남은 공간을 감시하세요.

**디스크가 가득 찼던 노드는 빈 상태로 다시 시작해야 할 수 있습니다.** 공간을 비우고 서버 컨테이너를
다시 시작한 다음(`weedduet`, 그다음 `weedduet-sync`), 몇 분 뒤에 남은 공간을 다시 확인하세요.
SeaweedFS 3.85에서는 다음 두 가지 이유로 이것만으로 돌아오지 않을 수 있습니다.

- 파일러는 메타데이터를 쓰지 못하는 동안 변경 로그의 같은 부분을 재시도할 때마다 다시 저장합니다.
  이 사본은 아무 데서도 참조하지 않고, 지워지지도 않습니다. CI에서 150 MB 디스크로 세 번
  시험했을 때 볼륨 파일은 2~3분 만에 1 MB에서 120 MB 이상으로 늘었습니다. 94 MB를 비웠는데도 1~4 MB만 남았습니다. 다시 시작한 뒤 한 번은
  정상으로 돌아왔고, 두 번은 잠시 쓰기를 받다가 다시 거부했습니다
  ([로그](../test/results/x86_64-docker-20261226-full-disk.log)). SeaweedFS 4.53부터는 이 사본을
  지웁니다([변경 내용](https://github.com/seaweedfs/seaweedfs/pull/12455)). weedduet을 그 버전으로
  시험하지는 않았습니다.
- 메타데이터는 디렉터리에 따라 서로 다른 저장소에 있습니다. 시험에서는 공간을 비운 뒤에도 일부
  저장소가 다시 시작할 때까지 쓰기를 거부했습니다. `serve`는 하트비트가 있는 디렉터리에서만 이
  상태를 알아챕니다.

공간이 돌아오지 않으면 그 노드의 `serve`를 멈추고, 그 노드에만 있는 파일을
[`verify`](operations.ko.md#파일-내용-검증)로 찾으세요. **그 파일은 다음 단계에서 사라지므로** 먼저
복사해 두어야 합니다. 그다음 그 노드에서 `weedduet down`을 실행하고, 데이터를 지우고, 전과 같은 옵션으로
`weedduet up`을 실행합니다. 그러면 상대 노드에서 모든 파일을 복사해 옵니다.

### 알아채지 못하는 것

- 쓰기가 막힌 직후의 상태. 직전까지 하트비트가 새로 들어왔다면, 노드가 파일을 저장하지 못하게
  된 것을 알아채는 데 최대 15초쯤 걸립니다. 디스크가 가득 찬 경우에는 더 오래 걸리며,
  시험에서는 7초에서 69초가 걸렸습니다. 클라이언트의 쓰기가 이미 실패하는데도 하트비트는
  계속 저장될 수 있기 때문입니다.
- 이 노드에 없거나 내용이 다른 파일. 막 돌아와 아직 변경을 따라잡지 못한 노드도 `/filer`에
  200을 답합니다. [`verify`](operations.ko.md#파일-내용-검증)로 확인하세요.
- 손상된 볼륨 하나, 읽히지 않는 파일, 쓰기를 거부하는 특정 디렉터리.
- 공간을 받지 못한 S3 버킷. `/buckets/` 아래의 디렉터리는 저마다 자기 볼륨을 따로 씁니다. 볼륨
  자리가 모두 차면 새 버킷에 쓰는 요청은 500으로 실패하지만 `/filer`, `/s3`, `/health`는 계속
  200을 답합니다. 자리의 수는 `--volume-max`로 정하며, 지정하지 않으면 디스크의 남은 공간에 따라
  정해집니다.
- S3 키가 유효한지 여부. `/s3`는 요청에 서명하지 않습니다.

| 옵션 | 기본값 | |
| --- | --- | --- |
| `--node a\|b` | 필수 | 이 서버에 있는 파일러입니다. |
| `--listen HOST:PORT` | `127.0.0.1:8889` | |
| `--s3 IP:PORT` | 없음 | 이 서버의 S3 게이트웨이입니다. `/s3`에 씁니다. |
| `--interval S` | 2 | 조회 간격(초)입니다. |
| `--stale-after S` | 10 | 이보다 오래된 응답은 없는 것으로 봅니다. `--interval`의 두 배 이상이면서 `--interval`보다 1초 이상 길어야 하고, 최대 300입니다. |
| `--max-age-seconds N` | 30 | `check`와 같은 기준이며 `/health`에 적용합니다. |

## systemd 사용자 유닛으로 실행하기

[weedduet-serve.service](../examples/routing/weedduet-serve.service)를
`~/.config/systemd/user/`에 복사하고 실제 경로와 노드, 주소로 고칩니다. 환경 파일은 두 파일러의
주소를 적은 [weedduet.env](../examples/weedduet.env.example)입니다.

```ini
[Unit]
Description=weedduet health checks for a load balancer

[Service]
EnvironmentFile=%h/weedduet/weedduet.env
ExecStart=/usr/bin/python3 %h/weedduet/bin/weedduet serve --node a --listen 192.0.2.11:8889
Restart=on-failure
RestartSec=2

[Install]
WantedBy=default.target
```

```sh
systemctl --user daemon-reload
systemctl --user enable --now weedduet-serve
loginctl enable-linger "$USER"
journalctl --user -u weedduet-serve     # 응답이 바뀔 때마다 한 줄
```

이 유닛은 부팅할 때 자동으로 시작해도 됩니다. 노드가 실행되기 전에는 503을 답하며, 노드를
대신 시작하지 않습니다.

## HAProxy

A에서 32번 파일을 읽었다면 28번도 받았을까요? [이름별로 다시 읽어 본 기록](https://fjvbn2003.github.io/duet-lab/cases/ko/weedduet.html#rejoin)에서는
**B에** 100개가 있었습니다. **A에서는** B가 쓴 32번을 읽을 수 있었지만
28번은 두 번 다 404였습니다. 파일 하나를 읽었다고 나머지 쓰기까지 확인할 수는 없습니다.

[이 설정](../examples/routing/haproxy.cfg)은 `127.0.0.1:18888`로 접속한 앱을
**A의 파일러에만** 연결합니다. B에서는 상태만 읽습니다. 두 서버의 `/filer`와 `/health`가
모두 `200`과 `yes`를 반환해야 합니다. 어느 한쪽이라도 검사에 실패하면
기존 연결을 끊고 새 연결도 막습니다. 양쪽이 돌아와도 `HELD`가 유지됩니다.
B만 점검하는 동안에도 이 경로는 쓸 수 없습니다.

1. 파일러에는 로그인이 없습니다. 앱과 작업 프로세스가 프록시를 통하지 않고
   쓸 수 있는 경로를 모두 차단하세요. 파일러 사이의 복제 통신은 유지합니다.
2. 쓰기를 멈춘 뒤 [양쪽 파일 대조](operations.ko.md#검토한-기록과-비교하기)를 하세요.
   경로와 크기가 같아도 [한 바이트가 다를 수 있습니다](https://fjvbn2003.github.io/duet-lab/cases/ko/weedduet.html#one-byte).
   승인한 목록과 두 사본이 일치하는지 확인하세요. 응답을 못 받은 쓰기도 조사합니다.
3. 누락이나 불일치가 있으면 닫아 두세요. 처음 쓴 본문과 두 사본을 각각 보존합니다.
   검증을 통과시키려고 지금 보이는 파일에서 기준 목록을 다시 만들지 마세요.

### 먼저 연습할 일

HAProxy 3.2.31과 Lua 5.4.9에서 확인했습니다. [실습 준비와 승인 절차](https://github.com/fjvbn2003/duet-lab/blob/957ee88004d012a9788ded8b22fd4506c4ae1f8b/examples/approved_route/README.ko.md)를
따라 Duet Lab을 준비한 뒤 그 저장소 최상위 폴더에서 실행하세요.
첫 줄은 서버의 응답을 흉내 내고, 다음 줄은 설정만 출력합니다.
실행 중인 서비스를 건드리지 않습니다.

```sh
python3 -B examples/approved_route/rehearse.py weedduet A --expiry --lang ko
python3 -B examples/approved_route/config.py weedduet A --a 192.0.2.11 --b 192.0.2.12
```

실습은 검토 번호를 발급한 뒤 61초 기다립니다. 만료된 번호로 열리거나,
상대 서버가 돌아왔을 때 이전 연결을 계속 쓸 수 있다면 중단하세요.

별도 시험 장비에서 아래 설정을 쓸 때는 설명용 주소를 두 서버의 주소로 바꾸고
[승인 스크립트](https://github.com/fjvbn2003/duet-lab/blob/957ee88004d012a9788ded8b22fd4506c4ae1f8b/examples/approved_route/approval.lua)를 검증해 `/etc/duet-route/approval.lua`에 둡니다.
SHA-256은 설정 맨 위에 있습니다. `/run/duet-route`는 HAProxy가 소켓을 만들 수
있고 관리자만 접근할 수 있게 제한하세요. `haproxy -c -f haproxy.cfg`로 검사합니다.
스크립트가 없으면 설정 검사에 실패합니다. 이때 승인 검사를 빼지 마세요.

```text
# Start closed. Select one application destination. Only probe B, never route to it.
# Setup and the rehearsal are in docs/routing.md and docs/routing.ko.md.
# Requires HAProxy with Lua and the reviewed script from Duet Lab.
# https://github.com/fjvbn2003/duet-lab/blob/957ee88004d012a9788ded8b22fd4506c4ae1f8b/examples/approved_route/approval.lua
# SHA256  567e439a2966afe48dc30358a87c5b510eb0655d84bcc94ab2ea41a03daf4318
global
    stats socket /run/duet-route/weedduet.sock mode 600 level admin
    tune.lua.bool-sample-conversion normal
    lua-load /etc/duet-route/approval.lua weedduet

defaults
    mode tcp
    retries 0
    timeout connect 2s
    timeout check 2s
    timeout client 1h
    timeout server 1h

frontend application
    bind 127.0.0.1:18888
    tcp-request content reject unless { lua.duet-approved -m bool }
    default_backend weedduet

backend weedduet
    option httpchk
    http-check connect addr 192.0.2.12 port 8889
    http-check send meth GET uri /health
    http-check expect status 200
    http-check expect hdr name content-length value -m str 4
    http-check expect string "yes\n"
    http-check connect addr 192.0.2.12 port 8889
    http-check send meth GET uri /filer
    http-check expect status 200
    http-check expect hdr name content-length value -m str 4
    http-check expect string "yes\n"
    http-check connect port 8889
    http-check send meth GET uri /health
    http-check expect status 200
    http-check expect hdr name content-length value -m str 4
    http-check expect string "yes\n"
    http-check connect port 8889
    http-check send meth GET uri /filer
    http-check expect status 200
    http-check expect hdr name content-length value -m str 4
    http-check expect string "yes\n"
    server A 192.0.2.11:8888 check init-state fully-down inter 2s fall 1 rise 2 on-marked-down shutdown-sessions
```

관리 소켓 `/run/duet-route/weedduet.sock`에서 `duet status`를 조회하세요.
`HELD weedduet A 192.0.2.11:8888 healthy`에서 `healthy`는 검사 결과이고
`HELD`는 여전히 닫혀 있다는 뜻입니다. 위의 대조를 끝낸 운영자가 `duet review`로
대상을 읽고, 일치할 때만 60초 안에 `duet approve weedduet A <이번 번호>`로 승인합니다.
승인한 경로가 60초 뒤에 닫히지는 않습니다. 닫으려면 `duet hold`를 사용하세요.

이 예제에는 TLS가 없습니다. 두 검사 사이에 지나간 짧은 장애를 놓칠 수 있습니다.
프록시 재시작 시 처음부터 다시 검토하세요. 이전 프로세스가 남는 재시작은 시험하지 않았습니다.

B로 옮길 때는 이전 프록시와 세션을 종료하고 쓰기 차단부터 확인합니다.
설정 생성기에서 B를 선택한 뒤 대상 주소와 양쪽 파일을 다시 확인하고 승인하세요.
A가 복구됐다는 이유로 앱을 A로 되돌리지 마세요.

### 기존 설정을 사용 중이라면

이전 예제는 A가 응답하지 않으면 요청을 B로 보냈습니다.
[자동 전환 시험용 설정](../test/routing-automatic.cfg)은 지금도 `test/routing.sh haproxy`에서 그 동작을 재현합니다.
운영자가 승인할 때까지 기다리지 않습니다. 아래 HAProxy 2.8.30 기록은 이 시험에 해당합니다. [시험 기록 읽기](../test/routing-automatic.ko.md)

앱의 접속 포트가 8888에서 **18888**로 바뀌었습니다. 이전 설정이 이미 실행 중이면 저장소를 업데이트해도 그대로 동작합니다.
변경 전에 쓰기를 멈추고 이전 주소와 소켓, 열린 세션을 확인하세요.
설정 검증에 실패하면 앱을 닫아 둔 채 원인을 확인합니다. 이전 설정을 다시
불러오면 자동 전환도 함께 돌아옵니다.

### S3 클라이언트

[s3.ko.md의 구성](s3.ko.md)에서는 사업장마다 키가 다르고 B는 읽기 전용입니다. **로드 밸런서만으로는
이 클라이언트를 옮길 수 없습니다.** B가 A의 키를 거부하기 때문입니다. 누가 쓸 수 있는지도 함께
정하는 [인계 절차](s3.ko.md#운영자가-쓰기-권한을-옮기는-절차)를 따르세요. 이때 `/s3`는 한 사업장의
게이트웨이가 동작하는지 알려 주는 용도로 씁니다.

## 시험한 범위

`test/routing.sh`는 실제 노드 두 대와 노드마다 `serve` 하나를 기본 간격으로 실행합니다.
`test/test_serve.py`는 위의 원인을 컨테이너 없이 모두 검사합니다.

arm64 장비 한 대에서 Docker 29.7.2와 SeaweedFS 3.85로 [한 번 실행한 결과](../test/results/arm64-docker-20261225-routing.log)입니다.
두 노드 모두 컨테이너입니다. 마지막 열은 같은 장비에서 [먼저 실행한 결과](../test/results/arm64-docker-20261225-routing-earlier.log)입니다.

| 단계 | `serve`의 응답 | 먼저 실행한 결과 |
| --- | --- | --- |
| 정상인 두 노드에 25초 동안 질의 | `/filer`가 양쪽에서 434번씩 모두 200이었습니다. `serve`는 아무것도 쓰지 않았습니다. | 459번 |
| B의 `serve`를 세 번 강제로 종료하고 다시 시작 | 다시 시작하자 곧 200을 답했고, 남아 있던 파일을 이어서 썼습니다. | 시험하지 않음 |
| A를 멈추고 B에서 파일을 바꾼 뒤 A를 시작 | 멈추는 명령이 끝났을 때 A의 `/filer`는 503이었고, 시작하고 23.5초 뒤에 다시 200이 됐습니다. **그때 A에는 아직 예전 파일이 있었고,** 2.7초 뒤에 새 파일을 받았습니다. | 22.1초, 4.2초 |
| A를 일시 정지(`docker pause`) | A의 `/filer`가 4.1초 뒤에 503이 됐습니다. | 4.7초 |
| 노드 사이의 연결을 끊음 | 26.7초 뒤 양쪽 `/health`가 503이 됐습니다. `/filer`는 양쪽에서 200을 유지했고, B에는 예전 파일이 있었습니다. | 26.9초 |
| 양쪽 동기화 컨테이너를 45초 동안 멈춤 | `/filer`는 양쪽에서 200을 유지했고, `/health`는 503이었습니다. | 같음 |
| B의 디스크를 실제로 가득 채움 | B의 `/filer`가 43초 뒤에 503이 됐습니다. | 69초 |
| B의 디스크에 공간이 다시 생기고 60초 뒤 | B의 `/filer`는 여전히 503이었습니다. 이 두 번은 B를 다시 시작하자 정상으로 돌아왔지만, 항상 그렇지는 않습니다(위 설명). | 다시 시작하기 전에 200 |

일시 정지를 푼 뒤에는 두 번 모두 내용이 서로 엇갈렸습니다. A에는 새 파일이, B에는 예전 파일이
남았는데도 `/health`는 정상이라고 답했습니다. `/health`는 파일을 비교하지 않으며, 파일 비교는
`verify`가 합니다.

같은 장비에서 [한 번씩 해 본 시험](../test/results/arm64-docker-20261225-serve-probes.log)의 결과입니다.

- 8 MB 파일 24개를 동시에 올리는 부하를 A에 40초 동안 주었을 때, `/filer`의 응답 375번이 모두
  200이었습니다.
- 클라이언트가 계속 쓰는 동안 A를 다시 시작했습니다. 멈추기 시작한 때부터 모든 쓰기가 끝나지
  않았고, `/filer`는 11초 뒤에 503이 됐습니다.
- 디스크가 가득 차자 3초 뒤부터 클라이언트의 쓰기가 모두 실패했습니다. `/filer`는 28초 뒤에 503이
  됐습니다. 공간이 다시 생긴 뒤에도 40개 디렉터리 중 9개는 노드를 다시 시작할 때까지 모든 쓰기를
  거부했습니다.
- 아무 요청도 보내지 않는 연결 64개를 열자, 다른 연결은 5초 동안 `serve`의 응답을 받지 못했습니다.

**이 실행들에는 HAProxy와 systemd 유닛이 포함되지 않았습니다.** 그 장비에 설치되어 있지 않았기
때문입니다. 자동 전환 시험용 설정은 CI에서 HAProxy 2.8.30으로 실행했습니다. 환경은 Ubuntu 24.04, x86_64이고 각각
한 번씩 시험했습니다([Docker 28.0.4](../test/results/x86_64-docker-20261226-routing-ci.log),
[Podman 4.9.3](../test/results/x86_64-podman-20261226-routing-ci.log)). 클라이언트는 쓰기마다 새로
연결했습니다.

| 단계 | 쓰기가 받아들여지지 않은 시간, Docker | Podman | 그 뒤의 클라이언트 |
| --- | --- | --- | --- |
| A를 멈춤(`docker stop -t 30`) | 14.2초 | 12.7초 | A가 돌아와도 B에 남음 |
| A를 일시 정지 | 7.1초 | 7.2초 | A가 다시 동작해도 B에 남음 |
| B의 `serve`를 먼저 멈추고 B를 멈춤 | 0.05초 | 0.05초 | A로 옮겨 감 |

Docker 실행에는 실패한 검사가 하나 있습니다. 디스크가 찼던 B가 다시 시작한 뒤 60초 안에 돌아올
것으로 기대한 검사이며, 이유는 위에 적었습니다. systemd 유닛은 systemd 255로 실행했습니다. 서로 다른
서버 두 대에서는 시험하지 않았습니다.

```sh
test/routing.sh                  # 두 부분 모두
test/routing.sh haproxy          # 한 부분만
```

필요한 프로그램이 없는 부분은 건너뛰고, 이때 종료 상태는 77입니다. HAProxy가 없어도 첫 부분은
`serve`가 로드 밸런서에 무엇을 답하는지 검사합니다.
