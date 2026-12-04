#!/bin/bash
# Stage AA detached driver (client side; bash 3.2 compatible). No model call anywhere.
# Works through the queue in stage-aa/preflight/inventory.json (same bytes as $AA/inventory.json on the server):
# every item is one stored final script, run once and unchanged by stage-t t2run.sh (byte copy in $AA/tools),
# 8 jobs, watchdog = the stored final's watchdog; BH (connected) items also get the read-only t4watch.py sidecar.
#
# Usage: aadriver.sh [--max-live N (default 5)] [--dry]
#   --dry: print queue order and the exact remote commands, probe gate/load once (read only), launch nothing.
# Launch rule (checked before every launch): `ls -a` of the gate shows < 9 entries, own live runs < max-live,
# chosen host = least effective load (loadavg1 + 8 x own live runs there) among hosts with loadavg1 <= 32,
# script sha256 on the server equals the inventory, no <tag>.call.started on the server, no local launch marker.
# Each run and watcher starts in its own session (setsid nohup) so stopping this driver never stops a run.
# Exits when every item is launched or refused and no own run is live on any host.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
L=$(cd "$HERE/.." && pwd)                 # stage-aa
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
AA=$FP/artifacts/boundary-rfram-20261201/stage-aa
GATE=$FP/.jasper-run-slots
INV="$L/preflight/inventory.json"
STATE="$L/state"
SSH="ssh -n -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=15 -o ServerAliveCountMax=4"
HOSTS="eda-1 eda-2 eda-3 eda-4"
MAXLIVE=5; GATEMAX=9; LOADMAX=32; POLL=60; DRY=0
OWNPAT='[s]tage-aa/tools/t2run.sh'
while [ $# -gt 0 ]; do
  case $1 in
    --max-live) MAXLIVE=$2; shift 2;;
    --dry) DRY=1; shift;;
    *) echo "unknown argument $1"; exit 2;;
  esac
done
log() { echo "$(date '+%Y-%m-%dT%H:%M:%S%z') $*"; }

QUEUE=$(python3 -I - "$INV" <<'EOF'
import json, sys
d = json.load(open(sys.argv[1]))
for q in d["queue"]:
    print("\t".join([q["tag"], q["script"], q["script_sha256"], str(q["limit"]), str(q["watchdog"]),
                     "watch" if q["watch"] else "-"]))
EOF
) || { log "cannot read $INV"; exit 2; }
NQ=$(printf '%s\n' "$QUEUE" | grep -c .)

cmd_watch() { echo "cd /; setsid nohup python3 -I $AA/tools/t4watch.py $2 $AA/calls/$1.watch.jsonl $(($3 + 360)) </dev/null >$AA/logs/$1.watch.log 2>&1 &"; }
cmd_run()   { echo "cd /; setsid nohup bash $AA/tools/t2run.sh $AA/calls $1 $2 $3 $4 stage-aa-$1 </dev/null >$AA/logs/$1.nohup.log 2>&1 &"; }

own_on()  { $SSH $1 "pgrep -u \$(id -u) -f '$OWNPAT' | wc -l" 2>/dev/null | tr -d ' ' || true; }
load_of() { $SSH $1 "cut -d' ' -f1 /proc/loadavg" 2>/dev/null || true; }
gate_n()  { $SSH $1 "ls -a $GATE | grep -v -x -e . -e .. | wc -l" 2>/dev/null | tr -d ' ' || true; }
isnum()   { case "$1" in ''|*[!0-9.]*) return 1;; *) return 0;; esac; }

# probe: sets TOTAL (own live, 99 if any host unknown), HOST (chosen or empty), DESC
probe() {
  TOTAL=0; HOST=""; DESC=""; local best=999999 x o l eff
  for x in $HOSTS; do
    o=$(own_on $x); l=$(load_of $x)
    DESC="$DESC $x:load=${l:-?},own=${o:-?}"
    if ! isnum "$o" || ! isnum "$l"; then TOTAL=99; continue; fi
    TOTAL=$((TOTAL + o))
    eff=$(awk "BEGIN{print $l + 8 * $o}")
    if awk "BEGIN{exit !($l <= $LOADMAX && $eff < $best)}"; then best=$eff; HOST=$x; fi
  done
}

if [ $DRY = 1 ]; then
  log "DRY driver: $NQ items, max-live $MAXLIVE, gate < $GATEMAX, load <= $LOADMAX; inventory $INV"
  log "inventory sha256 local $(shasum -a 256 "$INV" | cut -c1-64) server $($SSH eda-1 "sha256sum $AA/inventory.json" | cut -c1-64)"
  i=0
  printf '%s\n' "$QUEUE" | while IFS=$'\t' read tag script shav limit wd watch; do
    i=$((i + 1))
    echo "[$i] $tag limit=$limit watchdog=$wd sha256=$shav"
    [ "$watch" = watch ] && echo "    watch: ssh <host> \"$(cmd_watch $tag $script $wd)\""
    echo "    run:   ssh <host> \"$(cmd_run $tag $script $limit $wd)\""
    echo "    t2run executes: cd $FP/worktrees/boundary-rfram-20261201; PYTHONPATH=\$WT/src python3 -m civ.runner --script $script --label stage-aa-$tag --jobs 8 --timeout $wd --workspace-root $FP"
  done
  probe; g=$(gate_n eda-1)
  log "DRY probe (read only): own=$TOTAL gate=${g:-?} chosen=${HOST:-none}$DESC"
  exit 0
