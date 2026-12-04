#!/usr/bin/env python3
"""Stage AE dispatcher (client side). Launch orchestration only; the tools run unchanged, every driver in its own session
(start_new_session), so stopping this process never stops a driver. Never stop it while it owns running drivers.

One cell per case, draw 5 (ids ae-g / ae-c / ae-m2c / ae-r / ae-if -<case>-5). A cell = four local drivers:
  global   python3 -B stage-ae/tools/ae_g.py run --root <case>-5 --host A          (MODEL CALLS: helper learning)
  learner  python3 -B stage-ae/tools/ae_con.py learn --case <case> --draw 5 --host B   (MODEL CALLS: rf_ram contracts)
  m2c      python3 -B stage-ae/tools/ae_con.py m2c --case <case> --draw 5 --host B     (no model; M2 final + third final)
  reprove  python3 -B stage-ae/tools/ae_con.py reprove --case <case> --draw 5 --host R (no model; seed re-proof)
with A != B (A, B in eda-2..4, as Stage U/Z) and R the least-loaded host other than A and B (eda-1..4).
Before a launch (zero model, zero Jasper): ae_g.py stage / preflight / probe-u for the root, ae_con.py preflight.
Launch rule: shared gate count (ls -a $FP/.jasper-run-slots | grep -vc '^\\.') <= 4; A, B and R 1-minute load <= 24;
fewer than 2 cells in flight; one global and one learner per host (A not used by a live global, B not by a live
learner). After a cell's four drivers exit: ae_g.py attrib / report and ae_con.py audit (zero model).
ssh through the keep-alive shim (stage-z/bin first on PATH, inherited by every driver).
Resumable: a case whose root was dispatched (roots/<case>-5/DISPATCHED.json) or whose learner cell exists is never
relaunched; its live drivers (stage-ae/state/<case>.json pids) are tracked until they exit.
Log stage-ae/dispatch-ae.log, one line per event; the last line contains 'dispatcher finished'.

  python3 -B stage-ae/dispatch-ae.py [CASE ...] [--dry]
"""
import json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
ALL = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
MODEL_HOSTS = ["eda-2", "eda-3", "eda-4"]
HOSTS = ["eda-1", "eda-2", "eda-3", "eda-4"]
GATE_MAX, LOAD_MAX, MAX_CELLS, POLL, BOUND = 4, 24.0, 2, 30, 14 * 3600
ENV = dict(os.environ, PATH=os.path.join(ROOT, "stage-z/bin") + ":" + os.environ.get("PATH", ""))
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
DRY = "--dry" in sys.argv
CASES = ARGS or ALL
if set(CASES) - set(ALL):
    sys.exit("unknown case(s) %s" % sorted(set(CASES) - set(ALL)))
LOG, STATE, LOGS = "stage-ae/dispatch-ae.log", "stage-ae/state", "stage-ae/logs"
G, C = "stage-ae/tools/ae_g.py", "stage-ae/tools/ae_con.py"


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
    for h in MODEL_HOSTS:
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


def spawn(name, argv):
    return subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL, env=ENV,
                            stdout=open("%s/%s.log" % (LOGS, name), "w"), stderr=subprocess.STDOUT)


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:   # a reaped-or-zombie child of ours: waitpid tells
        done, _ = os.waitpid(pid, os.WNOHANG)
        return done == 0
    except ChildProcessError:
        return True


def launched(c):
    return os.path.exists("stage-ae/tools-global/roots/%s-5/DISPATCHED.json" % c) or \
        os.path.isdir("stage-ae/con/cells/ae-c-%s-5" % c)


def commands(c, A, B, R):
    return {"global": ["python3", "-B", G, "run", "--root", "%s-5" % c, "--host", A],
            "learner": ["python3", "-B", C, "learn", "--case", c, "--draw", "5", "--host", B],
            "m2c": ["python3", "-B", C, "m2c", "--case", c, "--draw", "5", "--host", B],
            "reprove": ["python3", "-B", C, "reprove", "--case", c, "--draw", "5", "--host", R]}


def audits(c, t):
    tag = "%s-5" % c
    r1 = run(["python3", "-B", G, "attrib", "--root", tag], "%s/g-attrib-%s.json" % (LOGS, tag))
    r2 = run(["python3", "-B", G, "report", "--root", tag], "%s/g-report-%s.json" % (LOGS, tag))
    r3 = run(["python3", "-B", C, "audit", "--case", c, "--draw", "5", "--host", t["B"]], "%s/m2c-audit-%s.json" % (LOGS, tag))
    log("audits %s: attrib rc=%s report rc=%s m2c audit rc=%s" % (tag, r1, r2, r3))


def choose(live):
    usedA = {t["A"] for t in live.values()}
    usedB = {t["B"] for t in live.values()}
    ld = {h: load(h) for h in HOSTS}
    for A in sorted([h for h in MODEL_HOSTS if h not in usedA and ld[h] <= LOAD_MAX], key=ld.get):
        cb = sorted([h for h in MODEL_HOSTS if h != A and h not in usedB and ld[h] <= LOAD_MAX], key=ld.get)
        if cb:
            B = cb[0]
            cr = sorted([h for h in HOSTS if h not in (A, B) and ld[h] <= LOAD_MAX], key=ld.get)
            return A, B, (cr[0] if cr else B), ld
    return None, None, None, ld


