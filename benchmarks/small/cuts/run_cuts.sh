#!/usr/bin/env bash
# Usage (from benchmarks/small): bash cuts/run_cuts.sh
set -u
cd "$(dirname "$0")"
export CUTS_DIR="$(pwd)"
export CALIB_DIR="$(cd ../calibration && pwd)"
export CUT_LIMIT="${CUT_LIMIT:-300}"
export CALIB_JOBS="${CALIB_JOBS:-8}"
command -v jg >/dev/null || source ../calibration/cadencerc
command -v jg >/dev/null || { echo "jg not found"; exit 2; }
python3 make_cut_scripts.py
for script in scripts/*/*.tcl; do
  case_name=$(basename "$(dirname "$script")"); name=$(basename "$script" .tcl)
  run="results/$case_name/$name"
  rm -rf "$run"; mkdir -p "$run"
  echo "$(date +%H:%M:%S)  $case_name/$name"
  start=$(date +%s)
  ( cd "$run" && jg -fpv -batch -no_wait -proj jgproject -tcl "../../../$script" > jg.log 2>&1 )
  echo "$(( $(date +%s) - start ))" > "$run/wall_seconds"
  if grep -q '"event":"result"' "$run/events.jsonl" 2>/dev/null; then
    grep -h '"event":"result"' "$run/events.jsonl" | python3 -c 'import sys,json
for l in sys.stdin:
    e=json.loads(l); print("            ", e["label"], e.get("status"), "time", e.get("time"))'
  else
    echo "             no result recorded: see $run/jg.log"; grep -m3 -i "error" "$run/jg.log" | sed "s/^/             /"
  fi
  rm -rf "$run/jgproject"
done
tar czf results.tar.gz results
echo "Send back: $(pwd)/results.tar.gz"
