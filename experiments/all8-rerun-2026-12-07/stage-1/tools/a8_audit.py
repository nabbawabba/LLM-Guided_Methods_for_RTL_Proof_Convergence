#!/usr/bin/env python3
"""All-8 width audit (zero Jasper, read-only on the server). A cell is valid only if this audit returns ok: true.

  python3 -B a8_audit.py --host eda-N --server-cell <abs server dir> [--server-cell ...] [--out audit.json]

For each given server directory (a BH global cell, an M3 learner cell, an M3 final directory, ...), on the server:
  runs     every native run that belongs to it: (a) every run id named in any JSON file under the directory, and
           (b) every run directory in <fp>/artifacts/runs created after the directory whose manifest `script` lies
           under it (so a run that crashed before its record was written is still found)
  width    manifest engine_jobs == 8 for EVERY run; where the manifest declares a width readback, the readback file
           must read `at=start requested=8 max_jobs=8 max_local_jobs=8` and the same `at=end`; a run outside a job's
           phases/ directory (serv_global stages, direct / long / premise H proofs, finals, cut finals) must declare
           one. jg.log `max engine jobs` / `engine jobs started` are reported as seen.
  records  every flow.json under the directory declares consumer_jobs 8 and h_proof_jobs 8; every job.json declares
           engine_jobs 8 (a learner job.json is checked the same way).
Any run at 2 (or any width other than 8), any missing manifest or readback, or a record without the declaration makes
ok false and is listed in `problems`. Exit 0 only when ok.

Usable by the other all-8 stages: import a8_audit; a8_audit.audit([dirs], host) -> dict.
"""
import argparse
import json
import os
import shlex
import subprocess
import sys

try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
WIDTH = 8

