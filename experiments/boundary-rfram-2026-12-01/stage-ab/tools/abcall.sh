#!/bin/bash
# Stage AB: one native call through the shared civ.runner gate (copy of Stage R tools/call.sh + env.sh).
# Differences from Stage R call.sh: environment inlined (same pinned worktree rfram-stagem-1b2a138); the gate test is
# `ls -a $FP/.jasper-run-slots | grep -vc '^\.'` (every entry), wait while it is 8 or more (launch only at <= 7);
# the gate count is re-read immediately before launch and recorded.
# Usage: abcall.sh DIR LABEL      (DIR holds script.tcl; writes run.json, run.json.err, run.meta.json)
set -u
D=$1; LABEL=$2; JOBS=8; WD=1920
export FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
export WT=$FP/worktrees/rfram-stagem-1b2a138
source $FP/cadencerc >/dev/null 2>&1 || true
export CIV_WORKSPACE_ROOT=$FP
export PYTHONPATH=$WT/src
[ -e $D/run.json ] && { echo "recorded; never rerun" >&2; exit 2; }
gate() { ls -a $FP/.jasper-run-slots | grep -vc '^\.'; }
while [ "$(gate)" -ge 8 ]; do echo "$(date -u +%FT%TZ) gate $(gate), waiting"; sleep 30; done
cd "$WT"
[ -n "$(git status --porcelain)" ] && { echo "worktree $WT not clean" >&2; exit 3; }
HEAD=$(git rev-parse HEAD)
START=$(date -u +%Y-%m-%dT%H:%M:%SZ); LOAD=$(cut -d' ' -f1 /proc/loadavg); HOST=$(hostname)
SLOTS=$(gate)
T0=$(date +%s.%N)
python3 -B -m civ.runner --script $D/script.tcl --label $LABEL --jobs $JOBS --timeout $WD --queue-timeout 600 \
  --workspace-root $FP >$D/run.json 2>$D/run.json.err; RC=$?
T1=$(date +%s.%N)
END=$(date -u +%Y-%m-%dT%H:%M:%SZ)
python3 - "$D/run.meta.json" "$START" "$HOST" "$LOAD" "$RC" "$T0" "$T1" "$HEAD" "$SLOTS" "$JOBS" "$WD" "$END" <<'PY'
import json, sys
m, s, h, l, rc, t0, t1, head, slots, jobs, wd, end = sys.argv[1:]
with open(m, "x") as f:
    json.dump({"utc_start": s, "utc_end": end, "host": h, "load1_at_launch": float(l), "exit_code": int(rc),
               "gate_entries_at_launch": int(slots), "engine_jobs": int(jobs), "watchdog": float(wd),
               "outer_wall_seconds": float(t1) - float(t0), "worktree_head": head}, f, indent=1)
PY
echo "$(date -u +%FT%TZ) done $LABEL rc=$RC"
