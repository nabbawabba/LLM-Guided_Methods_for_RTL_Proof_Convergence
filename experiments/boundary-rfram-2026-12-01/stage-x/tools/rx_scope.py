#!/usr/bin/env python3
"""Stage X amendment "scope sources": fresh BC / M1R cells whose contract requests also carry the source of the
rest of the design in which a contract is proved. A process-local wrapper around rx_local.py, imported UNCHANGED
(sha256 pinned below, the bytes the Stage X cells use), which in turn wraps Stage I's ri_local.py unchanged.
Relative to an rx_local rc / rca cell it changes exactly:

  1. pin: PIN_XS, commit bd4bd94 on feat/rfram-if-divergence-20261202 (dfd6a61 + the opt-in `serv_bc_loop init
     --scope-sources`); detached worktree worktrees/rfram-stagex-bd4bd94; local client stage-x/client-xs at the same
     commit (the coordinator compares local and server request sources);
  2. variant: rcs = rc + " --scope-sources" on the init line, rcas = rca + " --scope-sources";
  3. cell ids rx-<bc|m1r>-<case>-<rcs|rcas>-<1|2>; same local areas and lanes as Stage X, same server area;
  4. the cell record gets a `stage_xs` block (wrapper / rx_local sha256, pin, variant and its base, init flag), and
     the `stage_x` block names the scope variant.
Unchanged from the rc / rca cells: boundary rf_ram_if, --enable-hist, --max-c-rounds 1..4 (turn cap BC N, M1R N + 2
with --residual-turn above 5), engine jobs 8, clock 1800 / learn 1300 / final cap 1800 / reserve 25, final `cut` at
8, arms BC and M1R, model claude-opus-5-5 high, load gate, credit rule, one cell per process.

  python3 -B rx_scope.py plan-check --variant rcs|rcas --max-c-rounds N
  python3 -B rx_scope.py preflight --host eda-X --variant rcas --max-c-rounds 4 [--cell rx-bc-add-rcas-1 ...]
  python3 -B rx_scope.py run --label BC|M1R --case add --host eda-X --variant rcas --max-c-rounds 4 [--draw 2]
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
PIN_XS = {"commit": "bd4bd942b1fd8ae52a4e78871f21c8967f10cb0b", "worktree": "worktrees/rfram-stagex-bd4bd94",
          "tree": "b2ede113ae8fd8cca6c39c925666275c653d379e", "base": "dfd6a617377c41ca763b7972f99e3281f4c23cff"}
CLIENT_XS = rx.STAGE / "client-xs"
VARIANTS = {"rcs": "rc", "rcas": "rca"}          # scope variant -> the rx_local variant it extends
FLAG = " --scope-sources"
PROTOCOL = "boundary-rfram-2026-12-01/stage-x/PROTOCOL.md (Amendment: scope sources)"
ORIGINAL_DRIVER, ORIGINAL_TAIL = rx.Driver, rx.tail
STATE = {"variant": None}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


def active():
    return {"commit": PIN_XS["commit"], "worktree": PIN_XS["worktree"], "tree": PIN_XS["tree"],
            "base": PIN_XS["base"], "client": CLIENT_XS}


def tail(n):
    return ORIGINAL_TAIL(n) + FLAG


def cell_id(label, case, width=ri.JOBS, draw=1, variant=None):
    variant = STATE["variant"] if variant is None else variant
    if label not in ri.LABELS or case not in ri.DRIVER or width != ri.JOBS or draw not in (1, 2) \
            or variant not in VARIANTS:
        raise SystemExit("a scope-sources cell is rx-<bc|m1r>-<case>-<rcs|rcas>-<1|2> (-2 only for a technical repeat)")
    return f"rx-{label.lower()}-{case}-{variant}-{draw}"


def all_cells():
    return [cell_id(label, case) for case in ri.DRIVER for label in ri.LABELS]


class Driver(ORIGINAL_DRIVER):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        sx = self.record["stage_x"]
        sx["variant"] = STATE["variant"]
        sx["divergence_flags"] = (sx["divergence_flags"] + FLAG).strip()
        sx["settings"] += "; scope sources: pin bd4bd94, init + --scope-sources"
        self.record["stage_xs"] = {
            "protocol": PROTOCOL, "wrapper_sha256": sha(__file__), "rx_local_sha256": sha(rx.__file__),
            "pin": dict(PIN_XS), "variant": STATE["variant"], "base_variant": VARIANTS[STATE["variant"]],
            "init_flag": FLAG.strip(), "max_c_rounds": rx.SETTINGS["max_c_rounds"]}


def bind(n, variant):
    if variant not in VARIANTS:
        raise SystemExit(f"--variant is one of {sorted(VARIANTS)}")
    STATE["variant"] = variant
    rx.active, rx.tail = active, tail
    rx.cell_id, rx.all_cells, rx.Driver = cell_id, all_cells, Driver
    rx.bind_stage_x(n, VARIANTS[variant])          # checks 1 <= n <= 4 and binds the base variant's flags


def plan_check():
    """rx_local's plan-check on this binding, plus: the init line ends with the base variant's tail and
    --scope-sources exactly once; rx_local unchanged; ids are the scope variant's."""
    out = rx.plan_check()
    n = rx.SETTINGS["max_c_rounds"]
    own = {}
    for cell, r in out["cells"].items():
        own[cell] = {"init_ends_with_base_tail_plus_scope_sources": r["init"].endswith(ORIGINAL_TAIL(n) + FLAG)
                     and r["init"].count("--scope-sources") == 1,
                     "cell_paths_are_this_cell": r["server_cell"].endswith(f"/cells/{cell}") and r["cell"] == cell}
        r["checks"].update(own[cell])
        out["problems"] += [f"{cell}: {k}" for k, ok in own[cell].items() if not ok]
    xs = {"rx_local_unchanged": sha(rx.__file__) == RX_LOCAL_SHA,
          "ids": sorted(out["cells"]) == sorted(all_cells()) and len(out["cells"]) == 2 * len(ri.DRIVER)}
    out["stage_xs"] = dict(xs, pin=dict(PIN_XS), variant=STATE["variant"], base_variant=VARIANTS[STATE["variant"]])
    out["problems"] += [f"stage_xs: {k}" for k, ok in xs.items() if not ok]
    out["ok"] = not out["problems"] and out["peer_present"] and not out["missing_tools"] and all(
        v is not False for v in out["stage_x"].values())
    return out


