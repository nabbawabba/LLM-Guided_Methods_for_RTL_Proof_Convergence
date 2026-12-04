#!/usr/bin/env python3
"""Stage X2: long convergence diagnostic cells (BC, rc / rca, up to 10 contract rounds, 3,600 s case clock). A
process-local wrapper around rx_local.py, imported UNCHANGED (sha256 pinned below, the bytes the Stage X cells use),
which in turn wraps Stage I's ri_local.py unchanged. Relative to an rx_local rc / rca cell it changes exactly:

  1. pin: PIN_X2, commit dfd6a61 on feat/rfram-if-divergence-20261202 (fa7ffe0 + the BC round ceiling raised from 4
     to 10, M1 kept at 4, and the coordinator's turn names and request reads accepting two-digit rounds); detached
     worktree worktrees/rfram-stagex-dfd6a61; local client stage-x/client-x2 at the same commit;
  2. --max-c-rounds N with 1 <= N <= 10 (rx_local allows 4); the BC turn cap is N, as in rx_local;
  3. case clock: total 3600 s, learning cut-off 3100 s, final cap 3600 (the final gets everything that remains, as
     in Stage I/X), reserve 25 s; the final's floor when learning runs to its cut-off stays 500 - 25 s, as in the
     1,800 s cells. All are Namespace values ri_local / fresh_local already read (a.total, a.learn, a.final_max,
     a.reserve); the launcher accepts budgets up to 86,400 s and the staged final tool limits up to 86,400 s;
  4. BC only (an M1 loop keeps the 4-round ceiling);
  5. cell ids rx-bc-<case>-<rc|rca>-n<N>-<1|2>; same local areas and lanes as Stage X (so an X2 cell never shares a
     host with another Stage X cell), same server area;
  6. the cell record gets a `stage_x2` block (diagnostic marker, wrapper sha256, clock, pin).
Times in these cells are a diagnostic: they are not comparable with any 1,800 s cell and give no arm credit.

  python3 -B rx_long.py plan-check --variant rca --max-c-rounds 10
  python3 -B rx_long.py preflight --host eda-X --variant rca --max-c-rounds 10 [--cell rx-bc-add-rca-n10-1 ...]
  python3 -B rx_long.py run --case add --host eda-X --variant rca --max-c-rounds 10 [--draw 2]
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOLS))
import rx_local as rx  # noqa: E402

ri = rx.ri
RX_LOCAL_SHA = "bc9a54832cbb3e004af6f29565582eb8b3498ea31afe8d6c74be53e5c138a2d0"   # rx_local.py as used by the Stage X cells
PIN_X2 = {"commit": "dfd6a617377c41ca763b7972f99e3281f4c23cff", "worktree": "worktrees/rfram-stagex-dfd6a61",
          "tree": "a969bea70873e86210a35b1688dada95478649bc", "base": rx.PIN_RC["commit"]}
CLIENT_X2 = rx.STAGE / "client-x2"
VARIANTS = ("rc", "rca")
MAX_C_ROUNDS = 10
CLOCK = {"total": 3600.0, "learn": 3100.0, "final_cap": 3600, "reserve": 25.0}
PROTOCOL = "boundary-rfram-2026-12-01/stage-x/PROTOCOL.md (Amendment: X2)"
NOTE = "diagnostic: times are not comparable with any 1,800 s cell and give no arm credit"
ORIGINAL_DRIVER = rx.Driver


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


def active():
    return {"commit": PIN_X2["commit"], "worktree": PIN_X2["worktree"], "tree": PIN_X2["tree"],
            "base": PIN_X2["base"], "client": CLIENT_X2}


def cell_id(label, case, width=ri.JOBS, draw=1, variant=None):
    variant = rx.SETTINGS["variant"] if variant is None else variant
    n = rx.SETTINGS["max_c_rounds"]
    if label != "BC" or case not in ri.DRIVER or width != ri.JOBS or draw not in (1, 2) or variant not in VARIANTS:
        raise SystemExit("an X2 cell is rx-bc-<case>-<rc|rca>-n<N>-<1|2> (-2 only for a technical repeat)")
    return f"rx-bc-{case}-{variant}-n{n}-{draw}"


def all_cells():
    return [cell_id("BC", case) for case in ri.DRIVER]


class Driver(ORIGINAL_DRIVER):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        self.record["stage_x"]["settings"] += "; X2: pin, round ceiling 10, clock 3600 / 3100 / 3600 / 25, BC only"
        self.record["stage_x2"] = {
            "protocol": PROTOCOL, "kind": "long_convergence_diagnostic", "note": NOTE,
            "wrapper_sha256": sha(__file__), "rx_local_sha256": sha(rx.__file__), "pin": dict(PIN_X2),
            "clock": dict(CLOCK), "max_c_rounds": rx.SETTINGS["max_c_rounds"], "variant": rx.SETTINGS["variant"]}


def bind(n, variant):
    if not 1 <= n <= MAX_C_ROUNDS:
        raise SystemExit(f"--max-c-rounds must be 1..{MAX_C_ROUNDS}")
    if variant not in VARIANTS:
        raise SystemExit(f"--variant is one of {list(VARIANTS)} in X2")
    rx.active, rx.MAX_C_ROUNDS = active, MAX_C_ROUNDS
    rx.cell_id, rx.all_cells, rx.Driver = cell_id, all_cells, Driver
    ri.LABELS = ("BC",)
    ri.TOTAL, ri.LEARN, ri.FINAL_CAP, ri.RESERVE = CLOCK["total"], CLOCK["learn"], CLOCK["final_cap"], CLOCK["reserve"]
    rx.bind_stage_x(n, variant)


def plan_check():
    """rx_local's plan-check on the X2 binding; its fixed 1,800 s settings check is replaced by the X2 clock."""
    out = rx.plan_check()
    out["problems"] = [p for p in out["problems"] if p != "stage_x: settings"]
    x2 = {"settings": (ri.JOBS, ri.TOTAL, ri.LEARN, ri.FINAL_CAP, ri.RESERVE, ri.BOUNDARY, ri.SETTINGS["final"])
          == (8, CLOCK["total"], CLOCK["learn"], CLOCK["final_cap"], CLOCK["reserve"], rx.BOUNDARY, "cut"),
          "rx_local_unchanged": sha(rx.__file__) == RX_LOCAL_SHA,
          "bc_only": all(c.startswith("rx-bc-") for c in out["cells"]) and len(out["cells"]) == len(ri.DRIVER),
          "ids": sorted(out["cells"]) == sorted(all_cells())}
    out["stage_x"]["settings"] = x2["settings"]
    out["stage_x2"] = dict(x2, clock=dict(CLOCK), pin=dict(PIN_X2), note=NOTE)
    out["problems"] += [f"stage_x2: {k}" for k, ok in x2.items() if not ok]
    out["ok"] = not out["problems"] and out["peer_present"] and not out["missing_tools"] and all(
        v is not False for v in out["stage_x"].values())
    return out


