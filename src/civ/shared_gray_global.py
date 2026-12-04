"""Connected B0 and BH arms for the shared Gray-counter case (one original P).

B0 runs through :mod:`civ.experiments`; BH runs through :class:`civ.helper_flow.Flow`
and its durable request/resume protocol. This module adds only the frozen case
identity, staging of the single pinned source for both approved loaders, an
evidence audit against the frozen roster and settings, and one summary shape for
both arms. It starts no proof orchestrator of its own and changes no proof policy.
"""

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Optional, Tuple

from . import accounting, bh_accounting, experiments, helper_flow
from .experiments import Settings
from .generation import digest, json_bytes


CASE_ID = "shared_gray_m2_connected"
RTL_SHA256 = "35a5321eb4f98caec959ed510b103ff09ce94685d4c0a168941cc9867130ca26"
TOP = "m2_connected"
TARGET = "P"
NATIVE_TARGET = "<embedded>::{}.{}".format(TOP, TARGET)
CLOCK = "clk"
CLOCK_SAMPLING = "posedge clk"
RESET = "rst"
SCOPE = "unbounded_safety"
ASSERTION_ROSTER = (NATIVE_TARGET,)
ASSUMPTION_ROSTER = ()
ASSUMPTION_VERIFICATION = (
    "B0 asserts the native assume inventory is empty inside b0.tcl. BH uses the approved "
    "helper_flow loader, which adds no assume; the pinned source carries none and every "
    "executed script is audited for assume/restrict/cover and cut commands."
)
PASSIVE_SHADOW = (
    "The passive m2_shadow instance s is elaborated inside m2_connected for every arm and "
    "drives neither provider nor bad."
)
ORIGINAL_P = "@(posedge clk) !bad"
MODEL_TIMING_NOTE = (
    "The durable resume protocol stores a response file, so no model duration is measured on "
    "the proof host. The local adapter's own artifact directory holds its timing on a different "
    "stopwatch origin; it is never added to server durations."
)
MODEL_CALL_NOTE = (
    "response_batches_received counts candidate batches this controller admitted, including "
    "offline fixtures and replayed files; generation_requests_submitted counts the requests this "
    "job created. The number of actual model invocations is unknown here: a saved response may "
    "represent no model call, exactly one completed call, or one completed call preceded by "
    "failed attempts outside this controller. Any model_id or usage in a response is self-reported "
    "by whatever produced that file. The authoritative count stays in the calling host's adapter "
    "evidence (launch.json/completion.json) and is not aggregated across hosts here."
)
B0_CALL_NOTE = "B0 performs no candidate generation, so its actual model-call count is zero."
BUDGET_NOTE = (
    "Both arms use the same pinned source, the same single original P, the same environment and "
    "reset, and the same serial one-job resource policy, and B0's prove limit equals BH's initial "
    "attempt budget. BH additionally spends SST, candidate, recheck and retry budgets, so the "
    "whole-method budgets are not equal and these numbers are not an end-to-end fairness "
    "comparison. Equal whole-method budget is a later policy step."
)
SETUP_TIMING_NOTE = "The installed runner does not report native setup/compile time separately."
CASE_RULE = (
    "This case has exactly one original target, so the whole-case status equals that target's "
    "status. No other property is proved, weakened or substituted."
)

DEFAULT_MANIFEST = Path(__file__).resolve().parents[2] / "examples/shared_gray_global/case.json"
STAGED_RTL = "design.sv"
MANIFEST_FIELDS = (
    "schema_version", "case_id", "scope", "rtl", "rtl_sha256", "top", "target",
    "native_assertion_roster", "native_assumption_roster", "clock", "clock_sampling",
    "reset", "original_property", "b0_script", "settings", "bh_budgets", "limits",
)
BUDGET_PHASES = ("initial", "sst", "candidate", "recheck", "target_retry")
# civ.helper_flow.script_for hardcodes this default for every non-initial phase.
FIXED_PHASE_BUDGET = 5
FORBIDDEN_COMMANDS = (
    "assume", "restrict", "cover", "stopat", "cutpoint", "abstract", "blackbox", "undriven",
)
COMMON_REQUIRED = (
    "elaborate -top " + TOP, "clock " + CLOCK, "reset -expression " + RESET, "set_engine_mode auto",
)
ROSTER_GUARDS = {
    "bh": ("set expected {%s}" % NATIVE_TARGET,),
    "b0": ("set target " + NATIVE_TARGET, "type assert", "type assume"),
}
STATUS = {
    "proven": "proved", "refuted": "refuted", "inconclusive": "unresolved",
    "error": "error", "missing": "missing",
}
ARM = {"b0": "B0", "bh": "BH"}
IDENTITY_KEYS = (
    "case_id", "manifest", "manifest_sha256", "module_sha256", "rtl_source", "rtl_sha256",
    "staged_case", "staged_sha256",
)


