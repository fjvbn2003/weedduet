# Test rig: two independent single-node SeaweedFS clusters on one container host,
# each on its own network plus a shared "link" network that stands in for the wire
# between two servers. Cutting the link is the partition.
# shellcheck shell=bash
CT=${WEEDDUET_RUNTIME:-podman}
# no podman on this host (a Mac with Docker Desktop, for one) but docker is there: use it
if [ -z "${WEEDDUET_RUNTIME:-}" ] && ! command -v podman >/dev/null 2>&1 && command -v docker >/dev/null 2>&1; then CT=docker; fi
IMG=${WEEDDUET_IMAGE:-docker.io/chrislusf/seaweedfs:3.85}
PA=${WEEDDUET_TEST_PORT_A:-18888}
PB=${WEEDDUET_TEST_PORT_B:-28888}
A=http://127.0.0.1:$PA
B=http://127.0.0.1:$PB
LINK_SUBNET=10.99.0.0/24
IP_A=10.99.0.11
IP_B=10.99.0.12
SYNC_EXTRA=${WEEDDUET_SYNC_EXTRA:-}
PEERS=${WEEDDUET_TEST_PEERS-address}
case "$PEERS" in
  address|dns) ;;
  *) echo "WEEDDUET_TEST_PEERS must be address or dns" >&2; exit 2 ;;
esac
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
# A fresh name and a private child directory are allocated even if KEEP=1.
WORK=$(python3 "$ROOT/test/sandbox.py" new "$CT" "$$") || exit 2
RIG=${WORK##*/}
readonly RIG WORK
echo "Test run $RIG" >&2
finish_sandbox() {
  if [ "${KEEP:-0}" = 1 ]; then
    echo "Retained $RIG. After this shell exits, run make clean RUN=$RIG" >&2
  else
    python3 "$ROOT/test/sandbox.py" finish "$WORK" "$$"
  fi
}
sandbox_exit() {
  local result=$?
  if [ "$CT" = podman ] && [ -d "$WORK/quadlet" ]; then
    python3 "$ROOT/test/sandbox.py" detach "$WORK" "$$" || exit 1
  fi
  finish_sandbox || result=1
  exit "$result"
}
trap sandbox_exit EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# ct_rm SECONDS NAME...: remove containers, giving each SECONDS to stop first.
# `podman rm` takes the grace period itself (-t). `docker rm` has no such option
# (docker 29.7: "unknown shorthand flag: 't' in -t", nothing is removed), so with
# docker it is stop, then rm. -v also drops the anonymous volume of the container:
# the image declares VOLUME /data, so every sync container has one.
ct_rm() {
  local t=$1 c rc=0; shift
  for c in "$@"; do
    if [ "$CT" = docker ]; then $CT stop -t "$t" "$c" >/dev/null 2>&1; $CT rm -f -v "$c" || rc=1
    else $CT rm -f -v -t "$t" "$c" || rc=1; fi
  done
  return $rc
}

# A successful runtime stop can still mean that the server was killed.
# Use the same 60 seconds as weedduet down, then check the server itself.
stop_server() {
  local server="$RIG-$1" state
  if ! "$CT" stop -t 60 "$server" >/dev/null ||
     ! state=$("$CT" inspect --format '{{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}}' "$server"); then
    echo "Cannot confirm the stop of $server" >&2
    return 1
  fi
  case "$state" in
    "exited 0 false"|"stopped 0 false") return 0 ;;
    *) echo "Unclean stop of $server. Inspect the runtime state before continuing." >&2; return 1 ;;
  esac
}

node_stop() {
  "$CT" stop -t 30 "$RIG-$1-sync" >/dev/null && stop_server "$1"
}

# now_ns: nanoseconds since the epoch. `date +%s%N` where date knows %N (GNU date;
# the date of macOS 26.5 does too). A date that does not know it prints something
# that is not a number: then perl (Time::HiRes), then python3. Decided once, here.
case "$(date +%s%N 2>/dev/null)" in
  ''|*[!0-9]*)
    if perl -MTime::HiRes -e 1 >/dev/null 2>&1; then
      now_ns() { perl -MTime::HiRes=gettimeofday -e '($s, $u) = gettimeofday; printf "%d%06d000\n", $s, $u'; }
    else
      now_ns() { python3 -c 'import time; print(int(time.time() * 1000000) * 1000)'; }
    fi ;;
  *) now_ns() { date +%s%N; } ;;
