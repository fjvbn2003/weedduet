#!/bin/bash
# Failure scenarios for weedduet. Every number printed here was measured by this run.
# Usage: test/scenarios.sh [t01 t02 ...]   (default: all, t01 to t13)
set -u
cd "$(dirname "$0")/.." || exit 2
# Check the whole selection before creating a sandbox or contacting the runtime.
scenarios=(t01 t02 t03 t04 t05 t06 t07 t08 t09 t11 t12 t13 t10)
[ "$#" -gt 0 ] || set -- "${scenarios[@]}"
for requested in "$@"; do
  found=0
  for available in "${scenarios[@]}"; do
    if [ "$requested" = "$available" ]; then found=1; break; fi
  done
  [ "$found" = 1 ] || { echo "unknown scenario: $requested" >&2; exit 2; }
done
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
  [ "$probe_rc" = 0 ] && grep -Fxq 'duet_healthy{tool="weedduet"} 1' <<< "$report" && ok "healthy Prometheus sample" || bad "check --prometheus: $report"
  $W check --a "$A" --b "$A" >/dev/null 2>&1; [ $? = 1 ] && ok "rejects the same filer twice" || bad "duplicate endpoints"
  check "verify says IDENTICAL" $W verify --wait 30
  check "read both copies of the moved and multi-chunk files" $W verify --path /t01 --read-data --max-bytes 50000000
  $W verify --path /t01 --b "http://localhost:$PA" --json >/dev/null 2>&1; probe_rc=$?
  [ "$probe_rc" = 2 ] && ok "a loopback alias is the same socket" || bad "alias accepted (rc=$probe_rc)"
  $W check --b "http://localhost:$PA" --json >/dev/null 2>&1; probe_rc=$?
  [ "$probe_rc" = 1 ] && ok "read-only check detects the alias" || bad "check alias (rc=$probe_rc)"
  local saved
  [ "$(put "$A" /orders/receipt first)" = 201 ] && wait_eq "$B" /orders/receipt first >/dev/null ||
    { bad "create the order"; return; }
  report=$($W verify --read-data --path /orders --min-files 1 --json --summary) ||
    { bad "issue tree digest"; return; }
  saved=$(echo "$report" | python3 -c '
import json, re, sys
s = sys.stdin.read()
r = json.loads(s)
if ("/orders" in s or r["files_a"] != 1 or r["files_b"] != 1 or any(r["counts"].values())
        or not re.fullmatch("[a-f0-9]{64}", r["tree_sha256"])):
    sys.exit(1)
print(r["tree_sha256"])') || { bad "summary and tree digest"; return; }
  check "a reviewed digest matches the same directory" $W verify --read-data --path /orders/ --expect-sha256 "$saved"
  put "$A" /orders/receipt other >/dev/null
  wait_eq "$B" /orders/receipt other >/dev/null || { bad "replicate a same-size change"; return; }
  check "both copies now agree with each other" $W verify --read-data --path /orders
  report=$($W verify --read-data --path /orders --json --expect-sha256 "$saved"); probe_rc=$?
  if [ "$probe_rc" = 1 ] && echo "$report" | python3 -c '
import json, sys
sys.exit(json.load(sys.stdin) != {"error": "tree_mismatch"})'; then
    ok "a matching overwrite of both copies fails against the saved digest"
  else bad "saved digest mismatch (rc=$probe_rc): $report"; fi
  $W verify --path /orders --min-files 2 >/dev/null 2>&1; probe_rc=$?
  [ "$probe_rc" = 2 ] && ok "a matching subset below minimum is incomplete" || bad "minimum (rc=$probe_rc)"
}

# Require the expected bytes from the client fixture, not just two equal trees.
# A failure in one directory must not be reported as a later scenario's failure.
verify_fixture() {
  local name=$1 count=$2 seconds=$3 digest output start
  digest=$(python3 test/file_receipts.py "$name") || return 1
  start=$(ms)
  local format=--summary
  # Keep the paths from the failing read. A second read can already differ.
  [[ $name != t02 ]] || format=--json
  if output=$($W verify --path "/$name" --min-files "$count" --read-data "$format" \
      --wait "$seconds" --expect-sha256 "$digest" 2>&1); then
    ok "$name both copies match $count independent client receipts ($(( $(ms) - start )) ms including full reads)"
  else
    if [[ $name == t02 ]]; then
      bad "t02 did not match the client record"
      local report="$WORK/t02.json"
      if ! printf '%s\n' "$output" >"$report"; then
        echo "  Cannot save the failed comparison"
        return 1
      fi
      python3 test/partial_transfer.py summary "$report"
      # Raw server logs can contain object names. Only count the known test paths.
      local side warnings
      for side in a b; do
        if warnings=$(set -o pipefail; "$CT" logs --tail 1500 "$RIG-$side-sync" 2>&1 |
            python3 test/partial_transfer.py diagnose "$side" "$report"); then
          echo "  $side-sync distinct t02 paths with recent chunk warnings = $warnings"
        else
          echo "  $side-sync warning count unavailable"
        fi
      done
      echo "  Keep the failure. See test/results/partial-transfer.md for a separate drill."
      return 1
    fi
    bad "$name did not match the client record: $output"
    $W verify --path "/$name" --limit 10 || return 1
    return 1
  fi
}

