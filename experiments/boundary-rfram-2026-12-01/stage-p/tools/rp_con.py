#!/usr/bin/env python3
"""Stage P M2-con arm, real time. A copy of Stage M rm_con.py (learner unchanged except ids and areas); the Stage M
replay `final` is replaced by `m2c`, a waiter that launches the cut final as soon as both stamps exist, while the global
cell's BH final is still running.

  learn  rp-c-<case>-<d>: Stage M `learn`, byte-for-byte the same cell (stock BC contract loop through ri_local, final
         never launched, learner.json sidecar), ids rp-c-*, local stage-p/con/..., server area stage-p/cells.
  m2c    rp-m2c-<case>-<d>: started by the operator right after the global cell rp-g-<case>-<d> and the learner
         rp-c-<case>-<d> (all three in their own sessions). Zero Jasper while waiting. It waits for
           F: the global final's own pre-launch files <global server cell>/{final-shared|final-bh|cfinal-bh}/
              request.json + base-script.tcl (written by the stock FinalSolve after it re-derived and verified every
              certificate, immediately before it launches); one blocking ssh per <= 60 s, 1 s server-side polling;
           C: the learner's learner.json (written once learning has ended and drained; C = its learning_end).
         Then, with the clock zero g0 = the global cell's t0_utc (whole seconds, truncated, so every offset is
         overstated by < 1 s): |d| <= 60 s (learner t0 - g0); the load gate; the imports spec = the direct_global
         certificates of that request.json, re-verified on the server (Stage P rl_imports.py: each helper against
         its own direct proof run, and the roster against base-script.tcl), written exclusively; offset = case-clock
         now (>= max(F, C)); limit = floor(1800 - offset - 25) (>= 30); then ONE ssh: lfs_l.py run (unchanged Stage
         L/M bytes) --final cut --jobs 8 --imports-spec ... --offset offset on host --host (another host than the
         BH final unless --allow-same-host). Credit time per original = the earliest of: the shared prefix (global
         P0/retry, t <= F), the learner's own learning credit + d, dispatch + the tool's per-target determination
         seconds, where dispatch = case-clock time just before the final's ssh. It never waits for the BH final,
         never retries, never signals another process. Record stage-p/m2c/cells/rp-m2c-*/m2c.json (exclusive) and a
         progress log wait.jsonl.
  final-check  zero Jasper, zero ssh: where a case-draw stands (global t0, DISPATCHED host, learner.json, C, d,
         m2c record) and the limit a cut final would get if dispatched now.
  audit  zero Jasper, after the global cell AND the m2c record are finished: re-derives d, C, F (the global record's
         final dispatch_t), the offsets, limit and every credit from the global cell.json and the learner records;
         checks F <= F_seen, C <= C_seen, max(F, C) <= offset <= dispatch, the tool's --seconds/--offset; re-verifies
         the imports in the stock Stage L/M way against the real global final run (shared_final_run_id); checks the
         final tool's immutability (learner cell tree hash before/after) and runs rl_attrib.py (8 jobs, roster
         5E + C + imported, stopat, script identity, offset) on the server.
  stage / plan-check / preflight: copy the tools to the server (mode 444, sha256 both ends, refuses a differing
         existing file) / render the learner / zero-Jasper launcher checks.

  python3 -B rp_con.py stage       --host eda-N
  python3 -B rp_con.py plan-check  --case add
  python3 -B rp_con.py preflight   --case add --draw 1 --host eda-N
  python3 -B rp_con.py learn       --case add --draw 1 --host eda-N
  python3 -B rp_con.py m2c         --case add --draw 1 --host eda-M
  python3 -B rp_con.py final-check --case add --draw 1
  python3 -B rp_con.py audit       --case add --draw 1
"""
import argparse
import calendar
import hashlib
import json
import math
from pathlib import Path
import shlex
import subprocess
import sys
import time

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent                                                # boundary-rfram-2026-12-01/stage-p
CON = STAGE / "con"                                                 # learner cells / lanes / runs (local)
M2C = STAGE / "m2c"                                                 # final records (local)
GT = STAGE / "tools-global"                                         # Stage P global roots
sys.dont_write_bytecode = True
sys.path.insert(0, str(STAGE.parent / "stage-i" / "tools"))
import ri_local as ri  # noqa: E402

fwl, fl = ri.fwl, ri.fl
ri.ORIGINAL_DRIVER = getattr(ri, "ORIGINAL_DRIVER", ri.Driver)
PIN = json.loads((TOOLS / "rlpin.json").read_text())
AREA = PIN["area"]                                                  # artifacts/boundary-rfram-20261201/stage-p
PROTOCOL = "boundary-rfram-2026-12-01/stage-p/PROTOCOL.md"
DRAWS = (1, 2, 3)
TOTAL, LEARN_AT, RESERVE, FINAL_MIN, ALIGN_TOL = 1800.0, 1300.0, 25.0, 30, 60.0
STAGED = {n: TOOLS / n for n in ("lfs_l.py", "lfs_w8.py", "lfi_attrib.py", "rl_attrib.py", "rl_imports.py",
                                 "fwwidth.py", "fw_attrib.py", "sessiontime.py", "rl_rehearse.py")}
FINALS_M2C = AREA + "/finals-m2c"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=10"]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


def utc_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def epoch(utc):
    """ISO UTC ('...Z' or '+00:00', optional fraction) -> epoch seconds."""
    s = utc.replace("+00:00", "Z").rstrip("Z")
    whole, _, frac = s.partition(".")
    return calendar.timegm(time.strptime(whole, "%Y-%m-%dT%H:%M:%S")) + (float("0." + frac) if frac else 0.0)


def iso(t):
    whole = math.floor(t)
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(whole)) + f".{int((t - whole) * 1e6):06d}Z"


# --- pure decisions (unit-tested) -------------------------------------------------------------------

