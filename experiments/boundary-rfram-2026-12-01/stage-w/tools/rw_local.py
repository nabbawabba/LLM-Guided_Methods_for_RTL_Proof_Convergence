#!/usr/bin/env python3
"""Stage W: fresh M1R cells on the whole-`rf_ram` boundary with the opt-in helper-batch cap N = 4. A process-local
wrapper around the Stage I launcher stage-i/tools/ri_local.py (imported UNCHANGED, sha256 eac5f665..., the bytes
Stages O and U wrap), in the Stage O pattern. It changes only:

  1. pin: rwpin.json beside this file (feat/rfram-hbatches-20261202 at 62f5e4b = 3bccd14 + the opt-in batch cap;
     pinned detached worktree worktrees/rfram-stagew-62f5e4b); local client stage-w/client at the same commit;
  2. the batch rule: the M1 init line gains ` --h-batch-cap 4` (after the stock ` --residual-depth 3 ...
     --enable-prev`); the coordinator's turn ceiling for M1 becomes 6 (= 2 C turns + 4 H turns; fwl ARMS M1R
     turns 4 -> 6) and its argv gains `--residual-turn` (the existing opt-in that lifts the coordinator's global M1
     ceiling from 5 to 6; per-kind caps come from the loop: contract 2, helper 4);
  3. ids rw-m1r-<case>-<d>, d = 1, 2 (fresh draws) and 3 (one technical repeat, only after an attempted d = 1 or 2);
     registered cases add, xori, sw, bge; srai and jalr only with --unregistered;
  4. local areas stage-w/{cells,lanes,runs,reports}; server area artifacts/boundary-rfram-20261201/stage-w/{cells,
     finals,tools}, whose tools/ holds byte-identical read-only copies of the six Stage I staged tools;
  5. the cell record gets a `stage_w` block (protocol, wrapper / ri_local sha256, pin, areas, draw, cap, turns).
Everything else is ri_local's (by reference): boundary rf_ram, --enable-prev, driving property per case, start
--engine-jobs 8, final --final cut at 8, clock 1800 / learn 1300 / final cap 1800 / reserve 25, candidates per batch,
gate, proof limits and widths, model claude-opus-5-5 high, 300 s model turns, load gate, lanes, credit rule. BC is
not run by Stage W.

  python3 -B rw_local.py plan-check
  python3 -B rw_local.py preflight --host eda-X --cell rw-m1r-add-2 [--cell ...]   (one draw per call; mixed
      draws, including the no---cell default of all draw-1 and draw-2 ids, are refused)
  python3 -B rw_local.py run --case add|xori|sw|bge --host eda-X --draw 1|2|3 [--unregistered]
  python3 -B rw_local.py summarize
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent                                                # boundary-rfram-2026-12-01/stage-w
RI_TOOLS = STAGE.parent / "stage-i" / "tools"
sys.dont_write_bytecode = True
sys.path.insert(0, str(RI_TOOLS))
import ri_local as ri  # noqa: E402

fwl = ri.fwl
AREA = "artifacts/boundary-rfram-20261201/stage-w"
RI_LOCAL_SHA = "eac5f665177005f443b63885c1887b85dc2de2cbea2e208fb77cf9a331d4ba91"
PIN = json.loads((TOOLS / "rwpin.json").read_text())
PIN_COMMIT = "62f5e4b62c1d0b0d2ad578b0b129497e16512457"
CLIENT = STAGE / "client"
STAGE_I_TOOLS = {
    "fw_attrib.py": "0fdf2a9b660d9557a6880259a73739f3e3c355f7906f3374a986964a5f3bc53f",
    "fwwidth.py": "67ee17bc8b6bec2b3c4033ade0ca224d3f296af1ffaadcaf15e09e700c8087d0",
    "lfi_attrib.py": "098044464487192d3e0d669741b0af39f7f172e92c6f2c4ab94d819ae3c0f73f",
    "lfs_i.py": "752460b140d5edf0efe391402ed8b872afccee71cc12a6b6fc432edd737ab0f8",
    "lfs_w8.py": "a316fcae1154173d1ebcfa86e43716eb382deb18fdfc025f8befbb8c9f1bfe25",
    "sessiontime.py": "44175753a82f670c9ce765abef5cda9f03aa1dd783110dc3b0d69d29f0357cb7"}
CAP = 4
M1_TURNS = 2 + CAP                                                   # 2 C turns (loop policy) + CAP H turns
REGISTERED = ("add", "xori", "sw", "bge")
UNREGISTERED = ("srai", "jalr")
DRAWS = (1, 2, 3)                                                    # 3 = the one technical repeat id
LABEL = "M1R"
PATCH = {"on": True}                                                 # off only inside plan-check's stock render
DRAW = {"draw": 1}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


def cell_id(label, case, width=ri.JOBS, draw=1):
    if label not in ri.LABELS or case not in ri.DRIVER or width != ri.JOBS or draw not in DRAWS:
        raise SystemExit("cell is rw-<bc|m1r>-<case>-<1|2|3> (3 only for the technical repeat)")
    return f"rw-{label.lower()}-{case}-{draw}"


STOCK_PATCH = ri.patch_launcher


def patch_launcher(lc, spec, driver):
    """ri_local's patch (fwl checks, residual 3, driving property, rf_ram, --engine-jobs 8, --enable-prev), then the
    Stage W batch cap on the M1 init line and the coordinator's `--residual-turn` (M1 only)."""
    lc = STOCK_PATCH(lc, spec, driver)
    if not PATCH["on"] or spec["arm"] != "M1":
        return lc
    stock = lc.plan

    def plan(args, claude):
        out = stock(args, claude)
        if not out["init"].endswith(" --enable-m1 --residual-depth 3 --enable-prev") or "--h-batch-cap" in out["init"]:
            raise lc.Refused("unexpected M1 init line for the Stage W batch cap")
        argv = out["unattended_argv"]
        i = argv.index("--max-turns")
        if argv[i + 1] != str(M1_TURNS) or "--residual-turn" in argv or argv[-2:] != ["--arm", "M1"]:
            raise lc.Refused(f"unexpected coordinator argv for the Stage W batch cap: {argv[i:i + 2]} {argv[-2:]}")
        out["init"] += f" --h-batch-cap {CAP}"
        out["unattended_argv"] = argv + ["--residual-turn"]
        return out
    lc.plan = plan
    return lc


