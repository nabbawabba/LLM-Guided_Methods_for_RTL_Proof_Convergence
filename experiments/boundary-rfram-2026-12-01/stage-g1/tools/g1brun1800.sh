#!/bin/bash
# Stage G1 deadline replan (coordinator, 22:0x UTC): connected B0 at --seconds 1800 --jobs 8 (kind b only), + audit.
#   a: rf_ram cut + contract, 3600 s, --jobs 8, runner watchdog 3800
#   b: stock civ.serv_b0 run --seconds 1800 --jobs 8 (watchdog 3780 by the entry), then its audit
#   c: same cut script as a, --jobs 2, watchdog 3800
# Launch under nohup. Refuses a second launch of the same kind/case (never rerolled).
set -u
KIND=$1; CASE=$2; LIVE=${3:-unknown}
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
WT=$FP/worktrees/boundary-rfram-20261201
G=$FP/artifacts/boundary-rfram-20261201/stage-g1
case $KIND in
  a) D=$G/a/$CASE; JOBS=8 ;;
  c) D=$G/c/$CASE; JOBS=2 ;;
  b) D=$G/b0-1800-calls/$CASE; JOBS=8 ;;
  *) echo "bad kind"; exit 2 ;;
esac
mkdir -p "$D"
if [ -e "$D/call.started" ]; then echo "already launched for $KIND/$CASE; refusing"; exit 3; fi
source $FP/cadencerc >/dev/null 2>&1
export CIV_WORKSPACE_ROOT=$FP
export CIV_CILL_EXP=$FP/references/cill-exp
export CIV_SERV_RTL=$CIV_CILL_EXP/serv/rtl
START=$(date -u +%Y-%m-%dT%H:%M:%SZ); LOAD0=$(cut -d' ' -f1-3 /proc/loadavg)
HEAD=$(git -C $WT rev-parse HEAD); CLEAN=$(test -z "$(git -C $WT status --porcelain)" && echo yes || echo no)
echo "$START $(hostname) load=$LOAD0 live_at_gate=$LIVE pid=$$" > "$D/call.started"
cd $WT
if [ $KIND = b ]; then
  OUT=$G/b0-1800/serv_insn_$CASE; mkdir -p $G/b0-1800
  CMD="PYTHONPATH=$WT/src python3 -B -m civ.serv_b0 run --case serv_insn_$CASE --workspace $CIV_WORKSPACE_ROOT --cill-exp $CIV_CILL_EXP --out $OUT --seconds 1800 --jobs 8"
  PYTHONPATH=$WT/src python3 -B -m civ.serv_b0 run --case serv_insn_$CASE --workspace "$CIV_WORKSPACE_ROOT" \
     --cill-exp "$CIV_CILL_EXP" --out "$OUT" --seconds 1800 --jobs 8 > "$D/runner.out" 2> "$D/runner.err"
  RC=$?
  PYTHONPATH=$WT/src python3 -B -m civ.serv_b0 audit --out "$OUT" > "$D/audit.out" 2> "$D/audit.err"
  ARC=$?
else
  S=$G/a/$CASE/derived.tcl
  grep -q '^set_prove_time_limit 3600s$' "$S" || { echo "limit mismatch"; exit 2; }
  CMD="PYTHONPATH=$WT/src python3 -m civ.runner --script $S --label g1$KIND-$CASE --jobs $JOBS --timeout 3800 --workspace-root $FP"
  PYTHONPATH=$WT/src python3 -m civ.runner --script "$S" --label "g1$KIND-$CASE" --jobs $JOBS --timeout 3800 \
     --workspace-root $FP > "$D/runner.out" 2> "$D/runner.err"
  RC=$?; ARC=None
fi
END=$(date -u +%Y-%m-%dT%H:%M:%SZ); LOAD1=$(cut -d' ' -f1-3 /proc/loadavg)
python3 - "$D/call.json" <<EOF
import json,sys
json.dump({"kind":"$KIND","case":"$CASE","host":"$(hostname)","start_utc":"$START","end_utc":"$END",
 "load_start":"$LOAD0","load_end":"$LOAD1","live_sessions_at_gate":"$LIVE","rc":$RC,"audit_rc":$ARC,
 "engine_jobs":$JOBS,"worktree":"$WT","worktree_head":"$HEAD","worktree_clean":"$CLEAN","command":"""$CMD"""},
 open(sys.argv[1],"w"),indent=1)
EOF
echo "done rc=$RC audit=$ARC"
