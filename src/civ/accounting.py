"""Opt-in experiment timing and task accounting.

Activation is explicit: a caller supplies an accounting directory and an
execution class, or no record is written at all. Without a recorder every
wrapper here is a pass-through, so default behaviour and existing artifact bytes
are unchanged.

What this module measures, and what it refuses to:

* One external Jasper invocation is one task with one wall interval, measured by
  the coordinating process around the unchanged ``runner.run`` call. Jasper's
  internal processes, engines and CPU use are out of scope. Native property
  times stay raw diagnostics.
* The configured job limit and the configuration the native session reported
  back are recorded separately. The runner's manifest ``engine_jobs`` is the
  requested configuration written before launch; it is never evidence that the
  limit was applied, and a successful process launch is not that evidence
  either.
* The runner exports no launch flag, so launch is decided from evidence and is
  left ``null`` when the evidence is ambiguous rather than guessed.
* Case completion latency belongs to the coordinator's own monotonic envelope.
  It is never reconstructed from a sum of task spans, which would double-count
  overlapped work, and monotonic values are never subtracted across processes.
* Model token usage is recorded exactly as reported; unknown is not zero.
  Session cost snapshots are kept raw and are never converted into per-call
  charges.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import time
from typing import Any, Callable, Mapping, Optional
import uuid


SCHEMA_VERSION = 1
# Semantic purpose is explicit caller metadata from the measurement contract. It
# is never inferred from a free-form label, a script name or a wire task name.
PURPOSES = {
    "jasper": (
        "original_property", "cti", "support_property", "replay", "alignment", "bridge",
    ),
    "llm": ("generate_contract", "generate_helper", "generate_local_guarantees"),
    "framework": ("prepare", "validate", "transfer", "finalize"),
}
MIXED = "mixed"
EXECUTION_CLASSES = ("uninterrupted_automatic", "attended_manual", "development_control")
PROCESS_STATUSES = (
    "completed", "timeout", "error", "cancelled", "incomplete", "not_launched",
)
MARKERS = ("pause_begin", "pause_end", "note")
# The code whose identity decides what these records mean: the recorder, the
# summarizer, the evidence reader, both measured entry points and the provider
# and generation modules they measure.
OWNED_MODULE_FILES = (
    "accounting.py", "accounting_summary.py", "model_evidence.py",
    "measured_claude_provider.py", "claude_provider.py", "generation.py",
    "experiments.py", "helper_flow.py", "bh_accounting.py",
    "shared_gray_m2.py", "m2_accounting.py", "gray_contract_accounting.py",
    "runner.py", "gate.py",
)
JOB_TCL_SETTINGS = ("set_proofgrid_max_jobs", "set_proofgrid_max_local_jobs")
JOB_LIMIT_RANGE = (1, 2)
CLAMPING_NOTE = (
    "The runner rejects a job limit outside its policy range instead of clamping it, so a "
    "recorded request was never silently relabelled."
)
MANIFEST_JOBS_NOTE = (
    "The runner manifest records the requested job configuration before launch. It is not "
    "evidence that the limit was applied, and neither is a successful process launch."
)
APPLIED_JOBS_UNVERIFIED = "unverified_no_readback"
APPLIED_JOBS_NOTE = (
    "No current native script reports a proofgrid job readback, so the applied job limit is "
    "unverified. Only the engine mode and prove time limit are reported back by the session."
)
WRAPPER_SPAN_INCLUDES = (
    "Coordinator-measured span around the whole runner call: its own setup, gate wait, process "
    "run, artifact reading and cleanup. Starts earlier than the runner's own timer."
)
RUNNER_ELAPSED_INCLUDES = (
    "Runner-reported elapsed time. Starts after the runner's own setup and includes gate wait, "
    "process run and cleanup. Inside the wrapper span; never added to it."
)
QUEUE_WAIT_INCLUDES = (
    "Gate wait only, as recorded by the runner manifest. Already inside the runner elapsed time "
    "and the wrapper span; never added to either."
)
MODEL_WRAPPER_INCLUDES = (
    "Coordinator-measured span from issuing the request to holding a validated response, "
    "including transport and validation."
)
MODEL_CLI_INCLUDES = (
    "Duration reported by the model CLI for its own turn. Not the controller's request, "
    "transport and validation interval."
)
ADAPTER_ELAPSED_INCLUDES = (
    "Adapter-reported elapsed time for the provider call, inside the wrapper span."
)
LATENCY_INCLUDES = (
    "Coordinator monotonic span from beginning the declared experiment, including input "
    "checking, scheduling, queue waits, every attempt and result validation, to its terminal "
    "outcome."
)
# Outcomes the runner can only reach after it has waited on a started process.
LAUNCHED_OUTCOMES = (
    "completed", "tool_error", "watchdog_timeout", "artifact_error", "source_changed",
)
NATIVE_PROCESS_STATUS = {
    "completed": "completed",
    "artifact_error": "completed",
    "source_changed": "completed",
    "tool_error": "error",
    "watchdog_timeout": "timeout",
    "queue_timeout": "not_launched",
    "interrupted": "cancelled",
    "runner_error": "error",
    "cleanup_error": "error",
}


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n").encode()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def strict_seconds(value: Any, label: str) -> float:
    """A duration this process measured itself: it must be finite and nonnegative."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a number")
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{label} must be finite and nonnegative")
    return float(value)


