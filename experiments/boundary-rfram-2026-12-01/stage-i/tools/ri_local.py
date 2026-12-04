#!/usr/bin/env python3
"""Stage I: fresh BC / M1R cells on the whole-`rf_ram` boundary, every call at 8 engine jobs, 1,800 s case clock,
one final on the CUT model (`--final cut`; `connected` and `both` are available as options).

The Stage C launcher (stage-c/tools/rc_local.py) generalised, again a process-local wrapper around the accepted
fresh-width-local/fwl_local.py, imported UNCHANGED, and through it fresh_local.Driver, the frozen matched launcher
(launch_cell.py, guarded_unattended.py) and the accepted final tool lfs_w8.py (staged unchanged beside lfs_i.py).

Process-local changes relative to Stage C (no frozen file is modified):
  1. pin: ripin.json beside this file, client peer ../client;
  2. case clock: namespace total 1800 s (fresh_local.TOTAL 900), learning dispatch 1300 s (fwl_local.LEARN 650,
     passed to guarded_unattended as --budget-seconds), final cap FINAL_CAP (fresh_local.FINAL_MAX 300), reserve
     25 s and FINAL_MIN 30 s unchanged; all are Namespace values the frozen Driver already reads (a.total, a.learn,
     a.final_max, a.reserve);
  3. widths: `start --engine-jobs 8` (the job-wide opt-in of the pinned source) runs every learning call at 8;
     launch_cell.ENGINE_JOBS (a record-only constant) set to 8 so the launcher's per-call width check names 8;
  4. final: the staged lfs_i.py with --final {cut|connected|both} --jobs 8 [--cut-share F]; credit per target at
     dispatch offset + its determination stamp (cut) or call end (connected) from that tool, via fresh_local.credit
     replaced process-locally; the fresh_local record's fixed `engine_jobs_per_call: 2` is overwritten with 8;
  5. outputs: ../cells, ../lanes, ../runs; server area artifacts/boundary-rfram-20261201/stage-i.
Unchanged from Stage C: boundary rf_ram, --enable-prev on init, drivers (RD add/xori/srai, PC bge/jalr/sw), arms
(BC: 2 C rounds x 3; M1R: + --enable-m1 --residual-depth 3), turn caps BC 2 / M1R 4, claude-opus-5-5 high,
load gate, one cell per process.

  python3 -B ri_local.py plan-check
  python3 -B ri_local.py preflight --host eda-X [--cell ri-bc-add-1 ...]
  python3 -B ri_local.py run --label BC --case add --host eda-X [--final cut] [--cut-share 0.5]
  python3 -B ri_local.py summarize
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shlex
import sys
import types

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent                                               # boundary-rfram-2026-12-01/stage-i
PROJECT = STAGE.parents[1]
FWL_DIR = PROJECT / "report-evaluation-2026-11-30" / "fresh-width-local"
sys.dont_write_bytecode = True
sys.path.insert(0, str(FWL_DIR))
import fwl_local as fwl  # noqa: E402

fl = fwl.fl
PIN = json.loads((TOOLS / "ripin.json").read_text())
AREA = PIN["area"]                                                  # artifacts/boundary-rfram-20261201/stage-i
BOUNDARY = "rf_ram"
DRIVER = {"add": "rd", "xori": "rd", "srai": "rd", "bge": "pc", "jalr": "pc", "sw": "pc"}
LABELS = ("BC", "M1R")
JOBS = 8
TOTAL, LEARN, RESERVE = 1800.0, 1300.0, 25.0
FINAL_CAP = 1800                                                    # no cap beyond the remaining case time
FINALS = ("cut", "connected", "both")
LOAD_FRACTION = 0.35
CLIENT = STAGE / "client"
FINAL_TOOL = TOOLS / "lfs_i.py"
STAGED = {n: TOOLS / n for n in ("lfs_i.py", "lfs_w8.py", "lfi_attrib.py", "fwwidth.py", "fw_attrib.py",
                                 "sessiontime.py")}
ORIGINAL = {k: getattr(fwl, k) for k in ("HERE", "AREA", "CASES", "WIDTHS", "PEER", "fwpin", "cell_id", "Driver",
                                         "patch_launcher", "configure_final", "tool_path", "namespace", "STAGED")}
ORIGINAL_FL = {"CELLS": fl.CELLS, "LANES": fl.LANES, "credit": fl.credit}
SETTINGS = {"final": "cut", "cut_share": 0.5}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


def pin_module():
    pin = types.SimpleNamespace(PIN=dict(PIN), BASE=PIN["base"], BRANCH=PIN["branch"], WORKTREE=PIN["worktree"],
                                COMMIT=PIN["commit"], AREA=AREA, SET=len(PIN["commit"]) == 40
                                and all(c in "0123456789abcdef" for c in PIN["commit"]))

    def require():
        if not pin.SET:
            raise SystemExit("ripin.json has no 40-hex commit")
        return pin.PIN
    pin.require = require
    return pin


def cell_id(label, case, width=JOBS, draw=1):
    if label not in LABELS or case not in DRIVER or width != JOBS or draw not in (1, 2):
        raise SystemExit("cell is ri-<bc|m1r>-<case>-<1|2> (-2 only for a technical repeat)")
    return f"ri-{label.lower()}-{case}-{draw}"


def load_gate(server_probe):
    try:
        load1, cpus = float(server_probe["loadavg"][0]), int(server_probe["cpus"])
    except (KeyError, TypeError, ValueError, IndexError):
        return [f"no usable load figures in the launcher probe: {server_probe!r:.200}"]
    return [] if load1 < LOAD_FRACTION * cpus else [f"host load {load1} >= {LOAD_FRACTION} x {cpus} cores"]


def patch_launcher(lc, spec, driver):
    """fwl_local's patch (unchanged checks, residual, driving property), then the rf_ram boundary check,
    `--engine-jobs 8` on start and `--enable-prev` on init."""
    lc = ORIGINAL["patch_launcher"](lc, spec, driver)
    lc.ENGINE_JOBS = JOBS
    stock = lc.plan

    def plan(args, claude):
        out = stock(args, claude)
        if out["start"].count(f" --boundary {BOUNDARY} ") != 1 or "--engine-jobs" in out["start"]:
            raise lc.Refused("start line does not select the rf_ram boundary, or already sets a width")
        if "--enable-prev" in out["init"]:
            raise lc.Refused("unexpected launcher init line (prev already present)")
        out["start"] += f" --engine-jobs {JOBS}"
        out["init"] += " --enable-prev"
        return out
    lc.plan = plan
    return lc


def configure_final(width):
    fl.LOCAL_FINAL = FINAL_TOOL
    fl.FINAL_AREA = AREA + "/finals"


def tool_path(width):
    return f"{fwl.WS}/{AREA}/tools/lfs_i.py"


def namespace(label, case, width, host):
    a = ORIGINAL["namespace"](label, case, width, host)
    a.total, a.learn, a.final_max, a.reserve = TOTAL, LEARN, FINAL_CAP, RESERVE
    return a


def credit(learned, final, final_end_offset, total=TOTAL):
    """fresh_local.credit with per-target final times: dispatch offset + the tool's per-target seconds."""
    out = {}
    completed = (final or {}).get("status") == "completed"
    dispatch = (final or {}).get("_dispatch_offset")
    for t in ("rd", "pc"):
        if learned[t]["credited"]:
            out[t] = {"credited": True, "stage": "learning", "offset_seconds": learned[t]["offset_seconds"]}
            continue
        row = (((final or {}).get("targets") or {}).get(t) or {})
        first = row.get("first") or {}
        at = None if not (completed and row.get("proved")) or dispatch is None or \
            first.get("seconds_from_tool_start") is None else dispatch + first["seconds_from_tool_start"]
        if at is not None and at <= total:
            out[t] = {"credited": True, "stage": f"final_{first.get('part')}", "offset_seconds": at,
                      "time_source": first.get("time_source"),
                      "note": "dispatch offset + server-side seconds from the final tool's start (ssh start-up "
                              "before the tool starts is not added: a lower bound by that latency)"}
        elif at is not None:
            out[t] = {"credited": False, "stage": f"final_{first.get('part')}", "label": "proved_after_deadline",
                      "offset_seconds": at}
        else:
            parts = row.get("parts") or []
            out[t] = {"credited": False, "stage": "final" if final else "learning",
                      "label": (parts[0].get("verdict") if parts else None) or
                      ("no_final" if final is None else "final_not_completed")}
    out["full_case_credited"] = out["rd"]["credited"] and out["pc"]["credited"]
    return out


