#!/usr/bin/env python3
"""All-8 rerun stage 2 launcher (RQ4 on the stage-1 draws: BH-S, then BH-S+ schedule C). Client side. Nothing happens at
import. Built from Stage AW's aw_launch.py (p2 / status / finish; sha256 in pins.json; never imported or run); the
stage-1 BH cells replace AW's phase 1, so there is no p1 here.

Every launching verb first detaches a worker in its own session and returns (pid and log printed); the worker spawns
each driver in its own session (start_new_session, `caffeinate -i`, keep-alive ssh first on PATH) and exits after the
last spawn. A launcher that has returned says nothing about its cells: use `status --remote` and `finish`.
Add --dry to any launching verb: it prints the plan, the commands and the room now, writes nothing and launches nothing.

  python3 -B s2_launch.py gather --draw 22 [--ssh-host eda-3] [--dry]
        zero Jasper, zero model, foreground: s2_gather.py gather (pools T 600 and 450, phase-2 lists) after the nine
        stage-1 BH cells of the draw ended; --dry = `s2_gather.py check` (records present, finished, Stage AE layout).
  python3 -B s2_launch.py bhs --draw 22 [--T 450,600] [--dry]
        zero model: s2_bhs_prep.py prep (adds the draw; stages s2_bhs_server.py, s2_bhscall.sh, s2_runner.py,
        t4watch.py, helpers.json, sessions.json), `s2_bhs_server.py ready S-d22-` (builds the plans), then one
        `setsid nohup bash s2_bhscall.sh <id>` per listed run on the server (1 Jasper session each).
  python3 -B s2_launch.py c --draw 22 [--T 600] [--lanes 1] [--dry]
        MODEL CALLS: s2_cell.py stage once, then one schedule-C cell per instruction of d22-p2list.json (T 600) /
        d22-p2list-T450.json: `caffeinate -i python3 -B s2_cell.py run --cell s2c-d22-<case> ... --lanes 1 --T 600`
        (up to 2 Jasper sessions each).
  python3 -B s2_launch.py p2 --draw 22 [--dry]      # bhs (T 450 and 600), then c (T 600, one lane): Stage AW's order
  python3 -B s2_launch.py preflight --draw 22 [--host eda-N]
        zero Jasper, zero model: s2_cell.py preflight for the first listed instruction (server head, peer, tools, gate,
        pool resolve) and `s2_bhs_server.py plan S-d22-` (what `ready` would build).
  python3 -B s2_launch.py status [--draw 22] [--remote]
  python3 -B s2_launch.py finish --draw 22 [--ssh-host eda-3]
        zero Jasper, zero model; refuses while any BH-S session or C cell of the draw still runs (server calls, local
        driver processes, gate slots labelled a8s2-). Then `s2_show.py bhs-check --save` (all BH-S runs, width
        included), `s2_show.py check <cell> --ssh-host --save` for every C cell of the draw (server width audit), and
        writes checks/d<d>-table.md (s2_show.py table).

Room for an item (need: 1 per BH-S session, 2 per C cell), re-read before every spawn:
  own    = 2 x live C cells (any draw; local driver alive) + running BH-S sessions (server call.started without
           call.json) + items this worker launched less than 120 s ago and not yet seen;
  others = shared gate count - gate slots whose owner run id carries this stage's label prefix a8s2 (slots of our
           serv_global steps are counted as others: conservative by at most one per C cell);
  ok if own + need <= --max-sessions (10) and others + own + need <= 10 and, for a C cell, fewer than --max-cells (4)
  live C cells; host: least (1-minute load + 8 x own sessions there), load <= 24, own sessions there + need <=
  --per-host-sessions (3), and for a C cell fewer than --per-host (1) C cells there.
An item waits at most 60 min for room (then it is logged NOT launched and the queue moves on); 20 s between launches.
"""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import s2_paths as SP                                  # noqa: E402

