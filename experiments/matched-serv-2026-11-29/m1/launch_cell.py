#!/usr/bin/env python3
"""Matched SERV cell launcher (BC / M1) around the frozen civ pipelines. External; edits no source.

One cell = one host, one case, one arm, one fresh unique cell id, one common wall budget:

  preflight  read-only calibration: local peer vs server source (HEAD, clean tree, per-file
             SHA256), host load, live Jasper count, cell paths unused, ssh round trips, local
             clock check, claude CLI version (no model call), and the exact commands a run would use.
             Launches no Jasper and no model.
  run        the BC98/trial96 startup, unchanged: `serv_hierarchy_native start` (alu boundary),
             `serv_bc_loop init --enable-capture [--enable-m1]`, then ONE `civ.unattended run`
             (fresh case dir = fresh tool-free Opus 5.5 HIGH session and accounting). The launcher
             observes the case directory locally on a monotonic clock, never signals the child,
             then audits the native records read-only and checks that the cell has drained.
  drain      re-check a cell whose lane is still held; releases the lane only when drained.

Budget: the flow is entered through `guarded_unattended.py` (same peer, unchanged algorithm). Its t0
is the monotonic entry of the first controller `step` (the first native solve); at t0 + budget no
new controller step or model turn starts, each model wait is capped at the remaining time, and a
step already dispatched drains (nothing is killed). Everything from t0 to the last required step or
turn counts (native, model, transport, staging, controller). A cutoff is an ordinary right-censor
(`censored:wall_cutoff`), recorded apart from the native evidence. Target times are reported only
for consumer proofs re-derived by the frozen `revalidate_consumer`.
"""

import argparse
import base64
import glob
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                                  # matched-serv-2026-11-29
RUNS = ROOT / "runs"                                # local run data, one directory per cell
PEER = ROOT / "peer"                                # identical local peer of the frozen source

try:
    WORKSPACE = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    WORKSPACE = ""
if not WORKSPACE.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
REPOSITORY = WORKSPACE + "/worktrees/flow-integration125"
COMMIT = "caa0b0d"                                   # prefix of the frozen integration commit
SERVER_AREA = "artifacts/matched-serv-20261129"      # server cells: <workspace>/<area>/<cell>/{job,loop}

# Fixed matched policy (trial96 / BC98 invocations). Not options on purpose.
MODEL, EFFORT = "claude-opus-5-5", "high"
MODEL_TIMEOUT, SSH_TIMEOUT = 300, 3600
MAX_TURNS = {"BC": 2, "M1": 3}                       # 2 C rounds; M1 adds its one helper batch
ENGINE_JOBS = 2                                      # per native call, fixed by the frozen BUDGETS
PREP_TIMEOUT, AUDIT_TIMEOUT, PROBE_TIMEOUT = 1800, 1800, 120
POLL_SECONDS = 0.25
GUARD_FILE = "guard.jsonl"
CUTOFF = "wall_cutoff"

CELL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
CASE = re.compile(r"serv_insn_[a-z0-9_]+")
HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
SSH = ("ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10")
SSH_FILE = re.compile(r"ssh-([0-9]{3})-([a-z]+)\.(command|result)\.json")
MARKER = "civ-matched-probe"                         # excluded from the remote process scan