@dataclass(frozen=True)
class SharedCase:
    path: Path
    manifest_sha256: str
    rtl_path: Path
    b0_script: str
    scope: str
    settings: Settings
    budgets: Tuple[Tuple[str, int], ...]
    limits: Tuple[Tuple[str, int], ...]


def exact(value, fields, label):
    if not isinstance(value, dict) or value.keys() != set(fields):
        raise ValueError("%s must contain exactly %s" % (label, ", ".join(sorted(fields))))


def load_case(manifest=DEFAULT_MANIFEST) -> SharedCase:
    """Load the frozen manifest and refuse anything but this one pinned case."""
    path = Path(manifest).resolve(strict=True)
    raw = path.read_bytes()
    data = json.loads(raw.decode("utf-8"))
    exact(data, MANIFEST_FIELDS, "shared Gray manifest")
    frozen = {
        "schema_version": 1, "case_id": CASE_ID, "scope": SCOPE, "rtl_sha256": RTL_SHA256,
        "top": TOP, "target": TARGET, "clock": CLOCK, "clock_sampling": CLOCK_SAMPLING,
        "reset": RESET, "original_property": ORIGINAL_P,
        "native_assertion_roster": list(ASSERTION_ROSTER),
        "native_assumption_roster": list(ASSUMPTION_ROSTER),
    }
    for key, expected in frozen.items():
        if data[key] != expected:
            raise ValueError("Manifest %s does not match the frozen shared case identity" % key)
    if not isinstance(data["rtl"], str) or Path(data["rtl"]).is_absolute():
        raise ValueError("Manifest rtl must be a path relative to the manifest directory")
    relative = Path(data["rtl"])
    script = data["b0_script"]
    if not isinstance(script, str) or Path(script).name != script or not script.endswith(".tcl"):
        raise ValueError("Manifest b0_script must name one Tcl file beside the manifest")
    settings = Settings.from_json(data["settings"])
    if settings.engine_jobs != 1:
        raise ValueError("The shared case uses one engine job")
    budgets = data["bh_budgets"]
    exact(budgets, BUDGET_PHASES, "bh_budgets")
    for phase, value in budgets.items():
        if type(value) is not int or not 1 <= value <= FIXED_PHASE_BUDGET:
            raise ValueError("Budget %s must be an integer from 1 to %d" % (phase, FIXED_PHASE_BUDGET))
        if phase != "initial" and value != FIXED_PHASE_BUDGET:
            raise ValueError("helper_flow fixes the %s budget at %ds" % (phase, FIXED_PHASE_BUDGET))
    if settings.prove_limit_seconds != budgets["initial"]:
        raise ValueError("The B0 prove limit must equal BH's initial attempt budget")
    if (settings.watchdog_seconds, settings.queue_timeout_seconds) != (35, 300):
        raise ValueError("Both arms use the helper_flow watchdog and queue policy")
    limits = data["limits"]
    exact(limits, ("max_rounds", "max_candidates_per_round"), "limits")
    if (limits["max_rounds"], limits["max_candidates_per_round"]) != (
        helper_flow.MAX_ROUNDS, helper_flow.MAX_CANDIDATES
    ):
        raise ValueError("Manifest limits disagree with the installed helper_flow limits")
    return SharedCase(
        path=path, manifest_sha256=digest(raw), rtl_path=(path.parent / relative).resolve(strict=True),
        b0_script=script, scope=data["scope"], settings=settings,
        budgets=tuple(sorted(budgets.items())), limits=tuple(sorted(limits.items())),
    )