STAGE = SP.STAGE
FP = SP.FP
CASES9 = SP.CASES9
HOSTS = ["eda-1", "eda-2", "eda-3", "eda-4"]
LOAD_MAX, GATE_TOTAL, PEAK_C = 24.0, 10, 2
LOGS, STATE = STAGE / "logs", STAGE / "state"
ENV = dict(os.environ, PATH=str(SP.SSH_BIN) + ":" + os.environ.get("PATH", ""))
PY = ["python3", "-B"]
C = str(HERE / "s2_cell.py")
GATHER, BPREP, SHOW = str(HERE / "s2_gather.py"), str(HERE / "s2_bhs_prep.py"), str(HERE / "s2_show.py")
BHS = SP.SERVER_BHS
STATE_HOST = "eda-3"
sys.dont_write_bytecode = True


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def log(f, m):
    line = "%s %s" % (now(), m)
    if f:
        with open(f, "a") as fh:
            fh.write(line + "\n")
    print(line, flush=True)


def ssh(h, cmd, timeout=40):
    try:
        return subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", h, cmd], env=ENV,
                              capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL).stdout.strip()
    except Exception:
        return ""


GATE_PROG = r'''
import glob, json, os, sys
root = sys.argv[1]; n = 0; ours = 0
for s in glob.glob(os.path.join(root, "slot-*")):
    n += 1
    try:
        rid = json.load(open(os.path.join(s, "owner.json"))).get("run_id", "")
        if all(x in rid for x in sys.argv[2:]):
            ours += 1
    except Exception:
        pass
print(json.dumps({"gate": n, "ours": ours}))
'''


def gate_detail(*extra):
    """{'gate': slots held, 'ours': slots whose owner run id carries the a8s2 label (and every `extra` string)};
    gate 99 when unreadable."""
    for h in HOSTS:
        o = ssh(h, "python3 -I -c %s %s %s" % (shlex.quote(GATE_PROG), shlex.quote(FP + "/.jasper-run-slots"),
                                               " ".join(shlex.quote(x) for x in ("-" + SP.LABEL + "-",) + extra)))
        try:
            return json.loads(o.splitlines()[-1])
        except (ValueError, IndexError):
            continue
    return {"gate": 99, "ours": 0}


def load(h):
    try:
        return float(ssh(h, "cut -d' ' -f1 /proc/loadavg"))
    except ValueError:
        return 999.0


def alive(pid, needle=None):
    """True if pid runs and (if given) its command line contains `needle` (guards against a reused pid)."""
    try:
        os.kill(int(pid), 0)
    except (OSError, ValueError, TypeError):
        return False
    if needle:
        out = subprocess.run(["ps", "-p", str(int(pid)), "-o", "command="], capture_output=True, text=True).stdout
        return needle in out
    return True


def run(argv, out):
    with open(out, "w") as f:
        return subprocess.run(argv, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=ENV,
                              cwd=str(STAGE)).returncode


def spawn(argv, logfile):
    return subprocess.Popen(["caffeinate", "-i"] + argv, start_new_session=True, stdin=subprocess.DEVNULL, env=ENV,
                            cwd=str(STAGE), stdout=open(logfile, "w"), stderr=subprocess.STDOUT)


def state(name):
    p = STATE / ("%s.json" % name)
    return json.loads(p.read_text()) if p.is_file() else None


def detach(argv, tag):
    LOGS.mkdir(exist_ok=True)
    lf = LOGS / ("launch-%s-%s.log" % (tag, time.strftime("%Y%m%dT%H%M%S")))
    p = subprocess.Popen(PY + [str(Path(__file__).resolve())] + argv + ["--worker"], start_new_session=True,
                         stdin=subprocess.DEVNULL, env=ENV, cwd=str(STAGE), stdout=open(lf, "w"),
                         stderr=subprocess.STDOUT)
    print(json.dumps({"launcher_pid": p.pid, "log": str(lf), "started": now(),
                      "note": "the launcher returning does not mean its cells have finished"}, indent=1))
    return 0


# ---------------------------------------------------------------- files and ids -----------------------------------
def list_file(draw, T=600):
    return STAGE / "pools" / ("d%d-p2list.json" % draw if T == 600 else "d%d-p2list-T%d.json" % (draw, T))


