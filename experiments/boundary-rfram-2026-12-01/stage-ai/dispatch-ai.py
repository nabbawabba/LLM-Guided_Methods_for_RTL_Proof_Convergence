#!/usr/bin/env python3
"""Stage AI dispatcher (client side): the third draw of M1, BC and B0 on `rf_ram`, 1,800 s, eight engine jobs, nine cases.
Launch orchestration only. The tools run unchanged; every BC / M1 driver runs in its own session (start_new_session,
stdin /dev/null, the stage-z keep-alive ssh shim first on PATH) and every B0 call is detached on the server (setsid
nohup), so stopping this process never stops a cell. Never stop it while it owns running drivers anyway: it is the
one that runs the audits.

usage:
  python3 -B stage-ai/dispatch-ai.py ARM [ARM ...] [--cases CASE ...] [--dry]
  python3 -B stage-ai/dispatch-ai.py all [--cases ...] [--dry]       # = m1 bc b0
  ARM in m1 bc b0; tasks are taken in the order the arms are given (default order m1, bc, b0 when 'all'), cases in
  the order given (default add xori srai jalr sw bge andi sb slt). With no ARM it prints this help and exits; it
  never launches anything without an explicit ARM. --dry reads gate, loads and state, prints what it would launch and
  the exact commands, and writes nothing.

cells (draw 3, the next id unused by any M1 / BC / B0 record on rf_ram):
  m1  python3 -B stage-ai/tools/rai_local.py run --label M1R --case <c> --host <h>   cell rai-m1r-<c>-3   MODEL CALLS
  bc  python3 -B stage-ai/tools/rai_local.py run --label BC  --case <c> --host <h>   cell rai-bc-<c>-3    MODEL CALLS
  b0  ssh <h> setsid nohup bash $AI/b0-tools/aib0run.sh b <c> 1800 <gate>            $AI/b0-1800-r3-calls/<c>  no model
before a BC / M1 launch: rai_local.py preflight --host <h> --cell <cell> (zero model); before a B0 launch: the
server copy of aib0run.sh must have the pinned sha256 and the case must have no call directory.

launch rule: shared gate count (ls -a $FP/.jasper-run-slots | grep -vc '^\\.') <= 7, read again just before the
spawn; host 1-minute load <= 24; least-loaded eligible host first; at most 3 Stage AI cells in flight; at most 2
Stage AI sessions per host (a BC / M1 cell or a B0 call counts 1 on its host); at most one BC / M1 cell per host (the
Stage AI lane enforces this too); BC / M1 on eda-2..4 (as Stage Z), B0 on eda-1..4. Engine jobs are fixed at 8 by
the tools. Stage AG and Stage AH processes and files are never touched.

after a cell ends: BC / M1 -> python3 -B stage-ai/tools/ai_show.py --audit <cell> (Stage O / U report + lfi_attrib
audit; zero model) into stage-ai/logs/audit-<cell>.json; B0 -> call.json rc / audit_rc and the civ.serv_b0 audit line
(written by aib0run.sh itself) are read and logged.

resumable: a cell with a state file (stage-ai/state/), a local cell directory or a driver log, or a B0 case with a
server call directory, is never relaunched; live drivers and live B0 calls found at start are adopted and tracked;
an ended-but-unaudited BC / M1 cell is audited. Log: stage-ai/dispatch-ai.log, one line per event (system clock),
host / load / gate at launch and at end; the last line contains 'dispatcher finished'.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # boundary-rfram-2026-12-01
os.chdir(ROOT)
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
AI = FP + "/artifacts/boundary-rfram-20261201/stage-ai"
CASES = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
ARMS = ["m1", "bc", "b0"]
DRAW = 3
LOCAL_HOSTS = ["eda-2", "eda-3", "eda-4"]
B0_HOSTS = ["eda-1", "eda-2", "eda-3", "eda-4"]
GATE_MAX, LOAD_MAX, MAX_CELLS, PER_HOST, POLL, BOUND = 7, 24.0, 3, 2, 30, 12 * 3600
PREFLIGHT_TRIES = 10
AIB0_SHA = "3d3f7d20d6144190bb835aaab9ef20988b936026fd7600018c947e49aa856ad7"
RAI = "stage-ai/tools/rai_local.py"
SHOW = "stage-ai/tools/ai_show.py"
ENV = dict(os.environ, PATH=os.path.join(ROOT, "stage-z/bin") + ":" + os.environ.get("PATH", ""))
LOG, STATE, LOGS = "stage-ai/dispatch-ai.log", "stage-ai/state", "stage-ai/logs"
DRY = False


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def log(m):
    line = now() + " " + m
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
    for h in LOCAL_HOSTS:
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


def cell_of(arm, c):
    return "rai-%s-%s-%d" % ({"m1": "m1r", "bc": "bc"}[arm], c, DRAW)


def name_of(arm, c):
    return cell_of(arm, c) if arm != "b0" else "b0-%s-%d" % (c, DRAW)


def local_argv(arm, c, h):
    return ["python3", "-B", RAI, "run", "--label", {"m1": "M1R", "bc": "BC"}[arm], "--case", c, "--host", h]


def b0_cmd(c, g):
    return ("cd /; setsid nohup bash %s/b0-tools/aib0run.sh b %s 1800 %s </dev/null >%s/logs/b0-%s-%d.nohup.log 2>&1 &"
            % (AI, c, g, AI, c, DRAW))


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


def b0_server_state(cases):
    """{case: (call_dir_exists, started_line, call_json)} in one ssh, read only."""
    # call.started / call.json may lack a final newline: emit one before every marker so each marker is its own line
    parts = ["for c in %s; do d=%s/b0-1800-r3-calls/$c; echo; echo \"@@$c $( [ -d $d ] && echo dir || echo nodir )\"; "
             "cat $d/call.started 2>/dev/null; echo; echo '@@json'; cat $d/call.json 2>/dev/null; echo; echo '@@end'; done"
             % (" ".join(cases), AI)]
    out = ""
    for h in LOCAL_HOSTS:
        out = ssh(h, parts[0], 60)
        if "@@" in out:
            break
    if "@@" not in out:
        return None
    res, cur, mode, buf = {}, None, None, {"s": [], "j": []}
    for line in out.splitlines():
        line = line.rstrip()
        if not line.startswith("@@") and line.endswith(("@@json", "@@end")):   # tolerate a marker glued to content
            m = "@@json" if line.endswith("@@json") else "@@end"
            if cur:
                buf[mode].append(line[:-len(m)])
            line = m
        if line.startswith("@@") and line not in ("@@json", "@@end"):
            c, d = line[2:].split()
            cur, mode, buf = c, "s", {"s": [], "j": []}
            res[c] = [d == "dir", "", None]
        elif line == "@@json":
            mode = "j"
        elif line == "@@end" and cur:
            res[cur][1] = "\n".join(buf["s"]).strip()
            try:
                res[cur][2] = json.loads("\n".join(buf["j"])) if "".join(buf["j"]).strip() else None
            except ValueError:
                res[cur][2] = None
        elif cur:
            buf[mode].append(line)
    return res


def dispatched_local(cell):
    return os.path.exists("%s/%s.json" % (STATE, cell)) or os.path.isdir("stage-ai/cells/" + cell) or \
        os.path.exists("%s/%s.log" % (LOGS, cell))


def host_sessions(live):
    n = {h: 0 for h in B0_HOSTS}
    for t in live.values():
        n[t["host"]] = n.get(t["host"], 0) + 1
    return n


def choose(kind, live):
    n = host_sessions(live)
    hosts = LOCAL_HOSTS if kind == "local" else B0_HOSTS
    busy_lane = {t["host"] for t in live.values() if t["kind"] == "local"}
    ld = {h: load(h) for h in hosts}
    ok = [h for h in hosts if ld[h] <= LOAD_MAX and n.get(h, 0) + 1 <= PER_HOST
          and not (kind == "local" and h in busy_lane)]
    return (min(ok, key=ld.get) if ok else None), ld


def audit_local(t, procs):
    cell = t["name"]
    p = procs.get(t["pid"])
    rc = p.returncode if p is not None else None
    arc = run(["python3", "-B", SHOW, "--audit", cell], "%s/audit-%s.json" % (LOGS, cell))
    summary = ""
    try:
        f = json.load(open("%s/audit-%s.json" % (LOGS, cell)))
        summary = "valid=%s rd=%s pc=%s" % (f.get("valid_reading"), f["credit_seconds"]["rd"], f["credit_seconds"]["pc"])
        if cell.startswith("rai-m1r-"):
            summary += " helper_rounds=%s helpers_proved=%s" % (f.get("helper_rounds_used"), f.get("helpers_proved"))
    except Exception as exc:
        summary = "audit output unreadable (%s)" % type(exc).__name__
    log("ended %s host=%s driver_rc=%s load=%s gate=%s audit_rc=%s %s"
        % (cell, t["host"], rc, load(t["host"]), gate(), arc, summary))
    t["audited"] = now()
    json.dump(t, open("%s/%s.json" % (STATE, cell), "w"), indent=1)


def end_b0(t, call):
    c = t["case"]
    au = ssh(t["host"], "tail -1 %s/b0-1800-r3-calls/%s/audit.out 2>/dev/null" % (AI, c))
    try:
        a = json.loads(au)
        au = "status=%s classification_matches=%s" % (a.get("status"), a.get("classification_matches"))
    except ValueError:
        au = "audit line unreadable"
    if call:
        log("ended %s host=%s rc=%s audit_rc=%s %s jobs=%s head=%s load=%s gate=%s"
            % (t["name"], t["host"], call.get("rc"), call.get("audit_rc"), au, call.get("engine_jobs"),
               (call.get("worktree_head") or "")[:8], load(t["host"]), gate()))
    else:
        log("ended %s host=%s WITHOUT call.json (process gone; technically invalid unless the record appears) "
            "load=%s gate=%s" % (t["name"], t["host"], load(t["host"]), gate()))
    t["audited"] = now()
    json.dump(t, open("%s/%s.json" % (STATE, t["name"]), "w"), indent=1)


def b0_gone(t):
    """True only when the host answers twice that no aib0run.sh process of this case is left (an ssh failure is not
    'gone')."""
    # '[a]ib0run' matches 'aib0run' but not this remote shell's own command line, which contains '[a]ib0run'
    q = "pgrep -f '[a]ib0run.sh b %s 1800' >/dev/null && echo yes || echo no" % t["case"]
    return ssh(t["host"], q) == "no" and ssh(t["host"], q) == "no"


def main(argv=None):
    global DRY
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                usage=argparse.SUPPRESS)
    p.add_argument("arms", nargs="*", metavar="ARM", help="m1, bc, b0 (in launch order) or 'all'")
    p.add_argument("--cases", nargs="+", metavar="CASE", default=None, help="subset of %s, in order" % CASES)
    p.add_argument("--dry", action="store_true", help="print what would launch; launch and write nothing")
    a = p.parse_args(argv)
    if not a.arms:
        p.print_help()
        return 0
    arms = ARMS if a.arms == ["all"] else a.arms
    if set(arms) - set(ARMS) or len(set(arms)) != len(arms):
        p.error("ARM must be distinct values from %s, or 'all'" % ARMS)
    cases = a.cases or CASES
    if set(cases) - set(CASES) or len(set(cases)) != len(cases):
        p.error("CASE must be distinct values from %s" % CASES)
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
            if old and old != os.getpid() and alive(old, "dispatch-ai.py"):
                sys.exit("another Stage AI dispatcher is live (pid %s)" % old)
        open(pidf, "w").write("%d %s\n" % (os.getpid(), now()))

    # ---- state: adopt live cells, find ended-but-unaudited ones, build the to-do list ----
    srv = b0_server_state(CASES)
    if srv is None:
        log("dispatcher finished: could not read the server state of the B0 calls; nothing launched")
        return 1
    live, procs, todo = {}, {}, []
    for c in CASES:
        for arm in ARMS:
            name = name_of(arm, c)
            sp = "%s/%s.json" % (STATE, name)
            t = json.load(open(sp)) if os.path.exists(sp) else None
            if arm == "b0":
                has_dir, started, call = srv[c]
                if t and not t.get("audited"):
                    if call:
                        if not DRY:
                            end_b0(t, call)
                        else:
                            log("dry: %s has ended (call.json present) and would be logged" % name)
                    elif started:
                        live[name] = t
                        log("adopted %s host=%s (call.started present, no call.json)" % (name, t["host"]))
                    elif time.time() - t.get("launched_epoch", 0) < 600:
                        live[name] = t
                        log("adopted %s host=%s (launched recently, call.started not yet seen)" % (name, t["host"]))
                    else:
                        log("%s was dispatched but has no call.started: launch refused or lost; not relaunched" % name)
                        if not DRY:
                            t["audited"] = now()
                            json.dump(t, open(sp, "w"), indent=1)
                dispatched = bool(t) or has_dir
            else:
                if t and not t.get("audited"):
                    if alive(t["pid"], "rai_local.py"):
                        live[name] = t
                        log("adopted %s host=%s pid=%s" % (name, t["host"], t["pid"]))
                    elif DRY:
                        log("dry: %s driver has ended and would be audited now" % name)
                    else:
                        audit_local(t, procs)
                dispatched = dispatched_local(name)
            if arm in arms and c in cases and not dispatched:
                todo.append((arm, c))
    order = {arm: i for i, arm in enumerate(arms)}
    todo.sort(key=lambda x: (order[x[0]], cases.index(x[1])))
    log("start arms=%s cases=%s todo=%s live=%s dry=%s" % (arms, cases, [name_of(*x) for x in todo], sorted(live), DRY))

    if DRY:
        g = gate()
        sim = dict(live)
        failed = set()
        for arm, c in todo:
            kind = "b0" if arm == "b0" else "local"
            if kind in failed:
                continue
            h, ld = choose(kind, sim)
            why = []
            if g > GATE_MAX:
                why.append("gate %d > %d" % (g, GATE_MAX))
            if len(sim) >= MAX_CELLS:
                why.append("%d cells in flight" % len(sim))
            if not h:
                why.append("no eligible host (loads %s, sessions %s)" % (ld, host_sessions(sim)))
            log("dry: next %s gate=%s loads=%s -> %s" % (name_of(arm, c), g, ld,
                                                       "would wait: " + "; ".join(why) if why else "would launch on " + h))
            if why and h is None and len(why) == 1:
                failed.add(kind)                     # as the live loop: try the next launchable kind
                continue
            if why:
                break
            if kind == "local":
                log("dry:   preflight: python3 -B %s preflight --host %s --cell %s" % (RAI, h, cell_of(arm, c)))
                log("dry:   spawn (own session): %s  > %s/%s.log" % (" ".join(local_argv(arm, c, h)), LOGS, cell_of(arm, c)))
            else:
                log("dry:   ssh %s \"%s\"" % (h, b0_cmd(c, g)))
            sim[name_of(arm, c)] = {"kind": kind, "host": h, "name": name_of(arm, c)}
            if len(sim) >= MAX_CELLS:
                log("dry: %d cells would then be in flight; the rest waits for a cell to end" % len(sim))
                break
        log("dispatcher finished (dry run: nothing launched, nothing written)")
        return 0

    # ---- staging checks (zero model, idempotent) ----
    rc = run(["python3", "-B", RAI, "stage", "--host", LOCAL_HOSTS[0]], "%s/stage-tools.json" % LOGS)
    shas = {h: ssh(h, "sha256sum %s/b0-tools/aib0run.sh | cut -d' ' -f1" % AI) for h in B0_HOSTS}
    log("staged rai tools rc=%s; aib0run.sh sha256 on hosts %s (pinned %s)"
        % (rc, {h: v[:8] for h, v in shas.items()}, AIB0_SHA[:8]))
    if rc or any(v != AIB0_SHA for v in shas.values()):
        log("dispatcher finished: staging check failed; nothing launched")
        return 1

    tries = {}
    t_end = time.time() + BOUND
    while time.time() < t_end and (todo or live):
        # ---- reap ----
        b0_live = [k for k, t in live.items() if t["kind"] == "b0"]
        srv = b0_server_state([live[k]["case"] for k in b0_live]) if b0_live else {}
        for k in list(live):
            t = live[k]
            if t["kind"] == "local":
                pr = procs.get(t["pid"])
                ended = (pr.poll() is not None) if pr is not None else not alive(t["pid"], "rai_local.py")
                if ended:
                    del live[k]
                    audit_local(t, procs)
            elif srv:
                has_dir, started, call = srv.get(t["case"], (False, "", None))
                if call:
                    del live[k]
                    end_b0(t, call)
                elif time.time() - t["launched_epoch"] > 600 and b0_gone(t):
                    del live[k]
                    end_b0(t, None)
        # ---- launch ----
        launched = False
        if todo and len(live) < MAX_CELLS:
            g = gate()
            if g <= GATE_MAX:
                kinds_failed = set()
                for arm, c in list(todo):
                    kind = "b0" if arm == "b0" else "local"
                    if kind in kinds_failed:
                        continue
                    h, ld = choose(kind, live)
                    if not h:
                        kinds_failed.add(kind)
                        continue
                    name = name_of(arm, c)
                    if kind == "local":
                        n = tries.get(name, 0)
                        prc = run(["python3", "-B", RAI, "preflight", "--host", h, "--cell", name],
                                  "%s/%s.preflight-%d.json" % (LOGS, name, n))
                        if prc:
                            tries[name] = n + 1
                            log("preflight %s host=%s rc=%s (try %d)" % (name, h, prc, tries[name]))
                            if tries[name] >= PREFLIGHT_TRIES:
                                todo.remove((arm, c))
                                log("%s NOT launched after %d refused preflights" % (name, PREFLIGHT_TRIES))
                            kinds_failed.add(kind)
                            continue
                    g2 = gate()
                    if g2 > GATE_MAX:
                        log("gate rose to %d before launching %s; waiting" % (g2, name))
                        break
                    todo.remove((arm, c))
                    t = {"kind": kind, "name": name, "arm": arm, "case": c, "host": h, "gate": g2, "load": ld[h],
                         "launched": now(), "launched_epoch": time.time()}
                    if kind == "local":
                        pr = subprocess.Popen(local_argv(arm, c, h), start_new_session=True, stdin=subprocess.DEVNULL,
                                              env=ENV, stdout=open("%s/%s.log" % (LOGS, name), "w"),
                                              stderr=subprocess.STDOUT)
                        procs[pr.pid] = pr
                        t["pid"] = pr.pid
                        json.dump(t, open("%s/%s.json" % (STATE, name), "w"), indent=1)
                        live[name] = t
                        time.sleep(45)
                        log("launched %s host=%s load=%s gate=%s pid=%s alive=%s cell_dir=%s in_flight=%d"
                            % (name, h, ld[h], g2, pr.pid, pr.poll() is None, os.path.isdir("stage-ai/cells/" + name),
                               len(live)))
                    else:
                        json.dump(t, open("%s/%s.json" % (STATE, name), "w"), indent=1)
                        live[name] = t
                        ssh(h, b0_cmd(c, g2))
                        time.sleep(30)
                        started = ssh(h, "cat %s/b0-1800-r3-calls/%s/call.started 2>/dev/null" % (AI, c))
                        log("launched %s host=%s load=%s gate=%s started='%s' in_flight=%d (detached on the server)"
                            % (name, h, ld[h], g2, started, len(live)))
                    launched = True
                    break
        if not launched:
            time.sleep(POLL)
    log("dispatcher finished; not launched=%s; still live=%s" % ([name_of(*x) for x in todo], sorted(live)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
