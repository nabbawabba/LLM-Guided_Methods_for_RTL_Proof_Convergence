#!/usr/bin/env python3
"""Stage 4 launcher (client side) of the all-8 rerun: draws 41 / 42 / 43 of B0, BC and M1 on `rf_ram`, 1,800 s, eight
engine jobs, nine cases (81 cells). Stage AI's dispatch-ai.py with the stage-4 roots, three draws, the two reaping
fixes (markers after a newline; a pgrep pattern that cannot match its own command line), and a width + settings
check of every finished cell (tools/s4_check.py). With no subcommand it prints this help and exits.

  python3 -B tools/s4.py plan-check                      # zero model, zero ssh: renders, ids, write locations
  python3 -B tools/s4.py preflight [--cells CELL ...]    # zero model: stage server tools, sha on eda-1..4, pins clean,
                                                         #   B0 dry commands vs Stage AI, BC/M1 launcher preflight
  python3 -B tools/s4.py launch ARM [ARM ...] [--draws 41 42 43] [--cases ...] [--dry]   # MODEL CALLS (bc, m1)
  python3 -B tools/s4.py finish                          # audit + check every ended cell not yet checked; summary
  python3 -B tools/s4.py show [--draw D] [CASE ...]      # table (tools/s4_show.py)
  python3 -B tools/s4.py check CELL [CELL ...]           # width + settings + validity (tools/s4_check.py)

launch: ARM in m1 bc b0 or 'all' (= m1 bc b0). Tasks are ordered by draw, then by the arm order given, then by case
(add xori srai jalr sw bge andi sb slt). Each BC / M1 cell runs `tools/s4_local.py run ...` as its own session
(start_new_session, stdin /dev/null, stage-4/bin first on PATH: ssh with keep-alives); each B0 call runs detached on
the server (setsid nohup tools/s4b0run.sh). Stopping this process never stops a cell; it is the one that audits and
checks them, so do not stop it while it owns running drivers. A launcher that has returned does not mean its cells
have finished: `finish` and `show` read the records.
launch rule (resources only, not a setting of any cell): shared gate count ($FP/.jasper-run-slots) <= --gate-max
(default 9), read again just before each spawn; host 1-minute load <= --load-max (24); least-loaded eligible host first;
at most --max-cells (10) stage-4 cells in flight (each holds at most one Jasper session at a time); at most --per-host
(3) stage-4 sessions per host; at most one BC / M1 cell per host (the frozen launcher's host lane enforces it too);
hosts eda-1..4 for both kinds. Meant to run alone (this series runs last); if another stage is live, lower
--max-cells to 10 minus its sessions.
resumable: a cell with a state file, a local cell directory or a driver log, or a B0 case with a server call
directory, is never relaunched; live drivers and live B0 calls found at start are adopted; ended ones are checked.
Log: stage-4/dispatch.log (system clock), last line contains 'dispatcher finished'.
"""
import argparse
import json
import os
import subprocess
import sys
import time

TOOLS = os.path.dirname(os.path.abspath(__file__))
STAGE = os.path.dirname(TOOLS)                                      # all8-rerun-2026-12-07/stage-4
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
A = FP + "/artifacts/all8-rerun-20261207/stage-4"
REF_AREA = FP + "/artifacts/boundary-rfram-20261201/stage-ai"
CASES = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
ARMS = ["m1", "bc", "b0"]
DRAWS = [41, 42, 43]
HOSTS = ["eda-1", "eda-2", "eda-3", "eda-4"]
POLL, BOUND, PREFLIGHT_TRIES = 30, 20 * 3600, 10
CFG = {"gate_max": 9, "load_max": 24.0, "max_cells": 10, "per_host": 3}
S4L = os.path.join(TOOLS, "s4_local.py")
SHOW = os.path.join(TOOLS, "s4_show.py")
CHECK = os.path.join(TOOLS, "s4_check.py")
OWN_SERVER_TOOLS = {"b0-tools/s4b0run.sh": os.path.join(TOOLS, "s4b0run.sh"),
                    "tools/s4_width.py": os.path.join(TOOLS, "s4_width.py")}
ENV = dict(os.environ, PATH=os.path.join(STAGE, "bin") + ":" + os.environ.get("PATH", ""))
LOG, STATE, LOGS = os.path.join(STAGE, "dispatch.log"), os.path.join(STAGE, "state"), os.path.join(STAGE, "logs")
DRY = False


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def log(m):
    line = now() + " " + m
    if not DRY:
        with open(LOG, "a") as f:
            f.write(line + "\n")
    print(line, flush=True)