def pinned_rtl(case: SharedCase) -> bytes:
    data = case.rtl_path.read_bytes()
    if digest(data) != RTL_SHA256:
        raise ValueError("The shared Gray RTL does not match the pinned SHA-256")
    if re.search(rb"`include\b|\bassume\b|\brestrict\b", data):
        raise ValueError("The pinned source must stay free of includes and assumptions")
    return data


def engine_auto(value) -> bool:
    """Accept auto or the 2024.12 default portfolio list, as experiments.policy_matches does."""
    if not isinstance(value, str):
        return False
    portfolio = value.strip().removeprefix("{").removesuffix("}").split()
    return value == "auto" or (
        len(portfolio) == 4
        and {engine.removeprefix("engine") for engine in portfolio} == {"Hp", "Ht", "B", "N"}
    )


def script_errors(text, mode, case=None):
    reasons = [
        "issues a forbidden %s command" % command for command in FORBIDDEN_COMMANDS
        if re.search(r"^\s*%s\b" % command, text, re.M)
    ]
    required = COMMON_REQUIRED + ROSTER_GUARDS[mode]
    if mode == "b0":
        required += ("set prove_limit_seconds %g" % case.settings.prove_limit_seconds,)
    reasons.extend("omits the frozen setting %r" % item for item in required if item not in text)
    return reasons


def stage(job, case: SharedCase, mode) -> Path:
    """Materialize the one pinned source and the approved loader's own case file."""
    job = Path(job)
    staged = job.parent / (job.name + "-case")
    staged.mkdir(parents=True, exist_ok=False)
    (staged / STAGED_RTL).write_bytes(pinned_rtl(case))
    if mode == "bh":
        (staged / "case.json").write_bytes(json_bytes({
            "rtl": STAGED_RTL, "top": TOP, "target": TARGET, "clock": CLOCK, "reset": RESET,
            "initial_prove_seconds": dict(case.budgets)["initial"],
        }))
        return staged
    script = (case.path.parent / case.b0_script).read_text(encoding="utf-8")
    reasons = script_errors(script, "b0", case)
    if reasons:
        raise ValueError("B0 script %s" % "; ".join(reasons))
    (staged / case.b0_script).write_text(script, encoding="utf-8")
    inputs = {
        name: digest((staged / name).read_bytes()) for name in (case.b0_script, STAGED_RTL)
    }
    (staged / "case.json").write_bytes(json_bytes({
        "schema_version": 1, "case_id": CASE_ID, "scope": case.scope,
        "original_targets": list(ASSERTION_ROSTER), "b0_script": case.b0_script,
        "inputs": inputs, "environment": sorted(inputs), "settings": asdict(case.settings),
    }))
    return staged


def identity_record(case: SharedCase, mode, staged) -> dict:
    staged = Path(staged)
    return {
        "schema_version": 1, "case_id": CASE_ID, "mode": mode,
        "manifest": str(case.path), "manifest_sha256": case.manifest_sha256,
        "module_sha256": digest(Path(__file__).resolve().read_bytes()),
        "rtl_source": str(case.rtl_path), "rtl_sha256": RTL_SHA256,
        "staged_case": str(staged),
        "staged_sha256": {
            path.name: digest(path.read_bytes()) for path in sorted(staged.iterdir())
            if path.is_file()
        },
        "created_utc": datetime.now(timezone.utc).isoformat(),
    }


def verify_identity(job, expected_mode=None):
    """Reject manifest, source, module, staged-input or mode drift before any work."""
    record = json.loads((Path(job) / "case-identity.json").read_text(encoding="utf-8"))
    mode = record.get("mode")
    if mode not in ARM:
        raise ValueError("Unknown shared Gray job mode")
    if expected_mode is not None and mode != expected_mode:
        raise ValueError("This job runs %s; %s commands do not apply" % (mode, expected_mode))
    case = load_case(record["manifest"])
    current = identity_record(case, mode, record["staged_case"])
    for key in IDENTITY_KEYS:
        if record.get(key) != current[key]:
            raise ValueError("Shared Gray case identity drifted: %s" % key)
    return case, record


