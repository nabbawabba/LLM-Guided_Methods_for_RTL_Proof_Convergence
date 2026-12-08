"""Print one table of all calibration results (run by run_calibration.sh)."""
import json
from pathlib import Path

root = Path(__file__).resolve().parent / "results"
rows = []
for events in sorted(root.glob("*/*/events.jsonl")):
    bench, script = events.parent.parent.name, events.parent.name
    errors = sum(1 for l in (events.parent / "jg.log").read_text(errors="replace").splitlines()
                 if l.startswith("ERROR")) if (events.parent / "jg.log").exists() else 0
    for line in events.read_text().splitlines():
        e = json.loads(line)
        if e.get("event") == "result":
            wall = (events.parent / "wall_seconds").read_text().strip() if (events.parent / "wall_seconds").exists() else "?"
            rows.append((bench, e["label"], e.get("status", "?"), f"{e.get('time', '?')} / {wall}", e.get("engine", ""), errors))
        if e.get("event") == "inventory":
            rows.append((bench, f"inventory {e['instance']}", "ok" if "QUERY_ERROR" not in str(e) else "query_error", "", "", errors))
for missing in sorted(p for p in root.glob("*/*") if p.is_dir() and not (p / "events.jsonl").exists()):
    rows.append((missing.parent.name, missing.name, "NO EVENTS (see jg.log)", "", "", ""))
width = max((len(r[1]) for r in rows), default=10)
print(f"{'bench':14} {'run':{width}} {'status':10} {'engine/script s':>16} engine  log_errors")
for b, label, status, wall, engine, errs in rows:
    print(f"{b:14} {label:{width}} {str(status):10} {str(wall):>16} {engine}  {errs}")
