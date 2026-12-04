#!/usr/bin/env python3
"""Stage X seeded cells (variant rcasfs = rcasf + seed contracts): fresh BC / M1R cells on rf_ram_if whose loop starts
from the certified contracts of another case's stored cell (leave-one-out). A process-local wrapper that imports
rx_scope_f.py UNCHANGED (sha256 pinned below; it wraps rx_scope / rx_local / ri_local unchanged). Relative to an
rx_scope_f rcasf cell it changes exactly:

  1. pin: PIN_XG, commit 2081ff8 on feat/rfram-if-divergence-20261202 (aab12d1 + the opt-in `serv_bc_loop init
     --seed-contracts`); detached worktree worktrees/rfram-stagex-2081ff8; local client stage-x/client-xg;
  2. init: the rcasf flags + " --seed-contracts <AREA>/seeds/<source cell>.json" (seed_builder.py: every certified
     contract of the source cell, re-derived, whole and unedited). Before round 1 the loop proves each seed in this
     case's own provider scope; proved seeds are certified contracts of every consumer, unproved ones are dropped;
     seeds take no round, request or candidate slot;
  3. final: <AREA>/tools-seed/lfs_seed.py (lfs_i.py with lfs_w8.collect extended by the seed provider phases, staged
     with byte-identical copies of lfs_i / lfs_w8 / fwwidth / sessiontime; `stage-final` below), so the cut final
     assumes the seeded contracts the consumer assumed;
  4. --seed-from <source cell> (required): a completed Stage X cell of ANOTHER case (same case refused);
  5. cell ids rx-<bc|m1r>-<case>-rcasfs-<source case>-<1|2>; same local areas and lanes as Stage X, same server area;
  6. the record gets a `stage_xseed` block (wrapper / rx_scope_f sha256, pin, source cell and case, seed sha256 and
     server path, final tool and its sha256), and `stage_xs` / `stage_xf` name this pin.
Everything else is the rcasf cell's: boundary rf_ram_if, --enable-hist, --max-c-rounds 1..4 (registered: 4), engine
jobs 8, clock 1800 / learn 1300 / final cap 1800 / reserve 25, final `cut` at 8, arms BC and M1R, model
claude-opus-5-5 high, load gate, credit rule, one cell per process. No long-clock option.

  python3 -B rx_seed.py plan-check --seed-from rx-bc-sw-rcasf-n10-1 --max-c-rounds 4
  python3 -B rx_seed.py stage-final --host eda-X
  python3 -B rx_seed.py preflight --host eda-X --seed-from rx-bc-sw-rcasf-n10-1 --max-c-rounds 4 \
                                  [--cell rx-bc-add-rcasfs-sw-1 ...]
  python3 -B rx_seed.py run --label BC|M1R --case add --host eda-X --seed-from rx-bc-sw-rcasf-n10-1 \
                            --max-c-rounds 4 [--draw 2]
"""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import sys

TOOLS = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOLS))
import rx_scope_f as xf  # noqa: E402

rs = xf.rs
rx = rs.rx
ri = rx.ri
RX_SCOPE_F_SHA = "f83ac078962a4f2a8dfbbe6ad95267958a041cb4bcb215e18905e4d9307c6b41"   # as the rcasf cells use it
PIN_XG = {"commit": "2081ff82f6cc303b6fbf530afcd8d85e91f323f7", "worktree": "worktrees/rfram-stagex-2081ff8",
          "tree": "7c5e73f7b0ee9598bafe936f105395d82156ccad", "base": xf.PIN_XF["commit"]}
CLIENT_XG = rx.STAGE / "client-xg"
VARIANT = "rcasfs"
BASE_FLAG = " --scope-sources" + xf.FEEDBACK_FLAG      # the rcasf init flags after the rca tail
SEEDS_LOCAL = rx.STAGE / "seeds"
FINAL_LOCAL = TOOLS / "final-seed" / "lfs_seed.py"
FINAL_STAGED = {"lfs_seed.py": FINAL_LOCAL, **{n: ri.STAGED[n] for n in ("lfs_i.py", "lfs_w8.py", "fwwidth.py",
                                                                         "sessiontime.py")}}
PROTOCOL = "boundary-rfram-2026-12-01/stage-x/PROTOCOL.md (Amendment: seed contracts)"
NOTE = ("a seeded cell did not pay the learning cost of its seeds; it paid their re-certification in this case's "
        "own provider scope (on the case clock)")
STATE = {"source": None, "source_case": None}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


def ws():
    return ri.fwl.WS


def server_seed(source):
    return f"{ws()}/{rx.AREA}/seeds/{source}.json"


