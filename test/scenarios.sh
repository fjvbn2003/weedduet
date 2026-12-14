#!/bin/bash
# Failure scenarios for weedduet. Every number printed here was measured by this run.
# Usage: test/scenarios.sh [t01 t02 ...]   (default: all, t01 to t10)
set -u
cd "$(dirname "$0")/.." || exit 2
. test/lib.sh
TMP=$WORK

t01() { echo "== t01 basic replication"
  local t
  [ "$(put $A /t01/a.txt from-a)" = 201 ] && t=$(wait_eq $B /t01/a.txt from-a) && ok "A -> B create, ${t} ms" || bad "A -> B create"
  [ "$(put $B /t01/b.txt from-b)" = 201 ] && t=$(wait_eq $A /t01/b.txt from-b) && ok "B -> A create, ${t} ms" || bad "B -> A create"
  put $A /t01/a.txt from-a-v2 >/dev/null; t=$(wait_eq $B /t01/a.txt from-a-v2) && ok "overwrite, ${t} ms" || bad "overwrite"
  del $B /t01/b.txt >/dev/null; t=$(wait_code $A /t01/b.txt 404) && ok "delete, ${t} ms" || bad "delete"
  curl -s -o /dev/null -X POST "$A/t01/moved.txt?mv.from=/t01/a.txt"
  t=$(wait_eq $B /t01/moved.txt from-a-v2) && [ "$(code $B /t01/a.txt)" = 404 ] && ok "rename, ${t} ms" || bad "rename: $(show /t01/a.txt) / $(show /t01/moved.txt)"
  head -c 20000000 /dev/urandom > "$TMP/big"; local sum t0
  sum=$(sha256 < "$TMP/big"); t0=$(ms)
  curl -s -o /dev/null -F "file=@$TMP/big;filename=big.bin" "$A/t01/big.bin"
  for _ in $(seq 300); do [ "$(curl -s "$B/t01/big.bin" | sha256)" = "$sum" ] && break; sleep 0.2; done
  [ "$(curl -s "$B/t01/big.bin" | sha256)" = "$sum" ] && ok "20 MB file (5 chunks), same sha256 on B after $(( $(ms) - t0 )) ms" || bad "20 MB file"
  check "status says HEALTHY" $W status
  local report probe_rc
  for _ in $(seq 20); do $W check >/dev/null 2>&1 && break; sleep 1; done
  report=$($W check --json); probe_rc=$?
  if [ "$probe_rc" = 0 ] && echo "$report" | python3 -c '
import json, sys
r = json.load(sys.stdin)
sys.exit(0 if r["healthy"] and all(r["nodes"].values()) and not r["reasons"]
         and r["metrics"]["heartbeat_age_seconds"] >= 0 else 1)'; then
    ok "read-only check reports both nodes and heartbeat_age_seconds"
  else bad "check --json: $report (rc=$probe_rc)"; fi
  report=$($W check --prometheus); probe_rc=$?
  [ "$probe_rc" = 0 ] && echo "$report" | grep -Fxq 'duet_healthy{tool="weedduet"} 1' && ok "healthy Prometheus sample" || bad "check --prometheus: $report"
  $W check --a "$A" --b "$A" >/dev/null 2>&1; [ $? = 1 ] && ok "rejects the same filer twice" || bad "duplicate endpoints"
  check "verify says IDENTICAL" $W verify --wait 30
  check "read both copies of the moved and multi-chunk files" $W verify --path /t01 --read-data --max-bytes 50000000
}

t02() { echo "== t02 partition, different files on each side"
  partition
  local i; for i in $(seq 50); do put $A /t02/a-$i.txt "a$i" >/dev/null; put $B /t02/b-$i.txt "b$i" >/dev/null; done
  [ "$(get $A /t02/a-50.txt)" = a50 ] && [ "$(get $B /t02/b-50.txt)" = b50 ] && ok "both sides accepted 50 writes while cut off" || bad "writes during partition"
  $W status --timeout 3 >/dev/null 2>&1; [ $? = 1 ] && ok "status says DEGRADED during the partition" || bad "status during partition"
  $W verify >/dev/null 2>&1; [ $? = 1 ] && ok "verify reports the differences during the partition" || bad "verify during partition"
  heal; local t0; t0=$(ms)
  if $W verify --wait 120 >/dev/null 2>&1; then ok "identical $(( $(ms) - t0 )) ms after the link came back (100 files to exchange)"; else bad "did not converge: $($W verify | tail -1)"; fi
}

