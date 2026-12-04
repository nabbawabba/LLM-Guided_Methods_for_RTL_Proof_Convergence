#!/bin/bash
# Stage AD, INTERNAL-NAMING group (helpers name rf_ram_if internals; not a pure rf_ram_if cut). No model call.
# Usage: adicall.sh SET_ID ATTEMPT        e.g. adicall.sh bge-1 1
# Same as adcall.sh but reads $AD/sets-internal/SET_ID/plan.json, requires its internal-naming group marker and
# tag prefix adi, and uses call tag adi-SET_ID-aATTEMPT (label stage-ad-<tag>). Runs Stage AA's t2run.sh unchanged.
set -u
ID=$1; K=$2
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
AD=$FP/artifacts/boundary-rfram-20261201/stage-ad
T2=$FP/artifacts/boundary-rfram-20261201/stage-aa/tools/t2run.sh
T2SHA=ee8b22c251535eddb52c9f68ff37f5665eee5b7c9ddd02896018a961ee4acc56
P=$AD/sets-internal/$ID/plan.json
TAG=adi-$ID-a$K
test -f "$P" || { echo "no plan $P"; exit 2; }
read S SHA LIM WD PFX < <(python3 -I -c "import json,sys;p=json.load(open(sys.argv[1]));assert p['group'].startswith('internal-naming');print(p['script'],p['script_sha256'],p['limit_s'],p['watchdog_s'],p['tag_prefix'])" "$P")
[ "$PFX" = adi ] || { echo "plan is not an internal-naming plan; refusing"; exit 6; }
[ "$(sha256sum "$S" | cut -c1-64)" = "$SHA" ] || { echo "script sha256 differs from plan; refusing"; exit 4; }
[ "$(sha256sum "$T2" | cut -c1-64)" = "$T2SHA" ] || { echo "t2run.sh sha256 differs; refusing"; exit 5; }
echo "$(date -u +%FT%TZ) adicall $TAG script=$S limit=$LIM watchdog=$WD host=$(hostname) load=$(cut -d' ' -f1 /proc/loadavg) gate=$(ls -a $FP/.jasper-run-slots | grep -vc '^\.')"
exec bash "$T2" "$AD/calls" "$TAG" "$S" "$LIM" "$WD" "stage-ad-$TAG"