def pool_files(draw, T=600):
    base = STAGE / "pools"
    name = "d%d-pools.json" % draw if T == 600 else "d%d-pools-T%d.json" % (draw, T)
    return base / name, base / ("d%d-helpers.json" % draw)


def cell_cmd(cell, case, draw, host, T=600, lanes=1, verb="run"):
    pools, helpers = pool_files(draw, T)
    return PY + [C, verb, "--cell", cell, "--case", case, "--pool-key", "d%d-T%d" % (draw, T), "--pools", str(pools),
                 "--helpers", str(helpers), "--host", host, "--lanes", str(lanes), "--T", str(T)]


def live_c():
    live = {}
    for p in STATE.glob("s2c-*.json") if STATE.is_dir() else []:
        s = json.loads(p.read_text())
        if s.get("phase") == "C" and alive(s.get("pid"), s["cell"]):
            live[s["cell"]] = s["host"]
    return live


def bhs_calls():
    """{run id: 'running'|'ended'} and {run id: host} of every BH-S session (server call files)."""
    names = ssh(STATE_HOST, "ls %s/calls 2>/dev/null" % BHS).split()
    st, hosts = {}, {}
    pre = "s2bhs-"
    for n in names:
        if n.endswith(".call.started") and n.startswith(pre):
            st.setdefault(n[len(pre):-len(".call.started")], "running")
        if n.endswith(".call.json") and n.startswith(pre):
            st[n[len(pre):-len(".call.json")]] = "ended"
    if any(v == "running" for v in st.values()):
        o = ssh(STATE_HOST, "cd %s/calls && for f in %s*.call.started; do echo $f $(cat $f); done" % (BHS, pre))
        for line in o.splitlines():
            parts = line.split()
            if len(parts) > 2:
                hosts[parts[0][len(pre):-len(".call.started")]] = parts[2].split(".")[0]
    return st, hosts


def bhs_ready(draw, dry):
    o = ssh(STATE_HOST, "python3 -I %s/tools/s2_bhs_server.py %s S-d%d-" % (BHS, "plan" if dry else "ready", draw),
            timeout=300)
    try:
        return json.loads(o.splitlines()[-1])["ready"]
    except (ValueError, IndexError, KeyError):
        return None


def bhs_prepared(draw):
    p = STAGE / "bhs" / "inputs" / "own.json"
    return p.is_file() and str(draw) in json.loads(p.read_text())


# ---------------------------------------------------------------- room ---------------------------------------------
def room(kind, hosts, per_host, per_host_s, max_cells, max_sessions, pending):
    """(host or None, facts). pending: {item: (kind, host, t)} launched by this worker and not yet seen running."""
    need = 1 if kind == "bhs" else PEAK_C
    st, bhost = bhs_calls()
    cl = live_c()
    per = {h: 0 for h in hosts}
    for h in cl.values():
        per[h] = per.get(h, 0) + PEAK_C
    run_b = [r for r, v in st.items() if v == "running"]
    for r in run_b:
        per[bhost.get(r)] = per.get(bhost.get(r), 0) + 1
    for it, (k, h, t) in pending.items():
        if k == "bhs" and it not in st and time.time() - t < 120:   # launched, call.started not yet written
            per[h] = per.get(h, 0) + 1
            run_b.append(it)
        if k == "c" and it not in cl and time.time() - t < 120:     # spawned, state not yet seen alive
            per[h] = per.get(h, 0) + PEAK_C
    own = PEAK_C * len(cl) + len(run_b) + sum(PEAK_C for it, (k, h, t) in pending.items()
                                               if k == "c" and it not in cl and time.time() - t < 120)
    g = gate_detail()
    others = max(0, g["gate"] - g["ours"])
    ld = {h: load(h) for h in hosts}
    cper = {}
    for h in cl.values():
        cper[h] = cper.get(h, 0) + 1
    free = [h for h in hosts if ld[h] <= LOAD_MAX and per.get(h, 0) + need <= per_host_s
            and (kind == "bhs" or cper.get(h, 0) < per_host)]
    free.sort(key=lambda h: ld[h] + 8 * per.get(h, 0))
    ok = own + need <= max_sessions and others + own + need <= GATE_TOTAL and (kind == "bhs" or len(cl) < max_cells)
    facts = {"own": own, "need": need, "gate": g["gate"], "gate_ours_labelled": g["ours"], "others": others,
             "c": len(cl), "bhs": len(run_b), "free": free, "loads": ld}
    return (free[0] if ok and free else None), facts