def learner_clock(fresh, guard_rows):
    """UTC of the learner's t0 (guard `t0`, mapped through the `learning_end` event's monotonic/utc pair; all on
    the same local monotonic clock) and of its learning end (that event)."""
    end = next((e for e in fresh.get("events") or [] if e.get("event") == "learning_end"), None)
    t0 = next((r.get("monotonic") for r in guard_rows if r.get("event") == "t0"), None)
    if end is None or t0 is None:
        return {"ok": False, "problem": "no learning_end event or no guard t0"}
    end_epoch = epoch(end["utc"])
    t0_epoch = end_epoch - (end["monotonic"] - t0)
    return {"ok": True, "t0_epoch": t0_epoch, "t0_utc": iso(t0_epoch), "learning_end_epoch": end_epoch,
            "learning_end_utc": end["utc"], "learning_seconds": end["monotonic"] - t0,
            "launcher_end_offset": (fresh.get("learning") or {}).get("end_offset")}


def align(global_t0_utc, F, learner_t0_epoch, learning_end_epoch, total=TOTAL, reserve=RESERVE, tol=ALIGN_TOL):
    """Case-clock alignment on the global cell's t0. Refusal reasons are returned, never raised."""
    g = epoch(global_t0_utc)
    d = learner_t0_epoch - g
    C = learning_end_epoch - g
    offset = max(F, C)
    limit = math.floor(total - offset - reserve)
    problems = []
    if abs(d) > tol:
        problems.append(f"learner t0 is {d:+.1f} s from the global t0 (|d| > {tol:.0f} s)")
    if limit < FINAL_MIN:
        problems.append(f"final limit {limit} s < {FINAL_MIN} s")
    return {"global_t0_utc": global_t0_utc, "global_t0_epoch": g, "global_t0_resolution": "whole seconds, truncated",
            "learner_t0_epoch": learner_t0_epoch, "learning_end_epoch": learning_end_epoch,
            "d_seconds": d, "F": F, "C": C, "offset": offset, "bound_by": "C" if C > F else "F",
            "limit": limit, "problems": problems, "ok": not problems}


def prefix_credit(cell, F):
    """Originals credited inside the shared prefix (global p0 / retry, first_defensible_t <= F)."""
    out = {}
    for t in ("rd", "pc"):
        row = (cell.get("targets") or {}).get(t) or {}
        at = row.get("first_defensible_t")
        if row.get("credited") and row.get("stage") in ("p0", "retry") and at is not None and at <= F:
            out[t] = {"t": at, "stage": f"prefix_{row['stage']}"}
    return out


def learner_credit(fresh, d):
    out = {}
    for t in ("rd", "pc"):
        row = ((fresh.get("learning") or {}).get("targets") or {}).get(t) or {}
        if row.get("credited") and row.get("offset_seconds") is not None:
            out[t] = {"t": row["offset_seconds"] + d, "learner_offset": row["offset_seconds"],
                      "stage": "learner_learning"}
    return out


def final_credit(report, offset):
    out = {}
    if not isinstance(report, dict) or report.get("status") != "completed":
        return out
    for t in ("rd", "pc"):
        row = (report.get("targets") or {}).get(t) or {}
        first = row.get("first") or {}
        if row.get("proved") and first.get("seconds_from_tool_start") is not None:
            out[t] = {"t": offset + first["seconds_from_tool_start"], "stage": f"final_{first.get('part')}",
                      "seconds_from_tool_start": first["seconds_from_tool_start"],
                      "time_source": first.get("time_source")}
    return out


def credit(prefix, learned, final, total=TOTAL):
    out = {}
    for t in ("rd", "pc"):
        rows = [r for r in (prefix.get(t), learned.get(t), final.get(t)) if r]
        first = min(rows, key=lambda r: r["t"], default=None)
        if first is not None and first["t"] <= total:
            out[t] = dict(first, credited=True, offset_seconds=first["t"], clock="case clock (global t0)")
        elif first is not None:
            out[t] = dict(first, credited=False, label="proved_after_deadline", offset_seconds=first["t"])
        else:
            out[t] = {"credited": False, "label": "not_proved"}
        out[t]["sources"] = {k: (r or {}).get("t") for k, r in
                             (("prefix", prefix.get(t)), ("learner", learned.get(t)), ("final", final.get(t)))}
    out["full_case_credited"] = out["rd"]["credited"] and out["pc"]["credited"]
    return out


# --- records ------------------------------------------------------------------------------------------

def read_learner(cell_dir, runs_dir):
    fresh = json.loads((Path(cell_dir) / "fresh.json").read_text())
    guard = [json.loads(l) for l in (Path(runs_dir) / "guard.jsonl").read_text().splitlines() if l.strip()]
    return fresh, guard


def learner_problems(fresh):
    p = []
    if fresh.get("outcome") != "completed":
        p.append(f"learner outcome {fresh.get('outcome')}")
    if not (fresh.get("learning") or {}).get("route_complete"):
        p.append(f"learner route not complete: {(fresh.get('learning') or {}).get('unattended_outcome')}")
    if not fresh.get("lane_released"):
        p.append("learner lane not released (not drained)")
    return p


def ssh(host, cmd, stdin=None, timeout=300):
    started = time.monotonic()
    try:
        done = subprocess.run([*SSH, host, cmd], input=stdin, capture_output=True, text=True, timeout=timeout)
        return {"returncode": done.returncode, "timed_out": False, "seconds": time.monotonic() - started,
                "stdout": done.stdout, "stderr": done.stderr}
    except subprocess.TimeoutExpired as exc:
        return {"returncode": None, "timed_out": True, "seconds": time.monotonic() - started,
                "stdout": (exc.stdout or b"").decode(errors="replace") if isinstance(exc.stdout, bytes) else
                (exc.stdout or ""), "stderr": ""}


