#!/bin/bash
# Stage AE: the third final of one cell (rf_ram_if cut, reused re-proved contract set, the cell's certified global
# helpers byte for byte). No model call. Usage: aecall.sh CELL ATTEMPT [--rehearsal]   e.g. aecall.sh ae-if-sw-5 1
# Reads $AE/thirds/CELL/plan.json (written by ae_server.py build3, possibly on another host: the directory is listed
# with `ls -a` before every test, so a cached negative NFS entry cannot hide the files; at most 60 s), refuses unless
# script.tcl sha256 equals the plan and Stage AA's t2run.sh sha256 equals the registered value, then execs that
# t2run.sh unchanged (civ.runner through the shared gate, --jobs 8, --timeout = limit + 120 s, worktree
# boundary-rfram-20261201) with dir $AE/calls, tag CELL-aATTEMPT, label stage-ae-<tag>. t2run.sh refuses a tag
# already started. Exactly Stage AD's adcall.sh runner path (same t2run.sh, same checks), other area.
set -u
CELL=$1; K=$2
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
AE=$FP/artifacts/boundary-rfram-20261201/stage-ae
[ "${3:-}" = "--rehearsal" ] && AE=$AE/rehearsal
T2=$FP/artifacts/boundary-rfram-20261201/stage-aa/tools/t2run.sh
T2SHA=ee8b22c251535eddb52c9f68ff37f5665eee5b7c9ddd02896018a961ee4acc56
T=$AE/thirds/$CELL
P=$T/plan.json
TAG=$CELL-a$K
for i in $(seq 1 600); do
  ls -a "$AE/thirds" >/dev/null 2>&1; ls -a "$T" >/dev/null 2>&1
  [ -s "$P" ] && [ -s "$T/script.tcl" ] && break
  sleep 0.1
done
test -s "$P" || { echo "no plan $P"; exit 2; }
read S SHA LIM WD < <(python3 -I -c "import json,sys;p=json.load(open(sys.argv[1]));assert p['schema']=='stage-ae-third-1';print(p['script'],p['script_sha256'],p['limit_s'],p['watchdog_s'])" "$P")
[ "$(sha256sum "$S" | cut -c1-64)" = "$SHA" ] || { echo "script sha256 differs from plan; refusing"; exit 4; }
[ "$(sha256sum "$T2" | cut -c1-64)" = "$T2SHA" ] || { echo "t2run.sh sha256 differs; refusing"; exit 5; }
mkdir -p "$AE/calls"
echo "$(date -u +%FT%TZ) aecall $TAG script=$S limit=$LIM watchdog=$WD host=$(hostname) load=$(cut -d' ' -f1 /proc/loadavg) gate=$(ls -a $FP/.jasper-run-slots | grep -vc '^\.')"
exec bash "$T2" "$AE/calls" "$TAG" "$S" "$LIM" "$WD" "stage-ae-$TAG"
