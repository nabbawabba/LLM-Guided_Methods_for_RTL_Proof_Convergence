#!/bin/bash
# Stage T2: one civ.runner call of a derived B0 script (copy of stage-e1/tools/e1run.sh without the literal prove-limit check, since the B0 script computes its limit). Usage: t2run.sh <dir> <tag> <script> <limit_s> <watchdog_s> <label>
# Refuses a second launch of the same dir/tag (never rerolled). Writes <tag>.call.json/.runner.out.
set -u
D=$1; TAG=$2; S=$3; LIMIT=$4; WD=$5; LABEL=$6
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
WT=$FP/worktrees/boundary-rfram-20261201
test -f "$S" || { echo "missing $S"; exit 2; }
if [ -e "$D/$TAG.call.started" ]; then echo "already launched $D/$TAG; refusing"; exit 3; fi
source $FP/cadencerc >/dev/null 2>&1
export CIV_WORKSPACE_ROOT=$FP CIV_CILL_EXP=$FP/references/cill-exp
export CIV_SERV_RTL=$CIV_CILL_EXP/serv/rtl
START=$(date -u +%Y-%m-%dT%H:%M:%SZ); LOAD0=$(cut -d' ' -f1-3 /proc/loadavg)
echo "$START $(hostname) $LOAD0" > "$D/$TAG.call.started"
cd $WT
PYTHONPATH=$WT/src python3 -m civ.runner --script "$S" --label "$LABEL" --jobs 8 --timeout "$WD" \
    --workspace-root $FP > "$D/$TAG.runner.out" 2> "$D/$TAG.runner.err"
RC=$?
END=$(date -u +%Y-%m-%dT%H:%M:%SZ); LOAD1=$(cut -d' ' -f1-3 /proc/loadavg)
python3 - "$D/$TAG.call.json" <<EOF
import json,sys
json.dump({"tag":"$TAG","label":"$LABEL","host":"$(hostname)","start_utc":"$START","end_utc":"$END",
 "load_start":"$LOAD0","load_end":"$LOAD1","runner_rc":$RC,"prove_limit_s":$LIMIT,"watchdog_s":$WD,"engine_jobs":8,
 "worktree_head":"$(git -C $WT rev-parse HEAD)","worktree_clean":"$(test -z "$(git -C $WT status --porcelain)" && echo yes || echo no)",
 "command":"PYTHONPATH=$WT/src python3 -m civ.runner --script $S --label $LABEL --jobs 8 --timeout $WD --workspace-root $FP"},
 open(sys.argv[1],"w"),indent=1)
EOF
RD=$(python3 -c "import json;print(json.loads(open('$D/$TAG.runner.out').read().strip().splitlines()[-1])['run_dir'])" 2>/dev/null)
if [ -n "$RD" ] && ls $RD/civ-trace-*.vcd >/dev/null 2>&1; then
  mkdir -p $D/$TAG.traces && cp -n $RD/civ-trace-*.vcd $RD/result.json $D/$TAG.traces/
fi
echo "done rc=$RC"