def verify_remote(spec, host, remote=None):
    done = (remote or ssh)(host, f"python3 -B {fwl.WS}/{AREA}/tools/rl_imports.py --ws {fwl.WS} --input /dev/stdin", json.dumps(spec))
    try:
        return json.loads(done["stdout"])
    except ValueError:
        return {"imported": [], "refused": [f"rl_imports failed: {done['stderr'][-500:]}"]}


def load_probe(host, remote=None):
    done = (remote or ssh)(host, "cat /proc/loadavg; nproc", timeout=60)
    try:
        lines = done["stdout"].split("\n")
        load1, cpus = float(lines[0].split()[0]), int(lines[1])
    except (IndexError, ValueError):
        return {"problems": [f"no load figures from {host}"]}
    return {"load1": load1, "cpus": cpus,
            "problems": [] if load1 < ri.LOAD_FRACTION * cpus else [f"host load {load1} >= {ri.LOAD_FRACTION} x {cpus}"]}


# --- learner (ri_local rebound) ------------------------------------------------------------------------

def cell_id(label, case, width=ri.JOBS, draw=1):
    if label != "BC" or case not in ri.DRIVER or width != ri.JOBS or draw not in DRAWS:
        raise SystemExit("learner cell is rp-c-<case>-<1|2|3> (the stock BC contract loop)")
    return f"rp-c-{case}-{draw}"


def tool_path(width):
    return f"{fwl.WS}/{AREA}/tools/lfs_l.py"


class LearnDriver(ri.ORIGINAL_DRIVER):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        self.record["stage_m"] = {"protocol": PROTOCOL, "stage": "P", "arm": "M2-con learner (real time)", "wrapper_sha256": sha(__file__),
                                  "pin": dict(PIN), "server_area": AREA, "final": "none (learner only)",
                                  "clock": {"total": ri.TOTAL, "learn": ri.LEARN, "reserve": ri.RESERVE},
                                  "tools": {n: sha(p) for n, p in STAGED.items()}}

    def final(self, server, seconds, elapsed):
        self.note("learner_no_final", would_be_limit=seconds, elapsed=elapsed)
        self.record["final"] = {"launched": False, "reason": "stage_m_learner_no_final",
                                "elapsed_before_final": elapsed, "would_be_limit": seconds}
        return None, None


def rebind():
    ri.TOOLS, ri.STAGE, ri.PIN, ri.AREA = TOOLS, CON, PIN, AREA
    ri.CLIENT, ri.FINAL_TOOL, ri.STAGED = STAGE / "client", TOOLS / "lfs_l.py", dict(STAGED)
    ri.LABELS, ri.SETTINGS["final"] = ("BC",), "cut"
    ri.cell_id, ri.tool_path, ri.Driver = cell_id, tool_path, LearnDriver
    ri.bind()


def learner_plan(host, cell):
    """Zero Jasper: the certified contracts as the stock final re-derives them (lfs_l.py plan writes nothing)."""
    q = shlex.quote
    wt = f"{fwl.WS}/{PIN['worktree']}"
    cmd = (f"cd {q(wt)} && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src python3 -B {q(tool_path(8))} plan {q(fwl.WS)} "
           f"{q(cell)} --seconds 60 --final cut --jobs 8 --cell-area {q(AREA + '/cells')} --out-area "
           f"{q(FINALS_M2C)} --worktree {q(PIN['worktree'])} --commit {PIN['commit'][:7]}")
    done = ssh(host, cmd, timeout=300)
    try:
        rep = json.loads(done["stdout"])
    except ValueError:
        return {"status": "unreadable", "stderr": done["stderr"][-500:]}
    m = rep.get("mapping") or {}
    return {"status": rep.get("status"), "refusal": rep.get("refusal"),
            "contracts": [{k: c.get(k) for k in ("assume", "expression", "consumer_expression", "gate_run_id")}
                          for c in m.get("contracts") or []],
            "local_helpers": [x.get("assume") for x in m.get("local_helpers") or []],
            "cut_script_sha256": ((rep.get("parts") or {}).get("cut") or {}).get("script_sha256")}


def plan_check(case):
    rebind()
    r = ri.render("BC", case)
    want = {"clock": (ri.TOTAL, ri.LEARN, ri.FINAL_CAP, ri.RESERVE), "cell": f"rp-c-{case}-1"}
    checks = {"clock": r["clock"] == want["clock"], "cell": r["cell"] == want["cell"],
              "start_has_engine_jobs_8": r["start"].endswith(" --engine-jobs 8") and " --boundary rf_ram " in r["start"],
              "init_bc_plus_prev": r["init"].endswith(" --enable-capture --enable-prev") and "--enable-m1" not in r["init"],
              "tool": r["tool"].endswith(f"{AREA}/tools/lfs_l.py"), "turn_cap_2": r["max_turns"] == 2,
              "model": r["model"] == ("claude-opus-5-5", "high"),
              "budget_1300": repr(ri.LEARN) in r["unattended_argv"],
              "own_areas": r["runs"] == str(CON / "runs") and r["server_cell"].endswith(f"{AREA}/cells/{r['cell']}"),
              "pinned": r["repository"].endswith("/" + PIN["worktree"]) and r["commit"] == PIN["commit"][:7]
              and r["peer"] == str(STAGE / "client")}
    out = {"case": case, "render": r, "checks": checks, "problems": [k for k, v in checks.items() if not v],
           "missing_tools": sorted(n for n, p in STAGED.items() if sha(p) is None),
           "peer_present": (STAGE / "client" / "src" / "civ" / "runner.py").is_file()}
    out["ok"] = not out["problems"] and not out["missing_tools"] and out["peer_present"]
    return out