esac

# sha256 <DATA -> the hex digest alone. sha256sum (coreutils) is not on every macOS;
# shasum comes with perl.
if command -v sha256sum >/dev/null 2>&1; then sha256() { sha256sum | cut -d' ' -f1; }
else sha256() { shasum -a 256 | cut -d' ' -f1; }; fi

rig_down() {
  for _ in 1 2; do ct_rm 2 ${RIG}-a-sync ${RIG}-b-sync ${RIG}-a ${RIG}-b >/dev/null 2>&1; done
  $CT volume rm ${RIG}-a-data ${RIG}-b-data >/dev/null 2>&1
  $CT network rm ${RIG}-link ${RIG}-lan-a ${RIG}-lan-b >/dev/null 2>&1
  return 0
}

W="python3 $(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/bin/weedduet"
export WEEDDUET_A_URL=$A WEEDDUET_B_URL=$B WEEDDUET_RUNTIME=$CT WEEDDUET_IMAGE=$IMG

node_opts() { # the options that describe node a|b on the rig
  local n=$1 port ip peer link
  if [ "$n" = a ]; then
    port=$PA ip=$IP_A peer=$IP_B
    [ "$PEERS" != dns ] || peer="$RIG-b"
  else
    port=$PB ip=$IP_B peer=$IP_A
    [ "$PEERS" != dns ] || peer="$RIG-a"
  fi
  # podman and docker spell "this network, this address" differently
  if [ "$CT" = docker ]; then link="name=${RIG}-link,ip=$ip"; else link="${RIG}-link:ip=$ip"; fi
  echo "--name ${RIG}-$n --node-id $n --peer $peer --data ${RIG}-$n-data --network ${RIG}-lan-$n --network $link --publish 127.0.0.1:$port:8888 --volume-max 30 --volume-size-limit-mb 64 $SYNC_EXTRA"
}
# shellcheck disable=SC2046
node_up() { local side=$1; shift; $W up $(node_opts "$side") "$@" >/dev/null; }   # the real `weedduet up`

wait_http() { for _ in $(seq 90); do curl -sf -m 2 -o /dev/null "$1/" && return 0; sleep 1; done; echo "not up: $1" >&2; return 1; }

setup_networks() {
  # Only the LAN may carry the default route to published client ports.
  # Detaching the inter-node link must not also remove the client route.
  if [ "$CT" = docker ]; then
    $CT network create --internal --subnet $LINK_SUBNET ${RIG}-link >/dev/null || return 1
  else
    $CT network create --subnet $LINK_SUBNET ${RIG}-link >/dev/null || return 1
    if [ "$PEERS" = dns ]; then
      # One resolver for the pair. A LAN resolver cannot see the other site.
      local dns
      if ! dns=$($CT network inspect --format '{{.DNSEnabled}}' "$RIG-link") || [ "$dns" != true ]; then
        echo "Cannot confirm Podman DNS on the test link. See test/results/partition-rejoin.md." >&2
        return 1
      fi
      $CT network create --disable-dns ${RIG}-lan-a >/dev/null || return 1
      $CT network create --disable-dns ${RIG}-lan-b >/dev/null || return 1
      return 0
    fi
  fi
  $CT network create ${RIG}-lan-a >/dev/null || return 1
  $CT network create ${RIG}-lan-b >/dev/null || return 1
}

rig_up() {
  rig_down
  setup_networks || return 1
  node_up a && node_up b || return 1
  wait_http $A && wait_http $B || return 1
  wait_sync
}

partition() { $CT network disconnect ${RIG}-link ${RIG}-b; }
heal() { $CT network connect --ip $IP_B ${RIG}-link ${RIG}-b; }

