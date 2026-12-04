#!/bin/bash
# Stage AH: one native final call (no model call). Usage: ahcall.sh PLAN_JSON
# Reads the plan; refuses unless script.tcl sha256 equals the plan and Stage AA's t2run.sh / t4watch.py are the
# registered byte copies; starts the Stage T4 jg.log sidecar (t4watch.py, own session, window = watchdog + 360 s)
# and then execs t2run.sh unchanged (civ.runner through the shared gate, --jobs 8, --timeout = the stored P1
# watchdog, worktree boundary-rfram-20261201), dir $AH/calls, tag from the plan, label stage-ah-<tag>.
set -u
P=$1
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
AA=$FP/artifacts/boundary-rfram-20261201/stage-aa/tools
AH=$FP/artifacts/boundary-rfram-20261201/stage-ah
T2SHA=ee8b22c251535eddb52c9f68ff37f5665eee5b7c9ddd02896018a961ee4acc56
T4SHA=1cb6732eff6312ba1ee726d8cb072b4d19251b99523318628053ee3706cc5ec3
test -f "$P" || { echo "no plan $P"; exit 2; }
read S SHA LIM WD TAG < <(python3 -I -c "import json,sys;p=json.load(open(sys.argv[1]));print(p['script'],p['script_sha256'],p['limit_s'],p['watchdog_s'],p['tag'])" "$P")
[ "$(sha256sum "$S" | cut -c1-64)" = "$SHA" ] || { echo "script sha256 differs from plan; refusing"; exit 4; }
[ "$(sha256sum "$AA/t2run.sh" | cut -c1-64)" = "$T2SHA" ] || { echo "t2run.sh sha256 differs; refusing"; exit 5; }
case "$(sha256sum "$AA/t4watch.py")" in $T4SHA*) ;; *) echo "t4watch.py sha256 differs; refusing"; exit 5;; esac
if [ -e "$AH/calls/$TAG.call.started" ]; then echo "already launched $TAG; refusing"; exit 3; fi
echo "$(date -u +%FT%TZ) ahcall $TAG script=$S limit=$LIM watchdog=$WD host=$(hostname) load=$(cut -d' ' -f1 /proc/loadavg) gate=$(ls -a $FP/.jasper-run-slots | grep -vc '^\.')" | tee "$AH/calls/$TAG.launch.txt"
cd /
setsid nohup python3 -I "$AA/t4watch.py" "$S" "$AH/calls/$TAG.watch.jsonl" $((WD + 360)) </dev/null >"$AH/logs/$TAG.watch.log" 2>&1 &
sleep 1
exec bash "$AA/t2run.sh" "$AH/calls" "$TAG" "$S" "$LIM" "$WD" "stage-ah-$TAG"