def preflight(case, host, draw=1):
    rebind()
    fwl.fwpin.require()
    cell = cell_id("BC", case, ri.JOBS, draw)
    a, lc = ri.fresh_launcher("BC", case)
    a.host, a.cell = host, cell
    driver = fwl.Driver(a, lc, "BC", ri.JOBS, ri.DRIVER[case])
    problems, report = driver.checks(lc.Server(host, a.workspace, a.repository))
    sys.modules.pop("launch_cell", None)
    return {"host": host, "cell": cell, "problems": problems, "start": report["commands"]["start"],
            "init": report["commands"]["init"], "unattended_argv": report["commands"]["unattended_argv"],
            "claude": report.get("claude"), "final_tool_sha256": sha(TOOLS / "lfs_l.py"),
            "server": {k: (report.get("server") or {}).get(k) for k in
                       ("head", "porcelain", "loadavg", "cpus", "live_jasper_processes", "cell_exists")},
            "ok": not problems}


def learn(case, host, draw=1):
    if "launch_cell" in sys.modules:
        raise SystemExit("launch_cell already imported in this interpreter (one cell per process)")
    rebind()
    fwl.fwpin.require()
    if None in {sha(p) for p in STAGED.values()} or not (STAGE / "client" / "src" / "civ" / "runner.py").is_file():
        raise SystemExit("staged tool or local client peer missing")
    cell = cell_id("BC", case, ri.JOBS, draw)
    if (CON / "cells" / cell).exists():
        return {"cell": cell, "refused": "cell directory exists (never rerun)"}
    start_utc = utc_now()
    orig = fwl.cell_id
    fwl.cell_id = lambda l, c, w, d=1: cell_id(l, c, w, draw)
    try:
        rec = fwl.run_cell("BC", case, ri.JOBS, host)
    finally:
        fwl.cell_id = orig
    if rec.get("refused"):
        return {"cell": cell, "refused": rec["refused"]}
    side = {"cell": cell, "case": case, "host": host, "command_start_utc": start_utc, "protocol": PROTOCOL,
            "execution_class": "fresh_cell", "arm": "M2-con learner"}
    try:
        fresh, guard = read_learner(CON / "cells" / cell, CON / "runs" / cell)
        side["clock"] = learner_clock(fresh, guard)
        side["learner_problems"] = learner_problems(fresh)
        side["learned"] = (fresh.get("learning") or {}).get("targets")
    except (OSError, ValueError) as exc:
        side["clock"] = {"ok": False, "problem": f"{type(exc).__name__}: {exc}"}
    side["certified"] = learner_plan(host, cell)
    side["written_utc"] = utc_now()
    with (CON / "cells" / cell / "learner.json").open("x") as f:
        f.write(json.dumps(side, indent=1, sort_keys=True, default=str) + "\n")
    return {k: rec.get(k) for k in ("cell", "outcome", "credit")} | {"learner": side}


# --- Stage P: the global cell of the same case-draw (read only) -------------------------------------------------------

FINAL_DIRS = ("final-shared", "final-bh", "cfinal-bh")   # the BH final of the global cell, whichever the flow launches
POLL_SECONDS, POLL_WINDOW, DISPATCH_GRACE = 1, 60, 300.0


def global_paths(case, draw):
    """(root dir, local cell dir, server cell path, cell id) of rp-g-<case>-<draw> (Stage P tools-global roster)."""
    roster = json.loads((GT / "roster.json").read_text())
    e = roster["cells"][f"{case}-{draw}"]
    if e["cell"] != f"rp-g-{case}-{draw}" or e["case"] != case:
        raise SystemExit("roster entry is not this case-draw")
    root = GT / "roots" / f"{case}-{draw}"
    return root, root / "client" / "cells" / e["cell"], f"{fwl.WS}/{e['server_area']}/{e['cell']}", e["cell"]


def read_json(path):
    """A JSON file written atomically by its owner, or None (absent / being replaced)."""
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def final_record(cell, final_dir):
    """The finished global record's view of the BH final whose pre-launch files were seen in `final_dir`:
    (dispatch_t = F, native run id, certificates as the cell recorded them)."""
    branch, key = {"final-shared": ("shared", "final"), "final-bh": ("bh", "final"),
                   "cfinal-bh": ("bh", "cfinal")}[final_dir]
    fin = (((cell.get("branches") or {}).get(branch) or {}).get(key)) or {}
    native = fin.get("native") or {}
    run_id = (native.get("call") or {}).get("run_id") or native.get("run_id")
    certs = fin.get("certificates") if key == "final" else fin.get("roster")
    return {"branch": branch, "key": key, "dispatch_t": fin.get("dispatch_t"), "run_id": run_id,
            "launched": fin.get("launched"), "certificates": certs or []}


def spec_from_request(req, final_dir, server_cell, global_cell_id, offset, C, F_seen):
    certs = [{k: c.get(k) for k in ("assume", "candidate_id", "direct_run_id", "expression", "helper_key", "kind",
                                    "certificate_sha256", "batch") if k in c}
             for c in req.get("certificates") or [] if c.get("kind") == "direct_global"]
    return {"global_cell": global_cell_id, "global_server_cell": server_cell,
            "shared_final_dir": f"{server_cell}/{final_dir}", "offset_seconds": offset,
            "stage_p": {"arm": "M2-con (real time)", "F_seen": F_seen, "C": C, "offset": offset,
                        "final_dir": final_dir},
            "certificates": certs}


def decide(now, F_seen, learner_done, global_ended, total=TOTAL, reserve=RESERVE):
    """Pure waiting rule: 'launch' | 'wait' | 'stop:<reason>' (now = case-clock seconds)."""
    if F_seen is not None and learner_done:
        return "launch"
    if now > total - reserve - FINAL_MIN:
        return "stop:no_room"
    if global_ended and F_seen is None:
        return "stop:global_cell_ended_without_a_bh_final"
    return "wait"