class Driver(ri.Driver):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        self.record["stage_w"] = {
            "protocol": "boundary-rfram-2026-12-01/stage-w/PROTOCOL.md", "wrapper_sha256": sha(__file__),
            "ri_local_sha256": sha(ri.__file__), "pin": dict(PIN), "server_area": AREA, "local_stage": str(STAGE),
            "draw": DRAW["draw"], "h_batch_cap": CAP, "max_turns": M1_TURNS, "residual_turn": True,
            "settings": "Stage I/O (ri_local) unchanged except the pin, the opt-in batch cap 4 and the M1 turn "
                        "ceiling 6 (2 C + 4 H); only ids and areas differ otherwise"}


def summarize():
    rows = []
    for path in sorted((STAGE / "cells").glob("rw-*/fresh.json")):
        rec = json.loads(path.read_text())
        fin = rec.get("final") or {}
        rows.append({"cell": rec["cell"], "host": rec.get("host"), "outcome": rec.get("outcome"),
                     "learning_end": (rec.get("learning") or {}).get("end_offset"),
                     "learning_outcome": (rec.get("learning") or {}).get("unattended_outcome"),
                     "final_dispatch": fin.get("dispatch_offset"), "final_L": fin.get("prove_limit_seconds"),
                     "final_return": fin.get("end_offset"), "credit": rec.get("credit")})
    return rows


ALL_CELLS = [cell_id(LABEL, case, ri.JOBS, d) for case in REGISTERED for d in (1, 2)]


def bind_stage_w():
    ri.PIN, ri.CLIENT = dict(PIN), CLIENT
    ri.STAGE, ri.AREA = STAGE, AREA
    ri.cell_id, ri.Driver, ri.patch_launcher = cell_id, Driver, patch_launcher
    ri.ALL_CELLS = ALL_CELLS
    ri.summarize = summarize
    fwl.ARMS = dict(fwl.ARMS, M1R=dict(fwl.ARMS["M1R"], turns=M1_TURNS))