def preflight(host, cells):
    """rx_local.preflight, line for line, except the id parse and that each cell is rendered with its own id
    (draw included), so the checked server cell, loop, job and run paths are that cell's."""
    rx.require_pin()
    ri.bind()
    ri.fwl.fwpin.require()
    rows = {}
    for cell in cells:
        _, label, case, variant, draw = cell.split("-")
        if variant != STATE["variant"] or draw not in ("1", "2"):
            raise SystemExit(f"{cell} is not a cell of --variant {STATE['variant']}")
        label = {"bc": "BC", "m1r": "M1R"}[label]
        original = ri.fwl.cell_id
        ri.fwl.cell_id = lambda l, c, w, d=1: cell_id(l, c, w, int(draw))
        try:
            a, lc = ri.fresh_launcher(label, case)
        finally:
            ri.fwl.cell_id = original
        a.host = host
        driver = ri.fwl.Driver(a, lc, label, ri.JOBS, ri.DRIVER[case])
        problems, report = driver.checks(lc.Server(host, a.workspace, a.repository))
        cmds = report["commands"]
        own = {"cell_is_this_cell": a.cell == cell,
               "server_cell_is_this_cell": str(cmds.get("server_cell", "")).endswith(f"/cells/{cell}"),
               "init_names_this_cell_and_scope_sources": f"/cells/{cell}/loop " in cmds["init"]
               and cmds["init"].endswith(ORIGINAL_TAIL(rx.SETTINGS["max_c_rounds"]) + FLAG),
               "start_names_this_cell": f"/cells/{cell}/job " in cmds["start"],
               "local_cell_absent": not (rx.STAGE / "cells" / cell).exists()}
        problems = list(problems) + [f"scope-sources preflight: {k}" for k, ok in own.items() if not ok]
        rows[cell] = {"problems": problems, "start": cmds["start"], "init": cmds["init"],
                      "unattended_argv": cmds["unattended_argv"], "claude": report.get("claude"),
                      "server": {k: (report.get("server") or {}).get(k) for k in
                                 ("head", "porcelain", "loadavg", "cpus", "live_jasper_processes", "cell_exists")},
                      "final_tool": a.tool, "final_tool_sha256": rx.sha(ri.FINAL_TOOL), "own_checks": own}
        sys.modules.pop("launch_cell", None)
    return {"host": host, "cells": rows, "ok": all(not r["problems"] for r in rows.values())}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--max-c-rounds", type=int, required=True, help=f"loop contract-round limit, 1..{rx.MAX_C_ROUNDS}")
        sp.add_argument("--variant", required=True, choices=sorted(VARIANTS),
                        help="rcs: rc + --scope-sources; rcas: rca + --scope-sources")
    common(sub.add_parser("plan-check"))
    f = sub.add_parser("preflight")
    f.add_argument("--host", required=True)
    f.add_argument("--cell", action="append")
    common(f)
    r = sub.add_parser("run")
    r.add_argument("--label", required=True, choices=ri.LABELS)
    r.add_argument("--case", required=True, choices=sorted(ri.DRIVER))
    r.add_argument("--host", required=True)
    r.add_argument("--draw", type=int, default=1, choices=(1, 2), help="2 only for a technical repeat")
    common(r)
    a = p.parse_args(argv)
    bind(a.max_c_rounds, a.variant)
    if a.cmd == "run":
        if sha(rx.__file__) != RX_LOCAL_SHA:
            raise SystemExit("rx_local.py differs from the bytes this wrapper was checked against")
        out = rx.run(a.label, a.case, a.host, a.draw)
    elif a.cmd == "plan-check":
        out = plan_check()
    else:
        cells = a.cell or ri.ALL_CELLS
        known = set(ri.ALL_CELLS) | {c[:-1] + "2" for c in ri.ALL_CELLS}
        if set(cells) - known:
            raise SystemExit(f"unknown cells for this variant: {sorted(set(cells) - known)}")
        out = preflight(a.host, cells)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    if a.cmd in ("plan-check", "preflight"):
        return 0 if out["ok"] else 1
    return 3 if out.get("refused") else 0


if __name__ == "__main__":
    raise SystemExit(main())