class Driver(ORIGINAL["Driver"]):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        self.record["policy"]["engine_jobs_per_call"] = JOBS
        self.record["policy"]["note"] = "stage-i: every learning call and the final at 8 (start --engine-jobs 8)"
        self.record["fresh_width_local"]["learning_engine_jobs"] = JOBS
        self.record["stage_i"] = {
            "protocol": "boundary-rfram-2026-12-01/stage-i/PROTOCOL.md", "wrapper_sha256": sha(__file__),
            "fwl_local_sha256": sha(fwl.__file__), "pin": dict(PIN), "server_area": AREA, "boundary": BOUNDARY,
            "final": SETTINGS["final"], "cut_share": SETTINGS["cut_share"] if SETTINGS["final"] == "both" else None,
            "clock": {"total": TOTAL, "learn": LEARN, "reserve": RESERVE, "final_cap": FINAL_CAP},
            "tools": {n: sha(p) for n, p in STAGED.items()}}

    def launcher_args(self):
        args = super().launcher_args()
        args.boundary = BOUNDARY
        return args

    def checks(self, server):
        problems, report = super().checks(server)
        probe = report.get("server") or {}
        problems += load_gate(probe)
        # fresh_local's own host lane (held until a cell's final has drained) is claimed only after these checks
        # in Driver.run; check it here too, so a preflight on a busy host fails instead of a later refusal.
        lane = fl.LANES / f"{self.a.host}.lock"
        if lane.exists():
            problems.append(f"fresh lane {self.a.host} is held by {lane.read_text()[:200]!r}")
        self.record["stage_i"]["predispatch"] = {k: probe.get(k) for k in
                                                 ("loadavg", "cpus", "live_jasper_processes", "head", "cell_exists")}
        return problems, report

    def final(self, server, seconds, elapsed):
        a = self.a
        logs = self.cell_dir / "final-ssh"
        logs.mkdir()
        server.log_dir = logs
        q = shlex.quote
        mode = SETTINGS["final"]
        share = f" --cut-share {SETTINGS['cut_share']}" if mode == "both" else ""
        cmd = (f"cd {q(a.repository)} && source {q(fwl.WS + '/cadencerc')} >/dev/null 2>&1 && PYTHONDONTWRITEBYTECODE=1 "
               f"PYTHONPATH=.:src python3 -B {q(a.tool)} run {q(fwl.WS)} {q(a.cell)} --seconds {int(seconds)} "
               f"--final {mode}{share} --jobs {JOBS} --cell-area {q(AREA + '/cells')} "
               f"--out-area {q(AREA + '/finals')} --worktree {q(PIN['worktree'])} --commit {PIN['commit'][:7]}")
        dispatch = self.clock() - self.t0
        self.note("final_dispatch", seconds=seconds, offset=dispatch, final_engine_jobs=JOBS, final=mode)
        span, out, err = server.ssh(cmd, seconds + 2 * 120 + 300 + 180, "final")
        end_offset = self.clock() - self.t0
        report, label = fl.classify_final(span, out)
        if isinstance(report, dict):
            report["_dispatch_offset"] = dispatch
        self.record["final"] = {"launched": True, "label": label, "prove_limit_seconds": seconds, "final": mode,
                                "final_engine_jobs": JOBS, "elapsed_before_final": elapsed,
                                "dispatch_offset": dispatch, "end_offset": end_offset, "ssh": span,
                                "stderr_tail": err[-2000:],
                                "out_dir": f"{fwl.WS}/{AREA}/finals/{a.cell}-{mode}-{int(seconds)}s",
                                "report": report}
        return report, end_offset


