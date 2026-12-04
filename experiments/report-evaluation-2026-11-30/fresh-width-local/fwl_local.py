#!/usr/bin/env python3
"""fresh-width LOCAL slice: fresh BC / M1R cells, learning at 2 engine jobs, the ORIGINAL final at W in {2, 8}
(PROTOCOL.md). Client-side controller; the operator runs it (SSH inside the imported launcher uses BatchMode=yes).

The accepted transfer-cases/local/tx_local.py pattern, i.e. fresh_local.Driver (900 s clock, 650 s learning, final
L = min(300, floor(900 - t - 25)), drain gate, credit, lanes, records) and the frozen matched launcher (start, init,
guarded civ.unattended run), imported UNCHANGED. Process-local settings only:
  * pin: the fresh-width feature pin from ../fresh-width/tools/fwpin.json (57128e7 + runner 1..8 + opt-in readback;
    57128e7 already carries the local M1 residual option, see PROTOCOL.md); local peer ../fresh-width/peer-fw;
  * stock init lines: --enable-capture (BC), + --enable-m1 --residual-depth 3 (M1R only); --driving-property rd;
    60/60 consumers (no --target-* flags, no hints); turn caps BC 2, M1R 4;
  * the final: fresh_local's staged-tool identity check (LOCAL_FINAL) and Driver.final point at the generated
    tools/lfs_w<W>.py, dispatched from the pin worktree with --cell-area/--out-area in this lane's server area.

  python3 -B fwl_local.py plan-check
  python3 -B fwl_local.py stage-local --out staged-tools
  python3 -B fwl_local.py run --arm M1R --case xori --width 8 --host eda-1
  python3 -B fwl_local.py summarize
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
FW = PROJECT / "report-evaluation-2026-11-30" / "fresh-width"
sys.dont_write_bytecode = True
sys.path.insert(0, str(PROJECT / "serv-proof-pilot-2026-11-29" / "fresh-local"))
import fresh_local as fl  # noqa: E402

_spec = importlib.util.spec_from_file_location("fwpin", FW / "tools" / "fwpin.py")
fwpin = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fwpin)

WS = fl.WORKSPACE
AREA = fwpin.AREA + "/local"                         # artifacts/report-evaluation-20261130/fresh-width/local
LEARN = 650.0
CASES = {"xori": "rd", "andi": "rd"}                 # XORI first, then the ANDI transfer case
ARMS = {"BC": {"arm": "BC", "turns": 2, "residual": None},
        "M1R": {"arm": "M1", "turns": 4, "residual": 3}}
WIDTHS = (2, 8)
PEER, T = FW / "peer-fw", HERE / "tools"
STAGED = {"lfs_w2.py": T / "lfs_w2.py", "lfs_w8.py": T / "lfs_w8.py", "lfw_attrib.py": T / "lfw_attrib.py",
          "fwwidth.py": FW / "tools" / "fwwidth.py", "fw_attrib.py": FW / "tools" / "fw_attrib.py"}
fl.CELLS, fl.LANES = HERE / "cells", HERE / "lanes"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


def cell_id(label, case, width, draw=1):
    if label not in ARMS or case not in CASES or width not in WIDTHS or draw != 1:
        raise SystemExit("cell is fwl-<bc|m1r>-<xori|andi>-w<2|8>-1 (one draw per configuration, no reroll)")
    return f"fwl-{label.lower()}-{case}-w{width}-{draw}"


def tool_path(width):
    return f"{WS}/{AREA}/tools/lfs_w{width}.py"


def patch_launcher(lc, spec, driver):
    """tx_local.patch_launcher with this lane's areas; refuses any non-stock init (e.g. --target-* flags)."""
    lc.SERVER_AREA, lc.RUNS = AREA + "/cells", HERE / "runs"
    lc.MAX_TURNS = dict(lc.MAX_TURNS, **{spec["arm"]: spec["turns"]})
    frozen = lc.plan

    def plan(args, claude):
        out = frozen(args, claude)
        if out["init"].count(" --enable-capture") != 1 or "--target-" in out["init"] or "--residual" in out["init"]:
            raise lc.Refused("unexpected launcher init line")
        if spec["arm"] == "BC" and (not out["init"].endswith(" --enable-capture") or "--enable-m1" in out["init"]):
            raise lc.Refused("unexpected BC launcher init line")
        if spec["arm"] == "M1" and not out["init"].endswith(" --enable-m1"):
            raise lc.Refused("unexpected M1 launcher init line")
        if spec["residual"] is not None:
            out["init"] += f" --residual-depth {spec['residual']}"
        if "--driving-property" in out["start"] or out["start"].count(" start --case ") != 1:
            raise lc.Refused("unexpected launcher start line")
        out["start"] += f" --driving-property {driver}"
        return out
    lc.plan = plan
    return lc


