#!/usr/bin/env python3
"""Stage AQ dispatcher (client side): launch orchestration only, modelled on stage-ag / stage-ak (BH global cells only).
MODEL CALLS happen inside each launched cell driver (its helper rounds); the dispatcher itself makes none.

Each cell is ONE local driver, `python3 -B stage-aq/tools/aq_g.py run --root <case>-<d> --host A`, started in its own
session (start_new_session, stdin /dev/null, the stage-z keep-alive ssh shim first on PATH), so stopping this process
never stops a driver. Never stop it while it owns running drivers. It never touches other stages' processes or files.

Cells, in launch order: bge-11 jalr-8 bge-12 jalr-9 bge-13 sw-8 add-8 (ids aq-g-<root>; jalr driven by RD).
Before a launch (zero model, zero Jasper): aq_g.py stage, preflight --host A, probe-g, probe-q for the root.
Launch rule: shared gate count (ls -a $FP/.jasper-run-slots | grep -vc '^\\.') <= 7 (it counts every project session,
other stages included); fewer than 3 Stage AQ cells in flight; host A = the least loaded of eda-1..4 with 1-minute load
<= 24, counting 8 per Stage AQ cell already live on it, and at most 2 live Stage AQ cells per host. Each cell runs its
Jasper calls one at a time with 8 engine jobs (one session per live cell).
After a cell's driver exits: aq_g.py attrib / report and tools/aq_audit.py (zero model, zero Jasper).
Resumable: a cell whose root was dispatched (stage-aq/tools-global/roots/<root>/DISPATCHED.json) or whose cell
directory exists is never relaunched; a live driver recorded in stage-aq/state/<root>.json is adopted only if that pid
is alive AND its command line is that driver's (`ps -p <pid> -o command=`, a single local pid: no pattern search, so
the check can never match its own command). No server record is parsed for the end of a call.
Log stage-aq/dispatch-aq.log, one line per event; the last line contains 'dispatcher finished'.

  python3 -B stage-aq/dispatch-aq.py --all [--dry]          # all seven cells in launch order
  python3 -B stage-aq/dispatch-aq.py bge-11 jalr-8 [--dry]  # the listed cells, in that order
  python3 -B stage-aq/dispatch-aq.py                        # (no argument) prints this help; launches nothing
"""
import argparse, json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
ORDER = ["bge-11", "jalr-8", "bge-12", "jalr-9", "bge-13", "sw-8", "add-8"]
HOSTS = ["eda-1", "eda-2", "eda-3", "eda-4"]
GATE_MAX, LOAD_MAX, MAX_CELLS, PER_HOST, POLL, BOUND = 7, 24.0, 3, 2, 30, 10 * 3600
ENV = dict(os.environ, PATH=os.path.join(ROOT, "stage-z/bin") + ":" + os.environ.get("PATH", ""))
LOG, STATE, LOGS = "stage-aq/dispatch-aq.log", "stage-aq/state", "stage-aq/logs"
G, AUDIT = "stage-aq/tools/aq_g.py", "stage-aq/tools/aq_audit.py"
DRY = False


def log(m):
    line = time.strftime("%Y-%m-%dT%H:%M:%S%z") + " " + m
    if not DRY:
        with open(LOG, "a") as f:
            f.write(line + "\n")
    print(line, flush=True)


def ssh(h, cmd, timeout=40):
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


def run(argv, out):
    with open(out, "w") as f:
        return subprocess.run(argv, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=ENV).returncode


def driver_argv(root, host):
    return ["python3", "-B", G, "run", "--root", root, "--host", host]


def driver_alive(pid, root, procs):
    """Our own child: Popen.poll. An adopted pid: alive AND its command line is this root's driver."""
    if pid in procs:
        return procs[pid].poll() is None
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        cmd = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True,
                             timeout=20).stdout.strip()
    except Exception:
        return True                                    # cannot tell: keep it live (never relaunched either way)
    return ("aq_g.py run --root %s " % root) in cmd + " "


def launched(root):
    return os.path.exists("stage-aq/tools-global/roots/%s/DISPATCHED.json" % root) or \
        os.path.isdir("stage-aq/tools-global/roots/%s/client/cells/aq-g-%s" % (root, root))


def audits(root):
    r1 = run(["python3", "-B", G, "attrib", "--root", root], "%s/g-attrib-%s.json" % (LOGS, root))
    r2 = run(["python3", "-B", G, "report", "--root", root], "%s/g-report-%s.json" % (LOGS, root))
    r3 = run(["python3", "-B", AUDIT, "--root", root], "%s/aq-audit-%s.json" % (LOGS, root))
    log("audits %s: attrib rc=%s report rc=%s aq_audit rc=%s" % (root, r1, r2, r3))


def choose(live):
    ld = {h: load(h) for h in HOSTS}
    on = {h: sum(1 for t in live.values() if t["host"] == h) for h in HOSTS}
    eff = {h: ld[h] + 8 * on[h] for h in HOSTS}
    ok = sorted([h for h in HOSTS if ld[h] <= LOAD_MAX and eff[h] <= LOAD_MAX + 8 and on[h] < PER_HOST], key=eff.get)
    return (ok[0] if ok else None), ld, on


