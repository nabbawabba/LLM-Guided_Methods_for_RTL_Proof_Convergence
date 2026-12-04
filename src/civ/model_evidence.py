"""Read one Claude CLI provider turn from the artifacts the provider itself wrote.

Every fact here comes from files the adapter writes into its own artifact
directory, read after the call returned. Nothing is inferred from a function
having returned, nothing is written back, and a missing file is recorded as
missing rather than guessed.

Distinctions these records keep apart:

* ``launch.json`` is written before the process starts, so it is an *attempt*
  and never proof that a model process ran. A missing or malformed launch record
  is not evidence of zero attempts either: it is unknown. Only the call's own
  lifecycle, which this reader cannot see, can establish that nothing started.
* ``completion.json`` is written as soon as the CLI result parses, which happens
  **before** candidate validation. A rejected candidate batch can follow a
  completed, paid turn, and that turn still counts - but only if the record
  itself says ``completed_turn`` with one launch attempt and the identity the
  caller requested. A record that is absent, truncated, empty or disagreeing
  establishes nothing.
* ``num_turns`` is a CLI-internal counter for one invocation. It is retained raw
  and is never a call count.
* ``last-message.json`` is the model's candidates-only answer. The normalized
  response the adapter returns is a different artifact.
"""

import hashlib
import json
from pathlib import Path

from .claude_provider import BACKEND_ID
from .generation import unique_object


SCHEMA_VERSION = 1
SOURCE = "claude_cli_provider_artifacts"
MAX_RECORD_BYTES = 1 << 20
RECORD_FILES = ("invocation.json", "launch.json", "completion.json", "rejection.json",
                "validation.json", "request.json")
# Kept by size and hash only; the first two are answers, not records.
PLAIN_FILES = ("last-message.json", "normalized-response.json", "prompt.txt", "schema.json",
               "stdout.json", "stderr.raw")
HASHED_PLAIN = ("last-message.json", "normalized-response.json")
# requested key -> the field the adapter writes. Each record is checked against
# the fields it actually carries: the completion carries full identity, the
# launch and envelope-rejection records carry model and session, and the
# candidate-validation record carries only its task.
IDENTITY = (("model", "requested_model"), ("session_id", "session_id"),
            ("session_mode", "session_mode"), ("task", "task"), ("effort", "effort"))
