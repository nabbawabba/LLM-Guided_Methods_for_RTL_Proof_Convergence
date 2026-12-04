#!/usr/bin/env python3
"""Stage V: fresh BC / M1R cells on the whole-`rf_ram_if` boundary (stopat on all 8 outputs of wrapper.uut.rf_ram_if),
with the opt-in hist_v1 contract shape and the boundary's "behind the cut" provider scope. A process-local wrapper
around the Stage I launcher stage-i/tools/ri_local.py (imported UNCHANGED, sha256 eac5f665..., the bytes Stage O and
Stage U wrap), in the Stage O pattern. It changes only:

  1. pin: PIN below (TO FILL: the new detached worktree worktrees/rfram-stagev-<sha>); ri_local.PIN replaced;
  2. local client peer: stage-v/client (a clone checked out at the pin; ri_local.CLIENT replaced), because the
     coordinator refuses when local and server prompt/schema sources differ;
  3. boundary: ri_local.BOUNDARY = "rf_ram_if" (start --boundary rf_ram_if); the provider scope comes from the
     boundary table of the pinned source, no flag;
  4. init shapes: ri_local's patch appends " --enable-prev"; this wrapper replaces that suffix by SHAPE_FLAG
     (" --enable-hist", which in the pinned source selects [hold_v1, capture_v1, prev_v1, hist_v1]);
  5. contract round limit: --max-c-rounds N (default STOCK_C_ROUNDS = 2, the stock serv_bc_loop policy and the
     Stage I/O value). At the default the init line carries no extra flag and the turn caps are Stage I's (BC 2,
     M1R 4). For N != 2: init gets " --max-c-rounds N", the coordinator turn cap becomes BC N / M1R N + 2 (C rounds
     + the ordinary H batch + the residual H batch, as Stage I's 2 + 2 = 4), and for M1R N + 2 > 5 the coordinator
     argv also gets --residual-turn (src/civ/unattended.py: M1_MAX_TURNS 5, M1_RESIDUAL_MAX_TURNS 6);
  6. cell ids rv-<bc|m1r>-<case>-<1|2>; local areas stage-v/{cells,lanes,runs,reports,logs}; server area
     artifacts/boundary-rfram-20261201/stage-v/{cells,finals,tools}; tools/ must hold byte-identical read-only copies
     of the six Stage I staged tools (lfs_i.py and its imports);
  7. the cell record gets a `stage_v` block (protocol, wrapper / ri_local sha256, pin, areas, draw, boundary,
     shape flag, max_c_rounds, turn caps).
Everything else is ri_local's by reference: start --engine-jobs 8, final --final cut at 8, clock 1800 / learn 1300 /
final cap 1800 / reserve 25, drivers (RD add/xori/srai, PC bge/jalr/sw), arms (BC; M1R = + --enable-m1
--residual-depth 3), model claude-opus-5-5 high, load gate, lanes, credit rule, one cell per process.

  python3 -B rv_local.py plan-check [--max-c-rounds N]
  python3 -B rv_local.py preflight --host eda-X [--cell rv-bc-add-1 ...] [--max-c-rounds N]
  python3 -B rv_local.py run --label BC|M1R --case add|xori|srai|jalr|sw|bge --host eda-X [--draw 2] [--max-c-rounds N]
  python3 -B rv_local.py summarize
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent                                                # boundary-rfram-2026-12-01/stage-v
RI_TOOLS = STAGE.parent / "stage-i" / "tools"
sys.dont_write_bytecode = True
sys.path.insert(0, str(RI_TOOLS))
import ri_local as ri  # noqa: E402

# ---------------------------------------------------------------- TO FILL (parent) -------------------------------
PIN_COMMIT = "464dd60ab81eb22f595a27dc1c8d548bfa699294"             # Stage V branch head (filled 2026-12-02)
PIN_BRANCH = "feat/rfram-if-boundary-20261202"
PIN_BASE = "1b2a13830e6d4d4917b0760f2fc21c84bd8dbb32"
PIN_WORKTREE = "worktrees/rfram-stagev-464dd60"
# -------------------------------------------------------------------------------------------------------------------
AREA = "artifacts/boundary-rfram-20261201/stage-v"
CLIENT = STAGE / "client"
BOUNDARY = "rf_ram_if"
SHAPE_FLAG = " --enable-hist"
STOCK_C_ROUNDS = 2                                                  # serv_bc_loop.DEFAULT_POLICY["max_c_rounds"]
MAX_C_ROUNDS = 4                                                    # serv_bc_loop.MAX_C_ROUNDS
M1_MAX_TURNS = 5                                                    # unattended.M1_MAX_TURNS (without --residual-turn)
RI_LOCAL_SHA = "eac5f665177005f443b63885c1887b85dc2de2cbea2e208fb77cf9a331d4ba91"
STAGE_I_TOOLS = {
    "fw_attrib.py": "0fdf2a9b660d9557a6880259a73739f3e3c355f7906f3374a986964a5f3bc53f",
    "fwwidth.py": "67ee17bc8b6bec2b3c4033ade0ca224d3f296af1ffaadcaf15e09e700c8087d0",
    "lfi_attrib.py": "098044464487192d3e0d669741b0af39f7f172e92c6f2c4ab94d819ae3c0f73f",
    "lfs_i.py": "752460b140d5edf0efe391402ed8b872afccee71cc12a6b6fc432edd737ab0f8",
    "lfs_w8.py": "a316fcae1154173d1ebcfa86e43716eb382deb18fdfc025f8befbb8c9f1bfe25",
    "sessiontime.py": "44175753a82f670c9ce765abef5cda9f03aa1dd783110dc3b0d69d29f0357cb7"}
STOCK_TURNS = {"BC": 2, "M1": 4}                                    # Stage I: fwl_local.ARMS BC 2, M1R 4
SETTINGS = {"max_c_rounds": STOCK_C_ROUNDS}
DRAW = {"draw": 1}
RI_PATCH = ri.patch_launcher


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


def pin_filled():
    return (len(PIN_COMMIT) == 40 and all(c in "0123456789abcdef" for c in PIN_COMMIT)
            and PIN_WORKTREE == f"worktrees/rfram-stagev-{PIN_COMMIT[:7]}")


def turns(arm, n):
    """Coordinator turn cap: Stage I's at the stock round limit; else C rounds (+ ordinary and residual H for M1)."""
    if n == STOCK_C_ROUNDS:
        return STOCK_TURNS[arm]
    return n if arm == "BC" else n + 2