def configure_final(width):
    """fresh_local's staged-tool identity check and output-existence check point at this width's generated tool."""
    fl.LOCAL_FINAL = T / f"lfs_w{width}.py"
    fl.FINAL_AREA = AREA + "/finals"


def source_state(host, repo):
    done = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host,
                           f"cd {shlex.quote(repo)} && git rev-parse HEAD && git status --porcelain | wc -l"],
                          capture_output=True, text=True, timeout=60)
    lines = done.stdout.split()
    return {"utc": fl.now(), "host": host, "head": lines[0] if lines else None,
            "porcelain_lines": int(lines[1]) if len(lines) > 1 else None, "returncode": done.returncode}


class Driver(fl.Driver):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc)
        self.width = width
        self.record["fresh_width_local"] = {
            "protocol": "report-evaluation-2026-11-30/fresh-width-local/PROTOCOL.md", "arm": label, "case": a.case,
            "driving_property": driver, "learning_engine_jobs": 2, "final_engine_jobs": width,
            "final_tool": a.tool, "final_tool_sha256": sha(fl.LOCAL_FINAL), "pin": dict(fwpin.PIN),
            "learn_seconds": LEARN, "max_turns": ARMS[label]["turns"], "residual_depth": ARMS[label]["residual"],
            "consumer_limits": "stock 60/60", "controller_sha256": sha(__file__),
            "source_start": source_state(a.host, a.repository)}

    def final(self, server, seconds, elapsed):
        a = self.a
        logs = self.cell_dir / "final-ssh"
        logs.mkdir()
        server.log_dir = logs
        q = shlex.quote
        cmd = (f"cd {q(a.repository)} && source {q(WS + '/cadencerc')} >/dev/null 2>&1 && PYTHONDONTWRITEBYTECODE=1 "
               f"PYTHONPATH=.:src python3 -B {q(a.tool)} run {q(WS)} {q(a.cell)} --seconds {int(seconds)} "
               f"--cell-area {q(AREA + '/cells')} --out-area {q(AREA + '/finals')} --worktree {q(fwpin.WORKTREE)} "
               f"--commit {fwpin.COMMIT[:7]}")
        dispatch = self.clock() - self.t0
        self.note("final_dispatch", seconds=seconds, offset=dispatch, final_engine_jobs=self.width)
        span, out, err = server.ssh(cmd, seconds + 120 + 300 + 180, "final")
        end_offset = self.clock() - self.t0
        report, label = fl.classify_final(span, out)
        self.record["final"] = {"launched": True, "label": label, "prove_limit_seconds": seconds,
                                "final_engine_jobs": self.width, "elapsed_before_final": elapsed,
                                "dispatch_offset": dispatch, "end_offset": end_offset, "ssh": span,
                                "stderr_tail": err[-2000:], "out_dir": f"{WS}/{AREA}/finals/{a.cell}-{seconds}s",
                                "report": report}
        return report, end_offset


def namespace(label, case, width, host):
    spec = ARMS[label]
    return argparse.Namespace(host=host, case=case, arm=spec["arm"], case_id=f"serv_insn_{case}",
                              cell=cell_id(label, case, width), workspace=WS, repository=f"{WS}/{fwpin.WORKTREE}",
                              commit=fwpin.COMMIT[:7], peer=str(PEER), tool=tool_path(width), total=fl.TOTAL,
                              learn=LEARN, final_max=fl.FINAL_MAX, reserve=fl.RESERVE, lane=None, claude=None,
                              execution_class="development_control")


def run_cell(label, case, width, host):
    configure_final(width)
    a = namespace(label, case, width, host)
    lc = patch_launcher(fl.load_launcher(a.repository, a.commit, a.peer), ARMS[label], CASES[case])
    driver = Driver(a, lc, label, width, CASES[case])
    original_release = driver.release

    def release(server, lane):
        driver.record["fresh_width_local"]["source_end"] = source_state(host, a.repository)
        return original_release(server, lane)
    driver.release = release
    try:
        return driver.run()
    except (fl.Refused, lc.Refused) as exc:
        return {"cell": a.cell, "refused": str(exc)}


