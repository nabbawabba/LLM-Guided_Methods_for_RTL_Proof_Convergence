#!/usr/bin/env python3
"""Stage 4 width check (server side; read only; zero Jasper, zero model; no civ import; Python 3.9).

    python3 -B s4_width.py --ws $FP --root <dir> [--root <dir> ...] [--jobs 8] [--since 20261208T000000Z]
                           [--min-runs 1] [--expect-run <run_id> ...]

Finds every native run of the global run store ($WS/artifacts/runs/*/manifest.json) whose `script` lies under one of
the roots (for a BC / M1 cell: its server cell and its final directory; for B0: the call's --out directory), and
requires for EACH run:
  * manifest engine_jobs == --jobs;
  * launch.tcl sets `set ::civ::engine_jobs <n>` exactly once, with n == --jobs;
  * every width readback line (width-readback.txt; required when the manifest declares width_readback) == --jobs;
  * every "max engine jobs = <n>" / "auto (max <n>)" in jgproject/jg.log == --jobs.
Also: at least --min-runs runs found, and every --expect-run among them. Any run at another width, or a missing or
unreadable record, is a problem. Prints JSON; exit 0 when there is no problem, 2 otherwise.
--since (UTC, run-id form YYYYMMDDTHHMMSSZ) skips run directories whose id sorts before it (run ids start with their
UTC creation stamp); it only narrows the scan and never hides a run created after the stamp.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

LAUNCH_JOBS = re.compile(r"^set ::civ::engine_jobs (\S+)\s*$", re.M)
READBACK = re.compile(r"^at=(\w+) requested=(\S+) max_jobs=(\S+) max_local_jobs=(\S+)\s*$")
JG_MAX = re.compile(r"max engine jobs\s*=\s*(?:auto\s*\(max\s*(\d+)\)|(\S+))")
RUN_ID_STAMP = re.compile(r"^(\d{8}T\d{6}Z)")


def under(path, roots):
    p = os.path.realpath(path)
    return any(p == r or p.startswith(r.rstrip("/") + "/") for r in roots)


def scan(runs_root, roots, since=None):
    roots = [os.path.realpath(r) for r in roots]
    rows = []
    for name in sorted(os.listdir(runs_root)):
        if since:
            m = RUN_ID_STAMP.match(name)
            if m and m.group(1) < since:
                continue
        mf = os.path.join(runs_root, name, "manifest.json")
        try:
            with open(mf) as f:
                m = json.load(f)
        except (OSError, ValueError):
            continue
        script = str(m.get("script", ""))
        if script and under(script, roots):
            rows.append({"run_dir": os.path.join(runs_root, name), "run_id": m.get("run_id") or name,
                         "script": script, "manifest": m})
    return rows


def evidence(row, jobs):
    d, m, problems = Path(row["run_dir"]), row["manifest"], []
    if m.get("engine_jobs") != jobs:
        problems.append(f"manifest engine_jobs {m.get('engine_jobs')!r} != {jobs}")
    text = (d / "launch.tcl").read_text(errors="replace") if (d / "launch.tcl").is_file() else None
    launch = LAUNCH_JOBS.findall(text or "")
    if text is None:
        problems.append("no launch.tcl")
    elif launch != [str(jobs)]:
        problems.append(f"launch.tcl sets engine jobs {launch} instead of exactly [{jobs}]")
    rb_path = d / "width-readback.txt"
    readback = []
    if rb_path.is_file():
        for line in rb_path.read_text(errors="replace").splitlines():
            mm = READBACK.fullmatch(line.strip())
            if mm:
                readback.append({"at": mm.group(1), "values": mm.groups()[1:]})
        bad = [r for r in readback if any(v != str(jobs) for v in r["values"])]
        if bad:
            problems.append(f"width readback {bad} != {jobs}")
        if m.get("width_readback") and {r["at"] for r in readback} != {"start", "end"}:
            problems.append(f"width readback incomplete: {[r['at'] for r in readback]}")
    elif m.get("width_readback"):
        problems.append("manifest declares width_readback but width-readback.txt is missing")
    jg = d / "jgproject" / "jg.log"
    jg_max = []
    if jg.is_file():
        for a, b in JG_MAX.findall(jg.read_text(errors="replace")):
            jg_max.append(a or b)
        bad = [v for v in jg_max if v.isdigit() and int(v) != jobs]
        if bad:
            problems.append(f"jg.log max engine jobs {jg_max} != {jobs}")
    return {"run_id": row["run_id"], "script": row["script"], "manifest_jobs": m.get("engine_jobs"),
            "launch_jobs": launch, "readback": [r["at"] + "=" + "/".join(r["values"]) for r in readback],
            "jg_log_max": jg_max, "problems": problems}


def check(ws, roots, jobs=8, since=None, min_runs=1, expect=()):
    runs_root = os.path.join(ws, "artifacts", "runs")
    rows = scan(runs_root, roots, since) if os.path.isdir(runs_root) else []
    runs = [evidence(r, jobs) for r in rows]
    problems = [f"{r['run_id']}: {p}" for r in runs for p in r["problems"]]
    if not os.path.isdir(runs_root):
        problems.append(f"no run store {runs_root}")
    if len(runs) < min_runs:
        problems.append(f"{len(runs)} native runs found under the roots (need at least {min_runs})")
    found = {r["run_id"] for r in runs}
    problems += [f"expected run {e} not found under the roots" for e in expect if e not in found]
    widths = {}
    for r in runs:
        widths[str(r["manifest_jobs"])] = widths.get(str(r["manifest_jobs"]), 0) + 1
    return {"jobs": jobs, "roots": list(roots), "since": since, "runs": len(runs), "manifest_widths": widths,
            "evidence": runs, "problems": problems, "ok": not problems}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--ws", required=True)
    p.add_argument("--root", action="append", required=True)
    p.add_argument("--jobs", type=int, default=8)
    p.add_argument("--since")
    p.add_argument("--min-runs", type=int, default=1)
    p.add_argument("--expect-run", action="append", default=[])
    a = p.parse_args(argv)
    out = check(a.ws, a.root, a.jobs, a.since, a.min_runs, a.expect_run)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    return 0 if out["ok"] else 2


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