def cell_id(label, case, width=ri.JOBS, draw=1):
    if label not in ri.LABELS or case not in ri.DRIVER or width != ri.JOBS or draw not in (1, 2):
        raise SystemExit("cell is rv-<bc|m1r>-<case>-<1|2> (-2 only for a technical repeat)")
    return f"rv-{label.lower()}-{case}-{draw}"


def patch_launcher(lc, spec, driver):
    """ri_local's patch (boundary check, --engine-jobs 8, --enable-prev), then --enable-prev -> SHAPE_FLAG, the
    round limit and the turn cap. Refuses any other init line."""
    lc = RI_PATCH(lc, spec, driver)
    n = SETTINGS["max_c_rounds"]
    cap = turns(spec["arm"], n)
    lc.MAX_TURNS = dict(lc.MAX_TURNS, **{spec["arm"]: cap})
    inner = lc.plan

    def plan(args, claude):
        out = inner(args, claude)
        if not out["init"].endswith(" --enable-capture --enable-prev") and \
                not out["init"].endswith(" --enable-prev") or out["init"].count("--enable-prev") != 1 \
                or "--enable-hist" in out["init"] or "--max-c-rounds" in out["init"]:
            raise lc.Refused(f"unexpected ri_local init line: {out['init']!r}")
        out["init"] = out["init"][:-len(" --enable-prev")] + SHAPE_FLAG
        if n != STOCK_C_ROUNDS:
            out["init"] += f" --max-c-rounds {n}"
        argv = out["unattended_argv"]
        if argv[argv.index("--max-turns") + 1] != str(cap):
            raise lc.Refused("coordinator turn cap was not applied")
        if spec["arm"] == "M1" and cap > M1_MAX_TURNS:
            argv.append("--residual-turn")
        return out
    lc.plan = plan
    return lc


