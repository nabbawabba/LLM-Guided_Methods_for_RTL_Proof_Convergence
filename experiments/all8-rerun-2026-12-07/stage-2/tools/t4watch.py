"""Stage T4 read-only jg.log sidecar for a connected (BH) final, same reading as Stage P detstamp.py.
Usage: python3 -I t4watch.py <script.tcl> <out.jsonl> <max_seconds>
Finds the runs/ directory whose manifest.json `script` is <script.tcl> (created after start), polls its
jgproject/jg.log every 0.5 s and appends time.time() at first sight of IPF036/IPF05x/IPF144/IPF190 lines.
Stops after IPF059 + 2 s, when script-completed appears, or after max_seconds. Never touches the proof."""
import json, os, re, sys, time
from pathlib import Path

script, out, maxs = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), float(sys.argv[3])
try:
    SITE_ROOT = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    SITE_ROOT = ""
if not SITE_ROOT.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
runs = Path(SITE_ROOT + "/artifacts/runs")
EVENT = re.compile(r"INFO \((IPF036|IPF05\d|IPF144|IPF190)\)")


def w(row):
    with out.open("a") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")


started = time.time()
w({"event": "watch_start", "t": started, "script": str(script),
   "note": "Stage T4 sidecar; final-only = verdict seen - IPF036 seen"})
run_dir, pos, seen, done_at = None, 0, set(), None
while time.time() - started < maxs:
    try:
        if run_dir is None:
            for d in sorted(runs.iterdir(), reverse=True):
                if d.stat().st_mtime < started - 5:
                    break
                m = d / "manifest.json"
                if m.is_file() and Path(str(json.loads(m.read_bytes()).get("script", ""))).resolve() == script:
                    run_dir = d
                    w({"event": "run_dir", "t": time.time(), "run_dir": str(d), "run_id": d.name})
                    break
        if run_dir is not None and (run_dir / "jgproject" / "jg.log").is_file():
            with (run_dir / "jgproject" / "jg.log").open("r", errors="replace") as f:
                f.seek(pos)
                chunk = f.read()
                pos = f.tell()
            now = time.time()
            for line in chunk.splitlines():
                if (EVENT.search(line) or "IPF059" in line) and line not in seen:
                    seen.add(line)
                    w({"event": "log", "t": now, "line": line.strip()})
                    if "IPF059" in line and done_at is None:
                        done_at = now
            if done_at is None and (run_dir / "script-completed").exists():
                done_at = now
    except Exception as exc:  # noqa: BLE001
        w({"event": "watch_error", "t": time.time(), "error": f"{type(exc).__name__}: {exc}"})
    if done_at is not None and time.time() - done_at > 2:
        break
    time.sleep(0.5)
w({"event": "watch_end", "t": time.time()})
