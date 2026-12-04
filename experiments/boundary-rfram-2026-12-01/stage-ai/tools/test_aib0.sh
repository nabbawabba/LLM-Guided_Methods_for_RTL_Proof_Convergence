#!/bin/bash
# Stage AI B0 wrapper test (zero Jasper, zero model). Usage: bash test_aib0.sh [eda-N]   (default eda-2; ssh read-only)
# 1. For each of the nine cases, the dry-mode command of aib0run.sh is byte-identical, except --out, to the command
#    recorded in the first run's call.json (stage-g1 or stage-u b0-1800-calls/<case>) and, where it exists as a stock
#    nominal-1,800 s call, the second run's (stage-z b0-1800-r2-calls/<case>; XORI: stage-t calls/xori-1800-rep).
#    The recorded worktree HEAD / clean / rc / audit_rc must be 55e06332 / yes / 0 / 0.
# 2. The script's own CMD= line (what call.json records) renders the same string as the dry print.
# 3. Refusals: bad seconds, bad case, bad kind (rc 2); a second launch (rc 3, call.started untouched) and a wrong
#    worktree HEAD (rc 4, no call.started), both on a scratch copy whose FP points to a temp directory.
# 4. diff against stage-z zb0run.sh -> aib0run.diff.
set -u
H=${1:-eda-2}
T=$(cd "$(dirname "$0")" && pwd); S=$T/aib0run.sh; Z=$T/../../stage-z/tools/zb0run.sh
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}; A=$FP/artifacts/boundary-rfram-20261201
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
echo "test run $(date '+%Y-%m-%d %H:%M:%S %Z') host=$H"
echo "aib0run.sh sha256 $(shasum -a 256 "$S" | cut -d' ' -f1)"
echo "zb0run.sh  sha256 $(shasum -a 256 "$Z" | cut -d' ' -f1)"
FAIL=0
REC=$(ssh -o BatchMode=yes -o ConnectTimeout=20 "$H" "for c in add xori srai jalr sw bge andi sb slt; do
  case \$c in andi|sb|slt) s=stage-u ;; *) s=stage-g1 ;; esac
  for p in first:$A/\$s/b0-1800-calls/\$c second:$A/stage-z/b0-1800-r2-calls/\$c secondT:$A/stage-t/calls/\$c-1800-rep; do
    r=\${p%%:*}; f=\${p#*:}/call.json
    [ -f \$f ] && python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(sys.argv[2]+\"\t\"+sys.argv[3]+\"\t\"+d[\"worktree_head\"]+\" \"+d.get(\"worktree_clean\",\"?\")+\" \"+str(d[\"rc\"])+\" \"+str(d[\"audit_rc\"])+\"\t\"+d[\"command\"])' \$f \$c \$r
  done
done")
[ -n "$REC" ] || { echo "FAIL could not read earlier call.json via $H"; exit 1; }
norm() { sed -E 's|--out [^ ]+ |--out <OUT> |'; }
for c in add xori srai jalr sw bge andi sb slt; do
  got=$(AIB0_DRY=1 bash "$S" b $c 1800)
  go=$(printf '%s' "$got" | sed -E 's|.*--out ([^ ]+) .*|\1|')
  [ "$go" == "$A/stage-ai/b0-1800-r3/serv_insn_$c" ] || { echo "FAIL out path $c: $go"; FAIL=1; }
  n=0
  while IFS=$'\t' read -r cc run meta cmd; do
    [ "$cc" == "$c" ] || continue
    n=$((n+1))
    if [ "$(printf '%s' "$cmd" | norm)" == "$(printf '%s' "$got" | norm)" ] && \
       case "$meta" in "55e063328659f0febdbf3eacd6c760fe1282d6b5 yes 0 0"|"55e063328659f0febdbf3eacd6c760fe1282d6b5 ? 0 0") true ;; *) false ;; esac
    then echo "ok   same-command $c vs $run [$meta]"
    else echo "FAIL same-command $c vs $run"; echo " rec $cmd"; echo " got $got"; echo " meta $meta"; FAIL=1; fi
  done <<< "$REC"
  [ $n -ge 1 ] || { echo "FAIL no earlier record for $c"; FAIL=1; }
done
for c in srai add; do
  want=$(AIB0_DRY=1 bash "$S" b $c 1800)
  got=$(CASE=$c S=1800 WT=$FP/worktrees/boundary-rfram-20261201 G=$A/stage-ai CIV_WORKSPACE_ROOT=$FP \
        CIV_CILL_EXP=$FP/references/cill-exp OUT=$A/stage-ai/b0-1800-r3/serv_insn_$c \
        bash -c "$(grep -m1 '^  CMD=' "$S"); echo \"\$CMD\"")
  if [ "$got" == "$want" ]; then echo "ok   CMD line = dry print ($c)"; else echo "FAIL CMD line ($c): $got"; FAIL=1; fi
done
for bad in "b srai 3600" "b srai 900" "b srai" "b lw 1800" "x srai 1800"; do
  out=$(bash "$S" $bad 2>&1); rc=$?
  if [ $rc -eq 2 ]; then echo "ok   refused [$bad]: $out"; else echo "FAIL not refused [$bad] rc=$rc"; FAIL=1; fi
done
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
sed "s|^FP=.*|FP=$TMP/fp|" "$S" > "$TMP/s.sh"
mkdir -p "$TMP/fp/artifacts/boundary-rfram-20261201/stage-ai/b0-1800-r3-calls/sw"
echo "earlier launch" > "$TMP/fp/artifacts/boundary-rfram-20261201/stage-ai/b0-1800-r3-calls/sw/call.started"
out=$(bash "$TMP/s.sh" b sw 1800 3 2>&1); rc=$?
if [ $rc -eq 3 ] && [ "$(cat "$TMP/fp/artifacts/boundary-rfram-20261201/stage-ai/b0-1800-r3-calls/sw/call.started")" == "earlier launch" ]
then echo "ok   second launch refused (rc 3): $out"; else echo "FAIL second launch rc=$rc: $out"; FAIL=1; fi
out=$(bash "$TMP/s.sh" b add 1800 3 2>/dev/null); rc=$?
if [ $rc -eq 4 ] && [ ! -e "$TMP/fp/artifacts/boundary-rfram-20261201/stage-ai/b0-1800-r3-calls/add/call.started" ]
then echo "ok   wrong worktree HEAD refused before call.started (rc 4): $out"; else echo "FAIL HEAD guard rc=$rc: $out"; FAIL=1; fi
diff -u "$Z" "$S" > "$T/aib0run.diff"; echo "diff lines vs zb0run.sh: $(wc -l < "$T/aib0run.diff" | tr -d ' ')"
[ $FAIL = 0 ] && echo "ALL OK" || { echo "FAILED"; exit 1; }
