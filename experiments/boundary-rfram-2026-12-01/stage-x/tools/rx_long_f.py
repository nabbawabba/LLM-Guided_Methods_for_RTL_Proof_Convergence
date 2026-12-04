#!/usr/bin/env python3
"""Stage X2 with feedback inputs ("X2f"): long convergence diagnostic cells (BC only, up to 10 contract rounds,
3,600 s case clock) of variant rcasf. A process-local wrapper that imports rx_long.py and rx_scope_f.py UNCHANGED
(sha256 pinned below; they wrap rx_scope.py / rx_local.py / ri_local.py unchanged). Relative to an rx_scope_f rcasf
cell it changes exactly what rx_long changes relative to an rx_local rca cell:

  1. --max-c-rounds N with 1 <= N <= 10 (rx_scope_f allows 4); the BC turn cap is N. The pin stays rx_scope_f's
     aab12d1 (worktree worktrees/rfram-stagex-aab12d1, local client stage-x/client-xf): it descends from dfd6a61
     (bd4bd94 = dfd6a61 + scope sources), so it carries X2's BC ceiling of 10;
  2. case clock: total 3600 s, learning cut-off 3100 s, final cap 3600, reserve 25 s (rx_long.CLOCK);
  3. BC only;
  4. cell ids rx-bc-<case>-rcasf-n<N>-<1|2>; same local areas and lanes as Stage X, same server area;
  5. the cell record carries rx_local's `stage_x`, rx_scope's `stage_xs`, rx_scope_f's `stage_xf` (plus
     `feedback: true`), rx_long's `stage_x2` (clock, round ceiling; its pin set to aab12d1), and a `stage_x2f` block
     (this wrapper's sha256 and the two wrapped files').
Everything else is the rcasf cell's: init flags rca + --scope-sources --divergence-feedback-inputs, --enable-hist,
engine jobs 8, final `cut` at 8, model claude-opus-5-5 high, load gate, credit rule, one cell per process.
Times in these cells are a diagnostic (as X2): not comparable with any 1,800 s cell, no arm credit.

With --variant rca the wrapper delegates to rx_long unchanged (same pin dfd6a61, same ids rx-bc-<case>-rca-n<N>-<d>).

  python3 -B rx_long_f.py plan-check --variant rcasf --max-c-rounds 10
  python3 -B rx_long_f.py preflight --host eda-X --variant rcasf --max-c-rounds 10 [--cell rx-bc-add-rcasf-n10-1 ...]
  python3 -B rx_long_f.py run --case add --host eda-X --variant rcasf --max-c-rounds 10 [--draw 2]
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOLS))
import rx_long as rl  # noqa: E402   (imports rx_local first, so rl.Driver's base is rx_local's own Driver)
import rx_scope_f as xf  # noqa: E402

rs, rx = xf.rs, rl.rx
ri = rx.ri
RX_LONG_SHA = "c2a61a0c066ff429966ec94df2801068703dfb1f3a1228d4335ef56f59724810"     # rx_long.py as the X2 cells use it
RX_SCOPE_F_SHA = "f83ac078962a4f2a8dfbbe6ad95267958a041cb4bcb215e18905e4d9307c6b41"  # rx_scope_f.py as the rcasf cells use it
VARIANTS = ("rca", "rcasf")
CLOCK, MAX_C_ROUNDS = dict(rl.CLOCK), rl.MAX_C_ROUNDS
PROTOCOL = "boundary-rfram-2026-12-01/stage-x/PROTOCOL.md (Amendment: long run with feedback inputs)"
STATE = {"variant": None}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


def unchanged():
    return {"rx_long_unchanged": sha(rl.__file__) == RX_LONG_SHA,
            "rx_scope_f_unchanged": sha(xf.__file__) == RX_SCOPE_F_SHA,
            "rx_scope_unchanged": sha(rs.__file__) == xf.RX_SCOPE_SHA,
            "rx_local_unchanged": sha(rx.__file__) == rl.RX_LOCAL_SHA}


def cell_id(label, case, width=ri.JOBS, draw=1, variant=None):
    variant = STATE["variant"] if variant is None else variant
    n = rx.SETTINGS["max_c_rounds"]
    if label != "BC" or case not in ri.DRIVER or width != ri.JOBS or draw not in (1, 2) or variant != "rcasf":
        raise SystemExit("an X2f cell is rx-bc-<case>-rcasf-n<N>-<1|2> (-2 only for a technical repeat)")
    return f"rx-bc-{case}-{variant}-n{n}-{draw}"


def all_cells():
    return [cell_id("BC", case) for case in ri.DRIVER]


class Driver(rl.Driver, xf.Driver):
    """MRO: rx_long.Driver -> rx_scope_f.Driver -> rx_scope.Driver -> rx_local.Driver -> ri_local.Driver."""
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        self.record["stage_x2"]["pin"] = dict(xf.PIN_XF)
        self.record["stage_x2"]["variant"] = STATE["variant"]
        self.record["stage_x2"]["protocol"] = PROTOCOL
        self.record["stage_xf"]["feedback"] = True
        self.record["stage_x2f"] = {
            "protocol": PROTOCOL, "wrapper_sha256": sha(__file__), "rx_long_sha256": sha(rl.__file__),
            "rx_scope_f_sha256": sha(xf.__file__), "variant": STATE["variant"], "pin": dict(xf.PIN_XF),
            "clock": dict(CLOCK), "max_c_rounds": rx.SETTINGS["max_c_rounds"], "feedback": True}


def bind_rcasf(n):
    """rx_scope_f's own rebinding of rx_scope (run by calling rx_scope_f.main with rx_scope.main stubbed), then
    rx_long's X2 settings, then rx_scope.bind (which calls rx_local.bind_stage_x(n, 'rca'))."""
    if not 1 <= n <= MAX_C_ROUNDS:
        raise SystemExit(f"--max-c-rounds must be 1..{MAX_C_ROUNDS}")
    inner = rs.main
    rs.main = lambda argv=None: 0
    try:
        xf.main([])                       # sha check of rx_scope + its process-local rebinding, nothing else
    finally:
        rs.main = inner
    STATE["variant"] = "rcasf"
    rl.PIN_X2 = dict(xf.PIN_XF)           # rx_long.Driver / plan_check report this pin
    rl.cell_id, rl.all_cells = cell_id, all_cells
    rs.cell_id, rs.all_cells, rs.Driver = cell_id, all_cells, Driver
    rx.MAX_C_ROUNDS = MAX_C_ROUNDS
    ri.LABELS = ("BC",)
    ri.TOTAL, ri.LEARN, ri.FINAL_CAP, ri.RESERVE = CLOCK["total"], CLOCK["learn"], CLOCK["final_cap"], CLOCK["reserve"]
    rs.bind(n, "rcasf")


