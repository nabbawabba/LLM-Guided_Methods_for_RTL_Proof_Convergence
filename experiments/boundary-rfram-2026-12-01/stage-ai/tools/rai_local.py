#!/usr/bin/env python3
"""Stage AI: the third fresh draw of BC and M1R on the whole-`rf_ram` boundary, nine cases, with exactly the settings
of every earlier BC / M1 draw of the main table (Stage I and O for add xori srai jalr sw bge; Stage U and Z for andi sb
slt). A process-local wrapper around the Stage I launcher stage-i/tools/ri_local.py, imported UNCHANGED (sha256
eac5f665..., the bytes that ro_local.py and ru_local.py also wrap), in the Stage O / Stage U pattern. It changes only:

  1. case table: ri_local.DRIVER gains andi -> rd, sb -> pc, slt -> rd, exactly Stage U's widen() (the six existing
     entries are checked unchanged);
  2. cell ids: rai-<bc|m1r>-<case>-<3|4>. Draw 3 is the registered third draw; 4 exists only for the one technical
     repeat of an invalid -3 that the operator registers (refused unless -3 was attempted);
  3. local areas: stage-ai/{cells,lanes,runs,reports}; server area artifacts/boundary-rfram-20261201/stage-ai/{cells,
     finals,tools}, whose tools/ holds byte-identical read-only copies of the six Stage I staged tools (`stage` copies
     them from stage-u/tools on the server and checks sha256; plan-check checks the local ones);
  4. the cell record gets a `stage_ai` block (protocol, wrapper / ri_local sha256, areas, draw, case table).
Everything else is ri_local's, by reference: pin 3bccd14 (worktree rfram-stagei-3bccd14), client stage-i/client,
boundary rf_ram, --enable-prev, start --engine-jobs 8, final --final cut at 8, clock 1800 / learn 1300 / final cap
1800 / reserve 25, arms (BC: 2 C rounds x 3; M1R: + --enable-m1 --residual-depth 3), turn caps BC 2 / M1R 4,
claude-opus-5-5 high, load gate, lanes, credit rule.

  python3 -B rai_local.py plan-check                         # zero model, zero ssh
  python3 -B rai_local.py stage --host eda-X                 # zero model: copy + sha-check the six server tools
  python3 -B rai_local.py preflight --host eda-X [--cell rai-bc-add-3 ...]     # zero model (ssh probe, claude --version)
  python3 -B rai_local.py run --label BC|M1R --case <case> --host eda-X [--draw 4]   # MODEL CALLS
  python3 -B rai_local.py summarize
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent                                                # boundary-rfram-2026-12-01/stage-ai
RI_TOOLS = STAGE.parent / "stage-i" / "tools"
sys.dont_write_bytecode = True
sys.path.insert(0, str(RI_TOOLS))
import ri_local as ri  # noqa: E402

AREA = "artifacts/boundary-rfram-20261201/stage-ai"
SOURCE_TOOLS_AREA = "artifacts/boundary-rfram-20261201/stage-u/tools"   # Stage U's staged copies (= Stage I/O bytes)
RI_LOCAL_SHA = "eac5f665177005f443b63885c1887b85dc2de2cbea2e208fb77cf9a331d4ba91"
PIN_COMMIT = "3bccd143a0154657d0510c9b77162667749428d4"
STAGE_I_TOOLS = {
    "fw_attrib.py": "0fdf2a9b660d9557a6880259a73739f3e3c355f7906f3374a986964a5f3bc53f",
    "fwwidth.py": "67ee17bc8b6bec2b3c4033ade0ca224d3f296af1ffaadcaf15e09e700c8087d0",
    "lfi_attrib.py": "098044464487192d3e0d669741b0af39f7f172e92c6f2c4ab94d819ae3c0f73f",
    "lfs_i.py": "752460b140d5edf0efe391402ed8b872afccee71cc12a6b6fc432edd737ab0f8",
    "lfs_w8.py": "a316fcae1154173d1ebcfa86e43716eb382deb18fdfc025f8befbb8c9f1bfe25",
    "sessiontime.py": "44175753a82f670c9ce765abef5cda9f03aa1dd783110dc3b0d69d29f0357cb7"}
EXISTING = {"add": "rd", "xori": "rd", "srai": "rd", "bge": "pc", "jalr": "pc", "sw": "pc"}
NEW = {"andi": "rd", "sb": "pc", "slt": "rd"}                       # Stage U's widen(), unchanged
CASES = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
DRAW_MAIN, DRAW_REPEAT = 3, 4
DRAW = {"draw": DRAW_MAIN}
PREFIX = "rai"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


def widen():
    if {k: ri.DRIVER[k] for k in EXISTING if k in ri.DRIVER} != EXISTING:
        raise SystemExit("ri_local.DRIVER's six entries are not the frozen ones")
    for k, v in NEW.items():
        if ri.DRIVER.get(k, v) != v:
            raise SystemExit(f"ri_local.DRIVER already maps {k} to {ri.DRIVER[k]!r}")
        ri.DRIVER[k] = v


def cell_id(label, case, width=ri.JOBS, draw=DRAW_MAIN):
    if label not in ri.LABELS or case not in ri.DRIVER or width != ri.JOBS or draw not in (DRAW_MAIN, DRAW_REPEAT):
        raise SystemExit("cell is rai-<bc|m1r>-<case>-<3|4> (-4 only for a registered technical repeat)")
    return f"{PREFIX}-{label.lower()}-{case}-{draw}"


class Driver(ri.Driver):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        self.record["stage_ai"] = {
            "protocol": "boundary-rfram-2026-12-01/stage-ai/PROTOCOL.md", "wrapper_sha256": sha(__file__),
            "ri_local_sha256": sha(ri.__file__), "server_area": AREA, "local_stage": str(STAGE),
            "draw": DRAW["draw"], "case_table_added": dict(NEW),
            "settings": "Stage I (ri_local) unchanged, as Stage O / U / Z; only ids, areas and the case table differ"}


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


ALL_CELLS = [f"{PREFIX}-{label.lower()}-{case}-{DRAW_MAIN}" for case in CASES for label in ri.LABELS]


def bind_stage_ai():
    widen()
    ri.STAGE, ri.AREA = STAGE, AREA
    ri.cell_id, ri.Driver = cell_id, Driver
    ri.ALL_CELLS = ALL_CELLS
    ri.summarize = summarize


def plan_check():
    out = ri.plan_check()                                           # Stage I's checks, all nine cases, Stage AI areas
    out["stage_ai"] = checks = {
        "ri_local_unchanged": sha(ri.__file__) == RI_LOCAL_SHA,
        "pin_3bccd14": ri.PIN["commit"] == PIN_COMMIT and ri.PIN["worktree"] == "worktrees/rfram-stagei-3bccd14",
        "staged_tools_equal_stage_i": {n: sha(p) for n, p in ri.STAGED.items()} == STAGE_I_TOOLS,
        "case_table": ri.DRIVER == dict(EXISTING, **NEW) and sorted(ri.DRIVER) == sorted(CASES),
        "ids": sorted(out["cells"]) == sorted(ALL_CELLS),
        "area": ri.AREA == AREA and ri.STAGE == STAGE,
        "settings": (ri.JOBS, ri.TOTAL, ri.LEARN, ri.FINAL_CAP, ri.RESERVE, ri.BOUNDARY, ri.SETTINGS["final"])
        == (8, 1800.0, 1300.0, 1800, 25.0, "rf_ram", "cut")}
    out["problems"] += [f"stage_ai: {k}" for k, ok in checks.items() if not ok]
    out["ok"] = out["ok"] and all(checks.values())
    return out


def stage(host):
    """Zero model, zero Jasper: copy the six Stage I tools (Stage U's server copies) into AREA/tools, read-only, and
    check sha256. Never overwrites a differing file."""
    src, dst = f"{ri.fwl.WS}/{SOURCE_TOOLS_AREA}", f"{ri.fwl.WS}/{AREA}/tools"
    lines = [f"mkdir -p {dst} {ri.fwl.WS}/{AREA}/cells {ri.fwl.WS}/{AREA}/finals"]
    for n in STAGE_I_TOOLS:
        lines.append(f"[ -e {dst}/{n} ] || {{ cp -p {src}/{n} {dst}/{n} && chmod a-w {dst}/{n}; }}")
    lines.append(f"cd {dst} && sha256sum " + " ".join(STAGE_I_TOOLS))
    done = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, "; ".join(lines)],
                          capture_output=True, text=True, timeout=120)
    got = {ln.split()[1]: ln.split()[0] for ln in done.stdout.splitlines() if len(ln.split()) == 2}
    ok = got == STAGE_I_TOOLS
    return {"host": host, "area": f"{ri.fwl.WS}/{AREA}/tools", "sha256": got, "ok": ok,
            "stderr": done.stderr[-500:]}


def run(label, case, host, draw):
    cell = cell_id(label, case, ri.JOBS, draw)
    if (STAGE / "cells" / cell).exists():
        return {"cell": cell, "refused": "cell directory exists (never rerun)"}
    if draw == DRAW_REPEAT:
        first = cell_id(label, case, ri.JOBS, DRAW_MAIN)
        if not (STAGE / "cells" / first).exists() and not (STAGE / "logs" / f"{first}.log").exists():
            return {"cell": cell, "refused": "draw 4 only repeats a technically invalid draw-3 cell that was attempted"}
        if not (STAGE / "repeat-registered" / cell).exists():
            return {"cell": cell, "refused": f"draw 4 needs the registration file stage-ai/repeat-registered/{cell}"}
    DRAW["draw"] = draw
    return ri.run(label, case, host, draw)


def main(argv=None):
    bind_stage_ai()
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan-check")
    sub.add_parser("summarize")
    s = sub.add_parser("stage")
    s.add_argument("--host", required=True)
    f = sub.add_parser("preflight")
    f.add_argument("--host", required=True)
    f.add_argument("--cell", action="append", choices=ALL_CELLS)   # draw-3 ids only (as Stage U: a repeat runs without it)
    r = sub.add_parser("run")
    r.add_argument("--label", required=True, choices=ri.LABELS)
    r.add_argument("--case", required=True, choices=CASES)
    r.add_argument("--host", required=True)
    r.add_argument("--draw", type=int, default=DRAW_MAIN, choices=(DRAW_MAIN, DRAW_REPEAT),
                   help="4 only for a registered technical repeat")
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
        out = ri.preflight(a.host, a.cell or ALL_CELLS)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    if a.cmd in ("plan-check", "preflight", "stage"):
        return 0 if out["ok"] else 1
    if a.cmd == "run":
        return 3 if out.get("refused") else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