put() { printf '%s' "$3" | curl -s -m 20 -o /dev/null -w '%{http_code}' -F 'file=@-;filename=x' "$1$2"; }
# put_meta URL PATH BODY OWNER: a file with a mode, a TTL and headers of its own
put_meta() {
  printf '%s' "$3" | curl -s -m 20 -o /dev/null -w '%{http_code}' -X PUT --data-binary @- -H 'Content-Type: application/pdf; name="보고서.pdf"' \
    -H "Seaweed-Owner: $4" -H 'x-amz-meta-invoice: 4711' -H 'x-amz-tagging: class=archive' -H 'Cache-Control: max-age=60' \
    "$1$2?ttl=30d&mode=0600"
}
# meta URL PATH -> mode, TTL in seconds, type and the stored headers
meta() { curl -s -m 20 "$1$2?metadata=true" | python3 -c '
import base64, json, sys
e = json.load(sys.stdin)
x = ["%s=%s" % (k, base64.b64decode(v).decode()) for k, v in sorted((e["Extended"] or {}).items())]
print(oct(e["Mode"]), e["TtlSec"], e["Mime"], *x)' 2>/dev/null; }
meta_of() { echo "0o600 2592000 application/pdf; name=\"보고서.pdf\" Cache-Control=max-age=60 Seaweed-Owner=$1 X-Amz-Meta-Invoice=4711 X-Amz-Tagging-class=archive"; }
# wait_meta PATH OWNER: both filers have the body's metadata within 30 s
wait_meta() {
  for _ in $(seq 60); do
    [ "$(meta "$A" "$1")" = "$(meta_of "$2")" ] && [ "$(meta "$B" "$1")" = "$(meta_of "$2")" ] && return 0
    sleep 0.5
  done
  echo "A: $(meta "$A" "$1")"; echo "B: $(meta "$B" "$1")"; return 1
}
get() { curl -s -m 20 "$1$2"; }
code() { curl -s -m 20 -o /dev/null -w '%{http_code}' "$1$2"; }
del() { curl -s -m 20 -o /dev/null -w '%{http_code}' -X DELETE "$1$2"; }

# wait_eq URL PATH EXPECTED [SECONDS] -> prints elapsed ms, fails on timeout
wait_eq() {
  local t0 now limit=${4:-30}
  t0=$(now_ns)
  while :; do
    [ "$(get "$1" "$2")" = "$3" ] && { echo $(( ($(now_ns) - t0) / 1000000 )); return 0; }
    now=$(now_ns)
    [ $(( (now - t0) / 1000000000 )) -ge "$limit" ] && return 1
    sleep 0.1
  done
}
wait_code() { # wait_code URL PATH CODE [SECONDS]
  local t0 limit=${4:-30}
  t0=$(now_ns)
  while :; do
    [ "$(code "$1" "$2")" = "$3" ] && { echo $(( ($(now_ns) - t0) / 1000000 )); return 0; }
    [ $(( ($(now_ns) - t0) / 1000000000 )) -ge "$limit" ] && return 1
    sleep 0.1
  done
}

# both directions replicate (the sync containers restart until their peer answers)
wait_sync() { for _ in $(seq 60); do $W status --timeout 3 >/dev/null 2>&1 && return 0; sleep 1; done; echo "sync not working" >&2; return 1; }
mtime() { curl -s -m 20 -H 'Accept: application/json' "$1$(dirname "$2")/?limit=1000" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(next((e["Mtime"] for e in d.get("Entries") or [] if e["FullPath"]==sys.argv[1]), "-"))' "$2"; }
show() { # show PATH -> "A=<code>:<body>  B=<code>:<body>"
  printf 'A=%s:%s  B=%s:%s' "$(code $A "$1")" "$(get $A "$1" | head -c 40 | tr '\n' ' ')" "$(code $B "$1")" "$(get $B "$1" | head -c 40 | tr '\n' ' ')"
}
ms() { echo $(( $(now_ns) / 1000000 )); }
PASS=0; FAIL=0
ok() { PASS=$((PASS+1)); echo "  ok    $*"; }
bad() { FAIL=$((FAIL+1)); echo "  FAIL  $*"; }
# Only invoke this helper on the synthetic pair. Preserve the failed command's
# own diagnosis before cleanup, even if the replicas converge a moment later.
check() {
  local label=$1 out result
  shift
  if out=$("$@" 2>&1); then
    ok "$label"
  else
    result=$?
    bad "$label (exit $result)"
    printf '%s\n' "$out" | sed -n '1,30s/^/  | /p'
  fi
}

# An early return or a scenario with no checks must not silently pass.
run_scenario() {
  local before_pass=$PASS before_fail=$FAIL scenario_rc=0 scenario_skipped=0
  "$1" || scenario_rc=$?
  [ "$FAIL" = "$before_fail" ] || return 0
  if [ "$scenario_rc" != 0 ]; then
    bad "$1 returned $scenario_rc before completing"
  elif [ "$PASS" = "$before_pass" ] && [ "$scenario_skipped" = 0 ]; then
    bad "$1 produced no checks"
  fi
}
skip_scenario() { scenario_skipped=1; echo "  skipped: $*"; }
