#!/usr/bin/env bash
# Two service nodes. The native control has one master and one filer on A.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 2
if [[ $# = 0 ]]; then
  bash test/compare-volumes.sh cluster && bash test/compare-volumes.sh duet
  exit $?
fi
[[ $# = 1 && ( $1 = cluster || $1 = duet ) ]] || exit 2
export WEEDDUET_IMAGE=docker.io/chrislusf/seaweedfs@sha256:49312939c00c01e5ee6afbd7d728b18027821d3764c35a797a72acd4fdf3296a
export WEEDDUET_SYNC_EXTRA=
. test/lib.sh

start_native() {
  local node=$1 addr=$2 link
  shift 2
  if [[ $CT = docker ]]; then link="name=$RIG-link,ip=$addr"; else link="$RIG-link:ip=$addr"; fi
  "$CT" run -d --name "$RIG-$node" --network "$RIG-lan-$node" --network "$link" \
    -p 127.0.0.1::8080 -v "$RIG-$node-data:/data" "$@" \
    -dir=/data -ip="$addr" -ip.bind=0.0.0.0 >/dev/null
}
if [[ $1 = cluster ]]; then
  setup_networks || exit 1
  start_native a "$IP_A" -p 127.0.0.1::9333 -p 127.0.0.1::8888 "$IMG" server \
    -volume.max=30 -master.volumeSizeLimitMB=64 -master.defaultReplication=001 \
    -filer -filer.defaultReplicaPlacement=001 || exit 1
  start_native b "$IP_B" "$IMG" volume -port=8080 -max=30 -mserver="$IP_A:9333" || exit 1
else
  rig_up || exit 1
fi
$W version || exit 1
python3 test/compare_volumes.py "$WORK" "$1" "$IP_A" "$IP_B" || exit 1
echo "$1 comparison passed"