def ssh(h, cmd, timeout=40, stdin=None):
    try:
        return subprocess.run(["ssh"] + ([] if stdin is not None else ["-n"]) +
                              ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10", h, cmd], env=ENV, input=stdin,
                              capture_output=True, text=True, timeout=timeout,
                              **({} if stdin is not None else {"stdin": subprocess.DEVNULL})).stdout.strip()
    except Exception:
        return ""


def sha_local(path):
    import hashlib
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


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


def name_of(arm, c, d):
    return "a8-%s-%s-%d" % ({"m1": "m1r", "bc": "bc", "b0": "b0"}[arm], c, d)


def local_argv(arm, c, d, h):
    return [sys.executable, "-B", S4L, "run", "--label", {"m1": "M1R", "bc": "BC"}[arm], "--case", c,
            "--draw", str(d), "--host", h]


def b0_paths(d):
    tag = "rehearsal-b0-60" if d == 0 else "b0-1800-d%d" % d
    return "%s/%s" % (A, tag), "%s/%s-calls" % (A, tag)


def b0_cmd(c, d, g, seconds=1800):
    return ("cd /; setsid nohup bash %s/b0-tools/s4b0run.sh b %s %d %d %s </dev/null >%s/logs/b0-%s-%d.nohup.log 2>&1 &"
            % (A, c, seconds, d, g, A, c, d))


def b0_pgrep(c, d, seconds=1800):
    """A pgrep pattern whose own command line cannot match: '[s]4b0run' matches 's4b0run' but not '[s]4b0run'."""
    return "pgrep -f '[s]4b0run.sh b %s %d %d' >/dev/null && echo yes || echo no" % (c, seconds, d)


def alive(pid, must=""):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
        if done:
            return False
    except ChildProcessError:
        pass
    if must:
        cmd = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout
        return must in cmd
    return True


def parse_b0_state(out):
    """Parse the marker stream of b0_server_state. Every marker is printed after an `echo`, so it starts its own line
    even when the file before it has no final newline; a marker glued to content is tolerated anyway."""
    res, cur, mode, buf = {}, None, None, {"s": [], "j": []}
    for line in out.splitlines():
        line = line.rstrip()
        if not line.startswith("@@") and line.endswith(("@@json", "@@end")):
            m = "@@json" if line.endswith("@@json") else "@@end"
            if cur:
                buf[mode].append(line[:-len(m)])
            line = m
        if line.startswith("@@") and line not in ("@@json", "@@end"):
            f = line[2:].split()
            cur, mode, buf = (int(f[0]), f[1]), "s", {"s": [], "j": []}
            res[cur] = [f[2] == "dir", "", None]
        elif line == "@@json":
            mode = "j"
        elif line == "@@end" and cur:
            res[cur][1] = "\n".join(buf["s"]).strip()
            try:
                res[cur][2] = json.loads("\n".join(buf["j"])) if "".join(buf["j"]).strip() else None
            except ValueError:
                res[cur][2] = None
            cur = None
        elif cur:
            buf[mode].append(line)
    return res


def b0_server_state(pairs):
    """{(draw, case): [call_dir_exists, started_line, call_json]} in one ssh, read only."""
    parts = []
    for d, c in pairs:
        _, calls = b0_paths(d)
        parts.append("x=%s/%s; echo; echo \"@@%d %s $( [ -d $x ] && echo dir || echo nodir )\"; cat $x/call.started "
                     "2>/dev/null; echo; echo '@@json'; cat $x/call.json 2>/dev/null; echo; echo '@@end'"
                     % (calls, c, d, c))
    out = ""
    for h in HOSTS:
        out = ssh(h, "; ".join(parts), 90)
        if "@@" in out:
            break
    return parse_b0_state(out) if "@@" in out else None


def dispatched_local(cell):
    return os.path.exists("%s/%s.json" % (STATE, cell)) or os.path.isdir(os.path.join(STAGE, "cells", cell)) or \
        os.path.exists("%s/%s.log" % (LOGS, cell))


def host_sessions(live):
    n = {h: 0 for h in HOSTS}
    for t in live.values():
        n[t["host"]] = n.get(t["host"], 0) + 1
    return n


