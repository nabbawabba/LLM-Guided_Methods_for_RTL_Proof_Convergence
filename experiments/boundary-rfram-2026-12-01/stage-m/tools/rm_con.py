#!/usr/bin/env python3
"""Stage M M2-con arm: a stock BC contract LEARNER started together with the global cell (no global cell needed to
start), and later ONE cut final with the learner's certified contract(s) plus the global cell's imported, re-verified
helpers, placed on the global cell's case clock.

  learn  rm-c-<case>-<draw>: stage-i/tools/ri_local.py's BC cell (imported UNCHANGED, rebound process-locally like
         rl_m2.py) with exactly one difference: the final is never launched (record final.launched = false, reason
         `stage_m_learner_no_final`). Same pin/worktree as Stage M M2-seq, `--engine-jobs 8`, `--enable-prev`,
         2 C rounds x 3, no local helper, turn cap 2, claude-opus-5-5 high in one fresh session, 1800 s clock with
         learning dispatch until 1300 s, load gate, own lanes (local stage-m/con/{cells,lanes,runs}).
         Afterwards (zero Jasper) a sidecar learner.json: UTC of the learner's t0 (guard first step), UTC of the end
         of learning (`learning_end` event: the launcher returned, cell drained), and the certified contracts as the
         stock final re-derives them (`lfs_l.py plan`, writes nothing).
  final  rm-m2c-<case>-<draw>: needs a finished learner and a finished global cell rm-g-<case>-1 of the same case.
         Clock zero = the global cell's t0 (cell.json t0_utc, whole seconds, truncated). d = learner t0 UTC -
         global t0 UTC (refused when |d| > 60 s); C = learner learning-end UTC - global t0 UTC; F = the global cell's
         branches.<shared|bh>.final.dispatch_t; offset = max(F, C); limit = floor(1800 - offset - 25) (>= 30).
         The final is lfs_l.py (unchanged Stage L bytes) on the learner's server cell with --imports-spec (the global
         certificates, re-verified against their own direct proof runs) and --offset = offset, output area
         stage-m/finals-m2c. Credit per original = the earliest of: the shared prefix (global p0/retry, t <= F), the
         learner's own learning credit + d, offset + determination seconds from the final tool's start; <= 1800.
         No final is launched when both originals are already credited by the prefix or the learner.
  audit  zero Jasper: recomputes d, C, F, offset, limit and every credit time from the global cell.json and the
         learner's fresh.json + guard.jsonl, compares them with the final record, and runs rl_attrib.py on the server
         (learning + final at 8 jobs, roster 5E + C + imported, stopat, script identity, offset).
  rehearse  DEVELOPMENT CONTROL (never scored, no model call): the `final` path on a SAVED learner record (e.g. Stage
         L rl-m2-add-1) with its global cell, fixed --limit, through rl_rehearse.py (EMPTY_INIT rebinding to the
         learner's original worktree); outputs under stage-m/rehearsal. The clock check is computed and reported but
         does not stop a rehearsal.

  python3 -B rm_con.py plan-check  --case add
  python3 -B rm_con.py preflight   --case add --host eda-N                     # learner, zero Jasper
  python3 -B rm_con.py learn       --case add --host eda-N
  python3 -B rm_con.py final-check --case add --global-cell <dir>              # alignment only, zero Jasper/ssh
  python3 -B rm_con.py final       --case add --host eda-N --global-cell <dir>
  python3 -B rm_con.py audit       --case add --global-cell <dir>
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
STAGE = TOOLS.parent                                                # boundary-rfram-2026-12-01/stage-m
CON = STAGE / "con"                                                 # learner cells / lanes / runs (local)
M2C = STAGE / "m2c"                                                 # final records (local)
REHEARSAL = STAGE / "rehearsal"
sys.dont_write_bytecode = True
sys.path.insert(0, str(STAGE.parent / "stage-i" / "tools"))
import ri_local as ri  # noqa: E402

fwl, fl = ri.fwl, ri.fl
ri.ORIGINAL_DRIVER = getattr(ri, "ORIGINAL_DRIVER", ri.Driver)
PIN = json.loads((TOOLS / "rlpin.json").read_text())
AREA = PIN["area"]                                                  # artifacts/boundary-rfram-20261201/stage-m
PROTOCOL = "boundary-rfram-2026-12-01/stage-m/PROTOCOL.md"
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

def load_global(path, case):
    path = Path(path)
    cell = json.loads((path / "cell.json").read_text())
    if cell.get("case") not in (case, f"serv_insn_{case}"):
        raise SystemExit(f"global cell {path} is case {cell.get('case')}, not {case}")
    branches = cell.get("branches") or {}
    branch = "shared" if "shared" in branches else ("bh" if "bh" in branches else None)
    if branch is None:
        raise SystemExit(f"the global cell has neither a shared nor a bh branch: {sorted(branches)}")
    final = (branches[branch] or {}).get("final") or {}
    if not final.get("launched") or final.get("dispatch_t") is None or not final.get("certificates"):
        raise SystemExit("the global cell has no launched shared final with certificates")
    if not cell.get("t0_utc"):
        raise SystemExit("the global cell has no t0_utc")
    return cell, branch, float(final["dispatch_t"]), final


def import_spec(path, cell, branch, F, final, offset, C):
    return {"global_cell": str(Path(path).resolve()), "global_cell_id": cell.get("cell"), "branch": branch,
            "global_cell_json_sha256": sha(Path(path) / "cell.json"),
            "shared_final_run_id": final["native"]["call"]["run_id"], "offset_seconds": offset,
            "stage_m": {"arm": "M2-con", "F": F, "C": C, "offset": offset, "global_t0_utc": cell.get("t0_utc")},
            "certificates": final["certificates"]}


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


def verify_remote(spec, host="eda-2"):
    done = ssh(host, f"python3 -B {fwl.WS}/{AREA}/tools/rl_imports.py --ws {fwl.WS} --input /dev/stdin", json.dumps(spec))
    try:
        return json.loads(done["stdout"])
    except ValueError:
        return {"imported": [], "refused": [f"rl_imports failed: {done['stderr'][-500:]}"]}


def load_probe(host):
    done = ssh(host, "cat /proc/loadavg; nproc", timeout=60)
    try:
        lines = done["stdout"].split("\n")
        load1, cpus = float(lines[0].split()[0]), int(lines[1])
    except (IndexError, ValueError):
        return {"problems": [f"no load figures from {host}"]}
    return {"load1": load1, "cpus": cpus,
            "problems": [] if load1 < ri.LOAD_FRACTION * cpus else [f"host load {load1} >= {ri.LOAD_FRACTION} x {cpus}"]}


# --- learner (ri_local rebound) ------------------------------------------------------------------------

def cell_id(label, case, width=ri.JOBS, draw=1):
    if label != "BC" or case not in ri.DRIVER or width != ri.JOBS or draw not in (1, 2):
        raise SystemExit("learner cell is rm-c-<case>-<1|2> (the stock BC contract loop)")
    return f"rm-c-{case}-{draw}"


def tool_path(width):
    return f"{fwl.WS}/{AREA}/tools/lfs_l.py"


class LearnDriver(ri.ORIGINAL_DRIVER):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        self.record["stage_m"] = {"protocol": PROTOCOL, "arm": "M2-con learner", "wrapper_sha256": sha(__file__),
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
    want = {"clock": (ri.TOTAL, ri.LEARN, ri.FINAL_CAP, ri.RESERVE), "cell": f"rm-c-{case}-1"}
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


# --- final -------------------------------------------------------------------------------------------

def final(case, host, global_cell, draw=1, learner_draw=1, rehearse=None):
    """One M2-con cut final. `rehearse` (development control) = dict(learner_cell_dir, learner_runs_dir,
    learner_cell_area, origin_worktree, limit)."""
    cell, branch, F, gfinal = load_global(global_cell, case)
    if rehearse:
        lcell = Path(rehearse["learner_cell_dir"]).name
        fresh, guard = read_learner(rehearse["learner_cell_dir"], rehearse["learner_runs_dir"])
        rid = f"rm-m2c-{case}-rehearsal"
        rec_dir, area_cells = REHEARSAL / "m2c" / rid, rehearse["learner_cell_area"]
        finals_area, imports = AREA + "/rehearsal/finals-m2c", f"{fwl.WS}/{AREA}/rehearsal/imports/{rid}.json"
    else:
        lcell = cell_id("BC", case, ri.JOBS, learner_draw)
        fresh, guard = read_learner(CON / "cells" / lcell, CON / "runs" / lcell)
        rid = f"rm-m2c-{case}-{draw}"
        rec_dir, area_cells = M2C / "cells" / rid, AREA + "/cells"
        finals_area, imports = FINALS_M2C, f"{fwl.WS}/{AREA}/imports/{rid}.json"
    clock = learner_clock(fresh, guard)
    if not clock["ok"]:
        return {"cell": rid, "refused": clock["problem"]}
    al = align(cell["t0_utc"], F, clock["t0_epoch"], clock["learning_end_epoch"])
    lp = learner_problems(fresh)
    prefix = prefix_credit(cell, F)
    learned = learner_credit(fresh, al["d_seconds"])
    rec = {"kind": "stage_m_m2con_final", "cell": rid, "case": case, "host": host, "protocol": PROTOCOL,
           "execution_class": "development_control" if rehearse else "fresh_cell", "rehearsal": rehearse,
           "wrapper_sha256": sha(__file__), "pin": dict(PIN), "learner_cell": lcell, "learner_cell_area": area_cells,
           "global_cell": str(Path(global_cell).resolve()), "global_cell_id": cell.get("cell"), "branch": branch,
           "learner_clock": clock, "alignment": al, "learner_problems": lp, "prefix": prefix, "learned": learned,
           "created_utc": utc_now(), "tools": {n: sha(p) for n, p in STAGED.items()}}
    limit = int(rehearse["limit"]) if rehearse else al["limit"]
    gate = [] if rehearse else al["problems"] + lp
    pre = credit(prefix, learned, {})
    if gate:
        return {"cell": rid, "refused": "; ".join(gate), "alignment": al}
    if pre["full_case_credited"] and not rehearse:
        rec["final"] = {"launched": False, "reason": "no_open_target"}
        rec["credit"] = pre
    probe = load_probe(host)
    if probe["problems"] and "final" not in rec:
        return {"cell": rid, "refused": "; ".join(probe["problems"])}
    rec_dir.mkdir(parents=True)                                     # exclusive: never rerun
    rec["load"] = probe
    try:
        if "final" not in rec:
            spec = import_spec(global_cell, cell, branch, F, gfinal, al["offset"], al["C"])
            verified = verify_remote(spec)
            rec["imports"] = {"verified": [x["assume"] for x in verified.get("imported", [])],
                              "refused": verified.get("refused"), "spec_server": imports}
            if verified.get("refused") or not verified.get("imported"):
                raise RuntimeError(f"imported helpers do not verify: {verified.get('refused')}")
            q = shlex.quote
            up = ssh("eda-2", f"mkdir -p {q(str(Path(imports).parent))} && set -o noclobber && cat > {q(imports)}",
                     json.dumps(spec, indent=1, sort_keys=True))
            if up["returncode"]:
                raise RuntimeError(f"could not write the imports spec exclusively: {up['stderr'][-300:]}")
            wt = f"{fwl.WS}/{PIN['worktree']}"
            tool = f"{fwl.WS}/{AREA}/tools/" + ("rl_rehearse.py" if rehearse else "lfs_l.py")
            pre_args = f"--origin-worktree {q(rehearse['origin_worktree'])} -- " if rehearse else ""
            cmd = (f"cd {q(wt)} && source {q(fwl.WS + '/cadencerc')} >/dev/null 2>&1 && PYTHONDONTWRITEBYTECODE=1 "
                   f"PYTHONPATH=.:src python3 -B {q(tool)} {pre_args}run {q(fwl.WS)} {q(lcell)} --seconds {limit} "
                   f"--final cut --jobs {ri.JOBS} --cell-area {q(area_cells)} --out-area {q(finals_area)} "
                   f"--worktree {q(PIN['worktree'])} --commit {PIN['commit'][:7]} --imports-spec {q(imports)} "
                   f"--offset {al['offset']!r}")
            rec["final"] = {"launched": True, "command": cmd, "limit": limit, "offset": al["offset"],
                            "dispatch_utc": utc_now(), "out_dir": f"{fwl.WS}/{finals_area}/{lcell}-cut-{limit}s"}
            span = ssh(host, cmd, timeout=limit + 2 * 120 + 300 + 180)
            report, label = fl.classify_final({"timed_out": span["timed_out"], "returncode": span["returncode"]},
                                              span["stdout"])
            rec["final"].update(end_utc=utc_now(), label=label, ssh_seconds=span["seconds"],
                                returncode=span["returncode"], timed_out=span["timed_out"],
                                stderr_tail=span["stderr"][-2000:], report=report)
            rec["credit"] = credit(prefix, learned, final_credit(report, al["offset"]))
        rec["outcome"] = "completed"
    except Exception as exc:                                        # recorded, never retried here
        rec["outcome"] = f"driver_error: {type(exc).__name__}: {exc}"
    finally:
        rec["finished_utc"] = utc_now()
        with (rec_dir / "m2c.json").open("x") as f:
            f.write(json.dumps(rec, indent=1, sort_keys=True, default=str) + "\n")
    return {k: rec.get(k) for k in ("cell", "outcome", "alignment", "credit")} | \
        {"final_label": (rec.get("final") or {}).get("label")}


def final_check(case, global_cell, learner_draw=1):
    cell, branch, F, _ = load_global(global_cell, case)
    lcell = cell_id("BC", case, ri.JOBS, learner_draw)
    fresh, guard = read_learner(CON / "cells" / lcell, CON / "runs" / lcell)
    clock = learner_clock(fresh, guard)
    al = align(cell["t0_utc"], F, clock["t0_epoch"], clock["learning_end_epoch"]) if clock["ok"] else None
    lp = learner_problems(fresh)
    return {"learner": lcell, "global": cell.get("cell"), "clock": clock, "alignment": al, "learner_problems": lp,
            "prefix": prefix_credit(cell, F), "ok": bool(al and al["ok"]) and not lp}


def audit(case, global_cell, draw=1, rehearsal_record=None):
    """Zero Jasper. Recompute the alignment and the credit from the global and learner records, compare, and run
    rl_attrib.py on the server for the learner cell and its M2-con final."""
    path = Path(rehearsal_record) if rehearsal_record else M2C / "cells" / f"rm-m2c-{case}-{draw}" / "m2c.json"
    rec = json.loads(path.read_text())
    cell, branch, F, _ = load_global(global_cell, case)
    if rec.get("rehearsal"):
        fresh, guard = read_learner(rec["rehearsal"]["learner_cell_dir"], rec["rehearsal"]["learner_runs_dir"])
    else:
        fresh, guard = read_learner(CON / "cells" / rec["learner_cell"], CON / "runs" / rec["learner_cell"])
    clock = learner_clock(fresh, guard)
    al = align(cell["t0_utc"], F, clock["t0_epoch"], clock["learning_end_epoch"])
    problems = []
    for k in ("d_seconds", "F", "C", "offset", "limit"):
        if abs(float(al[k]) - float(rec["alignment"][k])) > 1e-6:
            problems.append(f"alignment {k}: recorded {rec['alignment'][k]}, recomputed {al[k]}")
    if not rec.get("rehearsal") and not al["ok"]:
        problems += al["problems"]
    fin = rec.get("final") or {}
    rep = fin.get("report") if isinstance(fin.get("report"), dict) else {}
    again = credit(prefix_credit(cell, F), learner_credit(fresh, al["d_seconds"]), final_credit(rep, al["offset"]))
    for t in ("rd", "pc"):
        a, b = (rec.get("credit") or {}).get(t) or {}, again[t]
        if a.get("credited") != b.get("credited") or (b.get("offset_seconds") is not None and
                                                      abs(a.get("offset_seconds", -1) - b["offset_seconds"]) > 1e-6):
            problems.append(f"credit {t}: recorded {a.get('offset_seconds')}, recomputed {b.get('offset_seconds')}")
    if fin.get("launched"):
        if (rep.get("imports") or {}).get("offset_seconds") is None or \
                abs(rep["imports"]["offset_seconds"] - al["offset"]) > 1e-6:
            problems.append("the final tool's --offset is not the recomputed max(F, C)")
        if rep.get("seconds") != (rec["rehearsal"]["limit"] if rec.get("rehearsal") else al["limit"]):
            problems.append(f"final limit {rep.get('seconds')} != recomputed {al['limit']}")
        finals = (AREA + "/rehearsal/finals-m2c") if rec.get("rehearsal") else FINALS_M2C
        done = ssh("eda-2", f"python3 -B {fwl.WS}/{AREA}/tools/rl_attrib.py --ws {fwl.WS} "
                            f"--cell {fwl.WS}/{rec['learner_cell_area']}/{rec['learner_cell']} "
                            f"--finals {fwl.WS}/{finals} --jobs 8 --offset {al['offset']!r}")
        try:
            attrib = json.loads(done["stdout"])
        except ValueError:
            attrib = {"stderr": done["stderr"][-500:]}
        if done["returncode"] != 0:
            problems.append("rl_attrib: not attributed")
    else:
        attrib = None
    return {"cell": rec["cell"], "alignment": al, "credit": again, "attribution": attrib, "problems": problems,
            "execution_class": rec.get("execution_class"), "ok": not problems}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("plan-check", "preflight", "learn", "final-check", "final", "audit", "rehearse"):
        s = sub.add_parser(name)
        s.add_argument("--case", required=True, choices=sorted(ri.DRIVER))
        if name in ("preflight", "learn", "final", "rehearse"):
            s.add_argument("--host", required=True)
        if name in ("final-check", "final", "audit", "rehearse"):
            s.add_argument("--global-cell", required=True, help="client cell directory of the finished global cell")
        if name in ("preflight", "learn", "final", "audit"):
            s.add_argument("--draw", type=int, default=1, choices=(1, 2), help="2 only for a technical repeat")
        if name in ("final-check", "final"):
            s.add_argument("--learner-draw", type=int, default=1, choices=(1, 2))
        if name == "rehearse":
            s.add_argument("--learner-cell-dir", required=True)
            s.add_argument("--learner-runs-dir", required=True)
            s.add_argument("--learner-cell-area", required=True, help="server area of the saved learner cell")
            s.add_argument("--origin-worktree", required=True)
            s.add_argument("--limit", type=int, default=600)
        if name == "audit":
            s.add_argument("--rehearsal-record")
    a = p.parse_args(argv)
    if a.cmd == "plan-check":
        out = plan_check(a.case)
    elif a.cmd == "preflight":
        out = preflight(a.case, a.host, a.draw)
    elif a.cmd == "learn":
        out = learn(a.case, a.host, a.draw)
    elif a.cmd == "final-check":
        out = final_check(a.case, a.global_cell, a.learner_draw)
    elif a.cmd == "final":
        out = final(a.case, a.host, a.global_cell, a.draw, a.learner_draw)
    elif a.cmd == "rehearse":
        out = final(a.case, a.host, a.global_cell, rehearse={
            "learner_cell_dir": str(Path(a.learner_cell_dir).resolve()),
            "learner_runs_dir": str(Path(a.learner_runs_dir).resolve()), "learner_cell_area": a.learner_cell_area,
            "origin_worktree": a.origin_worktree, "limit": a.limit})
    else:
        out = audit(a.case, a.global_cell, a.draw, a.rehearsal_record)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    if a.cmd in ("learn", "final", "rehearse"):
        return 3 if out.get("refused") else 0
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