def rt_alignment(g0, F_seen, clock, offset, total=TOTAL, reserve=RESERVE, tol=ALIGN_TOL):
    """Real-time alignment: d and C from the learner clock, the offset actually used (case clock now)."""
    d = clock["t0_epoch"] - g0
    C = clock["learning_end_epoch"] - g0
    limit = math.floor(total - offset - reserve)
    problems = []
    if abs(d) > tol:
        problems.append(f"learner t0 is {d:+.1f} s from the global t0 (|d| > {tol:.0f} s)")
    if offset + 1e-9 < max(F_seen, C):
        problems.append("offset before max(F_seen, C)")
    if limit < FINAL_MIN:
        problems.append(f"final limit {limit} s < {FINAL_MIN} s")
    return {"global_t0_epoch": g0, "global_t0_resolution": "whole seconds, truncated (offsets overstated by < 1 s)",
            "d_seconds": d, "F_seen": F_seen, "C": C, "offset": offset, "max_F_C": max(F_seen, C),
            "wait_after_max_F_C": offset - max(F_seen, C), "bound_by": "C" if C > F_seen else "F",
            "limit": limit, "problems": problems, "ok": not problems}


def poll_cmd(server_cell, window=POLL_WINDOW):
    q = shlex.quote
    tests = "; ".join(f"if [ -s {q(server_cell + '/' + d + '/request.json')} ] && "
                      f"[ -s {q(server_cell + '/' + d + '/base-script.tcl')} ]; then echo @@{d}; "
                      f"cat {q(server_cell + '/' + d + '/request.json')}; exit 0; fi" for d in FINAL_DIRS)
    return f"for i in $(seq 1 {int(window)}); do {tests}; sleep {POLL_SECONDS}; done; echo @@none"


def parse_poll(stdout):
    head, _, body = (stdout or "").partition("\n")
    name = head.strip()[2:] if head.startswith("@@") else None
    if name not in FINAL_DIRS:
        return None, None
    try:
        return name, json.loads(body)
    except ValueError:
        return None, None                            # being written: seen again on the next poll


