#!/usr/bin/env python3
"""Stage U: fresh BC / M1R cells on the whole-`rf_ram` boundary for the NEW instruction cases (andi, sb, slt), with
exactly the Stage I / Stage O settings. A process-local wrapper around the Stage I launcher stage-i/tools/ri_local.py
(imported UNCHANGED, sha256 eac5f665..., the same bytes Stage O wraps), in the Stage O pattern. It changes only:

  1. case table: ri_local.DRIVER gains andi -> rd, sb -> pc, slt -> rd (the six existing entries untouched; the
     driving property of each new case is that of its own class in the six: andi like xori (rd), slt like add (rd),
     sb like sw (pc)); a case is nothing else: the launcher derives case_id serv_insn_<case> and the pinned worktree's
     serv_hierarchy manifest (3bccd14) already holds the three cases;
  2. cell ids: ru-<bc|m1r>-<case>-<1|2> (-2 only for a technical repeat); `run` accepts only the new cases;
  3. local areas: stage-u/{cells,lanes,runs,reports}; server area artifacts/boundary-rfram-20261201/stage-u/{cells,
     finals,tools}, whose tools/ holds byte-identical read-only copies of the six Stage I staged tools;
  4. the cell record gets a `stage_u` block (protocol, wrapper / ri_local sha256, areas, draw, case table).
Everything else is ri_local's (by reference): pin 3bccd14, client stage-i/client, boundary rf_ram, --enable-prev,
start --engine-jobs 8, final --final cut at 8, clock 1800 / learn 1300 / final cap 1800 / reserve 25, arms, turn caps,
model, load gate, lanes, credit rule.

  python3 -B ru_local.py plan-check                      # renders all nine cases; the six existing must equal Stage O's
  python3 -B ru_local.py preflight --host eda-X [--cell ru-bc-andi-1 ...]
  python3 -B ru_local.py run --label BC|M1R --case andi|sb|slt --host eda-X [--draw 2]
  python3 -B ru_local.py summarize
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent                                                # boundary-rfram-2026-12-01/stage-u
RI_TOOLS = STAGE.parent / "stage-i" / "tools"
sys.dont_write_bytecode = True
sys.path.insert(0, str(RI_TOOLS))
import ri_local as ri  # noqa: E402

AREA = "artifacts/boundary-rfram-20261201/stage-u"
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
NEW = {"andi": "rd", "sb": "pc", "slt": "rd"}
DRAW = {"draw": 1}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


def widen():
    """Add the three new entries to ri_local.DRIVER in place; refuse if the six existing ones are not as frozen."""
    if {k: ri.DRIVER[k] for k in EXISTING if k in ri.DRIVER} != EXISTING:
        raise SystemExit("ri_local.DRIVER's six entries are not the frozen ones")
    for k, v in NEW.items():
        if ri.DRIVER.get(k, v) != v:
            raise SystemExit(f"ri_local.DRIVER already maps {k} to {ri.DRIVER[k]!r}")
        ri.DRIVER[k] = v


def cell_id(label, case, width=ri.JOBS, draw=1):
    if label not in ri.LABELS or case not in ri.DRIVER or width != ri.JOBS or draw not in (1, 2):
        raise SystemExit("cell is ru-<bc|m1r>-<case>-<1|2> (-2 only for a technical repeat)")
    return f"ru-{label.lower()}-{case}-{draw}"


class Driver(ri.Driver):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        self.record["stage_u"] = {
            "protocol": "boundary-rfram-2026-12-01/stage-u/PROTOCOL.md", "wrapper_sha256": sha(__file__),
            "ri_local_sha256": sha(ri.__file__), "server_area": AREA, "local_stage": str(STAGE),
            "draw": DRAW["draw"], "case_table_added": dict(NEW),
            "settings": "Stage I (ri_local) unchanged, as Stage O; only ids, areas and the case table differ"}


def summarize():
    rows = []
    for path in sorted((STAGE / "cells").glob("ru-*/fresh.json")):
        rec = json.loads(path.read_text())
        fin = rec.get("final") or {}
        rows.append({"cell": rec["cell"], "host": rec.get("host"), "outcome": rec.get("outcome"),
                     "learning_end": (rec.get("learning") or {}).get("end_offset"),
                     "final_dispatch": fin.get("dispatch_offset"), "final_L": fin.get("prove_limit_seconds"),
                     "final_return": fin.get("end_offset"), "credit": rec.get("credit")})
    return rows


def bind_stage_u():
    widen()
    ri.STAGE, ri.AREA = STAGE, AREA
    ri.cell_id, ri.Driver = cell_id, Driver
    ri.ALL_CELLS = ALL_CELLS
    ri.summarize = summarize


def plan_check():
    out = ri.plan_check()                                           # Stage I's checks, all nine cases, Stage U areas
    out["stage_u"] = checks = {
        "ri_local_unchanged": sha(ri.__file__) == RI_LOCAL_SHA,
        "pin_3bccd14": ri.PIN["commit"] == PIN_COMMIT and ri.PIN["worktree"] == "worktrees/rfram-stagei-3bccd14",
        "staged_tools_equal_stage_i": {n: sha(p) for n, p in ri.STAGED.items()} == STAGE_I_TOOLS,
        "case_table": ri.DRIVER == dict(EXISTING, **NEW),
        "ids": sorted(out["cells"]) == sorted(cell_id(l, c) for c in ri.DRIVER for l in ri.LABELS)
        and all(c.startswith("ru-") for c in out["cells"]),
        "area": ri.AREA == AREA and ri.STAGE == STAGE,
        "settings": (ri.JOBS, ri.TOTAL, ri.LEARN, ri.FINAL_CAP, ri.RESERVE, ri.BOUNDARY, ri.SETTINGS["final"])
        == (8, 1800.0, 1300.0, 1800, 25.0, "rf_ram", "cut")}
    out["problems"] += [f"stage_u: {k}" for k, ok in checks.items() if not ok]
    out["ok"] = out["ok"] and all(checks.values())
    return out


def run(label, case, host, draw):
    if case not in NEW:
        return {"case": case, "refused": "Stage U runs only the new cases (andi, sb, slt)"}
    cell = cell_id(label, case, ri.JOBS, draw)
    if (STAGE / "cells" / cell).exists():
        return {"cell": cell, "refused": "cell directory exists (never rerun)"}
    if draw == 2 and not (STAGE / "cells" / cell_id(label, case, ri.JOBS, 1)).exists() and \
            not (STAGE / "logs" / f"{cell_id(label, case, ri.JOBS, 1)}.log").exists():
        return {"cell": cell, "refused": "draw 2 only repeats a technically invalid draw-1 cell that was attempted"}
    DRAW["draw"] = draw
    return ri.run(label, case, host, draw)


ALL_CELLS = [f"ru-{label.lower()}-{case}-1" for case in NEW for label in ri.LABELS]


def main(argv=None):
    bind_stage_u()
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan-check")
    sub.add_parser("summarize")
    f = sub.add_parser("preflight")
    f.add_argument("--host", required=True)
    f.add_argument("--cell", action="append", choices=ALL_CELLS)
    r = sub.add_parser("run")
    r.add_argument("--label", required=True, choices=ri.LABELS)
    r.add_argument("--case", required=True, choices=sorted(NEW))
    r.add_argument("--host", required=True)
    r.add_argument("--draw", type=int, default=1, choices=(1, 2), help="2 only for a technical repeat")
    a = p.parse_args(argv)
    if a.cmd == "run":
        out = run(a.label, a.case, a.host, a.draw)
    elif a.cmd == "plan-check":
        out = plan_check()
    elif a.cmd == "summarize":
        out = summarize()
    else:
        out = ri.preflight(a.host, a.cell or ALL_CELLS)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    if a.cmd in ("plan-check", "preflight"):
        return 0 if out["ok"] else 1
    if a.cmd == "run":
        return 3 if out.get("refused") else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
