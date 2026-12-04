"""Stage X no-model rehearsal: run the divergence step natively on a stored spurious witness.

Runs on a server host over ssh as `python3 -B - JOB CONSUMER REPLAY NAME < rx_rehearse.py`.
Reads the finished cell's job, consumer phase and replay phase (read only), renders the very script the
loop's diverge phase renders, runs it once through the project runner (gate, engine width of the job),
and checks the result with the same function revalidation uses (divergence_from_result).
Writes only into the Stage X rehearsal area. Makes no model call.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

try:
    SITE_ROOT = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    SITE_ROOT = ""
if not SITE_ROOT.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
FP = Path(SITE_ROOT)
WORKTREE = FP / "worktrees/rfram-stagex-87a07f1"
PIN = "87a07f1"
AREA = FP / "artifacts/boundary-rfram-20261201/stage-x/rehearsal"
GATE_MAX, LOAD_MAX = 8, 28.0


def main(job, consumer, replay, name):
    head = subprocess.run(["git", "-C", str(WORKTREE), "rev-parse", "--short=7", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", str(WORKTREE), "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True, check=True).stdout.strip()
    if head != PIN or dirty:
        sys.exit(f"worktree is at {head} (dirty={bool(dirty)}), not the pinned {PIN}")
    sys.path[:0] = [str(WORKTREE / "src"), str(WORKTREE)]
    from civ import runner
    from civ import serv_hierarchy_native as n

    job = Path(job).resolve()
    consumer_dir, replay_dir = job / "phases" / consumer, job / "phases" / replay
    out = AREA / name
    out.mkdir(parents=True, exist_ok=False)
    t0 = time.time()
    bundle = n.divergence_inputs(job, FP, consumer_dir, replay_dir)
    render_seconds = time.time() - t0
    script = out / "script.tcl"
    script.write_bytes(bundle["script"])
    gate = len(os.listdir(FP / ".jasper-run-slots"))
    load = os.getloadavg()[0]
    if gate > GATE_MAX or load > LOAD_MAX:
        sys.exit(f"not launched: gate {gate}, load {load:.1f}")
    budget = n.phase_budget(job, n.DIVERGE)
    result = runner.run(script, n.phase_label(job, n.DIVERGE) + "-rehearsal",
                        timeout=budget["watchdog_seconds"], jobs=budget["engine_jobs"],
                        workspace_root=str(FP), queue_timeout=n.QUEUE_TIMEOUT_SECONDS)
    manifest = json.loads((Path(result["run_dir"]) / "manifest.json").read_text())
    record = {"name": name, "pin": PIN, "job": str(job), "consumer": consumer, "replay": replay,
              "gate_at_launch": gate, "load_at_launch": round(load, 1), "engine_jobs": budget["engine_jobs"],
              "watchdog_seconds": budget["watchdog_seconds"], "run_id": result["run_id"],
              "outcome": result["outcome"], "clean": n.helper_flow.clean_result(result),
              "queue_seconds": manifest.get("queue_seconds"),
              "elapsed_seconds_including_queue": result["elapsed_seconds"],
              "render_seconds": round(render_seconds, 2), "problems": []}
    try:
        record.update(n.divergence_from_result(bundle, result))
    except (OSError, ValueError, KeyError) as exc:
        record["problems"].append(str(exc))
        record["report"] = None
    (out / "record.json").write_text(json.dumps(record, indent=2, sort_keys=True, default=str) + "\n")
    rep = record.get("report") or {}
    print(json.dumps({k: record.get(k) for k in ("name", "run_id", "outcome", "queue_seconds",
                                                  "elapsed_seconds_including_queue", "problems")}))
    print(json.dumps({k: rep.get(k) for k in ("verdict", "scope", "frames", "last_feasible_frame",
                                               "first_infeasible_frame", "blame", "blamed_outputs",
                                               "inputs_at_frame", "allowed_values")}, default=str))
    for port, h in (rep.get("horizons") or {}).items():
        print("  horizon", port, h)
    for p in rep.get("probes", []):
        print("  ", p.get("name"), p.get("stage"), p.get("frame"), p.get("port"), p.get("value"),
              p.get("status"), p.get("time"))


if __name__ == "__main__":
    main(*sys.argv[1:5])