class Waiter:
    """The real-time M2-con driver for one case-draw (one process, launched in its own session)."""

    def __init__(self, case, draw, host, allow_same_host=False, clock=time.time, sleep=time.sleep, remote=None):
        self.case, self.draw, self.host, self.allow_same = case, draw, host, allow_same_host
        self.clock, self.sleep, self.remote = clock, sleep, remote or ssh
        self.root, self.gdir, self.server_cell, self.gcell = global_paths(case, draw)
        self.lcell = cell_id("BC", case, ri.JOBS, draw)
        self.rid = f"rp-m2c-{case}-{draw}"
        self.rec_dir = M2C / "cells" / self.rid
        self.g0 = None

    def log(self, **row):
        row.update(utc=utc_now(), case_clock=None if self.g0 is None else self.clock() - self.g0)
        with (self.rec_dir / "wait.jsonl").open("a") as f:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    def global_state(self):
        cell = read_json(self.gdir / "cell.json") or {}
        if self.g0 is None and cell.get("t0_utc"):
            self.g0 = epoch(cell["t0_utc"])
            self.log(event="global_t0", t0_utc=cell["t0_utc"])
        return cell, "elapsed_since_t0" in cell

    def learner_state(self):
        side = read_json(CON / "cells" / self.lcell / "learner.json")
        return side

    def run(self):
        if self.rec_dir.exists():
            return {"cell": self.rid, "refused": "record exists (never rerun)"}
        disp = read_json(self.root / "DISPATCHED.json")
        started = self.clock()
        while disp is None and self.clock() - started < DISPATCH_GRACE:
            self.sleep(5)
            disp = read_json(self.root / "DISPATCHED.json")
        if disp is None:
            return {"cell": self.rid, "refused": f"{self.gcell} was not dispatched within {DISPATCH_GRACE:.0f} s"}
        if disp.get("host") == self.host and not self.allow_same:
            return {"cell": self.rid, "refused": f"--host {self.host} is the BH final's host (use another, or "
                                                 f"--allow-same-host when no other host is usable)"}
        self.rec_dir.mkdir(parents=True)                                 # exclusive claim: never rerun
        rec = {"kind": "stage_p_m2con_realtime_final", "cell": self.rid, "case": self.case, "draw": self.draw,
               "host": self.host, "bh_host": disp.get("host"), "same_host": disp.get("host") == self.host,
               "protocol": PROTOCOL, "execution_class": "fresh_cell", "wrapper_sha256": sha(__file__),
               "pin": dict(PIN), "learner_cell": self.lcell, "learner_cell_area": AREA + "/cells",
               "global_cell": str(self.gdir), "global_cell_id": self.gcell, "global_server_cell": self.server_cell,
               "created_utc": utc_now(), "tools": {n: sha(p) for n, p in STAGED.items()}}
        self.log(event="claimed", bh_host=disp.get("host"))
        try:
            self.wait_and_launch(rec)
        except Exception as exc:                                         # recorded, never retried
            rec["outcome"] = f"driver_error: {type(exc).__name__}: {exc}"
        finally:
            rec["finished_utc"] = utc_now()
            with (self.rec_dir / "m2c.json").open("x") as f:
                f.write(json.dumps(rec, indent=1, sort_keys=True, default=str) + "\n")
        return {k: rec.get(k) for k in ("cell", "outcome", "alignment", "credit", "seen")} | \
            {"final_label": (rec.get("final") or {}).get("label")}

    def wait_and_launch(self, rec):
        F_seen = final_dir = req = side = C_seen = None
        while True:
            cell, ended = self.global_state()
            if side is None:
                side = self.learner_state()
                if side is not None and self.g0 is not None:
                    C_seen = self.clock() - self.g0
                    self.log(event="C_seen", learner_clock=side.get("clock"))
            if F_seen is None and self.g0 is not None:
                t = self.clock()
                out = self.remote(self.host, poll_cmd(self.server_cell), timeout=POLL_WINDOW + 120)
                name, got = parse_poll(out.get("stdout"))
                if not name and self.clock() - t < 5:
                    self.log(event="poll_short", returncode=out.get("returncode"), stderr=out.get("stderr", "")[-200:])
                    self.sleep(5)                                        # a failed ssh never becomes a busy loop
                if name:
                    F_seen, final_dir, req = self.clock() - self.g0, name, got
                    self.log(event="F_seen", final_dir=name, n_certificates=len(got.get("certificates") or []))
                    continue
                cell, ended = self.global_state()
            now = None if self.g0 is None else self.clock() - self.g0
            action = "wait" if now is None else decide(now, F_seen, side is not None, ended)
            if action == "launch":
                break
            if action.startswith("stop:"):
                rec.update(outcome="completed", seen={"F": F_seen, "C": C_seen, "final_dir": final_dir},
                           final={"launched": False, "reason": action[5:]})
                self.log(event="stop", reason=action[5:])
                fresh = guard = None
                if side is not None:
                    fresh, guard = read_learner(CON / "cells" / self.lcell, CON / "runs" / self.lcell)
                d = (learner_clock(fresh, guard)["t0_epoch"] - self.g0) if fresh and self.g0 else 0.0
                rec["credit"] = credit(prefix_credit(cell, F_seen or TOTAL), learner_credit(fresh or {}, d), {})
                return
            if F_seen is not None or self.g0 is None:                    # local wait (C missing, or no t0 yet)
                self.sleep(2)
        rec["seen"] = {"F": F_seen, "C": C_seen, "final_dir": final_dir}
        fresh, guard = read_learner(CON / "cells" / self.lcell, CON / "runs" / self.lcell)
        clock = learner_clock(fresh, guard)
        if not clock["ok"]:
            raise RuntimeError(f"learner clock: {clock['problem']}")
        lp = learner_problems(fresh)
        probe = self.remote_load()
        offset = self.clock() - self.g0
        al = rt_alignment(self.g0, F_seen, clock, offset)
        rec.update(learner_clock=clock, alignment=al, learner_problems=lp, load=probe)
        gate = al["problems"] + lp + probe["problems"]
        prefix = prefix_credit(cell, F_seen)
        learned = learner_credit(fresh, al["d_seconds"])
        pre = credit(prefix, learned, {})
        if gate:
            rec.update(outcome="refused", refused="; ".join(gate), credit=pre, final={"launched": False})
            self.log(event="refused", problems=gate)
            return
        if pre["full_case_credited"]:
            rec.update(outcome="completed", credit=pre, final={"launched": False, "reason": "no_open_target"})
            return
        spec = spec_from_request(req, final_dir, self.server_cell, self.gcell, offset, al["C"], F_seen)
        if not spec["certificates"]:
            raise RuntimeError("the BH final's request lists no direct_global certificate")
        verified = verify_remote(spec, self.host, self.remote)
        rec["imports"] = {"verified": [x["assume"] for x in verified.get("imported", [])],
                          "refused": verified.get("refused"), "not_imported": verified.get("not_imported"),
                          "source": verified.get("source"), "spec": spec}
        if verified.get("refused") or not verified.get("imported"):
            raise RuntimeError(f"imported helpers do not verify: {verified.get('refused')}")
        q = shlex.quote
        imports = f"{fwl.WS}/{AREA}/imports/{self.rid}.json"
        up = self.remote(self.host, f"mkdir -p {q(str(Path(imports).parent))} && set -o noclobber && cat > {q(imports)}",
                         stdin=json.dumps(spec, indent=1, sort_keys=True))
        if up["returncode"]:
            raise RuntimeError(f"could not write the imports spec exclusively: {up['stderr'][-300:]}")
        wt = f"{fwl.WS}/{PIN['worktree']}"
        limit = al["limit"]
        cmd = (f"cd {q(wt)} && source {q(fwl.WS + '/cadencerc')} >/dev/null 2>&1 && PYTHONDONTWRITEBYTECODE=1 "
               f"PYTHONPATH=.:src python3 -B {q(fwl.WS + '/' + AREA + '/tools/lfs_l.py')} run {q(fwl.WS)} "
               f"{q(self.lcell)} --seconds {limit} --final cut --jobs {ri.JOBS} --cell-area {q(AREA + '/cells')} "
               f"--out-area {q(FINALS_M2C)} --worktree {q(PIN['worktree'])} --commit {PIN['commit'][:7]} "
               f"--imports-spec {q(imports)} --offset {offset!r}")
        dispatch = self.clock() - self.g0
        rec["final"] = {"launched": True, "command": cmd, "limit": limit, "offset": offset, "dispatch": dispatch,
                        "dispatch_utc": utc_now(), "imports_spec": imports,
                        "out_dir": f"{fwl.WS}/{FINALS_M2C}/{self.lcell}-cut-{limit}s"}
        self.log(event="dispatch", offset=offset, dispatch=dispatch, limit=limit)
        span = self.remote(self.host, cmd, timeout=limit + 2 * 120 + 300 + 180)
        report, label = fl.classify_final({"timed_out": span["timed_out"], "returncode": span["returncode"]},
                                          span["stdout"])
        rec["final"].update(end_utc=utc_now(), end_case_clock=self.clock() - self.g0, label=label,
                            ssh_seconds=span["seconds"], returncode=span["returncode"], timed_out=span["timed_out"],
                            stderr_tail=span["stderr"][-2000:], report=report)
        cell, _ = self.global_state()
        rec["credit"] = credit(prefix_credit(cell, F_seen), learned, final_credit(report, dispatch))
        rec["outcome"] = "completed"
        self.log(event="final_end", label=label)

    def remote_load(self):
        return load_probe(self.host, self.remote)


