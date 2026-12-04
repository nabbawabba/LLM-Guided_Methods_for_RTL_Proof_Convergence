#!/usr/bin/env python3
"""Stage X: fresh BC / M1R cells on the whole-`rf_ram_if` boundary with the opt-in divergence report. A
process-local wrapper around the Stage I launcher stage-i/tools/ri_local.py (imported UNCHANGED, sha256 eac5f665...,
the bytes Stage O, U and V wrap), in the Stage V pattern (stage-v/tools/rv_local.py). Relative to rv_local it changes:

  1. pin: PIN below, the detached worktree worktrees/rfram-stagex-<sha7> of branch feat/rfram-if-divergence-20261202
     (Stage V's 464dd60 + the divergence commits); local client peer stage-x/client checked out at the same commit;
  2. divergence variant (--variant): o = off (stock init, a same-pin control), r = report (init gets
     " --divergence-report"; every contract round runs one native divergence call before the request and the
     request carries context.divergence), ra = report + admission rule (init also gets
     " --divergence-admission", a switch: candidates that reference no blamed output are not imported);
  3. cell ids rx-<bc|m1r>-<case>-<variant>-<1|2>; local areas stage-x/{cells,lanes,runs,reports,logs}; server area
     artifacts/boundary-rfram-20261201/stage-x/{cells,finals,tools} (tools/ holds byte-identical read-only copies of
     the six Stage I staged tools);
  4. the cell record gets a `stage_x` block (protocol, wrapper / ri_local sha256, pin, areas, draw, boundary, shape
     flag, max_c_rounds, turn cap, variant, init flags).
Unchanged from rv_local: boundary rf_ram_if, " --enable-hist", --max-c-rounds N (default 2; for N != 2 init gets
" --max-c-rounds N", the turn cap is BC N / M1R N + 2 and M1R above 5 turns adds --residual-turn). Everything else is
ri_local's by reference: start --engine-jobs 8, final --final cut at 8, clock 1800 / learn 1300 / final cap 1800 /
reserve 25, drivers (RD add/xori/srai, PC bge/jalr/sw), arms (BC; M1R = + --enable-m1 --residual-depth 3), model
claude-opus-5-5 high, load gate, lanes, credit rule, one cell per process. The divergence call is a native Jasper call
of the loop (phase "diverge", engine width of the job) and counts on the case clock like every other phase.

  Amendment (relevance): --variant rc = report with relevance (init " --divergence-report --divergence-relevance"),
  rca = rc + " --relevance-admission". rc / rca use a SECOND pin (PIN_RC: the commit that adds relevance, worktree
  worktrees/rfram-stagex-<sha7>, local client stage-x/client-rc); o / r / ra keep the first pin and client and
  render byte-identically to before the amendment.

  python3 -B rx_local.py plan-check --variant o|r|ra|rc|rca [--max-c-rounds N]
  python3 -B rx_local.py preflight --host eda-X --variant o|r|ra [--cell rx-bc-add-r-1 ...] [--max-c-rounds N]
  python3 -B rx_local.py run --label BC|M1R --case add|xori|srai|jalr|sw|bge --host eda-X --variant o|r|ra
                             [--draw 2] [--max-c-rounds N]
  python3 -B rx_local.py summarize
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent                                                # boundary-rfram-2026-12-01/stage-x
RI_TOOLS = STAGE.parent / "stage-i" / "tools"
sys.dont_write_bytecode = True
sys.path.insert(0, str(RI_TOOLS))
import ri_local as ri  # noqa: E402

# ---------------------------------------------------------------- pin ----------------------------------------------
PIN_COMMIT = "87a07f1f8764314830c543fbe5ac6787e54704a0"             # feat/rfram-if-divergence-20261202 head
PIN_BRANCH = "feat/rfram-if-divergence-20261202"
PIN_BASE = "464dd60ab81eb22f595a27dc1c8d548bfa699294"               # Stage V pin
PIN_WORKTREE = "worktrees/rfram-stagex-87a07f1"
PIN_TREE = "e1cb1684e231869df8ab6830c9e4487269d614aa"               # git tree of PIN_COMMIT (server and client)
# second pin, rc / rca only (amendment: relevance)
PIN_RC = {"commit": "fa7ffe089d46039412027cc73927a188e6302ee4", "worktree": "worktrees/rfram-stagex-fa7ffe0",
          "tree": "2d750325ecbde04f596b9a8ac55ca4b1733643da", "base": PIN_COMMIT}
RC_VARIANTS = ("rc", "rca")
# -------------------------------------------------------------------------------------------------------------------
AREA = "artifacts/boundary-rfram-20261201/stage-x"
CLIENT = STAGE / "client"
CLIENT_RC = STAGE / "client-rc"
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
VARIANTS = {"o": "", "r": " --divergence-report",
            "ra": " --divergence-report --divergence-admission",
            "rc": " --divergence-report --divergence-relevance",
            "rca": " --divergence-report --divergence-relevance --relevance-admission"}
SETTINGS = {"max_c_rounds": STOCK_C_ROUNDS, "variant": None}
DRAW = {"draw": 1}
RI_PATCH = ri.patch_launcher


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


def active():
    """The pin of the bound variant: the first pin for o / r / ra, the second for rc / rca."""
    if SETTINGS["variant"] in RC_VARIANTS:
        return {"commit": PIN_RC["commit"], "worktree": PIN_RC["worktree"], "tree": PIN_RC["tree"],
                "base": PIN_RC["base"], "client": CLIENT_RC}
    return {"commit": PIN_COMMIT, "worktree": PIN_WORKTREE, "tree": PIN_TREE, "base": PIN_BASE, "client": CLIENT}


def pin_filled():
    pin = active()
    return (len(pin["commit"]) == 40 and all(c in "0123456789abcdef" for c in pin["commit"])
            and pin["worktree"] == f"worktrees/rfram-stagex-{pin['commit'][:7]}")


def client_at_pin():
    """The local client peer is a checkout of exactly the pinned tree (the coordinator compares sources)."""
    import subprocess
    pin = active()
    try:
        head = subprocess.run(["git", "-C", str(pin["client"]), "rev-parse", "HEAD", "HEAD^{tree}"],
                              capture_output=True, text=True, check=True).stdout.split()
        dirty = subprocess.run(["git", "-C", str(pin["client"]), "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return False
    return head == [pin["commit"], pin["tree"]] and not dirty


def turns(arm, n):
    """Coordinator turn cap: Stage I's at the stock round limit; else C rounds (+ ordinary and residual H for M1)."""
    if n == STOCK_C_ROUNDS:
        return STOCK_TURNS[arm]
    return n if arm == "BC" else n + 2


