"""Stage X no-model rehearsal of the feedback-inputs variant on a stored spurious witness.

Runs on a server host over ssh as
  RX_WORKTREE=<worktree> python3 -B - JOB DIVERGE_PHASE NAME [FEEDBACK_JSON] < rx_rehearse_fb.py
JOB is a finished cell's job (read only); DIVERGE_PHASE a stored divergence phase of that job (its consumer, replay
and relevance phase are reused) or `none:CONSUMER:REPLAY` for a job without one (module scope, no relevance).
1. Feedback inputs: renders feedback_script, runs it once through the project runner, reads it with
   feedback_from_result (or reuses FEEDBACK_JSON, an earlier rehearsal's answer for the same job).
2. Off: re-renders the stored divergence script without the variant and compares its sha256 with the stored call.
3. On: renders the divergence script with the feedback view injected in this process only (the finished job is
   read only and holds no feedback phase), checks that no probe term pins a feedback input, runs it, and checks it
   with divergence_from_result (the replay check of revalidation).
Writes only into the Stage X rehearsal area (feedback-inputs/NAME). Makes no model call.
"""
import hashlib
import json
import os
import re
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
WORKTREE = Path(os.environ["RX_WORKTREE"])
AREA = FP / "artifacts/boundary-rfram-20261201/stage-x/rehearsal/feedback-inputs"
GATE_MAX = 7