def bind(n, variant):
    if variant not in VARIANTS:
        raise SystemExit(f"--variant is one of {list(VARIANTS)}")
    if variant == "rca":
        STATE["variant"] = "rca"
        rl.bind(n, "rca")
    else:
        bind_rcasf(n)


def plan_check():
    """rcasf: rx_scope_f's plan-check (rx_scope's, rx_local's, ri_local's) on the X2f binding, with the two checks
    tied to the 1,800 s / BC+M1R setting replaced as in rx_long: stage_x settings -> X2 clock, stage_xs ids (12
    cells) -> BC-only ids. rca: rx_long's plan-check."""
    if STATE["variant"] == "rca":
        out = rl.plan_check()
        out["stage_x2f"] = dict(unchanged(), variant="rca")
        out["problems"] += [f"stage_x2f: {k}" for k, ok in unchanged().items() if not ok]
        out["ok"] = out["ok"] and not out["problems"]
        return out
    out = xf.plan_check()
    out["problems"] = [p for p in out["problems"] if p not in ("stage_x: settings", "stage_xs: ids")]
    x2 = {"settings": (ri.JOBS, ri.TOTAL, ri.LEARN, ri.FINAL_CAP, ri.RESERVE, ri.BOUNDARY, ri.SETTINGS["final"])
          == (8, CLOCK["total"], CLOCK["learn"], CLOCK["final_cap"], CLOCK["reserve"], rx.BOUNDARY, "cut"),
          "bc_only": all(c.startswith("rx-bc-") for c in out["cells"]) and len(out["cells"]) == len(ri.DRIVER),
          "ids": sorted(out["cells"]) == sorted(all_cells()),
          "pin_is_aab12d1": ri.PIN["commit"] == xf.PIN_XF["commit"] and ri.CLIENT == xf.CLIENT_XF,
          "feedback_flag_once": all(r["init"].count("--divergence-feedback-inputs") == 1
                                    and r["init"].count("--scope-sources") == 1
                                    and f" --max-c-rounds {rx.SETTINGS['max_c_rounds']} " in r["init"]
                                    for r in out["cells"].values()),
          "turn_cap_n": all(r["max_turns"] == rx.SETTINGS["max_c_rounds"] for r in out["cells"].values()),
          **unchanged()}
    out["stage_x"]["settings"] = x2["settings"]
    out["stage_xs"]["ids"] = x2["ids"]
    out["stage_x2f"] = dict(x2, clock=dict(CLOCK), pin=dict(xf.PIN_XF), variant="rcasf", note=rl.NOTE)
    out["problems"] += [f"stage_x2f: {k}" for k, ok in x2.items() if not ok]
    out["ok"] = not out["problems"] and out["peer_present"] and not out["missing_tools"] and all(
        v is not False for v in out["stage_x"].values())
    return out


