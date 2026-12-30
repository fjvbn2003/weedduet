#!/bin/bash
# Exercise `weedduet serve` and the automatic routing fixture on two real nodes.
#
#   test/routing.sh [haproxy] [systemd]      default: both
#
#   haproxy   two nodes, one `weedduet serve` for each, and the automatic routing fixture.
#             Without HAProxy only the answers it would act on are checked, and the part
#             counts as skipped.
#   systemd   systemd-analyze verify, and the unit in the systemd user session if there is one.
#
# Only addresses, ports and paths of the examples are replaced, and every replacement
# is printed. Exit status: 0 all parts ran, 1 a check failed, 77 nothing failed but a
# part was skipped (it says which and why).
set -u
cd "$(dirname "$0")/.." || exit 2
[ "$#" -gt 0 ] || set -- haproxy systemd
for part in "$@"; do
  case $part in haproxy|systemd) ;; *) echo "unknown part: $part" >&2; exit 2 ;; esac
done
EX=examples/routing
echo "== the examples and the documentation show the same text"
python3 -B test/test_routing_examples.py || exit 1

PATH="$PATH:/usr/sbin:/sbin"
. test/lib.sh
BAL="python3 -B $ROOT/test/balancer.py"
# Two addresses of this machine, because the example asks both servers on the same check port.
if [ "$(uname -s)" = Linux ]; then ADDR_A=127.0.0.11 ADDR_B=127.0.0.12 SERVE_B=127.0.0.12
else ADDR_A=127.0.0.1 ADDR_B=127.0.0.1 SERVE_B='[::1]'; fi
A=http://$ADDR_A:$PA B=http://$ADDR_B:$PB
export WEEDDUET_A_URL=$A WEEDDUET_B_URL=$B
SKIPPED='' JOBS='' UNIT='' HAPROXY_PID=''

skip_part() { SKIPPED="$SKIPPED $1"; shift; echo "  skipped: $*"; }
# show_log FILE LABEL [LINES]: the end of a log, for the reader
show_log() { [ ! -s "$1" ] || tail -n "${3:-60}" "$1" | sed "s#$WORK#.work#g; s/^/  | $2: /"; }
# end PID...: ask processes this script started to stop, and make sure
end() {
  local pid
  for pid in "$@"; do
    kill "$pid" 2>/dev/null
    for _ in $(seq 80); do kill -0 "$pid" 2>/dev/null || break; sleep 0.1; done
    kill -KILL "$pid" 2>/dev/null
    wait "$pid" 2>/dev/null
  done
}
unit_remove() {
  [ -n "$UNIT" ] || return 0
  systemctl --user disable --now "$UNIT" >/dev/null 2>&1
  rm -f "${UNIT_DIR:?}/${UNIT:?}"
  systemctl --user reset-failed "$UNIT" >/dev/null 2>&1
  systemctl --user daemon-reload
  UNIT=
}
routing_exit() {
  local result=$?
  trap - INT TERM
  touch "$WORK/clients.log.stop"
  # shellcheck disable=SC2086
  end $JOBS $HAPROXY_PID
  # A paused container cannot be stopped.
  $CT unpause "$RIG-a" >/dev/null 2>&1
  unit_remove
  (exit "$result"); sandbox_exit
}
trap routing_exit EXIT
free_port() { python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }

# As in lib.sh, but each node publishes on its own address.
# shellcheck disable=SC2046
node_up() {
  local side=$1 addr=$ADDR_A; shift
  [ "$side" = a ] || addr=$ADDR_B
  $W up $(node_opts "$side" | sed "s#--publish 127.0.0.1:#--publish $addr:#") "$@" >/dev/null
}
node_down() { $W down --name "$RIG-$1" --data "$RIG-$1-data" >/dev/null; }
# serve_up a|b: with the intervals it is shipped with
serve_up() {
  local addr=$ADDR_A
  [ "$1" = a ] || addr=$SERVE_B
  $W serve --node "$1" --listen "$addr:$HP" >> "$WORK/serve-$1.log" 2>&1 &
  JOBS="$JOBS $!"
  echo "$!" > "$WORK/serve-$1.pid"
}
node_start() { $CT start "$RIG-$1" >/dev/null && $CT start "$RIG-$1-sync" >/dev/null; }
stored() { # how long ago A stored a file, as its `serve` knows it
  curl -s -m 3 "http://$ADDR_A:$HP/state" | python3 -c 'import json,sys; print(json.load(sys.stdin)["stored_seconds"])'
}
# own_files: when each `serve` last wrote its own file, as seen on A. The file of B arrives there too. "none" without
# such a file, and nothing at all when A did not answer.
own_files() {
  curl -s -m 5 -H 'Accept: application/json' "$A/.weedduet/tick/?limit=10" |
    python3 -c 'import json,sys; print(" ".join(sorted(e["Mtime"] for e in json.load(sys.stdin)["Entries"] if "/serve-" in e["FullPath"])) or "none")'
}