def cell_id(label, case, width=ri.JOBS, draw=1, variant=None):
    variant = SETTINGS["variant"] if variant is None else variant
    if label not in ri.LABELS or case not in ri.DRIVER or width != ri.JOBS or draw not in (1, 2) \
            or variant not in VARIANTS:
        raise SystemExit("cell is rx-<bc|m1r>-<case>-<o|r|ra|rc|rca>-<1|2> (-2 only for a technical repeat)")
    return f"rx-{label.lower()}-{case}-{variant}-{draw}"


def tail(n):
    return SHAPE_FLAG + ("" if n == STOCK_C_ROUNDS else f" --max-c-rounds {n}") + VARIANTS[SETTINGS["variant"]]


def patch_launcher(lc, spec, driver):
    """ri_local's patch (boundary check, --engine-jobs 8, --enable-prev), then --enable-prev -> SHAPE_FLAG, the
    round limit, the divergence flags of the variant and the turn cap. Refuses any other init line."""
    lc = RI_PATCH(lc, spec, driver)
    n = SETTINGS["max_c_rounds"]
    cap = turns(spec["arm"], n)
    lc.MAX_TURNS = dict(lc.MAX_TURNS, **{spec["arm"]: cap})
    inner = lc.plan

    def plan(args, claude):
        out = inner(args, claude)
        if not out["init"].endswith(" --enable-prev") or out["init"].count("--enable-prev") != 1 \
                or "--enable-hist" in out["init"] or "--max-c-rounds" in out["init"] or "--divergence" in out["init"]:
            raise lc.Refused(f"unexpected ri_local init line: {out['init']!r}")
        out["init"] = out["init"][:-len(" --enable-prev")] + tail(n)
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
        self.record["stage_x"] = {
            "protocol": "boundary-rfram-2026-12-01/stage-x/PROTOCOL.md", "wrapper_sha256": sha(__file__),
            "ri_local_sha256": sha(ri.__file__), "pin": dict(ri.PIN), "pin_tree": active()["tree"], "server_area": AREA,
            "local_stage": str(STAGE), "draw": DRAW["draw"], "boundary": BOUNDARY, "shape_flag": SHAPE_FLAG.strip(),
            "max_c_rounds": SETTINGS["max_c_rounds"], "turn_cap": turns(arm, SETTINGS["max_c_rounds"]),
            "variant": SETTINGS["variant"], "divergence_flags": VARIANTS[SETTINGS["variant"]].strip(),
            "settings": "Stage I (ri_local) unchanged except pin, client, boundary, shape flag, round limit, "
                        "divergence flags, ids and areas"}


