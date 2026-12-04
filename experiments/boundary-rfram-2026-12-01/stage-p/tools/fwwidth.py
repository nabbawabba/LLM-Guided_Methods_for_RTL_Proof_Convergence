"""Width evidence of one native run (fresh-width lane): manifest, the runner's actual launch.tcl, Jasper's own readback
and jg.log must all agree with the requested engine jobs. Pure file reads; no civ import, no native call.

The readback lines are written by the feature-pin runner when run(..., width_readback=True):
    at=start requested=8 max_jobs=8 max_local_jobs=8      (after civ::limits, before the script)
    at=end requested=8 max_jobs=8 max_local_jobs=8        (after the script returned without error)
"""
import json
from pathlib import Path
import re

READBACK_FILE = "width-readback.txt"
LAUNCH_JOBS = re.compile(r"^set ::civ::engine_jobs (\S+)$", re.M)
READBACK_LINE = re.compile(r"^at=(\w+) requested=(\S+) max_jobs=(\S+) max_local_jobs=(\S+)$")
JGLOG_MAX = re.compile(r"max engine jobs\s*=\s*(\S+)")
ENGINES = re.compile(r"engines started\s*:\s*(\d+)")              # use, reported beside permission
ENGINE_JOBS = re.compile(r"engine jobs started\s*:\s*(\d+)")


def readback(run_dir):
    path = Path(run_dir) / READBACK_FILE
    if not path.is_file():
        return None
    out = {}
    for line in path.read_text(errors="replace").splitlines():
        m = READBACK_LINE.fullmatch(line.strip())
        if m:
            out.setdefault(m.group(1), []).append({"requested": m.group(2), "max_jobs": m.group(3),
                                                    "max_local_jobs": m.group(4)})
    return out


def evidence(run_dir, jobs, require_readback=True):
    """{manifest_jobs, launch_jobs, readback, jg_log_max, problems} for one run directory."""
    run_dir = Path(run_dir)
    problems = []
    try:
        manifest = json.loads((run_dir / "manifest.json").read_text())
    except (OSError, ValueError) as exc:
        manifest = {}
        problems.append(f"manifest unreadable: {exc}")
    if manifest.get("engine_jobs") != jobs:
        problems.append(f"manifest engine_jobs {manifest.get('engine_jobs')!r} != {jobs}")
    launch = run_dir / "launch.tcl"
    text = launch.read_text(errors="replace") if launch.is_file() else ""
    launch_jobs = LAUNCH_JOBS.findall(text)
    if launch_jobs != [str(jobs)] or "civ::limits" not in text.splitlines():
        problems.append(f"launch.tcl sets engine jobs {launch_jobs} (and civ::limits) instead of exactly [{jobs}]")
    back = readback(run_dir)
    if require_readback:
        if back is None:
            problems.append(f"no {READBACK_FILE}")
        else:
            for at in ("start", "end"):
                rows = back.get(at) or []
                if len(rows) != 1:
                    problems.append(f"{len(rows)} {at} readbacks")
                elif rows[0] != {"requested": str(jobs), "max_jobs": str(jobs), "max_local_jobs": str(jobs)}:
                    problems.append(f"{at} readback {rows[0]} != {jobs}")
    jg = run_dir / "jgproject" / "jg.log"
    log = jg.read_text(errors="replace") if jg.is_file() else ""
    jg_max = JGLOG_MAX.findall(log)
    if any(v.isdigit() and int(v) != jobs for v in jg_max):
        problems.append(f"jg.log max engine jobs {jg_max} != {jobs}")
    return {"jobs": jobs, "manifest_jobs": manifest.get("engine_jobs"), "launch_jobs": launch_jobs,
            "readback": back, "jg_log_max": jg_max, "problems": problems,
            "use": {"engines_started": ENGINES.findall(log), "engine_jobs_started": ENGINE_JOBS.findall(log)}}


def problems(run_dir, jobs, require_readback=True):
    return evidence(run_dir, jobs, require_readback)["problems"]