# ---------------------------------------------------------------- checks
# These use HP (check port) and FP (the port of HAProxy) of the part below.

# answers TEXT PATH a|b|none|both [SECONDS]: what the two `serve` processes tell a balancer
answers() {
  local t
  t=$($BAL answers "${4:-40}" "$2" "$3" "$ADDR_A:$HP" "$SERVE_B:$HP") && ok "$1 (after $t ms)" || bad "$1: $t"
}
# steady TEXT SECONDS PATH a|b|none|both: the same, without a single other answer
steady() {
  local t
  t=$($BAL steady "$2" "$3" "$4" "$ADDR_A:$HP" "$SERVE_B:$HP") && ok "$1 for $2 s ($t)" || bad "$1: $t"
}
# reason TEXT PATH WORD ADDRESS
reason() {
  local t
  t=$($BAL reason 40 "$2" "$3" "$4") && ok "$1 (after $t ms)" || bad "$1: $t"
}
# goes TEXT a|b|closed: how new connections through HAProxy end, for 3 s in a row
goes() {
  local t
  [ -n "$HAPROXY" ] || return 0
  t=$($BAL goes "$WORK/clients.log" 40 "$2") && ok "$1" || bad "$1: $t"
}
# moves TEXT SINCE OLD NEW: a move as seen by a client that connects again all the time
moves() {
  local t
  [ -n "$HAPROXY" ] || return 0
  t=$($BAL moved "$WORK/clients.log" "$2" "$3" "$4") && ok "$1: $t" || bad "$1: $t"
}
# only TEXT SINCE a|b: every write since then went to this server
only() {
  local t
  [ -n "$HAPROXY" ] || return 0
  t=$($BAL only "$WORK/clients.log" "$2" "$3") && ok "$1: $t" || bad "$1: $t"
}
# hold NAME: a session through HAProxy that stays open
hold() {
  [ -n "$HAPROXY" ] || return 0
  $BAL hold "$FP" "$WORK/hold-$1.log" & JOBS="$JOBS $!"
  $BAL event "$WORK/hold-$1.log" 0 open 10 >/dev/null || bad "open a session: $(cat "$WORK/hold-$1.log")"
}
# closed TEXT NAME SINCE
closed() {
  local t
  [ -n "$HAPROXY" ] || return 0
  t=$($BAL event "$WORK/hold-$2.log" "$3" closed 30) && ok "$1 ($t ms after the start of the command)" || bad "$1: $t"
}
haproxy_start() {
  # -db: stay in the foreground, so that the log and the process belong to this script
  $HAPROXY -db -f "$WORK/haproxy.cfg" -f "$WORK/stats.cfg" >> "$WORK/haproxy.log" 2>&1 & HAPROXY_PID=$!
}
logs() {
  local side
  show_log "$WORK/haproxy.log" haproxy
  show_log "$WORK/serve-a.log" "serve A"; show_log "$WORK/serve-b.log" "serve B"; show_log "$WORK/serve-s3.log" "serve A with S3"
  for side in a b; do
    $CT inspect -f '{{.State.Status}}, exit {{.State.ExitCode}}, started {{.State.StartedAt}}' "$RIG-$side" 2>&1 | sed "s/^/  | container $side: /"
    $CT logs --tail 40 "$RIG-$side" 2>&1 | cut -c1-300 | sed "s/^/  | container $side: /"
  done
  [ ! -s "$WORK/clients.log" ] || awk '$3 != last { print; last = $3 }' "$WORK/clients.log" | tail -30 | sed 's/^/  | new writes, start end result: /'
}

