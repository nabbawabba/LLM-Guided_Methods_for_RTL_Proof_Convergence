#!/usr/bin/env python3
"""Stage-3 launcher (client side): RQ2, helper-round cap 4, BH + M3, every Jasper call at 8 engine jobs.

With no arguments it prints this help and does nothing. Nothing here starts a driver except `launch` without --dry.

  python3 -B c4_launch.py plan-check                         # zero ssh: units, ids, order, commands, local state
  python3 -B c4_launch.py preflight UNIT --host-a A --host-b B   # zero model, zero Jasper (stage / preflight / probes)
  python3 -B c4_launch.py launch (UNIT ... | --all) [--dry]  # MODEL CALLS (unless --dry); stays alive until its
                                                             # units have finished and been checked
  python3 -B c4_launch.py finish UNIT                        # zero model: report / M3 audit / width check (c4_check)
  python3 -B c4_launch.py check UNIT [--host eda-N]          # zero model: the width validity check only
  python3 -B c4_launch.py show [UNIT ...] [--ssh-host eda-N]   # reader (c4_show.py)
  python3 -B c4_launch.py status                             # local state of every unit (no ssh)

A unit is (case, draw): the BH global cell, the M3 contract learner and the M3 waiter (cut final), three local
drivers, each started in its own session (start_new_session, stdin /dev/null, the stage-z keep-alive ssh shim first on
PATH), so stopping this launcher never stops a driver. A launcher that has returned does not mean its units have
finished: `status` reads the driver pids and the end markers.
  global   c4_g.py run --root <case>-<d> --host A        (MODEL CALLS: helper rounds, cap 4)
  learner  c4_con.py learn --case <case> --draw <d> --host B   (MODEL CALLS: rf_ram contracts)
  m2c      c4_con.py m2c --case <case> --draw <d> --host B     (no model; the M3 cut final)
A != B. A unit holds at most two Jasper sessions at a time (BH side on A; learner, then cut final, on B).

Launch rule (each unit, in the fixed order): shared gate (entries in $FP/.jasper-run-slots) <= GATE_MAX = 8 at launch
(the drivers also wait on the gate themselves, so the project never passes ten); host 1-minute load <= 24 on A and B;
at most MAX_UNITS = 5 units of this stage in flight; at most PER_HOST = 4 of this stage's Jasper sessions per host
(1 per live global on A, 1 per live learner/m2c pair on B... counted as 2 to be safe while both could overlap).
Preflight before each launch (zero model, zero Jasper); after a unit's three drivers exit: finish (report, M3 audit,
c4_check width validity). Resumable: a unit whose root was dispatched (DISPATCHED.json) or whose learner cell exists
is never relaunched; live drivers in state/<unit>.json are adopted. Log stage-3/launch.log; the last line of a run
contains 'launcher finished'.
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))                 # stage-3/tools
STAGE = os.path.dirname(HERE)                                     # stage-3
ROOT = os.path.dirname(STAGE)                                     # all8-rerun-2026-12-07
PROJECT = os.path.dirname(ROOT)
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
SHIM = os.path.join(PROJECT, "boundary-rfram-2026-12-01", "stage-z", "bin")
# Fixed dispatch order (PROTOCOL.md section 3): Table 4 draw 31, then draw 32, then the three further BGE draws.
ORDER = ["add-31", "xori-31", "sw-31", "bge-31", "jalr-31",
         "add-32", "xori-32", "sw-32", "bge-32", "jalr-32",
         "bge-33", "bge-34", "bge-35"]
KIND = {u: ("a8k" if u.startswith("jalr-") else "a8q") for u in ORDER}
HOSTS = ["eda-2", "eda-3", "eda-4", "eda-1"]
GATE_MAX, LOAD_MAX, MAX_UNITS, PER_HOST, POLL, BOUND = 8, 24.0, 5, 4, 30, 16 * 3600
ENV = dict(os.environ, PATH=SHIM + ":" + os.environ.get("PATH", ""), PYTHONDONTWRITEBYTECODE="1")
LOG, STATE, LOGS = os.path.join(STAGE, "launch.log"), os.path.join(STAGE, "state"), os.path.join(STAGE, "logs")
G, C = os.path.join(HERE, "c4_g.py"), os.path.join(HERE, "c4_con.py")
CHECK, SHOW = os.path.join(HERE, "c4_check.py"), os.path.join(HERE, "c4_show.py")
DRY = False


def split(unit):
    c, d = unit.rsplit("-", 1)
    return c, int(d)


def ids(unit):
    c, d = split(unit)
    k = KIND[unit]
    return {"global": f"{k}-g-{c}-{d}", "learner": f"{k}-c-{c}-{d}", "m2c": f"{k}-m2c-{c}-{d}"}


def stamp():
    return subprocess.run(["date", "+%Y-%m-%dT%H:%M:%S%z"], capture_output=True, text=True).stdout.strip()


def log(m):
    line = stamp() + " " + m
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


def gate_count():
    """Entries of the shared gate; 99 when no host answers (then nothing is launched)."""
    for h in HOSTS:
        o = ssh(h, "ls -a %s/.jasper-run-slots | grep -vc '^\\.'" % FP)
        if o.strip().isdigit():
            return int(o.strip())
    return 99


def load(h):
    try:
        return float(ssh(h, "cut -d' ' -f1 /proc/loadavg").split()[0])
    except (ValueError, IndexError):
        return 999.0


def commands(unit, A, B):
    c, d = split(unit)
    py = [sys.executable, "-B"]
    return {"global": py + [G, "run", "--root", unit, "--host", A],
            "learner": py + [C, "learn", "--case", c, "--draw", str(d), "--host", B],
            "m2c": py + [C, "m2c", "--case", c, "--draw", str(d), "--host", B]}


def preflight_commands(unit, A, B):
    c, d = split(unit)
    py = [sys.executable, "-B"]
    return [("c-stage", py + [C, "stage", "--host", B]),
            ("stage", py + [G, "stage", "--root", unit]),
            ("g-preflight", py + [G, "preflight", "--root", unit, "--host", A]),
            ("g-probe", py + [G, "probe-g", "--root", unit, "--host", A]),
            ("c-preflight", py + [C, "preflight", "--case", c, "--draw", str(d), "--host", B])]


def finish_commands(unit, host):
    c, d = split(unit)
    py = [sys.executable, "-B"]
    return [("g-report", py + [G, "report", "--root", unit]),
            ("m2c-audit", py + [C, "audit", "--case", c, "--draw", str(d), "--host", host]),
            ("check", py + [CHECK, unit, "--host", host])]


def launched(unit):
    gt = "k" if KIND[unit] == "a8k" else "q"
    return os.path.exists(os.path.join(STAGE, "tools-global", gt, "roots", unit, "DISPATCHED.json")) or \
        os.path.isdir(os.path.join(STAGE, "con", "cells", ids(unit)["learner"]))


def run(argv, out):
    with open(out, "w") as f:
        return subprocess.run(argv, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=ENV,
                              cwd=STAGE).returncode


def spawn(name, argv):
    return subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL, env=ENV, cwd=STAGE,
                            stdout=open(os.path.join(LOGS, name + ".log"), "w"), stderr=subprocess.STDOUT)


def alive(pid):
    try:
        os.kill(pid, 0)                                            # signal 0: existence only, nothing is sent
    except OSError:
        return False
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
        return done == 0
    except ChildProcessError:
        return True


def sessions(live):
    n = {h: 0 for h in HOSTS}
    for t in live.values():
        n[t["A"]] += 1
        n[t["B"]] += 2
    return n


def choose(live, loads):
    """(A, B): least-loaded A passing load and per-host limits, then the least-loaded other B; or (None, None)."""
    n = sessions(live)
    for A in sorted([h for h in HOSTS if loads[h] <= LOAD_MAX and n[h] + 1 <= PER_HOST], key=loads.get):
        cb = sorted([h for h in HOSTS if h != A and loads[h] <= LOAD_MAX and n[h] + 2 <= PER_HOST], key=loads.get)
        if cb:
            return A, cb[0]
    return None, None


def plan_check():
    rows = []
    for i, u in enumerate(ORDER, 1):
        rows.append({"n": i, "unit": u, "ids": ids(u), "driver": "rd (override; table default pc)" if u.startswith(
            "jalr-") else "table", "launched": launched(u),
            "commands": {k: " ".join(v[1:]) for k, v in commands(u, "<A>", "<B>").items()}})
    missing = [p for p in (G, C, CHECK, SHOW) if not os.path.isfile(p)]
    return {"ok": not missing and len(set(ORDER)) == 13, "units": rows, "missing_tools": missing,
            "rule": {"gate_max": GATE_MAX, "load_max": LOAD_MAX, "max_units": MAX_UNITS, "per_host": PER_HOST,
                     "hosts": HOSTS}}


def finish(unit, t):
    host = t.get("B") or HOSTS[0]
    rcs = {}
    for name, argv in finish_commands(unit, host):
        rcs[name] = run(argv, os.path.join(LOGS, "%s-%s.json" % (name, unit)))
    t["finish"] = rcs
    log("finished %s: %s" % (unit, " ".join("%s rc=%s" % kv for kv in rcs.items())))
    return rcs


def launch(units):
    os.makedirs(STATE, exist_ok=True) if not DRY else None
    os.makedirs(LOGS, exist_ok=True) if not DRY else None
    pidf = os.path.join(STATE, "launcher.pid")
    if os.path.exists(pidf):
        try:
            old = int(open(pidf).read().split()[0])
        except (ValueError, IndexError):
            old = None
        if old and old != os.getpid() and alive(old):
            sys.exit("another stage-3 launcher is live (pid %s)" % old)
    if not DRY:
        open(pidf, "w").write("%d %s\n" % (os.getpid(), stamp()))
    live, procs = {}, {}
    for u in ORDER:                                                # adopt live drivers of launched units
        sp = os.path.join(STATE, u + ".json")
        if launched(u) and os.path.exists(sp):
            t = json.load(open(sp))
            if any(alive(x) for x in t["pids"].values()):
                live[u] = t
                log("adopted %s pids=%s" % (u, t["pids"]))
            elif "finish" not in t and not DRY:
                finish(u, t)
                json.dump(t, open(sp, "w"), indent=1)
    todo = [u for u in units if not launched(u)]
    log("start units=%s todo=%s live=%s dry=%s" % (units, todo, sorted(live), DRY))
    if DRY:
        g = gate_count()
        loads = {h: load(h) for h in HOSTS}
        A, B = choose(live, loads)
        ok = bool(todo and A and g <= GATE_MAX and len(live) < MAX_UNITS)
        log("dry: gate=%s loads=%s sessions=%s next=%s A=%s B=%s -> %s" % (
            g, loads, sessions(live), todo[:1], A, B, "would launch" if ok else "would wait"))
        if todo and A:
            for k, v in commands(todo[0], A, B).items():
                log("dry: %s: %s" % (k, " ".join(v)))
        log("launcher finished (dry run: nothing launched, nothing written)")
        return 0
    rc = run([sys.executable, "-B", C, "stage", "--host", HOSTS[0]], os.path.join(LOGS, "stage-con.json"))
    log("staged the M3-side tools rc=%s" % rc)
    if rc:
        log("launcher finished: staging refused (see logs/stage-con.json); nothing launched")
        return 1
    tries, t_end = {}, time.time() + BOUND
    while time.time() < t_end and (todo or live):
        for u in list(live):
            t = live[u]
            done = [n for n, x in t["pids"].items() if not (procs[x].poll() is None if x in procs else alive(x))]
            for n in done:
                if n not in t["ended"]:
                    t["ended"][n] = stamp()
                    log("ended %s %s rc=%s" % (n, u, procs[t["pids"][n]].returncode if t["pids"][n] in procs else None))
            json.dump(t, open(os.path.join(STATE, u + ".json"), "w"), indent=1)
            if len(done) == len(t["pids"]):
                del live[u]
                finish(u, t)
                json.dump(t, open(os.path.join(STATE, u + ".json"), "w"), indent=1)
        if todo and len(live) < MAX_UNITS:
            g = gate_count()
            if g <= GATE_MAX:
                loads = {h: load(h) for h in HOSTS}
                A, B = choose(live, loads)
                u = todo[0]
                if A:
                    n = tries.get(u, 0)
                    rcs = [run(argv, os.path.join(LOGS, "pre-%s-%s-%d.json" % (name, u, n)))
                           for name, argv in preflight_commands(u, A, B)]
                    if any(rcs):
                        tries[u] = n + 1
                        log("preflight %s A=%s B=%s rcs=%s (try %d)" % (u, A, B, rcs, tries[u]))
                        if tries[u] >= 6:
                            todo.pop(0)
                            log("%s NOT launched after six refused preflights" % u)
                    elif gate_count() > GATE_MAX:
                        log("gate rose above %d during preflight; waiting" % GATE_MAX)
                    else:
                        todo.pop(0)
                        g2, ps = gate_count(), {}
                        for name, argv in commands(u, A, B).items():
                            pr = spawn("%s-%s" % (name, u), argv)
                            procs[pr.pid] = pr
                            ps[name] = pr.pid
                        t = {"unit": u, "ids": ids(u), "A": A, "B": B, "pids": ps, "ended": {}, "loads": loads,
                             "gate": g2, "launched": stamp()}
                        live[u] = t
                        json.dump(t, open(os.path.join(STATE, u + ".json"), "w"), indent=1)
                        time.sleep(60)
                        st = {k: procs[x].poll() is None for k, x in ps.items()}
                        log("launched %s global=%s learner/m2c=%s gate=%s loads=%s alive=%s" % (
                            u, A, B, g2, {h: loads[h] for h in sorted(loads)}, st))
                        continue
        time.sleep(POLL)
    log("launcher finished; not launched=%s; still live=%s" % (todo, sorted(live)))
    return 0


def status():
    out = {}
    for u in ORDER:
        sp = os.path.join(STATE, u + ".json")
        t = json.load(open(sp)) if os.path.exists(sp) else None
        out[u] = {"launched": launched(u),
                  "drivers_alive": {k: alive(p) for k, p in (t or {}).get("pids", {}).items()},
                  "ended": (t or {}).get("ended"), "finish": (t or {}).get("finish")}
    return out


def main(argv=None):
    global DRY
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan-check")
    sub.add_parser("status")
    s = sub.add_parser("preflight")
    s.add_argument("unit", choices=ORDER)
    s.add_argument("--host-a", required=True, choices=HOSTS)
    s.add_argument("--host-b", required=True, choices=HOSTS)
    s = sub.add_parser("launch")
    s.add_argument("units", nargs="*", metavar="UNIT")
    s.add_argument("--all", action="store_true")
    s.add_argument("--dry", action="store_true")
    for name in ("finish", "check"):
        s = sub.add_parser(name)
        s.add_argument("unit", choices=ORDER)
        s.add_argument("--host", default="eda-2", choices=HOSTS)
    s = sub.add_parser("show")
    s.add_argument("rest", nargs=argparse.REMAINDER)
    a = p.parse_args(argv)
    if a.cmd == "plan-check":
        out = plan_check()
        print(json.dumps(out, indent=1))
        return 0 if out["ok"] else 2
    if a.cmd == "status":
        print(json.dumps(status(), indent=1))
        return 0
    if a.cmd == "preflight":
        if a.host_a == a.host_b:
            p.error("A and B must differ")
        os.makedirs(LOGS, exist_ok=True)
        rcs = {n: run(v, os.path.join(LOGS, "pre-%s-%s-manual.json" % (n, a.unit)))
               for n, v in preflight_commands(a.unit, a.host_a, a.host_b)}
        print(json.dumps(rcs))
        return 0 if not any(rcs.values()) else 2
    if a.cmd == "launch":
        if bool(a.all) == bool(a.units):
            p.error("give UNIT ... or --all (not both)")
        bad = [u for u in a.units if u not in ORDER]
        if bad:
            p.error("unknown unit(s) %s; choose from %s" % (bad, ORDER))
        if len(set(a.units)) != len(a.units):
            p.error("a unit is listed twice")
        DRY = a.dry
        units = ORDER if a.all else [u for u in ORDER if u in a.units]   # always in the fixed order
        return launch(units)
    if a.cmd == "finish":
        os.makedirs(LOGS, exist_ok=True)
        rcs = {n: run(v, os.path.join(LOGS, "%s-%s.json" % (n, a.unit))) for n, v in finish_commands(a.unit, a.host)}
        print(json.dumps(rcs))
        return 0 if not any(rcs.values()) else 2
    if a.cmd == "check":
        return subprocess.run([sys.executable, "-B", CHECK, a.unit, "--host", a.host], env=ENV).returncode
    return subprocess.run([sys.executable, "-B", SHOW] + a.rest, env=ENV).returncode


if __name__ == "__main__":
    raise SystemExit(main())