LAUNCH_IDENTITY = (("model", "requested_model"), ("session_id", "session_id"))
VALIDATION_IDENTITY = (("task", "task"),)
VALIDATION_FIELDS = {"outcome", "error", "task", "contract_dialect"}
# The adapter launches its command once per invocation and records exactly that.
NATIVE_ATTEMPTS = 1
COST_COMPLETENESS = "unknown_at_turn_boundary"
NUM_TURNS_NOTE = (
    "A CLI-internal turn counter for one invocation. It is not a launch attempt, not a "
    "completed turn and not a billing unit, and it is never counted as a call."
)
LAUNCH_NOTE = (
    "An attempt record is written before the process starts, so an attempt is not a launch. A "
    "launch is counted only from output or from a usable completion or rejection record."
)
ANSWER_NOTE = (
    "last-message.json is the model's candidates-only answer; normalized-response.json is the "
    "exact response the adapter returned. They are different bytes and are hashed separately."
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def counted(value):
    """A nonnegative integer that is not a disguised boolean."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def text(value):
    return isinstance(value, str) and bool(value.strip())


def refuse_constant(name):
    raise ValueError(f"non-finite JSON constant {name}")


def read_record(path, problems):
    """Read one optional JSON record; absent is absent, unreadable is a problem.

    Duplicate keys and non-finite numbers are refused here, so a malformed
    record can never become a usable count or cost.
    """
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return None, None, None
    except OSError as exc:
        problems.append(f"{path.name}: unreadable ({exc})")
        return None, None, None
    if len(data) > MAX_RECORD_BYTES:
        problems.append(f"{path.name}: larger than {MAX_RECORD_BYTES} bytes")
        return None, digest(data), len(data)
    try:
        value = json.loads(data, object_pairs_hook=unique_object, parse_constant=refuse_constant)
    except (ValueError, RecursionError) as exc:
        problems.append(f"{path.name}: not readable JSON ({exc})")
        return None, digest(data), len(data)
    if not isinstance(value, dict):
        problems.append(f"{path.name}: not a JSON object")
        return None, digest(data), len(data)
    return value, digest(data), len(data)


def identity_conflicts(record, want, fields, source):
    """Requested identity must be present and equal; absent is a conflict, not a pass."""
    conflicts = []
    for key, field in fields:
        expected = want.get(key)
        if expected is None:
            continue
        if field not in record:
            conflicts.append(f"{source}.{field} is absent but {expected!r} was requested")
        elif record[field] != expected:
            conflicts.append(
                f"{source}.{field} is {record[field]!r} but {expected!r} was requested")
    return conflicts


def completion_facts(record, want):
    """Is this a completion record that establishes one completed turn?"""
    if record is None:
        return False, [], []
    conflicts = identity_conflicts(record, want, IDENTITY, "completion")
    problems = []
    if record.get("completed_turn") is not True:
        problems.append("completion.completed_turn is not true")
    attempts = record.get("command_launch_attempts")
    if not counted(attempts) or attempts != NATIVE_ATTEMPTS:
        problems.append("completion.command_launch_attempts is not exactly one attempt")
    if record.get("backend_id") != BACKEND_ID:
        problems.append(f"completion.backend_id is not {BACKEND_ID}")
    usage = record.get("usage")
    if usage is not None and (not isinstance(usage, dict) or not usage
                              or any(not counted(value) for value in usage.values())):
        problems.append("completion.usage is not a set of nonnegative integer counts")
    return not conflicts and not problems, conflicts, problems


def launch_facts(record, want):
    """The attempt count this launch record establishes, if any.

    The adapter records exactly one attempt per invocation, so any other number
    is a malformed record rather than evidence of further model calls.
    """
    if record is None:
        return None, [], []
    conflicts = identity_conflicts(record, want, LAUNCH_IDENTITY, "launch")
    problems = []
    attempts = record.get("command_launch_attempts")
    if not counted(attempts) or attempts != NATIVE_ATTEMPTS:
        problems.append("launch.command_launch_attempts is not exactly one attempt")
    if conflicts or problems:
        return None, conflicts, problems
    return attempts, conflicts, problems


def rejection_facts(record, want):
    """Is this an envelope-rejection record of this turn?"""
    if record is None:
        return False, []
    conflicts = identity_conflicts(record, want, LAUNCH_IDENTITY, "rejection")
    problems = []
    if record.get("completed_turn") is not False:
        problems.append("rejection.completed_turn is not false")
    if not text(record.get("error")):
        problems.append("rejection.error is missing")
    return not conflicts and not problems, conflicts + problems


def validation_facts(record, want):
    """Is this a candidate-validation rejection of this turn?

    The adapter writes only the outcome, the error, the task and the dialect
    here, so only those are checked. The turn's model and session identity are
    bound by the request, invocation and completion records instead.
    """
    if record is None:
        return False, []
    problems = identity_conflicts(record, want, VALIDATION_IDENTITY, "validation")
    if record.get("outcome") != "rejected":
        problems.append("validation.outcome is not rejected")
    if not text(record.get("error")):
        problems.append("validation.error is missing")
    if set(record) - VALIDATION_FIELDS:
        problems.append("validation record carries unexpected fields")
    return not problems, problems


def launch_state(records, want, present, sizes):
    """Attempts, completed turns and evidenced launch, each from its own evidence."""
    conflicts, problems = [], []
    attempts, attempt_conflicts, attempt_problems = launch_facts(records.get("launch.json"), want)
    conflicts.extend(attempt_conflicts)
    problems.extend(attempt_problems)
    if attempts is not None:
        attempt_basis = ["usable_launch_record"]
    elif present.get("launch.json"):
        attempt_basis = ["unusable_launch_record"]
    else:
        # Absence is not zero: only the call's own lifecycle could say that.
        attempt_basis = ["no_launch_record"]

    usable, completion_conflicts, completion_problems = completion_facts(
        records.get("completion.json"), want)
    conflicts.extend(completion_conflicts)
    problems.extend(completion_problems)
    rejected, rejection_conflicts = rejection_facts(records.get("rejection.json"), want)
    if present.get("rejection.json") and not rejected:
        conflicts.extend(rejection_conflicts)
    if usable:
        completed, completed_basis = 1, ["usable_completion_record"]
    elif present.get("completion.json"):
        completed, completed_basis = None, ["unusable_completion_record"]
    elif rejected:
        # The adapter writes a rejection instead of a completion.
        completed, completed_basis = 0, ["usable_rejection_record_without_completion"]
    else:
        completed, completed_basis = None, ["no_usable_completion_or_rejection_record"]

    basis = []
    if usable:
        basis.append("usable_completion_record")
    if rejected:
        basis.append("usable_rejection_record")
    for name in ("stdout.json", "stderr.raw"):
        if (sizes.get(name) or 0) > 0:
            basis.append(f"{name.replace('.', '_')}_nonempty")
    if basis:
        launched = {"count": 1, "uncertain": False, "basis": basis}
    else:
        launched = {"count": None, "uncertain": True, "basis": ["no_launch_evidence"]}
    launched["note"] = LAUNCH_NOTE
    return (
        {"command_launch_attempts": attempts, "basis": attempt_basis},
        {"count": completed, "basis": completed_basis},
        launched, usable, conflicts, problems,
    )


def read_turn_evidence(directory, *, expected=None):
    """Read one provider turn's artifacts. Never raises on bad or absent evidence."""
    root = Path(directory)
    want = dict(expected or {})
    problems, conflicts, present, sizes, digests, records = [], [], {}, {}, {}, {}
    present["directory"] = root.is_dir()
    if not present["directory"]:
        problems.append("provider artifact directory is absent")
    for name in RECORD_FILES:
        record, sha, size = read_record(root / name, problems)
        present[name] = sha is not None
        if record is not None:
            records[name] = record
        if sha is not None:
            digests[name], sizes[name] = sha, size
    for name in PLAIN_FILES:
        path = root / name
        try:
            sizes[name] = path.stat().st_size
        except OSError:
            sizes[name] = None
        present[name] = sizes[name] is not None
        if present[name] and name in HASHED_PLAIN:
            try:
                digests[name] = digest(path.read_bytes())
            except OSError as exc:
                problems.append(f"{name}: unreadable ({exc})")

    invocation = records.get("invocation.json")
    if invocation is not None:
        conflicts.extend(identity_conflicts(invocation, want, IDENTITY, "invocation"))
        if invocation.get("backend_id") != BACKEND_ID:
            problems.append(f"invocation.backend_id is not {BACKEND_ID}")
    elif present.get("invocation.json"):
        problems.append("invocation.json is unusable")
    validated, validation_problems = validation_facts(records.get("validation.json"), want)
    if present.get("validation.json") and not validated:
        conflicts.extend(validation_problems)
    # A declared hash must be met by a present artifact: an absent file is a
    # conflict, never a pass.
    if want.get("request_sha256"):
        observed = digests.get("request.json")
        if observed is None:
            conflicts.append("request.json is absent but a request hash was declared")
        elif observed != want["request_sha256"]:
            conflicts.append(
                f"request.json hashes to {observed} but {want['request_sha256']} was sent")
    if want.get("response_sha256"):
        observed = digests.get("normalized-response.json")
        if observed is None:
            conflicts.append(
                "normalized-response.json is absent but a response was returned")
        elif observed != want["response_sha256"]:
            conflicts.append("normalized-response.json does not hash to the returned response")

    attempts, completed, launched, usable, state_conflicts, state_problems = launch_state(
        records, want, present, sizes)
    conflicts.extend(state_conflicts)
    problems.extend(state_problems)
    completion = records.get("completion.json") or {}
    counters = completion.get("turn_counters")
    counters = counters if isinstance(counters, dict) else None
    duration = (counters or {}).get("duration_ms")
    cumulative = completion.get("session_cumulative")
    usage = completion.get("usage") if usable else None
    detail = completion.get("usage_detail") if usable and isinstance(
        completion.get("usage_detail"), dict) else None
    snapshots = []
    if usable and isinstance(cumulative, dict):
        snapshots.append({
            # No dedicated or final flag: completeness is unknown at a turn boundary.
            "session_id": completion.get("session_id"),
            "snapshot_source": "provider_completion_record",
            "completeness": COST_COMPLETENESS,
            "per_turn_cost_usd": completion.get("per_turn_cost_usd"),
            "cumulative": dict(cumulative),
        })
    rejections = []
    for name, stage in (("rejection.json", "result_envelope"),
                        ("validation.json", "candidate_validation")):
        record = records.get(name)
        if record is not None:
            rejections.append({
                "stage": record.get("stage", stage), "error": record.get("error"),
                "outcome": record.get("outcome"), "source": name,
            })
    adapter = completion if usable else (invocation or {})
    return {
        "schema_version": SCHEMA_VERSION, "source": SOURCE,
        "evidence_trusted": not problems and not conflicts,
        "problems": problems, "conflicts": conflicts,
        "present": {name: bool(flag) for name, flag in sorted(present.items())},
        "attempts": attempts, "completed_turns": completed, "launch": launched,
        "completion_usable": usable,
        "model": {
            # The caller requested this model and effort; the adapter echoes them
            # into its own records, which is an echo and not a second report.
            "requested_model": want.get("model"),
            "requested_effort": want.get("effort"),
            "adapter_recorded_model": adapter.get("requested_model"),
            "adapter_recorded_effort": adapter.get("effort"),
            "session_id": adapter.get("session_id"),
            "session_mode": adapter.get("session_mode"),
            "task": adapter.get("task"),
            "backend_id": adapter.get("backend_id"),
            "structured_output_shape": completion.get("structured_output_shape") if usable else None,
            "answer_source": completion.get("answer_source") if usable else None,
            "request_sha256": digests.get("request.json"),
            "normalized_response_sha256": digests.get("normalized-response.json"),
            "native_answer_sha256": digests.get("last-message.json"),
            "answer_note": ANSWER_NOTE,
            "usage": usage if isinstance(usage, dict) else None,
            "usage_detail": detail,
            "usage_known": usable and isinstance(usage, dict),
            "contract_dialect": (invocation or {}).get("contract_dialect"),
        },
        "diagnostics": {
            "turn_counters": counters,
            "num_turns_note": NUM_TURNS_NOTE,
            "cli_duration_ms": duration if counted(duration) else None,
            "cli_duration_note": "Reported by the CLI for its own turn, nested inside the "
                                 "measured wrapper span. Never added to it or to another turn.",
            "raw_usage": completion.get("usage") if not usable else None,
            "raw_session_cumulative": cumulative if not usable else None,
            "file_sizes": {name: sizes.get(name) for name in sorted(sizes)},
        },
        "rejections": rejections,
        "cost_snapshots": snapshots,
        "artifacts": {
            # The root may move; the relative names and hashes travel with the copy.
            "root": str(root),
            "relative": sorted(name for name, flag in present.items()
                               if flag and name != "directory"),
            "sha256": dict(sorted(digests.items())),
        },
    }