def summarize():
    rows = []
    for path in sorted((STAGE / "cells").glob("rx-*/fresh.json")):
        rec = json.loads(path.read_text())
        fin = rec.get("final") or {}
        sx = rec.get("stage_x") or {}
        rows.append({"cell": rec["cell"], "host": rec.get("host"), "outcome": rec.get("outcome"),
                     "learning_end": (rec.get("learning") or {}).get("end_offset"),
                     "learning_outcome": (rec.get("learning") or {}).get("unattended_outcome"),
                     "final_dispatch": fin.get("dispatch_offset"), "final_L": fin.get("prove_limit_seconds"),
                     "final_return": fin.get("end_offset"), "credit": rec.get("credit"),
                     "max_c_rounds": sx.get("max_c_rounds"), "variant": sx.get("variant")})
    return rows


def all_cells():
    return [cell_id(label, case) for case in ri.DRIVER for label in ri.LABELS]


def bind_stage_x(n, variant):
    if not 1 <= n <= MAX_C_ROUNDS:
        raise SystemExit(f"--max-c-rounds must be 1..{MAX_C_ROUNDS}")
    if variant not in VARIANTS:
        raise SystemExit(f"--variant is one of {sorted(VARIANTS)}")
    SETTINGS["max_c_rounds"], SETTINGS["variant"] = n, variant
    pin = active()
    ri.PIN = {"base": pin["base"], "branch": PIN_BRANCH, "worktree": pin["worktree"], "commit": pin["commit"],
              "area": AREA}
    ri.STAGE, ri.AREA, ri.CLIENT, ri.BOUNDARY = STAGE, AREA, pin["client"], BOUNDARY
    ri.cell_id, ri.Driver, ri.patch_launcher = cell_id, Driver, patch_launcher
    ri.ALL_CELLS = all_cells()
    ri.summarize = summarize


def plan_check():
    """ri_local's plan-check on the Stage X binding, with its Stage-I-specific comparisons replaced as in rv_local:
    init == reference + SHAPE_FLAG (+ --max-c-rounds N) + the variant's divergence flags; when N != 2 the turn cap
    and coordinator argv are compared with the expected cap and (M1R, cap > 5) --residual-turn."""
    out = ri.plan_check()
    n = SETTINGS["max_c_rounds"]
    replaced = {"init_is_reference_plus_enable_prev"}
    if n != STOCK_C_ROUNDS:
        replaced |= {"turn_cap_identical", "coordinator_argv_identical_modulo_paths_and_budget"}
    out["problems"] = [p for p in out["problems"] if p.split(": ", 1)[-1] not in replaced]
    for cell, r in out["cells"].items():
        arm = "BC" if cell.startswith("rx-bc-") else "M1"
        base_init = (" --enable-capture" if arm == "BC" else " --enable-capture --enable-m1 --residual-depth 3")
        argv = r["unattended_argv"]
        own = {"init_is_stock_plus_shape_and_divergence_flags": r["init"].endswith(base_init + tail(n))
               and r["init"].count("--enable-prev") == 0 and r["init"].count("--enable-hist") == 1
               and r["init"].count("--divergence-report") == (SETTINGS["variant"] != "o")
               and r["init"].count("--divergence-admission") == (SETTINGS["variant"] == "ra")
               and r["init"].count("--divergence-relevance") == (SETTINGS["variant"] in RC_VARIANTS)
               and r["init"].count("--relevance-admission") == (SETTINGS["variant"] == "rca"),
               "turn_cap": r["max_turns"] == turns(arm, n)
               and argv[argv.index("--max-turns") + 1] == str(turns(arm, n)),
               "residual_turn": ("--residual-turn" in argv) == (arm == "M1" and turns(arm, n) > M1_MAX_TURNS),
               "boundary": f" --boundary {BOUNDARY} " in r["start"] and r["start"].count("--boundary") == 1}
        r["checks"].update(own)
        out["problems"] += [f"{cell}: {k}" for k, ok in own.items() if not ok]
    out["stage_x"] = checks = {
        "pin_filled": pin_filled(),
        "client_at_pin": client_at_pin(),
        "ri_local_unchanged": sha(ri.__file__) == RI_LOCAL_SHA,
        "staged_tools_equal_stage_i": {k: sha(p) for k, p in ri.STAGED.items()} == STAGE_I_TOOLS,
        "client": ri.CLIENT == active()["client"],
        "ids": sorted(out["cells"]) == sorted(all_cells()) and all(c.startswith("rx-") for c in out["cells"]),
        "area": ri.AREA == AREA and ri.STAGE == STAGE,
        "max_c_rounds": SETTINGS["max_c_rounds"], "variant": SETTINGS["variant"],
        "settings": (ri.JOBS, ri.TOTAL, ri.LEARN, ri.FINAL_CAP, ri.RESERVE, ri.BOUNDARY, ri.SETTINGS["final"])
        == (8, 1800.0, 1300.0, 1800, 25.0, BOUNDARY, "cut")}
    out["problems"] += [f"stage_x: {k}" for k, ok in checks.items() if ok is False]
    if not out["peer_present"]:
        out["problems"].append(f"stage_x: local client peer {active()['client']} missing (clone at the pin)")
    if out["missing_tools"]:
        out["problems"].append(f"stage_x: missing local staged tools {out['missing_tools']}")
    out["ok"] = not out["problems"] and out["peer_present"] and not out["missing_tools"] and all(
        v is not False for v in checks.values())
    return out