def main():
    if not DRY:
        os.makedirs(STATE, exist_ok=True)
        os.makedirs(LOGS, exist_ok=True)
    pidf = STATE + "/dispatcher.pid"
    if os.path.exists(pidf):
        try:
            old = int(open(pidf).read().split()[0])
        except (ValueError, IndexError):
            old = None
        if old and old != os.getpid() and alive(old):
            sys.exit("another Stage AE dispatcher is live (pid %s)" % old)
    if not DRY:
        open(pidf, "w").write("%d %s\n" % (os.getpid(), time.strftime("%Y-%m-%dT%H:%M:%S%z")))
    live, procs = {}, {}
    for c in CASES:                                          # resume: adopt live drivers of launched cases
        sp = "%s/%s.json" % (STATE, c)
        if launched(c) and os.path.exists(sp):
            t = json.load(open(sp))
            if any(alive(p) for p in t["pids"].values()):
                live[c] = t
                log("adopted %s-5 pids=%s" % (c, t["pids"]))
    todo = [c for c in CASES if not launched(c)]
    log("start cases=%s todo=%s live=%s dry=%s" % (CASES, todo, sorted(live), DRY))
    if DRY:
        g = gate()
        A, B, R, ld = choose(live)
        log("dry: gate=%s loads=%s next=%s hosts A=%s B=%s R=%s rule(gate<=%d, load<=%.0f, cells<%d) -> %s" % (
            g, ld, todo[:1], A, B, R, GATE_MAX, LOAD_MAX, MAX_CELLS,
            "would launch" if todo and A and g <= GATE_MAX and len(live) < MAX_CELLS else "would wait"))
        if todo and A:
            for k, v in commands(todo[0], A, B, R).items():
                log("dry: %s: %s" % (k, " ".join(v)))
        log("dispatcher finished (dry run: nothing launched, nothing written)")
        return
    rc = run(["python3", "-B", C, "stage", "--host", MODEL_HOSTS[0]], "%s/stage-con.json" % LOGS)
    log("staged learner + Stage AE server tools rc=%s" % rc)
    if rc:
        log("dispatcher finished: staging refused (see %s/stage-con.json); nothing launched" % LOGS)
        return
    tries = {}
    t_end = time.time() + BOUND
    while time.time() < t_end and (todo or live):
        for c in list(live):
            t = live[c]
            pids = t["pids"]
            done = [k for k, p in pids.items() if not (procs[p].poll() is None if p in procs else alive(p))]
            for k in done:
                if k not in t["ended"]:
                    t["ended"][k] = time.time()
                    rc = procs[pids[k]].returncode if pids[k] in procs else None
                    log("ended %s %s-5 rc=%s" % (k, c, rc))
            json.dump(t, open("%s/%s.json" % (STATE, c), "w"), indent=1)
            if len(done) == len(pids):
                del live[c]
                audits(c, t)
                log("finished cell %s-5" % c)
        if todo and len(live) < MAX_CELLS:
            g = gate()
            if g <= GATE_MAX:
                A, B, R, ld = choose(live)
                c = todo[0]
                if A:
                    tag, k = "%s-5" % c, tries.get(c, 0)
                    rcs = [run(["python3", "-B", G, "stage", "--root", tag], "%s/pre-stage-%s-%d.json" % (LOGS, tag, k)),
                           run(["python3", "-B", G, "preflight", "--root", tag, "--host", A], "%s/pre-g-%s-%d.json" % (LOGS, tag, k)),
                           run(["python3", "-B", G, "probe-u", "--root", tag, "--host", A], "%s/pre-u-%s-%d.json" % (LOGS, tag, k)),
                           run(["python3", "-B", C, "preflight", "--case", c, "--draw", "5", "--host", B], "%s/pre-c-%s-%d.json" % (LOGS, tag, k))]
                    if any(rcs):
                        tries[c] = k + 1
                        log("preflight %s A=%s B=%s rcs=%s (try %d)" % (tag, A, B, rcs, tries[c]))
                        if tries[c] >= 6:
                            todo.pop(0)
                            log("%s NOT launched after six refused preflights" % tag)
                    elif gate() > GATE_MAX:
                        log("gate rose above %d during preflight; waiting" % GATE_MAX)
                    else:
                        todo.pop(0)
                        g2 = gate()
                        ps = {}
                        for name, argv in commands(c, A, B, R).items():
                            p = spawn("ae-%s-%s" % (name, tag), argv)
                            procs[p.pid] = p
                            ps[name] = p.pid
                        t = {"case": c, "A": A, "B": B, "R": R, "pids": ps, "ended": {}, "loads": ld, "gate": g2,
                             "launched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
                        live[c] = t
                        json.dump(t, open("%s/%s.json" % (STATE, c), "w"), indent=1)
                        time.sleep(60)
                        st = {k: procs[p].poll() is None for k, p in ps.items()}
                        refused = "refused" in open("%s/ae-learner-%s.log" % (LOGS, tag), errors="replace").read()
                        log("launched cell %s global=%s learner/m2c=%s reprove=%s gate=%s loads=%s alive=%s "
                            "learner_refused=%s" % (tag, A, B, R, g2, {h: ld[h] for h in sorted(ld)}, st, refused))
                        continue
        time.sleep(POLL)
    log("dispatcher finished; not launched=%s; still live=%s" % (todo, sorted(live)))


if __name__ == "__main__":
    main()