def bind():
    fwl.HERE, fwl.AREA, fwl.CASES, fwl.WIDTHS = STAGE, AREA, dict(DRIVER), (JOBS,)
    fwl.PEER, fwl.fwpin, fwl.STAGED = CLIENT, pin_module(), dict(STAGED)
    fwl.cell_id, fwl.Driver, fwl.patch_launcher = cell_id, Driver, patch_launcher
    fwl.configure_final, fwl.tool_path, fwl.namespace = configure_final, tool_path, namespace
    fl.CELLS, fl.LANES, fl.credit = STAGE / "cells", STAGE / "lanes", credit


def unbind():
    for k, v in ORIGINAL.items():
        setattr(fwl, k, v)
    for k, v in ORIGINAL_FL.items():
        setattr(fl, k, v)


def fresh_launcher(label, case):
    sys.modules.pop("launch_cell", None)
    fwl.configure_final(JOBS)
    a = fwl.namespace(label, case, JOBS, "eda-x")
    lc = fwl.patch_launcher(fl.load_launcher(a.repository, a.commit, a.peer), fwl.ARMS[label], fwl.CASES[case])
    return a, lc


def render(label, case):
    a, lc = fresh_launcher(label, case)
    args = fl.Driver.launcher_args(types.SimpleNamespace(a=a))
    if fwl.Driver is Driver:
        args.boundary = BOUNDARY
    plan = lc.plan(args, "claude")
    out = {k: plan[k].replace(plan["server_cell"], "<CELL>").replace(a.repository, "<REPO>") for k in ("start", "init")}
    out.update(server_cell=plan["server_cell"], repository=a.repository, commit=a.commit, peer=str(lc.PEER),
               max_turns=lc.MAX_TURNS[fwl.ARMS[label]["arm"]], tool=a.tool, cell=a.cell, model=(lc.MODEL, lc.EFFORT),
               runs=str(lc.RUNS), clock=(a.total, a.learn, a.final_max, a.reserve),
               unattended_argv=[x.replace(str(lc.RUNS), "<RUNS>") for x in plan["unattended_argv"]])
    sys.modules.pop("launch_cell", None)
    return out


