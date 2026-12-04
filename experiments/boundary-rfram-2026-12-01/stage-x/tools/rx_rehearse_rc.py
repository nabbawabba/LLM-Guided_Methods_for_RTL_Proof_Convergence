"""Stage X no-model rehearsal of the relevance variant (rc / rca) on a stored spurious witness.

Runs on a server host over ssh as `python3 -B - JOB CONSUMER REPLAY NAME < rx_rehearse_rc.py`.
1. Renders the job's relevance script (relevance_script: the abstract consumer's cut design, no contract, one
   cone query per original target), runs it once through the project runner and reads it with
   relevance_from_result.
2. Renders the divergence script exactly as the loop would with that relevance answer (divergence_inputs with
   relevance_view replaced in this process only by relevance_view_from on the answer of step 1, because the
   finished cell's job is read only and holds no relevance phase), runs it, and checks it with
   divergence_from_result.
Reads the finished cell (read only); writes only into the Stage X rehearsal area. Makes no model call.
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
WORKTREE = Path(os.environ.get("RX_WORKTREE", str(FP / "worktrees/rfram-stagex-PIN")))
PIN = os.environ.get("RX_PIN", "PIN")
AREA = FP / "artifacts/boundary-rfram-20261201/stage-x/rehearsal"
GATE_MAX, LOAD_MAX = 8, 28.0


def gate_ok():
    gate, load = len(os.listdir(FP / ".jasper-run-slots")), os.getloadavg()[0]
    if gate > GATE_MAX or load > LOAD_MAX:
        sys.exit(f"not launched: gate {gate}, load {load:.1f}")
    return gate, round(load, 1)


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
    boundary = n.boundary_of(job)
    n.load_case(job)
    record = {"name": name, "pin": PIN, "job": str(job), "consumer": consumer, "replay": replay, "problems": []}

    # 1. relevance
    (out / "relevance.tcl").write_bytes(n.relevance_script(job, boundary))
    record["relevance_gate_load"] = gate_ok()
    budget = n.phase_budget(job, n.RELEVANCE)
    rel = runner.run(out / "relevance.tcl", n.phase_label(job, n.RELEVANCE) + "-rehearsal",
                     timeout=budget["watchdog_seconds"], jobs=budget["engine_jobs"], workspace_root=str(FP),
                     queue_timeout=n.QUEUE_TIMEOUT_SECONDS)
    record["relevance_call"] = {"run_id": rel["run_id"], "outcome": rel["outcome"],
                                "elapsed_seconds_including_queue": rel["elapsed_seconds"],
                                "engine_jobs": budget["engine_jobs"]}
    try:
        found = {"usable": True, "relevance": n.relevance_from_result(boundary, rel), "run_id": rel["run_id"]}
    except (OSError, ValueError, KeyError) as exc:
        found = {"usable": False, "relevance": None, "problems": [str(exc)], "run_id": rel["run_id"]}
        record["problems"].append(f"relevance: {exc}")
    view = n.relevance_view_from(found, boundary, consumer_dir)
    record["relevance"] = view

    # 2. divergence restricted to the relevant outputs
    n.relevance_view = lambda job_, boundary_, workspace_, phase_, consumer_: view
    t0 = time.time()
    bundle = n.divergence_inputs(job, FP, consumer_dir, replay_dir, relevance_phase="(rehearsal)")
    record["render_seconds"] = round(time.time() - t0, 2)
    (out / "script.tcl").write_bytes(bundle["script"])
    record["diverge_gate_load"] = gate_ok()
    budget = n.phase_budget(job, n.DIVERGE)
    result = runner.run(out / "script.tcl", n.phase_label(job, n.DIVERGE) + "-rehearsal-rc",
                        timeout=budget["watchdog_seconds"], jobs=budget["engine_jobs"], workspace_root=str(FP),
                        queue_timeout=n.QUEUE_TIMEOUT_SECONDS)
    record["diverge_call"] = {"run_id": result["run_id"], "outcome": result["outcome"],
                              "elapsed_seconds_including_queue": result["elapsed_seconds"],
                              "engine_jobs": budget["engine_jobs"]}
    try:
        record.update(n.divergence_from_result(bundle, result))
    except (OSError, ValueError, KeyError) as exc:
        record["problems"].append(f"divergence: {exc}")
        record["report"] = None
    (out / "record.json").write_text(json.dumps(record, indent=2, sort_keys=True, default=str) + "\n")
    rep = record.get("report") or {}
    print(json.dumps({"name": name, "relevance_wall": record["relevance_call"]["elapsed_seconds_including_queue"],
                      "diverge_wall": record["diverge_call"]["elapsed_seconds_including_queue"],
                      "problems": record["problems"]}))
    print(json.dumps({"relevant": view["relevant_outputs"], "out_of_cone": view["out_of_cone_outputs"],
                      "per_target": view["per_target"], "coupled": view["coupled_by_contracts"],
                      "available": view["available"]}))
    print(json.dumps({k: rep.get(k) for k in ("verdict", "frames", "first_infeasible_frame", "blame",
                                               "blamed_outputs", "allowed_values", "headline")}, default=str))
    for port, h in (rep.get("horizons") or {}).items():
        print("  horizon", port, h)
    print("  probes", len(rep.get("probes") or []),
          "skipped", sum(1 for p in rep.get("probes") or [] if p.get("status") == "skipped"))


if __name__ == "__main__":
    main(*sys.argv[1:5])
