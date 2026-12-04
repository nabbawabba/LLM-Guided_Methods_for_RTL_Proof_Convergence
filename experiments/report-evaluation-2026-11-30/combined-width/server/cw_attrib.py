#!/usr/bin/env python3
"""combined-width attribution of one cell (zero Jasper, read-only), from the configured clean worktree:

  cd <fp>/<worktree> && PYTHONPATH=.:src python3 -B - --ws <fp> --server-cell <fp>/<area>/<cell> --tools <fp>/<area>/tools < cw_attrib.py

Exit 0 only if there is no problem. Every native run whose script lies in the cell is classified by its path:
  screen  root|child/h-proof-<id>/script.tcl     8 jobs; launch.tcl, manifest, Jasper start/end readback and jg.log
                                                 all 8 (fwwidth); serv_global.revalidate_helper re-derives the direct
                                                 record with no problem and policy.engine_jobs 8
  final   final*/solve/script.tcl                8 jobs, the same fwwidth evidence; exactly one run per final directory
  other   everything else (P0, SST, gates, retry, child SST/gate, BH long continuation, M2 Q=H consumers and loops)
                                                 2 jobs (manifest and launch.tcl), no readback declared
Flows: root and child flow.json declare h_proof_jobs 8 and pass serv_global.checked. Every call.json in the cell names a
scanned run. Per run: kind, jobs evidence, runner elapsed, queue, jg.log engine counters; cpu_seconds null.
`ok` is structural validity; `exercised.exercised_both` additionally needs >= 1 genuine screen and >= 1 genuine final.
"""
import argparse
import json
from pathlib import Path
import sys

SCREEN, FINAL, OTHER = "screen", "final", "other"
WIDTH = {SCREEN: 8, FINAL: 8, OTHER: 2}


def classify(rel):
    parts = Path(rel).parts
    if len(parts) == 3 and parts[0] in ("root", "child") and parts[1].startswith("h-proof-") and parts[2] == "script.tcl":
        return SCREEN
    if len(parts) == 3 and parts[0].startswith("final") and parts[1] == "solve" and parts[2] == "script.tcl":
        return FINAL
    return OTHER


def run_row(run_dir, manifest, rel, fwwidth):
    kind = classify(rel)
    jobs = WIDTH[kind]
    ev = fwwidth.evidence(run_dir, jobs, require_readback=kind != OTHER)
    result = json.loads((Path(run_dir) / "result.json").read_text()) if (Path(run_dir) / "result.json").is_file() else {}
    problems = list(ev["problems"])
    if kind == OTHER and "width_readback" in manifest:
        problems.append("a width readback is declared on a 2-job stage")
    return {"kind": kind, "stage": Path(rel).parent.as_posix(), "run_id": manifest.get("run_id"), "jobs": jobs,
            "manifest_jobs": ev["manifest_jobs"], "launch_jobs": ev["launch_jobs"], "readback": ev["readback"],
            "jg_log_max": ev["jg_log_max"], "use": ev["use"], "outcome": result.get("outcome"),
            "elapsed_seconds": result.get("elapsed_seconds"), "queue_seconds": manifest.get("queue_seconds"),
            "cpu_seconds": None, "problems": problems}


def exercised(runs, structurally_ok):
    """Whether both knobs were actually exercised: at least one genuine 8-job screen AND one genuine 8-job final
    (completed, clean width evidence). A valid cell without either (no screen reached, no final launched or a
    final skipped for time) is structurally valid but NOT an exercised 8+8 pair; it is reported, never rerolled."""
    genuine = {k: sum(1 for r in runs if r["kind"] == k and r["outcome"] == "completed" and not r["problems"])
               for k in (SCREEN, FINAL)}
    return {"genuine_screen_runs": genuine[SCREEN], "genuine_final_runs": genuine[FINAL],
            "structurally_valid": bool(structurally_ok),
            "exercised_both": bool(structurally_ok) and genuine[SCREEN] >= 1 and genuine[FINAL] >= 1}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--ws", required=True, type=Path)
    p.add_argument("--server-cell", required=True, type=Path)
    p.add_argument("--tools", required=True, type=Path)
    a = p.parse_args(argv)
    sys.path.insert(0, str(a.tools))
    import fwwidth
    from civ import serv_global as sg
    ws, cell = a.ws.resolve(), a.server_cell.resolve()
    report = {"cell": str(cell), "widths": WIDTH, "flows": {}, "runs": [], "problems": []}
    problems, api, jobs_of = report["problems"], sg.request_api(), {}
    try:
        for name in ("root", "child"):
            d = cell / name
            if not (d / "flow.json").is_file():
                if name == "root":
                    problems.append("no root flow.json")
                continue
            record, job = sg.checked(d, api)
            jobs_of[name] = job
            report["flows"][name] = {"declared": record.get(sg.H_PROOF_JOBS_KEY), "h_jobs": sg.h_jobs(record)}
            if report["flows"][name] != {"declared": 8, "h_jobs": 8}:
                problems.append(f"{name} flow.json does not declare the 8-job screen: {report['flows'][name]}")
        since = (cell / "root" / "flow.json").stat().st_mtime - 5
        for run_dir in sorted((ws / "artifacts" / "runs").iterdir()):
            if run_dir.stat().st_mtime < since or not (run_dir / "manifest.json").is_file():
                continue
            manifest = json.loads((run_dir / "manifest.json").read_text())
            script = Path(str(manifest.get("script", ""))).resolve()
            if not script.is_relative_to(cell):
                continue
            row = run_row(run_dir, manifest, script.relative_to(cell), fwwidth)
            if row["kind"] == SCREEN:
                run, cid = script.relative_to(cell).parts[0], script.parent.name[len("h-proof-"):]
                d = (sg.revalidate_helper(jobs_of[run], str(ws), str(cell / run), cid, api) or {}).get("direct") or {}
                row.update(verdict=d.get("verdict"), policy=d.get("policy"))
                if d.get("problems") or (d.get("policy") or {}).get("engine_jobs") != 8 or d.get("run_id") != row["run_id"]:
                    row["problems"].append(f"direct record {d.get('run_id')} problems {d.get('problems')} policy {d.get('policy')}")
            report["runs"].append(row)
            problems += [f"{row['stage']} {row['run_id']}: {x}" for x in row["problems"]]
        finals = {}
        for r in report["runs"]:
            if r["kind"] == FINAL:
                finals[r["stage"]] = finals.get(r["stage"], 0) + 1
        problems += [f"{s}: {n} final runs, expected 1" for s, n in finals.items() if n != 1]
        seen = {r["run_id"] for r in report["runs"]}
        for call in sorted(cell.rglob("call.json")):
            if json.loads(call.read_text()).get("run_id") not in seen:
                problems.append(f"{call.relative_to(cell)} names a run outside the scan")
        report["counts"] = {k: sum(r["kind"] == k for r in report["runs"]) for k in WIDTH}
    except Exception as exc:                         # any refusal is a failed attribution, never a pass
        problems.append(f"{type(exc).__name__}: {exc}")
    report["ok"] = not problems
    report["exercised"] = exercised(report["runs"], report["ok"])
    print(json.dumps(report, indent=1, sort_keys=True, default=str))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
