#!/usr/bin/env bash
# Usage (from benchmarks/small): bash conj/run_conj.sh
set -u
cd "$(dirname "$0")"
export CONJ_DIR="$(pwd)"
export CALIB_DIR="$(cd ../calibration && pwd)"
command -v jg >/dev/null || source ../calibration/cadencerc
command -v jg >/dev/null || { echo "jg not found"; exit 2; }
for script in scripts/*.tcl; do
  name=$(basename "$script" .tcl); run="results/$name"
  rm -rf "$run"; mkdir -p "$run"
  echo "$(date +%H:%M:%S)  $name"
  ( cd "$run" && jg -fpv -batch -no_wait -proj jgproject -tcl "../../$script" > jg.log 2>&1 )
  grep -h '"event":"result"' "$run/events.jsonl" 2>/dev/null | python3 -c 'import sys,json
for l in sys.stdin:
    e=json.loads(l); print("            ", e["label"], e.get("status"), "time", e.get("time"))' || true
  grep -q '"event":"result"' "$run/events.jsonl" 2>/dev/null || echo "             no result: see $run/jg.log"
  rm -rf "$run/jgproject"
done