part_haproxy() {
  local out before=$FAIL
  HAPROXY=$(command -v haproxy || true)
  HP=$(free_port); FP=$(free_port)
  echo "== haproxy (automatic test fixture): one active server through a stop, a freeze, a cut link and refused writes"
  if [ -n "$HAPROXY" ]; then
    $HAPROXY -v | head -1 | sed 's/^/  | /'
    out=$($HAPROXY -c -f test/routing-automatic.cfg 2>&1) && ok "haproxy -c accepts the automatic routing fixture" || bad "haproxy -c on the automatic fixture"
    [ -z "$out" ] || echo "$out" | sed 's/^/  | /'
  else
    echo "  haproxy is not installed here. Only the answers it would act on are checked."
  fi
  # On macOS both data ports are on 127.0.0.1, but B answers health checks on ::1.
  out=$($BAL fill test/routing-automatic.cfg "$WORK/haproxy.cfg" "192.0.2.11:8888=>$ADDR_A:$PA*1" "192.0.2.12:8888=>$ADDR_B:$PB addr $SERVE_B*1" \
    "check port 8889 =>check port $HP *1" "bind 127.0.0.1:8888=>bind 127.0.0.1:$FP*1") || { bad "fill in the example: $out"; return 1; }
  diff test/routing-automatic.cfg "$WORK/haproxy.cfg" | sed -n 's/^> */  | replaced: /p'
  # A second file, so that the test can ask which server took a write. The example stays as it is.
  printf 'global\n    stats socket %s mode 600 level user\n' "$WORK/h.sock" > "$WORK/stats.cfg"
  rig_up || { bad "could not build the pair"; return 1; }
  serve_up a; serve_up b

  healthy_pair || { logs; return 1; }
  stop_a
  stop_b
  freeze_a
  cut_link
  stop_sync
  refuse_writes
  fill_disk
  touch "$WORK/clients.log.stop"
  check "verify says IDENTICAL" $W verify --wait 90
  gateway
  if [ "$FAIL" = "$before" ]; then show_log "$WORK/haproxy.log" haproxy; else logs; fi
  # shellcheck disable=SC2086
  end $JOBS $HAPROXY_PID
  JOBS='' HAPROXY_PID=''
  # The last deletion on B still has to arrive on A.
  for _ in $(seq 50); do [ "$(own_files)" = none ] && break; sleep 0.2; done
  [ "$(own_files)" = none ] && ok "every serve removed its own file when it stopped" || bad "serve left files behind: $(own_files)"
  ct_rm 2 "$RIG-b-disk" >/dev/null 2>&1   # still there if fill_disk ended early
  rig_down
  [ -n "$HAPROXY" ] || skip_part haproxy "HAProxy itself did not run, because it is not installed. The checks above are about the nodes and serve only."
}

healthy_pair() {
  local first second pid before=$FAIL
  echo "  -- a healthy pair"
  answers "/filer: both are offered" /filer both
  answers "/health: both say yes" /health both
  reason "/s3 is refused where no gateway was named" /s3 s3_not_configured "$ADDR_A:$HP"
  sleep 3
  first=$(own_files); steady "/filer: both stay offered" 25 /filer both; second=$(own_files)
  [ "${first:-none}" != none ] && [ "$first" = "$second" ] && ok "meanwhile serve wrote nothing, the heartbeats were enough (A stored a file $(stored) s ago or less)" ||
    bad "serve wrote its own file: '$first' then '$second'"
  # Every killed one would otherwise leave a file, and a listing of more than 1000 entries is no answer to anybody.
  for _ in 1 2 3; do
    pid=$(cat "$WORK/serve-b.pid"); kill -KILL "$pid"; wait "$pid" 2>/dev/null
    serve_up b; answers "B is offered after its serve was killed with SIGKILL" /filer both
  done
  second=$(own_files | wc -w | tr -d ' ')
  [ "$second" = 2 ] && ok "after that there is still one file for each serve" || bad "files of the two serve processes: $second"
  [ -n "$HAPROXY" ] || return 0
  check "haproxy -c accepts the file with the addresses of this test" $HAPROXY -c -f "$WORK/haproxy.cfg" -f "$WORK/stats.cfg"
  haproxy_start
  for _ in $(seq 50); do [ -S "$WORK/h.sock" ] && break; sleep 0.1; done
  $BAL clients "$FP" "$WORK/h.sock" "$WORK/clients.log" & JOBS="$JOBS $!"
  goes "HAProxy started: new writes go to A only" a
  [ "$FAIL" = "$before" ]
}