REMOTE = r'''
import json, os, re, sys
from pathlib import Path
FP, WIDTH, dirs = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
RUNS = Path(FP) / "artifacts" / "runs"
RID = re.compile(r"\b(\d{8}T\d{6}Z-[A-Za-z0-9_.-]+-[0-9a-f]{12})\b")
JG = {"max_engine_jobs": re.compile(r"max engine jobs\s*=\s*(\S+)"),
      "engine_jobs_started": re.compile(r"engine jobs started\s*:\s*(\d+)")}
want_rb = [f"at={at} requested={WIDTH} max_jobs={WIDTH} max_local_jobs={WIDTH}" for at in ("start", "end")]
report = {"dirs": {}, "runs": [], "records": [], "problems": []}
ids = {}
for d in dirs:
    d = Path(d)
    if not d.is_dir():
        report["problems"].append(f"{d}: not a directory")
        continue
    files = [p for p in d.rglob("*.json") if p.is_file()]
    n0 = len(ids)
    for p in files:
        try:
            text = p.read_text(errors="replace")
        except OSError:
            continue
        for m in RID.finditer(text):
            ids.setdefault(m.group(1), str(d))
        if p.name in ("flow.json", "job.json"):
            try:
                rec = json.loads(text)
            except ValueError:
                report["problems"].append(f"{p}: unreadable"); continue
            row = {"file": str(p)}
            if p.name == "flow.json":
                row.update(consumer_jobs=rec.get("consumer_jobs"), h_proof_jobs=rec.get("h_proof_jobs"))
                if rec.get("consumer_jobs") != WIDTH or rec.get("h_proof_jobs") != WIDTH:
                    report["problems"].append(f"{p}: consumer_jobs {rec.get('consumer_jobs')!r}, "
                                              f"h_proof_jobs {rec.get('h_proof_jobs')!r} (want {WIDTH}, {WIDTH})")
            else:
                row.update(engine_jobs=rec.get("engine_jobs"))
                if rec.get("engine_jobs") != WIDTH:
                    report["problems"].append(f"{p}: job engine_jobs {rec.get('engine_jobs')!r} (want {WIDTH})")
            report["records"].append(row)
    # runs created after the directory whose script lies under it
    t0 = min((p.stat().st_mtime for p in [d] + files), default=0) - 120
    try:
        with os.scandir(RUNS) as it:
            for e in it:
                if e.name in ids or not e.is_dir():
                    continue
                try:
                    if e.stat().st_mtime < t0:
                        continue
                    man = json.loads((Path(e.path) / "manifest.json").read_text())
                except (OSError, ValueError):
                    continue
                if str(man.get("script", "")).startswith(str(d) + "/"):
                    ids[e.name] = str(d)
    except OSError as exc:
        report["problems"].append(f"runs directory: {exc}")
    report["dirs"][str(d)] = {"json_files": len(files), "runs": len(ids) - n0}
for rid, d in sorted(ids.items()):
    rd = RUNS / rid
    row = {"run_id": rid, "dir": d, "problems": []}
    try:
        man = json.loads((rd / "manifest.json").read_text())
    except (OSError, ValueError):
        row["problems"].append("no readable manifest")
        report["runs"].append(row); continue
    script = str(man.get("script", ""))
    row.update(label=man.get("label"), script=script, engine_jobs=man.get("engine_jobs"),
               width_readback=man.get("width_readback"), job_phase="/phases/" in script)
    if man.get("engine_jobs") != WIDTH:
        row["problems"].append(f"manifest engine_jobs {man.get('engine_jobs')!r} != {WIDTH}")
    if man.get("width_readback"):
        try:
            lines = [l.strip() for l in (rd / man["width_readback"]).read_text().splitlines() if l.strip()]
        except OSError:
            lines = None
        row["readback"] = lines
        if lines != want_rb:
            row["problems"].append(f"native readback {lines!r} != {want_rb!r}")
    elif not row["job_phase"]:
        row["problems"].append("no native width readback declared (required outside job phases)")
    jg = rd / "jgproject" / "jg.log"
    if jg.is_file():
        text = jg.read_text(errors="replace")
        row["jg_log"] = {k: sorted(set(r.findall(text))) for k, r in JG.items()}
        bad = [v for v in row["jg_log"]["max_engine_jobs"] if v.isdigit() and v != str(WIDTH)]
        if bad:
            row["problems"].append(f"jg.log max engine jobs {bad}")
    report["runs"].append(row)
    report["problems"] += [f"{rid} ({row.get('label')}): {p}" for p in row["problems"]]
widths = {}
for r in report["runs"]:
    widths[str(r.get("engine_jobs"))] = widths.get(str(r.get("engine_jobs")), 0) + 1
report["counts"] = {"runs": len(report["runs"]), "by_engine_jobs": widths, "records": len(report["records"]),
                    "with_readback": sum(1 for r in report["runs"] if r.get("width_readback")),
                    "job_phase_runs": sum(1 for r in report["runs"] if r.get("job_phase"))}
if not report["runs"]:
    report["problems"].append("no native run found")
report["ok"] = not report["problems"]
print(json.dumps(report, sort_keys=True))
'''


def audit(dirs, host="eda-2", fp=FP, width=WIDTH):
    q = shlex.quote
    cmd = "python3 -B - " + " ".join(q(x) for x in [fp, str(width)] + list(dirs))
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=30",
                        "-o", "ServerAliveCountMax=10", host, cmd], input=REMOTE, capture_output=True, text=True,
                       timeout=1800)
    try:
        out = json.loads(r.stdout)
    except ValueError:
        out = {"ok": False, "problems": [f"audit did not run: rc {r.returncode}: {r.stderr[-1500:]}"], "counts": {}}
    out.update(host=host, width=width, audited=list(dirs))
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--host", default="eda-2")
    p.add_argument("--server-cell", action="append", required=True)
    p.add_argument("--out")
    p.add_argument("--width", type=int, default=WIDTH)
    a = p.parse_args(argv)
    out = audit(a.server_cell, a.host, width=a.width)
    if a.out:
        with open(a.out, "x") as f:
            f.write(json.dumps(out, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: out.get(k) for k in ("ok", "counts", "problems")}, indent=1, sort_keys=True))
    return 0 if out.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