def preflight(host, cells):
    """rcasf: rx_scope.preflight, line for line, except the X2f id parse (rx-bc-<case>-rcasf-n<N>-<d>) and two own
    checks (clock, feedback flag). rca: rx_long.preflight."""
    if STATE["variant"] == "rca":
        return rl.preflight(host, cells)
    rx.require_pin()
    ri.bind()
    ri.fwl.fwpin.require()
    n = rx.SETTINGS["max_c_rounds"]
    rows = {}
    for cell in cells:
        parts = cell.split("-")
        if len(parts) != 6 or parts[:2] != ["rx", "bc"] or parts[3] != "rcasf" or parts[4] != f"n{n}" \
                or parts[5] not in ("1", "2"):
            raise SystemExit(f"{cell} is not a BC cell of --variant rcasf --max-c-rounds {n}")
        case, draw = parts[2], int(parts[5])
        original = ri.fwl.cell_id
        ri.fwl.cell_id = lambda l, c, w, d=1: cell_id(l, c, w, draw)
        try:
            a, lc = ri.fresh_launcher("BC", case)
        finally:
            ri.fwl.cell_id = original
        a.host = host
        driver = ri.fwl.Driver(a, lc, "BC", ri.JOBS, ri.DRIVER[case])
        problems, report = driver.checks(lc.Server(host, a.workspace, a.repository))
        cmds = report["commands"]
        own = {"cell_is_this_cell": a.cell == cell,
               "server_cell_is_this_cell": str(cmds.get("server_cell", "")).endswith(f"/cells/{cell}"),
               "init_names_this_cell_and_scope_sources_feedback": f"/cells/{cell}/loop " in cmds["init"]
               and cmds["init"].endswith(rs.ORIGINAL_TAIL(n) + rs.FLAG)
               and cmds["init"].count("--divergence-feedback-inputs") == 1,
               "start_names_this_cell": f"/cells/{cell}/job " in cmds["start"],
               "local_cell_absent": not (rx.STAGE / "cells" / cell).exists(),
               "clock_x2": (a.total, a.learn, a.final_max, a.reserve)
               == (CLOCK["total"], CLOCK["learn"], CLOCK["final_cap"], CLOCK["reserve"]),
               "record_blocks": all(k in driver.record for k in ("stage_x", "stage_xs", "stage_xf", "stage_x2",
                                                                  "stage_x2f"))
               and driver.record["stage_x2"]["pin"]["commit"] == xf.PIN_XF["commit"]
               and driver.record["stage_xf"].get("feedback") is True,
               **unchanged()}
        problems = list(problems) + [f"x2f preflight: {k}" for k, ok in own.items() if not ok]
        rows[cell] = {"problems": problems, "start": cmds["start"], "init": cmds["init"],
                      "unattended_argv": cmds["unattended_argv"], "claude": report.get("claude"),
                      "server": {k: (report.get("server") or {}).get(k) for k in
                                 ("head", "porcelain", "loadavg", "cpus", "live_jasper_processes", "cell_exists")},
                      "final_tool": a.tool, "final_tool_sha256": rx.sha(ri.FINAL_TOOL), "clock": dict(CLOCK),
                      "own_checks": own}
        sys.modules.pop("launch_cell", None)
    return {"host": host, "cells": rows, "ok": all(not r["problems"] for r in rows.values())}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--max-c-rounds", type=int, required=True, help=f"loop contract-round limit, 1..{MAX_C_ROUNDS}")
        sp.add_argument("--variant", required=True, choices=VARIANTS,
                        help="rcasf: X2 setting with scope sources and feedback inputs; rca: rx_long unchanged")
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
    bad = [k for k, ok in unchanged().items() if not ok]
    if bad:
        raise SystemExit(f"wrapped files differ from the bytes this wrapper was checked against: {bad}")
    bind(a.max_c_rounds, a.variant)
    if a.cmd == "run":
        out = rx.run("BC", a.case, a.host, a.draw)
    elif a.cmd == "plan-check":
        out = plan_check()
    else:
        cells = a.cell or ri.ALL_CELLS
        known = set(ri.ALL_CELLS) | {c[:-1] + "2" for c in ri.ALL_CELLS}
        if set(cells) - known:
            raise SystemExit(f"unknown cells for this setting: {sorted(set(cells) - known)}")
        out = preflight(a.host, cells)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    if a.cmd in ("plan-check", "preflight"):
        return 0 if out["ok"] else 1
    return 3 if out.get("refused") else 0


if __name__ == "__main__":
    raise SystemExit(main())