def choose(kind, live, loads=None):
    n = host_sessions(live)
    busy_lane = {t["host"] for t in live.values() if t["kind"] == "local"}
    ld = loads if loads is not None else {h: load(h) for h in HOSTS}
    ok = [h for h in HOSTS if ld[h] <= CFG["load_max"] and n.get(h, 0) + 1 <= CFG["per_host"]
          and not (kind == "local" and h in busy_lane)]
    return (min(ok, key=ld.get) if ok else None), ld


def check_cell(name):
    rc = run([sys.executable, "-B", CHECK, name], "%s/check-%s.out" % (LOGS, name))
    try:
        r = json.load(open(os.path.join(STAGE, "checks", name + ".json")))
        return rc, ("VALID" if r.get("valid") else "INVALID(%d problems: %s)" % (len(r["problems"]),
                                                                                  "; ".join(r["problems"])[:300])), r
    except (OSError, ValueError):
        return rc, "CHECK FAILED TO RUN", None


def audit_local(t, procs):
    cell = t["name"]
    p = procs.get(t["pid"])
    rc = p.returncode if p is not None else None
    arc = run([sys.executable, "-B", SHOW, "--audit", cell], "%s/audit-%s.json" % (LOGS, cell))
    summary = ""
    try:
        f = json.load(open("%s/audit-%s.json" % (LOGS, cell)))
        summary = "valid=%s rd=%s pc=%s" % (f.get("valid_reading"), f["credit_seconds"]["rd"], f["credit_seconds"]["pc"])
        if cell.startswith("a8-m1r-"):
            summary += " helper_rounds=%s helpers_proved=%s" % (f.get("helper_rounds_used"), f.get("helpers_proved"))
    except Exception as exc:
        summary = "audit output unreadable (%s)" % type(exc).__name__
    _, verdict, _ = check_cell(cell)
    log("ended %s host=%s driver_rc=%s load=%s gate=%s audit_rc=%s %s s4_check=%s"
        % (cell, t["host"], rc, load(t["host"]), gate(), arc, summary, verdict))
    t["audited"], t["s4_check"] = now(), verdict
    json.dump(t, open("%s/%s.json" % (STATE, cell), "w"), indent=1)


def end_b0(t, call):
    if call:
        _, verdict, r = check_cell(t["name"])
        log("ended %s host=%s rc=%s audit_rc=%s jobs=%s head=%s credit=%s load=%s gate=%s s4_check=%s"
            % (t["name"], t["host"], call.get("rc"), call.get("audit_rc"), call.get("engine_jobs"),
               (call.get("worktree_head") or "")[:8], (r or {}).get("credit_seconds"), load(t["host"]), gate(), verdict))
        t["s4_check"] = verdict
    else:
        log("ended %s host=%s WITHOUT call.json (process gone; technically invalid unless the record appears) "
            "load=%s gate=%s" % (t["name"], t["host"], load(t["host"]), gate()))
    t["audited"] = now()
    json.dump(t, open("%s/%s.json" % (STATE, t["name"]), "w"), indent=1)


def b0_gone(t):
    """True only when the host answers twice that no s4b0run.sh process of this case and draw is left."""
    q = b0_pgrep(t["case"], t["draw"])
    return ssh(t["host"], q) == "no" and ssh(t["host"], q) == "no"


def build_todo(arms, cases, draws, live, procs):
    """Adopt live cells, check ended-unchecked ones (not in dry mode), and list what is still to launch."""
    srv = b0_server_state([(d, c) for d in DRAWS for c in CASES])
    if srv is None:
        return None
    todo = []
    for d in DRAWS:
        for c in CASES:
            for arm in ARMS:
                name = name_of(arm, c, d)
                sp = "%s/%s.json" % (STATE, name)
                t = json.load(open(sp)) if os.path.exists(sp) else None
                if arm == "b0":
                    has_dir, started, call = srv[(d, c)]
                    if t and not t.get("audited"):
                        if call:
                            if not DRY:
                                end_b0(t, call)
                            else:
                                log("dry: %s has ended (call.json present) and would be checked" % name)
                        elif started:
                            live[name] = t
                            log("adopted %s host=%s (call.started present, no call.json)" % (name, t["host"]))
                        elif time.time() - t.get("launched_epoch", 0) < 600:
                            live[name] = t
                            log("adopted %s host=%s (launched recently, call.started not yet seen)" % (name, t["host"]))
                        else:
                            log("%s was dispatched but has no call.started: launch refused or lost; not relaunched"
                                % name)
                            if not DRY:
                                t["audited"] = now()
                                json.dump(t, open(sp, "w"), indent=1)
                    dispatched = bool(t) or has_dir
                else:
                    if t and not t.get("audited"):
                        if alive(t["pid"], "s4_local.py"):
                            live[name] = t
                            log("adopted %s host=%s pid=%s" % (name, t["host"], t["pid"]))
                        elif DRY:
                            log("dry: %s driver has ended and would be audited and checked now" % name)
                        else:
                            audit_local(t, procs)
                    dispatched = dispatched_local(name)
                if arm in arms and c in cases and d in draws and not dispatched:
                    todo.append((d, arm, c))
    order = {arm: i for i, arm in enumerate(arms)}
    todo.sort(key=lambda x: (draws.index(x[0]), order[x[1]], cases.index(x[2])))
    return todo


