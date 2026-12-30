#!/bin/bash
# Reproduce a gap in SeaweedFS 3.85. Only a fresh synthetic pair is used.
set -euo pipefail
cd "$(dirname "$0")/.."
copy=0
if [[ $# == 1 && $1 == --copy-fixture ]]; then
  copy=1
elif [[ $# != 0 ]]; then
  echo "Usage: test/partial-transfer.sh [--copy-fixture]" >&2
  exit 2
fi
# No alternate destinations, sync flags, external state or role changes.
[[ -z ${WEEDDUET_SYNC_EXTRA:-} && ${WEEDDUET_TEST_PEERS-address} == address ]] || { echo "Use the stock sync settings" >&2; exit 2; }
left=${WEEDDUET_TEST_PORT_A:-18888}
right=${WEEDDUET_TEST_PORT_B:-28888}
for port in "$left" "$right"; do
  [[ $port =~ ^[1-9][0-9]{0,4}$ ]] && (( port <= 65535 )) || { echo "Invalid loopback port" >&2; exit 2; }
done
[[ $left != "$right" ]] || { echo "Use two different ports" >&2; exit 2; }
. test/lib.sh
stop_pair() {
  # Give the filers a graceful shutdown interval before sandbox cleanup.
  if [[ ${KEEP:-0} != 1 ]]; then
    stop_server a
    stop_server b
  fi
}
tmp="$WORK/transfer"
mkdir "$tmp"
digest=$(python3 test/file_receipts.py t02)
rig_up || { echo "Cannot start the test pair" >&2; exit 1; }
for i in $(seq 50); do
  test "$(put "$A" "/t02/a-$i.txt" "a$i")" = 201
  if (( i <= 22 )); then test "$(put "$B" "/t02/b-$i.txt" "b$i")" = 201; fi
done
$W verify --path /t02 --min-files 72 --read-data --summary --wait 60

# Only A's pull worker changes. The address retains B's real gRPC metadata port
# with an unused HTTP port for reads. No host routes or firewall changes.
fault="$RIG-gap-sync"
"$CT" stop -t 20 "$RIG-a-sync" >/dev/null
"$CT" run -d --name "$fault" --network "container:$RIG-a" --entrypoint weed "$IMG" \
  filer.sync -a "$IP_B:1.18888" -b localhost:8888 -isActivePassive -a.filerProxy -b.filerProxy >/dev/null
for i in $(seq 23 50); do
  test "$(put "$B" "/t02/b-$i.txt" "b$i")" = 201
done
# Wait for each distinct path, then for two more reported cursor advances.
# Never print raw server logs. A timeout or an incomplete trace is inconclusive.
first=-1
ready=0
for _ in $(seq 75); do
  "$CT" logs "$fault" >"$tmp/log" 2>&1
  paths=$(python3 test/partial_transfer.py warnings <"$tmp/log")
  if [[ $paths == 28 ]]; then
    count=$(grep -c 'progressed to' "$tmp/log" || true)
    if (( first < 0 )); then first=$count; fi
    if (( count >= first + 2 )); then ready=1; break; fi
  fi
  sleep 1
done
if [[ $ready != 1 ]]; then
  echo "Inconclusive transfer drill ($paths of 28 warnings). Check the 3.85 image." >&2
  exit 1
fi
echo "28 distinct payloads could not be copied while metadata still arrived."
ct_rm 10 "$fault" >/dev/null
"$CT" start "$RIG-a-sync" >/dev/null
wait_sync || exit 1
for _ in $(seq 30); do
  if $W check --max-age-seconds 10 >/dev/null; then break; fi
  sleep 1
done
echo "Heartbeat check after restoring the normal worker"
$W check --max-age-seconds 10

# The test client has stopped. Freeze both pull workers as well.
"$CT" stop -t 20 "$RIG-a-sync" "$RIG-b-sync" >/dev/null
for side in a b; do
  test "$("$CT" inspect -f '{{.State.Running}}' "$RIG-$side-sync")" = false
done
scope=(--path /t02 --max-bytes 564 --expect-sha256 "$digest")
inspect_gap() {
  local cmp_rc=0 plan_rc=0
  $W verify "${scope[@]}" --min-files 100 --read-data --json >"$tmp/report" || cmp_rc=$?
  $W restore-missing "${scope[@]}" --max-paths 28 >"$tmp/plan" || plan_rc=$?
  test "$cmp_rc" = 1 && test "$plan_rc" = 1 || { echo "Expected a gap and a preview" >&2; exit 1; }
  python3 test/partial_transfer.py review "$tmp/report" "$tmp/plan"
}
inspect_gap
echo "A has 72 files. B has 100. Checked every missing path against the fixture."
cat "$tmp/plan"
if [[ $copy == 0 ]]; then
  stop_pair
  echo "Preview complete. No repair requested."
  exit 0
fi

# Only this fixed set of 28 synthetic files is eligible. Even a limit of
# 27 must leave every path untouched. Recheck before allowing the copy.
rc=0
$W restore-missing "${scope[@]}" --max-paths 27 --apply >"$tmp/refusal" 2>&1 || rc=$?
test "$rc" = 1
grep -F 'missing files exceed --max-paths. 0 copies confirmed.' "$tmp/refusal"
inspect_gap
$W restore-missing "${scope[@]}" --max-paths 28 --apply | tee "$tmp/copied"
grep -Fxq "28 copies confirmed. Both trees match the reviewed digest $digest." "$tmp/copied"
$W restore-missing "${scope[@]}" --max-paths 0 --apply
"$CT" start "$RIG-a-sync" "$RIG-b-sync" >/dev/null
wait_sync || exit 1
$W verify "${scope[@]}" --min-files 100 --read-data --summary
echo "Both sites match 100 client receipts after sync resumed."
if [[ ${KEEP:-0} != 1 ]]; then
  "$CT" stop -t 20 "$RIG-a-sync" "$RIG-b-sync" >/dev/null
  stop_pair
fi
