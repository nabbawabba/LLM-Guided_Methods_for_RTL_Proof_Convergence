#!/usr/bin/env python3
"""Stage AR dispatcher (client side; no model call). stage-ar/PROTOCOL.md. Copy of stage-ar/dispatch-ar.py with AR paths,
at most 2 live runs, gate at most 7 before a launch (never above 8 after it), and a host preference.

Loop: ask the server which runs are ready (`ar_server.py ready` builds the scripts whose inputs are complete: Part C,
Part B, then Part A re-certifications chained per target and the Part A finals), and launch them in that priority
order while fewer than 2 Stage AR runs are live, the shared gate holds at most 7 slots (so that a launch never makes
it exceed 8) and the least-loaded host (load + 8 per own live run) has 1-minute load <= 24. Each run is
`setsid nohup bash $AR/tools/arcall.sh <id>` detached on the server in its own session (stdin /dev/null, output to a
file); the launching ssh returns at once. Resumable: arcall.sh refuses a second launch of a tag; live runs are re-read
from the server call files. Never touches other stages. Log stage-ar/dispatch-ar.log.

  python3 -B stage-ar/dispatch-ar.py --all [--dry]
  python3 -B stage-ar/dispatch-ar.py            (no argument: prints this help, launches nothing)
"""
import json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
AR = FP + "/artifacts/boundary-rfram-20261201/stage-ar"
HOSTS = ["eda-1", "eda-2", "eda-3", "eda-4"]
STATE_HOST = "eda-3"
GATE_MAX, LOAD_MAX, MAX_LIVE, POLL, BOUND = 7, 24.0, 2, 20, 8 * 3600
ENV = dict(os.environ, PATH=os.path.join(ROOT, "stage-z/bin") + ":" + os.environ.get("PATH", ""))
LOG = os.path.join(ROOT, "stage-ar", "dispatch-ar.log")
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


def jasper(h):
    o = ssh(h, "ps -eo comm | grep -c '^jg_console$' || true")
    return int(o) if o.isdigit() else 0


def calls():
    """{tag-without-prefix: 'running'|'ended'} from the server call files."""
    names = ssh(STATE_HOST, "ls %s/calls 2>/dev/null" % AR).split()
    st = {}
    for n in names:
        if n.endswith(".call.started"):
            st.setdefault(n[3:-len(".call.started")], "running")
        if n.endswith(".call.json"):
            st[n[3:-len(".call.json")]] = "ended"
    return st


def ready():
    o = ssh(STATE_HOST, "python3 -I %s/tools/ar_server.py %s" % (AR, "plan" if DRY else "ready"), timeout=240)
    try:
        return json.loads(o.splitlines()[-1])["ready"]
    except (ValueError, IndexError, KeyError):
        log("ready query failed: %r" % o[-300:])
        return None


def main(argv=None):
    global DRY
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help") or "--all" not in argv:
        print(__doc__)
        return 0
    DRY = "--dry" in argv
    t_end, where, tried = time.time() + BOUND, {}, set()
    log("start dry=%s" % DRY)
    idle = 0
    while time.time() < t_end:
        st = calls()
        live = [r for r, s in st.items() if s == "running"]
        for r in list(where):
            if st.get(r) == "ended":
                log("ended %s on %s" % (r, where.pop(r)))
        live = sorted(set(live) | set(where))  # a just-launched run counts as live before its call.started appears
        rd = ready()
        if rd is None:
            time.sleep(POLL)
            continue
        todo = [r for r in rd if r not in st and r not in tried]
        for r in [r for r in tried if r not in st and r in where]:
            log("REFUSED %s on %s: no call.started after launch (see $AR/logs/%s.call.out); not retried"
                % (r, where.pop(r), r))
        if not todo and not live:
            idle += 1
            if idle >= 2:
                break
            time.sleep(POLL)
            continue
        idle = 0
        if todo and len(live) < MAX_LIVE:
            g = gate()
            ld = {h: load(h) for h in HOSTS}
            # prefer a host without other stages' Jasper sessions (counted from the gate's slot files is not possible
            # per host, so count jasper processes on the host minus our own live runs there): +16 if it has any
            jp = {h: jasper(h) for h in HOSTS}
            own = {h: sum(1 for r in live if where.get(r) == h) for h in HOSTS}
            eff = {h: ld[h] + 8 * own[h] + (16 if jp[h] - own[h] > 0 else 0) for h in HOSTS}
            h = min(HOSTS, key=eff.get)
            ok = g <= GATE_MAX and ld[h] <= LOAD_MAX
            if DRY:
                log("dry: ready=%s next=%s host=%s gate=%s loads=%s -> %s" % (rd, todo[0], h, g, ld,
                                                                             "would launch" if ok else "would wait"))
                log("dispatcher finished (dry run: nothing launched, nothing written)")
                return 0
            if ok:
                r = todo[0]
                ssh(h, "mkdir -p %s/logs; cd /; setsid nohup bash %s/tools/arcall.sh %s </dev/null >%s/logs/%s.call.out "
                       "2>&1 &" % (AR, AR, r, AR, r), timeout=60)
                where[r] = h
                tried.add(r)
                log("launched %s on %s gate=%s load=%s live=%d jasper_procs=%s" % (r, h, g, ld[h], len(live) + 1, jp))
                time.sleep(5)
                continue
            log("waiting: gate=%s loads=%s" % (g, ld))
        time.sleep(POLL)
    log("dispatcher finished; calls=%s" % sorted(calls().items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