def stage_server():
    """Zero model, zero Jasper, idempotent: the six Stage I tools (s4_local stage) and the two own tools, read-only,
    sha256-checked on every host. An own tool already staged with other bytes is refused, never overwritten."""
    rc = run([sys.executable, "-B", S4L, "stage", "--host", HOSTS[1]], "%s/stage-tools.json" % LOGS)
    problems = [] if rc == 0 else ["s4_local stage rc %s (logs/stage-tools.json)" % rc]
    ssh(HOSTS[1], "mkdir -p %s/logs %s/b0-tools %s/tools" % (A, A, A))
    for rel, local in OWN_SERVER_TOOLS.items():
        dst, want = "%s/%s" % (A, rel), sha_local(local)
        got = ssh(HOSTS[1], "sha256sum %s 2>/dev/null | cut -d' ' -f1" % dst)
        if not got:
            ssh(HOSTS[1], "mkdir -p %s && cat > %s.tmp && chmod a-w %s.tmp && mv -n %s.tmp %s"
                % (os.path.dirname(dst), dst, dst, dst, dst), 60, stdin=open(local).read())
        for h in HOSTS:
            got = ssh(h, "sha256sum %s 2>/dev/null | cut -d' ' -f1" % dst)
            if got != want:
                problems.append("%s on %s: sha256 %s, local %s" % (rel, h, got[:12] or "missing", want[:12]))
    return problems


