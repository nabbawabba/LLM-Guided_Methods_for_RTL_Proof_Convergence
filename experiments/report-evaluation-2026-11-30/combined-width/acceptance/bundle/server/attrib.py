#!/usr/bin/env python3
"""Post-run width attribution of one portable cell (zero Jasper, read-only), from the configured clean worktree:

  cd <fp>/<worktree> && PYTHONPATH=.:src python3 -B - --ws <fp> --server-cell <fp>/<server_area>/<cell> --h-proof-jobs 2|8 < attrib.py

(`portable.py attrib` does exactly this and keeps the output beside the local cell record.) Exit 0 only if there is
no problem.
  flows  root and (if present) child: serv_global.checked; flow.json declares 8 (h_proof_jobs 8) or nothing (2).
  runs   every native run whose manifest script lies inside the cell, and every call.json names one of them.
         direct h-proof (root|child/h-proof-<id>/script.tcl): manifest engine_jobs == the width; at 8 the manifest names
         the readback file and Jasper's own start/end lines read 8 (checked here from the file); at 2 no readback; and
         serv_global.revalidate_helper re-derives the record with no problem and policy.engine_jobs == the width.
         every other run: engine_jobs 2, no readback.
Per run: cap, readback lines, runner elapsed and queue seconds, jg.log engine counters; cpu_seconds is null (the
runner records no CPU; never estimated).
"""
import argparse
import json
from pathlib import Path
import re
import sys

JGLOG = {"max_engine_jobs": re.compile(r"max engine jobs\s*=\s*(\S+)"),
         "engines_started": re.compile(r"engines started\s*:\s*(\d+)"),
         "engine_jobs_started": re.compile(r"engine jobs started\s*:\s*(\d+)")}
READBACK = "width-readback.txt"
DEFAULT = 2


def readback_lines(jobs):
    return [f"at={at} requested={jobs} max_jobs={jobs} max_local_jobs={jobs}" for at in ("start", "end")]


def direct_stage(rel):
    parts = Path(rel).parts
    if len(parts) == 3 and parts[0] in ("root", "child") and parts[1].startswith("h-proof-") and parts[2] == "script.tcl":
        return parts[0], parts[1][len("h-proof-"):]
    return None


def run_row(run_dir, manifest, rel, jobs):
    rb, jg = run_dir / READBACK, run_dir / "jgproject" / "jg.log"
    result = json.loads((run_dir / "result.json").read_bytes()) if (run_dir / "result.json").is_file() else {}
    text = jg.read_text(errors="replace") if jg.is_file() and not jg.is_symlink() else None
    row = {"run_id": manifest.get("run_id"), "stage": Path(rel).parent.as_posix(), "label": manifest.get("label"),
           "engine_jobs": manifest.get("engine_jobs"), "width_readback": manifest.get("width_readback"),
           "readback": rb.read_text().splitlines() if rb.is_file() else None, "outcome": result.get("outcome"),
           "elapsed_seconds": result.get("elapsed_seconds"), "queue_seconds": manifest.get("queue_seconds"),
           "jg_log": None if text is None else {k: rx.findall(text) for k, rx in JGLOG.items()},
           "cpu_seconds": None, "direct": direct_stage(rel), "problems": []}
    want = jobs if row["direct"] else DEFAULT
    if row["engine_jobs"] != want:
        row["problems"].append(f"manifest engine_jobs {row['engine_jobs']} != {want}")
    if row["direct"] and jobs != DEFAULT:
        if row["width_readback"] != READBACK or row["readback"] != readback_lines(jobs):
            row["problems"].append(f"native readback {row['width_readback']}:{row['readback']} is not {readback_lines(jobs)}")
    elif "width_readback" in manifest:
        row["problems"].append("a readback is declared outside a widened direct screen")
    return row


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--ws", required=True, type=Path)
    p.add_argument("--server-cell", required=True, type=Path)
    p.add_argument("--h-proof-jobs", required=True, type=int, choices=(2, 8))
    a = p.parse_args(argv)
    from civ import serv_global as sg
    if not hasattr(sg, "H_PROOF_JOBS_KEY"):
        raise SystemExit("this civ has no direct-screen width feature")
    ws, cell, jobs = a.ws.resolve(), a.server_cell.resolve(), a.h_proof_jobs
    report = {"cell": str(cell), "h_proof_engine_jobs": jobs, "flows": {}, "runs": [], "problems": []}
    problems, api, jobs_of = report["problems"], sg.request_api(), {}
    try:
        for name in ("root", "child"):
            d = cell / name
            if not (d / "flow.json").is_file():
                if name == "root":
                    problems.append("no root flow.json")
                continue
            flow = json.loads((d / "flow.json").read_bytes())
            record, job = sg.checked(d, api)
            row = report["flows"][name] = {"declared": flow.get(sg.H_PROOF_JOBS_KEY), "h_jobs": sg.h_jobs(record)}
            jobs_of[name] = job
            if (sg.H_PROOF_JOBS_KEY in flow) != (jobs != DEFAULT) or row["h_jobs"] != jobs:
                problems.append(f"{name} flow.json declaration {row['declared']!r} is not width {jobs}")
        since = (cell / "root" / "flow.json").stat().st_mtime - 5
        for run_dir in sorted((ws / "artifacts" / "runs").iterdir()):
            if run_dir.stat().st_mtime < since or not (run_dir / "manifest.json").is_file():
                continue
            manifest = json.loads((run_dir / "manifest.json").read_bytes())
            script = Path(str(manifest.get("script", ""))).resolve()
            if not script.is_relative_to(cell):
                continue
            row = run_row(run_dir, manifest, script.relative_to(cell), jobs)
            if row["direct"]:
                run, cid = row["direct"]
                d = (sg.revalidate_helper(jobs_of[run], str(ws), str(cell / run), cid, api) or {}).get("direct") or {}
                row.update(verdict=d.get("verdict"), policy=d.get("policy"))
                if d.get("problems") or (d.get("policy") or {}).get("engine_jobs") != jobs or d.get("run_id") != row["run_id"]:
                    row["problems"].append(f"direct record {d.get('run_id')} problems {d.get('problems')} policy {d.get('policy')}")
            report["runs"].append(row)
            problems += [f"{row['stage']} {row['run_id']}: {x}" for x in row["problems"]]
        seen = {r["run_id"] for r in report["runs"]}
        for call in sorted(cell.rglob("call.json")):
            if json.loads(call.read_bytes()).get("run_id") not in seen:
                problems.append(f"{call.relative_to(cell)} names a run outside the scan")
    except Exception as exc:                         # any refusal is a failed attribution, never a pass
        problems.append(f"{type(exc).__name__}: {exc}")
    report["ok"] = not problems
    print(json.dumps(report, indent=1, sort_keys=True, default=str))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
