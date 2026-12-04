#!/usr/bin/env python3
"""Width attribution of one fresh LOCAL (BC/M1R) cell (zero Jasper, read only). fresh-width tools/fw_attrib.py,
reused unchanged (staged beside this file), plus the second root that local cells need: their one original final
lives OUTSIDE the cell, at <finals root>/<cell>-<L>s/solve/script.tcl (fresh_local / final_solve --out-area).

  python3 -B lfw_attrib.py --ws $WS --cell $WS/<area>/cells/<cell> --finals $WS/<area>/finals --final-jobs 8

Required: every native call whose script lies under the cell is learning and ran at 2 (manifest and launch.tcl);
the cell has exactly ONE final, under <finals>/<cell>-<digits>s, at the final width with launch.tcl, Jasper's
readback and jg.log agreeing; no other run of that final directory exists. Exit 0 attributed, 1 not.
"""
import argparse
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))                       # staged: fw_attrib/fwwidth beside
_LOCAL_FW = Path(__file__).resolve().parents[2] / "fresh-width" / "tools"       # local checkout: the sibling lane
if not (Path(__file__).resolve().parent / "fw_attrib.py").exists() and _LOCAL_FW.is_dir():
    sys.path.insert(1, str(_LOCAL_FW))
import fw_attrib  # noqa: E402


def rows_for(runs_root, cell, finals_root):
    cell, finals_root = Path(cell).resolve(), Path(finals_root).resolve()
    learning = fw_attrib.scan(runs_root, cell)
    own = re.compile(re.escape(cell.name) + r"-\d+s")
    finals = []
    for r in fw_attrib.scan(runs_root, finals_root):
        top = Path(r["script"]).relative_to(finals_root).parts[0]
        if own.fullmatch(top):
            finals.append(dict(r, final_dir=top))
    return learning, finals


def attribute(learning, finals, final_jobs, learning_jobs=2):
    stray = [r["run_id"] for r in learning if r["final_dir"] is not None]
    out = fw_attrib.attribute([dict(r, final_dir=None) for r in learning] + finals, final_jobs, learning_jobs)
    if stray:
        out["problems"].append(f"runs under a final-named directory inside the cell: {stray}")
    if len({f["final_dir"] for f in finals}) != 1:
        out["problems"].append(f"{len({f['final_dir'] for f in finals})} final directories for this cell (need 1)")
    out["attributed"] = not out["problems"]
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--ws", required=True)
    p.add_argument("--cell", required=True)
    p.add_argument("--finals", required=True)
    p.add_argument("--final-jobs", type=int, required=True, choices=(2, 8))
    p.add_argument("--learning-jobs", type=int, default=2)
    a = p.parse_args(argv)
    learning, finals = rows_for(Path(a.ws) / "artifacts" / "runs", a.cell, a.finals)
    out = attribute(learning, finals, a.final_jobs, a.learning_jobs)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    return 0 if out["attributed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