C_SERVER_TOOLS = ("s2_server.py", "s2_at_server.py", "s2_runner.py")    # = s2_cell.SERVER_TOOLS


def sha256_local(n):
    import hashlib
    return hashlib.sha256((HERE / n).read_bytes()).hexdigest()


def staged_c_tools(host):
    """Read only: {name: sha256} of the C cell tools staged on the server (sha256sum; starts no tool)."""
    out = ssh(host, "cd %s 2>/dev/null && sha256sum %s" % (shlex.quote(SP.SERVER_TOOLS), " ".join(C_SERVER_TOOLS)))
    return {ln.split()[1]: ln.split()[0] for ln in out.splitlines() if len(ln.split()) == 2}


def stage_c_tools(host, tag, lf=None):
    """Stage the C cell tools once. The staged directory is shared by every running C cell of every draw, and staging
    (scp) rewrites the files in place, so a cell step starting during the copy could read a partial file. Hence:
    skip when the server copies already equal the local files; refuse (rc 3) to re-stage different files while any
    C cell is live; stage only when nothing would be disturbed."""
    want = {n: sha256_local(n) for n in C_SERVER_TOOLS}
    if staged_c_tools(host) == want:
        log(lf, "C tools already staged with the same sha256: not re-staged (%s)" % tag)
        return 0
    live = live_c()
    if live:
        log(lf, "refused to re-stage C tools: server copies differ from local and C cells are live %s" % sorted(live))
        return 3
    return run(PY + [C, "stage", "--host", host], LOGS / ("stage-%s.json" % tag))


# ---------------------------------------------------------------- queue ---------------------------------------------
def build_queue(draw, parts, Ts, c_T, lanes, dry, lf):
    queue = []
    if "bhs" in parts:
        have = json.loads((STAGE / "bhs" / "inputs" / "own.json").read_text()) \
            if (STAGE / "bhs" / "inputs" / "own.json").is_file() else {}
        if not bhs_prepared(draw):
            argv = PY + [BPREP, "prep", "--draws"] + sorted(set(have) | {str(draw)}, key=int) + (["--dry"] if dry
                                                                                                 else [])
            rc = run(argv, LOGS / ("bhs-prep-d%d%s.json" % (draw, "-dry" if dry else "")))
            log(lf, "s2_bhs_prep %s rc=%s (log logs/bhs-prep-d%d%s.json)" % (" ".join(argv[2:]), rc, draw,
                                                                                "-dry" if dry else ""))
            if rc:
                log(lf, "refused: s2_bhs_prep failed")
                return None
        rd = bhs_ready(draw, dry) if not dry or bhs_prepared(draw) else []
        if rd is None:
            log(lf, "refused: s2_bhs_server.py %s failed" % ("plan" if dry else "ready"))
            return None
        if dry and not bhs_prepared(draw):
            sess = []
            for T in Ts:
                lst = list_file(draw, T)
                if lst.is_file():
                    sess += [SP.bhs_id(draw, T, c) for c in json.loads(lst.read_text())["list"]]
            rd = sess
            log(lf, "dry: BH-S inputs not prepared yet; listed from the phase-2 lists: %s" % rd)
        st, _ = bhs_calls()
        want = {SP.bhs_id(draw, T, c) for T in Ts for c in CASES9}
        queue += [("bhs", r, None) for r in rd if r not in st and r in want]
    if "c" in parts:
        lst = list_file(draw, c_T)
        if not lst.is_file():
            log(lf, "refused: %s missing (s2_launch.py gather --draw %d)" % (lst.name, draw))
            return None
        cases = json.loads(lst.read_text())["list"]
        plan = [(SP.c_cell_id(draw, c, c_T, lanes), c) for c in cases]
        if not all(f.is_file() for f in pool_files(draw, c_T)):
            log(lf, "refused: pool files missing %s" % (pool_files(draw, c_T),))
            return None
        exist = [x for x, _ in plan if (STAGE / "p2" / "cells" / x).exists() or state(x) is not None]
        if exist:                       # never relaunched or touched; only the cells not yet created are queued
            log(lf, "skipped existing C cells (not relaunched, not touched): %s" % exist)
        queue += [("c", x, c) for x, c in plan if x not in exist]
    return queue