stop_a() {
  local t0 t
  echo "  -- A is stopped, a file changes on B, A returns"
  put "$A" /routing/moved v1 >/dev/null; wait_eq "$B" /routing/moved v1 >/dev/null || bad "first version on B"
  hold stop
  t0=$(ms); node_stop a || bad "stop A"
  echo "  the stop took $(( $(ms) - t0 )) ms"
  answers "/filer: only B is offered" /filer b
  answers "/health: both say no" /health none
  goes "new writes go to B" b
  moves "stop of A, counted from the start of the command" "$t0" a b
  closed "the session that was open to A is closed" stop "$t0"
  put "$B" /routing/moved v2 >/dev/null
  t0=$(ms); node_start a || bad "start A"
  answers "/filer: A is offered again" /filer both
  t=$(ms)
  echo "  at that moment A had '$(get "$A" /routing/moved)' where B had '$(get "$B" /routing/moved)'"
  wait_eq "$A" /routing/moved v2 120 >/dev/null && ok "A had the newer file $(( $(ms) - t )) ms after it was offered again" || bad "A did not get the newer file"
  answers "/health: both say yes" /health both 60
  # HAProxy calls A up again only after two more checks. Before that nothing could go back.
  [ -z "$HAPROXY" ] || sleep 10
  only "A returned and no write went back to it" "$t0" b
}

stop_b() {
  local t0 pid
  echo "  -- a planned stop of B: first its serve, then the node"
  pid=$(cat "$WORK/serve-b.pid")
  t0=$(ms); end "$pid"
  goes "new writes go to A while B still runs" a
  node_stop b || bad "stop B"
  moves "planned stop of B, counted from the end of its serve" "$t0" b a
  serve_up b
  answers "/filer: only A is offered" /filer a
  node_start b || bad "start B"
  answers "/health: both say yes" /health both 60
}

freeze_a() {
  local t0 t out
  echo "  -- A is frozen while a client writes to it"
  put "$A" /late/file base >/dev/null; wait_eq "$B" /late/file base >/dev/null || bad "first version on B"
  hold freeze
  t0=$(ms); $CT pause "$RIG-a" >/dev/null || bad "pause A"
  out=$(printf old-on-a | curl -s -m 1 -o /dev/null -w '%{http_code}' -X PUT --data-binary @- "$A/late/file")
  [ "$out" = 000 ] && ok "a write sent straight to A gets no answer and its client gives up" || bad "the frozen A answered $out"
  answers "/filer: only B is offered" /filer b
  echo "  that was $(( $(ms) - t0 )) ms after the freeze"
  goes "new writes go to B" b
  moves "freeze of A, counted from the start of the command" "$t0" a b
  closed "the session that was open to A is closed" freeze "$t0"
  [ "$(put "$B" /late/file new-on-b)" = 201 ] && ok "B accepts a newer version of the same file" || bad "write to B"
  sleep 2
  t0=$(ms); $CT unpause "$RIG-a" >/dev/null || bad "unpause A"
  t=$(wait_eq "$B" /late/file old-on-a 60) &&
    ok "the documented limit, A finished the old write after the freeze and it replaced the newer file on B ($t ms)" ||
    bad "after the freeze: $(show /late/file)"
  answers "/filer: A is offered again" /filer both
  answers "/health: both say yes" /health both 60
  # Longer than HAProxy needs to call A up again.
  [ -z "$HAPROXY" ] || sleep 10
  only "A answers again and no write went back to it" "$t0" b
  # Usually both have the old content now. The two versions can also cross on the way and stay exchanged.
  sleep 3
  echo "  recorded, not checked: A has '$(get "$A" /late/file)' and B has '$(get "$B" /late/file)'"
  check "an operator who knows that B was right copies it back" $W repair --path /late --prefer b --max-paths 2
  [ -n "$HAPROXY" ] || return 0
  echo "  -- clients are sent back to A by hand: HAProxy starts with an empty table"
  end "$HAPROXY_PID"; haproxy_start
  goes "new writes go to A" a
}

