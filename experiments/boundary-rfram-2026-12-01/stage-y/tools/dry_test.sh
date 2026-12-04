#!/bin/bash
# zero Jasper, zero write: select --dry and bh/m2 --dry --render-only on the Stage Y copy of the stored fork state.
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
Y=$FP/artifacts/boundary-rfram-20261201/stage-y/global/sw-y
CELL=$Y/ry-g-sw-1
COMMON="--ws $FP --case sw --server-cell $CELL --driving pc --expect h_pc_shadow_sync --expect h_pc_shadow_sync_serial --expect-child h_ctrl_fetch_quiescent --run child --candidate h_pc_plus4_serial"
tree() { (cd $CELL && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1); }
echo "tree_before $(tree)"
cd $FP/worktrees/stage-d-rfram-20261201 && source $FP/cadencerc >/dev/null 2>&1
echo "=== select --dry"
PYTHONPATH=.:src timeout 600 python3 -B $Y/tools/pscw.py select --branch bh $COMMON --dry | python3 -c 'import json,sys;d=json.load(sys.stdin);print({k:d.get(k) for k in ("status","refusal","candidates","s_certified")}, [p["candidate_id"] for p in d.get("admissible") or []], d.get("excluded"))'
for v in bh m2; do
echo "=== $v --dry --render-only"
PYTHONPATH=.:src timeout 600 python3 -B $Y/tools/pscw.py $v --branch $v $COMMON --seconds 300 --dry --render-only | python3 -c 'import json,sys;d=json.load(sys.stdin);print({k:d.get(k) for k in ("status","refusal","script_sha256")})'
done
echo "tree_after $(tree)"