def launch(draw, parts, Ts, c_T, lanes, hosts, per_host, per_host_s, max_cells, max_sessions, dry, lf):
    if draw not in SP.DRAWS:
        log(lf, "refused: draw %d is not a stage-1 draw %s" % (draw, SP.DRAWS))
        return 2
    if not list_file(draw, 600).is_file():
        log(lf, "refused: %s missing (s2_launch.py gather --draw %d)" % (list_file(draw).name, draw))
        return 2
    queue = build_queue(draw, parts, Ts, c_T, lanes, dry, lf)
    if queue is None:
        return 2
    log(lf, "draw %d parts %s BH-S T %s C T %d lanes %d queue %s" % (draw, parts, Ts, c_T, lanes,
                                                                     [x for _, x, _ in queue]))
    if dry:
        for k, x, c in queue:
            log(lf, "plan %s: %s" % (x, "setsid nohup bash %s/tools/s2_bhscall.sh %s on <host> (zero model)" % (BHS, x)
                                     if k == "bhs" else "caffeinate -i " + " ".join(cell_cmd(x, c, draw, "<host>",
                                                                                             c_T, lanes))))
        for kind in ("bhs", "c"):
            h, facts = room(kind, hosts, per_host, per_host_s, max_cells, max_sessions, {})
            log(lf, "dry: room now for a %s item: host %s %s" % (kind, h, {a: b for a, b in facts.items()}))
        log(lf, "dry: nothing launched, nothing written")
        return 0
    if any(k == "c" for k, _, _ in queue) and stage_c_tools(hosts[0], "d%d" % draw, lf):
        log(lf, "not launched: staging the cell tools failed (logs/stage-d%d.json)" % draw)
        return 2
    STATE.mkdir(exist_ok=True)
    pending = {}
    for k, x, c in queue:
        t_end = time.time() + 3600
        while True:
            h, facts = room(k, hosts, per_host, per_host_s, max_cells, max_sessions, pending)
            if h or time.time() > t_end:
                break
            log(lf, "waiting for %s: %s" % (x, {a: b for a, b in facts.items() if a != "loads"}))
            time.sleep(30)
        if not h:
            log(lf, "%s NOT launched: no room for 60 min (%s)" % (x, facts))
            continue
        if k == "bhs":
            ssh(h, "mkdir -p %s/logs; cd /; setsid nohup bash %s/tools/s2_bhscall.sh %s </dev/null "
                   ">%s/logs/%s.call.out 2>&1 &" % (BHS, BHS, shlex.quote(x), BHS, x), timeout=60)
            pending[x] = ("bhs", h, time.time())
            time.sleep(10)
            st, _ = bhs_calls()
            log(lf, "launched BH-S %s on %s (%s) %s" % (x, h, st.get(x, "NO call.started yet"),
                                                       {a: b for a, b in facts.items() if a != "loads"}))
        else:
            p = spawn(cell_cmd(x, c, draw, h, c_T, lanes), LOGS / ("%s.log" % x))
            pending[x] = ("c", h, time.time())
            s = {"phase": "C", "cell": x, "case": c, "draw": draw, "T": c_T, "lanes": lanes, "host": h, "pid": p.pid,
                 "gate": facts["gate"], "load": facts["loads"][h], "launched": now(), "launched_epoch": time.time(),
                 "cmd": "caffeinate -i " + " ".join(cell_cmd(x, c, draw, h, c_T, lanes))}
            (STATE / ("%s.json" % x)).write_text(json.dumps(s, indent=1) + "\n")
            log(lf, "spawned %s on %s pid=%s %s" % (x, h, p.pid, {a: b for a, b in facts.items() if a != "loads"}))
        time.sleep(20)
    log(lf, "launcher finished (BH-S sessions and cells run in their own sessions; this does not mean they ended)")
    return 0


