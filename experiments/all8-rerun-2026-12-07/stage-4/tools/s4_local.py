#!/usr/bin/env python3
"""Stage 4 of the all-8 rerun (December 7, 2026): new draws 41, 42, 43 of BC and M1 (label M1R) on the whole-`rf_ram`
boundary, nine cases, with exactly the settings of every earlier BC / M1 draw of Table 1 (Stage I / O for add xori
srai jalr sw bge, Stage U / Z for andi sb slt, Stage AI for the third draw of all nine).

The Stage AI wrapper (boundary-rfram-2026-12-01/stage-ai/tools/rai_local.py) re-pointed at the new roots. Like it, a
process-local wrapper around the Stage I launcher ri_local.py; here a BYTE-IDENTICAL COPY of it beside this file
(sha256 eac5f665...), so that its own module paths (STAGE = all8-rerun-2026-12-07/stage-4, ripin.json, the six staged
tools, the local client peer) resolve inside stage-4. The frozen library chain below it (fresh-width-local/fwl_local.py,
serv-proof-pilot fresh_local.py, matched-serv launch_cell.py and guarded_unattended.py) is imported unchanged from its
original place, as every earlier BC / M1 draw did; every location it writes is rebound process-locally into stage-4
(checked by `write_locations`). Changes relative to Stage AI:

  1. ids: a8-<bc|m1r>-<case>-<41|42|43>; a registered technical repeat of draw d is d + 10 (51, 52, 53), refused unless
     the draw-d cell was attempted and the operator wrote stage-4/repeat-registered/<repeat cell id>;
  2. local areas: stage-4/{cells,lanes,runs,reports}; server area artifacts/all8-rerun-20261207/stage-4/{cells,finals,
     tools}; tools/ holds byte-identical read-only copies of the six Stage I staged tools (`stage` copies them from
     Stage AI's server copies and checks sha256); every server write location is checked to lie in that area;
  3. local client peer: stage-4/client, a copy of stage-i/client (git clone of 3bccd14 without .git), checked against
     the server worktree file by file by the launcher's own preflight;
  4. the cell record gets a `stage_4` block (draw, wrapper / ri_local / library sha256, areas, case table).
Everything else is ri_local's, by reference: pin 3bccd14 (worktree rfram-stagei-3bccd14), boundary rf_ram,
--enable-prev, start --engine-jobs 8, final --final cut --jobs 8, clock 1800 / learn 1300 / final cap 1800 / reserve
25, arms (BC: 2 C rounds x 3; M1R: + --enable-m1 --residual-depth 3), turn caps BC 2 / M1R 4, claude-opus-5-5 high,
load gate, lanes, credit rule; Stage U's case-table widening (andi -> rd, sb -> pc, slt -> rd).

  python3 -B s4_local.py plan-check                                   # zero model, zero ssh
  python3 -B s4_local.py stage --host eda-X                           # zero model: copy + sha-check the six server tools
  python3 -B s4_local.py preflight --host eda-X --cell a8-bc-add-41 [--cell ...]   # zero model (ssh probe, claude --version)
  python3 -B s4_local.py run --label BC|M1R --case <case> --draw 41|42|43 --host eda-X   # MODEL CALLS
  python3 -B s4_local.py summarize
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import types

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent                                                # all8-rerun-2026-12-07/stage-4
sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOLS))
import ri_local as ri  # noqa: E402   (the byte-identical copy beside this file)

try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
ROOT_AREA = "artifacts/all8-rerun-20261207"
AREA = ROOT_AREA + "/stage-4"
SOURCE_TOOLS_AREA = "artifacts/boundary-rfram-20261201/stage-ai/tools"   # Stage AI's staged copies (= Stage I bytes)
RI_LOCAL_SHA = "eac5f665177005f443b63885c1887b85dc2de2cbea2e208fb77cf9a331d4ba91"
PIN_COMMIT = "3bccd143a0154657d0510c9b77162667749428d4"
PIN_WORKTREE = "worktrees/rfram-stagei-3bccd14"
STAGE_I_TOOLS = {
    "fw_attrib.py": "0fdf2a9b660d9557a6880259a73739f3e3c355f7906f3374a986964a5f3bc53f",
    "fwwidth.py": "67ee17bc8b6bec2b3c4033ade0ca224d3f296af1ffaadcaf15e09e700c8087d0",
    "lfi_attrib.py": "098044464487192d3e0d669741b0af39f7f172e92c6f2c4ab94d819ae3c0f73f",
    "lfs_i.py": "752460b140d5edf0efe391402ed8b872afccee71cc12a6b6fc432edd737ab0f8",
    "lfs_w8.py": "a316fcae1154173d1ebcfa86e43716eb382deb18fdfc025f8befbb8c9f1bfe25",
    "sessiontime.py": "44175753a82f670c9ce765abef5cda9f03aa1dd783110dc3b0d69d29f0357cb7"}
# The frozen library chain, imported from its original place unchanged. Values = the sha256 the Stage AI cells
# recorded (stage_i.fwl_local_sha256, source.driver_sha256, launcher cell.json launcher_sources).
LIBRARIES = {
    "fwl_local.py": "7e6057e6cd6e7070ecd02ac2d93dee445e0e40470459680f419452ee2fd88cc3",
    "fresh_local.py": "71fa7ba9cee68e4daa9aa391ae42bd9a4b065b856371c5480ba600471877af8c",
    "launch_cell.py": "02496c924a1c1d8163882dadbe9d397f95da042b833293ecaf1c70cce8443e26",
    "guarded_unattended.py": "f8fd866d75690fdbc621a2e0d0db30c68e81f44cb901544696b4687cbab89626"}
EXISTING = {"add": "rd", "xori": "rd", "srai": "rd", "bge": "pc", "jalr": "pc", "sw": "pc"}
NEW = {"andi": "rd", "sb": "pc", "slt": "rd"}                       # Stage U's widen(), unchanged
CASES = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
DRAWS = (41, 42, 43)
REPEATS = {d + 10: d for d in DRAWS}                                # 51 -> 41, 52 -> 42, 53 -> 43
PREFIX = "a8"
CURRENT = {"draw": DRAWS[0]}                                        # the draw the frozen code's default ids resolve to


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


def server_path_ok(path):
    """True only for an absolute server path inside the stage-4 server area (normalised, no escape by '..')."""
    p = os.path.normpath(str(path))
    return p.startswith(f"{FP}/{AREA}/") or p == f"{FP}/{AREA}"


def widen():
    if {k: ri.DRIVER[k] for k in EXISTING if k in ri.DRIVER} != EXISTING:
        raise SystemExit("ri_local.DRIVER's six entries are not the frozen ones")
    for k, v in NEW.items():
        if ri.DRIVER.get(k, v) != v:
            raise SystemExit(f"ri_local.DRIVER already maps {k} to {ri.DRIVER[k]!r}")
        ri.DRIVER[k] = v


def cell_id(label, case, width=ri.JOBS, draw=None):
    draw = CURRENT["draw"] if draw is None else draw
    if label not in ri.LABELS or case not in ri.DRIVER or width != ri.JOBS or draw not in DRAWS + tuple(REPEATS):
        raise SystemExit("cell is a8-<bc|m1r>-<case>-<41|42|43> (51|52|53 only for a registered technical repeat)")
    return f"{PREFIX}-{label.lower()}-{case}-{draw}"


def parse_cell(cell):
    """'a8-m1r-add-41' -> ('M1R', 'add', 41); SystemExit for anything else."""
    parts = cell.split("-")
    if len(parts) != 4 or parts[0] != PREFIX or parts[1] not in ("bc", "m1r") or not parts[3].isdigit():
        raise SystemExit(f"not a stage-4 BC / M1 cell id: {cell!r}")
    label, case, draw = {"bc": "BC", "m1r": "M1R"}[parts[1]], parts[2], int(parts[3])
    if cell_id(label, case, ri.JOBS, draw) != cell:
        raise SystemExit(f"not a stage-4 BC / M1 cell id: {cell!r}")
    return label, case, draw


def library_paths():
    return {"fwl_local.py": Path(ri.fwl.__file__), "fresh_local.py": Path(ri.fl.__file__),
            "launch_cell.py": ri.fl.LAUNCHER / "launch_cell.py",
            "guarded_unattended.py": ri.fl.LAUNCHER / "guarded_unattended.py"}


class Driver(ri.Driver):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        self.record["stage_4"] = {
            "protocol": "all8-rerun-2026-12-07/stage-4/PROTOCOL.md", "wrapper_sha256": sha(__file__),
            "ri_local_sha256": sha(ri.__file__), "libraries_sha256": {n: sha(p) for n, p in library_paths().items()},
            "server_area": AREA, "local_stage": str(STAGE), "draw": CURRENT["draw"], "case_table_added": dict(NEW),
            "settings": "Stage I (ri_local) unchanged, as Stage O / U / Z / AI; only ids, areas, the local peer path "
                        "and the case table differ"}


def summarize():
    rows = []
    for path in sorted((STAGE / "cells").glob(f"{PREFIX}-*/fresh.json")):
        rec = json.loads(path.read_text())
        fin = rec.get("final") or {}
        rows.append({"cell": rec["cell"], "host": rec.get("host"), "outcome": rec.get("outcome"),
                     "learning_end": (rec.get("learning") or {}).get("end_offset"),
                     "final_dispatch": fin.get("dispatch_offset"), "final_L": fin.get("prove_limit_seconds"),
                     "final_return": fin.get("end_offset"), "credit": rec.get("credit")})
    return rows


ALL_CELLS = [f"{PREFIX}-{label.lower()}-{case}-{d}" for d in DRAWS for case in CASES for label in ("BC", "M1R")]


def bind_stage_4():
    if ri.STAGE != STAGE or ri.AREA != AREA:
        raise SystemExit(f"ri_local copy resolves STAGE={ri.STAGE} AREA={ri.AREA}, not {STAGE} / {AREA}")
    if "DRIVER_WIDENED" not in CURRENT:
        widen()
        CURRENT["DRIVER_WIDENED"] = True
    ri.cell_id, ri.Driver = cell_id, Driver
    ri.ALL_CELLS = ALL_CELLS
    ri.summarize = summarize


def write_locations(label="M1R", case="add"):
    """Every location the bound chain writes, after binding, for one rendered cell (no ssh, no model)."""
    ri.bind()
    a, lc = ri.fresh_launcher(label, case)
    args = ri.fl.Driver.launcher_args(types.SimpleNamespace(a=a))
    args.boundary = ri.BOUNDARY                                     # as ri_local.render and ri_local.Driver do
    plan = lc.plan(args, "claude")
    ri.configure_final(ri.JOBS)
    out = {"local": {"fresh_cells": str(ri.fl.CELLS), "fresh_lanes": str(ri.fl.LANES), "launcher_runs": str(lc.RUNS),
                     "launcher_lanes": str(lc.RUNS / "lanes"), "launcher_preflight": str(lc.RUNS / "preflight"),
                     "reports": str(STAGE / "reports")},
           "server": {"cell": plan["server_cell"], "mkdir": plan["mkdir"], "finals": f"{FP}/{ri.fl.FINAL_AREA}",
                      "final_tool": a.tool, "launcher_area": f"{FP}/{lc.SERVER_AREA}"},
           "peer": str(lc.PEER), "local_final": str(ri.fl.LOCAL_FINAL)}
    sys.modules.pop("launch_cell", None)
    problems = [f"local {k} {v} outside {STAGE}" for k, v in out["local"].items()
                if not Path(v).resolve().is_relative_to(STAGE)]
    for k in ("cell", "finals", "final_tool", "launcher_area"):
        if not server_path_ok(out["server"][k]):
            problems.append(f"server {k} {out['server'][k]} outside {FP}/{AREA}")
    for word in plan["mkdir"].split():
        if word.startswith("/") and not server_path_ok(word):
            problems.append(f"server mkdir target {word} outside {FP}/{AREA}")
    if not Path(out["peer"]).resolve().is_relative_to(STAGE) or not Path(out["local_final"]).resolve().is_relative_to(STAGE):
        problems.append("peer or local final tool outside stage-4")
    out["problems"] = problems
    return out


def plan_check():
    cells, problems, ok = {}, [], True
    for d in DRAWS:
        CURRENT["draw"] = d
        out = ri.plan_check()                                       # Stage I's checks, all nine cases, stage-4 areas
        cells.update(out["cells"])
        problems += out["problems"]
        ok = ok and out["ok"]
    CURRENT["draw"] = DRAWS[0]
    locs = write_locations()
    checks = {
        "ri_local_byte_identical_copy": sha(ri.__file__) == RI_LOCAL_SHA and Path(ri.__file__).parent == TOOLS,
        "libraries_unchanged": {n: sha(p) for n, p in library_paths().items()} == LIBRARIES,
        "pin_3bccd14": ri.PIN["commit"] == PIN_COMMIT and ri.PIN["worktree"] == PIN_WORKTREE,
        "staged_tools_equal_stage_i": {n: sha(p) for n, p in ri.STAGED.items()} == STAGE_I_TOOLS,
        "case_table": ri.DRIVER == dict(EXISTING, **NEW) and sorted(ri.DRIVER) == sorted(CASES),
        "ids": sorted(cells) == sorted(ALL_CELLS) and len(cells) == 54,
        "area": ri.AREA == AREA and ri.STAGE == STAGE,
        "write_locations_inside_stage_4": not locs["problems"],
        "settings": (ri.JOBS, ri.TOTAL, ri.LEARN, ri.FINAL_CAP, ri.RESERVE, ri.BOUNDARY, ri.SETTINGS["final"])
        == (8, 1800.0, 1300.0, 1800, 25.0, "rf_ram", "cut")}
    problems += [f"stage_4: {k}" for k, v in checks.items() if not v]
    problems += locs["problems"]
    return {"pin": dict(ri.PIN), "cells": cells, "stage_4": checks, "write_locations": locs, "problems": problems,
            "peer_present": (ri.CLIENT / "src" / "civ" / "runner.py").is_file(),
            "ok": ok and all(checks.values()) and not locs["problems"]}


def stage(host):
    """Zero model, zero Jasper: copy the six Stage I tools (Stage AI's server copies) into AREA/tools, read-only, and
    check sha256. Never overwrites a file."""
    src, dst = f"{FP}/{SOURCE_TOOLS_AREA}", f"{FP}/{AREA}/tools"
    assert server_path_ok(dst)
    lines = [f"mkdir -p {dst} {FP}/{AREA}/cells {FP}/{AREA}/finals"]
    for n in STAGE_I_TOOLS:
        lines.append(f"[ -e {dst}/{n} ] || {{ cp -p {src}/{n} {dst}/{n} && chmod a-w {dst}/{n}; }}")
    lines.append(f"cd {dst} && sha256sum " + " ".join(STAGE_I_TOOLS))
    done = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, "; ".join(lines)],
                          capture_output=True, text=True, timeout=120)
    got = {ln.split()[1]: ln.split()[0] for ln in done.stdout.splitlines() if len(ln.split()) == 2}
    return {"host": host, "area": dst, "sha256": got, "ok": got == STAGE_I_TOOLS, "stderr": done.stderr[-500:]}


def preflight(host, cells):
    rows, ok = {}, True
    for cell in cells:
        _, _, draw = parse_cell(cell)
        CURRENT["draw"] = draw
        out = ri.preflight(host, [cell])
        rows.update(out["cells"])
        ok = ok and out["ok"]
    return {"host": host, "cells": rows, "ok": ok}


def run(label, case, host, draw):
    cell = cell_id(label, case, ri.JOBS, draw)
    if (STAGE / "cells" / cell).exists():
        return {"cell": cell, "refused": "cell directory exists (never rerun)"}
    if draw in REPEATS:
        first = cell_id(label, case, ri.JOBS, REPEATS[draw])
        if not (STAGE / "cells" / first).exists() and not (STAGE / "logs" / f"{first}.log").exists():
            return {"cell": cell, "refused": f"draw {draw} only repeats a technically invalid {first} that was attempted"}
        if not (STAGE / "repeat-registered" / cell).exists():
            return {"cell": cell, "refused": f"draw {draw} needs the registration file "
                                             f"stage-4/repeat-registered/{cell}"}
    if {n: sha(p) for n, p in library_paths().items()} != LIBRARIES or sha(ri.__file__) != RI_LOCAL_SHA:
        return {"cell": cell, "refused": "ri_local copy or a frozen library differs from the recorded sha256"}
    locs = write_locations(label, case)
    if locs["problems"]:
        return {"cell": cell, "refused": f"write locations outside stage-4: {locs['problems']}"}
    CURRENT["draw"] = draw
    return ri.run(label, case, host, draw)


def main(argv=None):
    bind_stage_4()
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan-check")
    sub.add_parser("summarize")
    s = sub.add_parser("stage")
    s.add_argument("--host", required=True)
    f = sub.add_parser("preflight")
    f.add_argument("--host", required=True)
    f.add_argument("--cell", action="append", choices=ALL_CELLS, required=True)
    r = sub.add_parser("run")
    r.add_argument("--label", required=True, choices=ri.LABELS)
    r.add_argument("--case", required=True, choices=CASES)
    r.add_argument("--host", required=True)
    r.add_argument("--draw", type=int, required=True, choices=DRAWS + tuple(REPEATS),
                   help="41 | 42 | 43; 51 | 52 | 53 only for a registered technical repeat")
    a = p.parse_args(argv)
    if a.cmd == "run":
        out = run(a.label, a.case, a.host, a.draw)
    elif a.cmd == "plan-check":
        out = plan_check()
    elif a.cmd == "summarize":
        out = summarize()
    elif a.cmd == "stage":
        out = stage(a.host)
    else:
        out = preflight(a.host, a.cell)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    if a.cmd in ("plan-check", "preflight", "stage"):
        return 0 if out["ok"] else 1
    if a.cmd == "run":
        return 3 if out.get("refused") else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
