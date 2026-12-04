#!/usr/bin/env python3
"""Stage AK dispatcher (client side): the Stage AJ dispatcher (stage-aj/dispatch-aj.py) with the Stage AK cells, tools
and paths; the launch rule is unchanged. Launch orchestration only: each driver in its own session (start_new_session,
stdin /dev/null, the stage-z keep-alive ssh shim first on PATH), so stopping this process never stops a driver. Never
stop it while it owns running drivers. It never touches Stage AJ / AI / AH processes or files.

Setting: jalr driven by RD (Stage AK override; table default pc), stage-ak/PROTOCOL-DRAFT.md.
Cells (ids ak-g / ak-c / ak-m2c -jalr-<draw>, layout stage-ak/ and artifacts/.../stage-ak/): jalr-6, jalr-7.
A cell = three local drivers:
  global   python3 -B stage-ak/tools/ak_g.py run --root jalr-<d> --host A               (MODEL CALLS: helper rounds, cap 4)
  learner  python3 -B stage-ak/tools/ak_con.py learn --case jalr --draw <d> --host B    (MODEL CALLS: rf_ram contracts)
  m2c      python3 -B stage-ak/tools/ak_con.py m2c --case jalr --draw <d> --host B      (no model; M3 cut final)
with A != B in eda-2..4.
Before a launch (zero model, zero Jasper): ak_g.py stage / preflight / probe-g for the root, ak_con.py preflight.
Launch rule: shared gate count (ls -a $FP/.jasper-run-slots | grep -vc '^\\.') <= 6 (it counts every project session,
other stages included); A and B 1-minute load <= 24; fewer than 2 Stage AK cells in flight; at most 4 Stage AK Jasper
sessions per host (1 per live global on A, 2 per live learner + m2c on B; one global and one learner per host).
After a cell's drivers exit: ak_g.py attrib / report and ak_con.py audit (zero model).
Resumable: a cell whose root was dispatched (stage-ak/tools-global/roots/<cell>/DISPATCHED.json) or whose learner cell
exists (stage-ak/con/cells/ak-c-<cell>) is never relaunched; live drivers in stage-ak/state/<cell>.json are adopted.
Log stage-ak/dispatch-ak.log, one line per event; the last line contains 'dispatcher finished'.

  python3 -B stage-ak/dispatch-ak.py --all [--dry]            # both cells in the order jalr-6 jalr-7
  python3 -B stage-ak/dispatch-ak.py jalr-6 [--dry]            # the listed cells, in that order
  python3 -B stage-ak/dispatch-ak.py                           # (no argument) prints this help; launches nothing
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
ORDER = ["jalr-6", "jalr-7"]
CELLS = {t: (t.rsplit("-", 1)[0], int(t.rsplit("-", 1)[1])) for t in ORDER}
MODEL_HOSTS = ["eda-2", "eda-3", "eda-4"]
GATE_MAX, LOAD_MAX, MAX_CELLS, PER_HOST, POLL, BOUND = 6, 24.0, 2, 4, 30, 14 * 3600
ENV = dict(os.environ, PATH=os.path.join(ROOT, "stage-z/bin") + ":" + os.environ.get("PATH", ""))
LOG, STATE, LOGS = "stage-ak/dispatch-ak.log", "stage-ak/state", "stage-ak/logs"
G, C = "stage-ak/tools/ak_g.py", "stage-ak/tools/ak_con.py"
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
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
        return done == 0
    except ChildProcessError:
        return True


def tag(c, d):
    return "%s-%d" % (c, d)


def launched(c, d):
    return os.path.exists("stage-ak/tools-global/roots/%s/DISPATCHED.json" % tag(c, d)) or \
        os.path.isdir("stage-ak/con/cells/ak-c-%s" % tag(c, d))


def commands(c, d, A, B):
    t = tag(c, d)
    return {"global": ["python3", "-B", G, "run", "--root", t, "--host", A],
            "learner": ["python3", "-B", C, "learn", "--case", c, "--draw", str(d), "--host", B],
            "m2c": ["python3", "-B", C, "m2c", "--case", c, "--draw", str(d), "--host", B]}


def audits(c, d, t):
    k = tag(c, d)
    r1 = run(["python3", "-B", G, "attrib", "--root", k], "%s/g-attrib-%s.json" % (LOGS, k))
    r2 = run(["python3", "-B", G, "report", "--root", k], "%s/g-report-%s.json" % (LOGS, k))
    r3 = run(["python3", "-B", C, "audit", "--case", c, "--draw", str(d), "--host", t["B"]],
             "%s/m2c-audit-%s.json" % (LOGS, k))
    log("audits %s: attrib rc=%s report rc=%s m2c audit rc=%s" % (k, r1, r2, r3))


def sessions(live):
    n = {h: 0 for h in MODEL_HOSTS}
    for t in live.values():
        n[t["A"]] += 1
        n[t["B"]] += 2
    return n


def choose(live):
    usedA = {t["A"] for t in live.values()}
    usedB = {t["B"] for t in live.values()}
    n = sessions(live)
    ld = {h: load(h) for h in MODEL_HOSTS}
    for A in sorted([h for h in MODEL_HOSTS if h not in usedA and ld[h] <= LOAD_MAX and n[h] + 1 <= PER_HOST],
                    key=ld.get):
        cb = sorted([h for h in MODEL_HOSTS if h != A and h not in usedB and ld[h] <= LOAD_MAX
                     and n[h] + 2 <= PER_HOST], key=ld.get)
        if cb:
            return A, cb[0], ld
    return None, None, ld


def main(argv=None):
    global DRY
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cells", nargs="*", metavar="CELL", help="cells in launch order, from %s" % ORDER)
    p.add_argument("--all", action="store_true", help="both cells in the order %s" % ORDER)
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
        if old and old != os.getpid() and alive(old):
            sys.exit("another Stage AK dispatcher is live (pid %s)" % old)
    if not DRY:
        open(pidf, "w").write("%d %s\n" % (os.getpid(), time.strftime("%Y-%m-%dT%H:%M:%S%z")))
    live, procs = {}, {}
    for c, dd in CELLS.values():                   # adopt live drivers of every launched Stage AK cell
        sp = "%s/%s.json" % (STATE, tag(c, dd))
        if launched(c, dd) and os.path.exists(sp):
            t = json.load(open(sp))
            if any(alive(x) for x in t["pids"].values()):
                live[tag(c, dd)] = t
                log("adopted %s pids=%s" % (tag(c, dd), t["pids"]))
    todo = [CELLS[t] for t in cells if not launched(*CELLS[t])]
    log("start cells=%s todo=%s live=%s dry=%s" % (cells, [tag(*x) for x in todo], sorted(live), DRY))
    if DRY:
        g = gate()
        A, B, ld = choose(live)
        log("dry: gate=%s loads=%s sessions=%s next=%s hosts A=%s B=%s rule(gate<=%d, load<=%.0f, cells<%d, "
            "per-host<=%d) -> %s" % (g, ld, sessions(live), [tag(*x) for x in todo[:1]], A, B, GATE_MAX, LOAD_MAX, MAX_CELLS, PER_HOST,
                                     "would launch" if todo and A and g <= GATE_MAX and len(live) < MAX_CELLS
                                     else "would wait"))
        if todo and A:
            for k, v in commands(*todo[0], A, B).items():
                log("dry: %s: %s" % (k, " ".join(v)))
        log("dispatcher finished (dry run: nothing launched, nothing written)")
        return 0
    rc = run(["python3", "-B", C, "stage", "--host", MODEL_HOSTS[0]], "%s/stage-con.json" % LOGS)
    log("staged learner + Stage AK con tools rc=%s" % rc)
    if rc:
        log("dispatcher finished: staging refused (see %s/stage-con.json); nothing launched" % LOGS)
        return 1
    tries = {}
    t_end = time.time() + BOUND
    while time.time() < t_end and (todo or live):
        for k in list(live):
            t = live[k]
            pids = t["pids"]
            done = [n for n, x in pids.items() if not (procs[x].poll() is None if x in procs else alive(x))]
            for n in done:
                if n not in t["ended"]:
                    t["ended"][n] = time.time()
                    rc = procs[pids[n]].returncode if pids[n] in procs else None
                    log("ended %s %s rc=%s" % (n, k, rc))
            json.dump(t, open("%s/%s.json" % (STATE, k), "w"), indent=1)
            if len(done) == len(pids):
                del live[k]
                audits(t["case"], t["draw"], t)
                log("finished cell %s" % k)
        if todo and len(live) < MAX_CELLS:
            g = gate()
            if g <= GATE_MAX:
                A, B, ld = choose(live)
                c, d = todo[0]
                if A:
                    k, n = tag(c, d), tries.get(tag(c, d), 0)
                    rcs = [run(["python3", "-B", G, "stage", "--root", k], "%s/pre-stage-%s-%d.json" % (LOGS, k, n)),
                           run(["python3", "-B", G, "preflight", "--root", k, "--host", A],
                               "%s/pre-g-%s-%d.json" % (LOGS, k, n)),
                           run(["python3", "-B", G, "probe-g", "--root", k, "--host", A],
                               "%s/pre-pg-%s-%d.json" % (LOGS, k, n)),
                           run(["python3", "-B", C, "preflight", "--case", c, "--draw", str(d), "--host", B],
                               "%s/pre-c-%s-%d.json" % (LOGS, k, n))]
                    if any(rcs):
                        tries[k] = n + 1
                        log("preflight %s A=%s B=%s rcs=%s (try %d)" % (k, A, B, rcs, tries[k]))
                        if tries[k] >= 6:
                            todo.pop(0)
                            log("%s NOT launched after six refused preflights" % k)
                    elif gate() > GATE_MAX:
                        log("gate rose above %d during preflight; waiting" % GATE_MAX)
                    else:
                        todo.pop(0)
                        g2 = gate()
                        ps = {}
                        for name, argv in commands(c, d, A, B).items():
                            pr = spawn("ak-%s-%s" % (name, k), argv)
                            procs[pr.pid] = pr
                            ps[name] = pr.pid
                        t = {"case": c, "draw": d, "A": A, "B": B, "pids": ps, "ended": {}, "loads": ld, "gate": g2,
                             "launched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
                        live[k] = t
                        json.dump(t, open("%s/%s.json" % (STATE, k), "w"), indent=1)
                        time.sleep(60)
                        st = {n2: procs[x].poll() is None for n2, x in ps.items()}
                        refused = "refused" in open("%s/ak-learner-%s.log" % (LOGS, k), errors="replace").read()
                        log("launched cell %s global=%s learner/m2c=%s gate=%s loads=%s alive=%s learner_refused=%s"
                            % (k, A, B, g2, {h: ld[h] for h in sorted(ld)}, st, refused))
                        continue
        time.sleep(POLL)
    log("dispatcher finished; not launched=%s; still live=%s" % ([tag(*x) for x in todo], sorted(live)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
