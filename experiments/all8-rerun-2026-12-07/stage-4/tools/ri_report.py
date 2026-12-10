#!/usr/bin/env python3
"""Read-only per-cell report for Stage I local cells (zero Jasper): local fresh.json + launcher result + server
extraction (stage-c rc_extract.py) + width attribution (lfi_attrib.py --jobs 8). Prints JSON; writes
stage-i/reports/<cell>.json (exclusive).   python3 -B ri_report.py ri-bc-srai-1 [...]"""
import json
import os
from pathlib import Path
import subprocess
import sys

STAGE = Path(__file__).resolve().parents[1]
try:
    WS = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    WS = ""
if not WS.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
AREA = f"{WS}/artifacts/boundary-rfram-20261201/stage-i"
EXTRACT = f"{WS}/research-notes/workspace/boundary-rfram-2026-12-01/stage-c/tools/rc_extract.py"


def ssh(cmd):
    done = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "eda-2", cmd], capture_output=True, text=True, timeout=300)
    return done.returncode, done.stdout, done.stderr


def report(cell):
    rec = json.loads((STAGE / "cells" / cell / "fresh.json").read_text())
    res_path = STAGE / "runs" / cell / "result.json"
    res = json.loads(res_path.read_text()) if res_path.is_file() else {}
    timing = res.get("timing") or {}
    turns = [{"turn": t.get("turn"), "seconds": t.get("provider_process_seconds"), "returncode": t.get("returncode")}
             for t in timing.get("observed_model_turns") or []]
    calls = [{"kind": c.get("kind"), "run_id": c.get("run_id"), "engine_jobs": c.get("engine_jobs"),
              "queue_seconds": c.get("queue_seconds"), "elapsed_seconds": c.get("elapsed_seconds")}
             for c in (res.get("native_calls") or {}).get("calls") or []]
    fin = rec.get("final") or {}
    rep = fin.get("report") or {}
    cut = (rep.get("parts") or {}).get("cut") or {}
    rc, out, err = ssh(f"python3 -B {EXTRACT} {AREA}/cells/{cell}")
    server = json.loads(out) if rc == 0 else {"error": err[-500:]}
    arc, aout, aerr = ssh(f"python3 -B {AREA}/tools/lfi_attrib.py --ws {WS} --cell {AREA}/cells/{cell} "
                          f"--finals {AREA}/finals --jobs 8")
    try:
        attrib = json.loads(aout)
    except ValueError:
        attrib = {"stdout": aout[-500:], "stderr": aerr[-500:]}
    learning = rec.get("learning") or {}
    credit = rec.get("credit") or {}
    out = {
        "cell": cell, "host": rec.get("host"), "outcome": rec.get("outcome"), "lane_released": rec.get("lane_released"),
        "learning": {k: learning.get(k) for k in ("outcome", "unattended_outcome", "loop_outcome", "route_complete",
                                                   "route_note", "end_offset", "cutoff")},
        "credit": credit,
        "credited_within_900": {t: bool((credit.get(t) or {}).get("credited")) and
                                (credit[t].get("offset_seconds") or 1e9) <= 900 for t in ("rd", "pc")},
        "credited_within_1800": {t: bool((credit.get(t) or {}).get("credited")) for t in ("rd", "pc")},
        "model_turns": turns, "model_seconds_total": sum(t["seconds"] or 0 for t in turns),
        "native_calls_learning": calls,
        "final": {"launched": fin.get("launched"), "label": fin.get("label"), "reason": fin.get("reason"),
                  "final": fin.get("final"), "limit_seconds": fin.get("prove_limit_seconds"),
                  "dispatch_offset": fin.get("dispatch_offset"), "end_offset": fin.get("end_offset"),
                  "status": rep.get("status"), "refusal": rep.get("refusal"), "problems": rep.get("problems"),
                  "targets": rep.get("targets"), "cut_targets": cut.get("targets"), "cut_call": cut.get("call"),
                  "cut_evidence": cut.get("evidence"), "assumed": cut.get("assumed"),
                  "width_problems": (cut.get("width") or {}).get("problems")},
        "server": server,
        "attribution": {"exit": arc, "attributed": attrib.get("attributed"), "problems": attrib.get("problems")},
    }
    folder = STAGE / "reports"
    folder.mkdir(exist_ok=True)
    with open(folder / f"{cell}.json", "x") as f:
        f.write(json.dumps(out, indent=1, default=str) + "\n")
    return out


if __name__ == "__main__":
    print(json.dumps([report(c) for c in sys.argv[1:]], indent=1, default=str))