def gate_ok():
    gate, load = len([x for x in os.listdir(FP / ".jasper-run-slots") if not x.startswith(".")]), os.getloadavg()[0]
    if gate > GATE_MAX:
        sys.exit(f"not launched: gate {gate}")
    return gate, round(load, 1)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main(job, diverge, name, feedback_json=None):
    head = subprocess.run(["git", "-C", str(WORKTREE), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()
    sys.path[:0] = [str(WORKTREE / "src"), str(WORKTREE)]
    from civ import runner
    from civ import serv_hierarchy_native as n

    job = Path(job).resolve()
    out = AREA / name
    out.mkdir(parents=True, exist_ok=False)
    boundary = n.boundary_of(job)
    n.load_case(job)
    record = {"name": name, "worktree": str(WORKTREE), "head": head,
              "native_sha256": sha((WORKTREE / "src/civ/serv_hierarchy_native.py").read_bytes()),
              "job": str(job), "problems": []}
    if diverge.startswith("none:"):
        _, consumer, replay = diverge.split(":")
        consumer_dir, replay_dir, rel_phase, old = job / "phases" / consumer, job / "phases" / replay, None, None
        stored_script_sha = None
    else:
        d = job / "phases" / diverge
        old_rec = json.loads((d / "record.json").read_bytes())
        consumer_dir, replay_dir = Path(old_rec["consumer_phase"]), Path(old_rec["replay_phase"])
        rel_phase, old = old_rec.get("relevance_phase"), old_rec.get("report")
        stored_script_sha = (old_rec.get("call") or {}).get("script_sha256")
    record.update(consumer=str(consumer_dir), replay=str(replay_dir), relevance_phase=rel_phase, old_report=old)

    # 1. feedback inputs
    if feedback_json:
        view = json.loads(Path(feedback_json).read_text())["feedback_view"]
        record["feedback_reused_from"] = feedback_json
    else:
        (out / "feedback.tcl").write_bytes(n.feedback_script(job, boundary))
        record["feedback_gate_load"] = gate_ok()
        budget = n.phase_budget(job, n.FEEDBACK)
        fb = runner.run(out / "feedback.tcl", n.phase_label(job, n.FEEDBACK) + "-rehearsal",
                        timeout=budget["watchdog_seconds"], jobs=budget["engine_jobs"], workspace_root=str(FP),
                        queue_timeout=n.QUEUE_TIMEOUT_SECONDS)
        record["feedback_call"] = {"run_id": fb["run_id"], "outcome": fb["outcome"],
                                   "elapsed_seconds_including_queue": fb["elapsed_seconds"],
                                   "engine_jobs": budget["engine_jobs"]}
        try:
            found = {"usable": True, "feedback": n.feedback_from_result(boundary, fb), "run_id": fb["run_id"]}
        except (OSError, ValueError, KeyError) as exc:
            found = {"usable": False, "feedback": None, "problems": [str(exc)], "run_id": fb["run_id"]}
            record["problems"].append(f"feedback: {exc}")
        view = n.feedback_view_from(found)
    record["feedback_view"] = view

    # 2. off: the stored script, re-rendered
    off = n.divergence_inputs(job, FP, consumer_dir, replay_dir, rel_phase)
    record["off_script_sha256"] = sha(off["script"])
    record["off_equals_stored_script"] = (stored_script_sha == sha(off["script"])) if stored_script_sha else None

    # 3. on
    n.feedback_view = lambda job_, boundary_, workspace_, phase_: view
    bundle = n.divergence_inputs(job, FP, consumer_dir, replay_dir, rel_phase, feedback_phase="(rehearsal)")
    (out / "script.tcl").write_bytes(bundle["script"])
    record["on_script_sha256"] = sha(bundle["script"])
    tables = bundle["tables"]
    names = [x["input"] for x in view["feedback_inputs"]]
    terms = tables["full"] + tables["inputs"]
    prefix = f"{boundary.instance}." if bundle["scope"] == n.BEHIND_CUT else ""
    pinned = lambda p, t: re.search(rf"(?<![\w.]){re.escape(prefix + p)}(\[[0-9]+\])? ==", t)
    record["on_pins_a_feedback_input"] = any(pinned(p, t) for p in names for t in terms)
    record["off_pins_the_feedback_inputs"] = all(any(pinned(p, t) for t in off["tables"]["full"]) for p in names)
    record["on_equals_off_script"] = bundle["script"] == off["script"]
    record["diverge_gate_load"] = gate_ok()
    budget = n.phase_budget(job, n.DIVERGE)
    t0 = time.time()
    result = runner.run(out / "script.tcl", n.phase_label(job, n.DIVERGE) + "-rehearsal-fb",
                        timeout=budget["watchdog_seconds"], jobs=budget["engine_jobs"], workspace_root=str(FP),
                        queue_timeout=n.QUEUE_TIMEOUT_SECONDS)
    record["diverge_call"] = {"run_id": result["run_id"], "outcome": result["outcome"],
                              "elapsed_seconds_including_queue": result["elapsed_seconds"],
                              "engine_jobs": budget["engine_jobs"], "wall": round(time.time() - t0, 1)}
    try:
        record.update(n.divergence_from_result(bundle, result))
    except (OSError, ValueError, KeyError) as exc:
        record["problems"].append(f"divergence: {exc}")
        record["report"] = None
    (out / "record.json").write_text(json.dumps(record, indent=2, sort_keys=True, default=str) + "\n")
    brief = lambda r: None if not r else {k: r.get(k) for k in ("verdict", "first_infeasible_frame", "blame",
                                                                "blamed_outputs", "allowed_values", "headline")}
    print(json.dumps({"name": name, "feedback": [(x["input"], x["driven_by"], x["cut_outputs_in_fanin"])
                                                 for x in view["feedback_inputs"]],
                      "off_equals_stored_script": record["off_equals_stored_script"],
                      "on_pins_feedback": record["on_pins_a_feedback_input"],
                      "off_pins_feedback": record["off_pins_the_feedback_inputs"],
                      "on_equals_off": record["on_equals_off_script"],
                      "old": brief(old), "new": brief(record.get("report")),
                      "new_horizons": {p: v.get("first_infeasible_frame") for p, v in
                                       ((record.get("report") or {}).get("horizons") or {}).items()},
                      "old_horizons": {p: v.get("first_infeasible_frame") for p, v in ((old or {}).get("horizons")
                                                                                        or {}).items()},
                      "diverge_wall": record["diverge_call"]["elapsed_seconds_including_queue"],
                      "problems": record["problems"]}, default=str))


if __name__ == "__main__":
    main(*sys.argv[1:5])