def cmd_launch(a):
    global DRY
    arms = ARMS if a.arms == ["all"] else a.arms
    if not arms or set(arms) - set(ARMS) or len(set(arms)) != len(arms):
        sys.exit("ARM must be distinct values from %s, or 'all'" % ARMS)
    cases, draws = a.cases or CASES, a.draws or DRAWS
    if set(cases) - set(CASES) or len(set(cases)) != len(cases) or set(draws) - set(DRAWS):
        sys.exit("bad --cases or --draws")
    CFG.update(gate_max=a.gate_max, load_max=a.load_max, max_cells=a.max_cells, per_host=a.per_host)
    DRY = a.dry
    if not DRY:
        os.makedirs(STATE, exist_ok=True)
        os.makedirs(LOGS, exist_ok=True)
        pidf = STATE + "/dispatcher.pid"
        if os.path.exists(pidf):
            try:
                old = int(open(pidf).read().split()[0])
            except (ValueError, IndexError):
                old = None
            if old and old != os.getpid() and alive(old, "s4.py"):
                sys.exit("another stage-4 dispatcher is live (pid %s)" % old)
        open(pidf, "w").write("%d %s\n" % (os.getpid(), now()))
    live, procs = {}, {}
    todo = build_todo(arms, cases, draws, live, procs)
    if todo is None:
        log("dispatcher finished: could not read the server state of the B0 calls; nothing launched")
        return 1
    log("start arms=%s draws=%s cases=%s cfg=%s todo=%d %s live=%s dry=%s"
        % (arms, draws, cases, CFG, len(todo), [name_of(x[1], x[2], x[0]) for x in todo], sorted(live), DRY))
    if DRY:
        g = gate()
        sim, failed = dict(live), set()
        ld0 = {h: load(h) for h in HOSTS}
        for d, arm, c in todo:
            kind = "b0" if arm == "b0" else "local"
            if kind in failed:
                continue
            h, ld = choose(kind, sim, ld0)
            why = []
            if g > CFG["gate_max"]:
                why.append("gate %d > %d" % (g, CFG["gate_max"]))
            if len(sim) >= CFG["max_cells"]:
                why.append("%d cells in flight" % len(sim))
            if not h:
                why.append("no eligible host (loads %s, sessions %s)" % (ld, host_sessions(sim)))
            name = name_of(arm, c, d)
            log("dry: next %s gate=%s -> %s" % (name, g, "would wait: " + "; ".join(why) if why else "would launch on " + h))
            if why and h is None and len(why) == 1:
                failed.add(kind)
                continue
            if why:
                break
            if kind == "local":
                log("dry:   preflight: python3 -B %s preflight --host %s --cell %s" % (S4L, h, name))
                log("dry:   spawn (own session): %s  > %s/%s.log" % (" ".join(local_argv(arm, c, d, h)), LOGS, name))
            else:
                log("dry:   ssh %s \"%s\"" % (h, b0_cmd(c, d, g)))
            sim[name] = {"kind": kind, "host": h, "name": name}
            if len(sim) >= CFG["max_cells"]:
                log("dry: %d cells would then be in flight; the rest waits for a cell to end" % len(sim))
                break
        log("dispatcher finished (dry run: nothing launched, nothing written)")
        return 0

    problems = stage_server()
    log("staging check: %s" % ("ok" if not problems else "FAILED " + "; ".join(problems)))
    if problems:
        log("dispatcher finished: staging check failed; nothing launched")
        return 1
    tries, t_end = {}, time.time() + BOUND
    while time.time() < t_end and (todo or live):
        b0_live = [k for k, t in live.items() if t["kind"] == "b0"]
        srv = b0_server_state([(live[k]["draw"], live[k]["case"]) for k in b0_live]) if b0_live else {}
        for k in list(live):
            t = live[k]
            if t["kind"] == "local":
                pr = procs.get(t["pid"])
                ended = (pr.poll() is not None) if pr is not None else not alive(t["pid"], "s4_local.py")
                if ended:
                    del live[k]
                    audit_local(t, procs)
            elif srv:
                has_dir, started, call = srv.get((t["draw"], t["case"]), (False, "", None))
                if call:
                    del live[k]
                    end_b0(t, call)
                elif time.time() - t["launched_epoch"] > 600 and b0_gone(t):
                    del live[k]
                    end_b0(t, None)
        launched = False
        if todo and len(live) < CFG["max_cells"]:
            g = gate()
            if g <= CFG["gate_max"]:
                kinds_failed = set()
                for d, arm, c in list(todo):
                    kind = "b0" if arm == "b0" else "local"
                    if kind in kinds_failed:
                        continue
                    h, ld = choose(kind, live)
                    if not h:
                        kinds_failed.add(kind)
                        continue
                    name = name_of(arm, c, d)
                    if kind == "local":
                        n = tries.get(name, 0)
                        prc = run([sys.executable, "-B", S4L, "preflight", "--host", h, "--cell", name],
                                  "%s/%s.preflight-%d.json" % (LOGS, name, n))
                        if prc:
                            tries[name] = n + 1
                            log("preflight %s host=%s rc=%s (try %d)" % (name, h, prc, tries[name]))
                            if tries[name] >= PREFLIGHT_TRIES:
                                todo.remove((d, arm, c))
                                log("%s NOT launched after %d refused preflights" % (name, PREFLIGHT_TRIES))
                            kinds_failed.add(kind)
                            continue
                    g2 = gate()
                    if g2 > CFG["gate_max"]:
                        log("gate rose to %d before launching %s; waiting" % (g2, name))
                        break
                    todo.remove((d, arm, c))
                    t = {"kind": kind, "name": name, "arm": arm, "case": c, "draw": d, "host": h, "gate": g2,
                         "load": ld[h], "launched": now(), "launched_epoch": time.time()}
                    if kind == "local":
                        pr = subprocess.Popen(local_argv(arm, c, d, h), start_new_session=True,
                                              stdin=subprocess.DEVNULL, env=ENV,
                                              stdout=open("%s/%s.log" % (LOGS, name), "w"), stderr=subprocess.STDOUT)
                        procs[pr.pid] = pr
                        t["pid"] = pr.pid
                        json.dump(t, open("%s/%s.json" % (STATE, name), "w"), indent=1)
                        live[name] = t
                        time.sleep(45)
                        log("launched %s host=%s load=%s gate=%s pid=%s alive=%s cell_dir=%s in_flight=%d"
                            % (name, h, ld[h], g2, pr.pid, pr.poll() is None,
                               os.path.isdir(os.path.join(STAGE, "cells", name)), len(live)))
                    else:
                        json.dump(t, open("%s/%s.json" % (STATE, name), "w"), indent=1)
                        live[name] = t
                        ssh(h, b0_cmd(c, d, g2))
                        time.sleep(30)
                        started = ssh(h, "cat %s/%s/call.started 2>/dev/null" % (b0_paths(d)[1], c))
                        log("launched %s host=%s load=%s gate=%s started='%s' in_flight=%d (detached on the server)"
                            % (name, h, ld[h], g2, started, len(live)))
                    launched = True
                    break
        if not launched:
            time.sleep(POLL)
    log("dispatcher finished; not launched=%s; still live=%s"
        % ([name_of(x[1], x[2], x[0]) for x in todo], sorted(live)))
    return 0