class Driver(ri.Driver):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        arm = "BC" if label == "BC" else "M1"
        self.record["stage_v"] = {
            "protocol": "boundary-rfram-2026-12-01/stage-v/PROTOCOL.md", "wrapper_sha256": sha(__file__),
            "ri_local_sha256": sha(ri.__file__), "pin": dict(ri.PIN), "server_area": AREA,
            "local_stage": str(STAGE), "draw": DRAW["draw"], "boundary": BOUNDARY, "shape_flag": SHAPE_FLAG.strip(),
            "max_c_rounds": SETTINGS["max_c_rounds"], "turn_cap": turns(arm, SETTINGS["max_c_rounds"]),
            "settings": "Stage I (ri_local) unchanged except pin, client, boundary, shape flag, round limit, "
                        "ids and areas"}


def summarize():
    rows = []
    for path in sorted((STAGE / "cells").glob("rv-*/fresh.json")):
        rec = json.loads(path.read_text())
        fin = rec.get("final") or {}
        rows.append({"cell": rec["cell"], "host": rec.get("host"), "outcome": rec.get("outcome"),
                     "learning_end": (rec.get("learning") or {}).get("end_offset"),
                     "learning_outcome": (rec.get("learning") or {}).get("unattended_outcome"),
                     "final_dispatch": fin.get("dispatch_offset"), "final_L": fin.get("prove_limit_seconds"),
                     "final_return": fin.get("end_offset"), "credit": rec.get("credit"),
                     "max_c_rounds": (rec.get("stage_v") or {}).get("max_c_rounds")})
    return rows


def bind_stage_v(n):
    if not 1 <= n <= MAX_C_ROUNDS:
        raise SystemExit(f"--max-c-rounds must be 1..{MAX_C_ROUNDS}")
    SETTINGS["max_c_rounds"] = n
    ri.PIN = {"base": PIN_BASE, "branch": PIN_BRANCH, "worktree": PIN_WORKTREE, "commit": PIN_COMMIT, "area": AREA}
    ri.STAGE, ri.AREA, ri.CLIENT, ri.BOUNDARY = STAGE, AREA, CLIENT, BOUNDARY
    ri.cell_id, ri.Driver, ri.patch_launcher = cell_id, Driver, patch_launcher
    ri.ALL_CELLS = ALL_CELLS
    ri.summarize = summarize