def case_record(case: SharedCase) -> dict:
    return {
        "case_id": CASE_ID, "scope": case.scope, "original_target_count": 1,
        "rtl_source": str(case.rtl_path), "rtl_sha256": RTL_SHA256,
        "top": TOP, "target": TARGET, "native_target": NATIVE_TARGET,
        "original_property": ORIGINAL_P,
        "native_assertion_roster": list(ASSERTION_ROSTER),
        "native_assumption_roster": list(ASSUMPTION_ROSTER),
        "assumption_roster_verification": ASSUMPTION_VERIFICATION,
        "clock": CLOCK, "clock_sampling": CLOCK_SAMPLING, "reset": RESET,
        "free_inputs": ["step"], "passive_shadow": PASSIVE_SHADOW,
        "settings": asdict(case.settings), "bh_budgets": dict(case.budgets),
        "limits": dict(case.limits),
        "manifest": str(case.path), "manifest_sha256": case.manifest_sha256,
    }


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")), None
    except (OSError, ValueError) as error:
        return None, str(error)


def query_records(state):
    records = []
    for entry in state["queries"]:
        record, error = read_json(entry["record"])
        manifest = None
        if record is not None:
            manifest, _ = read_json(Path(record["run_dir"]) / "manifest.json")
        records.append({"entry": entry, "record": record, "manifest": manifest, "error": error})
    return records


def native_times(record):
    rows = [
        {key: event.get(key) for key in ("property", "query_kind", "time", "engine")}
        for event in record["events"]
        if isinstance(event, dict) and event.get("event") == "property" and "time" in event
    ]
    return rows or None


def audit_queries(state, records):
    errors = []
    for item in records:
        label = item["entry"].get("phase")
        record = item["record"]
        if record is None:
            errors.append("%s: cannot read the recorded query evidence: %s" % (label, item["error"]))
            continue
        label = "%s/%s" % (label, record.get("run_id"))
        if record.get("context_sha256") != state["context_sha256"]:
            errors.append("%s: query ran under a different proof context" % label)
        text, error = None, None
        try:
            text = Path(record["script"]).read_text(encoding="utf-8")
        except OSError as problem:
            error = str(problem)
        if text is None:
            errors.append("%s: cannot reread the executed script: %s" % (label, error))
        else:
            if digest(text.encode("utf-8")) != record.get("script_sha256"):
                errors.append("%s: executed script bytes changed after the run" % label)
            errors.extend("%s: script %s" % (label, reason) for reason in script_errors(text, "bh"))
        policies = [
            event for event in record["events"] if isinstance(event, dict)
            and event.get("event") in {"helper_flow_policy", "proof_policy"}
        ]
        if not policies:
            errors.append("%s: no native engine policy event was recorded" % label)
        errors.extend(
            "%s: native engine mode %r is not the auto portfolio" % (label, event.get("engine_mode"))
            for event in policies if not engine_auto(event.get("engine_mode"))
        )
        manifest = item["manifest"]
        if manifest is None:
            errors.append("%s: cannot read the native run manifest" % label)
        elif manifest.get("engine_jobs") != 1:
            errors.append("%s: run used %r engine jobs instead of 1" % (label, manifest.get("engine_jobs")))
    return errors


def attempt_records(state):
    rows = []
    for attempt in state["attempts"]:
        generation, error = read_json(Path(attempt["generation"]) / "generation.json")
        model_id = (generation or {}).get("model_id")
        usage = (generation or {}).get("usage")
        rows.append({
            "round": attempt["round"], "response_origin": attempt["response_origin"],
            "generation": attempt["generation"],
            "generation_outcome": (generation or {}).get("outcome"),
            "generation_error": (generation or {}).get("error") or error,
            "model_id": model_id, "usage": usage,
            # Self-reported response metadata, not an attested invocation count.
            "carries_model_metadata": bool(model_id or usage),
            "attested_model_calls": None, "model_call_accounting": MODEL_CALL_NOTE,
            "returned_candidates": [
                candidate.get("id") for candidate in (generation or {}).get("candidates", [])
            ],
            "candidate_checks": attempt["helpers"],
            "selected_helpers": attempt["selected"],
            "model_seconds": None, "model_timing": MODEL_TIMING_NOTE,
        })
    return rows