def require_pin():
    if not pin_filled() or not client_at_pin():
        raise SystemExit("rx_local.py: pin block not filled or local client not checked out at the pinned commit")


def preflight(host, cells):
    """ri_local.preflight, line for line, except the cell id parse (Stage X ids carry the variant)."""
    require_pin()
    ri.bind()
    ri.fwl.fwpin.require()
    rows = {}
    for cell in cells:
        _, label, case, variant, draw = cell.split("-")
        if variant != SETTINGS["variant"]:
            raise SystemExit(f"{cell} is not a cell of --variant {SETTINGS['variant']}")
        label = {"bc": "BC", "m1r": "M1R"}[label]
        a, lc = ri.fresh_launcher(label, case)
        a.host = host
        driver = ri.fwl.Driver(a, lc, label, ri.JOBS, ri.DRIVER[case])
        problems, report = driver.checks(lc.Server(host, a.workspace, a.repository))
        rows[cell] = {"problems": problems, "start": report["commands"]["start"], "init": report["commands"]["init"],
                      "unattended_argv": report["commands"]["unattended_argv"], "claude": report.get("claude"),
                      "server": {k: (report.get("server") or {}).get(k) for k in
                                 ("head", "porcelain", "loadavg", "cpus", "live_jasper_processes", "cell_exists")},
                      "final_tool": a.tool, "final_tool_sha256": sha(ri.FINAL_TOOL)}
        sys.modules.pop("launch_cell", None)
    return {"host": host, "cells": rows, "ok": all(not r["problems"] for r in rows.values())}


def run(label, case, host, draw):
    require_pin()
    cell = cell_id(label, case, ri.JOBS, draw)
    if (STAGE / "cells" / cell).exists():
        return {"cell": cell, "refused": "cell directory exists (never rerun)"}
    if draw == 2 and not (STAGE / "cells" / cell_id(label, case, ri.JOBS, 1)).exists() and \
            not (STAGE / "logs" / f"{cell_id(label, case, ri.JOBS, 1)}.log").exists():
        return {"cell": cell, "refused": "draw 2 only repeats a technically invalid draw-1 cell that was attempted"}
    DRAW["draw"] = draw
    return ri.run(label, case, host, draw)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--max-c-rounds", type=int, default=STOCK_C_ROUNDS,
                        help=f"loop contract-round limit (stock and Stage I/O/V: {STOCK_C_ROUNDS}; at most {MAX_C_ROUNDS})")
        sp.add_argument("--variant", required=True, choices=sorted(VARIANTS),
                        help="o: no report (same-pin control); r: --divergence-report; ra: report + admission rule; "
                             "rc: report with relevance; rca: rc + relevance admission (rc / rca: second pin)")
    common(sub.add_parser("plan-check"))
    sub.add_parser("summarize")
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
    if a.cmd == "summarize":
        out = summarize()
    else:
        bind_stage_x(a.max_c_rounds, a.variant)
        if a.cmd == "run":
            out = run(a.label, a.case, a.host, a.draw)
        elif a.cmd == "plan-check":
            out = plan_check()
        else:
            cells = a.cell or ri.ALL_CELLS
            if set(cells) - set(ri.ALL_CELLS):
                raise SystemExit(f"unknown cells for this variant: {sorted(set(cells) - set(ri.ALL_CELLS))}")
            out = preflight(a.host, cells)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    if a.cmd in ("plan-check", "preflight"):
        return 0 if out["ok"] else 1
    if a.cmd == "run":
        return 3 if out.get("refused") else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