def cmd_plan_check(a):
    out = {"utc": now()}
    r = subprocess.run([sys.executable, "-B", S4L, "plan-check"], capture_output=True, text=True, env=ENV)
    pc = json.loads(r.stdout)
    out["s4_local_plan_check"] = {"ok": pc["ok"], "problems": pc["problems"], "stage_4": pc["stage_4"],
                                  "cells": len(pc["cells"])}
    b0 = {}
    for d in DRAWS:
        for c in CASES:
            got = subprocess.run(["bash", os.path.join(TOOLS, "s4b0run.sh"), "b", c, "1800", str(d)],
                                 env=dict(ENV, S4B0_DRY="1"), capture_output=True, text=True).stdout.strip()
            b0[name_of("b0", c, d)] = got
    want = {name_of("b0", c, d): ("PYTHONPATH=%s/worktrees/boundary-rfram-20261201/src python3 -B -m civ.serv_b0 run "
                                  "--case serv_insn_%s --workspace %s --cill-exp %s/references/cill-exp --out "
                                  "%s/b0-1800-d%d/serv_insn_%s --seconds 1800 --jobs 8" % (FP, c, FP, FP, A, d, c))
            for d in DRAWS for c in CASES}
    out["b0_dry"] = {"cells": len(b0), "all_as_expected": b0 == want,
                     "differing": sorted(k for k in want if b0.get(k) != want[k])}
    cells = [name_of(arm, c, d) for d in DRAWS for arm in ARMS for c in CASES]
    out["cells"] = {"total": len(cells), "list": cells}
    out["ok"] = pc["ok"] and out["b0_dry"]["all_as_expected"] and len(set(cells)) == 81
    print(json.dumps(out, indent=1))
    return 0 if out["ok"] else 1


def cmd_preflight(a):
    os.makedirs(LOGS, exist_ok=True)
    out = {"utc": now(), "problems": []}
    out["staging"] = stage_server()
    out["problems"] += out["staging"]
    heads = {}
    for wt, pin in (("worktrees/rfram-stagei-3bccd14", "3bccd143a0154657d0510c9b77162667749428d4"),
                    ("worktrees/boundary-rfram-20261201", "55e063328659f0febdbf3eacd6c760fe1282d6b5")):
        o = ssh(HOSTS[1], "git -C %s/%s rev-parse HEAD; git -C %s/%s status --porcelain | wc -l" % (FP, wt, FP, wt))
        heads[wt] = o.split()
        if o.split() != [pin, "0"]:
            out["problems"].append("%s is %s, not %s clean" % (wt, o.split(), pin))
    out["worktrees"] = heads
    ref = {}
    raw = ssh(HOSTS[1], "; ".join("echo '@@%s'; python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))"
                                   "[\"command\"])' %s/b0-1800-r3-calls/%s/call.json" % (c, REF_AREA, c) for c in CASES),
              90)
    key = None
    for line in raw.splitlines():
        if line.startswith("@@"):
            key = line[2:]
        elif key:
            ref[key] = line.strip()
    import re
    bad = []
    for d in DRAWS:
        for c in CASES:
            got = ssh(HOSTS[1], "S4B0_DRY=1 bash %s/b0-tools/s4b0run.sh b %s 1800 %d" % (A, c, d))
            if re.sub(r"--out \S+ ", "--out <OUT> ", got) != re.sub(r"--out \S+ ", "--out <OUT> ", ref.get(c, "?")) \
                    or "--out %s/b0-1800-d%d/serv_insn_%s " % (A, d, c) not in got:
                bad.append(name_of("b0", c, d))
    out["b0_commands_vs_stage_ai"] = {"compared": 27, "differing": bad}
    if bad or len(ref) != 9:
        out["problems"].append("B0 dry commands differ from Stage AI's recorded ones: %s (refs read %d)" % (bad, len(ref)))
    cells = a.cells or []
    out["bc_m1_preflight"] = {}
    for i, cell in enumerate(cells):
        h = HOSTS[i % len(HOSTS)]
        rc = run([sys.executable, "-B", S4L, "preflight", "--host", h, "--cell", cell],
                 "%s/preflight-%s-%s.json" % (LOGS, cell, h))
        out["bc_m1_preflight"][cell] = {"host": h, "rc": rc, "file": "logs/preflight-%s-%s.json" % (cell, h)}
        if rc:
            out["problems"].append("preflight %s on %s rc %s" % (cell, h, rc))
    out["gate"] = gate()
    out["loads"] = {h: load(h) for h in HOSTS}
    out["ok"] = not out["problems"]
    print(json.dumps(out, indent=1))
    return 0 if out["ok"] else 1