def bh_report(case: SharedCase, job, state) -> dict:
    records = query_records(state)
    errors = audit_queries(state, records)
    stage_name = state["stage"]
    if stage_name == "finished":
        outcome = STATUS.get(state.get("verdict"), "unresolved")
    elif stage_name == "awaiting_response":
        outcome = "awaiting_response"
    else:
        outcome = "in_progress"
    if errors and outcome in {"proved", "refuted"}:
        outcome = "error"
    attempts = attempt_records(state)
    admitted = [record["candidate"]["id"] for record in state["admitted_helpers"]]
    awaiting = stage_name == "awaiting_response"
    return {
        "schema_version": 1, "arm": "BH", "mode": "bh", "job_dir": str(job),
        "case": case_record(case), "policy": asdict(experiments.ARMS["BH"]),
        "method_path": experiments.ARMS["BH"].proof_path,
        "evaluation_scope": {"stage": "plumbing", "budget_comparability": BUDGET_NOTE},
        "target_status": {NATIVE_TARGET: outcome}, "case_status": outcome, "case_rule": CASE_RULE,
        "evidence_usable": not errors, "audit_errors": errors,
        "flow": {
            # Jasper addresses the one original assertion by its short name in these queries.
            "native_query_target": "%s.%s" % (TOP, TARGET),
            "stage": stage_name, "flow_verdict": state.get("verdict"),
            "initial_verdict": state.get("initial_verdict"), "round": state["round"],
            "mode": state["mode"], "context_sha256": state["context_sha256"],
            "trace_issue": state.get("trace_issue"),
            "request_path": state.get("request") if awaiting else None,
            "request_sha256": state.get("request_sha256") if awaiting else None,
            "admitted_helpers": admitted,
            "phases": [item["entry"].get("phase") for item in records],
        },
        "cost": {
            "duration_origin": "server_runner_monotonic",
            "native_queries": [
                {
                    "phase": item["entry"].get("phase"), "run_id": item["entry"].get("run_id"),
                    "run_dir": (item["record"] or {}).get("run_dir"),
                    "outcome": (item["record"] or {}).get("outcome"),
                    "wall_seconds_including_queue": (item["record"] or {}).get("elapsed_seconds"),
                    "queue_seconds": (item["manifest"] or {}).get("queue_seconds"),
                    "native_property_times": native_times(item["record"]) if item["record"] else None,
                }
                for item in records
            ],
            "setup_seconds": None, "setup_timing": SETUP_TIMING_NOTE,
            "response_batches_received": len(attempts),
            "generation_requests_submitted": state["round"],
            "actual_model_calls": None, "model_call_accounting": MODEL_CALL_NOTE,
            "attempts": attempts,
        },
    }