class Refused(RuntimeError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def write_new(path, data):
    """Exclusive create; never overwrites run data."""
    with open(path, "x") as handle:
        handle.write(json.dumps(data, indent=2, sort_keys=True, default=str) + "\n")


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


# --- remote (read-only probes and the two preparation commands) ----------------------------

PROBE = r'''
import glob, hashlib, json, os, subprocess, sys
repo, ws, cell = sys.argv[1:4]
def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()
def git(*a):
    r = subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None
files = sorted(glob.glob(os.path.join(repo, "src", "civ", "*.py")))
files += [p for p in [os.path.join(repo, "support", "civ.tcl")] if os.path.exists(p)]
jasper = 0
for pid in os.listdir("/proc"):
    if pid.isdigit():
        try:
            cmd = open("/proc/%s/cmdline" % pid, "rb").read().split(b"\0")
        except OSError:
            continue
        if cmd and os.path.basename(cmd[0].decode(errors="replace")) == "jg" and b"-fpv" in cmd:
            jasper += 1
print(json.dumps({
    "head": git("rev-parse", "HEAD"), "porcelain": git("status", "--porcelain"),
    "sources": {os.path.relpath(p, repo): sha(p) for p in files},
    "loadavg": open("/proc/loadavg").read().split()[:3], "cpus": os.cpu_count(),
    "live_jasper_processes": jasper, "cell_exists": os.path.lexists(cell),
    "cadencerc": os.path.isfile(os.path.join(ws, "cadencerc")),
    "cill_exp": os.path.isdir(os.path.join(ws, "references", "cill-exp")),
    "python": sys.version.split()[0], "hostname": os.uname().nodename}, sort_keys=True))
'''

AUDIT = r'''
import json, sys
from pathlib import Path
from civ import serv_hierarchy_native as native
job, ws = Path(sys.argv[1]), Path(sys.argv[2])
consumers, phases = json.loads(sys.argv[3]), json.loads(sys.argv[4])
out = {"consumers": {}, "calls": {}}
for d in consumers:
    try:
        ev = native.revalidate_consumer(job, Path(d), ws)
        out["consumers"][d] = {"ok": True, "usable": ev.get("usable"), "cut_valid": ev.get("cut_valid"),
                               "run_id": ev.get("run_id"), "problems": ev.get("problems"),
                               "targets": {t: v.get("verdict") for t, v in ev["targets"].items()}}
    except Exception as exc:
        out["consumers"][d] = {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}
for d in phases:
    row = {}
    try:
        call = json.loads((Path(d) / "record.json").read_text()).get("call") or {}
        run = Path(call["run_dir"])
        m, r = json.loads((run / "manifest.json").read_text()), json.loads((run / "result.json").read_text())
        row = {"run_id": call.get("run_id"), "engine_jobs": m.get("engine_jobs"),
               "watchdog_seconds": m.get("watchdog_seconds"), "queue_seconds": m.get("queue_seconds"),
               "created_utc": m.get("created_utc"), "hostname": m.get("hostname"),
               "outcome": r.get("outcome"), "returncode": r.get("returncode"),
               "elapsed_seconds": r.get("elapsed_seconds"), "drain_seconds": r.get("drain_seconds"),
               "retained_slot": r.get("retained_slot"), "sources_changed": r.get("sources_changed"),
               "prove_limits_seconds": call.get("prove_limits_seconds")}
    except Exception as exc:
        row = {"error": "%s: %s" % (type(exc).__name__, exc)}
    out["calls"][d] = row
print(json.dumps(out, sort_keys=True, default=str))
'''

DRAIN = r'''
import glob, json, os, sys
cell, ws, marker = sys.argv[1:4]
runs = []
for m in glob.glob(os.path.join(ws, "artifacts", "runs", "*", "manifest.json")):
    try:
        data = json.load(open(m))
    except (OSError, ValueError):
        continue
    script = str(data.get("script", ""))
    if script.startswith(cell + "/") or script.startswith(os.path.realpath(cell) + "/"):
        d = os.path.dirname(m)
        res = os.path.join(d, "result.json")
        r = json.load(open(res)) if os.path.exists(res) else None
        runs.append({"run_id": data.get("run_id"), "run_dir": d, "finished": r is not None,
                     "outcome": r and r.get("outcome"), "retained_slot": r and r.get("retained_slot")})
open_phases = sorted(p for p in glob.glob(os.path.join(cell, "job", "phases", "*"))
                     if not os.path.exists(os.path.join(p, "record.json")))
needles = [cell, os.path.realpath(cell)] + [r["run_dir"] for r in runs if not r["finished"]]
procs = []
for pid in os.listdir("/proc"):
    if pid.isdigit() and int(pid) != os.getpid():
        try:
            cmd = open("/proc/%s/cmdline" % pid, "rb").read().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if marker not in cmd and any(n in cmd for n in needles):
            procs.append({"pid": int(pid), "cmd": cmd[:400]})
print(json.dumps({"live_processes": procs, "unfinished_runs": [r for r in runs if not r["finished"]],
                  "retained_slots": [r for r in runs if r["retained_slot"]], "native_runs": len(runs),
                  "phases_without_record": open_phases}, sort_keys=True))
'''


class Server:
    def __init__(self, host, workspace, repository, log_dir=None):
        self.host, self.ws, self.repo, self.log_dir = host, workspace, repository, log_dir
        self.calls = []

    def ssh(self, remote, timeout, op):
        """One ssh call with its own span; output kept in the cell's log directory when given."""
        command = [*SSH, self.host, remote]
        started, wall = time.monotonic(), now()
        timed_out, code, out, err = False, None, b"", b""
        try:
            done = subprocess.run(command, capture_output=True, timeout=timeout, check=False)
            code, out, err = done.returncode, done.stdout, done.stderr
        except subprocess.TimeoutExpired as exc:
            timed_out, out, err = True, exc.stdout or b"", exc.stderr or b""
        span = {"op": op, "started_utc": wall, "seconds": time.monotonic() - started, "returncode": code,
                "timed_out": timed_out}
        self.calls.append(span)
        if self.log_dir is not None:
            stem = self.log_dir / f"{len(self.calls):03d}-{op}"
            for suffix, data in ((".command.json", json.dumps(command).encode()), (".stdout", out),
                                 (".stderr", err), (".result.json", json.dumps(span).encode())):
                with open(f"{stem}{suffix}", "xb") as handle:
                    handle.write(data)
        return span, out.decode(errors="replace"), err.decode(errors="replace")

    def python(self, code, *args, op, timeout, repo_path=True):
        """Run one read-only snippet from the repository directory; the code travels as one base64 word,
        so no newline or quote depends on the remote login shell."""
        env = ["env", f"PYTHONPATH={self.repo}/src", f"CIV_WORKSPACE_ROOT={self.ws}"] if repo_path else ["env"]
        boot = "import base64,sys;exec(compile(base64.b64decode(sys.argv.pop(1)),'<civ-matched>','exec'))"
        remote = shlex.join(["sh", "-c", 'cd "$1" || exit 97; shift; exec "$@"', MARKER, self.repo,
                             *env, "python3", "-B", "-c", boot, base64.b64encode(code.encode()).decode(),
                             *args, MARKER])
        span, out, err = self.ssh(remote, timeout, op)
        if span["timed_out"] or span["returncode"] != 0:
            raise Refused(f"remote {op} failed ({span}); stderr: {err.strip()[-600:]}")
        return json.loads(out)


# --- local checks ------------------------------------------------------------------------

def peer_sources():
    src = PEER / "src" / "civ"
    if not src.is_dir():
        raise Refused(f"local peer {PEER} has no src/civ; the operator prepares it first")
    files = {f"src/civ/{p.name}": sha256(p) for p in sorted(src.glob("*.py"))}
    tcl = PEER / "support" / "civ.tcl"
    if tcl.is_file():
        files["support/civ.tcl"] = sha256(tcl)
    return files


def claude_binary(given):
    path = given or os.environ.get("CIV_CLAUDE_BIN") or shutil.which("claude")
    if not path or not os.access(path, os.X_OK):
        raise Refused("claude CLI not found; pass --claude")
    return path


def validate(args):
    for name, pattern, value in (("cell", CELL, args.cell), ("case", CASE, args.case), ("host", HOST, args.host),
                                 ("lane", HOST, args.lane or args.host)):
        if not pattern.fullmatch(value or ""):
            raise Refused(f"--{name} {value!r} does not match {pattern.pattern}")
    if args.cell in ("preflight", "lanes"):
        raise Refused("--cell must not be a reserved runs/ name")
    if args.arm not in MAX_TURNS:
        raise Refused("--arm must be BC or M1")
    if not (isinstance(args.budget_seconds, (int, float)) and 0 < args.budget_seconds <= 86400):
        raise Refused("--budget-seconds must be in (0, 86400]")


def plan(args, claude):
    cell_dir = f"{args.workspace}/{SERVER_AREA}/{args.cell}"
    job, loop = f"{cell_dir}/job", f"{cell_dir}/loop"
    q = shlex.quote
    start = (f"cd {q(args.repository)} && source {q(args.workspace + '/cadencerc')} && PYTHONPATH=.:src python3 "
             f"-m civ.serv_hierarchy_native start --case {q(args.case)} --boundary {q(args.boundary)} "
             f"--serv-cill-exp {q(args.workspace + '/references/cill-exp')} --job {q(job)} "
             f"--workspace-root {q(args.workspace)}")
    init = (f"cd {q(args.repository)} && PYTHONPATH=.:src python3 -m civ.serv_bc_loop init --loop {q(loop)} "
            f"--job {q(job)} --workspace-root {q(args.workspace)} --enable-capture"
            + (" --enable-m1" if args.arm == "M1" else ""))
    case_dir = RUNS / args.cell / "case"
    # The unchanged coordinator, entered through the external wall-cutoff guard (guarded_unattended.py).
    unattended = [sys.executable, "-B", str(HERE / "guarded_unattended.py"),
                  "--budget-seconds", repr(float(args.budget_seconds)),
                  "--guard-file", str(RUNS / args.cell / GUARD_FILE), "--",
                  "run", "--case-dir", str(case_dir),
                  "--host", args.host, "--workspace", args.workspace, "--repository", args.repository,
                  "--loop", loop, "--case-id", args.case, "--model", MODEL, "--effort", EFFORT,
                  "--claude", claude, "--model-timeout", str(MODEL_TIMEOUT), "--ssh-timeout", str(SSH_TIMEOUT),
                  "--max-turns", str(MAX_TURNS[args.arm]), "--execution-class", args.execution_class,
                  "--arm", args.arm]
    return {"server_cell": cell_dir, "job": job, "loop": loop, "start": start, "init": init,
            "mkdir": f"mkdir -p {q(args.workspace + '/' + SERVER_AREA)} && mkdir {q(cell_dir)}",
            "unattended_argv": unattended, "unattended_env": {"PYTHONPATH": str(PEER / "src")}}


def preflight(args, record=True):
    """Read-only calibration; returns (report, problems). No Jasper, no model."""
    validate(args)
    claude = claude_binary(args.claude)
    commands = plan(args, claude)
    report = {"kind": "matched_cell_preflight", "utc": now(), "cell": args.cell, "host": args.host,
              "case": args.case, "arm": args.arm, "budget_seconds": args.budget_seconds,
              "local": {"hostname": socket.getfqdn(), "python": sys.version.split()[0], "executable": sys.executable,
                        "peer": str(PEER), "runs": str(RUNS)}, "commands": commands}
    problems = []
    try:
        local = peer_sources()
    except Refused as exc:
        local, problems = {}, [str(exc)]
    server = Server(args.host, args.workspace, args.repository)
    rtt = []
    for _ in range(3):
        span, _, _ = server.ssh("true", PROBE_TIMEOUT, "rtt")
        rtt.append(span["seconds"] if span["returncode"] == 0 else None)
    report["ssh_round_trip_seconds"] = rtt
    try:
        remote = server.python(PROBE, args.repository, args.workspace, commands["server_cell"],
                               op="probe", timeout=PROBE_TIMEOUT, repo_path=False)
    except (Refused, ValueError) as exc:
        remote, problems = {}, problems + [f"server probe: {exc}"]
    report["server"] = remote
    if remote:
        if not str(remote.get("head") or "").startswith(COMMIT):
            problems.append(f"server HEAD {remote.get('head')} is not {COMMIT}")
        if remote.get("porcelain"):
            problems.append("server worktree is not clean")
        if remote.get("cell_exists"):
            problems.append(f"server cell {commands['server_cell']} already exists; use a new cell id")
        for key in ("cadencerc", "cill_exp"):
            if not remote.get(key):
                problems.append(f"server {key} missing")
        if local:
            differ = sorted(k for k in set(local) | set(remote.get("sources") or {})
                            if local.get(k) != (remote.get("sources") or {}).get(k))
            if differ:
                problems.append(f"local peer and server source differ: {differ[:12]}{' ...' if len(differ) > 12 else ''}")
    report["peer_sources"] = local
    if (RUNS / args.cell).exists():
        problems.append(f"local cell {RUNS / args.cell} already exists; use a new cell id")
    lane = RUNS / "lanes" / f"{args.lane or args.host}.lock"
    if lane.exists():
        problems.append(f"lane {lane.name} is held by {read_json(lane)}; drain that cell first")
    try:
        version = subprocess.run([claude, "--version"], capture_output=True, text=True, timeout=30)
        report["claude"] = {"path": claude, "version": version.stdout.strip(), "returncode": version.returncode}
    except (OSError, subprocess.TimeoutExpired) as exc:
        problems.append(f"claude --version: {exc}")
    w0, m0 = time.time(), time.monotonic()
    time.sleep(1.0)
    report["clock"] = {"wall_minus_monotonic_over_1s": (time.time() - w0) - (time.monotonic() - m0),
                       "monotonic_resolution": time.get_clock_info("monotonic").resolution}
    report["problems"] = problems
    report["ok"] = not problems
    if record:
        folder = RUNS / "preflight"
        folder.mkdir(parents=True, exist_ok=True)
        write_new(folder / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{args.cell}-{uuid.uuid4().hex[:6]}.json",
                  report)
    return report, problems


# --- run -----------------------------------------------------------------------------------

class Monitor:
    """Local, read-only observation of the unattended case directory on the monotonic clock.

    A file's `seen` time is the first poll at which it exists, so starts and ends are observed at
    most one poll late; `before` is the previous poll. t0 uses `before` of the first step command
    and ends use `seen`, so the counted span can only be longer than the true one.
    """

    def __init__(self, case, log):
        self.case, self.log, self.seen, self.previous = case, log, {}, time.monotonic()

    def poll(self):
        t, wall = time.monotonic(), now()
        paths = glob.glob(str(self.case / "segments" / "*" / "ssh" / "ssh-*.json"))
        paths += glob.glob(str(self.case / "turns" / "*" / "reservation.json"))
        paths += glob.glob(str(self.case / "turns" / "*" / "result.json"))
        for p in sorted(paths):
            if p not in self.seen:
                self.seen[p] = {"seen": t, "before": self.previous, "utc": wall}
                self.log.write(json.dumps({"path": os.path.relpath(p, self.case), "seen_monotonic": t,
                                           "before_monotonic": self.previous, "utc": wall}) + "\n")
                self.log.flush()
        self.previous = t

    def ssh_calls(self):
        calls = {}
        for p, when in self.seen.items():
            m = SSH_FILE.fullmatch(os.path.basename(p))
            if m:
                key = (os.path.dirname(p), m.group(1))
                row = calls.setdefault(key, {"op": m.group(2), "journal": os.path.dirname(p), "seq": m.group(1)})
                if m.group(3) == "command":
                    row["start_before"], row["start_seen"] = when["before"], when["seen"]
                else:
                    row["end_seen"] = when["seen"]
                    row["span"] = read_json(p)
        return [calls[k] for k in sorted(calls)]

    def turns(self):
        rows = {}
        for p, when in self.seen.items():
            name = os.path.basename(os.path.dirname(p))
            if os.path.basename(os.path.dirname(os.path.dirname(p))) != "turns":
                continue
            row = rows.setdefault(name, {"turn": name})
            if p.endswith("reservation.json"):
                row["start_before"] = when["before"]
            else:
                row["end_seen"] = when["seen"]
                result = read_json(p) or {}
                row.update({k: result.get(k) for k in ("returncode", "timed_out", "launch",
                                                       "provider_process_seconds")})
        return [rows[k] for k in sorted(rows)]


def lane_claim(lane, cell):
    folder = RUNS / "lanes"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{lane}.lock"
    try:
        write_new(path, {"cell": cell, "claimed_utc": now(), "local_host": socket.getfqdn(), "pid": os.getpid()})
    except FileExistsError:
        raise Refused(f"lane {lane} is held by {read_json(path)}; drain that cell before the next one") from None
    return path


def drain_check(server, cell_dir, case, child_exited):
    probe = server.python(DRAIN, cell_dir, server.ws, MARKER, op="drain", timeout=600, repo_path=False)
    inflight = (case / "inflight.json").exists()
    drained = child_exited and not probe["live_processes"] and not probe["unfinished_runs"]
    return {"utc": now(), "drained": drained, "local_child_exited": child_exited,
            "inflight_marker_retained": inflight, **probe,
            "note": "drained = the local coordinator exited, no server process names this cell or one of its "
                    "unfinished native runs, and every native run of this cell has a result. A retained "
                    "inflight marker additionally needs the operator's `civ.unattended reconcile`."}


def run(args):
    report, problems = preflight(args, record=False)
    if problems:
        raise Refused("preflight failed: " + "; ".join(problems))
    commands = report["commands"]
    cell = RUNS / args.cell
    lane = lane_claim(args.lane or args.host, args.cell)
    try:
        cell.mkdir(parents=True)                           # unique; never reused
    except OSError:
        lane.unlink()                                      # our own fresh claim; nothing ran
        raise Refused(f"local cell {cell} could not be created exclusively") from None
    logs = cell / "ssh"
    logs.mkdir()
    write_new(cell / "cell.json", {"kind": "matched_serv_cell", "created_utc": now(), "cell": args.cell,
                                   "host": args.host, "lane": lane.stem, "case": args.case, "arm": args.arm,
                                   "boundary": args.boundary, "budget_seconds": args.budget_seconds,
                                   "model": MODEL, "effort": EFFORT, "max_turns": MAX_TURNS[args.arm],
                                   "max_c_rounds": 2, "max_candidates": 3, "shapes": "hold_v1+capture_v1",
                                   "m1": args.arm == "M1", "engine_jobs_per_call": ENGINE_JOBS,
                                   "execution_class": args.execution_class, "commit": COMMIT,
                                   "launcher_sources": {n: sha256(HERE / n) for n in
                                                        ("launch_cell.py", "guarded_unattended.py")},
                                   "preflight": report})
    server = Server(args.host, args.workspace, args.repository, logs)
    result = {"cell": args.cell, "stage": "prepare", "outcome": None}
    child = None
    try:
        for op in ("mkdir", "start", "init"):
            span, out, err = server.ssh(commands[op], PREP_TIMEOUT, op)
            if span["timed_out"] or span["returncode"] != 0:
                result.update(stage=op, outcome=f"refused:{op}",
                              note="preparation failed or is uncertain; nothing after it ran; not retried")
                return finish(cell, server, result, None, lane, commands, child_exited=not span["timed_out"])
        result["stage"] = "unattended"
        env = dict(os.environ, **commands["unattended_env"], PYTHONDONTWRITEBYTECODE="1")
        with open(cell / "unattended.stdout", "xb") as out, open(cell / "unattended.stderr", "xb") as err, \
                open(cell / "observed.jsonl", "x") as log:
            monitor = Monitor(cell / "case", log)
            launched_wall, launched = time.time(), time.monotonic()
            # Own session: a terminal Ctrl-C reaches only this launcher, never the flow.
            child = subprocess.Popen(commands["unattended_argv"], cwd=str(cell), env=env, stdout=out, stderr=err,
                                     stdin=subprocess.DEVNULL, start_new_session=True)
            result["child_pid"] = child.pid
            while child.poll() is None:
                monitor.poll()
                time.sleep(POLL_SECONDS)
            monitor.poll()
            exited, exited_wall = time.monotonic(), time.time()
        result["child_returncode"] = child.returncode
        result.update(timing(args, monitor, launched, launched_wall, exited, exited_wall))
        return finish(cell, server, result, monitor, lane, commands, child_exited=True)
    except KeyboardInterrupt:
        result.update(outcome="launcher_interrupted",
                      note="the launcher stopped observing; the flow (own session) was NOT signalled and may "
                           "still run; the lane stays held; run `drain` later")
        write_new(cell / "interrupted.json", dict(result, utc=now()))
        raise


def read_guard(path):
    """The guard's JSON lines (monotonic seconds of the same machine clock as this launcher)."""
    rows = []
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return rows
    for line in lines:
        try:
            rows.append(json.loads(line))
        except ValueError:
            rows.append({"event": "unreadable_line"})
    return rows


def budget_view(guard, budget, observed_calls=(), observed_turns=(), launched=None, exited=None, drift=None):
    """Budget accounting from the guard's records alone; observed rows only get offsets on the same t0.

    t0 is the guard's monotonic first-step entry; the end is the last guard step_end/turn_end (the last
    required step); a cutoff record makes the cell an ordinary right-censored observation.
    """
    t0 = next((r["monotonic"] for r in guard if r.get("event") == "t0"), None)
    cutoffs = [r for r in guard if r.get("event") == "cutoff"]
    if t0 is None:
        return {"t0": None, "note": "no controller step was entered; no budget clock",
                "cutoff": None, "censored": False}
    rel = lambda t: None if t is None else t - t0
    ends = [r["monotonic"] for r in guard if r.get("event") in ("step_end", "turn_end")]
    end = max(ends) if ends else t0
    deadline = t0 + budget
    crossing = [dict(r, end_offset=rel(r["monotonic"]), start_offset=rel(r.get("start")))
                for r in guard if r.get("event") in ("step_end", "turn_end")
                and r.get("start") is not None and r["start"] < deadline < r["monotonic"]]
    for row in list(observed_calls) + list(observed_turns):
        for key in ("start_before", "start_seen", "end_seen"):
            if key in row:
                row[key + "_offset"] = rel(row.pop(key))
    return {
        "clock": "time.monotonic (one machine clock, shared by the guard in the coordinator process and the "
                 "launcher); offsets are seconds after t0",
        "t0": "guard: monotonic entry of the first controller step (first native solve)",
        "t0_monotonic": t0, "budget_seconds": budget, "deadline_offset": budget,
        "end_offset": rel(end), "elapsed_seconds": end - t0,
        "end_definition": "the last guard step_end or turn_end (last required step); the coordinator's final "
                          "read-only status, its summary and this launcher's audit are not counted",
        "within_budget": end <= deadline, "overrun_seconds": max(0.0, end - deadline),
        "overrun_note": "only a step or turn dispatched before the cutoff can end after it (a native step "
                        "drains, a model wait is capped at the remaining time)",
        "crossed_deadline": crossing,
        "cutoff": cutoffs[0] if cutoffs else None, "censored": bool(cutoffs),
        "launch_offset": rel(launched), "process_exit_offset": rel(exited),
        "wall_minus_monotonic_drift_seconds": drift,
        "clock_suspect": drift is not None and abs(drift) > 2.0,
        "observed_ssh_calls": list(observed_calls), "observed_model_turns": list(observed_turns)}


def timing(args, monitor, launched, launched_wall, exited, exited_wall):
    guard = read_guard(RUNS / args.cell / GUARD_FILE)
    drift = (exited_wall - launched_wall) - (exited - launched)
    view = budget_view(guard, args.budget_seconds, monitor.ssh_calls(), monitor.turns(), launched, exited, drift)
    return {"timing": view, "guard_events": len(guard)}


def finish(cell, server, result, monitor, lane, commands, child_exited):
    case = cell / "case"
    summaries = sorted(glob.glob(str(case / "segments" / "*" / "summary.json")))
    summary = read_json(summaries[-1]) if summaries else None
    final = (summary or {}).get("final_status") or {}
    result["unattended_outcome"] = (summary or {}).get("outcome")
    result["unattended_stop"] = (summary or {}).get("stop")
    result["loop_outcome"] = final.get("outcome")
    result["native_index_complete"] = ((summary or {}).get("native") or {}).get("complete")
    result["loop_policy"], result["loop_m1"] = final.get("policy"), final.get("m1")
    result["policy_as_declared"] = ((final.get("policy") or {}).get("max_c_rounds") == 2) if final else None
    result["session_id"] = (read_json(case / "case.json") or {}).get("session_id")
    result["model_pause_seconds"] = final.get("model_pause_seconds")
    guard = read_guard(cell / GUARD_FILE)
    cutoffs = [r for r in guard if r.get("event") == "cutoff"]
    result["cutoff"] = cutoffs[0] if cutoffs else None    # the guard's record, kept apart from native evidence
    budget = (read_json(cell / "cell.json") or {}).get("budget_seconds")
    native = final.get("native_calls") or []
    consumers = list(dict.fromkeys(c["phase"] for c in native if c.get("kind") == "consumer"))
    audit = None
    if native:
        try:
            audit = server.python(AUDIT, commands["job"], server.ws, json.dumps(consumers),
                                  json.dumps([c["phase"] for c in native]), op="audit", timeout=AUDIT_TIMEOUT)
        except (Refused, ValueError) as exc:
            result["audit_error"] = str(exc)
    result["native_calls"] = native_rows(native, audit)
    result["targets"] = targets(consumers, audit, guard, budget)
    try:
        result["drain"] = drain_check(server, commands["server_cell"], case, child_exited)
    except (Refused, ValueError) as exc:
        result["drain"] = {"drained": False, "error": str(exc)}
    result["outcome"] = result["outcome"] or classify(result["unattended_outcome"], result["cutoff"])
    result["finished_utc"] = now()
    result["launcher_ssh_calls"] = server.calls
    result["accounting_dir"] = str(case / "accounting")
    if result["drain"].get("drained"):
        os.replace(lane, cell / "lane-released.json")      # keeps the claim record with the cell
    result["lane_released"] = result["drain"].get("drained", False)
    write_new(cell / "result.json", result)
    return result


def native_rows(native, audit):
    rows = []
    for c in native:
        row = dict(c, **((audit or {}).get("calls") or {}).get(c.get("phase"), {}))
        row["engine_jobs_ok"] = row.get("engine_jobs") == ENGINE_JOBS
        rows.append(row)
    # One Jasper call at a time: server start (created_utc) + elapsed must not overlap the next start.
    spans = []
    for row in rows:
        try:
            start = datetime.fromisoformat(row["created_utc"]).timestamp()
            spans.append((start, start + float(row["elapsed_seconds"]), row.get("run_id")))
        except (KeyError, TypeError, ValueError):
            spans.append(None)
    known = [s for s in spans if s is not None]
    known.sort()
    overlaps = [(a[2], b[2]) for a, b in zip(known, known[1:]) if b[0] < a[1]]
    return {"calls": rows, "count": len(rows),
            "summed_seconds_including_queue": sum(r["seconds"] for r in rows
                                                  if isinstance(r.get("seconds"), (int, float))),
            "all_engine_jobs_2": all(r["engine_jobs_ok"] for r in rows),
            "serial_checked_calls": len(known), "overlapping_runs": overlaps,
            "note": "server wall stamps are used only to check that native runs did not overlap; budget "
                    "times use the local monotonic clock"}


def targets(consumers, audit, guard, budget):
    """Per-target outcome: validated proof time (guard step end, after t0) or a right-censor at the budget."""
    t0 = next((r["monotonic"] for r in guard if r.get("event") == "t0"), None)
    first = {}
    for r in guard:
        if r.get("event") == "step_end":
            for phase in r.get("consumers") or []:
                first.setdefault(phase, r["monotonic"] - t0 if t0 is not None else None)
    out = {}
    for t in ("rd", "pc"):
        best = None
        for phase in consumers:
            ev = ((audit or {}).get("consumers") or {}).get(phase) or {}
            if not (ev.get("ok") and ev.get("usable") and (ev.get("targets") or {}).get(t) == "proved"):
                continue
            offset = first.get(phase)
            if best is None or (offset is not None and (best["offset_seconds"] is None
                                                        or offset < best["offset_seconds"])):
                best = {"consumer_phase": phase, "offset_seconds": offset}
        if best is None:
            out[t] = {"proved": False, "status": "censored_unsolved", "censored_at_seconds": budget}
        elif best["offset_seconds"] is None or budget is None:
            out[t] = dict(best, proved=True, validated=True, status="proved_time_unknown")
        elif best["offset_seconds"] <= budget:
            out[t] = dict(best, proved=True, validated=True, status="proved_before_deadline")
        else:
            out[t] = dict(best, proved=True, validated=True, status="censored_proved_after_deadline",
                          censored_at_seconds=budget)
    out["note"] = ("a proof counts only if the frozen revalidate_consumer re-derives verdict proved from an "
                   "attributable (usable) consumer; its time is the guard's monotonic end of the step whose "
                   "report first lists that consumer (an upper bound: a step may also run its replay)")
    return out


def classify(unattended_outcome, cutoff):
    """finished / censored (an analyzable right-censor at the cutoff) / ended:<other stop or error>."""
    text = str(unattended_outcome)
    if text.startswith("finished:"):
        return "finished"
    if text == "stopped:" + CUTOFF and cutoff is not None:
        return "censored:" + CUTOFF
    return "ended:" + text


def drain(args):
    cell = RUNS / args.cell
    record = read_json(cell / "cell.json")
    if record is None:
        raise Refused(f"no cell {cell}")
    lane = RUNS / "lanes" / f"{record['lane']}.lock"
    holder = read_json(lane) or {}
    if holder.get("cell") != args.cell:
        raise Refused(f"lane {record['lane']} is not held by this cell ({holder})")
    server = Server(record["host"], args.workspace, args.repository)
    cell_dir = f"{args.workspace}/{SERVER_AREA}/{args.cell}"
    exited = args.confirm_local_child_exited or (cell / "result.json").exists()
    status = drain_check(server, cell_dir, cell / "case", exited)
    folder = cell / "drain"
    folder.mkdir(exist_ok=True)
    write_new(folder / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json", status)
    if status["drained"]:
        os.replace(lane, cell / "lane-released.json")
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("preflight", "run", "drain"):
        sub = actions.add_parser(name)
        sub.add_argument("--cell", required=True)
        sub.add_argument("--workspace", default=WORKSPACE)
        sub.add_argument("--repository", default=REPOSITORY)
        if name == "drain":
            sub.add_argument("--confirm-local-child-exited", action="store_true",
                             help="the operator confirmed that the local civ.unattended process has exited")
            continue
        sub.add_argument("--host", required=True)
        sub.add_argument("--case", required=True)
        sub.add_argument("--arm", required=True, choices=sorted(MAX_TURNS))
        sub.add_argument("--budget-seconds", type=float, required=True, help="common wall budget from t0")
        sub.add_argument("--lane", help="serialization lane (default: the host); one undrained cell per lane")
        sub.add_argument("--boundary", default="alu", help="hierarchy boundary (default alu, as trial96/BC98)")
        sub.add_argument("--claude", help="claude CLI path (default $CIV_CLAUDE_BIN, else PATH)")
        sub.add_argument("--execution-class", default="development_control",
                         choices=("uninterrupted_automatic", "attended_manual", "development_control"))
    args = parser.parse_args(argv)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        if args.action == "preflight":
            report, problems = preflight(args)
            print(json.dumps(report, indent=2, sort_keys=True, default=str))
            return 0 if not problems else 1
        if args.action == "drain":
            status = drain(args)
            print(json.dumps(status, indent=2, sort_keys=True))
            return 0 if status["drained"] else 3
        result = run(args)
    except Refused as exc:
        print(f"matched cell refused: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("launcher interrupted; the flow was not signalled; run `drain` before the next cell on this lane",
              file=sys.stderr)
        return 130
    print(json.dumps({k: result.get(k) for k in ("cell", "outcome", "loop_outcome", "cutoff", "targets",
                                                 "lane_released")}, indent=2, sort_keys=True, default=str))
    if not result.get("lane_released"):
        return 3
    # A censor at the wall cutoff is an ordinary, analyzable observation, not a failure.
    return 0 if result["outcome"] in ("finished", "censored:" + CUTOFF) else 2


if __name__ == "__main__":
    raise SystemExit(main())
