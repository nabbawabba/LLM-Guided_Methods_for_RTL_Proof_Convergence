#!/usr/bin/env python3
"""Stage AP no-model Jasper launcher (client side). NO MODEL CALL.

Launches the given Stage AP runs (runs/<id>/plan.json already written on the server by ap_server.py) one by one:
at most 2 Stage AP runs live, never when the shared gate already holds 9 or more slots (so a launch never takes the
project above 9 of the 10), least-loaded of eda-1..4 with 1-minute load <= 24. Each run is
`setsid nohup bash $AP/tools/apcall.sh <id>` detached on the server (stdin /dev/null, output to a file), so a dropped
ssh never stops it; apcall.sh refuses a second launch of an id. State is re-read from the server call files.
Log stage-ap/jasper-ap.log; the last line contains 'launcher finished'.

  python3 -B stage-ap/jasper-ap.py R1-add-5 R1-xori-5 ...     (or --prefix R1- / --prefix P3-)
  python3 -B stage-ap/jasper-ap.py --prefix P3- --dry
"""
import os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
AP = FP + "/artifacts/boundary-rfram-20261201/stage-ap"
HOSTS = ["eda-1", "eda-2", "eda-3", "eda-4"]
STATE_HOST = "eda-3"
GATE_MAX_AT_LAUNCH, LOAD_MAX, MAX_LIVE, POLL, BOUND = 8, 24.0, 2, 10, 3 * 3600
ENV = dict(os.environ, PATH=os.path.join(ROOT, "stage-z/bin") + ":" + os.environ.get("PATH", ""))
LOG = os.path.join(ROOT, "stage-ap", "jasper-ap.log")
DRY = False


def log(m):
    line = time.strftime("%Y-%m-%dT%H:%M:%S%z") + " " + m
    if not DRY:
        with open(LOG, "a") as f:
            f.write(line + "\n")
    print(line, flush=True)


def ssh(h, cmd, timeout=90):
    try:
        return subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", h, cmd], env=ENV,
                              capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL).stdout.strip()
    except Exception:
        return ""


def gate():
    for h in HOSTS:
        o = ssh(h, "ls -a %s/.jasper-run-slots | grep -vc '^\\.'" % FP)
        if o.isdigit():
            return int(o)
    return 99


def load(h):
    try:
        return float(ssh(h, "cut -d' ' -f1 /proc/loadavg"))
    except ValueError:
        return 999.0


def calls():
    st = {}
    for n in ssh(STATE_HOST, "ls %s/calls 2>/dev/null" % AP).split():
        if n.endswith(".call.started"):
            st.setdefault(n[:-len(".call.started")], "running")
        if n.endswith(".call.json"):
            st[n[:-len(".call.json")]] = "ended"
    return st


def main(argv):
    global DRY
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    DRY = "--dry" in argv
    argv = [a for a in argv if a != "--dry"]
    if argv[0] == "--prefix":
        ids = sorted(x for x in ssh(STATE_HOST, "ls %s/runs" % AP).split() if x.startswith(argv[1]))
    else:
        ids = argv
    log("start ids=%s dry=%s" % (ids, DRY))
    where, tried, t_end = {}, set(), time.time() + BOUND
    while time.time() < t_end:
        st = calls()
        live = [r for r in ids if st.get(r) == "running"]
        for r in list(where):
            if st.get(r) == "ended":
                log("ended %s on %s" % (r, where.pop(r)))
        todo = [r for r in ids if r not in st and r not in tried]
        for r in [r for r in tried if r not in st and r in where]:
            log("REFUSED %s on %s: no call.started after launch (see $AP/logs/%s.call.out); not retried"
                % (r, where.pop(r), r))
        if not todo and not live:
            break
        if todo and len(live) < MAX_LIVE:
            g = gate()
            ld = {h: load(h) for h in HOSTS}
            eff = {h: ld[h] + 8 * sum(1 for r in live if where.get(r) == h) for h in HOSTS}
            h = min(HOSTS, key=eff.get)
            ok = g <= GATE_MAX_AT_LAUNCH and ld[h] <= LOAD_MAX
            if DRY:
                log("dry: next=%s host=%s gate=%s loads=%s -> %s" % (todo[0], h, g, ld, "would launch" if ok
                                                                       else "would wait"))
                log("launcher finished (dry run: nothing launched)")
                return 0
            if ok:
                r = todo[0]
                ssh(h, "mkdir -p %s/logs; cd /; setsid nohup bash %s/tools/apcall.sh %s </dev/null >%s/logs/%s.call.out "
                       "2>&1 &" % (AP, AP, r, AP, r), timeout=60)
                where[r] = h
                tried.add(r)
                log("launched %s on %s gate=%s load=%s live=%d" % (r, h, g, ld[h], len(live) + 1))
                time.sleep(5)
                continue
            log("waiting: gate=%s loads=%s" % (g, ld))
        time.sleep(POLL)
    log("launcher finished; calls=%s" % sorted((r, s) for r, s in calls().items() if r in ids))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