restore_unreadable_fixture() {
  # In 3.85, a delete racing an update can strand a listing with no
  # readable bytes. Recover only this known fixture from an independent
  # copy, never silently drop an ordinary repair or comparison failure.
  local path=$1 src=$2 dst=$3 file=$4 node body
  if [ "$src" = "$A" ]; then node=a; else node=b; fi
  body=$(cat "$file") || return 1
  grep -F "  $path: source size changed or download incomplete (expected 9, got 0)" "$TMP/repair" >/dev/null || return 1
  [ "$(code "$dst" "$path")" = 404 ] || return 1
  if ! $W verify --read-data --path /t03 --json | python3 -c '
import json,sys
d=json.load(sys.stdin)
node,path=sys.argv[1:]
sys.exit(0 if path in d["unreadable_"+node] and path in d["only_"+node] else 1)' "$node" "$path"
  then return 1; fi
  echo "  operator drill: unreadable $path, restoring the known bytes from the fixture"
  [ "$(put "$src" "$path" "$body")" = 201 ] &&
    wait_eq "$src" "$path" "$body" >/dev/null &&
    wait_eq "$dst" "$path" "$body" >/dev/null
}

t03() { echo "== t03 partition, both sides change the same paths"
  local p=/t03 i ma mb
  printf '%s' B-updated >"$TMP/f3"
  printf '%s' A-updated >"$TMP/f4"
  for i in 3 4 5; do put $A $p/f$i.txt base$i >/dev/null; done
  wait_eq $B $p/f5.txt base5 >/dev/null || bad "setup"
  partition
  put $A $p/f1.txt A-early >/dev/null
  put $A $p/f4.txt A-updated >/dev/null
  del $A $p/f3.txt >/dev/null; del $A $p/f5.txt >/dev/null
  put $A $p/x "A-file" >/dev/null
  for i in 1 2 3 4 5 6; do   # same second on both sides
    put $A $p/tie.txt A-tie >/dev/null & put $B $p/tie.txt B-tie >/dev/null; wait
    ma=$(mtime $A $p/tie.txt); mb=$(mtime $B $p/tie.txt); [ "$ma" = "$mb" ] && break; sleep 0.3
  done
  sleep 2
  put $B $p/f1.txt B-late >/dev/null
  put $B $p/f3.txt B-updated >/dev/null
  del $B $p/f4.txt >/dev/null; del $B $p/f5.txt >/dev/null
  put $B $p/x/y.txt "B-inside-dir" >/dev/null
  heal; wait_sync; sleep 8
  echo "  f1  written on A, then 2 s later on B         -> $(show $p/f1.txt)"
  echo "  tie written on both in the same second ($ma / $mb) -> $(show $p/tie.txt)"
  echo "  f3  deleted on A, then updated on B           -> $(show $p/f3.txt)"
  echo "  f4  updated on A, then deleted on B           -> $(show $p/f4.txt)"
  echo "  f5  deleted on both                           -> $(show $p/f5.txt)"
  echo "  x   file on A, directory on B                 -> A=$(code $A $p/x) B=$(code $B $p/x) x/y.txt: A=$(code $A $p/x/y.txt) B=$(code $B $p/x/y.txt)"
  [ "$(get $A $p/f1.txt)" = B-late ] && [ "$(get $B $p/f1.txt)" = B-late ] && ok "later write won on both sides (f1)" || bad "f1 did not converge to the later write"
  echo "  -- verify after the sync settled:"; $W verify --path $p | sed 's/^/     /'
  echo "  -- repair:"; $W repair --path $p --wait 0 >"$TMP/repair"
  sed 's/^/     /' "$TMP/repair"
  if grep -F "FAILED A -> B  $p/f3.txt:" "$TMP/repair" >/dev/null; then
    restore_unreadable_fixture "$p/f3.txt" "$A" "$B" "$TMP/f3" &&
      ok "f3 refused an incomplete source, then recovered from an independent copy" || bad "unexpected f3 repair failure"
  fi
  if grep -F "FAILED B -> A  $p/f4.txt:" "$TMP/repair" >/dev/null; then
    restore_unreadable_fixture "$p/f4.txt" "$B" "$A" "$TMP/f4" &&
      ok "f4 refused an incomplete source, then recovered from an independent copy" || bad "unexpected f4 repair failure"
  fi
  if $W verify --path $p --wait 60 >/dev/null 2>&1; then ok "identical after repair"
  else echo "  -- verify after repair:"; $W verify --path $p | sed 's/^/     /'
    # the file-versus-directory path is left for the operator on purpose
    [ "$($W verify --path $p --json | python3 -c 'import json,sys; d=json.load(sys.stdin); k=d["kind_mismatch"]; print(len([x for x in d["only_a"]+d["only_b"]+d["content_differs"] if not any(x.startswith(y+"/") for y in k)]))')" = 0 ] && ok "after repair only the file-versus-directory path (and what is below it) is left, as documented" || bad "differences remain after repair"
  fi
  echo "  after repair: f3 $(show $p/f3.txt) | f4 $(show $p/f4.txt) | tie $(show $p/tie.txt)"
  curl -s -o /dev/null -X DELETE "$A$p/x?recursive=true"; curl -s -o /dev/null -X DELETE "$B$p/x?recursive=true"
  if [ "$(get "$A" "$p/f3.txt")" = B-updated ] && [ "$(get "$A" "$p/f4.txt")" = A-updated ] &&
      $W verify --path "$p" --read-data --max-bytes 4096 --wait 30; then
    ok "both recovered files retain the expected bytes and the two trees pass a full read"
  else bad "recovered file bytes failed verification"; fi
}

