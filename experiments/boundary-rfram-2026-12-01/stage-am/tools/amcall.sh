#!/bin/bash
# Stage AM: one native call (no model call). Usage: amcall.sh RUN_ID   (R-<case>-c<k>, F-<case>-S<n>, J-<d>)
# Reads $AM/runs/<id>/plan.json; refuses unless script.tcl sha256 equals the plan, the worktree is bd91ea3 and clean,
# its civ.tcl is the stored one and t4watch.py is Stage AA's byte copy; starts the Stage T4 jg.log sidecar in its own
# session, then runs civ.runner of worktree rfram-stageag-bd91ea3 (shared gate) with --jobs 8 and the plan watchdog.
# Refuses a second launch of the same tag. Writes $AM/calls/<tag>.{call.started,launch.txt,runner.out,runner.err,
# call.json,watch.jsonl}.
set -u
ID=$1
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
AM=$FP/artifacts/boundary-rfram-20261201/stage-am
T4=$FP/artifacts/boundary-rfram-20261201/stage-aa/tools/t4watch.py
T4SHA=1cb6732eff6312ba1ee726d8cb072b4d19251b99523318628053ee3706cc5ec3
WT=$FP/worktrees/rfram-stageag-bd91ea3
P=$AM/runs/$ID/plan.json
test -f "$P" || { echo "no plan $P"; exit 2; }
read S SHA LIM WD TAG JOBS HEAD CIVSHA < <(python3 -I -c "import json,sys;p=json.load(open(sys.argv[1]));print(p['script'],p['script_sha256'],p['limit_s'],p['watchdog_s'],p['tag'],p['engine_jobs'],p['worktree_head'],p['civ_tcl_sha256'])" "$P")
[ "$(sha256sum "$S" | cut -c1-64)" = "$SHA" ] || { echo "script sha256 differs from plan; refusing"; exit 4; }
[ "$(sha256sum "$T4" | cut -c1-64)" = "$T4SHA" ] || { echo "t4watch.py sha256 differs; refusing"; exit 5; }
[ "$(git -C $WT rev-parse HEAD)" = "$HEAD" ] && [ -z "$(git -C $WT status --porcelain)" ] || { echo "worktree not $HEAD clean; refusing"; exit 5; }
[ "$(sha256sum $WT/support/civ.tcl | cut -c1-64)" = "$CIVSHA" ] || { echo "civ.tcl differs; refusing"; exit 5; }
mkdir -p $AM/calls $AM/logs
if [ -e "$AM/calls/$TAG.call.started" ]; then echo "already launched $TAG; refusing"; exit 3; fi
GATE=$(ls -a $FP/.jasper-run-slots | grep -vc '^\.')
START=$(date -u +%Y-%m-%dT%H:%M:%SZ); LOAD0=$(cut -d' ' -f1-3 /proc/loadavg)
echo "$START $(hostname) $LOAD0 gate=$GATE" > "$AM/calls/$TAG.call.started"
echo "$START amcall $TAG script=$S limit=$LIM watchdog=$WD jobs=$JOBS host=$(hostname) load=$LOAD0 gate=$GATE" > "$AM/calls/$TAG.launch.txt"
source $FP/cadencerc >/dev/null 2>&1
export CIV_WORKSPACE_ROOT=$FP CIV_CILL_EXP=$FP/references/cill-exp
export CIV_SERV_RTL=$CIV_CILL_EXP/serv/rtl
cd /
setsid nohup python3 -I "$T4" "$S" "$AM/calls/$TAG.watch.jsonl" $((WD + 120)) </dev/null >"$AM/logs/$TAG.watch.log" 2>&1 &
sleep 1
cd $WT
PYTHONPATH=$WT/src python3 -m civ.runner --script "$S" --label "stage-am-$TAG" --jobs $JOBS --timeout "$WD" \
    --workspace-root $FP > "$AM/calls/$TAG.runner.out" 2> "$AM/calls/$TAG.runner.err"
RC=$?
END=$(date -u +%Y-%m-%dT%H:%M:%SZ); LOAD1=$(cut -d' ' -f1-3 /proc/loadavg)
python3 -I - "$AM/calls/$TAG.call.json" <<EOF
import json,sys
json.dump({"tag":"$TAG","host":"$(hostname)","start_utc":"$START","end_utc":"$END","load_start":"$LOAD0",
 "load_end":"$LOAD1","gate_start":"$GATE","runner_rc":$RC,"prove_limit_s":$LIM,"watchdog_s":$WD,"engine_jobs":$JOBS,
 "worktree_head":"$(git -C $WT rev-parse HEAD)","worktree_clean":"$(test -z "$(git -C $WT status --porcelain)" && echo yes || echo no)",
 "command":"PYTHONPATH=$WT/src python3 -m civ.runner --script $S --label stage-am-$TAG --jobs $JOBS --timeout $WD --workspace-root $FP"},
 open(sys.argv[1],"w"),indent=1)
EOF
echo "done rc=$RC"
