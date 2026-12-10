#!/usr/bin/env python3
"""Read-only: ri_report.py + ri_stamps.py for finished Stage I cells, printed as a compact per-cell summary.
  python3 -B ri_show.py ri-m1r-add-1 [...]"""
import json
from pathlib import Path
import subprocess
import sys

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import ri_report  # noqa: E402

WS = ri_report.WS
NOTES = f"{WS}/research-notes/workspace/boundary-rfram-2026-12-01/stage-i/tools"


def stamps(cell):
    d = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "eda-2", f"ls -d {ri_report.AREA}/finals/{cell}-*"],
                       capture_output=True, text=True).stdout.split()
    if not d:
        return None
    out = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "eda-2", f"python3 -B {NOTES}/ri_stamps.py {d[0]}"],
                         capture_output=True, text=True).stdout
    try:
        return json.loads(out)
    except ValueError:
        return None


def show(cell):
    r = ri_report.report(cell)
    st = stamps(cell)
    f = r["final"]
    lines = [f"===== {cell} host={r['host']} outcome={r['outcome']} lane_released={r['lane_released']}",
             f" learning {r['learning']}", f" credit {json.dumps(r['credit'])}",
             f" within900 {r['credited_within_900']} within1800 {r['credited_within_1800']}",
             f" turns {[(t['turn'], round(t['seconds'] or 0, 1)) for t in r['model_turns']]} total "
             f"{round(r['model_seconds_total'], 1)}"]
    q = [c["queue_seconds"] or 0 for c in r["native_calls_learning"]]
    lines.append(f" native learning {len(q)} jobs {sorted({c['engine_jobs'] for c in r['native_calls_learning']}, key=str)} "
                 f"queue total {round(sum(q), 2)} max {round(max(q), 2) if q else None}")
    lines.append(f" final launched={f['launched']} label={f['label']} reason={f['reason']} status={f['status']} "
                 f"refusal={f['refusal']} problems={f['problems']} L={f['limit_seconds']} "
                 f"dispatch={f['dispatch_offset']} end={f['end_offset']}")
    if f.get("cut_call"):
        lines.append(f" cut call {({k: f['cut_call'].get(k) for k in ('run_id', 'engine_jobs', 'queue_seconds', 'elapsed_seconds_including_queue', 'outcome')})}")
        lines.append(f" assumed {f['assumed']} width_problems {f['width_problems']}")
    for t, v in (f.get("cut_targets") or {}).items():
        lines.append(f"  T {t} " + str({k: v.get(k) for k in ("verdict", "engine", "engine_local_seconds",
                                                             "determined_time_source", "determined_seconds_from_prove_start",
                                                             "seconds_from_tool_start")})
                     + f" brackets {[(b['engine'], b['session_lower_s'], b['session_upper_s']) for b in v.get('session_brackets', [])]}")
    if st and f.get("dispatch_offset") is not None:
        for t, v in st["targets"].items():
            at = v.get("seconds_from_tool_start")
            lines.append(f"  R {t} from_prove_start={v.get('seconds_from_prove_start')} case="
                         f"{None if at is None else round(f['dispatch_offset'] + at, 1)}")
    lines.append(f" attrib {r['attribution']}")
    for rd in r["server"].get("rounds", []):
        for c in rd.get("contracts", []):
            lines.append(f"  C {c}")
        for c in rd.get("not_admitted", []):
            lines.append(f"  NA {c}")
        h = rd.get("helper")
        if h:
            for cid, v in h["candidates"].items():
                lines.append(f"  Hc {cid} {v['expression']} gate={v['gate']}")
            for cid, v in h["proofs"].items():
                lines.append(f"  Hp {cid} {v['verdict']}")
    print("\n".join(lines))


if __name__ == "__main__":
    for c in sys.argv[1:]:
        show(c)