def optional_seconds(value: Any) -> Optional[float]:
    """A duration reported by someone else: unusable becomes unknown, not zero."""
    try:
        return strict_seconds(value, "duration")
    except ValueError:
        return None


def interval(name: str, seconds: Any, includes: str, source: str, overlaps=()) -> dict:
    """One named interval that says what it includes and what it sits inside."""
    return {
        "name": name, "seconds": optional_seconds(seconds), "includes": includes,
        "source": source, "overlaps": list(overlaps),
    }


_PROVENANCE = None


def implementation_provenance() -> dict:
    """Identify the code that produced these records, not the benchmark source.

    The prepared native script of a real case lives outside the repository, so
    the runner's script-directory git metadata cannot identify this software.
    Module hashes are always recorded; repository metadata is recorded only when
    it is actually available, and a dirty worktree is reported as dirty rather
    than presented as a clean commit.
    """
    from . import runner  # local import: runner never imports this module

    global _PROVENANCE
    if _PROVENANCE is not None:
        # Read once per process: the recorded identity is only as good as the
        # standing requirement that these sources stay frozen while the process
        # runs, which the proof flows check separately for their own support.
        return _PROVENANCE
    here = Path(__file__).resolve().parent
    modules = {}
    for name in OWNED_MODULE_FILES:
        path = here / name
        modules[f"civ.{path.stem}"] = {
            "path": str(path), "sha256": file_digest(path),
        }
    repository = {"available": False, "commit": None, "worktree_status": None, "dirty": None}
    try:
        metadata = runner.git_metadata(Path(__file__).resolve())
    except (OSError, ValueError):
        metadata = None
    if isinstance(metadata, dict) and is_text(metadata.get("commit")):
        status = metadata.get("worktree_status")
        repository = {
            "available": True, "commit": metadata["commit"],
            "worktree_status": status,
            "dirty": bool(status) if isinstance(status, str) else None,
        }
    _PROVENANCE = {
        "modules": modules, "repository": repository,
        "note": "Implementation identity of the recorder, runner and controller. Distinct from "
                "the benchmark case source and environment hashes recorded beside it.",
    }
    return _PROVENANCE


def clock_metadata() -> dict:
    return {
        "host": socket.getfqdn(), "pid": os.getpid(), "source": "time.monotonic",
        "note": "Durations are measured by the process named here; monotonic values from "
                "different processes or hosts are never subtracted.",
    }