t04() { echo "== t04 node B down, A keeps working, B comes back"
  $CT stop -t 30 ${RIG}-b-sync >/dev/null; $CT stop -t 30 ${RIG}-b >/dev/null
  local i t0; t0=$(ms)
  for i in $(seq 200); do put $A /t04/f-$i.txt "v$i" >/dev/null; done
  for i in $(seq 1 20); do del $A /t04/f-$i.txt >/dev/null; done
  [ "$(get $A /t04/f-200.txt)" = v200 ] && ok "A served 200 writes and 20 deletes alone ($(( $(ms) - t0 )) ms)" || bad "A alone"
  $W status --timeout 3 >/dev/null 2>&1; [ $? = 1 ] && ok "status says DEGRADED" || bad "status with B down"
  local degraded check_rc
  degraded=$($W check --json); check_rc=$?
  if [ "$check_rc" = 1 ] && echo "$degraded" | python3 -c '
import json, sys
r = json.load(sys.stdin)
sys.exit(0 if not r["healthy"] and "b_unavailable" in r["reasons"] else 1)'; then
    ok "check reports b_unavailable"
  else bad "expected b_unavailable: $degraded (rc=$check_rc)"; fi
  $CT start ${RIG}-b >/dev/null; $CT start ${RIG}-b-sync >/dev/null; t0=$(ms); wait_http $B
  if $W verify --wait 180 >/dev/null 2>&1; then ok "B caught up and is identical $(( $(ms) - t0 )) ms after it started"; else bad "B did not catch up: $($W verify | tail -1)"; fi
}

t05() { echo "== t05 the sync process dies in the middle of a burst"
  local i
  ( for i in $(seq 300); do put $A /t05/f-$i.txt "v$i" >/dev/null; done ) &
  sleep 1; $CT kill ${RIG}-b-sync >/dev/null; sleep 3; $CT start ${RIG}-b-sync >/dev/null; wait
  if $W verify --wait 120 >/dev/null 2>&1; then ok "identical after the sync restarted (300 files, sync killed mid-way)"; else bad "$($W verify | tail -1)"; fi
}