fi

mkdir -p "$STATE"
if [ -f "$STATE/driver.pid" ] && kill -0 "$(cat "$STATE/driver.pid")" 2>/dev/null; then
  log "another driver is live (pid $(cat "$STATE/driver.pid")); refusing"; exit 3
fi
echo $$ > "$STATE/driver.pid"
LSHA=$(shasum -a 256 "$INV" | cut -c1-64); RSHA=$($SSH eda-1 "sha256sum $AA/inventory.json" | cut -c1-64)
if [ "$LSHA" != "$RSHA" ]; then log "inventory differs from server copy ($LSHA vs ${RSHA:-?}); refusing"; exit 4; fi
log "driver start pid=$$ items=$NQ max-live=$MAXLIVE gate<$GATEMAX load<=$LOADMAX inventory=$LSHA"

printf '%s\n' "$QUEUE" > "$STATE/queue.tsv"
while IFS=$'\t' read tag script shav limit wd watch <&3; do
  if [ -e "$STATE/$tag.launched" ] || [ -e "$STATE/$tag.refused" ]; then log "skip $tag (already handled by a driver)"; continue; fi
  t=0
  while :; do
    t=$((t + 1))
    probe
    g=99; [ -n "$HOST" ] && g=$(gate_n $HOST); isnum "$g" || g=99
    if [ $TOTAL -ge $MAXLIVE ] || [ "$g" -ge $GATEMAX ] || [ -z "$HOST" ]; then
      [ $((t % 10)) -eq 1 ] && log "wait $tag try=$t own=$TOTAL gate=$g$DESC"
      sleep $POLL; continue
    fi
    break
  done
  h=$HOST
  rsha=$($SSH $h "sha256sum $script" 2>/dev/null | cut -c1-64)
  started=$($SSH $h "ls -a $AA/calls >/dev/null; test -e $AA/calls/$tag.call.started && echo yes || echo no" 2>/dev/null)
  if [ "$rsha" != "$shav" ]; then log "REFUSE $tag: script sha256 ${rsha:-?} != inventory $shav"; : > "$STATE/$tag.refused"; continue; fi
  if [ "$started" != no ]; then log "REFUSE $tag: server call.started exists or unreadable ($started)"; : > "$STATE/$tag.refused"; continue; fi
  ( set -o noclobber; : > "$STATE/$tag.launched" ) 2>/dev/null || { log "REFUSE $tag: local marker exists"; continue; }
  log "launch $tag on $h gate=$g own=$TOTAL$DESC"
  if [ "$watch" = watch ]; then $SSH $h "$(cmd_watch $tag $script $wd)"; fi
  $SSH $h "$(cmd_run $tag $script $limit $wd)"
  echo "$h $(date '+%Y-%m-%dT%H:%M:%S%z')" >> "$STATE/$tag.launched"
  sleep 20
  alive=$($SSH $h "pgrep -u \$(id -u) -f '[s]tage-aa/tools/t2run.sh $AA/calls $tag ' | wc -l" 2>/dev/null | tr -d ' ')
  ex=$($SSH $h "ls -a $AA/calls >/dev/null; cat $AA/calls/$tag.call.started 2>/dev/null")
  wl=""; [ "$watch" = watch ] && wl=" watcher=$($SSH $h "pgrep -u \$(id -u) -f '[s]tage-aa/tools/t4watch.py .* $AA/calls/$tag.watch.jsonl' | wc -l" 2>/dev/null | tr -d ' ')"
  log "confirm $tag host=$h alive=${alive:-?}$wl started=[$ex]"
done 3< "$STATE/queue.tsv"

log "queue empty; waiting for own live runs to end"
t=0
while :; do
  t=$((t + 1)); probe
  if [ $TOTAL -eq 0 ]; then break; fi
  [ $((t % 10)) -eq 1 ] && log "drain own=$TOTAL$DESC"
  sleep $POLL
done
missing=$($SSH eda-1 "cd $AA/calls; ls -a >/dev/null; for f in *.call.started; do b=\${f%.call.started}; test -e \$b.call.json || echo \$b; done" 2>/dev/null | tr '\n' ' ')
[ -n "$missing" ] && log "WARNING started without call.json: $missing"
log "driver done"
rm -f "$STATE/driver.pid"