def preflight(host, cells):
    """rx_local.preflight, line for line, except the X2 cell id parse."""
    rx.require_pin()
    ri.bind()
    ri.fwl.fwpin.require()
    rows = {}
    for cell in cells:
        _, label, case, variant, n, draw = cell.split("-")
        if variant != rx.SETTINGS["variant"] or n != f"n{rx.SETTINGS['max_c_rounds']}" or label != "bc":
            raise SystemExit(f"{cell} is not a BC cell of --variant {rx.SETTINGS['variant']} "
                             f"--max-c-rounds {rx.SETTINGS['max_c_rounds']}")
        a, lc = ri.fresh_launcher("BC", case)
        a.host = host
        driver = ri.fwl.Driver(a, lc, "BC", ri.JOBS, ri.DRIVER[case])
        problems, report = driver.checks(lc.Server(host, a.workspace, a.repository))
        rows[cell] = {"problems": problems, "start": report["commands"]["start"], "init": report["commands"]["init"],
                      "unattended_argv": report["commands"]["unattended_argv"], "claude": report.get("claude"),
                      "server": {k: (report.get("server") or {}).get(k) for k in
                                 ("head", "porcelain", "loadavg", "cpus", "live_jasper_processes", "cell_exists")},
                      "final_tool": a.tool, "final_tool_sha256": rx.sha(ri.FINAL_TOOL), "clock": dict(CLOCK)}
        sys.modules.pop("launch_cell", None)
    return {"host": host, "cells": rows, "ok": all(not r["problems"] for r in rows.values())}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--max-c-rounds", type=int, required=True, help=f"loop contract-round limit, 1..{MAX_C_ROUNDS}")
        sp.add_argument("--variant", required=True, choices=VARIANTS)
    common(sub.add_parser("plan-check"))
    f = sub.add_parser("preflight")
    f.add_argument("--host", required=True)
    f.add_argument("--cell", action="append")
    common(f)
    r = sub.add_parser("run")
    r.add_argument("--case", required=True, choices=sorted(ri.DRIVER))
    r.add_argument("--host", required=True)
    r.add_argument("--draw", type=int, default=1, choices=(1, 2), help="2 only for a technical repeat")
    common(r)
    a = p.parse_args(argv)
    bind(a.max_c_rounds, a.variant)
    if a.cmd == "run":
        out = rx.run("BC", a.case, a.host, a.draw)
    elif a.cmd == "plan-check":
        out = plan_check()
    else:
        cells = a.cell or ri.ALL_CELLS
        if set(cells) - set(ri.ALL_CELLS):
            raise SystemExit(f"unknown cells for this setting: {sorted(set(cells) - set(ri.ALL_CELLS))}")
        out = preflight(a.host, cells)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    if a.cmd in ("plan-check", "preflight"):
        return 0 if out["ok"] else 1
    return 3 if out.get("refused") else 0


if __name__ == "__main__":
    raise SystemExit(main())
