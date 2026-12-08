#!/usr/bin/env bash
# Usage: see calibration/README.md
set -u
cd "$(dirname "$0")"
export CALIB_DIR="$(pwd)"
export CALIB_LIMIT="${CALIB_LIMIT:-300}"
export CALIB_JOBS="${CALIB_JOBS:-8}"
command -v jg >/dev/null || source ./cadencerc
command -v jg >/dev/null || { echo "jg not found: check the path in calibration/cadencerc"; exit 2; }

python3 make_scripts.py
benches="${*:-credit_fifo sync_fifo rr_arbiter ibex_prefetch credit_fifo_order sync_fifo_data}"
for bench in $benches; do
  for script in scripts/$bench/*.tcl; do
    name=$(basename "$script" .tcl)
    run="results/$bench/$name"
    rm -rf "$run"; mkdir -p "$run"
    echo "$(date +%H:%M:%S)  $bench/$name"
    start=$(date +%s)
    ( cd "$run" && jg -fpv -batch -no_wait -proj jgproject -tcl "../../../$script" > jg.log 2>&1 )
    echo "$(( $(date +%s) - start ))" > "$run/wall_seconds"
    if grep -q '"event":"result"' "$run/events.jsonl" 2>/dev/null; then
      grep -h '"event":"result"' "$run/events.jsonl" | python3 -c 'import sys,json
for l in sys.stdin:
    e=json.loads(l); print("            ", e["label"], e.get("status"), "engine time", e.get("time"))'
    else
      echo "             no result recorded: see $run/jg.log"
    fi
    rm -rf "$run/jgproject"
  done
done
python3 summarize.py > results/summary.txt
cat results/summary.txt
tar czf results.tar.gz results
echo "Send back: $(pwd)/results.tar.gz"
