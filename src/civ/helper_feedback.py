"""Bounded, read-only diagnostics for one independent Jasper helper check."""

import os
from pathlib import Path
import re
import stat


MESSAGE_LIMIT = 4096
VCD_LIMIT = 65536
CONSOLE_SCAN_LIMIT = 262144
TRACE_FILE = "helper-cex.vcd"
INDEPENDENT_QUERY = "independent"
ERROR_LINE = re.compile(r"^\s*(?:\[?ERROR\s*\([^)]+\)|CIV_SCRIPT_ERROR\b)", re.I)
COMPILE_ERROR = re.compile(
    r"\b(?:VERI-[0-9]+|VHDL-[0-9]+|ENL034|syntax error|unknown signal|"
    r"undefined (?:signal|identifier)|undeclared (?:signal|identifier)|"
    r"(?:cannot|failed to) (?:compile|parse|elaborate))\b",
    re.I,
)
TIMEOUT_REASONS = {"time_limit", "per_property_time_limit"}
PROOF_ERRORS = {"overconstrained", "aborted", "failed", "no_properties"}


def _records(result, event_type):
    return [event for event in result.get("events", [])
            if isinstance(event, dict) and event.get("event") == event_type]


def _native_record(result, candidate_id):
    matches = [
        event for event in _records(result, "property")
        if event.get("property") == candidate_id and event.get("query_kind") == INDEPENDENT_QUERY
    ]
    return matches[0] if len(matches) == 1 else {}


def _failure_messages(result, console_chunks):
    """Return actual diagnostics, excluding ordinary echoed Tcl and proof chatter."""
    entries = []
    if isinstance(result.get("error"), str):
        entries.append(result["error"])
    entries.extend(event["message"] for event in _records(result, "tool_error")
                   if isinstance(event.get("message"), str))
    for chunk in console_chunks:
        entries.extend(line.strip() for line in chunk.decode("utf-8", errors="replace").splitlines()
                       if ERROR_LINE.match(line))
    return list(dict.fromkeys(entry for entry in entries if entry))


def _messages(entries, scan_truncated):
    data = "\n".join(entries).encode("utf-8")
    return {
        "text": data[:MESSAGE_LIMIT].decode("utf-8", errors="ignore"),
        "truncated": len(data) > MESSAGE_LIMIT,
        "scan_truncated": scan_truncated,
    }


def _positive_integer(value):
    return isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value) is not None


def _kind(result, native, messages):
    outcome = result.get("outcome")
    if outcome in ("watchdog_timeout", "queue_timeout"):
        return outcome
    if result.get("sources_changed") or result.get("artifact_errors") or result.get("retained_slot"):
        return "unusable_run"
    if outcome != "completed" or result.get("returncode") != 0 or result.get("error") or _records(result, "tool_error"):
        if any(COMPILE_ERROR.search(message) for message in messages):
            return "compile_error"
        return "tool_error"
    if not native:
        return "missing_native_result"
    reason = native.get("raw_reason")
    status = native.get("status")
    validity = native.get("validity_status")
    if not all(isinstance(value, str) for value in (reason, status, validity)):
        return "inconclusive"
    if reason == "overconstrained":
        return "overconstrained"
    if reason in PROOF_ERRORS or status == "error" or validity == "error":
        return "tool_error"
    if (
        reason == "max_trace_length" or _positive_integer(native.get("target_bound"))
        or validity in {"bounded_proven_auto", "bounded_proven_user"}
    ):
        return "bounded"
    if status in {"undetermined", "unprocessed"} and reason in TIMEOUT_REASONS:
        return "proof_timeout"
    if (
        native.get("sst") != "0" or native.get("helper") != "0"
        or native.get("target_bound") != "0" or status != validity
    ):
        return "inconclusive"
    if status == reason == "proven":
        return "proven"
    if (
        status == reason == "cex" and _positive_integer(native.get("trace_id"))
        and _positive_integer(native.get("trace_length"))
    ):
        return "initialized_helper_cex"
    return "inconclusive"


