"""Measured, opt-in CLI wrapper around the unchanged Claude provider adapter.

Same arguments, same stdin request, the same normalized response bytes on
stdout and the same failure exit as ``civ.claude_provider``. With
``--accounting-dir`` and ``--execution-class`` it additionally publishes one
standalone model task, recorded from the provider's own artifacts. Without them
it is a pass-through and writes nothing.

``claude_provider.invoke`` is called in this process: there is no second runner,
no second model call, and prompt bytes, candidate schema, response validation
and the returned response are untouched.

Measurement boundary. Argument checking, the stdin request parse, the
purpose-to-task check and recorder construction all happen **before** the
measured span, so malformed metadata is refused without a task record and
without reaching the model. The span begins immediately before ``invoke`` and
ends when it returns or raises, so it includes the adapter's own preflight, the
CLI process and candidate validation. A turn that completes and is then
rejected during candidate validation is still a completed, paid turn, and its
record says so.

This is a standalone task: no experiment envelope is invented, ``experiment_id``
stays absent, and the record carries an explicit unbound-binding qualifier for a
later controller to bind.
"""

import argparse
from dataclasses import dataclass
import math
from pathlib import Path
import subprocess
import sys
from typing import Any, Optional

from . import accounting, claude_provider
from .generation import CONTRACT_CANDIDATES, HELPER_CANDIDATES, digest


# Semantic purpose is declared by the caller; it is never inferred from the wire
# task, because M2 local guarantees travel on the shared helper_candidates task.
PURPOSE_TASKS = {
    "generate_helper": HELPER_CANDIDATES,
    "generate_local_guarantees": HELPER_CANDIDATES,
    "generate_contract": CONTRACT_CANDIDATES,
}
REFUSED = "Measured generation refused before any model call"
# The exact bytes returned to the caller, beside the adapter's own answer file.
RESPONSE_FILE = "normalized-response.json"
NOT_OWNED = (
    "Another invocation owns that artifact directory, so none of its evidence belongs to this "
    "turn and none of it was read."
)


@dataclass(frozen=True)
class TurnResult:
    """The minimum the shared recorder reads from one provider call."""

    request: Any
    stdout: bytes
    backend_id: str
    model_id: str
    outcome: str
    elapsed_seconds: Optional[float] = None
    usage: Any = None
    error: Optional[str] = None


def check_purpose(purpose, task):
    """Refuse a purpose that cannot belong to the task the request declares."""
    expected = PURPOSE_TASKS.get(purpose)
    if expected is None:
        raise ValueError(f"Unknown semantic purpose {purpose!r}")
    if task != expected:
        raise ValueError(
            f"Purpose {purpose!r} expects the {expected} task, but this request declares {task}"
        )
    return task


def task_meta(args, task, request_sha256):
    """One standalone model task: declared identity, no invented envelope."""
    return accounting.TaskMeta(
        backend="llm", purpose=args.purpose, case_id=args.case_id, arm=args.arm,
        # A caller-declared run group, when one is given, so a later consumer can
        # join this turn to the proof invocations of the same run.
        group_id=args.group_id,
        attempt=args.attempt, iteration=args.iteration,
        targets=tuple(args.target or ()),
        qualifiers={
            **({"bound_request_sha256": request_sha256,
                "request_binding_verified": True} if args.bound_request_sha256 else {}),
            "binding": "unbound_standalone",
            "binding_note": "No experiment envelope exists for this turn; a controller may "
                            "bind this task to a case experiment later.",
            "wire_task": task, "requested_model": args.model,
            "requested_effort": args.effort,
            "session_mode": "resume" if args.resume else "new",
        },
        launch_requires=("exact_request_bytes", "claude_cli_session"),
        accept_requires=(),
        note=args.note,
    )


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claude", default="claude", help="Executable name or absolute path")
    parser.add_argument("--model", required=True, help="Exact model ID; aliases are rejected")
    parser.add_argument("--effort", choices=claude_provider.EFFORTS, required=True)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=120)
    sessions = parser.add_mutually_exclusive_group(required=True)
    sessions.add_argument("--session-id", help="New caller-scoped session UUID")
    sessions.add_argument("--resume", help="Resume this caller-scoped session UUID")
    # Accounting is off unless the directory and the execution class are given.
    parser.add_argument("--accounting-dir", type=Path,
                        help="Publish one standalone model task under this directory")
    parser.add_argument("--execution-class", choices=accounting.EXECUTION_CLASSES,
                        help="Declare how this turn was executed; required with --accounting-dir")
    parser.add_argument("--case-id", help="Case this turn belongs to; required with accounting")
    parser.add_argument("--arm", help="Arm this turn belongs to; required with accounting")
    parser.add_argument("--purpose", choices=sorted(PURPOSE_TASKS),
                        help="Semantic purpose; required with accounting")
    parser.add_argument("--group-id",
                        help="Caller-declared run group this turn belongs to")
    parser.add_argument("--bound-request-sha256",
                        help="Refuse before any model call unless the request bytes hash to this")
    parser.add_argument("--target", action="append", help="Original target, repeatable")
    parser.add_argument("--iteration", type=int, help="Refinement iteration, when there is one")
    parser.add_argument("--attempt", type=int, default=1, help="Attempt number for this turn")
    parser.add_argument("--note")
    return parser