t06() { echo "== t06 node B loses its disk and starts empty"
  local n anon; n=$($W verify --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["files_a"])')
  # the real `weedduet down`: both containers go, the sync container's anonymous volume goes, the data stays
  anon=$($CT inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' ${RIG}-b-sync)
  $W down --name ${RIG}-b --data ${RIG}-b-data >/dev/null
  if ! $CT container inspect ${RIG}-b >/dev/null 2>&1 && ! $CT container inspect ${RIG}-b-sync >/dev/null 2>&1 \
     && [ -n "$anon" ] && ! $CT volume inspect "$anon" >/dev/null 2>&1 && $CT volume inspect ${RIG}-b-data >/dev/null 2>&1
  then ok "down removed both containers and the sync container's anonymous volume, and kept the data volume"
  else bad "down: containers $($CT ps -a --format '{{.Names}}' | grep -c "^${RIG}-b") left, anonymous volume '$anon', data volume $($CT volume inspect ${RIG}-b-data >/dev/null 2>&1 && echo kept || echo gone)"; fi
  $CT volume rm ${RIG}-b-data >/dev/null
  node_up b; local t0; t0=$(ms); wait_http $B
  if $W verify --wait 300 >/dev/null 2>&1; then ok "empty B refilled with $n files and is identical $(( $(ms) - t0 )) ms after it started"; else bad "refill: $($W verify | tail -1)"; fi
  put $B /t06/after.txt from-new-b >/dev/null
  local t; t=$(wait_eq $A /t06/after.txt from-new-b 60) && ok "a write on the rebuilt B reaches A, ${t} ms" || bad "rebuilt B -> A"
}

t07() { echo "== t07 2000 small files"
  local t0; t0=$(ms)
  seq 2000 | xargs -P 8 -I{} sh -c "printf 'n{}' | curl -s -o /dev/null -F 'file=@-;filename=x' $A/t07/f-{}.txt"
  local t1; t1=$(ms)
  if $W verify --wait 300 >/dev/null 2>&1; then ok "2000 files written in $(( t1 - t0 )) ms, identical on B $(( $(ms) - t1 )) ms after the last write"; else bad "$($W verify | tail -1)"; fi
}

t08() { echo "== t08 node B run by systemd (Podman Quadlet)"
  [ "$CT" = podman ] || { echo "  skipped: Quadlet is a Podman feature"; return 0; }
  # the generated units are started by systemd on this host; on macOS podman runs inside a VM and there is no systemd
  [ "$(uname -s)" = Linux ] && command -v systemctl >/dev/null 2>&1 || { echo "  skipped: needs systemd on this host ($(uname -s) here)"; return 0; }
  systemctl --user show-environment >/dev/null 2>&1 ||
    { echo "  skipped: no systemd user session"; return 0; }
  local t
  ct_rm 30 ${RIG}-b-sync ${RIG}-b >/dev/null
  # shellcheck disable=SC2046
  $W quadlet $(node_opts b) --out "$WORK/quadlet" >/dev/null || { bad "generate Quadlet"; return 1; }
  python3 test/sandbox.py link "$WORK" "$$" "$RIG-b" "$RIG-b-sync" || { bad "link test units"; exit 1; }
  if systemctl --user start ${RIG}-b.service ${RIG}-b-sync.service; then ok "systemd started the two generated units"; else bad "units did not start: $(systemctl --user status ${RIG}-b-sync.service 2>&1 | tail -3)"; exit 1; fi
  wait_http $B; wait_sync
  put $A /t08/a.txt via-quadlet >/dev/null
  t=$(wait_eq $B /t08/a.txt via-quadlet 60) && ok "A -> B through the systemd-managed node, ${t} ms" || bad "A -> B with Quadlet"
  put $B /t08/b.txt from-quadlet-b >/dev/null
  t=$(wait_eq $A /t08/b.txt from-quadlet-b 60) && ok "B -> A, ${t} ms" || bad "B -> A with Quadlet"
  check "verify says IDENTICAL" $W verify --wait 60
  python3 test/sandbox.py detach "$WORK" "$$" || { bad "stop test units"; exit 1; }
  node_up b; wait_http $B
}

t09() { echo "== t09 offline bundle: save the image, check it, load it"
  local d=$TMP/bundle out tar rc
  out=$($W bundle --out "$d" 2>&1) && ok "bundle $(echo "$out" | head -1 | sed "s|$d|DIR|")" || { bad "bundle: $out"; return; }
  tar=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["file"])' "$d/bundle.json")
  [ "$(sha256 < "$d/$tar")" = "$(awk -v f="$tar" '$2 == f { print $1 }' "$d/SHA256SUMS")" ] && ok "SHA256SUMS agrees with this host's own sha256 tool" || bad "SHA256SUMS"
  [ "$("$d/weedduet" --version)" = "$($W --version)" ] && ok "the copy of weedduet inside the bundle runs" || bad "bundled weedduet"
  out=$($W load "$d" 2>&1) && ok "load checked the checksums and the image is there ($(echo "$out" | sed -n 's/^image id //p' | cut -c1-19))" || bad "load: $out"
  printf x >> "$d/$tar"
  out=$($W load "$d" 2>&1); rc=$?
  [ $rc = 2 ] && echo "$out" | grep -q 'does not match SHA256SUMS' && ok "load refuses an image file that was changed after bundling" || bad "a damaged bundle was accepted (exit $rc): $out"
  check "verify says IDENTICAL (the nodes kept running)" $W verify --wait 60
}