# ---------------------------------------------------------------- preflight / status / finish -----------------------
def preflight(draw, host):
    out = {"draw": draw, "now": now()}
    lst = list_file(draw)
    if not lst.is_file():
        out["refused"] = "%s missing (gather first)" % lst.name
        print(json.dumps(out, indent=1))
        return 2
    cases = json.loads(lst.read_text())["list"]
    out["c_list"] = cases
    if cases:
        rc = stage_c_tools(host, "preflight-d%d" % draw)
        out["stage_tools_rc"] = rc
        c = cases[0]
        p = subprocess.run(cell_cmd(SP.c_cell_id(draw, c), c, draw, host, verb="preflight"), capture_output=True,
                           text=True, env=ENV, cwd=str(STAGE))
        try:
            out["cell_preflight"] = json.loads(p.stdout[p.stdout.index("{"):])
        except ValueError:
            out["cell_preflight"] = {"rc": p.returncode, "stdout": p.stdout[-800:], "stderr": p.stderr[-800:]}
    out["bhs_plan"] = bhs_ready(draw, True) if bhs_prepared(draw) else "inputs not prepared (s2_launch.py bhs --dry)"
    out["gate"] = gate_detail()
    print(json.dumps(out, indent=1, default=str))
    return 0 if (out.get("cell_preflight") or {}).get("preflight_ok", not cases) else 1


def c_row(cell):
    s = state(cell) or {}
    d = STAGE / "p2" / "cells" / cell
    rec = json.loads((d / "cell.json").read_text()) if (d / "cell.json").is_file() else {}
    run_ = alive(s.get("pid"), cell) if s else False
    return {"cell": cell, "host": s.get("host"), "state": "running" if run_ else (
        ("ended" if rec.get("ended_utc") else "driver gone, record not ended") if s else "not launched"),
        "launched": s.get("launched"), "outcome": rec.get("outcome"), "end": (rec.get("end") or {}).get("reason"),
        "tracks": {k: v.get("state") for k, v in (rec.get("tracks") or {}).items()},
        "credits": {t: (v.get("case_s"), v.get("how")) for t, v in (rec.get("credits") or {}).items()
                    if v.get("credited")}}


def status(draws, remote):
    out = {"now": now()}
    if remote:
        out["gate"] = gate_detail()
        out["loads"] = {h: load(h) for h in HOSTS}
        st, hosts = bhs_calls()
    for d in draws:
        for T in (600, 450):
            lst = list_file(d, T)
            if lst.is_file():
                cases = json.loads(lst.read_text())["list"]
                out["c-d%d-T%d" % (d, T)] = [c_row(SP.c_cell_id(d, c, T)) for c in cases
                                             if T == 600 or state(SP.c_cell_id(d, c, T))]
                if remote:
                    out["bhs-d%d-T%d" % (d, T)] = {SP.bhs_id(d, T, c): "%s@%s" % (st.get(SP.bhs_id(d, T, c),
                                                                                            "not launched"),
                                                                                     hosts.get(SP.bhs_id(d, T, c), "-"))
                                                   for c in cases}
    print(json.dumps(out, indent=1, default=str))
    return 0


