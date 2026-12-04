#!/usr/bin/env python3
"""Width attribution of one Stage I local cell (zero Jasper, read only): fresh-width fw_attrib, staged unchanged
beside this file, with the Stage I final layout and learning width.

  python3 -B lfi_attrib.py --ws $WS --cell $WS/<area>/cells/<cell> --finals $WS/<area>/finals --jobs 8

Required: every native call whose script lies under the cell is learning and ran at --learning-jobs (default: --jobs);
the cell has exactly ONE final directory <finals>/<cell>-<cut|connected|both>-<digits>s, whose `cut` and/or
`connected` part each hold exactly one run at --jobs with launch.tcl, Jasper's readback and jg.log agreeing.
Exit 0 attributed, 1 not.
"""
import argparse
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fw_attrib  # noqa: E402

PARTS = ("cut", "connected")


def rows_for(runs_root, cell, finals_root):
    cell, finals_root = Path(cell).resolve(), Path(finals_root).resolve()
    learning = fw_attrib.scan(runs_root, cell)
    own = re.compile(re.escape(cell.name) + r"-(cut|connected|both)-\d+s")
    finals, problems = [], []
    for r in fw_attrib.scan(runs_root, finals_root):
        parts = Path(r["script"]).relative_to(finals_root).parts
        if not own.fullmatch(parts[0]):
            continue
        if len(parts) != 3 or parts[1] not in PARTS:
            problems.append(f"final run {r['run_id']} is not under <final>/cut or <final>/connected")
            continue
        finals.append(dict(r, final_dir=f"{parts[0]}/{parts[1]}"))
    return learning, finals, problems


def attribute(learning, finals, jobs, learning_jobs, problems=()):
    stray = [r["run_id"] for r in learning if r["final_dir"] is not None]
    out = fw_attrib.attribute([dict(r, final_dir=None) for r in learning] + finals, jobs, learning_jobs)
    out["problems"] += list(problems)
    if stray:
        out["problems"].append(f"runs under a final-named directory inside the cell: {stray}")
    tops = {f["final_dir"].split("/")[0] for f in finals}
    if len(tops) != 1:
        out["problems"].append(f"{len(tops)} final directories for this cell (need 1)")
    out["attributed"] = not out["problems"]
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--ws", required=True)
    p.add_argument("--cell", required=True)
    p.add_argument("--finals", required=True)
    p.add_argument("--jobs", type=int, required=True, choices=(2, 4, 8))
    p.add_argument("--learning-jobs", type=int)
    a = p.parse_args(argv)
    learning, finals, problems = rows_for(Path(a.ws) / "artifacts" / "runs", a.cell, a.finals)
    out = attribute(learning, finals, a.jobs, a.learning_jobs or a.jobs, problems)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    return 0 if out["attributed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