def b0_report(case: SharedCase, job, summary) -> dict:
    execution = summary["execution"]
    errors = []
    if execution.get("integrity_error"):
        errors.append("input integrity: %s" % execution["integrity_error"])
    if not execution.get("native_policy_verified"):
        errors.append("native engine/prove-limit policy was not verified")
    for field in ("unexpected_initialized_targets", "missing_initialized_targets"):
        if execution.get(field):
            errors.append("%s: %s" % (field, execution[field]))
    manifest, error = read_json(execution["manifest"])
    if manifest is None:
        errors.append("cannot read the native run manifest: %s" % error)
    elif manifest.get("engine_jobs") != 1:
        errors.append("run used %r engine jobs instead of 1" % manifest.get("engine_jobs"))
    native = summary["targets"].get(NATIVE_TARGET, {})
    outcome = STATUS.get(native.get("verdict"), "unresolved")
    if errors and outcome in {"proved", "refuted"}:
        outcome = "error"
    return {
        "schema_version": 1, "arm": "B0", "mode": "b0", "job_dir": str(job),
        "case": case_record(case), "policy": summary["policy"],
        "method_path": summary["method_path"],
        "evaluation_scope": {"stage": "plumbing", "budget_comparability": BUDGET_NOTE},
        "target_status": {NATIVE_TARGET: outcome}, "case_status": outcome, "case_rule": CASE_RULE,
        "evidence_usable": bool(execution.get("evidence_usable")) and not errors,
        "audit_errors": errors,
        "flow": {
            # Counting lives in cost; this records the arm shape only.
            "helper_search": False, "admitted_helpers": [],
            "native_verdict": native.get("verdict"), "experiment": summary["case_verdict"],
        },
        "cost": {
            "duration_origin": "server_runner_monotonic",
            "native_queries": [{
                "phase": "initial", "run_id": execution["run_id"], "run_dir": execution["run_dir"],
                "outcome": execution["outcome"],
                "wall_seconds_including_queue": summary["cost"]["wall_seconds_including_queue"],
                "queue_seconds": summary["cost"]["queue_seconds"],
                "native_property_times": (
                    [{key: native["native"].get(key) for key in ("property", "query_kind", "time", "engine")}]
                    if native.get("native") and "time" in native["native"] else None
                ),
            }],
            "setup_seconds": None, "setup_timing": SETUP_TIMING_NOTE,
            "response_batches_received": 0, "generation_requests_submitted": 0,
            "actual_model_calls": 0, "model_call_accounting": B0_CALL_NOTE,
            "model_input_tokens": summary["cost"]["model_input_tokens"],
            "model_output_tokens": summary["cost"]["model_output_tokens"],
            "attempts": [],
        },
        "experiment_summary": str(Path(execution["run_dir"]) / "experiment.json"),
    }


def publish(job, report):
    (Path(job) / "summary.json").write_bytes(json_bytes(report))
    return report


def run_b0(job, workspace_root=None, manifest=DEFAULT_MANIFEST):
    case = load_case(manifest)
    job = Path(job).resolve()
    staged = stage(job, case, "b0")
    job.mkdir(parents=True, exist_ok=False)
    (job / "case-identity.json").write_bytes(json_bytes(identity_record(case, "b0", staged)))
    summary = experiments.execute(
        experiments.Case.load(staged / "case.json"), "B0", workspace_root,
    )
    verify_identity(job, "b0")
    return publish(job, b0_report(case, job, summary))


def measured_flow(job, workspace_root, accounting_dir=None, execution_class=None, group_id=None):
    """One BH flow, measured only when the caller asks for it explicitly.

    Accounting is per invocation: the same accounting directory and the same
    ``--group-id`` must be supplied to ``start`` and to every ``resume`` of one
    run, and that is the caller's responsibility. The records found in one
    directory are the only evidence of that run; a phase with no record there is
    not evidence that the phase did not run, and records written under different
    directories or group ids are never joined.
    """
    if accounting_dir is None and execution_class is None and group_id is None:
        return helper_flow.Flow(job, workspace_root)
    if group_id is None or accounting_dir is None:
        raise ValueError(
            "Measured BH needs --accounting-dir, --execution-class and an explicit --group-id"
        )
    recorder = accounting.recorder_for(accounting_dir, execution_class)
    factory = bh_accounting.task_factory(CASE_ID, group_id)
    return helper_flow.Flow(job, workspace_root, recorder=recorder, task_factory=factory)


def start_bh(job, workspace_root=None, manifest=DEFAULT_MANIFEST, flow=None):
    case = load_case(manifest)
    job = Path(job).resolve()
    staged = stage(job, case, "bh")
    flow = flow or helper_flow.Flow(job, workspace_root)
    state = flow.start(str(staged / "case.json"))
    (job / "case-identity.json").write_bytes(json_bytes(identity_record(case, "bh", staged)))
    return publish(job, bh_report(case, job, state))


def resume_bh(job, response, request_sha256, response_origin, workspace_root=None, flow=None):
    case, _ = verify_identity(job, "bh")
    flow = flow or helper_flow.Flow(job, workspace_root)
    state = flow.resume(response, request_sha256, response_origin)
    verify_identity(job, "bh")
    return publish(Path(job).resolve(), bh_report(case, Path(job).resolve(), state))