def server_tools():
    return f"{ws()}/{rx.AREA}/tools-seed"


def seed_flag():
    return f" --seed-contracts {server_seed(STATE['source'])}"


def source_of(cell):
    """(cell, short case) of a completed Stage X source cell with a local seed file of that case."""
    parts = cell.split("-")
    rec_path = rx.STAGE / "cells" / cell / "fresh.json"
    if len(parts) < 5 or parts[0] != "rx" or parts[2] not in ri.DRIVER or not rec_path.is_file():
        raise SystemExit(f"--seed-from {cell}: not a stored Stage X cell")
    if json.loads(rec_path.read_text()).get("outcome") != "completed":
        raise SystemExit(f"--seed-from {cell}: the cell did not complete")
    seed = SEEDS_LOCAL / f"{cell}.json"
    if not seed.is_file():
        raise SystemExit(f"--seed-from {cell}: no seed file {seed} (python3 -B seed_builder.py build {cell} ...)")
    data = json.loads(seed.read_bytes())
    if data.get("source_cell") != cell or data.get("source_case") != f"serv_insn_{parts[2]}" \
            or data.get("source_boundary") != rx.BOUNDARY:
        raise SystemExit(f"{seed} is not the seed file of {cell} on {rx.BOUNDARY}")
    return cell, parts[2]


def cell_id(label, case, width=ri.JOBS, draw=1, variant=None):
    variant = VARIANT if variant is None else variant
    if label not in ri.LABELS or case not in ri.DRIVER or width != ri.JOBS or draw not in (1, 2) \
            or variant != VARIANT:
        raise SystemExit("a seeded cell is rx-<bc|m1r>-<case>-rcasfs-<source case>-<1|2>")
    if case == STATE["source_case"]:
        raise SystemExit(f"leave-one-out: case {case} cannot be seeded from its own cell {STATE['source']}")
    return f"rx-{label.lower()}-{case}-{variant}-{STATE['source_case']}-{draw}"


def all_cells():
    return [cell_id(label, case) for case in ri.DRIVER for label in ri.LABELS]


def tool_path(width):
    return f"{server_tools()}/lfs_seed.py"


class Driver(xf.Driver):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        self.record["stage_x"]["settings"] += (f"; seed contracts: pin 2081ff8, init + --seed-contracts (from "
                                               f"{STATE['source']}), final lfs_seed.py")
        self.record["stage_x"]["variant"] = VARIANT
        self.record["stage_xs"]["pin"] = dict(PIN_XG)
        self.record["stage_xf"]["pin"] = dict(PIN_XG)
        self.record["stage_xf"]["variant"] = VARIANT
        seed = SEEDS_LOCAL / f"{STATE['source']}.json"
        self.record["stage_xseed"] = {
            "protocol": PROTOCOL, "wrapper_sha256": sha(__file__), "rx_scope_f_sha256": sha(xf.__file__),
            "pin": dict(PIN_XG), "variant": VARIANT, "base_variant": "rcasf", "source_cell": STATE["source"],
            "source_case": STATE["source_case"], "leave_one_out": True, "seed_local": str(seed),
            "seed_server": server_seed(STATE["source"]), "seed_sha256": sha(seed),
            "seed_contracts": len(json.loads(seed.read_bytes())["contracts"]), "final_tool": tool_path(8),
            "final_tool_sha256": sha(FINAL_LOCAL), "note": NOTE}


def bind(n, source):
    """rx_scope_f's own rebinding of rx_scope (rx_scope_f.main with rx_scope.main stubbed), then this pin, client,
    variant, init flags, ids, driver and final tool, then rx_scope.bind (-> rx_local.bind_stage_x(n, 'rca'))."""
    if sha(xf.__file__) != RX_SCOPE_F_SHA:
        raise SystemExit("rx_scope_f.py differs from the bytes this wrapper was checked against")
    STATE["source"], STATE["source_case"] = source_of(source)
    inner = rs.main
    rs.main = lambda argv=None: 0
    try:
        xf.main([])
    finally:
        rs.main = inner
    rs.PIN_XS, rs.CLIENT_XS = dict(PIN_XG), CLIENT_XG
    rs.VARIANTS = {VARIANT: "rca"}
    rs.FLAG = BASE_FLAG + seed_flag()
    rs.PROTOCOL = PROTOCOL
    rs.cell_id, rs.all_cells, rs.Driver = cell_id, all_cells, Driver
    ri.FINAL_TOOL, ri.tool_path = FINAL_LOCAL, tool_path
    ri.DRIVER = {k: v for k, v in ri.DRIVER.items() if k != STATE["source_case"]}   # leave-one-out, process-local
    rs.bind(n, VARIANT)