def plan_check():
    """Render-only: every registered cell's start/init/turn cap. The two widths of an (arm, case) must render
    byte-identical start and init lines and equal turn caps (learning identical); only the final tool differs."""
    out, rows = {"pin": dict(fwpin.PIN), "pin_set": fwpin.SET, "cells": {}}, {}
    for label in ARMS:
        for case in CASES:
            for width in WIDTHS:
                configure_final(width)
                a = namespace(label, case, width, "eda-x")
                lc = patch_launcher(fl.load_launcher(a.repository, a.commit, a.peer), ARMS[label], CASES[case])
                plan = lc.plan(fl.Driver(a, lc).launcher_args(), "claude")
                norm = {k: plan[k].replace(plan["server_cell"], "<CELL>") for k in ("start", "init")}
                rows[(label, case, width)] = (norm, lc.MAX_TURNS[ARMS[label]["arm"]])
                out["cells"][a.cell] = {"start": plan["start"], "init": plan["init"], "server_cell": plan["server_cell"],
                                        "max_turns": lc.MAX_TURNS[ARMS[label]["arm"]], "final_tool": a.tool,
                                        "local_final": str(fl.LOCAL_FINAL), "local_final_sha256": sha(fl.LOCAL_FINAL)}
                sys.modules.pop("launch_cell", None)
            out[f"{label}-{case}-widths-identical-learning"] = rows[(label, case, 2)] == rows[(label, case, 8)]
    out["stock_init_flags_only"] = all(
        ("--residual-depth 3" in c["init"]) == k.startswith("fwl-m1r-") and "--target-" not in c["init"]
        for k, c in out["cells"].items())
    out["tools"] = {n: sha(p) for n, p in STAGED.items()}
    out["missing_tools"] = sorted(n for n, h in out["tools"].items() if h is None)
    out["peer_present"] = (PEER / "src" / "civ" / "runner.py").is_file()
    return out


def stage_local(dest):
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=False)
    for name, path in sorted(STAGED.items()):
        shutil.copyfile(path, dest / name)
    return {n: sha(dest / n) for n in sorted(STAGED)}


def summarize():
    """Per cell: learning end, native final start (dispatch), L, final width, both targets, credit, mapped C/H."""
    rows = []
    for path in sorted((HERE / "cells").glob("fwl-*/fresh.json")):
        rec = json.loads(path.read_text())
        fin, lw = rec.get("final") or {}, rec.get("fresh_width_local") or {}
        rep = fin.get("report") or {}
        mapping = rep.get("mapping") or {}
        local = mapping.get("local_helpers") or []
        rows.append({
            "cell": rec["cell"], "arm": lw.get("arm"), "case": lw.get("case"), "final_jobs": lw.get("final_engine_jobs"),
            "host": rec.get("host"), "learning_end": (rec.get("learning") or {}).get("end_offset"),
            "learning_outcome": (rec.get("learning") or {}).get("unattended_outcome"),
            "final_dispatch": fin.get("dispatch_offset"), "final_L": fin.get("prove_limit_seconds"),
            "final_return": fin.get("end_offset"), "final_run_id": ((rep.get("native") or {}).get("call") or {}).get("run_id"),
            "final_problems": (rep.get("native") or {}).get("problems"), "width_evidence": rep.get("width"),
            "targets": {t: [v.get("outcome"), v.get("time"), v.get("engine")] for t, v in (rep.get("targets") or {}).items()},
            "credit": rec.get("credit"),
            "mapped": {"c": len(mapping.get("contracts") or []),
                       "h1": sum(1 for x in local if x["assume"].startswith("civ_lh_")),
                       "h2": sum(1 for x in local if x["assume"].startswith("civ_lh2_")),
                       "excluded": len(mapping.get("excluded") or [])},
            "source": [rep.get("source"), rep.get("source_after")]})
    print(json.dumps(rows, indent=1, default=str))
    return rows


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan-check")
    sub.add_parser("summarize")
    s = sub.add_parser("stage-local")
    s.add_argument("--out", default=str(HERE / "staged-tools"))
    r = sub.add_parser("run")
    r.add_argument("--arm", required=True, choices=sorted(ARMS))
    r.add_argument("--case", required=True, choices=sorted(CASES))
    r.add_argument("--width", required=True, type=int, choices=WIDTHS)
    r.add_argument("--host", required=True)
    a = p.parse_args(argv)
    if a.cmd == "plan-check":
        print(json.dumps(plan_check(), indent=1, sort_keys=True, default=str))
        return 0
    if a.cmd == "stage-local":
        print(json.dumps(stage_local(a.out), indent=1, sort_keys=True))
        return 0
    if a.cmd == "summarize":
        summarize()
        return 0
    fwpin.require()
    if None in {sha(p) for p in STAGED.values()}:
        raise SystemExit("a staged tool is missing (run make_local_tools.py first)")
    if not (PEER / "src" / "civ" / "runner.py").is_file():
        raise SystemExit(f"no local peer at {PEER} (fresh-width READY step 2)")
    rec = run_cell(a.arm, a.case, a.width, a.host)
    print(json.dumps({k: rec.get(k) for k in ("cell", "refused", "outcome", "credit")}, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
