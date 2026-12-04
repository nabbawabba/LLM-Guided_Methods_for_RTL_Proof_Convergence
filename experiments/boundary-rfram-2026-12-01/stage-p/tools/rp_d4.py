#!/usr/bin/env python3
"""Stage P technical-repeat wrapper for the M2-con side (PROTOCOL.md amendment 2026-12-02 03:00 PST): rp_con.py and
rp_m2c2.py UNCHANGED, with draw 4 allowed for xori only (the single registered repeat xori-4). In this process only:
rp_con.DRAWS = (1, 2, 3, 4); rp_con.cell_id refuses draw 4 for any other case; rp_con.global_paths reads
tools-global/roster-d4.json. The m2c subcommand is rp_m2c2's v2 waiter.

  python3 -B rp_d4.py preflight|learn|final-check|audit --case xori --draw 4 [--host eda-N]
  python3 -B rp_d4.py m2c --case xori --draw 4 --host eda-N
"""
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import rp_con  # noqa: E402
import rp_m2c2  # noqa: E402

CASE, DRAW = "xori", 4
_cell_id, _global_paths = rp_con.cell_id, rp_con.global_paths


def cell_id(label, case, width=rp_con.ri.JOBS, draw=1):
    if draw == DRAW and case != CASE:
        raise SystemExit(f"draw {DRAW} exists only for {CASE} (the registered technical repeat)")
    return _cell_id(label, case, width, draw)


def global_paths(case, draw):
    if draw != DRAW:
        return _global_paths(case, draw)
    roster = json.loads((rp_con.GT / "roster-d4.json").read_text())
    e = roster["cells"][f"{case}-{draw}"]
    if e["cell"] != f"rp-g-{case}-{draw}" or e["case"] != case:
        raise SystemExit("roster entry is not this case-draw")
    root = rp_con.GT / "roots" / f"{case}-{draw}"
    return root, root / "client" / "cells" / e["cell"], f"{rp_con.fwl.WS}/{e['server_area']}/{e['cell']}", e["cell"]


def bind():
    rp_con.DRAWS = (1, 2, 3, 4)
    rp_con.cell_id, rp_con.global_paths = cell_id, global_paths


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not (len(argv) > 4 and "--case" in argv and argv[argv.index("--case") + 1] == CASE and "--draw" in argv
            and argv[argv.index("--draw") + 1] == str(DRAW)):
        print(json.dumps({"refused": [f"rp_d4.py is only for --case {CASE} --draw {DRAW}"]}, indent=1))
        return 2
    bind()
    if argv[0] == "m2c":
        return rp_m2c2.main(argv)
    return rp_con.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