t02() { echo "== t02 partition, different files on each side"
  partition || return 1
  local i
  for i in $(seq 50); do
    [ "$(put "$A" /t02/a-"$i".txt "a$i")" = 201 ] && [ "$(put "$B" /t02/b-"$i".txt "b$i")" = 201 ] ||
      { bad "paired write $i failed"; heal; return 1; }
  done
  [ "$(get $A /t02/a-50.txt)" = a50 ] && [ "$(get $B /t02/b-50.txt)" = b50 ] && ok "both sides accepted 50 writes while cut off" || bad "writes during partition"
  $W status --timeout 3 >/dev/null 2>&1; [ $? = 1 ] && ok "status says DEGRADED during the partition" || bad "status during partition"
  local rc=0
  $W verify --path /t02 --read-data --json >"$TMP/cut.json" || rc=$?
  if [ "$rc" = 1 ] && python3 test/partial_transfer.py split "$TMP/cut.json"; then
    ok "verify found the original 50 paths on each side while disconnected"
  else
    bad "the partition did not leave the expected halves"
  fi
  heal || return 1
  verify_fixture t02 100 120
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
  partition || return 1
  put $A $p/f1.txt A-early >/dev/null
  put $A $p/f4.txt A-updated >/dev/null
  del $A $p/f3.txt >/dev/null; del $A $p/f5.txt >/dev/null
  put $A $p/x "A-file" >/dev/null
  for i in 1 2 3 4 5 6; do   # same second on both sides
    put_meta $A $p/tie.txt A-tie A-tie >/dev/null & put_meta $B $p/tie.txt B-tie B-tie >/dev/null; wait
    ma=$(mtime $A $p/tie.txt); mb=$(mtime $B $p/tie.txt); [ "$ma" = "$mb" ] && break; sleep 0.3
  done
  sleep 2
  put $B $p/f1.txt B-late >/dev/null
  put $B $p/f3.txt B-updated >/dev/null
  del $B $p/f4.txt >/dev/null; del $B $p/f5.txt >/dev/null
  put $B $p/x/y.txt "B-inside-dir" >/dev/null
  heal && wait_sync || return 1
  sleep 8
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
  # The copy must not come back from filer.sync as a poorer version of the file that won.
  check "the repaired file keeps its mode, TTL and headers on both sides" wait_meta $p/tie.txt "$(get $A $p/tie.txt)"
  echo "  after repair: f3 $(show $p/f3.txt) | f4 $(show $p/f4.txt) | tie $(show $p/tie.txt)"
  curl -s -o /dev/null -X DELETE "$A$p/x?recursive=true"; curl -s -o /dev/null -X DELETE "$B$p/x?recursive=true"
  if [ "$(get "$A" "$p/f3.txt")" = B-updated ] && [ "$(get "$A" "$p/f4.txt")" = A-updated ] &&
      $W verify --path "$p" --read-data --max-bytes 4096 --wait 30; then
    ok "both recovered files retain the expected bytes and the two trees pass a full read"
  else bad "recovered file bytes failed verification"; fi
}

t04() { echo "== t04 node B down, A keeps working, B comes back"
  node_stop b || { bad "clean stop of B"; return 1; }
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
  "$CT" start "$RIG-b" >/dev/null && "$CT" start "$RIG-b-sync" >/dev/null && wait_http "$B" || return 1
  verify_fixture t04 180 180
}

t05() { echo "== t05 the sync process dies in the middle of a burst"
  local i
  ( for i in $(seq 300); do put $A /t05/f-$i.txt "v$i" >/dev/null; done ) &
  sleep 1; $CT kill ${RIG}-b-sync >/dev/null; sleep 3; $CT start ${RIG}-b-sync >/dev/null; wait
  verify_fixture t05 300 120
}