def m2c(case, draw, host, allow_same_host=False):
    rebind()
    fwl.fwpin.require()
    if None in {sha(p) for p in STAGED.values()}:
        raise SystemExit("staged tool missing")
    return Waiter(case, draw, host, allow_same_host).run()


def final_check(case, draw):
    rebind()
    root, gdir, server_cell, gcell = global_paths(case, draw)
    cell = read_json(gdir / "cell.json") or {}
    lcell = cell_id("BC", case, ri.JOBS, draw)
    side = read_json(CON / "cells" / lcell / "learner.json")
    out = {"global": gcell, "dispatched": read_json(root / "DISPATCHED.json"), "t0_utc": cell.get("t0_utc"),
           "global_ended": "elapsed_since_t0" in cell, "fork_t": (cell.get("pair") or {}).get("fork_t"),
           "learner": lcell, "learner_json": side is not None,
           "m2c_record": (M2C / "cells" / f"rp-m2c-{case}-{draw}" / "m2c.json").is_file(),
           "m2c_claimed": (M2C / "cells" / f"rp-m2c-{case}-{draw}").is_dir()}
    if cell.get("t0_utc"):
        g0 = epoch(cell["t0_utc"])
        now = time.time() - g0
        out.update(case_clock_now=now, limit_if_dispatched_now=math.floor(TOTAL - now - RESERVE))
        if side is not None:
            fresh, guard = read_learner(CON / "cells" / lcell, CON / "runs" / lcell)
            clock = learner_clock(fresh, guard)
            if clock["ok"]:
                out.update(d_seconds=clock["t0_epoch"] - g0, C=clock["learning_end_epoch"] - g0,
                           learner_problems=learner_problems(fresh))
    out["ok"] = bool(out["dispatched"]) and out.get("learner_problems", []) == [] and \
        abs(out.get("d_seconds", 0.0)) <= ALIGN_TOL
    return out


# --- audit (after the global cell and the m2c record have finished) --------------------------------------------------

def audit_record(rec, cell, fresh, guard, total=TOTAL, reserve=RESERVE):
    """Pure re-derivation of a real-time M2-con record; returns (recomputed, problems)."""
    problems = []
    g0 = epoch(cell["t0_utc"])
    clock = learner_clock(fresh, guard)
    seen = rec.get("seen") or {}
    fr_ = final_record(cell, seen["final_dir"]) if seen.get("final_dir") else None
    F = (fr_ or {}).get("dispatch_t")
    out = {"F_record": F, "F_seen": seen.get("F"), "final_record": fr_}
    if not clock["ok"]:
        return out, [f"learner clock: {clock['problem']}"]
    d, C = clock["t0_epoch"] - g0, clock["learning_end_epoch"] - g0
    out.update(d_seconds=d, C=C)
    if abs(d) > ALIGN_TOL:
        problems.append(f"|d| = {abs(d):.1f} s > {ALIGN_TOL:.0f} s")
    fin = rec.get("final") or {}
    al = rec.get("alignment") or {}
    if fin.get("launched"):
        if F is None:
            problems.append("the global record has no dispatch_t for the final whose files were seen")
        elif F > seen["F"] + 1e-6:
            problems.append(f"F_seen {seen['F']} is before the recorded final dispatch {F}")
        if C > seen.get("C", -1) + 1e-6:
            problems.append(f"C_seen {seen.get('C')} is before C {C}")
        for k, v in (("d_seconds", d), ("C", C)):
            if abs(float(al.get(k, 1e18)) - v) > 1e-6:
                problems.append(f"alignment {k}: recorded {al.get(k)}, recomputed {v}")
        off, disp = fin.get("offset"), fin.get("dispatch")
        if not (max(F or 0.0, C) - 1e-6 <= off <= disp + 1e-6):
            problems.append(f"offset {off} not in [max(F, C) = {max(F or 0.0, C)}, dispatch {disp}]")
        if fin.get("limit") != math.floor(total - off - reserve):
            problems.append(f"limit {fin.get('limit')} != floor({total} - offset - {reserve})")
        rep = fin.get("report") if isinstance(fin.get("report"), dict) else {}
        if rep.get("seconds") != fin.get("limit"):
            problems.append(f"the final tool ran --seconds {rep.get('seconds')}, not the limit {fin.get('limit')}")
        if abs(((rep.get("imports") or {}).get("offset_seconds") or -1) - off) > 1e-6:
            problems.append("the final tool's --offset is not the recorded offset")
        if not (rep.get("immutability") or {}).get("unchanged"):
            problems.append("the final tool's learner-cell tree hash changed (or was not recorded)")
        imported = [c.get("candidate_id") for c in ((rec.get("imports") or {}).get("spec") or {}).get("certificates", [])]
        cell_direct = [c.get("candidate_id") for c in (fr_ or {}).get("certificates") or []
                       if c.get("kind") == "direct_global"]
        if imported != cell_direct:
            problems.append(f"imported {imported} != the global final's direct_global certificates {cell_direct}")
        final = final_credit(rep, disp)
    else:
        final = {}
    F_prefix = F if F is not None else (seen.get("F") or total)
    again = credit(prefix_credit(cell, F_prefix), learner_credit(fresh, d), final)
    notes = []
    for t in ("rd", "pc"):
        a, b = ((rec.get("credit") or {}).get(t) or {}).get("sources") or {}, again[t]["sources"]
        for src in ("learner", "final"):                               # the arm's own sources must re-derive exactly
            x, y = a.get(src), b.get(src)
            if (x is None) != (y is None) or (x is not None and abs(x - y) > 1e-6):
                problems.append(f"credit {t} {src}: recorded {x}, recomputed {y}")
        if a.get("prefix") != b.get("prefix"):                         # the real-time record saw a live cell.json
            notes.append(f"credit {t} prefix: recorded {a.get('prefix')}, final record {b.get('prefix')}")
    out.update(credit=again, notes=notes)
    return out, problems