cut_link() {
  local t0
  echo "  -- the link between the servers is cut"
  put "$A" /routing/cut v1 >/dev/null; wait_eq "$B" /routing/cut v1 >/dev/null || bad "first version on B"
  t0=$(ms); partition || bad "cut the link"
  answers "/health: both say no" /health none 60
  reason "it names the heartbeat" /health heartbeat_stale "$ADDR_A:$HP"
  steady "/filer: both stay offered" 15 /filer both
  only "no write left A" "$t0" a
  put "$A" /routing/cut v2 >/dev/null
  [ "$(get "$B" /routing/cut)" = v1 ] && ok "the documented limit, B still answers with the older file" || bad "B: $(show /routing/cut)"
  heal || bad "restore the link"
  answers "/health: the link is back, both say yes" /health both 90
}

stop_sync() {
  local first second
  echo "  -- the sync containers of both nodes are stopped, so nobody writes a heartbeat"
  first=$(own_files)
  $CT stop -t 5 "$RIG-a-sync" "$RIG-b-sync" >/dev/null || bad "stop the sync containers"
  steady "/filer: both stay offered" 45 /filer both
  answers "/health: both say no" /health none
  second=$(own_files)
  [ -n "$first" ] && [ "${second:-none}" != none ] && [ "$first" != "$second" ] && ok "serve wrote its own small file instead (A stored a file $(stored) s ago or less)" || bad "no write of its own: '$first' then '$second'"
  $CT start "$RIG-a-sync" "$RIG-b-sync" >/dev/null || bad "start the sync containers"
  answers "/health: both say yes" /health both 60
}

# SeaweedFS stops writing to a volume when the disk has less free space than -volume.minFreeSpace.
# A limit of 99 percent has that effect on any disk, without filling one.
refuse_writes() {
  local t0 t out
  echo "  -- B counts its disk as full: it still returns files and refuses writes"
  node_down b || bad "remove B"
  t0=$(ms); node_up b --server-arg=-volume.minFreeSpace=99 || bad "start B with a limit of 99 percent free space"
  t=$($BAL reason 150 /filer writes_failed "$SERVE_B:$HP") && ok "/filer of B names writes_failed, $(( $(ms) - t0 )) ms after the start command" || bad "B: $t"
  out=$(code "$B" /routing/cut); t=$(put "$B" /routing/refused x)
  [ "$out" = 200 ] && [ "$t" != 201 ] && ok "at that moment B still returned a file (200) and refused a write ($t)" || bad "B answered $out to a read and $t to a write"
  answers "/filer: only A is offered" /filer a
  goes "new writes stay on A" a
  node_down b && node_up b || bad "start B without the limit"
  answers "/filer: both are offered" /filer both 60
  answers "/health: both say yes" /health both 90
}

