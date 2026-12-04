#!/bin/bash
# Stage U B0 wrapper test (local, zero Jasper): for the six existing cases at 3600 s, the command ub0run.sh would run is
# byte-identical to Stage N nb0run.sh's command with only the area stage-n -> stage-u; at 1800 s only --seconds and
# the b0-<S> path differ. Also: nb0run.sh is the audited bytes; new cases render; bad inputs are refused.
set -u
T=$(cd "$(dirname "$0")" && pwd); N=$T/../../stage-n/tools/nb0run.sh
echo "nb0run.sh sha256 $(shasum -a 256 "$N" | cut -d' ' -f1)"
FAIL=0
expect() {  # the CMD line of nb0run.sh, evaluated with its own variables, then stage-n -> stage-u, 3600 -> $2
  local CASE=$1 FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
  case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
  local WT=$FP/worktrees/boundary-rfram-20261201 G=$FP/artifacts/boundary-rfram-20261201/stage-n
  local CIV_WORKSPACE_ROOT=$FP CIV_CILL_EXP=$FP/references/cill-exp
  local OUT=$G/b0-3600/serv_insn_$CASE
  local line; line=$(grep -m1 '^  CMD=' "$N"); eval "${line# }"
  echo "$CMD" | sed "s|/stage-n/|/stage-u/|; s|/b0-3600/|/b0-$2/|; s|--seconds 3600 |--seconds $2 |"
}
for S in 3600 1800; do
  for c in add xori srai jalr bge sw andi sb slt; do
    got=$(UB0_DRY=1 bash "$T/ub0run.sh" b $c $S); want=$(expect $c $S)
    if [ "$got" == "$want" ]; then echo "ok   $S $c"; else echo "FAIL $S $c"; echo " got  $got"; echo " want $want"; FAIL=1; fi
  done
done
for bad in "b add 3600" "b andi 900" "x andi 3600" "b lw 3600"; do
  out=$(bash "$T/ub0run.sh" $bad 2>&1); rc=$?
  if [ $rc -eq 2 ]; then echo "ok   refused [$bad]: $out"; else echo "FAIL not refused [$bad] rc=$rc"; FAIL=1; fi
done
diff -u "$N" "$T/ub0run.sh" > "$T/ub0run.diff"; echo "diff lines: $(wc -l < "$T/ub0run.diff")"
[ $FAIL = 0 ] && echo "ALL OK" || { echo "FAILED"; exit 1; }
