#!/bin/bash
# Stage Y server staging, part 2 (zero Jasper, zero model). Only copies; Stage M / Stage P trees are read.
# Reason: the first staging (stage_server.sh) placed the copy at a new path; the stored native runs bind their scripts
# to the original cell path, so the tools refuse a relocated cell (logs/dry_test.out). The replay therefore runs every
# server command in a private mount namespace (ns.sh) in which
#   stage-m/global/sw/rm-g-sw-1  is bind-mounted from  stage-y/global/sw-y/ry-g-sw-1  (the fork-time copy), and
#   stage-m/global/sw/tools      is bind-mounted from  stage-y/global/sw-y/tools-m    (Stage P repaired tools),
# so every path is byte-identical to the Stage M cell while every write lands in the Stage Y copy.
# tools-m = Stage P sw-1 tools (prem.py 4388b111, the repaired copy) with portable.json = the Stage M sw bytes
# (the only difference between the two is server_area).
set -euo pipefail
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
A=$FP/artifacts/boundary-rfram-20261201
Y=$A/stage-y/global/sw-y
[ -e "$Y/tools-m" ] && { echo "tools-m exists; refusing"; exit 3; }
diff <(python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));d.pop("server_area");print(json.dumps(d,sort_keys=True))' $A/stage-m/global/sw/tools/portable.json) \
     <(python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));d.pop("server_area");print(json.dumps(d,sort_keys=True))' $A/stage-p/global/sw-1/tools/portable.json)
cp -a "$A/stage-p/global/sw-1/tools" "$Y/tools-m"
chmod u+w "$Y/tools-m/portable.json"
cp "$A/stage-m/global/sw/tools/portable.json" "$Y/tools-m/portable.json"
cat > "$Y/ns.sh" <<'EOF'
#!/bin/bash
# Stage Y: run "$1" (a bash command string) with the fork-time copy and the repaired tools bind-mounted over the
# Stage M SW cell and tools paths, in a private mount namespace, as the original uid/gid. Nothing outside changes.
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
A=$FP/artifacts/boundary-rfram-20261201
Y=$A/stage-y/global/sw-y
U=$(id -u); G=$(id -g)
exec unshare -r -m bash -c '
  set -e
  mount --bind "$1/ry-g-sw-1" "$2/stage-m/global/sw/rm-g-sw-1"
  mount --bind "$1/tools-m"   "$2/stage-m/global/sw/tools"
  exec unshare -U --map-user="$3" --map-group="$4" bash -c "$5"
' sy-ns "$Y" "$A" "$U" "$G" "$1"
EOF
chmod 555 "$Y/ns.sh"
(cd "$Y/tools-m" && sha256sum *)
sha256sum "$Y/ns.sh"
echo "--- namespace view test"
bash "$Y/ns.sh" 'id -un; ls -a '"$A"'/stage-m/global/sw/rm-g-sw-1 | tr "\n" " "; echo; sha256sum '"$A"'/stage-m/global/sw/tools/prem.py'
echo "--- outside view"
ls -a "$A/stage-m/global/sw/rm-g-sw-1" | tr "\n" " "; echo; sha256sum "$A/stage-m/global/sw/tools/prem.py"