# A disk that is really full. SeaweedFS keeps its metadata in several stores next to the files. One whose log could
# not be written goes on refusing after there is space again. The filer of 3.85 also stores its change log again and
# again while the entry for it cannot be written. Nothing refers to these copies, so space that is freed later can be
# too little, and a restart does not always help. The way back that always works is an empty node.
# B gets a small disk of its own for this.
b_used() { $CT exec "$RIG-b" sh -c 'cat /data/*.dat | wc -c' 2>/dev/null; }
fill_disk() {
  local t0 t before after
  echo "  -- the disk of B fills up"
  [ "$CT" = docker ] || { echo "  not run with $CT: rootless Podman cannot mount the small disk (a tmpfs volume)"; return 0; }
  node_down b && $CT volume rm "$RIG-b-data" >/dev/null &&
    $CT volume create --driver local --opt type=tmpfs --opt device=tmpfs --opt o=size=150m "$RIG-b-data" >/dev/null &&
    $CT run -d --name "$RIG-b-disk" -v "$RIG-b-data:/data" --entrypoint sleep "$IMG" 3600 >/dev/null &&   # keeps it mounted while B restarts
    node_up b --volume-size-limit-mb 8 || { bad "B with a small disk"; return 1; }
  answers "/health: B is filled again, both say yes" /health both 90
  before=$(b_used)
  $CT exec "$RIG-b" sh -c 'dd if=/dev/zero of=/data/fill bs=1M 2>/dev/null; df -k /data | tail -1' | awk '{ print "  B has " $4 " KiB left" }'
  t0=$(ms)
  t=$($BAL reason 150 /filer writes_failed "$SERVE_B:$HP") && ok "/filer of B names writes_failed, $(( $(ms) - t0 )) ms after the disk was full" || bad "B: $t"
  sleep 60
  $CT exec "$RIG-b" rm /data/fill || bad "free the space"
  sleep 60
  after=$(b_used)
  echo "  recorded, not checked: 60 s after there is space again /filer of B says '$(curl -s -m 3 "http://$SERVE_B:$HP/filer")'"
  echo "  recorded, not checked: the volume files of B grew from ${before:-?} to ${after:-?} bytes, $($CT exec "$RIG-b" df -k /data | awk 'END { print $4 }') KiB are left"
  echo "  recorded, not checked: metadata log write failed: $($CT logs "$RIG-b" 2>&1 | grep -c 'metadata log write failed') times"
  $CT restart -t 30 "$RIG-b" >/dev/null && $CT start "$RIG-b-sync" >/dev/null || bad "restart B"
  t=$($BAL answers 60 /filer both "$ADDR_A:$HP" "$SERVE_B:$HP") && t="yes, after $t ms" || t="no: $t"
  echo "  recorded, not checked: B is offered within 60 s after a restart: $t"
  # As in docs/routing.md: B starts again without its data and copies the files from A.
  node_down b && ct_rm 2 "$RIG-b-disk" >/dev/null 2>&1 && $CT volume rm "$RIG-b-data" >/dev/null && node_up b || { bad "B without its data"; return 1; }
  answers "/filer: B started empty, both are offered" /filer both 60
  answers "/health: both say yes" /health both 90
}

# The gateway of A with the policy of docs/s3.md. The two `serve` processes so far know nothing about it.
gateway() {
  local port with without t
  echo "  -- A with an S3 gateway"
  port=$(free_port); with=$(free_port); without=$(free_port)
  node_down a && $W s3-config --bucket orders --access read-write --out "$WORK/app-a.json" >/dev/null &&
    node_up a --publish "$ADDR_A:$port:8333" --s3-config "$WORK/app-a.json" --s3-access read-write ||
    { bad "start A with S3"; return 1; }
  $W serve --node a --listen "127.0.0.1:$with" --s3 "$ADDR_A:$port" > "$WORK/serve-s3.log" 2>&1 & JOBS="$JOBS $!"
  $W serve --node a --listen "127.0.0.1:$without" --s3 "$ADDR_A:$(free_port)" > "$WORK/serve-closed.log" 2>&1 & JOBS="$JOBS $!"
  t=$($BAL answer 40 /s3 200 "127.0.0.1:$with") && ok "/s3: the gateway answers and denies an anonymous listing (after $t ms)" || bad "/s3: $t"
  reason "/s3 is refused where nothing listens on the S3 port" /s3 s3_unavailable "127.0.0.1:$without"
  t=$($BAL answer 40 /filer 200 "127.0.0.1:$without") && ok "/filer does not depend on S3" || bad "/filer: $t"
  $CT pause "$RIG-a" >/dev/null || bad "pause A"
  reason "/s3 is refused while A is frozen" /s3 s3_unavailable "127.0.0.1:$with"
  $CT unpause "$RIG-a" >/dev/null || bad "unpause A"
  t=$($BAL answer 40 /s3 200 "127.0.0.1:$with") && ok "/s3 is offered again (after $t ms)" || bad "/s3: $t"
}

# ---------------------------------------------------------------- systemd

# verify_unit FILE: 0 if systemd-analyze has nothing to say about this unit. The output is left in VERIFY_OUT.
verify_unit() {
  local rc=0 only=''
  # Without this option the exit status is 0 whatever it finds. Older versions do not have it.
  systemd-analyze --help 2>/dev/null | grep -q recursive-errors && only=--recursive-errors=no
  # It wants a runtime directory even where there is no user session.
  # shellcheck disable=SC2086
  VERIFY_OUT=$(XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-$WORK/runtime} systemd-analyze --user $only verify "$1" 2>&1) || rc=$?
  [ "$rc" = 0 ] && ! echo "$VERIFY_OUT" | grep -q "$(basename "$1" .service)"
}
unit_answers() { $BAL answer 40 /filer 503 "$ADDR_A:$HP"; }
main_pid() { systemctl --user show -p MainPID "$UNIT" | cut -d= -f2; }

