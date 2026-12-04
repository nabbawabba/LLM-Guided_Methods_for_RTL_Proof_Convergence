#!/bin/bash
# Stage Z B0 wrapper test (zero Jasper). Usage: bash test_zb0.sh [eda-N]   (default eda-1; ssh is read-only)
# 1. For each of the seven cases (and add/xori), the dry-mode command of zb0run.sh is byte-identical to the command
#    recorded in the first run's call.json (stage-g1 or stage-u b0-1800-calls/<case>) except for the --out value.
#    The first runs' recorded worktree HEAD / clean / rc / audit_rc are printed.
# 2. The script's own CMD= line (what call.json will record) renders the same string as the dry print.
# 3. Refusals: bad seconds, bad case, add/xori live, bad kind (rc 2); a second launch (rc 3, call.started untouched)
#    and a wrong worktree HEAD (rc 4, no call.started), both on a scratch copy whose FP points to a temp directory.
# 4. diff against stage-u ub0run.sh -> zb0run.diff.
set -u
H=${1:-eda-1}
T=$(cd "$(dirname "$0")" && pwd); Z=$T/zb0run.sh; U=$T/../../stage-u/tools/ub0run.sh
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}; A=$FP/artifacts/boundary-rfram-20261201
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
echo "test run $(date '+%Y-%m-%d %H:%M:%S %Z') host=$H"
echo "zb0run.sh sha256 $(shasum -a 256 "$Z" | cut -d' ' -f1)"
echo "ub0run.sh sha256 $(shasum -a 256 "$U" | cut -d' ' -f1)"
FAIL=0
first_area() { case $1 in andi|sb|slt) echo stage-u ;; *) echo stage-g1 ;; esac; }
REC=$(ssh -o BatchMode=yes -o ConnectTimeout=20 "$H" "for c in srai jalr sw bge andi sb slt add xori; do
  case \$c in andi|sb|slt) s=stage-u ;; *) s=stage-g1 ;; esac
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(sys.argv[2]+\"\t\"+d[\"worktree_head\"]+\"\t\"+d[\"worktree_clean\"]+\"\t\"+str(d[\"rc\"])+\"\t\"+str(d[\"audit_rc\"])+\"\t\"+d[\"host\"]+\"\t\"+d[\"start_utc\"]+\"\t\"+d[\"command\"])' $A/\$s/b0-1800-calls/\$c/call.json \$c
done")
[ -n "$REC" ] || { echo "FAIL could not read first-run call.json via $H"; exit 1; }
norm() { sed -E 's|--out [^ ]+ |--out <OUT> |'; }
for c in srai jalr sw bge andi sb slt add xori; do
  line=$(printf '%s\n' "$REC" | awk -F'\t' -v c=$c '$1==c')
  first=$(printf '%s' "$line" | cut -f8-)
  meta=$(printf '%s' "$line" | cut -f2-7 | tr '\t' ' ')
  got=$(ZB0_DRY=1 bash "$Z" b $c 1800)
  fo=$(printf '%s' "$first" | sed -E 's|.*--out ([^ ]+) .*|\1|'); go=$(printf '%s' "$got" | sed -E 's|.*--out ([^ ]+) .*|\1|')
  ok=1
  [ "$(printf '%s' "$first" | norm)" == "$(printf '%s' "$got" | norm)" ] || ok=0
  [ "$fo" == "$A/$(first_area $c)/b0-1800/serv_insn_$c" ] || ok=0
  [ "$go" == "$A/stage-z/b0-1800-r2/serv_insn_$c" ] || ok=0
  case "$meta" in "55e063328659f0febdbf3eacd6c760fe1282d6b5 yes 0 0 "*) ;; *) ok=0 ;; esac
  if [ $ok = 1 ]; then echo "ok   same-command $c  first[$meta] out $fo -> $go"
  else echo "FAIL same-command $c"; echo " first $first"; echo " got   $got"; echo " meta  $meta"; FAIL=1; fi
done
# 2. the CMD= line (recorded in call.json) renders the same string as the dry print
for c in srai andi; do
  want=$(ZB0_DRY=1 bash "$Z" b $c 1800)
  got=$(CASE=$c S=1800 WT=$FP/worktrees/boundary-rfram-20261201 G=$A/stage-z CIV_WORKSPACE_ROOT=$FP \
        CIV_CILL_EXP=$FP/references/cill-exp OUT=$A/stage-z/b0-1800-r2/serv_insn_$c \
        bash -c "$(grep -m1 '^  CMD=' "$Z"); echo \"\$CMD\"")
  if [ "$got" == "$want" ]; then echo "ok   CMD line = dry print ($c)"; else echo "FAIL CMD line ($c): $got"; FAIL=1; fi
done
# 3. refusals (rc 2), nothing created
for bad in "b srai 3600" "b srai 900" "b srai" "b add 1800" "b xori 1800" "b lw 1800" "x srai 1800"; do
  out=$(bash "$Z" $bad 2>&1); rc=$?
  if [ $rc -eq 2 ]; then echo "ok   refused [$bad]: $out"; else echo "FAIL not refused [$bad] rc=$rc"; FAIL=1; fi
done
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
sed "s|^FP=.*|FP=$TMP/fp|" "$Z" > "$TMP/z.sh"
mkdir -p "$TMP/fp/artifacts/boundary-rfram-20261201/stage-z/b0-1800-r2-calls/sw"
echo "earlier launch" > "$TMP/fp/artifacts/boundary-rfram-20261201/stage-z/b0-1800-r2-calls/sw/call.started"
out=$(bash "$TMP/z.sh" b sw 1800 3 2>&1); rc=$?
if [ $rc -eq 3 ] && [ "$(cat "$TMP/fp/artifacts/boundary-rfram-20261201/stage-z/b0-1800-r2-calls/sw/call.started")" == "earlier launch" ]
then echo "ok   second launch refused (rc 3): $out"; else echo "FAIL second launch rc=$rc: $out"; FAIL=1; fi
out=$(bash "$TMP/z.sh" b bge 1800 3 2>/dev/null); rc=$?
if [ $rc -eq 4 ] && [ ! -e "$TMP/fp/artifacts/boundary-rfram-20261201/stage-z/b0-1800-r2-calls/bge/call.started" ]
then echo "ok   wrong worktree HEAD refused before call.started (rc 4): $out"; else echo "FAIL HEAD guard rc=$rc: $out"; FAIL=1; fi
diff -u "$U" "$Z" > "$T/zb0run.diff"; echo "diff lines vs ub0run.sh: $(wc -l < "$T/zb0run.diff" | tr -d ' ')"
[ $FAIL = 0 ] && echo "ALL OK" || { echo "FAILED"; exit 1; }
