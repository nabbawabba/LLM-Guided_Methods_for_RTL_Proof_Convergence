#!/usr/bin/env python3
"""Width attribution of one fresh BH/M2 cell (zero Jasper, read only).

  python3 -B fw_attrib.py --ws $WS --cell $WS/<area>/cells/<cell> --final-jobs 8 [--learning-jobs 2]

Every native call of the cell is found from the run log itself: each $WS/artifacts/runs/*/manifest.json whose
`script` lies under the server cell. A call is a FINAL when its script lies under a directory named `final` or
`final-<branch>`; every other call is learning. Required: every learning call ran at the learning width (manifest and
launch.tcl); every final ran at the final width with launch.tcl, Jasper's readback and jg.log agreeing; at most one
final per final directory. So a W = 8 cell can never hide an earlier or extra 2-job final, and a W = 2 cell is the
same procedure with W = 2. Exit 0 attributed, 1 not.
"""
import argparse
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fwwidth  # noqa: E402

FINAL_DIR = re.compile(r"final(-[A-Za-z0-9_]+)?")


def scan(runs_root, cell):
    cell = Path(cell).resolve()
    rows = []
    for manifest in sorted(Path(runs_root).glob("*/manifest.json")):
        try:
            m = json.loads(manifest.read_text())
            script = Path(str(m.get("script", ""))).resolve()
        except (OSError, ValueError):
            continue
        if not script.is_relative_to(cell):
            continue
        parts = script.relative_to(cell).parts[:-1]
        final_dirs = [p for p in parts if FINAL_DIR.fullmatch(p)]
        rows.append({"run_dir": str(manifest.parent), "run_id": m.get("run_id"), "label": m.get("label"),
                     "script": str(script), "engine_jobs": m.get("engine_jobs"), "created_utc": m.get("created_utc"),
                     "final_dir": "/".join(parts[:parts.index(final_dirs[0]) + 1]) if final_dirs else None})
    return rows


def attribute(rows, final_jobs, learning_jobs=2):
    problems, finals, learning = [], [], []
    for r in rows:
        if r["final_dir"] is None:
            ev = fwwidth.evidence(r["run_dir"], learning_jobs, require_readback=False)
            learning.append(dict(r, problems=ev["problems"]))
            problems += [f"learning {r['run_id']}: {p}" for p in ev["problems"]]
        else:
            ev = fwwidth.evidence(r["run_dir"], final_jobs)
            finals.append(dict(r, width=ev))
            problems += [f"final {r['run_id']}: {p}" for p in ev["problems"]]
    per_dir = {}
    for f in finals:
        per_dir.setdefault(f["final_dir"], []).append(f["run_id"])
    problems += [f"{d}: {len(ids)} final runs" for d, ids in per_dir.items() if len(ids) != 1]
    first_final = min((f["created_utc"] or "" for f in finals), default=None)
    after = [r["run_id"] for r in learning if first_final is not None and (r["created_utc"] or "") > first_final]
    return {"final_jobs": final_jobs, "learning_jobs": learning_jobs, "learning_calls": len(learning),
            "learning_calls_after_first_final": after,          # informational: a branch may continue after another's final
            "finals": [{k: f[k] for k in ("run_id", "final_dir", "engine_jobs", "label")} for f in finals],
            "final_width_evidence": {f["run_id"]: f["width"] for f in finals},
            "problems": problems, "attributed": not problems}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--ws", required=True)
    p.add_argument("--cell", required=True)
    p.add_argument("--final-jobs", type=int, required=True, choices=(2, 8))
    p.add_argument("--learning-jobs", type=int, default=2)
    a = p.parse_args(argv)
    out = attribute(scan(Path(a.ws) / "artifacts" / "runs", a.cell), a.final_jobs, a.learning_jobs)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    return 0 if out["attributed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
