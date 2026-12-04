"""Stage L per-target determination stamps for a connected final (read-only sidecar; no change to the proof).

The flow credits an original at the END of the call that returned its verdict. Stage L compares time-to-credit, so a
final also records when each verdict line appears in its own jg.log. start(argv) is called by the final wrappers
(bgcl8.py, pscw.py final verb) in `run` mode only. A daemon thread:
  * finds the runner directory whose manifest.json `script` is <server-cell>/<final-dir>/solve/script.tcl
    (final-<branch> for the stock final, cfinal-<branch> for the conditional one), created after the call began;
  * polls its jgproject/jg.log every 0.5 s and records time.time() at which it first sees "Starting proof" (IPF036),
    each per-property verdict line (IPF05x) and the shutdown line (IPF144).
Output (one JSON object per line, appended) goes OUTSIDE the cell, so no immutability check of the cell or the run
records changes: <server area>/stamps/<cell>-<final-dir>.jsonl. The first line holds the wrapper start time.
Reading (stamps.py on the client): elapsed_at_determination = verdict seen - wrapper start (includes load);
case-clock determination = final dispatch offset (cell.json) + that elapsed. ±1 s polling. Jasper's per-property
`time` is engine-local and is kept only as reported text.
"""
import json
from pathlib import Path
import re
import threading
import time

EVENT = re.compile(r"INFO \((IPF036|IPF05\d|IPF144|IPF190)\)")


def _arg(argv, name):
    return argv[argv.index(name) + 1] if name in argv[:-1] else None


def _watch(ws, script, out, started, stop):
    runs, run_dir, pos, seen = Path(ws) / "artifacts" / "runs", None, 0, set()
    while not stop.is_set():
        try:
            if run_dir is None:
                for d in sorted(runs.iterdir(), reverse=True):
                    if d.stat().st_mtime < started - 5:
                        break
                    m = d / "manifest.json"
                    if m.is_file() and Path(str(json.loads(m.read_bytes()).get("script", ""))).resolve() == script:
                        run_dir = d
                        _write(out, {"event": "run_dir", "t": time.time(), "run_dir": str(d), "run_id": d.name})
                        break
            if run_dir is not None and (run_dir / "jgproject" / "jg.log").is_file():
                with (run_dir / "jgproject" / "jg.log").open("r", errors="replace") as f:
                    f.seek(pos)
                    chunk = f.read()
                    pos = f.tell()
                now = time.time()
                for line in chunk.splitlines():
                    if EVENT.search(line) and line not in seen:
                        seen.add(line)
                        _write(out, {"event": "log", "t": now, "line": line.strip()})
        except Exception as exc:                          # noqa: BLE001  a stamp failure never touches the proof
            _write(out, {"event": "watch_error", "t": time.time(), "error": f"{type(exc).__name__}: {exc}"})
        time.sleep(0.5)


def _write(out, row):
    with out.open("a") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")


def start(argv, final_dir_prefix):
    """Start the sidecar for a `run` invocation; returns a stop function (a no-op otherwise)."""
    argv = [str(a) for a in argv]
    cell, branch, ws = _arg(argv, "--server-cell"), _arg(argv, "--branch"), _arg(argv, "--ws")
    if not argv or argv[0] not in ("run", "final") or not (cell and branch and ws):
        return lambda: None
    cell = Path(cell).resolve()
    final_dir = f"{final_dir_prefix}-{branch}"
    out_dir = cell.parent / "stamps"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"{cell.name}-{final_dir}.jsonl"
    started = time.time()
    _write(out, {"event": "wrapper_start", "t": started, "cell": str(cell), "final_dir": final_dir,
                 "argv": argv, "note": "Stage L determination stamps; elapsed = seen - wrapper_start"})
    stop = threading.Event()
    th = threading.Thread(target=_watch, args=(ws, cell / final_dir / "solve" / "script.tcl", out, started, stop),
                          daemon=True)
    th.start()

    def finish():
        time.sleep(1.0)                                   # one more poll after the call returns
        stop.set()
        th.join(5)
        _write(out, {"event": "wrapper_end", "t": time.time()})
    return finish
