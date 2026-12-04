"""Validate experiment manifests and execute the connected Jasper B0 baseline."""

import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
import re

from . import accounting, runner


@dataclass(frozen=True)
class ArmPolicy:
    proof_path: str
    contract_search: str
    global_cti_helpers: bool
    local_cti_helpers: bool
    executable: bool = False


ARMS = {
    "B0": ArmPolicy("global_jasper", "none", False, False, executable=True),
    "BH": ArmPolicy("global_helper", "none", True, False),
    "BC": ArmPolicy("contract_outer", "iterative_requirement_driven", False, False),
    "M1": ArmPolicy("contract_outer", "iterative_requirement_driven", False, True),
    "M2": ArmPolicy("helper_outer", "bounded_modular_helper_proof", True, False),
}


def exact_fields(value, fields, label):
    if not isinstance(value, dict) or value.keys() != set(fields):
        raise ValueError(f"{label} must contain exactly {', '.join(fields)}")


def unique_strings(value, label):
    if (
        not isinstance(value, list)
        or not value
        or any(not isinstance(item, str) or not item.strip() for item in value)
        or len(set(value)) != len(value)
    ):
        raise ValueError(f"{label} must be a nonempty list of distinct strings")
    return tuple(value)


def fingerprint(value):
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class Settings:
    execution_mode: str
    engine_mode: str
    engine_jobs: int
    prove_limit_seconds: float
    watchdog_seconds: float
    queue_timeout_seconds: float

    @classmethod
    def from_json(cls, data):
        exact_fields(data, cls.__dataclass_fields__, "settings")
        settings = cls(**data)
        if settings.execution_mode != "serial":
            raise ValueError("Execution mode must be serial")
        if settings.engine_mode != "auto":
            raise ValueError("Native engine mode must be auto")
        if type(settings.engine_jobs) is not int or not 1 <= settings.engine_jobs <= 2:
            raise ValueError("Engine jobs must be 1 or 2")
        for name in ("prove_limit_seconds", "watchdog_seconds", "queue_timeout_seconds"):
            value = getattr(settings, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} must be a finite number")
            try:
                finite = math.isfinite(value)
            except OverflowError:
                finite = False
            if not finite:
                raise ValueError(f"{name} must be a finite number")
        if not 0 < settings.prove_limit_seconds < settings.watchdog_seconds:
            raise ValueError("Watchdog must exceed the positive prove limit")
        if settings.queue_timeout_seconds < 0:
            raise ValueError("Queue timeout must be nonnegative")
        return settings