def main(argv: Optional[list] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.model not in claude_provider.EXACT_MODELS:
        parser.error(f"Supply an exact model ID: {sorted(claude_provider.EXACT_MODELS)}")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("Supply a finite positive timeout")
    if not args.artifact_dir.is_absolute():
        parser.error("Use an absolute artifact directory outside the command's temporary cwd")
    if args.attempt < 1 or (args.iteration is not None and args.iteration < 1):
        parser.error("Attempt and iteration numbers start at 1")
    if args.accounting_dir is not None and not all((args.case_id, args.arm, args.purpose)):
        # Checked before the recorder exists, so a refusal creates nothing.
        parser.error("Accounting needs --case-id, --arm and --purpose")
    if args.group_id is not None and not args.group_id.strip():
        # An empty group would be dropped silently rather than recorded.
        parser.error("--group-id must be nonempty text when it is supplied")
    try:
        session = claude_provider.session_uuid(args.resume or args.session_id)
        recorder = accounting.recorder_for(args.accounting_dir, args.execution_class)
    except ValueError as exc:
        parser.error(str(exc))
    artifact_dir = args.artifact_dir.resolve()

    # Everything above and the request parse below precede the measured span: a
    # refusal here spends no model time and publishes no task.
    try:
        # One turn owns one fresh directory. An existing one belongs to another
        # invocation, whose artifacts must never be read as this turn's.
        if artifact_dir.exists():
            raise ValueError(
                f"Artifact directory already exists; give this turn its own: {artifact_dir}")
        request = claude_provider.read_request(sys.stdin.buffer.read())
        task = claude_provider.request_task(request)
        request_sha256 = digest(request.payload)
        if args.bound_request_sha256 and args.bound_request_sha256 != request_sha256:
            raise ValueError(
                f"Request bytes hash to {request_sha256}, not the declared "
                f"{args.bound_request_sha256}"
            )
        if recorder.enabled:
            check_purpose(args.purpose, task)
            meta = task_meta(args, task, request_sha256)
    except (OSError, ValueError, RecursionError) as exc:
        print(f"{REFUSED}: {exc}. Artifacts: {artifact_dir}", file=sys.stderr)
        return 1
    if args.bound_request_sha256:
        # Stdout stays the response alone, so the verification is reported here.
        print(f"Verified request binding: {request_sha256}", file=sys.stderr)

    response = None
    owned = True

    def evidence_directory():
        """Resolved after the call: never ingest another invocation's artifacts."""
        return artifact_dir if owned else NOT_OWNED

    def call():
        nonlocal response, owned
        try:
            response = claude_provider.invoke(
                request, executable=args.claude, model=args.model, effort=args.effort,
                artifact_dir=artifact_dir, timeout=args.timeout,
                session_id=session, resume=args.resume is not None,
            )
        except FileExistsError:
            # Lost a race with another invocation between the check and mkdir.
            owned = False
            raise
        if recorder.enabled:
            # Only a measured turn adds an artifact. The adapter's
            # last-message.json is the candidates-only answer; this is the exact
            # normalized response the caller receives on stdout.
            (artifact_dir / RESPONSE_FILE).write_bytes(response)
        return TurnResult(
            request=request, stdout=response, backend_id=claude_provider.BACKEND_ID,
            model_id=args.model, outcome="generated",
        )

    try:
        if not recorder.enabled:
            call()
        else:
            accounting.record_model(
                recorder, call, meta,
                session={
                    "session_id": session, "session_mode": "resume" if args.resume else "new",
                    "requested_model": args.model, "requested_effort": args.effort,
                    "backend_id": claude_provider.BACKEND_ID,
                },
                evidence_dir=evidence_directory,
                evidence_expected={
                    "model": args.model, "effort": args.effort, "session_id": session,
                    "session_mode": "resume" if args.resume else "new", "task": task,
                    "request_sha256": digest(request.payload),
                },
            )
    except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired) as exc:
        if response is None:
            # The provider's own failure, reported exactly as the original CLI does.
            print(f"Claude candidate generation failed: {exc}. Artifacts: {artifact_dir}",
                  file=sys.stderr)
            return 1
        # The turn succeeded and was paid for; never regenerate because the
        # recorder failed. Emit the response and report the accounting fault.
        print(f"Model turn succeeded but accounting failed: {exc}. Artifacts: {artifact_dir}",
              file=sys.stderr)
    sys.stdout.buffer.write(response)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
