#!/bin/bash
# zero Jasper, zero model: stage + preflight every BH-only root (draws 24-26, a8_gb.py), hosts rotate over eda-2..4
cd "$(dirname "$0")"
export PATH="$PWD/../bin:$PATH"
hosts=(eda-2 eda-3 eda-4); i=0
for d in 24 25 26; do for c in add xori srai jalr sw bge andi sb slt; do
  r=$c-$d; h=${hosts[$((i % 3))]}; i=$((i+1))
  ls ../tools-global/roots/$r/client/preflight-*.json >/dev/null 2>&1 && grep -q '"outcome": "preflight_ok"' $(ls ../tools-global/roots/$r/client/preflight-*.json | tail -1) && { echo "$r already ok"; continue; }
  python3 -B a8_gb.py stage --root $r --host $h > ../logs/stage-$r.json 2>&1; s=$?
  python3 -B a8_gb.py preflight --root $r --host $h > ../logs/preflight-$r.json 2>&1; p=$?
  echo "$r host=$h stage_rc=$s preflight_rc=$p $(date +%H:%M:%S)"
done; done
