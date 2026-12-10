#!/usr/bin/env python3
"""All-8 stage 1 dispatcher (client side; the operator starts it). Launch orchestration only: every driver runs in its own
session (start_new_session), so stopping this process never stops a driver. Never stop it while it owns running
drivers. It does nothing without an explicit verb (no launch loop on import or with no arguments).

A unit = (case, draw), three local drivers:
  global   python3 -B stage-1/tools/a8_g.py run --root <case>-<d> --host A        (MODEL CALLS: helper learning)
  learner  python3 -B stage-1/tools/a8_con.py learn --case <case> --draw <d> --host B   (MODEL CALLS: contracts)
  m2c      python3 -B stage-1/tools/a8_con.py m2c --case <case> --draw <d> --host B [M3 options]   (no model)
A != B. Before a launch (zero model, zero Jasper): the root's latest preflight is preflight_ok (prep_all.sh) and
a8_con.py preflight passes for the unit. Launch rule: shared gate count <= GATE_MAX (default 6: a unit adds up to two
sessions, leaving two of the ten for the other all-8 stages); 1-minute load of A and B <= 24; fewer than MAX_UNITS
units in flight; one live global and one live learner per host. After a unit's three drivers exit (zero model):
a8_g.py audit, a8_g.py report, a8_con.py audit; their output goes to stage-1/logs/.
Resumable: a unit whose root was dispatched (DISPATCHED.json) or whose learner cell exists is never relaunched; its
drivers (stage-1/state/<unit>.json pids) are tracked until they exit.

  python3 -B a8_dispatch.py plan  [UNIT ...] [--bh-only]       # print the order and the commands; no launch
  python3 -B a8_dispatch.py run   [UNIT ...] [--max-units N] [--gate-max N] [--hosts eda-2,eda-3,eda-4]
                                  [--bh-only] [--per-host N]
UNIT is <case>-<draw> (default: all 27 of draws 22-24, draw-major in ORDER). Log stage-1/logs/dispatch.log; the last
line of a finished run contains 'dispatcher finished'.
SLT units of draws 22-24 run the global cell through a8_gd.py (the registered driving rule); every other RQ1 unit
through a8_g.py, unchanged.
--bh-only: draws 25-27 (default: all 27, draw-major), the global cell only (a8_gb.py; no learner, no m2c), one
Jasper session per unit; after a unit: a8_gb.py audit and report. --per-host N: at most N live globals per host
(default 1). Every dispatcher counts the live drivers of ALL units in stage-1/state (its own and those of another
dispatcher) toward --max-units and the per-host limits, so two dispatchers can run side by side.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

TOOLS = Path(__file__).resolve().parent
STAGE1 = TOOLS.parent
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
ORDER = ("bge", "add", "jalr", "xori", "sw", "srai", "andi", "sb", "slt")
DRAWS = (22, 23, 24)   # RQ1 (BH + M3); draw 21 is void (tool fault, December 7), never relaunched
ALL = [f"{c}-{d}" for d in DRAWS for c in ORDER]
BH_DRAWS = (25, 26, 27)
ALL_BH = [f"{c}-{d}" for d in BH_DRAWS for c in ORDER] + ["slt-28"]   # slt-28: registered repeat of slt-25
SLT_DRIVE = ("slt-26", "slt-27", "slt-28")   # BH-only SLT on core e2aa201 (a8_gs.py, December 8 child-round fix)
LOAD_MAX, POLL, BOUND = 24.0, 30, 16 * 3600
LOGS, STATE = STAGE1 / "logs", STAGE1 / "state"
ENV = dict(os.environ, PATH=str(STAGE1 / "bin") + ":" + os.environ.get("PATH", ""))
G, C = str(TOOLS / "a8_g.py"), str(TOOLS / "a8_con.py")
GD, GB, GS = str(TOOLS / "a8_gd.py"), str(TOOLS / "a8_gb.py"), str(TOOLS / "a8_gs.py")
M3_OPTIONS = ["--no-helper-final", "run", "--load-fallback", "refuse"]


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S %Z")


def log(msg):
    LOGS.mkdir(exist_ok=True)
    with (LOGS / "dispatch.log").open("a") as f:
        f.write(f"{now()} {msg}\n")
    print(f"{now()} {msg}", flush=True)


def ssh(host, cmd, timeout=60):
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host, cmd], capture_output=True,
                       text=True, timeout=timeout, env=ENV)
    return r.stdout


def gate_count():
    out = ssh("eda-2", f"ls -a {FP}/.jasper-run-slots | grep -vc '^\\.'")
    try:
        return int(out.strip())
    except ValueError:
        return 99


def load(host):
    try:
        return float(ssh(host, "cat /proc/loadavg").split()[0])
    except (ValueError, IndexError, subprocess.SubprocessError):
        return 99.0


def bh(unit):
    return unit in ALL_BH


def bh_tool(unit):
    return GS if unit in SLT_DRIVE else GB


def global_tool(unit):
    if bh(unit):
        return bh_tool(unit)
    return GD if unit.startswith("slt-") else G


def commands(unit, a, b):
    case, d = unit.rsplit("-", 1)
    if bh(unit):
        return {"global": ["python3", "-B", bh_tool(unit), "run", "--root", unit, "--host", a]}
    return {"global": ["python3", "-B", global_tool(unit), "run", "--root", unit, "--host", a],
            "learner": ["python3", "-B", C, "learn", "--case", case, "--draw", d, "--host", b],
            "m2c": ["python3", "-B", C, "m2c", "--case", case, "--draw", d, "--host", b] + M3_OPTIONS}


def dispatched(unit):
    case, d = unit.rsplit("-", 1)
    return (STAGE1 / "tools-global" / "roots" / unit / "DISPATCHED.json").exists() or \
        (not bh(unit) and (STAGE1 / "con" / "cells" / f"a8-c-{case}-{d}").exists())


def preflight_ok(unit):
    pre = sorted((STAGE1 / "tools-global" / "roots" / unit / "client").glob("preflight-*.json"))
    return bool(pre) and json.loads(pre[-1].read_text()).get("outcome") == "preflight_ok"


CHILDREN = {}                                            # pid -> Popen of drivers this dispatcher started


def alive(pid):
    if not isinstance(pid, int) or pid <= 0:              # never os.kill(-1 / 0, ...)
        return False
    if pid in CHILDREN:                                   # our own child: poll() reaps it (no zombie counts as alive)
        return CHILDREN[pid].poll() is None
    try:                                                  # a child not in CHILDREN (should not happen): reap if done
        if os.waitpid(pid, os.WNOHANG)[0] == pid:
            return False
    except ChildProcessError:                             # not our child (previous dispatcher / foreign unit)
        pass
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def start(unit, role, argv):
    LOGS.mkdir(exist_ok=True)
    out = open(LOGS / f"{unit}-{role}.out", "ab")
    p = subprocess.Popen(argv, stdout=out, stderr=subprocess.STDOUT, cwd=str(STAGE1), env=ENV, start_new_session=True)
    CHILDREN[p.pid] = p
    return p.pid


def after(unit):
    case, d = unit.rsplit("-", 1)
    steps = [("audit", ["python3", "-B", bh_tool(unit) if bh(unit) else G, "audit", "--root", unit]),
             ("report", ["python3", "-B", bh_tool(unit) if bh(unit) else G, "report", "--root", unit])]
    if not bh(unit):
        steps.append(("con-audit", ["python3", "-B", C, "audit", "--case", case, "--draw", d]))
    for name, argv in steps:
        with open(LOGS / f"{unit}-{name}.out", "ab") as f:
            rc = subprocess.run(argv, stdout=f, stderr=subprocess.STDOUT, cwd=str(STAGE1), env=ENV).returncode
        log(f"{unit} {name} rc={rc}")


def main(argv):
    if not argv or argv[0] not in ("plan", "run"):
        raise SystemExit(__doc__)
    verb, rest = argv[0], argv[1:]
    opts = {"--max-units": "3", "--gate-max": "6", "--hosts": "eda-2,eda-3,eda-4", "--per-host": "1"}
    units, bh_only = [], False
    i = 0
    while i < len(rest):
        if rest[i] == "--bh-only":
            bh_only = True
            i += 1
        elif rest[i] in opts:
            opts[rest[i]] = rest[i + 1]
            i += 2
        else:
            units.append(rest[i])
            i += 1
    pool = ALL_BH if bh_only else ALL
    units = units or pool
    if set(units) - set(pool):
        raise SystemExit(f"unknown unit(s) {sorted(set(units) - set(pool))}" + ("" if bh_only else
                         " (RQ1 draws are 22-24; 25-27 need --bh-only; 21 is void)"))
    hosts = opts["--hosts"].split(",")
    max_units, gate_max, per_host = int(opts["--max-units"]), int(opts["--gate-max"]), int(opts["--per-host"])
    if verb == "plan":
        for u in units:
            print(u, "dispatched" if dispatched(u) else ("ready" if preflight_ok(u) else "NO PREFLIGHT"))
            for role, c in commands(u, "A", "B").items():
                print("   ", role, " ".join(c))
        return 0
    STATE.mkdir(exist_ok=True)
    log(f"dispatcher started: units={units} max_units={max_units} gate_max={gate_max} hosts={hosts} "
        f"bh_only={bh_only} per_host={per_host}")
    live, t0 = {}, time.time()
    for u in units:                                      # resume: track drivers of earlier runs
        s = STATE / f"{u}.json"
        if s.exists():
            st = json.loads(s.read_text())
            if any(alive(p) for p in st["pids"].values()):
                live[u] = st
    queue = [u for u in units if not dispatched(u)]
    while (queue or live) and time.time() - t0 < BOUND:
        for u in list(live):
            if not any(alive(p) for p in live[u]["pids"].values()):
                rcs = {r: CHILDREN[p].returncode for r, p in live[u]["pids"].items() if p in CHILDREN}
                log(f"{u} drivers exited" + (f" rc={rcs}" if rcs else ""))
                after(u)
                del live[u]
        foreign = {}                                     # live units of another dispatcher (stage-1/state)
        for s in STATE.glob("*.json"):
            if s.stem not in live:
                try:
                    st = json.loads(s.read_text())
                except ValueError:
                    continue
                if any(alive(p) for p in st.get("pids", {}).values()):
                    foreign[s.stem] = st
        everyone = list(live.values()) + list(foreign.values())
        if queue and len(live) + len(foreign) < max_units:
            u = queue[0]
            if not preflight_ok(u):
                log(f"{u} skipped: no preflight_ok (run prep_all.sh)")
                queue.pop(0)
                continue
            n_g = {h: sum(1 for st in everyone if st.get("A") == h and alive(st["pids"].get("global")))
                   for h in hosts}
            busy_g = {h for h in hosts if n_g[h] >= per_host}
            busy_l = {st.get("B") for st in everyone if st.get("B") and
                      any(alive(st["pids"].get(r)) for r in ("learner", "m2c"))}
            g = gate_count()
            loads = {h: load(h) for h in hosts}
            free_a = sorted((loads[h], h) for h in hosts if h not in busy_g and loads[h] <= LOAD_MAX)
            choice = None
            for _, a in free_a:
                if bh(u):
                    choice = (a, None)
                    break
                free_b = sorted((loads[h], h) for h in hosts if h != a and h not in busy_l and loads[h] <= LOAD_MAX)
                if free_b:
                    choice = (a, free_b[0][1])
                    break
            if g <= gate_max and choice:
                a, b = choice
                case, d = u.rsplit("-", 1)
                if bh(u):
                    pids = {"global": start(u, "global", commands(u, a, b)["global"])}
                    live[u] = {"pids": pids, "A": a, "B": None, "started": now(), "gate_at_launch": g,
                               "loads": loads, "series": "bh-only"}
                    (STATE / f"{u}.json").write_text(json.dumps(live[u], indent=1) + "\n")
                    log(f"{u} launched (bh-only) A={a} gate={g} loads={loads} pids={pids}")
                    queue.pop(0)
                    time.sleep(20)
                    continue
                pre = subprocess.run(["python3", "-B", C, "preflight", "--case", case, "--draw", d, "--host", b],
                                     capture_output=True, text=True, cwd=str(STAGE1), env=ENV)
                (LOGS / f"{u}-con-preflight.out").write_text(pre.stdout + pre.stderr)
                if pre.returncode != 0:
                    log(f"{u} not launched: a8_con preflight rc={pre.returncode}")
                    queue.pop(0)
                    continue
                cmds = commands(u, a, b)
                pids = {"global": start(u, "global", cmds["global"]), "learner": start(u, "learner", cmds["learner"])}
                time.sleep(5)
                pids["m2c"] = start(u, "m2c", cmds["m2c"])
                live[u] = {"pids": pids, "A": a, "B": b, "started": now(), "gate_at_launch": g, "loads": loads}
                (STATE / f"{u}.json").write_text(json.dumps(live[u], indent=1) + "\n")
                log(f"{u} launched A={a} B={b} gate={g} loads={loads} pids={pids}")
                queue.pop(0)
                time.sleep(20)
                continue
        time.sleep(POLL)
    log(f"dispatcher finished: queue={queue} live={list(live)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