def plan_check():
    """Each ri cell renders the local-pair BGE reference of its arm except exactly: case/driver, `--boundary
    rf_ram` and `--engine-jobs 8` on start, ` --enable-prev` on init, the learning budget 1300 in the coordinator
    argv, and the pinned paths. Turn caps and model identical."""
    unbind()
    fwl.CASES, fwl.WIDTHS = {"bge": "pc"}, (8,)
    try:
        ref = {label: render(label, "bge") for label in LABELS}
    finally:
        unbind()
    bind()
    out = {"pin": dict(PIN), "pin_set": fwl.fwpin.SET, "cells": {}, "problems": []}
    for case, drv in DRIVER.items():
        for label in LABELS:
            r, f = render(label, case), ref[label]
            want_start = (f["start"].replace("serv_insn_bge", f"serv_insn_{case}")
                          .replace("--boundary alu ", f"--boundary {BOUNDARY} ")
                          .replace("--driving-property pc", f"--driving-property {drv}") + f" --engine-jobs {JOBS}")
            argv_ref = [x.replace("serv_insn_bge", f"serv_insn_{case}").replace(f["repository"], r["repository"])
                        .replace(f["server_cell"].rsplit("/", 1)[0], r["server_cell"].rsplit("/", 1)[0])
                        .replace(f["cell"], r["cell"]).replace("650.0", repr(LEARN)) for x in f["unattended_argv"]]
            checks = {"start": r["start"] == want_start,
                      "init_is_reference_plus_enable_prev": r["init"] == f["init"] + " --enable-prev",
                      "coordinator_argv_identical_modulo_paths_and_budget": r["unattended_argv"][1:] == argv_ref[1:],
                      "learning_budget_1300": repr(LEARN) in r["unattended_argv"],
                      "turn_cap_identical": r["max_turns"] == f["max_turns"],
                      "model": r["model"] == ("claude-opus-5-5", "high"),
                      "clock": r["clock"] == (TOTAL, LEARN, FINAL_CAP, RESERVE),
                      "pinned": r["repository"].endswith("/" + PIN["worktree"]) and r["commit"] == PIN["commit"][:7]
                      and r["peer"] == str(CLIENT),
                      "own_areas": r["server_cell"].endswith(f"{AREA}/cells/{r['cell']}")
                      and r["tool"].endswith(f"{AREA}/tools/lfs_i.py") and r["runs"] == str(STAGE / "runs")}
            out["cells"][r["cell"]] = dict(r, checks=checks)
            out["problems"] += [f"{r['cell']}: {k}" for k, ok in checks.items() if not ok]
    out["peer_present"] = (CLIENT / "src" / "civ" / "runner.py").is_file()
    out["missing_tools"] = sorted(n for n, p in STAGED.items() if sha(p) is None)
    out["ok"] = out["pin_set"] and out["peer_present"] and not out["missing_tools"] and not out["problems"]
    return out