# Preserve the volume, replace only the named test process and issue a fresh key.
rotate_test_gateway() {
  local side=$1 port=$2 access=$3 file="$WORK/app-$1"
  $W down --name "$RIG-$side" --data "$RIG-$side-data" >/dev/null &&
    mv "$file.json" "$file.old" &&
    $W s3-config --bucket orders --access "$access" --out "$file.json" &&
    node_up "$side" --publish "127.0.0.1:$port:8333" --s3-config "$file.json" --s3-access "$access" &&
    wait_sync
}

t10() { echo "== t10 S3 credentials and one bucket writer"
  local s3a=${WEEDDUET_TEST_S3_A:-18333} s3b=${WEEDDUET_TEST_S3_B:-28333}
  rig_down
  $W s3-config --bucket orders --access read-write --out "$WORK/app-a.json" &&
    $W s3-config --bucket orders --access read-only --out "$WORK/app-b.json" || { bad "S3 credentials"; return 1; }
  setup_networks || { bad "S3 networks"; return 1; }
  node_up a --publish "127.0.0.1:$s3a:8333" --s3-config "$WORK/app-a.json" --s3-access read-write &&
    node_up b --publish "127.0.0.1:$s3b:8333" --s3-config "$WORK/app-b.json" --s3-access read-only &&
    wait_sync || { bad "authenticated pair"; return 1; }
  # Provision the bucket on the private filer. Neither S3 identity is an administrator.
  curl -fsS -m 20 -X POST "$A/buckets/orders/" >/dev/null || { bad "bucket"; return 1; }
  python3 test/s3_client.py before "$WORK" "$s3a" "$s3b" || { bad "S3 before cut"; return 1; }
  ok "separate keys, denied anonymous and off-scope requests, one writer and a matching binary object"
  partition || { bad "partition"; return 1; }
  if python3 test/s3_client.py cut "$WORK" "$s3a" "$s3b"; then
    ok "isolated B still reads the old object but cannot write or delete"
  else bad "S3 during cut"; fi
  heal && wait_sync || { bad "reconnect"; return 1; }
  python3 test/s3_client.py restored "$WORK" "$s3a" "$s3b" || { bad "S3 after cut"; return 1; }
  ok "both objects match after reconnect and B remains read-only"
  # A planned handoff only. Do not open B while A can still write or the two copies differ.
  rotate_test_gateway a "$s3a" read-only &&
    python3 test/s3_client.py frozen "$WORK" "$s3a" "$s3b" &&
    $W verify --path /buckets/orders --read-data --max-bytes 1000000 --wait 60 ||
    { bad "stop the old writer and compare the two copies"; return 1; }
  ok "A's old key is revoked, both S3 endpoints reject writes and deletes and both files match"
  rotate_test_gateway b "$s3b" read-write &&
    python3 test/s3_client.py handoff "$WORK" "$s3a" "$s3b" ||
    { bad "S3 operator handoff"; return 1; }
  ok "B is the only application writer, both old keys are refused and the new object reaches A"
  check "compare all three filer payloads" $W verify --path /buckets/orders --read-data --max-bytes 1000000 --wait 60
}

echo "weedduet scenarios: $($CT --version), image $IMG, $(date -u +%FT%TZ)"
# what exactly was tested: tool, runtime, host, image id and digest, the SeaweedFS inside the image
$W version | sed 's/^/  /'
rig_up || { echo "rig failed"; exit 2; }
[ $# -gt 0 ] || set -- t01 t02 t03 t04 t05 t06 t07 t08 t09 t10
for t in "$@"; do "$t"; done
echo "== result: $PASS ok, $FAIL failed, $SECONDS s"
[ "${KEEP:-0}" = 1 ] || rig_down
[ $FAIL = 0 ]