def file_digest(path: Path) -> Optional[str]:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def publish(path: Path, payload: Mapping[str, Any]) -> Path:
    """Publish one complete JSON record without ever clobbering an existing file.

    A fully written temporary file in the same directory is hard-linked into
    place: ``os.link`` fails with EEXIST rather than replacing, which
    ``os.replace`` cannot offer and which an exists check followed by a rename
    cannot promise without a race. A filesystem that cannot do this is refused
    outright instead of being silently downgraded.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json_bytes(payload)
    temporary = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    with temporary.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.link(temporary, path)
    except FileExistsError:
        temporary.unlink(missing_ok=True)
        raise ValueError(f"Refusing to republish an existing accounting record: {path}") from None
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise OSError(
            "This filesystem does not support no-clobber hard-link publication, so complete "
            f"accounting records cannot be published safely: {exc}"
        ) from exc
    temporary.unlink(missing_ok=True)
    return path


class NullRecorder:
    """The disabled recorder: same surface, no files, no directory."""

    enabled = False
    directory = None
    execution_class = None

    def write_start(self, kind: str, identifier: str, payload: Mapping[str, Any]):
        return None

    def write_final(self, kind: str, identifier: str, payload: Mapping[str, Any]):
        return None


class Recorder:
    """Write independent per-task and per-experiment files under one directory.

    Each record has its own file named by an opaque UUID, so there is no shared
    append-only log and no shared mutable counter.
    """

    enabled = True

    def __init__(self, directory, execution_class):
        if execution_class not in EXECUTION_CLASSES:
            raise ValueError(f"Execution class must be one of {', '.join(EXECUTION_CLASSES)}")
        self.directory = Path(directory).resolve()
        self.execution_class = execution_class
        for kind in ("experiments", "tasks"):
            (self.directory / kind).mkdir(parents=True, exist_ok=True)

    def path(self, kind: str, identifier: str, final: bool) -> Path:
        if kind not in ("experiments", "tasks"):
            raise ValueError("Unknown record kind")
        suffix = ".json" if final else ".start.json"
        return self.directory / kind / f"{identifier}{suffix}"

    def write_start(self, kind, identifier, payload):
        return publish(self.path(kind, identifier, False), payload)

    def write_final(self, kind, identifier, payload):
        return publish(self.path(kind, identifier, True), payload)


def recorder_for(directory=None, execution_class=None):
    """Explicit opt-in: both arguments or neither. Nothing is read from the environment."""
    if directory is None and execution_class is None:
        return NullRecorder()
    if directory is None or execution_class is None:
        raise ValueError(
            "Accounting needs both an output directory and an explicit execution class"
        )
    return Recorder(directory, execution_class)


@dataclass(frozen=True)
class TaskMeta:
    """Caller-declared identity and semantics of one task. Nothing is inferred."""

    backend: str
    purpose: str
    case_id: str
    arm: str
    experiment_id: Optional[str] = None
    group_id: Optional[str] = None
    parent_task_id: Optional[str] = None
    leaf: bool = True
    attempt: int = 1
    iteration: Optional[int] = None
    purpose_mix: tuple = ()
    operations: tuple = ()
    role_scope: Optional[str] = None
    targets: tuple = ()
    qualifiers: dict = field(default_factory=dict)
    launch_requires: tuple = ()
    accept_requires: tuple = ()
    note: Optional[str] = None

    def __post_init__(self):
        allowed = PURPOSES.get(self.backend)
        if allowed is None:
            raise ValueError(f"Backend must be one of {', '.join(sorted(PURPOSES))}")
        if self.purpose == MIXED:
            if len(self.purpose_mix) < 2 or not set(self.purpose_mix) <= set(allowed):
                raise ValueError(
                    "A mixed task must list at least two declared purposes of its own backend"
                )
        elif self.purpose not in allowed:
            raise ValueError(f"Purpose {self.purpose!r} is not declared for {self.backend}")
        elif self.purpose_mix:
            raise ValueError("Only a mixed task may list a purpose mix")
        if not isinstance(self.case_id, str) or not self.case_id.strip():
            raise ValueError("A task needs a case id")
        if not isinstance(self.arm, str) or not self.arm.strip():
            raise ValueError("A task needs an arm")
        if isinstance(self.attempt, bool) or not isinstance(self.attempt, int) or self.attempt < 1:
            raise ValueError("Attempt must be a positive integer")
        # An empty group would be dropped silently when the record is written.
        if self.group_id is not None and not is_text(self.group_id):
            raise ValueError("group_id must be nonempty text when it is given")

    def record(self) -> dict:
        return {
            "backend": self.backend, "purpose": self.purpose,
            "purpose_mix": list(self.purpose_mix), "operations": list(self.operations),
            "case_id": self.case_id, "arm": self.arm,
            "experiment_id": self.experiment_id,
            "group_id": self.group_id or self.experiment_id,
            "parent_task_id": self.parent_task_id, "leaf": bool(self.leaf),
            "attempt": self.attempt, "iteration": self.iteration,
            "role_scope": self.role_scope, "targets": list(self.targets),
            "qualifiers": dict(self.qualifiers),
            # What must exist before this task can start, kept apart from what
            # must be proved before its result may be accepted.
            "launch_requires": list(self.launch_requires),
            "accept_requires": list(self.accept_requires),
            "note": self.note,
        }


class Experiment:
    """One declared experiment envelope owned by the coordinating process."""

    def __init__(self, recorder, record, started):
        self.recorder = recorder
        self.record = record
        self.started = started
        self.experiment_id = record["experiment_id"]
        self.tasks = []
        self.markers = []
        self.finished = False

    @classmethod
    def begin(cls, recorder, *, case_id, arm, targets, execution_mode, resource_policy,
              provenance=None, settings=None, repetition=1, seed=None, note=None):
        recorder = recorder or NullRecorder()
        if isinstance(repetition, bool) or not isinstance(repetition, int) or repetition < 1:
            raise ValueError("Repetition must be a positive integer")
        started = time.monotonic()
        if not recorder.enabled:
            # Disabled: measure nothing, read nothing, write nothing.
            return cls(recorder, {"experiment_id": uuid.uuid4().hex, "state": "disabled"}, started)
        provenance = dict(provenance or {})
        record = {
            "schema_version": SCHEMA_VERSION, "kind": "experiment",
            "experiment_id": uuid.uuid4().hex, "case_id": case_id, "arm": arm,
            "repetition": repetition, "seed": seed,
            "original_targets": list(targets),
            "execution_mode": execution_mode, "resource_policy": dict(resource_policy),
            "execution_class": recorder.execution_class,
            "source_sha256": provenance.get("source_sha256"),
            "environment_sha256": provenance.get("environment_sha256"),
            "settings": dict(settings or {}),
            "implementation": implementation_provenance(),
            "clock": clock_metadata(), "start_utc": utc_now(), "note": note,
        }
        instance = cls(recorder, record, started)
        recorder.write_start("experiments", instance.experiment_id, dict(record, state="started"))
        return instance

    def add_task(self, record: Mapping[str, Any]) -> None:
        """Register a child task by identity only; child spans are never summed here."""
        self.tasks.append({
            "task_id": record["task_id"], "backend": record["backend"],
            "purpose": record["purpose"], "process_status": record["process_status"],
            "launch_count": record.get("launch", {}).get("count"),
        })

    def mark(self, kind: str, note: Optional[str] = None) -> dict:
        """Record one explicit marker, published immediately in its own file.

        Markers survive a crash that never reaches ``finish``, so a declared
        pause is evidence rather than a claim made at the end. Nothing is ever
        inferred from a gap.
        """
        if kind not in MARKERS:
            raise ValueError(f"Marker must be one of {', '.join(MARKERS)}")
        marker = {
            "marker": kind, "utc": utc_now(), "note": note,
            "offset_seconds": strict_seconds(time.monotonic() - self.started, "marker offset"),
        }
        self.markers.append(marker)
        if self.recorder.enabled:
            record = dict(marker, schema_version=SCHEMA_VERSION, kind="marker",
                          experiment_id=self.experiment_id, marker_id=uuid.uuid4().hex,
                          sequence=len(self.markers))
            publish(self.recorder.directory / "experiments"
                    / f"{self.experiment_id}.{record['marker_id']}.marker.json", record)
        return marker

    def unmatched_markers(self) -> int:
        """How many declared pauses were never closed. Visible, not hidden."""
        open_pauses = 0
        for marker in self.markers:
            if marker["marker"] == "pause_begin":
                open_pauses += 1
            elif marker["marker"] == "pause_end" and open_pauses:
                open_pauses -= 1
        return open_pauses

    def declared_pause_seconds(self) -> Optional[float]:
        """Sum only paired explicit pause markers, and keep it beside the envelope."""
        total, pairs, opened = 0.0, 0, None
        for marker in self.markers:
            if marker["marker"] == "pause_begin" and opened is None:
                opened = marker["offset_seconds"]
            elif marker["marker"] == "pause_end" and opened is not None:
                total += max(0.0, marker["offset_seconds"] - opened)
                pairs += 1
                opened = None
        if opened is not None:
            # A pause that was never closed is unknown, not zero.
            return None
        return total if pairs else None

    def finish(self, *, outcome, completion_route=None, case_verdict=None,
               evidence_usable=None, artifacts=None, error=None) -> dict:
        if self.finished:
            raise ValueError("This experiment envelope was already finished")
        self.finished = True
        if not self.recorder.enabled:
            return {}
        latency = strict_seconds(time.monotonic() - self.started, "case latency")
        paused = self.declared_pause_seconds()
        incomplete = outcome == "incomplete"
        record = dict(
            self.record,
            state="finished", outcome=outcome, completion_route=completion_route,
            case_verdict=case_verdict, evidence_usable=evidence_usable, error=error,
            finish_utc=utc_now(),
            case_latency_seconds=None if incomplete else latency,
            case_latency_status="incomplete" if incomplete else "measured",
            case_latency_includes=LATENCY_INCLUDES,
            declared_pause_seconds=paused,
            unmatched_pause_markers=self.unmatched_markers(),
            pause_policy="Only explicitly declared markers are counted; idle time is never "
                         "inferred from a gap and never subtracted from the envelope.",
            markers=list(self.markers), tasks=list(self.tasks),
            artifacts=dict(artifacts or {}),
        )
        self.recorder.write_final("experiments", self.experiment_id, record)
        return record


def resource_policy(settings) -> dict:
    """The configured, declared resource policy of one experiment."""
    return {
        "simultaneous_jasper_processes": 1,
        "simultaneous_model_sessions": 1,
        "job_limit_requested": getattr(settings, "engine_jobs", None),
        "tcl_settings": list(JOB_TCL_SETTINGS),
        "engine_mode_requested": getattr(settings, "engine_mode", None),
        "prove_limit_seconds": getattr(settings, "prove_limit_seconds", None),
        "watchdog_seconds": getattr(settings, "watchdog_seconds", None),
        "queue_timeout_seconds": getattr(settings, "queue_timeout_seconds", None),
        "note": "A configured job limit, not a measurement of cores or engines. The shared "
                "capacity guard is not a per-case allocation policy.",
    }


def launch_evidence(result: Optional[Mapping[str, Any]]) -> dict:
    """Decide from evidence alone whether an external process was launched.

    The runner exports no launch flag. Positive evidence: it waited on a process
    and holds a return code, the tool wrote console output, the session captured
    native events, or the completion marker exists. Negative evidence: the gate
    wait timed out before any launch. Anything else stays unknown.
    """
    basis = []
    if result is None:
        return {"count": None, "uncertain": True, "basis": ["no_runner_result"]}
    outcome = result.get("outcome")
    if result.get("returncode") is not None:
        basis.append("returncode_present")
    if outcome in LAUNCHED_OUTCOMES:
        basis.append("outcome_after_process_wait")
    if any(isinstance(event, dict) for event in result.get("events", ()) or ()):
        basis.append("native_events_present")
    run_dir = result.get("run_dir")
    if isinstance(run_dir, str):
        directory = Path(run_dir)
        try:
            if (directory / "console.log").stat().st_size > 0:
                basis.append("console_output_nonempty")
        except OSError:
            pass
        if (directory / "script-completed").exists():
            basis.append("script_completed_marker")
    if basis:
        return {"count": 1, "uncertain": False, "basis": basis}
    if outcome == "queue_timeout":
        return {"count": 0, "uncertain": False, "basis": ["queue_timeout_before_launch"]}
    return {"count": None, "uncertain": True, "basis": ["no_positive_or_negative_evidence"]}


def slot_state(result: Optional[Mapping[str, Any]], launch: Mapping[str, Any]) -> dict:
    """What is known about the shared run slot, without guessing."""
    acquired = None
    if result is not None and result.get("outcome") == "queue_timeout":
        acquired = False
    elif launch["count"] == 1:
        acquired = True
    return {
        "acquired": acquired,
        "retained": None if result is None else result.get("retained_slot"),
    }


def configured_native(run_kwargs: Mapping[str, Any], manifest: Mapping[str, Any]) -> dict:
    """The requested configuration, with the exact settings it drives."""
    return {
        "job_limit_requested": run_kwargs.get("jobs"),
        "tcl_settings": list(JOB_TCL_SETTINGS),
        "job_limit_policy_range": list(JOB_LIMIT_RANGE),
        "clamped": False, "clamping_note": CLAMPING_NOTE,
        "manifest_engine_jobs": manifest.get("engine_jobs"),
        "manifest_note": MANIFEST_JOBS_NOTE,
        "watchdog_seconds": run_kwargs.get("timeout"),
        "queue_timeout_seconds": run_kwargs.get("queue_timeout"),
        "label": run_kwargs.get("label"),
    }


def applied_native(result: Optional[Mapping[str, Any]]) -> dict:
    """Only the configuration the native session itself reported back."""
    events = [
        event for event in ((result or {}).get("events") or ())
        if isinstance(event, dict) and event.get("event") == "proof_policy"
    ]
    applied = {
        "job_limit": None, "job_limit_evidence": APPLIED_JOBS_UNVERIFIED,
        "job_limit_note": APPLIED_JOBS_NOTE,
        "engine_mode": None, "prove_time_limit": None,
        "proof_policy_events": len(events),
        "source": "native_proof_policy_event" if len(events) == 1 else "unavailable",
    }
    if len(events) == 1:
        applied["engine_mode"] = events[0].get("engine_mode")
        applied["prove_time_limit"] = events[0].get("prove_time_limit")
    return applied


RAW_PROPERTY_FIELDS = (
    "property", "query_kind", "status", "validity_status", "raw_reason", "target_bound",
    "trace_id", "trace_length", "helper", "sst", "time",
)


def native_diagnostics(result: Optional[Mapping[str, Any]]) -> dict:
    """Raw per-query native fields, copied verbatim and never interpreted here.

    These are the operations one invocation performed, with the tool's own
    reported fields. They are not a verdict: classification belongs to the
    controller's own summary, which the envelope references.
    """
    outcomes, times = [], []
    for event in ((result or {}).get("events") or ()):
        if not isinstance(event, dict) or event.get("event") != "property":
            continue
        outcomes.append({key: event.get(key) for key in RAW_PROPERTY_FIELDS if key in event})
        if "time" in event:
            times.append({
                "property": event.get("property"), "query_kind": event.get("query_kind"),
                "time": event.get("time"), "raw_reason": event.get("raw_reason"),
            })
    return {
        "property_outcomes": outcomes,
        "property_outcomes_note": "Raw tool fields per query, not a proof verdict.",
        "native_property_times": times,
        "note": "Raw tool diagnostics for individual queries. Not the cost of starting, "
                "elaborating and running Jasper, not CPU time, and never added to a span.",
    }


def native_artifacts(result: Optional[Mapping[str, Any]]) -> dict:
    if result is None:
        return {}
    run_dir = result.get("run_dir")
    artifacts = {
        "run_id": result.get("run_id"), "run_dir": run_dir,
        "outcome": result.get("outcome"), "returncode": result.get("returncode"),
        "error": result.get("error"),
    }
    if isinstance(run_dir, str):
        directory = Path(run_dir)
        for name in ("manifest.json", "result.json", "console.log", "events.jsonl"):
            path = directory / name
            artifacts[name.replace(".", "_")] = str(path) if path.exists() else None
        artifacts["manifest_sha256"] = file_digest(directory / "manifest.json")
        artifacts["result_sha256"] = file_digest(directory / "result.json")
    return artifacts


def read_manifest(result: Optional[Mapping[str, Any]]) -> dict:
    run_dir = (result or {}).get("run_dir")
    if not isinstance(run_dir, str):
        return {}
    try:
        manifest = json.loads((Path(run_dir) / "manifest.json").read_bytes())
    except (OSError, ValueError):
        return {}
    return manifest if isinstance(manifest, dict) else {}


def evidence_problems(result: Optional[Mapping[str, Any]]) -> list:
    """Spent time with unusable proof evidence is still recorded as spent."""
    if result is None:
        return ["no_runner_result"]
    problems = []
    if result.get("sources_changed"):
        problems.append("sources_changed")
    if result.get("artifact_errors"):
        problems.append("artifact_errors")
    if result.get("retained_slot"):
        problems.append("retained_slot")
    if result.get("error"):
        problems.append("runner_error_message")
    return problems


PROOF_OUTCOME_AUTHORITY = {
    "authority": "controller_experiment_summary",
    "note": "This task records the raw native fields of its own queries. The proof verdict is "
            "decided by the controller's summary, which the experiment envelope references; it "
            "is never written back into this immutable record.",
}


def record_native(recorder, launch: Callable[..., dict], meta: TaskMeta, *,
                  experiment: Optional[Experiment] = None, **run_kwargs):
    """Measure one external Jasper invocation around an unchanged runner call.

    ``launch`` is supplied by the caller and invoked with exactly the keyword
    arguments given here, so the controller keeps ownership of the runner entry
    point and the call is unchanged in both modes. Returns the runner result and
    the task record, which is ``None`` only when no recorder is active.
    """
    recorder = recorder or NullRecorder()
    if meta.backend != "jasper":
        raise ValueError("record_native records Jasper tasks only")
    task_id = uuid.uuid4().hex
    start = {}
    if recorder.enabled:
        start = {
            "schema_version": SCHEMA_VERSION, "kind": "task", "task_id": task_id,
            **meta.record(),
            "clock": clock_metadata(), "submitted_utc": utc_now(), "start_utc": utc_now(),
            "state": "started", "requested": configured_native(run_kwargs, {}),
        }
        recorder.write_start("tasks", task_id, start)
    started = time.monotonic()
    result, failure, status = None, None, "incomplete"
    try:
        result = launch(**run_kwargs)
        status = NATIVE_PROCESS_STATUS.get(result.get("outcome"), "incomplete")
    except KeyboardInterrupt as exc:
        failure, status = f"KeyboardInterrupt: {exc}", "cancelled"
        raise
    except BaseException as exc:  # recorded, then re-raised unchanged
        failure, status = f"{type(exc).__name__}: {exc}", "error"
        raise
    finally:
        wrapper_seconds = time.monotonic() - started
        record = None
        if not recorder.enabled:
            manifest, launched = {}, None
        else:
            # A result that is not the runner's own record is no evidence at
            # all, and reading it must never mask the caller's failure.
            observed = result if isinstance(result, dict) else None
            manifest = read_manifest(observed)
            launched = launch_evidence(observed)
            record = dict(
                start, state="finished", finish_utc=utc_now(),
                process_status=status, failure=failure,
                # A setup failure before any runner result is still spent time.
                failure_stage=None if failure is None else (
                    "before_runner_result" if observed is None else "after_runner_result"),
                proof_outcome=None, proof_outcome_evidence=PROOF_OUTCOME_AUTHORITY,
                execution_class=recorder.execution_class,
                # A standalone native task has no envelope, so it carries the
                # declared class and the code identity itself.
                **({} if experiment is not None
                   else {"implementation": implementation_provenance()}),
                primary_interval="wrapper_span",
                intervals=[
                    interval("wrapper_span", wrapper_seconds, WRAPPER_SPAN_INCLUDES,
                             "accounting_wrapper"),
                    interval("runner_elapsed", (observed or {}).get("elapsed_seconds"),
                             RUNNER_ELAPSED_INCLUDES, "runner_result", ("wrapper_span",)),
                    interval("queue_wait", manifest.get("queue_seconds"), QUEUE_WAIT_INCLUDES,
                             "runner_manifest", ("wrapper_span", "runner_elapsed")),
                ],
                launch=launched, slot=slot_state(observed, launched),
                requested=configured_native(run_kwargs, manifest),
                applied=applied_native(observed),
                diagnostics=native_diagnostics(observed),
                evidence_usable=bool(observed) and not evidence_problems(observed)
                and observed.get("outcome") == "completed",
                evidence_problems=evidence_problems(observed),
                artifacts=native_artifacts(observed),
            )
            try:
                recorder.write_final("tasks", task_id, record)
            except (OSError, ValueError):
                # A publication failure must not mask the original failure.
                if failure is None:
                    raise
            if experiment is not None:
                experiment.add_task(record)
    return result, record


def model_evidence(call_result: Any) -> dict:
    """Read what a provider result reports, leaving anything absent unknown."""
    usage = getattr(call_result, "usage", None)
    reported = None
    if isinstance(usage, Mapping):
        reported = dict(usage)
    elif isinstance(usage, (tuple, list)) and usage:
        try:
            reported = dict(usage)
        except (TypeError, ValueError):
            reported = None
    request = getattr(call_result, "request", None)
    payload = getattr(request, "payload", None)
    stdout = getattr(call_result, "stdout", None)
    return {
        "backend_id": getattr(call_result, "backend_id", None),
        "model_id": getattr(call_result, "model_id", None),
        "outcome": getattr(call_result, "outcome", None),
        "error": getattr(call_result, "error", None),
        "request_sha256": hashlib.sha256(payload).hexdigest() if isinstance(payload, bytes) else None,
        "response_sha256": hashlib.sha256(stdout).hexdigest() if isinstance(stdout, bytes) else None,
        "adapter_elapsed_seconds": getattr(call_result, "elapsed_seconds", None),
        "usage": reported,
        "usage_known": reported is not None,
        "usage_note": "Token counts exactly as reported by the backend. Unknown usage is "
                      "recorded as unknown, never as zero.",
    }


GENERATED_OUTCOME = "generated"
MODEL_LAUNCH_NOTE = (
    "A returned provider result is not evidence that an external model process ran: the same "
    "object can report a refused or unreadable response. Without provider-side evidence or an "
    "explicit caller attestation the launch stays unknown."
)
MODEL_SCOPE_NOTE = (
    "This wrapper measures one controller-side invocation attempt. Launch, completed turn and "
    "session evidence come from the provider's own artifacts or an explicit caller attestation "
    "when one is available and validates; without that they stay unknown."
)


def model_launch(outcome: Any, attestation: Optional[Mapping[str, Any]]) -> dict:
    """Evidence of an external model launch, which a return value is not."""
    if isinstance(attestation, Mapping) and attestation.get("completed_turn") is True:
        source = attestation.get("source")
        return {
            "count": 1, "uncertain": False,
            "basis": [f"caller_attestation:{source}" if is_text(source) else "caller_attestation"],
            "attestation": dict(attestation), "note": MODEL_LAUNCH_NOTE,
        }
    return {
        "count": None, "uncertain": True,
        "basis": ["provider_result_returned"] if outcome is not None
        else ["no_provider_result"],
        "attestation": dict(attestation) if isinstance(attestation, Mapping) else None,
        "note": MODEL_LAUNCH_NOTE,
    }


UNTRUSTED_EVIDENCE = (
    "The provider artifacts disagree with this turn or could not be read, so no launch, turn, "
    "token or cost fact from them is counted. The measured wall time and the raw evidence are "
    "kept."
)


def unreadable_evidence(record: dict, reasons, *, skipped=None) -> dict:
    """No usable artifacts: nothing is counted, the measured time is kept.

    This also replaces any caller attestation: a directory that could not be
    read or must not be read never falls back to a claim about the same turn.
    """
    merged = dict(record)
    merged["evidence_trusted"] = False
    merged["untrusted_evidence_reasons"] = list(reasons)
    merged["untrusted_evidence_note"] = UNTRUSTED_EVIDENCE
    if skipped is not None:
        merged["turn_evidence_skipped"] = skipped
    basis = ["untrusted_turn_evidence"]
    merged["launch_attempts"] = {"command_launch_attempts": None, "basis": basis,
                                 "untrusted": True}
    merged["completed_turns"] = {"count": None, "basis": basis, "untrusted": True}
    merged["launch"] = {"count": None, "uncertain": True, "basis": basis,
                        "note": UNTRUSTED_EVIDENCE}
    return merged


def merge_turn_evidence(record: dict, evidence: Mapping[str, Any]) -> dict:
    """Let the provider's own artifacts speak, but only when they agree with this turn.

    Trusted artifacts replace the launch state, the identity, the usage and the
    session snapshots. Untrusted artifacts are retained in full as evidence and
    counted as nothing: the counts become explicit unknowns carrying their
    reasons, and the measured interval is untouched either way.
    """
    merged = dict(record)
    merged["turn_evidence"] = dict(evidence)
    merged["evidence_trusted"] = bool(evidence["evidence_trusted"])
    merged["rejections"] = list(evidence["rejections"])
    merged["artifacts"] = dict(evidence["artifacts"])
    if not merged["evidence_trusted"]:
        return unreadable_evidence(
            merged, list(evidence["problems"]) + list(evidence["conflicts"]))
    merged["launch"] = dict(evidence["launch"])
    merged["launch_attempts"] = evidence["attempts"]
    merged["completed_turns"] = evidence["completed_turns"]
    model = dict(merged.get("model") or {})
    for key, value in evidence["model"].items():
        if value is not None or key not in model:
            model[key] = value
    merged["model"] = model
    if evidence["cost_snapshots"]:
        merged["session_cost_snapshots"] = list(evidence["cost_snapshots"])
    return merged


def record_model(recorder, call: Callable[[], Any], meta: TaskMeta, *,
                 experiment: Optional[Experiment] = None, session=None,
                 cli_duration_seconds=None, cost_snapshots=(), launch_attestation=None,
                 evidence_dir=None, evidence_expected=None):
    """Measure one controller-side model invocation attempt.

    The wrapper span is the controller's own request-to-validated-response
    interval. A CLI-reported duration, when available, is stored separately and
    labelled as the CLI's own turn, never as the whole call. Session cost
    snapshots are retained raw and ordered: they are cumulative for their
    session and are never summed, differenced or turned into a per-call charge.

    A returned provider result does not establish that an external model
    process ran, so the launch count stays unknown unless the caller attests to
    a completed turn or ``evidence_dir`` points at the provider's own artifact
    directory, which is read once after the call and decides launch, identity,
    usage and cost when it agrees with this turn. ``evidence_dir`` may be a
    callable resolved after the call: it returns the directory, ``None``, or a
    reason string when the caller has learned it must not read one.
    """
    recorder = recorder or NullRecorder()
    if meta.backend != "llm":
        raise ValueError("record_model records model tasks only")
    task_id = uuid.uuid4().hex
    start = {}
    if recorder.enabled:
        start = {
            "schema_version": SCHEMA_VERSION, "kind": "task", "task_id": task_id,
            **meta.record(), "clock": clock_metadata(),
            "submitted_utc": utc_now(), "start_utc": utc_now(), "state": "started",
            "model_session": dict(session or {}),
        }
        recorder.write_start("tasks", task_id, start)
    started = time.monotonic()
    outcome, failure, status = None, None, "incomplete"
    try:
        outcome = call()
        # Returning is not success: a provider result can report a refusal, and
        # a result that reports nothing resolves nothing.
        reported = getattr(outcome, "outcome", None)
        if outcome is None or not is_text(reported):
            status = "incomplete"
        else:
            status = "completed" if reported == GENERATED_OUTCOME else "error"
    except KeyboardInterrupt as exc:
        failure, status = f"KeyboardInterrupt: {exc}", "cancelled"
        raise
    except BaseException as exc:
        # A declared timeout is recorded as one, and the original failure is
        # re-raised unchanged either way.
        failure = f"{type(exc).__name__}: {exc}"
        status = "timeout" if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)) \
            else "error"
        raise
    finally:
        wrapper_seconds = time.monotonic() - started
        record = None
        if recorder.enabled:
            evidence = model_evidence(outcome) if outcome is not None else {"usage_known": False}
            intervals = [
                interval("wrapper_span", wrapper_seconds, MODEL_WRAPPER_INCLUDES,
                         "accounting_wrapper"),
                interval("adapter_reported_elapsed", evidence.get("adapter_elapsed_seconds"),
                         ADAPTER_ELAPSED_INCLUDES, "provider_result", ("wrapper_span",)),
            ]
            if cli_duration_seconds is not None:
                intervals.append(interval("model_cli_duration", cli_duration_seconds,
                                          MODEL_CLI_INCLUDES, "model_cli", ("wrapper_span",)))
            record = dict(
                start, state="finished", finish_utc=utc_now(),
                process_status=status, failure=failure,
                primary_interval="wrapper_span", intervals=intervals,
                invocation_attempted=True,
                launch=model_launch(outcome, launch_attestation),
                scope_note=MODEL_SCOPE_NOTE,
                execution_class=recorder.execution_class,
                # A standalone task has no envelope, so it carries the code
                # identity itself rather than losing it.
                **({} if experiment is not None
                   else {"implementation": implementation_provenance()}),
                model=evidence,
                session_cost_snapshots=[dict(snapshot) for snapshot in cost_snapshots],
                cost_note="Raw cumulative session snapshots with their session identity. Never "
                          "summed per response and never converted into a per-call charge.",
            )
            if evidence_dir is not None:
                from .model_evidence import read_turn_evidence

                try:
                    # Resolved inside the guard: a resolver that fails must not
                    # mask the original failure or lose this record.
                    directory = evidence_dir() if callable(evidence_dir) else evidence_dir
                    expected = dict(evidence_expected or {})
                    stdout = getattr(outcome, "stdout", None)
                    if isinstance(stdout, bytes):
                        # The returned bytes must be the persisted response.
                        expected["response_sha256"] = hashlib.sha256(stdout).hexdigest()
                    if isinstance(directory, str):
                        record = unreadable_evidence(record, [directory], skipped=directory)
                    elif directory is None:
                        record = unreadable_evidence(
                            record, ["no provider artifact directory was resolved"])
                    else:
                        record = merge_turn_evidence(
                            record, read_turn_evidence(directory, expected=expected))
                except Exception as exc:  # recorded as unreadable, never raised here
                    record = unreadable_evidence(
                        record, [f"evidence could not be read: {type(exc).__name__}: {exc}"])
            try:
                recorder.write_final("tasks", task_id, record)
            except (OSError, ValueError):
                if failure is None:
                    raise
            if experiment is not None:
                experiment.add_task(record)
    return outcome, record
