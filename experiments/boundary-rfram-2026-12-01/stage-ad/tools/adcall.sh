#!/bin/bash
# Stage AD: one native final call for one built set (no model call).
# Usage: adcall.sh SET_ID ATTEMPT        e.g. adcall.sh sw-1 1
# Reads $AD/sets/SET_ID/plan.json; refuses unless script.tcl sha256 equals the plan and Stage AA's t2run.sh sha256
# equals the registered value; then runs that t2run.sh unchanged (civ.runner through the shared gate, --jobs 8,
# --timeout = the plan watchdog = the stored M2-con final's watchdog, worktree boundary-rfram-20261201) with
# dir $AD/calls, tag ad-SET_ID-aATTEMPT, label stage-ad-<tag>. t2run.sh refuses a tag already started.
set -u
ID=$1; K=$2
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
AD=$FP/artifacts/boundary-rfram-20261201/stage-ad
T2=$FP/artifacts/boundary-rfram-20261201/stage-aa/tools/t2run.sh
T2SHA=ee8b22c251535eddb52c9f68ff37f5665eee5b7c9ddd02896018a961ee4acc56
P=$AD/sets/$ID/plan.json
TAG=ad-$ID-a$K
test -f "$P" || { echo "no plan $P"; exit 2; }
read S SHA LIM WD < <(python3 -I -c "import json,sys;p=json.load(open(sys.argv[1]));print(p['script'],p['script_sha256'],p['limit_s'],p['watchdog_s'])" "$P")
[ "$(sha256sum "$S" | cut -c1-64)" = "$SHA" ] || { echo "script sha256 differs from plan; refusing"; exit 4; }
[ "$(sha256sum "$T2" | cut -c1-64)" = "$T2SHA" ] || { echo "t2run.sh sha256 differs; refusing"; exit 5; }
echo "$(date -u +%FT%TZ) adcall $TAG script=$S limit=$LIM watchdog=$WD host=$(hostname) load=$(cut -d' ' -f1 /proc/loadavg) gate=$(ls -a $FP/.jasper-run-slots | grep -vc '^\.')"
exec bash "$T2" "$AD/calls" "$TAG" "$S" "$LIM" "$WD" "stage-ad-$TAG"