part_systemd() {
  local t t0 out pid new
  echo "== systemd: the user unit, without a node"
  command -v systemd-analyze >/dev/null 2>&1 || { skip_part systemd "systemd is not installed here"; return 0; }
  systemctl --version | head -1 | sed 's/^/  | /'
  (umask 077; mkdir -p "$WORK/runtime")
  verify_unit "$EX/weedduet-serve.service" && ok "systemd-analyze verify accepts the unit as shipped" || bad "systemd-analyze verify: $VERIFY_OUT"
  # The same check has to notice a unit that cannot start, or it says nothing.
  sed 's#/usr/bin/python3#/nonexistent/python3#' $EX/weedduet-serve.service > "$WORK/weedduet-broken.service"
  verify_unit "$WORK/weedduet-broken.service" && bad "systemd-analyze verify did not notice a missing program" || ok "it refuses a copy that starts a missing program"
  if ! out=$(systemctl --user show-environment 2>&1); then
    echo "  skipped: starting the unit needs a systemd user session (loginctl enable-linger, XDG_RUNTIME_DIR). It said: $(echo "$out" | head -1)"
    return 0
  fi
  HP=$(free_port)
  UNIT_DIR=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
  mkdir -p "$UNIT_DIR" || { bad "create the unit directory"; return 1; }
  UNIT=$RIG-serve.service
  printf 'WEEDDUET_A_URL=%s\nWEEDDUET_B_URL=%s\n' "$A" "$B" > "$WORK/weedduet.env"
  out=$($BAL fill $EX/weedduet-serve.service "$UNIT_DIR/$UNIT" "%h/weedduet/weedduet.env=>$WORK/weedduet.env*1" \
    "%h/weedduet/bin/weedduet serve=>$ROOT/bin/weedduet serve*1" "192.0.2.11:8889=>$ADDR_A:$HP*1") || { bad "fill in the example: $out"; return 1; }
  diff $EX/weedduet-serve.service "$UNIT_DIR/$UNIT" | sed -n "s#$ROOT#CHECKOUT#g; s/^> */  | replaced: /p"
  out=$(systemctl --user daemon-reload 2>&1 && systemctl --user enable --now "$UNIT" 2>&1) && ok "daemon-reload and enable --now" || bad "enable --now: $out"
  t=$(unit_answers) && ok "without a node /filer is 503, $t ms after the start" || bad "without a node: $t"
  sleep 5
  systemctl --user is-active --quiet "$UNIT" && ok "it keeps running without a node" || bad "it stopped without a node"
  pid=$(main_pid); new=$pid
  t0=$(ms); systemctl --user kill --signal=SIGKILL "$UNIT"
  for _ in $(seq 100); do
    new=$(main_pid)
    [ "${new:-0}" -gt 1 ] && [ "$new" != "$pid" ] && break
    sleep 0.1
  done
  t=$(unit_answers) && [ "$new" != "$pid" ] && ok "killed with SIGKILL: it answers again $(( $(ms) - t0 )) ms after the kill" || bad "after SIGKILL (process $pid, then ${new:-none}): $t"
  systemctl --user stop "$UNIT"
  out=$(systemctl --user show -p ActiveState -p Result "$UNIT" | sort | tr '\n' ' ')
  [ "$out" = "ActiveState=inactive Result=success " ] && ok "stop: inactive, no failure recorded" || bad "after stop: $out"
  journalctl --user --no-pager -o cat -n 40 -u "$UNIT" 2>&1 | sed "s#$ROOT#CHECKOUT#g; s/^/  | journal: /"
  unit_remove
}

echo "weedduet routing: $($CT --version), image $IMG, $(date -u +%FT%TZ)"
$W version | sed 's/^/  /'
for part in "$@"; do
  "part_$part" || [ "$FAIL" -gt 0 ] || bad "$part ended early"
done
echo "== result: $PASS ok, $FAIL failed, parts skipped:${SKIPPED:- none} ($SECONDS s)"
[ "$FAIL" = 0 ] || exit 1
[ -z "$SKIPPED" ] || exit 77