def finish(draw, host):
    lf = LOGS / "finish.log"
    st, _ = bhs_calls()
    running_b = sorted(r for r, v in st.items() if v == "running" and r.startswith("S-d%d-" % draw))
    running_c = sorted(c for c in live_c() if c.startswith("s2c-d%d-" % draw))
    g = gate_detail("d%d-" % draw)
    if running_b or running_c or g["ours"]:
        log(lf, "finish d%d refused: still running BH-S %s, C %s, gate slots labelled %s: %s" % (
            draw, running_b, running_c, SP.LABEL, g))
        return 2
    rc_b = run(PY + [SHOW, "bhs-check", "--draw", str(draw), "--ssh-host", host, "--save", "--a8-audit"],
               LOGS / ("finish-bhs-d%d.txt" % draw))
    cells = sorted(p.stem for p in STATE.glob("s2c-d%d-*.json" % draw)) if STATE.is_dir() else []
    rc_c = run(PY + [SHOW, "check", *cells, "--ssh-host", host, "--save", "--a8-audit"], LOGS / ("finish-c-d%d.txt" % draw)) \
        if cells else 0
    CHK = STAGE / "checks"
    CHK.mkdir(exist_ok=True)
    rc_t = run(PY + [SHOW, "table", "--draw", str(draw)], CHK / ("d%d-table.md" % draw))
    log(lf, "finish d%d: bhs-check rc=%s (logs/finish-bhs-d%d.txt), C checks rc=%s for %d cells "
            "(logs/finish-c-d%d.txt), table rc=%s (checks/d%d-table.md)" % (draw, rc_b, draw, rc_c, len(cells), draw,
                                                                            rc_t, draw))
    return 0 if not (rc_b or rc_c or rc_t) else 1


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    verbs = ("gather", "bhs", "c", "p2", "preflight", "status", "finish")
    if not a or a[0] not in verbs:
        print(__doc__)
        return 2

    def opt(k, default=None):
        return a[a.index(k) + 1] if k in a[:-1] else default
    hosts = opt("--hosts", ",".join(HOSTS)).split(",")
    draw = int(opt("--draw")) if opt("--draw") else None
    dry, worker = "--dry" in a, "--worker" in a
    LOGS.mkdir(exist_ok=True)
    if a[0] == "status":
        return status([draw] if draw else list(SP.DRAWS[:3]), "--remote" in a)
    if draw is None:
        print("%s needs --draw" % a[0])
        return 2
    if draw in SP.VOID_DRAWS or draw not in SP.DRAWS:
        print("refused: draw %d is %s; stage-2 draws are %s" % (
            draw, "void (stage-1 tool fault)" if draw in SP.VOID_DRAWS else "not a stage-1 draw", SP.DRAWS))
        return 2
    if a[0] == "gather":
        argv = PY + [GATHER, "check" if dry else "gather", "--draw", str(draw)] + \
            ([] if dry else ["--ssh-host", opt("--ssh-host", STATE_HOST)])
        return subprocess.run(argv, env=ENV, cwd=str(STAGE)).returncode
    if a[0] == "preflight":
        return preflight(draw, opt("--host", "eda-1"))
    if a[0] == "finish":
        return finish(draw, opt("--ssh-host", STATE_HOST))
    Ts = [int(x) for x in opt("--T", "450,600" if a[0] in ("bhs", "p2") else "600").split(",")]
    if not set(Ts) <= set(SP.TS) or (a[0] == "c" and len(Ts) != 1) or opt("--lanes", "1") not in ("1", "2"):
        print("--T from 450,600 (c: exactly one), --lanes 1|2")
        return 2
    parts = {"bhs": ["bhs"], "c": ["c"], "p2": ["bhs", "c"]}[a[0]]
    c_T = Ts[0] if a[0] == "c" else 600
    if not dry and not worker:
        return detach([x for x in a if x != "--worker"], "%s-d%d" % (a[0], draw))
    lf = None if dry else LOGS / "launcher.log"
    return launch(draw, parts, Ts, c_T, int(opt("--lanes", "1")), hosts, int(opt("--per-host", "1")),
                  int(opt("--per-host-sessions", "3")), int(opt("--max-cells", "4")), int(opt("--max-sessions", "10")),
                  dry, lf)


if __name__ == "__main__":
    raise SystemExit(main())
