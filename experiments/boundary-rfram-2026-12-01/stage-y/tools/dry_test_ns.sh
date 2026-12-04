#!/bin/bash
# zero Jasper, zero write: inside ns.sh, select --dry and bh/m2 --dry --render-only at the original Stage M paths
# (which, inside the namespace, are the Stage Y copy and the repaired tools). Compare with Stage P repro renders.
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
A=$FP/artifacts/boundary-rfram-20261201
CELL=$A/stage-m/global/sw/rm-g-sw-1
T=$A/stage-m/global/sw/tools
COMMON="--ws $FP --case sw --server-cell $CELL --driving pc --expect h_pc_shadow_sync --expect h_pc_shadow_sync_serial --expect-child h_ctrl_fetch_quiescent --run child --candidate h_pc_plus4_serial"
tree() { (cd $1 && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1); }
echo "copy_tree_before $(tree $A/stage-y/global/sw-y/ry-g-sw-1)"
echo "stage_m_tree_before $(tree $CELL)"
bash $A/stage-y/global/sw-y/ns.sh "
cd $FP/worktrees/stage-d-rfram-20261201 && source $FP/cadencerc >/dev/null 2>&1
echo '=== select --dry'
PYTHONPATH=.:src timeout 600 python3 -B $T/pscw.py select --branch bh $COMMON --dry | python3 -c 'import json,sys;d=json.load(sys.stdin);print({k:d.get(k) for k in (\"status\",\"refusal\",\"candidates\",\"s_certified\")}, [p[\"candidate_id\"]+\":\"+p[\"assume\"] for p in d.get(\"admissible\") or []], d.get(\"excluded\"))'
for v in bh m2; do
echo \"=== \$v --dry --render-only\"
PYTHONPATH=.:src timeout 600 python3 -B $T/pscw.py \$v --branch \$v $COMMON --seconds 300 --dry --render-only | python3 -c 'import json,sys;d=json.load(sys.stdin);print({k:d.get(k) for k in (\"status\",\"refusal\",\"script_sha256\")})'
done
"
echo "copy_tree_after $(tree $A/stage-y/global/sw-y/ry-g-sw-1)"
echo "stage_m_tree_after $(tree $CELL)"