def tree_hash(host, path):
    q = shlex.quote
    done = ssh(host, f"cd {q(path)} && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | "
                     f"cut -d' ' -f1", timeout=300)
    return done["stdout"].strip() if done["returncode"] == 0 else None


def audit(case, draw, host="eda-2"):
    rebind()
    rid = f"rp-m2c-{case}-{draw}"
    rec_dir = M2C / "cells" / rid
    rec = json.loads((rec_dir / "m2c.json").read_text())
    root, gdir, server_cell, gcell = global_paths(case, draw)
    cell = json.loads((gdir / "cell.json").read_text())
    if "elapsed_since_t0" not in cell:
        return {"cell": rid, "ok": False, "problems": ["the global cell has not finished"]}
    fresh, guard = read_learner(CON / "cells" / rec["learner_cell"], CON / "runs" / rec["learner_cell"])
    out, problems = audit_record(rec, cell, fresh, guard)
    lcell_server = f"{fwl.WS}/{rec['learner_cell_area']}/{rec['learner_cell']}"
    before = tree_hash(host, lcell_server)
    fin = rec.get("final") or {}
    attrib = stock = None
    if fin.get("launched"):
        spec = dict((rec.get("imports") or {}).get("spec") or {})
        spec.pop("shared_final_dir", None)
        spec["shared_final_run_id"] = (out.get("final_record") or {}).get("run_id")
        got = verify_remote(spec, host)                              # the Stage L/M check on the real final run
        extra_ok = [x for x in got.get("refused") or [] if not (
            "not listed by the cell" in x and (rec.get("imports") or {}).get("not_imported"))]
        stock = {"imported": [x["assume"] for x in got.get("imported", [])], "refused": got.get("refused")}
        if extra_ok or stock["imported"] != (rec.get("imports") or {}).get("verified"):
            problems.append(f"stock re-verification against the real BH final run: {stock}")
        done = ssh(host, f"python3 -B {fwl.WS}/{AREA}/tools/rl_attrib.py --ws {fwl.WS} --cell {shlex.quote(lcell_server)} "
                         f"--finals {fwl.WS}/{FINALS_M2C} --jobs 8 --offset {fin['offset']!r}")
        try:
            attrib = json.loads(done["stdout"])
        except ValueError:
            attrib = {"stderr": done["stderr"][-500:]}
        if done["returncode"] != 0:
            problems.append("rl_attrib: not attributed")
    after = tree_hash(host, lcell_server)
    if before is None or before != after:
        problems.append("learner server cell tree hash changed during the audit (or unreadable)")
    result = {"cell": rid, "recomputed": out, "stock_imports": stock, "attribution": attrib,
              "tree_hash": {"before": before, "after": after}, "problems": problems, "ok": not problems,
              "utc": utc_now()}
    path = rec_dir / "audit.json"
    if not path.exists():
        with path.open("x") as f:
            f.write(json.dumps(result, indent=1, sort_keys=True, default=str) + "\n")
    return result


def stage(host):
    """Copy the staged tools to <FP>/<AREA>/tools on the server (mode 444); refuse a differing existing file."""
    q = shlex.quote
    dest = f"{fwl.WS}/{AREA}/tools"
    have = ssh(host, f"mkdir -p {q(dest)} && cd {q(dest)} && sha256sum * 2>/dev/null || true")
    remote = {l.split()[1]: l.split()[0] for l in have["stdout"].splitlines() if len(l.split()) == 2}
    out = {"dest": dest, "copied": [], "same": [], "refused": []}
    for n, p in sorted(STAGED.items()):
        if n in remote:
            (out["same"] if remote[n] == sha(p) else out["refused"]).append(n)
            continue
        up = ssh(host, f"cd {q(dest)} && set -o noclobber && cat > {q(n)} && chmod 444 {q(n)}", stdin=p.read_text())
        (out["copied"] if up["returncode"] == 0 else out["refused"]).append(n)
    again = ssh(host, f"cd {q(dest)} && sha256sum *")
    remote = {l.split()[1]: l.split()[0] for l in again["stdout"].splitlines() if len(l.split()) == 2}
    out["mismatch"] = sorted(n for n, p in STAGED.items() if remote.get(n) != sha(p))
    out["ok"] = not out["refused"] and not out["mismatch"]
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stage")
    s.add_argument("--host", required=True)
    for name in ("plan-check", "preflight", "learn", "m2c", "final-check", "audit"):
        s = sub.add_parser(name)
        s.add_argument("--case", required=True, choices=sorted(ri.DRIVER))
        if name != "plan-check":
            s.add_argument("--draw", type=int, required=True, choices=DRAWS)
        if name in ("preflight", "learn", "m2c"):
            s.add_argument("--host", required=True)
        if name == "audit":
            s.add_argument("--host", default="eda-2", help="any host (shared storage); zero Jasper")
        if name == "m2c":
            s.add_argument("--allow-same-host", action="store_true")
    a = p.parse_args(argv)
    if a.cmd == "stage":
        rebind()
        out = stage(a.host)
    elif a.cmd == "plan-check":
        out = plan_check(a.case)
    elif a.cmd == "preflight":
        out = preflight(a.case, a.host, a.draw)
    elif a.cmd == "learn":
        out = learn(a.case, a.host, a.draw)
    elif a.cmd == "m2c":
        out = m2c(a.case, a.draw, a.host, a.allow_same_host)
    elif a.cmd == "final-check":
        out = final_check(a.case, a.draw)
    else:
        out = audit(a.case, a.draw, a.host)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    if a.cmd in ("learn", "m2c"):
        return 3 if out.get("refused") else 0
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