def plan_check():
    """(1) ri_local's own plan-check with the batch-cap patch OFF and the M1 turn cap at its stock 4: every cell
    must equal the Stage I reference modulo the Stage W pin and areas; (2) with the patch ON, each M1R cell must
    differ from (1)'s render in exactly: init + ' --h-batch-cap 4', --max-turns 4 -> 6, + '--residual-turn'."""
    PATCH["on"] = False
    arms = fwl.ARMS
    fwl.ARMS = dict(arms, M1R=dict(arms["M1R"], turns=4))
    try:
        out = ri.plan_check()
        stock = {c: v for c, v in out["cells"].items()}
    finally:
        PATCH["on"], fwl.ARMS = True, arms
    ri.bind()
    diffs, rendered = {}, {}
    for case in ri.DRIVER:
        new = ri.render(LABEL, case)
        old = stock[cell_id(LABEL, case)]
        want_argv = list(old["unattended_argv"])
        i = want_argv.index("--max-turns")
        want_argv[i + 1] = str(M1_TURNS)
        want_argv.append("--residual-turn")
        bc = ri.render("BC", case)
        oldbc = stock[cell_id("BC", case)]
        rendered[cell_id(LABEL, case)] = {k: new[k] for k in ("start", "init", "unattended_argv", "max_turns")}
        diffs[case] = {"init_is_stock_plus_cap": new["init"] == old["init"] + f" --h-batch-cap {CAP}",
                       "start_unchanged": new["start"] == old["start"],
                       "argv_is_stock_with_turns_6_and_residual_turn": new["unattended_argv"] == want_argv,
                       "max_turns_6": new["max_turns"] == M1_TURNS,
                       "bc_unaffected": all(bc[k] == oldbc[k] for k in ("start", "init", "unattended_argv",
                                                                        "max_turns"))}
    out["stage_w"] = checks = {
        "ri_local_unchanged": sha(ri.__file__) == RI_LOCAL_SHA,
        "pin": ri.PIN["commit"] == PIN_COMMIT and ri.PIN["worktree"] == "worktrees/rfram-stagew-62f5e4b",
        "client_present": (CLIENT / "src" / "civ" / "serv_bc_loop.py").is_file(),
        "staged_tools_equal_stage_i": {n: sha(p) for n, p in ri.STAGED.items()} == STAGE_I_TOOLS,
        "area": ri.AREA == AREA and ri.STAGE == STAGE,
        "settings": (ri.JOBS, ri.TOTAL, ri.LEARN, ri.FINAL_CAP, ri.RESERVE, ri.BOUNDARY, ri.SETTINGS["final"])
        == (8, 1800.0, 1300.0, 1800, 25.0, "rf_ram", "cut"),
        "batch_cap_diffs": all(all(v.values()) for v in diffs.values())}
    out["stage_w_diffs"], out["stage_w_cells"] = diffs, rendered   # out["cells"] is the stock render (patch off)
    out["problems"] += [f"stage_w: {k}" for k, ok in checks.items() if not ok]
    out["ok"] = out["ok"] and all(checks.values())
    return out


def run(case, host, draw, unregistered=False):
    if case not in REGISTERED and not (unregistered and case in UNREGISTERED):
        return {"case": case, "refused": f"Stage W registers {REGISTERED}; srai/jalr need --unregistered"}
    cell = cell_id(LABEL, case, ri.JOBS, draw)
    if (STAGE / "cells" / cell).exists():
        return {"cell": cell, "refused": "cell directory exists (never rerun)"}
    if draw == 3 and not any((STAGE / "cells" / cell_id(LABEL, case, ri.JOBS, d)).exists()
                             or (STAGE / "logs" / f"{cell_id(LABEL, case, ri.JOBS, d)}.log").exists() for d in (1, 2)):
        return {"cell": cell, "refused": "draw 3 only repeats a technically invalid draw-1/2 cell that was attempted"}
    if draw == 3 and (STAGE / "cells" / cell_id(LABEL, case, ri.JOBS, 3)).exists():
        return {"cell": cell, "refused": "the one technical repeat of this case is used"}
    DRAW["draw"] = draw
    return ri.run(LABEL, case, host, draw)


def preflight(host, cells):
    """ri_local's preflight for cells of ONE draw: fwl's namespace derives the cell id (hence every path) through
    fwl.cell_id with its default draw 1, which ri.bind() installs from ri.cell_id; pin ri.cell_id to the requested
    draw for the call (as ri.run pins fwl.cell_id), then restore it. Mixed-draw lists are refused, not mis-checked."""
    draws = {int(c.rsplit("-", 1)[1]) for c in cells}
    if len(draws) != 1:
        return {"host": host, "cells": {}, "ok": False,
                "refused": f"preflight one draw at a time (got draws {sorted(draws)}); pass --cell ids of one draw"}
    draw = draws.pop()
    DRAW["draw"] = draw
    ri.cell_id = lambda l, c, w=ri.JOBS, d=1: cell_id(l, c, w, draw)
    try:
        return ri.preflight(host, cells)
    finally:
        ri.cell_id = cell_id
        ri.bind()


def main(argv=None):
    bind_stage_w()
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan-check")
    sub.add_parser("summarize")
    f = sub.add_parser("preflight")
    f.add_argument("--host", required=True)
    f.add_argument("--cell", action="append",
                   choices=[cell_id(LABEL, c, ri.JOBS, d) for c in REGISTERED + UNREGISTERED for d in DRAWS])
    r = sub.add_parser("run")
    r.add_argument("--case", required=True, choices=sorted(REGISTERED + UNREGISTERED))
    r.add_argument("--host", required=True)
    r.add_argument("--draw", type=int, required=True, choices=DRAWS, help="1, 2 fresh; 3 the technical repeat")
    r.add_argument("--unregistered", action="store_true", help="allow srai / jalr (not in the first wave)")
    a = p.parse_args(argv)
    if a.cmd == "run":
        out = run(a.case, a.host, a.draw, a.unregistered)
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
