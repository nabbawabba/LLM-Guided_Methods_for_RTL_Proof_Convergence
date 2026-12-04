#!/bin/bash
# Stage AP: one native Jasper call (no model call). Usage: apcall.sh RUN_ID
# Reads $AP/runs/<id>/plan.json; refuses unless script.tcl sha256 equals the plan and the runner worktree is the
# plan's head and clean (and its civ.tcl is the plan's). Runs civ.runner of that worktree (shared gate, ceiling 10)
# with the plan's --jobs and watchdog. Refuses a second launch of the same id. Writes
# $AP/calls/<id>.{call.started,launch.txt,runner.out,runner.err,call.json}.
# Launch detached from the client: ssh eda-N "cd /; setsid nohup bash $AP/tools/apcall.sh ID </dev/null >$AP/logs/ID.call.out 2>&1 &"
set -u
ID=$1
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
AP=$FP/artifacts/boundary-rfram-20261201/stage-ap
P=$AP/runs/$ID/plan.json
test -f "$P" || { echo "no plan $P"; exit 2; }
read S SHA WD JOBS WT HEAD CIVSHA < <(python3 -I -c "import json,sys;p=json.load(open(sys.argv[1]));print(p['script'],p['script_sha256'],p['watchdog_s'],p['engine_jobs'],p['runner_worktree'],p['worktree_head'],p['civ_tcl_sha256'])" "$P")
[ "$(sha256sum "$S" | cut -c1-64)" = "$SHA" ] || { echo "script sha256 differs from plan; refusing"; exit 4; }
[ "$(git -C $WT rev-parse HEAD)" = "$HEAD" ] && [ -z "$(git -C $WT status --porcelain)" ] || { echo "runner worktree not $HEAD clean; refusing"; exit 5; }
[ "$(sha256sum $WT/support/civ.tcl | cut -c1-64)" = "$CIVSHA" ] || { echo "civ.tcl differs; refusing"; exit 5; }
mkdir -p $AP/calls $AP/logs
if [ -e "$AP/calls/$ID.call.started" ]; then echo "already launched $ID; refusing"; exit 3; fi
GATE=$(ls -a $FP/.jasper-run-slots | grep -vc '^\.')
START=$(date -u +%Y-%m-%dT%H:%M:%SZ); LOAD0=$(cut -d' ' -f1-3 /proc/loadavg)
echo "$START $(hostname) $LOAD0 gate=$GATE" > "$AP/calls/$ID.call.started"
echo "$START apcall $ID script=$S watchdog=$WD jobs=$JOBS host=$(hostname) load=$LOAD0 gate=$GATE" > "$AP/calls/$ID.launch.txt"
source $FP/cadencerc >/dev/null 2>&1
export CIV_WORKSPACE_ROOT=$FP CIV_CILL_EXP=$FP/references/cill-exp
export CIV_SERV_RTL=$CIV_CILL_EXP/serv/rtl
cd $WT
PYTHONPATH=$WT/src python3 -m civ.runner --script "$S" --label "stage-ap-$ID" --jobs $JOBS --timeout "$WD" \
    --workspace-root $FP > "$AP/calls/$ID.runner.out" 2> "$AP/calls/$ID.runner.err"
RC=$?
END=$(date -u +%Y-%m-%dT%H:%M:%SZ); LOAD1=$(cut -d' ' -f1-3 /proc/loadavg)
python3 -I - "$AP/calls/$ID.call.json" <<EOF
import json,sys
json.dump({"id":"$ID","host":"$(hostname)","start_utc":"$START","end_utc":"$END","load_start":"$LOAD0",
 "load_end":"$LOAD1","gate_start":"$GATE","runner_rc":$RC,"watchdog_s":$WD,"engine_jobs":$JOBS,
 "worktree_head":"$(git -C $WT rev-parse HEAD)","worktree_clean":"$(test -z "$(git -C $WT status --porcelain)" && echo yes || echo no)",
 "command":"PYTHONPATH=$WT/src python3 -m civ.runner --script $S --label stage-ap-$ID --jobs $JOBS --timeout $WD --workspace-root $FP"},
 open(sys.argv[1],"w"),indent=1)
EOF
echo "done rc=$RC"
