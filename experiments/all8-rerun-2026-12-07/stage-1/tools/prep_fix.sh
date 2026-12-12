#!/bin/bash
# zero Jasper, zero model: after the December 7 width fix, re-stage (adds the new server names a8o.py, lccw8v.py,
# pscw8v.py, bgcl8a8v.py; existing names must keep their bytes) and re-preflight (new probes) EVERY root:
# RQ1 draws 22-24 with a8_g.py, BH-only draws 25-27 with a8_gb.py. No skip on an older preflight_ok.
cd "$(dirname "$0")"
export PATH="$PWD/../bin:$PATH"
hosts=(eda-2 eda-3 eda-4); i=0
for d in 22 23 24 25 26 27; do
  if [ $d -le 24 ]; then w=a8_g.py; else w=a8_gb.py; fi
  for c in add xori srai jalr sw bge andi sb slt; do
    r=$c-$d; h=${hosts[$((i % 3))]}; i=$((i+1))
    python3 -B $w stage --root $r --host $h > ../logs/fix-stage-$r.json 2>&1; s=$?
    python3 -B $w preflight --root $r --host $h > ../logs/fix-preflight-$r.json 2>&1; p=$?
    echo "$r $w host=$h stage_rc=$s preflight_rc=$p $(date +%H:%M:%S)"
  done
done
echo "done $(date)"