def preflight(host, cells):
    bind()
    fwl.fwpin.require()
    rows = {}
    for cell in cells:
        _, label, case, draw = cell.split("-")
        label = {"bc": "BC", "m1r": "M1R"}[label]
        a, lc = fresh_launcher(label, case)
        a.host = host
        driver = fwl.Driver(a, lc, label, JOBS, DRIVER[case])
        problems, report = driver.checks(lc.Server(host, a.workspace, a.repository))
        rows[cell] = {"problems": problems, "start": report["commands"]["start"], "init": report["commands"]["init"],
                      "unattended_argv": report["commands"]["unattended_argv"], "claude": report.get("claude"),
                      "server": {k: (report.get("server") or {}).get(k) for k in
                                 ("head", "porcelain", "loadavg", "cpus", "live_jasper_processes", "cell_exists")},
                      "final_tool": a.tool, "final_tool_sha256": sha(FINAL_TOOL)}
        sys.modules.pop("launch_cell", None)
    return {"host": host, "cells": rows, "ok": all(not r["problems"] for r in rows.values())}


def run(label, case, host, draw=1):
    if "launch_cell" in sys.modules:
        raise SystemExit("launch_cell already imported in this interpreter (one cell per process)")
    bind()
    fwl.fwpin.require()
    if None in {sha(p) for p in STAGED.values()} or not (CLIENT / "src" / "civ" / "runner.py").is_file():
        raise SystemExit("staged tool or local client peer missing")
    cell = cell_id(label, case, JOBS, draw)
    if (STAGE / "cells" / cell).exists():
        return {"cell": cell, "refused": "cell directory exists (never rerun)"}
    orig = fwl.cell_id
    fwl.cell_id = lambda l, c, w, d=1: cell_id(l, c, w, draw)
    try:
        rec = fwl.run_cell(label, case, JOBS, host)
    finally:
        fwl.cell_id = orig
    return {k: rec.get(k) for k in ("cell", "refused", "outcome", "credit")}


def summarize():
    rows = []
    for path in sorted((STAGE / "cells").glob("ri-*/fresh.json")):
        rec = json.loads(path.read_text())
        fin = rec.get("final") or {}
        rep = fin.get("report") or {}
        rows.append({"cell": rec["cell"], "host": rec.get("host"),
                     "learning_end": (rec.get("learning") or {}).get("end_offset"),
                     "learning_outcome": (rec.get("learning") or {}).get("unattended_outcome"),
                     "final": fin.get("final"), "final_dispatch": fin.get("dispatch_offset"),
                     "final_L": fin.get("prove_limit_seconds"), "final_return": fin.get("end_offset"),
                     "final_targets": rep.get("targets"), "credit": rec.get("credit")})
    return rows


ALL_CELLS = [cell_id(label, case) for case in DRIVER for label in LABELS]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan-check")
    sub.add_parser("summarize")
    f = sub.add_parser("preflight")
    f.add_argument("--host", required=True)
    f.add_argument("--cell", action="append", choices=ALL_CELLS)
    r = sub.add_parser("run")
    r.add_argument("--label", required=True, choices=LABELS)
    r.add_argument("--case", required=True, choices=sorted(DRIVER))
    r.add_argument("--host", required=True)
    r.add_argument("--draw", type=int, default=1, choices=(1, 2), help="2 only for a technical repeat")
    r.add_argument("--final", choices=FINALS, default="cut")
    r.add_argument("--cut-share", type=float, default=0.5)
    a = p.parse_args(argv)
    if a.cmd == "run":
        if not 0 < a.cut_share < 1:
            p.error("--cut-share must be in (0, 1)")
        SETTINGS.update(final=a.final, cut_share=a.cut_share)
        out = run(a.label, a.case, a.host, a.draw)
    elif a.cmd == "plan-check":
        out = plan_check()
    elif a.cmd == "summarize":
        out = summarize()
    else:
        out = preflight(a.host, a.cell or ALL_CELLS)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    if a.cmd in ("plan-check", "preflight"):
        return 0 if out["ok"] else 1
    if a.cmd == "run":
        return 3 if out.get("refused") else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