def _trace_binding(result, candidate_id, native):
    return [
        event for event in _records(result, "helper_cex_trace")
        if event.get("property") == candidate_id
        and event.get("query_kind") == INDEPENDENT_QUERY
        and event.get("trace_id") == native.get("trace_id")
        and event.get("tag") == ""
        and event.get("waveform") == TRACE_FILE
    ]


def format_candidate_feedback(result, candidate_id, *, console_chunks=(), waveform=None,
                              console_scan_truncated=False):
    """Build prompt feedback from bounded artifact bytes without editing native evidence."""
    native = _native_record(result, candidate_id)
    messages = _failure_messages(result, console_chunks)
    kind = _kind(result, native, messages)
    reason = native.get("raw_reason")
    reason_bytes = reason.encode("utf-8") if isinstance(reason, str) else None
    feedback = {
        "kind": kind,
        "run_id": result.get("run_id"),
        "native_status": native.get("status"),
        "native_validity_status": native.get("validity_status"),
        "native_reason": reason_bytes[:MESSAGE_LIMIT].decode("utf-8", errors="ignore")
        if reason_bytes is not None else None,
        "runner_outcome": result.get("outcome"),
    }
    if reason_bytes is not None and len(reason_bytes) > MESSAGE_LIMIT:
        feedback["native_reason_truncated"] = True
    if messages or console_scan_truncated:
        feedback["messages"] = _messages(messages, console_scan_truncated)
    if kind != "initialized_helper_cex":
        return feedback

    trace = {
        "kind": "initialized_helper_cex",
        "trace_id": native["trace_id"],
        "trace_length": native["trace_length"],
        "waveform_state": "not_exported",
        "truncated": False,
    }
    if len(_trace_binding(result, candidate_id, native)) == 1:
        trace["waveform_state"] = "missing"
        if waveform is not None:
            if len(waveform) > VCD_LIMIT:
                trace.update(waveform_state="too_large", truncated=True)
            elif b"$enddefinitions" in waveform:
                try:
                    trace["vcd"] = waveform.decode("utf-8")
                except UnicodeDecodeError:
                    trace["waveform_state"] = "invalid_vcd"
                else:
                    trace["waveform_state"] = "included"
            else:
                trace["waveform_state"] = "invalid_vcd"
    feedback["trace"] = trace
    return feedback


def _read_artifact(path, limit, *, scan_tail=False):
    """Read a fixed-name regular artifact with bounded I/O."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return (), False
    try:
        with os.fdopen(fd, "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if not stat.S_ISREG(metadata.st_mode):
                return (), False
            if scan_tail and metadata.st_size > limit:
                half = limit // 2
                head = stream.read(half)
                stream.seek(-half, os.SEEK_END)
                tail = stream.read(half)
                # Ignore partial lines at the two scan boundaries.
                return (head.rpartition(b"\n")[0], tail.partition(b"\n")[2]), True
            data = stream.read(limit + 1)
            truncated = len(data) > limit
            return (data[:limit] if scan_tail else data,), truncated
    except OSError:
        return (), False


def read_candidate_feedback(result, candidate_id):
    """Read the isolated runner's console and, if verified, the exact helper VCD."""
    directory = Path(result["run_dir"])
    console, truncated = _read_artifact(directory / "console.log", CONSOLE_SCAN_LIMIT, scan_tail=True)
    native = _native_record(result, candidate_id)
    wave = None
    if (
        _kind(result, native, ()) == "initialized_helper_cex"
        and len(_trace_binding(result, candidate_id, native)) == 1
    ):
        chunks, _ = _read_artifact(directory / TRACE_FILE, VCD_LIMIT)
        wave = chunks[0] if chunks else None
    return format_candidate_feedback(
        result, candidate_id, console_chunks=console, waveform=wave, console_scan_truncated=truncated,
    )