def plan_check():
    """ri_local's plan-check on the Stage V binding, with its two Stage-I-specific comparisons replaced:
    `init_is_reference_plus_enable_prev` -> init == reference + SHAPE_FLAG (+ --max-c-rounds N), and, when N != 2,
    the turn-cap and coordinator-argv comparisons -> the expected cap and (M1R, cap > 5) --residual-turn."""
    out = ri.plan_check()
    n = SETTINGS["max_c_rounds"]
    replaced = {"init_is_reference_plus_enable_prev"}
    if n != STOCK_C_ROUNDS:
        replaced |= {"turn_cap_identical", "coordinator_argv_identical_modulo_paths_and_budget"}
    out["problems"] = [p for p in out["problems"] if p.split(": ", 1)[-1] not in replaced]
    for cell, r in out["cells"].items():
        arm = "BC" if cell.startswith("rv-bc-") else "M1"
        tail = SHAPE_FLAG + ("" if n == STOCK_C_ROUNDS else f" --max-c-rounds {n}")
        base_init = (" --enable-capture" if arm == "BC" else " --enable-capture --enable-m1 --residual-depth 3")
        argv = r["unattended_argv"]
        own = {"init_is_stock_plus_shape_flag": r["init"].endswith(base_init + tail)
               and r["init"].count("--enable-prev") == 0 and r["init"].count("--enable-hist") == 1,
               "turn_cap": r["max_turns"] == turns(arm, n)
               and argv[argv.index("--max-turns") + 1] == str(turns(arm, n)),
               "residual_turn": ("--residual-turn" in argv) == (arm == "M1" and turns(arm, n) > M1_MAX_TURNS),
               "boundary": f" --boundary {BOUNDARY} " in r["start"] and r["start"].count("--boundary") == 1}
        r["checks"].update(own)
        out["problems"] += [f"{cell}: {k}" for k, ok in own.items() if not ok]
    out["stage_v"] = checks = {
        "pin_filled": pin_filled(),
        "ri_local_unchanged": sha(ri.__file__) == RI_LOCAL_SHA,
        "staged_tools_equal_stage_i": {k: sha(p) for k, p in ri.STAGED.items()} == STAGE_I_TOOLS,
        "client": ri.CLIENT == CLIENT,
        "ids": sorted(out["cells"]) == sorted(ALL_CELLS) and all(c.startswith("rv-") for c in out["cells"]),
        "area": ri.AREA == AREA and ri.STAGE == STAGE,
        "max_c_rounds": SETTINGS["max_c_rounds"],
        "settings": (ri.JOBS, ri.TOTAL, ri.LEARN, ri.FINAL_CAP, ri.RESERVE, ri.BOUNDARY, ri.SETTINGS["final"])
        == (8, 1800.0, 1300.0, 1800, 25.0, BOUNDARY, "cut")}
    out["problems"] += [f"stage_v: {k}" for k, ok in checks.items() if ok is False]
    if not out["peer_present"]:
        out["problems"].append(f"stage_v: local client peer {CLIENT} missing (clone at the pin)")
    if out["missing_tools"]:
        out["problems"].append(f"stage_v: missing local staged tools {out['missing_tools']}")
    out["ok"] = not out["problems"] and out["peer_present"] and not out["missing_tools"] and all(
        v is not False for v in checks.values())
    return out


def preflight(host, cells):
    if not pin_filled():
        raise SystemExit("rv_local.py: the Stage V pin block is not filled in (PIN_COMMIT / PIN_WORKTREE)")
    return ri.preflight(host, cells)


def run(label, case, host, draw):
    if not pin_filled():
        raise SystemExit("rv_local.py: the Stage V pin block is not filled in (PIN_COMMIT / PIN_WORKTREE)")
    cell = cell_id(label, case, ri.JOBS, draw)
    if (STAGE / "cells" / cell).exists():
        return {"cell": cell, "refused": "cell directory exists (never rerun)"}
    if draw == 2 and not (STAGE / "cells" / cell_id(label, case, ri.JOBS, 1)).exists() and \
            not (STAGE / "logs" / f"{cell_id(label, case, ri.JOBS, 1)}.log").exists():
        return {"cell": cell, "refused": "draw 2 only repeats a technically invalid draw-1 cell that was attempted"}
    DRAW["draw"] = draw
    return ri.run(label, case, host, draw)


ALL_CELLS = [cell_id(label, case) for case in ri.DRIVER for label in ri.LABELS]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    def rounds(sp):
        sp.add_argument("--max-c-rounds", type=int, default=STOCK_C_ROUNDS,
                        help=f"loop contract-round limit (stock and Stage I/O: {STOCK_C_ROUNDS}; at most {MAX_C_ROUNDS})")
    rounds(sub.add_parser("plan-check"))
    sub.add_parser("summarize")
    f = sub.add_parser("preflight")
    f.add_argument("--host", required=True)
    f.add_argument("--cell", action="append", choices=ALL_CELLS)
    rounds(f)
    r = sub.add_parser("run")
    r.add_argument("--label", required=True, choices=ri.LABELS)
    r.add_argument("--case", required=True, choices=sorted(ri.DRIVER))
    r.add_argument("--host", required=True)
    r.add_argument("--draw", type=int, default=1, choices=(1, 2), help="2 only for a technical repeat")
    rounds(r)
    a = p.parse_args(argv)
    bind_stage_v(getattr(a, "max_c_rounds", STOCK_C_ROUNDS))
    if a.cmd == "run":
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