def own_checks(cell, label, case, init, start, tool, server_cell):
    n = rx.SETTINGS["max_c_rounds"]
    return {"cell_is_this_cell": cell == cell_id(label, case, ri.JOBS, int(cell.rsplit("-", 1)[1])),
            "init_is_rcasf_plus_seed": init.endswith(rs.ORIGINAL_TAIL(n) + BASE_FLAG + seed_flag())
            and init.count("--seed-contracts") == 1 and init.count("--divergence-feedback-inputs") == 1,
            "leave_one_out": case != STATE["source_case"],
            "final_tool_is_lfs_seed": tool == tool_path(8),
            "server_cell_is_this_cell": str(server_cell).endswith(f"/cells/{cell}")}


def plan_check():
    """rx_scope_f's plan-check (rx_scope's, rx_local's, ri_local's) on this binding; the two checks tied to the
    rcasf ids and final tool are replaced: stage_xs ids (12 cells) -> the 10 leave-one-out ids; ri's own_areas (final
    tool lfs_i.py) -> the same server-cell / runs checks with lfs_seed.py. The source case is removed from ri.DRIVER
    in bind (leave-one-out), so every rendered cell is one of the ten seeded cells."""
    out = xf.plan_check()
    out["problems"] = [p for p in out["problems"]
                       if p != "stage_xs: ids" and not p.endswith(": own_areas")]
    for cell, r in out["cells"].items():
        label = {"bc": "BC", "m1r": "M1R"}[cell.split("-")[1]]
        own = own_checks(cell, label, cell.split("-")[2], r["init"], r["start"], r["tool"], r["server_cell"])
        own["own_areas_with_lfs_seed"] = (r["server_cell"].endswith(f"{rx.AREA}/cells/{cell}")
                                          and r["runs"] == str(rx.STAGE / "runs"))
        r["checks"].update(own)
        out["problems"] += [f"{cell}: {k}" for k, ok in own.items() if not ok]
    xseed = {"rx_scope_f_unchanged": sha(xf.__file__) == RX_SCOPE_F_SHA,
             "ids": sorted(out["cells"]) == sorted(all_cells()) and len(out["cells"]) == 10
             and STATE["source_case"] not in ri.DRIVER,
             "pin_is_2081ff8": ri.PIN["commit"] == PIN_XG["commit"] and ri.CLIENT == CLIENT_XG,
             "final_staged_local": all(sha(p) for p in FINAL_STAGED.values())}
    out["stage_xs"]["ids"] = xseed["ids"]
    out["stage_xseed"] = dict(xseed, pin=dict(PIN_XG), source=STATE["source"], source_case=STATE["source_case"],
                              seed_sha256=sha(SEEDS_LOCAL / f"{STATE['source']}.json"), variant=VARIANT)
    out["problems"] += [f"stage_xseed: {k}" for k, ok in xseed.items() if not ok]
    out["ok"] = not out["problems"] and out["peer_present"] and not out["missing_tools"] and all(
        v is not False for v in out["stage_x"].values())
    return out


def server_shas(host, paths):
    done = subprocess.run(["ssh", "-o", "BatchMode=yes", host, "sha256sum " + " ".join(shlex.quote(p) for p in paths)
                           + " 2>/dev/null; true"], capture_output=True, text=True, timeout=120)
    got = dict(reversed(line.split(None, 1)) for line in done.stdout.splitlines() if line.strip())
    return {p: got.get(p) for p in paths}


def staged_ok(host):
    want = {f"{server_tools()}/{n}": sha(p) for n, p in FINAL_STAGED.items()}
    seed = {server_seed(STATE["source"]): sha(SEEDS_LOCAL / f"{STATE['source']}.json")}
    got = server_shas(host, list(want) + list(seed))
    return {"final_tools_staged_identical": all(got[p] == h for p, h in want.items()),
            "seed_file_on_server_identical": all(got[p] == h for p, h in seed.items())}


