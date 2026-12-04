#!/bin/bash
# Stage Z: second independent connected B0 (kind b only) at --seconds 1800 --jobs 8, + audit, for the seven cases
# srai jalr sw bge (first run: stage-g1/tools/g1brun1800.sh) and andi sb slt (first run: stage-u ub0run.sh).
# Derived from stage-u/tools/ub0run.sh (sha256 7c90ab80...): only (1) the output area (stage-z, b0-1800-r2 and
# b0-1800-r2-calls), (2) seconds fixed at 1800, (3) the case guard (srai|jalr|sw|bge|andi|sb|slt; add/xori and the
# seven: ZB0_DRY=1 prints the command and exits before any side effect), (4) a refusal unless the worktree is at the
# first runs' HEAD 55e06332 and clean (checked before call.started) changed. The Jasper-facing command is otherwise
# byte-identical to the first runs' (only --out differs).
# Usage: zb0run.sh b <case> 1800 [live_at_gate]. Launch detached (setsid). Refuses a second launch (never rerolled).
set -u
KIND=$1; CASE=$2; S=${3:-}; LIVE=${4:-unknown}
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
WT=$FP/worktrees/boundary-rfram-20261201
G=$FP/artifacts/boundary-rfram-20261201/stage-z
PIN=55e063328659f0febdbf3eacd6c760fe1282d6b5
case $S in 1800) ;; *) echo "seconds must be 1800"; exit 2 ;; esac
case $CASE in
  srai|jalr|sw|bge|andi|sb|slt) ;;
  add|xori) [ "${ZB0_DRY:-}" = 1 ] || { echo "add/xori: dry run only"; exit 2; } ;;
  *) echo "bad case"; exit 2 ;;
esac
case $KIND in
  b) D=$G/b0-$S-r2-calls/$CASE; JOBS=8 ;;
  *) echo "bad kind"; exit 2 ;;
esac
if [ "${ZB0_DRY:-}" = 1 ]; then
  CIV_WORKSPACE_ROOT=$FP; CIV_CILL_EXP=$FP/references/cill-exp; OUT=$G/b0-$S-r2/serv_insn_$CASE
  echo "PYTHONPATH=$WT/src python3 -B -m civ.serv_b0 run --case serv_insn_$CASE --workspace $CIV_WORKSPACE_ROOT --cill-exp $CIV_CILL_EXP --out $OUT --seconds $S --jobs 8"
  exit 0
fi
mkdir -p "$D"
if [ -e "$D/call.started" ]; then echo "already launched for $KIND/$CASE at $S; refusing"; exit 3; fi
source $FP/cadencerc >/dev/null 2>&1
export CIV_WORKSPACE_ROOT=$FP
export CIV_CILL_EXP=$FP/references/cill-exp
export CIV_SERV_RTL=$CIV_CILL_EXP/serv/rtl
START=$(date -u +%Y-%m-%dT%H:%M:%SZ); LOAD0=$(cut -d' ' -f1-3 /proc/loadavg)
HEAD=$(git -C $WT rev-parse HEAD); CLEAN=$(test -z "$(git -C $WT status --porcelain)" && echo yes || echo no)
if [ "$HEAD" != "$PIN" ] || [ "$CLEAN" != yes ]; then echo "worktree HEAD $HEAD clean=$CLEAN, not $PIN clean; refusing"; exit 4; fi
echo "$START $(hostname) load=$LOAD0 live_at_gate=$LIVE pid=$$" > "$D/call.started"
cd $WT
if [ $KIND = b ]; then
  OUT=$G/b0-$S-r2/serv_insn_$CASE; mkdir -p $G/b0-$S-r2
  CMD="PYTHONPATH=$WT/src python3 -B -m civ.serv_b0 run --case serv_insn_$CASE --workspace $CIV_WORKSPACE_ROOT --cill-exp $CIV_CILL_EXP --out $OUT --seconds $S --jobs 8"
  PYTHONPATH=$WT/src python3 -B -m civ.serv_b0 run --case serv_insn_$CASE --workspace "$CIV_WORKSPACE_ROOT" \
     --cill-exp "$CIV_CILL_EXP" --out "$OUT" --seconds $S --jobs 8 > "$D/runner.out" 2> "$D/runner.err"
  RC=$?
  PYTHONPATH=$WT/src python3 -B -m civ.serv_b0 audit --out "$OUT" > "$D/audit.out" 2> "$D/audit.err"
  ARC=$?
fi
END=$(date -u +%Y-%m-%dT%H:%M:%SZ); LOAD1=$(cut -d' ' -f1-3 /proc/loadavg)
python3 - "$D/call.json" <<EOF
import json,sys
json.dump({"kind":"$KIND","case":"$CASE","nominal_seconds":$S,"draw":2,"host":"$(hostname)","start_utc":"$START","end_utc":"$END",
 "load_start":"$LOAD0","load_end":"$LOAD1","live_sessions_at_gate":"$LIVE","rc":$RC,"audit_rc":$ARC,
 "engine_jobs":$JOBS,"worktree":"$WT","worktree_head":"$HEAD","worktree_clean":"$CLEAN","command":"""$CMD"""},
 open(sys.argv[1],"w"),indent=1)
EOF
echo "done rc=$RC audit=$ARC"