def main(argv=None):
    global DRY
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cells", nargs="*", metavar="CELL", help="cells in launch order, from %s" % ORDER)
    p.add_argument("--all", action="store_true", help="all cells in the order %s" % ORDER)
    p.add_argument("--dry", action="store_true", help="read gate and loads, print the next launch; launch and write nothing")
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        p.print_help()
        return 0
    a = p.parse_args(argv)
    DRY = a.dry
    if a.all == bool(a.cells):
        p.error("give either --all or a list of cells, not both or neither")
    cells = ORDER if a.all else a.cells
    if set(cells) - set(ORDER):
        p.error("unknown cell(s) %s; choose from %s" % (sorted(set(cells) - set(ORDER)), ORDER))
    if len(set(cells)) != len(cells):
        p.error("a cell is listed twice")
    if not DRY:
        os.makedirs(STATE, exist_ok=True)
        os.makedirs(LOGS, exist_ok=True)
    pidf = STATE + "/dispatcher.pid"
    if os.path.exists(pidf):
        try:
            old = int(open(pidf).read().split()[0])
        except (ValueError, IndexError):
            old = None
        if old and old != os.getpid():
            try:
                os.kill(old, 0)
                cmd = subprocess.run(["ps", "-p", str(old), "-o", "command="], capture_output=True, text=True).stdout
            except OSError:
                cmd = ""
            if "dispatch-aq.py" in cmd:
                sys.exit("another Stage AQ dispatcher is live (pid %s)" % old)
    if not DRY:
        open(pidf, "w").write("%d %s\n" % (os.getpid(), time.strftime("%Y-%m-%dT%H:%M:%S%z")))
    live, procs = {}, {}
    for r in ORDER:                                     # adopt live drivers of every launched Stage AQ cell
        sp = "%s/%s.json" % (STATE, r)
        if launched(r) and os.path.exists(sp):
            t = json.load(open(sp))
            if driver_alive(t["pid"], r, procs):
                live[r] = t
                log("adopted %s pid=%s host=%s" % (r, t["pid"], t["host"]))
    todo = [r for r in cells if not launched(r)]
    log("start cells=%s todo=%s live=%s dry=%s" % (cells, todo, sorted(live), DRY))
    if DRY:
        g = gate()
        A, ld, on = choose(live)
        log("dry: gate=%s loads=%s aq_cells_per_host=%s next=%s host=%s rule(gate<=%d, load<=%.0f, cells<%d, "
            "per-host<%d) -> %s" % (g, ld, on, todo[:1], A, GATE_MAX, LOAD_MAX, MAX_CELLS, PER_HOST,
                                    "would launch" if todo and A and g <= GATE_MAX and len(live) < MAX_CELLS
                                    else "would wait"))
        if todo and A:
            log("dry: driver: %s" % " ".join(driver_argv(todo[0], A)))
        log("dispatcher finished (dry run: nothing launched, nothing written)")
        return 0
    tries = {}
    t_end = time.time() + BOUND
    while time.time() < t_end and (todo or live):
        for r in list(live):
            t = live[r]
            if not driver_alive(t["pid"], r, procs):
                rc = procs[t["pid"]].returncode if t["pid"] in procs else None
                t["ended_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                t["rc"] = rc
                json.dump(t, open("%s/%s.json" % (STATE, r), "w"), indent=1)
                del live[r]
                log("ended %s rc=%s" % (r, rc))
                audits(r)
                log("finished cell %s" % r)
        if todo and len(live) < MAX_CELLS:
            g = gate()
            if g <= GATE_MAX:
                A, ld, on = choose(live)
                if A:
                    r, n = todo[0], tries.get(todo[0], 0)
                    rcs = [run(["python3", "-B", G, "stage", "--root", r], "%s/pre-stage-%s-%d.json" % (LOGS, r, n)),
                           run(["python3", "-B", G, "preflight", "--root", r, "--host", A],
                               "%s/pre-g-%s-%d.json" % (LOGS, r, n)),
                           run(["python3", "-B", G, "probe-g", "--root", r, "--host", A],
                               "%s/pre-pg-%s-%d.json" % (LOGS, r, n)),
                           run(["python3", "-B", G, "probe-q", "--root", r, "--host", A],
                               "%s/pre-pq-%s-%d.json" % (LOGS, r, n))]
                    if any(rcs):
                        tries[r] = n + 1
                        log("preflight %s host=%s rcs=%s (try %d)" % (r, A, rcs, tries[r]))
                        if tries[r] >= 6:
                            todo.pop(0)
                            log("%s NOT launched after six refused preflights" % r)
                    elif gate() > GATE_MAX:
                        log("gate rose above %d during preflight; waiting" % GATE_MAX)
                    elif launched(r):
                        todo.pop(0)
                        log("%s already dispatched (record present); not relaunched" % r)
                    else:
                        todo.pop(0)
                        g2 = gate()
                        pr = subprocess.Popen(driver_argv(r, A), start_new_session=True, stdin=subprocess.DEVNULL,
                                              env=ENV, stdout=open("%s/aq-global-%s.log" % (LOGS, r), "w"),
                                              stderr=subprocess.STDOUT)
                        procs[pr.pid] = pr
                        t = {"root": r, "host": A, "pid": pr.pid, "gate": g2, "loads": ld, "aq_cells_per_host": on,
                             "argv": driver_argv(r, A), "launched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
                        live[r] = t
                        json.dump(t, open("%s/%s.json" % (STATE, r), "w"), indent=1)
                        time.sleep(60)
                        log("launched cell %s host=%s gate=%s loads=%s alive=%s" % (r, A, g2, ld, pr.poll() is None))
                        continue
        time.sleep(POLL)
    log("dispatcher finished; not launched=%s; still live=%s" % (todo, sorted(live)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