def cmd_finish(a):
    os.makedirs(LOGS, exist_ok=True)
    rows = {}
    for d in DRAWS:
        for c in CASES:
            for arm in ARMS:
                name = name_of(arm, c, d)
                chk = os.path.join(STAGE, "checks", name + ".json")
                if not os.path.exists(chk):
                    if arm == "b0" or os.path.exists(os.path.join(STAGE, "cells", name, "fresh.json")):
                        check_cell(name)                # writes checks/<name>.json only for a finished cell
                if os.path.exists(chk):
                    r = json.load(open(chk))
                    rows[name] = {"valid": r.get("valid"), "credit": r.get("credit_seconds"),
                                  "problems": r.get("problems")}
                else:
                    rows[name] = {"valid": None}
    summary = {"utc": now(), "cells": rows,
               "valid": sorted(k for k, v in rows.items() if v["valid"]),
               "invalid": sorted(k for k, v in rows.items() if v["valid"] is False),
               "pending": sorted(k for k, v in rows.items() if v["valid"] is None)}
    json.dump(summary, open(os.path.join(STAGE, "summary.json"), "w"), indent=1)
    print("valid %d, INVALID %d, pending %d (summary.json)" % (len(summary["valid"]), len(summary["invalid"]),
                                                                len(summary["pending"])))
    for k in summary["invalid"]:
        print("INVALID", k, "; ".join(rows[k]["problems"] or [])[:400])
    return 1 if summary["invalid"] else 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                usage=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("plan-check")
    f = sub.add_parser("preflight")
    f.add_argument("--cells", nargs="+")
    ln = sub.add_parser("launch")
    ln.add_argument("arms", nargs="+", metavar="ARM")
    ln.add_argument("--draws", nargs="+", type=int, choices=DRAWS)
    ln.add_argument("--cases", nargs="+", metavar="CASE")
    ln.add_argument("--dry", action="store_true")
    ln.add_argument("--gate-max", type=int, default=CFG["gate_max"])
    ln.add_argument("--load-max", type=float, default=CFG["load_max"])
    ln.add_argument("--max-cells", type=int, default=CFG["max_cells"])
    ln.add_argument("--per-host", type=int, default=CFG["per_host"])
    sub.add_parser("finish")
    s = sub.add_parser("show")
    s.add_argument("rest", nargs=argparse.REMAINDER)
    c = sub.add_parser("check")
    c.add_argument("cells", nargs="+")
    a = p.parse_args(argv)
    if not a.cmd:
        p.print_help()
        return 0
    if a.cmd == "launch":
        return cmd_launch(a)
    if a.cmd == "plan-check":
        return cmd_plan_check(a)
    if a.cmd == "preflight":
        return cmd_preflight(a)
    if a.cmd == "finish":
        return cmd_finish(a)
    if a.cmd == "show":
        return subprocess.run([sys.executable, "-B", SHOW] + a.rest, env=ENV).returncode
    return subprocess.run([sys.executable, "-B", CHECK] + a.cells, env=ENV).returncode


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