def preflight(host, cells):
    """rx_scope.preflight, line for line, except the id parse (rx-<bc|m1r>-<case>-rcasfs-<src>-<d>) and the seed /
    final-tool checks (server seed file and staged final tools byte-identical to the local ones)."""
    rx.require_pin()
    ri.bind()
    ri.fwl.fwpin.require()
    staged = staged_ok(host)
    rows = {}
    for cell in cells:
        parts = cell.split("-")
        if len(parts) != 6 or parts[0] != "rx" or parts[3] != VARIANT or parts[4] != STATE["source_case"] \
                or parts[5] not in ("1", "2") or parts[1] not in ("bc", "m1r"):
            raise SystemExit(f"{cell} is not a seeded cell of --seed-from {STATE['source']}")
        label, case, draw = {"bc": "BC", "m1r": "M1R"}[parts[1]], parts[2], int(parts[5])
        original = ri.fwl.cell_id
        ri.fwl.cell_id = lambda l, c, w, d=1: cell_id(l, c, w, draw)
        try:
            a, lc = ri.fresh_launcher(label, case)
        finally:
            ri.fwl.cell_id = original
        a.host = host
        driver = ri.fwl.Driver(a, lc, label, ri.JOBS, ri.DRIVER[case])
        problems, report = driver.checks(lc.Server(host, a.workspace, a.repository))
        cmds = report["commands"]
        own = dict(own_checks(cell, label, case, cmds["init"], cmds["start"], a.tool, cmds.get("server_cell", "")),
                   init_names_this_cell=f"/cells/{cell}/loop " in cmds["init"],
                   start_names_this_cell=f"/cells/{cell}/job " in cmds["start"],
                   local_cell_absent=not (rx.STAGE / "cells" / cell).exists(),
                   record_block="stage_xseed" in driver.record
                   and driver.record["stage_xs"]["pin"]["commit"] == PIN_XG["commit"], **staged)
        problems = list(problems) + [f"seed preflight: {k}" for k, ok in own.items() if not ok]
        rows[cell] = {"problems": problems, "start": cmds["start"], "init": cmds["init"],
                      "unattended_argv": cmds["unattended_argv"], "claude": report.get("claude"),
                      "server": {k: (report.get("server") or {}).get(k) for k in
                                 ("head", "porcelain", "loadavg", "cpus", "live_jasper_processes", "cell_exists")},
                      "final_tool": a.tool, "final_tool_sha256": sha(FINAL_LOCAL), "own_checks": own}
        sys.modules.pop("launch_cell", None)
    return {"host": host, "cells": rows, "ok": all(not r["problems"] for r in rows.values())}


def stage_final(host):
    """Copy lfs_seed.py and the four Stage I files it runs with to <AREA>/tools-seed (new, read-only, never
    overwritten); returns the server sha256 of each."""
    dest = server_tools()
    for name, path in sorted(FINAL_STAGED.items()):
        q = shlex.quote(f"{dest}/{name}")
        done = subprocess.run(["ssh", "-o", "BatchMode=yes", host, f"mkdir -p {shlex.quote(dest)} && set -o noclobber "
                               f"&& cat > {q} && chmod 0400 {q}"], input=Path(path).read_bytes(),
                              capture_output=True, timeout=120)
        if done.returncode:
            raise SystemExit(f"staging {name} failed: {done.stderr[-500:]!r}")
    got = server_shas(host, [f"{dest}/{n}" for n in FINAL_STAGED])
    return {"dest": dest, "files": {n: got[f"{dest}/{n}"] for n in FINAL_STAGED},
            "ok": all(got[f"{dest}/{n}"] == sha(p) for n, p in FINAL_STAGED.items())}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--max-c-rounds", type=int, required=True, help="loop contract-round limit, 1..4 (registered 4)")
        sp.add_argument("--seed-from", required=True, help="a completed Stage X cell of another case")
    common(sub.add_parser("plan-check"))
    s = sub.add_parser("stage-final")
    s.add_argument("--host", required=True)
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
    if a.cmd == "stage-final":
        out = stage_final(a.host)
        print(json.dumps(out, indent=1, sort_keys=True))
        return 0 if out["ok"] else 1
    bind(a.max_c_rounds, a.seed_from)
    if a.cmd == "run":
        if sha(rs.__file__) != xf.RX_SCOPE_SHA or sha(rx.__file__) != rs.RX_LOCAL_SHA:
            raise SystemExit("rx_scope.py / rx_local.py differ from the bytes this wrapper was checked against")
        if a.case == STATE["source_case"]:
            raise SystemExit(f"leave-one-out: case {a.case} cannot be seeded from {STATE['source']}")
        out = rx.run(a.label, a.case, a.host, a.draw)
    elif a.cmd == "plan-check":
        out = plan_check()
    else:
        cells = a.cell or ri.ALL_CELLS
        known = set(ri.ALL_CELLS) | {c[:-1] + "2" for c in ri.ALL_CELLS}
        if set(cells) - known:
            raise SystemExit(f"unknown cells for this source: {sorted(set(cells) - known)}")
        out = preflight(a.host, cells)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    if a.cmd in ("plan-check", "preflight"):
        return 0 if out["ok"] else 1
    return 3 if out.get("refused") else 0


if __name__ == "__main__":
    raise SystemExit(main())
