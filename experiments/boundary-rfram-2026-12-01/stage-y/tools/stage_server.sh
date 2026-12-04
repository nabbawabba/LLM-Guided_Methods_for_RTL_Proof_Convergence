#!/bin/bash
# Stage Y server staging (zero Jasper, zero model). Copies, never moves or deletes:
#  (1) the Stage P sw-1 server tools (repaired prem.py 4388b111) -> stage-y/global/sw-y/tools, with portable.json's
#      server_area rewritten to the Stage Y area (the only byte difference);
#  (2) the Stage M SW server cell rm-g-sw-1, as it stood at fork_t (everything written before the fork step), ->
#      stage-y/global/sw-y/ry-g-sw-1. Excluded: premises.json, final-bh/, final-m2/ and launcher logs 051..060
#      (written at or after the decision). Stage M and Stage P trees are only read.
set -euo pipefail
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
A=$FP/artifacts/boundary-rfram-20261201
SRC_CELL=$A/stage-m/global/sw/rm-g-sw-1
SRC_TOOLS=$A/stage-p/global/sw-1/tools
Y=$A/stage-y/global/sw-y
mkdir -p "$Y"
[ -e "$Y/tools" ] && { echo "tools exist; refusing"; exit 3; }
[ -e "$Y/ry-g-sw-1" ] && { echo "cell exists; refusing"; exit 3; }
tree() { (cd "$1" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1); }
echo "src_cell_tree_before $(tree $SRC_CELL)"
cp -a "$SRC_TOOLS" "$Y/tools"
chmod u+w "$Y/tools/portable.json"
python3 - "$Y/tools/portable.json" <<'EOF'
import json, sys
p = sys.argv[1]
d = json.load(open(p))
assert d["server_area"] == "artifacts/boundary-rfram-20261201/stage-p/global/sw-1", d
d["server_area"] = "artifacts/boundary-rfram-20261201/stage-y/global/sw-y"
open(p, "w").write(json.dumps(d, indent=1, sort_keys=True) + "\n")
EOF
rsync -a --exclude=/premises.json --exclude=/final-bh --exclude=/final-m2 \
      --exclude='/.launcher/05[1-9]-*' --exclude='/.launcher/060-*' "$SRC_CELL/" "$Y/ry-g-sw-1/"
echo "src_cell_tree_after  $(tree $SRC_CELL)"
echo "copy_tree            $(tree $Y/ry-g-sw-1)"
(cd "$Y/tools" && sha256sum *)
ls -a "$Y/ry-g-sw-1" "$Y/ry-g-sw-1/.launcher" | tail -5