t06() { echo "== t06 node B loses its disk and starts empty"
  # Do not destroy the only copy of a path left on the synthetic site B.
  local n anon before
  before=$($W verify --read-data --summary --json --wait 30) ||
    { bad "refusing disk-loss simulation before both sites match: $before"; return 1; }
  n=$(echo "$before" | python3 -c 'import json,sys; print(json.load(sys.stdin)["files_a"])') || return 1
  local saved
  saved=$(echo "$before" | python3 -c 'import json,sys;print(json.load(sys.stdin)["tree_sha256"])') || return 1
  # the real `weedduet down`: both containers go, the sync container's anonymous volume goes, the data stays
  anon=$($CT inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' ${RIG}-b-sync)
  $W down --name "$RIG-b" --data "$RIG-b-data" >/dev/null ||
    { bad "refusing disk-loss simulation after a failed stop"; return 1; }
  if ! $CT container inspect ${RIG}-b >/dev/null 2>&1 && ! $CT container inspect ${RIG}-b-sync >/dev/null 2>&1 \
     && [ -n "$anon" ] && ! $CT volume inspect "$anon" >/dev/null 2>&1 && $CT volume inspect ${RIG}-b-data >/dev/null 2>&1
  then ok "down removed both containers and the sync container's anonymous volume, and kept the data volume"
  else
    bad "refusing disk-loss simulation without confirmed removal and a retained data volume"
    return 1
  fi
  "$CT" volume rm "$RIG-b-data" >/dev/null || { bad "remove the test volume"; return 1; }
  node_up b || return 1
  local t0; t0=$(ms); wait_http "$B" || return 1
  if $W verify --wait 300 --min-files "$n" --read-data --expect-sha256 "$saved" >/dev/null 2>&1; then ok "empty B refilled with $n files and is identical $(( $(ms) - t0 )) ms after it started"; else bad "refill: $($W verify | tail -1)"; fi
  put $B /t06/after.txt from-new-b >/dev/null
  local t; t=$(wait_eq $A /t06/after.txt from-new-b 60) && ok "a write on the rebuilt B reaches A, ${t} ms" || bad "rebuilt B -> A"
}

t07() { echo "== t07 2000 small files"
  local t0; t0=$(ms)
  seq 2000 | xargs -P 8 -I{} sh -c "printf 'n{}' | curl -s -o /dev/null -F 'file=@-;filename=x' $A/t07/f-{}.txt"
  local t1; t1=$(ms)
  echo "  2000 files submitted in $(( t1 - t0 )) ms"
  verify_fixture t07 2000 300
}

t08() { echo "== t08 node B run by systemd (Podman Quadlet)"
  [ "$CT" = podman ] || { skip_scenario "Quadlet is a Podman feature"; return 0; }
  # the generated units are started by systemd on this host; on macOS podman runs inside a VM and there is no systemd
  [ "$(uname -s)" = Linux ] && command -v systemctl >/dev/null 2>&1 || { skip_scenario "needs systemd on this host ($(uname -s) here)"; return 0; }
  systemctl --user show-environment >/dev/null 2>&1 ||
    { skip_scenario "no systemd user session"; return 0; }
  local t
  $W down --name "$RIG-b" --data "$RIG-b-data" >/dev/null ||
    { bad "stop B before switching to Quadlet"; return 1; }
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
  [ $rc = 2 ] && grep -q 'does not match SHA256SUMS' <<< "$out" && ok "load refuses an image file that was changed after bundling" || bad "a damaged bundle was accepted (exit $rc): $out"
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

# A deterministic gap with exactly 27 files missing. This models an
# observed outcome. It does not assume any particular cause in filer.sync.
t11() { echo "== t11 restore a measured gap using an independent client record"
  local i h rc out
  h=$(python3 test/file_receipts.py t11) || return 1
  partition || return 1
  for i in $(seq 50); do
    [ "$(put "$A" /t11/a-"$i".txt "a$i")" = 201 ] &&
      [ "$(put "$B" /t11/a-"$i".txt "a$i")" = 201 ] &&
      [ "$(put "$B" /t11/b-"$i".txt "b$i")" = 201 ] ||
      { bad "seed fixture $i"; heal; return 1; }
    if [ "$i" -le 23 ]; then
      [ "$(put "$A" /t11/b-"$i".txt "b$i")" = 201 ] ||
        { bad "seed first 23"; heal; return 1; }
    fi
  done
  [ "$(put_meta "$B" /t11/b-50.txt b50 team-b)" = 201 ] || { bad "seed the file with metadata"; heal; return 1; }
  # Stop all external writes. No client traffic or role changes during recovery.
  out=$($W restore-missing --path /t11 --expect-sha256 "$h" --max-paths 27); rc=$?
  if [ "$rc" = 1 ] && [[ "$out" = "27 missing files,"* ]]; then
    ok "preview identified all 27 missing files"
  else bad "preview returned $rc, $out"; fi
  out=$($W restore-missing --path /t11 --expect-sha256 "$(python3 test/file_receipts.py t02)" --apply 2>&1); rc=$?
  if [ "$rc" = 1 ] && [[ "$out" = *"reviewed digest"* ]]; then
    ok "the same names and bytes approved for a different directory cannot authorize a copy"
  else bad "wrong scope returned $rc, $out"; fi
  out=$($W restore-missing --path /t11 --expect-sha256 "$h" --max-paths 26 --apply 2>&1); rc=$?
  if [ "$rc" = 1 ] && [[ "$out" = *"exceed --max-paths"* ]]; then
    ok "limit 26 blocked all 27 copies"
  else bad "path cap returned $rc, $out"; fi
  out=$($W verify --path /t11 --summary --read-data); rc=$?
  if [ "$rc" = 1 ] && [[ "$out" = *"files_a=73 files_b=100"* && "$out" = *"only_a=0 only_b=27"* ]]; then
    ok "A still had 73 files and B had 100 after the refusals"
  else bad "gap changed before approval: $out"; fi
  out=$($W restore-missing --path /t11 --expect-sha256 "$h" --max-paths 27 --apply); rc=$?
  if [ "$rc" = 0 ] && [[ "$out" = *"27 copies confirmed."* ]]; then
    ok "operator approved the digest and 27 files were restored"
  else bad "apply returned $rc, $out"; fi
  curl -s -o /dev/null -X POST "$B/t11-dirs/private/?mode=0700"
  $W repair --path /t11-dirs --force --wait 0 --settle 0 | sed 's/^/     /'
  [ "$(meta "$A" /t11-dirs/private)" = "$(meta "$B" /t11-dirs/private)" ] && [ "$(code "$A" /t11-dirs/private/)" = 200 ] &&
    ok "repair created an empty directory with its mode" || bad "empty directory: A $(meta "$A" /t11-dirs/private), B $(meta "$B" /t11-dirs/private)"
  heal && wait_sync || { bad "replication after the restore"; return 1; }
  check "two full reads after reconnect match 100 client receipts" \
    $W verify --path /t11 --summary --read-data --min-files 100 --expect-sha256 "$h" --wait 45
  check "a restored file keeps its mode, TTL and headers on both sides" wait_meta /t11/b-50.txt team-b
  out=$($W restore-missing --path /t11 --expect-sha256 "$h" --max-paths 0 --apply); rc=$?
  if [ "$rc" = 0 ] && [[ "$out" = "Both trees match"* ]]; then
    ok "a second apply copied nothing"
  else bad "second apply returned $rc, $out"; fi
}

# The sync container shares the server container's network namespace. When only
# the server process dies, the restarted server gets a new one.
t12() { echo "== t12 node B's server process dies and the runtime restarts it"
  [ "$CT" = docker ] || { skip_scenario "measured with Docker only. Quadlet units restart the sync through PartOf="; return 0; }
  local before now t
  before=$($CT inspect -f '{{.State.StartedAt}}' "$RIG-b")
  $CT exec "$RIG-b" kill -TERM 1 || { bad "signal the server process"; return 1; }
  for _ in $(seq 60); do
    now=$($CT inspect -f '{{.State.StartedAt}}' "$RIG-b")
    [ "$now" = "$before" ] || break
    sleep 1
  done
  [ "$now" != "$before" ] && wait_http $B || { bad "the runtime did not restart the server"; return 1; }
  ok "the runtime restarted the server container"
  put $A /t12/after-restart.txt from-a >/dev/null
  t=$(wait_eq $B /t12/after-restart.txt from-a 120) && ok "A -> B resumed without an operator, ${t} ms after the write" ||
    { bad "A -> B stayed stopped after the server restart"; return 1; }
  wait_sync || { bad "replication after the restart"; return 1; }
  check "check reports HEALTHY" $W check
  check "verify says IDENTICAL" $W verify --wait 60
}

# sources URL: the node names of the heartbeat files on this filer
sources() { curl -s -m 20 -H 'Accept: application/json' "$1/.weedduet/tick/?limit=100" | python3 -c '
import json, sys
print(*sorted(e["FullPath"].rsplit("/tick-", 1)[-1] for e in json.load(sys.stdin)["Entries"] or [] if "/tick-" in e["FullPath"]))'; }
# refused TEXT COMMAND...: exit 1, this text in the output, and the same heartbeat files as before
refused() {
  local text=$1 before out rc; shift
  before="$(sources $A) / $(sources $B)"
  out=$("$@" 2>&1); rc=$?
  if [ $rc = 1 ] && [[ "$out" = *"$text"* ]] && [ "$before" = "$(sources $A) / $(sources $B)" ]; then return 0; fi
  bad "$* exit $rc, sources before $before, after $(sources $A) / $(sources $B)"; printf '%s\n' "$out" | sed 's/^/  | /'; return 1
}
# A name can be removed 60 s after its last heartbeat. Then `forget-node` without --yes only asks for --yes.
wait_forgettable() {
  local out rc expected
  expected="Nothing changed. Run again with --yes to remove the heartbeat file of $1 on both filers."
  for _ in $(seq 40); do
    # Both a live heartbeat and a removal preview exit 1. Read the complete reply.
    rc=0
    out=$($W forget-node "$1" 2>&1) || rc=$?
    if [ "$rc" != 1 ]; then
      bad "unexpected forget-node $1 exit $rc"; return 1
    fi
    if [[ ${out##*$'\n'} == "$expected" ]]; then return 0; fi
    sleep 3
  done
  bad "forget-node never offered to remove $1"; printf '%s\n' "$out"; return 1
}

t13() { echo "== t13 node B is replaced under a new --node-id, then gets its old name back"
  local out rc
  [ "$(sources $A)" = "a b" ] || { bad "sources before: $(sources $A)"; return 1; }
  $W down --name "$RIG-b" >/dev/null && $CT volume rm "$RIG-b-data" >/dev/null || { bad "remove node B"; return 1; }
  node_up b --node-id b2 && wait_http $B && wait_sync || { bad "start the new node B"; return 1; }
  wait_forgettable b || return 1
  out=$($W check); rc=$?
  [ $rc = 1 ] && [[ "$out" = *"3 heartbeat sources: a, b (old, "*" s), b2."* ]] && ok "check names the old source: $(sed -n 2p <<< "$out")" ||
    bad "check (exit $rc): $out"
  [[ "$($W status)" = *"3 heartbeat sources: a, b (old, "*"HEALTHY" ]] && ok "status names it too" || bad "status: $($W status)"
  refused "wrote a heartbeat" $W forget-node b2 --yes && ok "a live node is not removed"
  partition || return 1; sleep 65
  refused "reached both filers" $W forget-node b --yes --wait 12 &&
    refused "wrote a heartbeat" $W forget-node a --yes && refused "wrote a heartbeat" $W forget-node b2 --yes &&
    ok "with the link cut for 65 s, no name is removed: a, b and b2 are refused"
  heal && wait_sync || { bad "reconnect"; return 1; }
  out=$($W forget-node b --yes 2>&1); rc=$?
  [ $rc = 0 ] && ok "$(tail -1 <<< "$out")" || { bad "forget-node (exit $rc): $out"; return 1; }
  sleep 12
  check "check reports HEALTHY 12 s later" $W check
  $W down --name "$RIG-b" >/dev/null
  # shellcheck disable=SC2046
  out=$($W up $(node_opts b) 2>&1) && wait_http $B && wait_sync || { bad "rename node B: $out"; return 1; }
  [[ "$out" = *"writes its heartbeat as b, and its data already has heartbeats of a, b2"* ]] && ok "up tells that the name of this node changed" || bad "up: $out"
  wait_forgettable b2 || return 1
  out=$($W forget-node b2 --yes 2>&1); rc=$?
  [ $rc = 0 ] && [ "$(sources $A) / $(sources $B)" = "a b / a b" ] && ok "the second old name is removed on both filers" || bad "forget-node (exit $rc): $out"
  check "check reports HEALTHY" $W check
  check "verify says IDENTICAL" $W verify --wait 60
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
  curl -fsS -m 5 -o /dev/null "$B/buckets/orders/one" ||
    { bad "lost the client route to B's Filer during the cut"; return 1; }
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

echo "weedduet scenarios: $($CT --version), image $IMG, peers ${PEERS:-unknown}, $(date -u +%FT%TZ)"
# what exactly was tested: tool, runtime, host, image id and digest, the SeaweedFS inside the image
$W version | sed 's/^/  /'
rig_up || { echo "rig failed"; exit 2; }
for t in "$@"; do run_scenario "$t"; done
echo "== result: $PASS ok, $FAIL failed, $SECONDS s"
[ "${KEEP:-0}" = 1 ] || rig_down
[ "$FAIL" = 0 ] || exit 1
[ "$PASS" -gt 0 ] || { echo "no checks ran (all selected scenarios skipped)" >&2; exit 77; }