@dataclass(frozen=True)
class Case:
    case_id: str
    scope: str
    targets: tuple
    script: str
    inputs: tuple
    environment: tuple
    settings: Settings
    directory: Path

    @classmethod
    def load(cls, path):
        path = Path(path).resolve(strict=True)
        data = json.loads(path.read_text(encoding="utf-8"))
        exact_fields(data, (
            "schema_version", "case_id", "scope", "original_targets", "b0_script",
            "inputs", "environment", "settings",
        ), "case manifest")
        if type(data["schema_version"]) is not int or data["schema_version"] != 1:
            raise ValueError("Unsupported manifest schema version")
        case_id = data["case_id"]
        if not isinstance(case_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", case_id):
            raise ValueError("Invalid case_id")
        if data["scope"] != "unbounded_safety":
            raise ValueError("The current harness executes only unbounded_safety cases")
        inputs = data["inputs"]
        if not isinstance(inputs, dict) or not inputs:
            raise ValueError("inputs must be a nonempty path-to-SHA-256 object")
        for name, digest in inputs.items():
            relative = Path(name)
            if (
                not relative.parts or relative.is_absolute() or ".." in relative.parts
                or relative.as_posix() != name
            ):
                raise ValueError(f"Expected normalized relative input path: {name!r}")
            if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError(f"Invalid input SHA-256: {name}")
        script = data["b0_script"]
        if not isinstance(script, str) or script not in inputs or not script.endswith(".tcl"):
            raise ValueError("b0_script must be a pinned Tcl input")
        environment = unique_strings(data["environment"], "environment")
        if not set(environment).issubset(inputs):
            raise ValueError("Environment paths must be pinned inputs")
        return cls(
            case_id, data["scope"], unique_strings(data["original_targets"], "original_targets"),
            script, tuple(sorted(inputs.items())), tuple(sorted(environment)),
            Settings.from_json(data["settings"]), path.parent,
        )

    def verify_inputs(self):
        for name, expected in self.inputs:
            path = (self.directory / name).resolve(strict=True)
            if not path.is_relative_to(self.directory) or not path.is_file():
                raise ValueError(f"Input must be a file inside the case directory: {name}")
            if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise ValueError(f"Input hash mismatch: {name}")

    def provenance(self):
        inputs = dict(self.inputs)
        environment = {name: inputs[name] for name in self.environment}
        return {
            "case_id": self.case_id,
            "scope": self.scope,
            "original_targets": list(self.targets),
            "b0_script": self.script,
            "source_sha256": fingerprint(inputs),
            "environment_sha256": fingerprint(environment),
            "inputs": inputs,
            "environment": environment,
        }


CONCLUSIVE_BATCH_REASONS = {"proven", "cex", "determined"}
# Jasper can return a limit for the whole batch after proving one target.
PARTIAL_BATCH_REASONS = {
    "time_limit", "per_property_time_limit", "determined_or_skipped",
}


def classify(event):
    reason = event.get("raw_reason")
    if not isinstance(reason, str) or reason not in CONCLUSIVE_BATCH_REASONS | PARTIAL_BATCH_REASONS:
        return "inconclusive"
    if event.get("helper") != "0" or event.get("sst") != "0":
        return "inconclusive"
    if event.get("target_bound", "0") != "0":
        return "inconclusive"
    status = event.get("status")
    if status != event.get("validity_status"):
        return "inconclusive"
    if status == "proven":
        return "proven"
    if status == "cex":
        length = event.get("trace_length", "")
        if isinstance(length, str) and re.fullmatch(r"[1-9][0-9]*", length) and event.get("trace_id"):
            return "refuted"
    return "inconclusive"


def policy_matches(settings, records):
    if len(records) != 1:
        return False
    record = records[0]
    native_limit = record.get("prove_time_limit")
    if not isinstance(native_limit, str):
        return False
    # Jasper reports time values in seconds or as a compound d/h/m/s duration.
    duration = re.fullmatch(
        r"(?:(?P<days>[0-9]+)d)?(?:(?P<hours>[0-9]+)h)?"
        r"(?:(?P<minutes>[0-9]+)m)?(?:(?P<seconds>[0-9]+(?:\.[0-9]+)?)s?)?",
        native_limit,
    )
    if duration is None or not native_limit:
        return False
    units = {"days": 86400, "hours": 3600, "minutes": 60, "seconds": 1}
    seconds = sum(float(duration[key] or 0) * scale for key, scale in units.items())
    native_mode = record.get("engine_mode")
    if not isinstance(native_mode, str):
        return False
    # Jasper 2024.12 can report auto as the default portfolio's Tcl list.
    portfolio = native_mode.strip().removeprefix("{").removesuffix("}").split()
    native_auto = native_mode == "auto" or (
        len(portfolio) == 4
        and {engine.removeprefix("engine") for engine in portfolio} == {"Hp", "Ht", "B", "N"}
    )
    return (
        settings.engine_mode == "auto"
        and native_auto
        and settings.prove_limit_seconds == seconds
    )


def summarize(case, arm, result, artifact_manifest=None, input_error=None):
    """Select the latest initialized event for each original target."""
    latest = {}
    target_set = set(case.targets)
    unexpected = set()
    tool_error = False
    policy_records = []
    policy_after_proof = False
    for index, event in enumerate(result["events"]):
        if not isinstance(event, dict) or event.get("event") == "tool_error":
            tool_error = True
            continue
        if event.get("event") == "proof_policy":
            policy_records.append(event)
            policy_after_proof = bool(latest)
        if event.get("event") != "property" or event.get("query_kind") != "initialized":
            continue
        target = event.get("property")
        if not isinstance(target, str):
            tool_error = True
            continue
        if target in target_set:
            latest[target] = (index, event)
        else:
            unexpected.add(target)

    overconstrained = any(event.get("raw_reason") == "overconstrained" for _, event in latest.values())
    verified_policy = not policy_after_proof and policy_matches(case.settings, policy_records)
    usable = (
        ARMS[arm].executable
        and verified_policy
        and result["outcome"] == "completed"
        and result.get("returncode") == 0
        and not result.get("error")
        and not result.get("artifact_errors")
        and not result.get("sources_changed")
        and not result.get("retained_slot")
        and not tool_error
        and not overconstrained
        and not unexpected
        and latest.keys() == target_set
        and not input_error
    )
    targets = {}
    for target in case.targets:
        index, event = latest.get(target, (None, None))
        if event is None:
            verdict = "missing"
        else:
            verdict = classify(event) if usable else "inconclusive"
        targets[target] = {"verdict": verdict, "event_index": index, "native": event}

    verdicts = {target["verdict"] for target in targets.values()}
    case_verdict = "inconclusive"
    if verdicts == {"proven"}:
        case_verdict = "proven"
    elif "refuted" in verdicts:
        case_verdict = "refuted"

    artifact_manifest = artifact_manifest or {}
    has_b0_costs = arm == "B0"
    return {
        "schema_version": 1,
        "case": case.provenance(),
        "arm": arm,
        "policy": asdict(ARMS[arm]),
        "method_path": ARMS[arm].proof_path,
        "settings": asdict(case.settings),
        "execution": {
            "outcome": result["outcome"],
            "run_id": result["run_id"],
            "run_dir": result["run_dir"],
            "manifest": str(Path(result["run_dir"]) / "manifest.json"),
            "result": str(Path(result["run_dir"]) / "result.json"),
            "git": artifact_manifest.get("git"),
            "evidence_usable": usable,
            "unexpected_initialized_targets": sorted(unexpected),
            "missing_initialized_targets": sorted(target_set - latest.keys()),
            "integrity_error": input_error,
            "overconstrained": overconstrained,
            "native_policy_verified": verified_policy,
            "native_policy_events": policy_records,
        },
        "cost": {
            "wall_seconds_including_queue": result.get("elapsed_seconds"),
            "queue_seconds": artifact_manifest.get("queue_seconds"),
            "core_seconds": None,
            "generation_calls": 0 if has_b0_costs else None,
            "model_input_tokens": 0 if has_b0_costs else None,
            "model_output_tokens": 0 if has_b0_costs else None,
        },
        "case_verdict": case_verdict,
        "targets": targets,
    }


def native_task(case, arm, experiment_id):
    """Declare the semantics of the B0 native call. Nothing is inferred later.

    One invocation proves the whole pinned original-target roster, so it is one
    task with one span and one purpose; no per-target duration is invented.
    """
    return accounting.TaskMeta(
        backend="jasper", purpose="original_property", case_id=case.case_id, arm=arm,
        experiment_id=experiment_id, targets=tuple(case.targets),
        operations=("prove_original_target_roster",),
        role_scope="global",
        qualifiers={"context": "global", "stage": "initial",
                    "selected_original_targets": list(case.targets)},
        launch_requires=("verified_pinned_case_inputs", "shared_jasper_run_slot"),
        accept_requires=(),
    )


def run_case(case, arm, workspace_root, launch):
    """The B0 body. ``launch`` is the runner entry point this run should use.

    Both the accounted and the unaccounted path share this, so an unaccounted
    run is exactly the historical one.
    """
    case.verify_inputs()
    settings = case.settings
    result = launch(
        script=case.directory / case.script,
        label=f"{case.case_id}-{arm}",
        timeout=settings.watchdog_seconds,
        jobs=settings.engine_jobs,
        workspace_root=workspace_root,
        queue_timeout=settings.queue_timeout_seconds,
    )
    run_dir = Path(result["run_dir"])
    input_error = None
    try:
        case.verify_inputs()
    except (OSError, ValueError) as error:
        input_error = str(error)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("script_sha256") != dict(case.inputs)[case.script]:
        input_error = input_error or "Runner recorded a mismatched B0 script hash"
    summary = summarize(case, arm, result, manifest, input_error)
    (run_dir / "experiment.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def execute(case, arm, workspace_root=None, recorder=None):
    """Run one arm of one case. The coordinator owns the experiment envelope.

    Accounting is opt-in. Without an enabled recorder this returns immediately
    into the shared body with the plain runner: no envelope, no task record, no
    timing, no extra reads, and no accounting object of any kind.
    """
    policy = ARMS.get(arm)
    if policy is None or not policy.executable:
        raise ValueError(f"Unsupported execution arm: {arm}. Only B0 is implemented.")
    if recorder is None or not recorder.enabled:
        return run_case(case, arm, workspace_root, runner.run)
    experiment = accounting.Experiment.begin(
        recorder, case_id=case.case_id, arm=arm, targets=case.targets,
        execution_mode=case.settings.execution_mode,
        resource_policy=accounting.resource_policy(case.settings),
        provenance=case.provenance(), settings=asdict(case.settings),
    )
    meta = native_task(case, arm, experiment.experiment_id)

    def launch(**kwargs):
        return accounting.record_native(
            recorder, runner.run, meta, experiment=experiment, **kwargs)[0]

    outcome, summary, failure = "error", None, None
    try:
        summary = run_case(case, arm, workspace_root, launch)
        outcome = "completed"
        return summary
    except KeyboardInterrupt as error:
        outcome, failure = "cancelled", f"KeyboardInterrupt: {error}"
        raise
    except BaseException as error:
        failure = f"{type(error).__name__}: {error}"
        raise
    finally:
        # The envelope closes after input checking, the attempt and result
        # validation, which is exactly the latency this coordinator owns.
        experiment.finish(
            outcome=outcome,
            completion_route="b0_single_native_attempt",
            case_verdict=None if summary is None else summary["case_verdict"],
            evidence_usable=None if summary is None else summary["execution"]["evidence_usable"],
            error=failure,
            artifacts={} if summary is None else {
                "run_id": summary["execution"]["run_id"],
                "run_dir": summary["execution"]["run_dir"],
                "experiment_json": str(Path(summary["execution"]["run_dir"]) / "experiment.json"),
            },
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True, help="Path to a pinned JSON case manifest")
    parser.add_argument("--arm", choices=tuple(ARMS), default="B0")
    parser.add_argument("--workspace-root")
    # Accounting is off unless both of these are given together.
    parser.add_argument("--accounting-dir", type=Path,
                        help="Write experiment and task records under this directory")
    parser.add_argument("--execution-class", choices=accounting.EXECUTION_CLASSES,
                        help="Declare how this run was executed; required with --accounting-dir")
    args = parser.parse_args()
    try:
        recorder = accounting.recorder_for(args.accounting_dir, args.execution_class)
        summary = execute(Case.load(args.case), args.arm, args.workspace_root, recorder)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Experiment failed: {error}\n")
    print(json.dumps(summary))
    return 0 if summary["execution"]["evidence_usable"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