def status(job, workspace_root=None):
    case, record = verify_identity(job)
    job = Path(job).resolve()
    if record["mode"] == "b0":
        report, error = read_json(job / "summary.json")
        if report is None:
            raise ValueError("No B0 summary is recorded in this job: %s" % error)
        return report
    flow = helper_flow.Flow(job, workspace_root)
    flow.state = flow.read_state()
    flow.check_snapshot()
    return publish(job, bh_report(case, job, flow.state))


def pending_request(job, workspace_root=None) -> dict:
    """Export the pending request only while the frozen job and its bytes still hold."""
    case, _ = verify_identity(job, "bh")
    flow = helper_flow.Flow(job, workspace_root)
    flow.state = flow.read_state()
    # The staged case files being intact does not prove the job's own proof source is.
    flow.check_snapshot()
    state = flow.state
    if state["stage"] != "awaiting_response":
        raise ValueError("No generation request is pending; the job is %s" % state["stage"])
    payload = Path(state["request"]).read_bytes()
    if digest(payload) != state["request_sha256"]:
        raise ValueError("The pending request bytes do not match the recorded request hash")
    return {
        "job_dir": str(Path(job).resolve()), "case_id": CASE_ID,
        "request_path": state["request"], "request_sha256": state["request_sha256"],
        "request_bytes": len(payload),
        "round": state["round"], "max_rounds": helper_flow.MAX_ROUNDS,
        "max_candidates": helper_flow.MAX_CANDIDATES,
        "context_sha256": state["context_sha256"],
        "manifest_sha256": case.manifest_sha256,
        "resume_hint": (
            "Feed request_path to the local tool-free adapter, save its stdout, then resume "
            "with --request-sha256 exactly as reported here."
        ),
    }


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    b0 = commands.add_parser("b0", help="Connected B0: the unmodified original P only")
    start = commands.add_parser("start", help="Connected BH: initial P attempt, then SST and a request")
    request = commands.add_parser("request", help="Report the pending generation request identity")
    resume = commands.add_parser("resume", help="Admit one saved candidate batch and continue BH")
    report = commands.add_parser("status", help="Re-verify case identity and reprint the summary")
    resume.add_argument("--response", required=True)
    resume.add_argument("--request-sha256", required=True)
    resume.add_argument("--response-origin", default="offline-fixture")
    # Opt-in per-call accounting, on the two commands that run Jasper only.
    # `status` and `request` never record a measured task.
    for command in (start, resume):
        command.add_argument("--accounting-dir",
                            help="Publish one task per external Jasper call under this directory")
        command.add_argument("--execution-class", choices=accounting.EXECUTION_CLASSES,
                            help="Declare how this invocation was executed")
        command.add_argument("--group-id",
                             help="Caller-declared run group; required with --accounting-dir and "
                                  "must be the same text for start and every resume of one run")
    for command in (b0, start, request, resume, report):
        command.add_argument("--workspace-root")
    for command in (b0, start, request, resume, report):
        command.add_argument("--job", required=True)
        command.add_argument("--case", default=DEFAULT_MANIFEST)
    args = parser.parse_args(argv)
    try:
        if args.command == "b0":
            output = run_b0(args.job, args.workspace_root, args.case)
        elif args.command == "start":
            output = start_bh(args.job, args.workspace_root, args.case, measured_flow(
                Path(args.job).resolve(), args.workspace_root,
                args.accounting_dir, args.execution_class, args.group_id,
            ))
        elif args.command == "request":
            output = pending_request(args.job, args.workspace_root)
        elif args.command == "resume":
            output = resume_bh(
                args.job, args.response, args.request_sha256, args.response_origin,
                args.workspace_root, measured_flow(
                    Path(args.job).resolve(), args.workspace_root,
                    args.accounting_dir, args.execution_class, args.group_id,
                ),
            )
        else:
            output = status(args.job, args.workspace_root)
    except (OSError, ValueError) as error:
        parser.exit(1, "Shared Gray global arm failed: %s\n" % error)
    print(json.dumps(output, indent=2))
    return 0 if output.get("case_status", "proved") != "error" else 1


if __name__ == "__main__":
    raise SystemExit(main())
