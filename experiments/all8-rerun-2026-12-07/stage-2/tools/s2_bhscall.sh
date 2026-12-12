#!/bin/bash
# All-8 rerun stage 2, BH-S: one native call (no model call). Usage: s2_bhscall.sh RUN_ID.
# Copy of Stage AW's bhscall.sh (itself Stage AV's avcall.sh); changes: paths under artifacts/all8-rerun-20261207/stage-2/bhs,
# worktree all8-rerun-20261207 (head from the plan, b5c2476), the T4 sidecar is the byte copy staged beside this script,
# and the runner is s2_runner.py (civ.runner.run of the worktree at 8 engine jobs with the native width readback).
# Reads $AN/runs/<id>/plan.json; refuses unless script.tcl sha256 equals the plan, the worktree is the plan's head and
# clean, its civ.tcl is the stored one, t4watch.py is Stage AA's byte copy and the plan asks for 8 engine jobs; starts the
# Stage T4 jg.log sidecar in its own session, then the runner (shared gate) with the plan watchdog.
# Refuses a second launch of the same tag. Writes $AN/calls/<tag>.{call.started,launch.txt,runner.out,runner.err,
# call.json,watch.jsonl} and $AN/logs/<tag>.watch.log.
set -u
ID=$1
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
AN=$FP/artifacts/all8-rerun-20261207/stage-2/bhs
T4=$AN/tools/t4watch.py
T4SHA=1cb6732eff6312ba1ee726d8cb072b4d19251b99523318628053ee3706cc5ec3
RUNNER=$AN/tools/s2_runner.py
WT=$FP/worktrees/all8-rerun-20261207
case "$ID" in */*|*..*|"") echo "bad run id"; exit 2;; esac
P=$AN/runs/$ID/plan.json
test -f "$P" || { echo "no plan $P"; exit 2; }
read S SHA LIM WD TAG JOBS HEAD CIVSHA LABEL < <(python3 -I -c "import json,sys;p=json.load(open(sys.argv[1]));print(p['script'],p['script_sha256'],p['limit_s'],p['watchdog_s'],p['tag'],p['engine_jobs'],p['worktree_head'],p['civ_tcl_sha256'],p['label'])" "$P")
[ "$JOBS" = "8" ] || { echo "plan engine_jobs $JOBS, not 8; refusing"; exit 4; }
[ "$(sha256sum "$S" | cut -c1-64)" = "$SHA" ] || { echo "script sha256 differs from plan; refusing"; exit 4; }
[ "$(sha256sum "$T4" | cut -c1-64)" = "$T4SHA" ] || { echo "t4watch.py sha256 differs; refusing"; exit 5; }
[ "$(git -C $WT rev-parse HEAD)" = "$HEAD" ] && [ -z "$(git -C $WT status --porcelain)" ] || { echo "worktree not $HEAD clean; refusing"; exit 5; }
[ "$(sha256sum $WT/support/civ.tcl | cut -c1-64)" = "$CIVSHA" ] || { echo "civ.tcl differs; refusing"; exit 5; }
mkdir -p $AN/calls $AN/logs
if [ -e "$AN/calls/$TAG.call.started" ]; then echo "already launched $TAG; refusing"; exit 3; fi
GATE=$(ls -a $FP/.jasper-run-slots | grep -vc '^\.')
START=$(date -u +%Y-%m-%dT%H:%M:%SZ); LOAD0=$(cut -d' ' -f1-3 /proc/loadavg)
echo "$START $(hostname) $LOAD0 gate=$GATE" > "$AN/calls/$TAG.call.started"
echo "$START s2_bhscall $TAG script=$S limit=$LIM watchdog=$WD jobs=$JOBS host=$(hostname) load=$LOAD0 gate=$GATE" > "$AN/calls/$TAG.launch.txt"
source $FP/cadencerc >/dev/null 2>&1
export CIV_WORKSPACE_ROOT=$FP CIV_CILL_EXP=$FP/references/cill-exp
export CIV_SERV_RTL=$CIV_CILL_EXP/serv/rtl
cd /
setsid nohup python3 -I "$T4" "$S" "$AN/calls/$TAG.watch.jsonl" $((WD + 120)) </dev/null >"$AN/logs/$TAG.watch.log" 2>&1 &
sleep 1
cd $WT
PYTHONPATH=$WT/src python3 -B "$RUNNER" --script "$S" --label "$LABEL" --jobs $JOBS --timeout "$WD" \
    --workspace-root $FP > "$AN/calls/$TAG.runner.out" 2> "$AN/calls/$TAG.runner.err"
RC=$?
END=$(date -u +%Y-%m-%dT%H:%M:%SZ); LOAD1=$(cut -d' ' -f1-3 /proc/loadavg)
python3 -I - "$AN/calls/$TAG.call.json" <<EOF
import json,sys
json.dump({"tag":"$TAG","host":"$(hostname)","start_utc":"$START","end_utc":"$END","load_start":"$LOAD0",
 "load_end":"$LOAD1","gate_start":"$GATE","runner_rc":$RC,"prove_limit_s":$LIM,"watchdog_s":$WD,"engine_jobs":$JOBS,
 "worktree_head":"$(git -C $WT rev-parse HEAD)","worktree_clean":"$(test -z "$(git -C $WT status --porcelain)" && echo yes || echo no)",
 "command":"PYTHONPATH=$WT/src python3 -B $RUNNER --script $S --label $LABEL --jobs $JOBS --timeout $WD --workspace-root $FP"},
 open(sys.argv[1],"w"),indent=1)
EOF
echo "done rc=$RC"
