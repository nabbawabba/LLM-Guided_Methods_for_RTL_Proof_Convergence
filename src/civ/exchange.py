"""Bounded, single-claim transport between EDA proof and local model generation."""

import argparse
import base64
import binascii
from dataclasses import replace
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

from . import claude_provider, openrouter_provider
from .codex_provider import read_request
from .generation import CommandProvider, GenerationResult, digest, json_bytes, unique_object, validate_response
from .remote import SSHWorkspace, provider_command


# "codex" is retained only to reproduce historical runs. New actual generation
# uses "claude", which requires an exact model, an effort level and a
# caller-scoped session. "openrouter" takes the same options (Kimi, DeepSeek).
PROVIDER_KINDS = ("claude", "codex", "openrouter")
HISTORICAL_KIND = "codex"
BACKEND_IDS = {"claude": claude_provider.BACKEND_ID, "codex": "codex-cli",
               "openrouter": openrouter_provider.BACKEND_ID}
MAX_TIMEOUT = 180
GRANT_WAIT_SECONDS = 8
PUBLICATION_RESERVE_SECONDS = 5
PROCESS_CLEANUP_SECONDS = 3
REQUEST_LIMIT = 2 * 1024 * 1024
RESPONSE_LIMIT = 8 * 1024 * 1024
METADATA_LIMIT = 16 * 1024
OUTCOMES = {"generated", "invalid_response", "backend_error", "timeout"}
HEX_ID = re.compile(r"[0-9a-f]{32}")
SHA = re.compile(r"[0-9a-f]{64}")


def finite_timeout(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= MAX_TIMEOUT:
        raise ValueError(f"Timeout must be positive and at most {MAX_TIMEOUT} seconds")
    return value


def text(value, label, *, maximum=512):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f"Invalid {label}")
    return value


def identifier(value):
    if not isinstance(value, str) or not HEX_ID.fullmatch(value):
        raise ValueError("Expected a 32-digit lowercase hex mailbox or claim ID")
    return value


def duration(value):
    if (
        isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0
        or value > sys.float_info.max or not math.isfinite(value)
    ):
        raise ValueError("Invalid generation duration")
    return value


def usage_tuple(value):
    if not isinstance(value, dict) or value.keys() - {"input_tokens", "output_tokens", "total_tokens"} or any(
        type(count) is not int or count < 0 for count in value.values()
    ):
        raise ValueError("Invalid model usage")
    return tuple(sorted(value.items()))


def read_bounded(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError(f"Not a regular mailbox file: {path.name}")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Mailbox file exceeds {limit} bytes: {path.name}")
    return data


def parse_object(data, fields, label):
    record = json.loads(data, object_pairs_hook=unique_object)
    if not isinstance(record, dict) or record.keys() != set(fields):
        raise ValueError(f"Invalid {label} fields")
    return record


def publish_once(path, data):
    """Link complete bytes into view atomically, leaving any winner untouched."""
    fd, temporary = tempfile.mkstemp(prefix=".publish-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        os.unlink(temporary)


def refresh_active_mailbox(job):
    """Drop cached negative lookups before polling another NFS client's files."""
    os.utime(job, None, follow_symlinks=False)


def envelope(record, claim, result):
    if result.outcome not in OUTCOMES:
        raise ValueError("Unsupported model outcome")
    if digest(result.request.payload) != record["request_sha256"]:
        raise ValueError("Model result belongs to a different request")
    return json_bytes({
        "schema_version": 1, "mailbox_id": record["mailbox_id"], "request_sha256": record["request_sha256"],
        "claim_token": claim["claim_token"], "outcome": result.outcome, "backend_id": result.backend_id,
        "model_elapsed_seconds": result.elapsed_seconds, "model_id": result.model_id,
        "reported_backend_id": result.reported_backend_id, "usage": dict(result.usage),
        "returncode": result.returncode, "error": result.error,
        "stdout_b64": base64.b64encode(result.stdout).decode("ascii"),
        "stderr_b64": base64.b64encode(result.stderr).decode("ascii"),
    })


def decode_response(raw, request, record, claim, elapsed):
    fields = (
        "schema_version", "mailbox_id", "request_sha256", "claim_token", "outcome", "backend_id",
        "model_elapsed_seconds", "model_id", "reported_backend_id", "usage", "returncode",
        "error", "stdout_b64", "stderr_b64",
    )
    data = parse_object(raw, fields, "response envelope")
    if (
        type(data["schema_version"]) is not int or data["schema_version"] != 1
        or data["mailbox_id"] != record["mailbox_id"] or data["claim_token"] != claim["claim_token"]
        or data["request_sha256"] != record["request_sha256"]
        or digest(request.payload) != record["request_sha256"]
        or data["outcome"] not in OUTCOMES
    ):
        raise ValueError("Response does not bind the exact request and worker claim")
    backend = text(data["backend_id"], "backend ID")
    model_time = duration(data["model_elapsed_seconds"])
    usage = usage_tuple(data["usage"])
    for key in ("model_id", "reported_backend_id", "error"):
        if data[key] is not None:
            text(data[key], key, maximum=4096)
    if data["model_id"] is not None and data["model_id"] != claim["model"]:
        raise ValueError("Response model differs from the worker claim")
    if data["returncode"] is not None and type(data["returncode"]) is not int:
        raise ValueError("Invalid model exit status")
    try:
        stdout = base64.b64decode(data["stdout_b64"], validate=True)
        stderr = base64.b64decode(data["stderr_b64"], validate=True)
    except (binascii.Error, TypeError, ValueError) as exc:
        raise ValueError("Invalid encoded generation artifacts") from exc
    outcome, error, candidates = data["outcome"], data["error"], ()
    if outcome == "generated":
        if data["returncode"] not in (0, None):
            raise ValueError("Failed model exit cannot produce generated candidates")
        try:
            validated = validate_response(request, stdout)
            if validated.get("model_id", claim["model"]) != claim["model"]:
                raise ValueError("Model in generator JSON differs from the worker claim")
            if "usage" in validated and validated["usage"] != usage:
                raise ValueError("Usage in generator JSON differs from the response envelope")
            candidates = validated["candidates"]
        except (ValueError, RecursionError) as exc:
            outcome, error = "invalid_response", str(exc)
    return GenerationResult(
        request, stdout, backend, elapsed, outcome, candidates=candidates,
        stderr=stderr, model_id=data["model_id"], usage=usage,
        reported_backend_id=data["reported_backend_id"], returncode=data["returncode"], error=error,
    ), model_time


class Mailbox:
    """Server-side immutable request and response files under a fixed workspace."""

    def __init__(self, workspace):
        self.workspace = Path(workspace).resolve(strict=True)
        self.root = self.workspace / "artifacts/model-exchanges/mailbox"
        if not self.workspace.is_dir() or self.root.resolve() != self.root:
            raise ValueError("Mailbox root must stay inside the configured workspace")

    def job(self, mailbox_id):
        path = self.root / identifier(mailbox_id)
        if path.resolve(strict=True) != path or not path.is_dir():
            raise ValueError("Mailbox directory is invalid")
        return path

    def create(self, request, owner, timeout):
        owner = text(owner, "request owner")
        timeout = finite_timeout(timeout)
        if len(request.payload) > REQUEST_LIMIT:
            raise ValueError("Generation request exceeds the mailbox byte limit")
        verified = read_request(request.payload)
        if verified != request:
            raise ValueError("Request candidate budget or task differs from payload")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.resolve() != self.root:
            raise ValueError("Mailbox root changed")
        mailbox_id = uuid4().hex
        job = self.root / mailbox_id
        job.mkdir(mode=0o700)
        now = time.time()
        context = json.loads(request.payload)["context"]
        proof_hash = context.get("context_sha256")
        if not isinstance(proof_hash, str) or not SHA.fullmatch(proof_hash):
            proof_hash = None
        record = {
            "schema_version": 1, "mailbox_id": mailbox_id, "owner": owner,
            "context_sha256": digest(json_bytes(context)), "proof_context_sha256": proof_hash,
            "request_sha256": digest(request.payload), "max_candidates": request.max_candidates, "created_unix": now, "deadline_unix": now + timeout,
        }
        publish_once(job / "request.json", request.payload)
        publish_once(job / "pending.json", json_bytes(record))
        return job, record

    def pending(self, job):
        record = parse_object(read_bounded(job / "pending.json", METADATA_LIMIT), (
            "schema_version", "mailbox_id", "owner", "context_sha256", "proof_context_sha256",
            "request_sha256", "max_candidates", "created_unix", "deadline_unix",
        ), "mailbox metadata")
        if (
            type(record["schema_version"]) is not int or record["schema_version"] != 1
            or record["mailbox_id"] != job.name or type(record["max_candidates"]) is not int
            or record["max_candidates"] < 1
            or any(not isinstance(record[key], str) or not SHA.fullmatch(record[key])
                   for key in ("request_sha256", "context_sha256"))
            or (record["proof_context_sha256"] is not None and (
                not isinstance(record["proof_context_sha256"], str)
                or not SHA.fullmatch(record["proof_context_sha256"])
            ))
            or not 0 < duration(record["deadline_unix"]) - duration(record["created_unix"]) <= MAX_TIMEOUT
        ):
            raise ValueError("Invalid mailbox metadata")
        text(record["owner"], "request owner")
        return record

    def request(self, job, record):
        data = read_bounded(job / "request.json", REQUEST_LIMIT)
        request = read_request(data)
        if (
            digest(data) != record["request_sha256"]
            or digest(json_bytes(json.loads(data)["context"])) != record["context_sha256"]
            or request.max_candidates != record["max_candidates"]
        ):
            raise ValueError("Mailbox request fingerprint changed")
        return request

    def claim_record(self, job, record):
        claim = parse_object(read_bounded(job / "claim.json", METADATA_LIMIT), (
            "mailbox_id", "request_sha256", "claim_token", "model",
        ), "worker claim")
        if claim["mailbox_id"] != record["mailbox_id"] or claim["request_sha256"] != record["request_sha256"]:
            raise ValueError("Worker claim belongs to a different request")
        identifier(claim["claim_token"])
        text(claim["model"], "requested model")
        return claim

    def ensure_open(self, job, record):
        if (job / "terminal.json").exists() or time.time() >= record["deadline_unix"]:
            raise ValueError("Mailbox is closed or its deadline passed")

    def claim(self, job, model):
        refresh_active_mailbox(job)
        record = self.pending(job)
        self.ensure_open(job, record)
        self.request(job, record)
        claim = {
            "mailbox_id": job.name, "request_sha256": record["request_sha256"],
            "claim_token": uuid4().hex, "model": text(model, "requested model"),
        }
        publish_once(job / "claim.json", json_bytes(claim))
        return claim

    def grant(self, job, claim, remaining_seconds):
        """Publish a duration computed on the proof controller's own clock."""
        grant = {**claim, "remaining_server_seconds": finite_timeout(remaining_seconds)}
        publish_once(job / "grant.json", json_bytes(grant))
        return grant

    def grant_record(self, job, claim):
        grant = parse_object(read_bounded(job / "grant.json", METADATA_LIMIT), (
            "mailbox_id", "request_sha256", "claim_token", "model", "remaining_server_seconds",
        ), "worker grant")
        if any(grant[key] != value for key, value in claim.items()):
            raise ValueError("Worker grant belongs to a different request or claim")
        finite_timeout(grant["remaining_server_seconds"])
        return grant

    def await_grant(self, job, record, claim):
        deadline = time.monotonic() + GRANT_WAIT_SECONDS
        while time.monotonic() < deadline:
            refresh_active_mailbox(job)
            self.ensure_open(job, record)
            try:
                return self.grant_record(job, claim)
            except FileNotFoundError:
                time.sleep(0.25)
        raise TimeoutError("Originating provider did not grant the claim before the acknowledgement deadline")

    def respond(self, job, data):
        if len(data) > RESPONSE_LIMIT:
            raise ValueError("Response envelope exceeds the mailbox byte limit")
        refresh_active_mailbox(job)
        record = self.pending(job)
        self.ensure_open(job, record)
        request = self.request(job, record)
        claim = self.claim_record(job, record)
        self.grant_record(job, claim)
        decode_response(data, request, record, claim, 0)
        refresh_active_mailbox(job)
        self.ensure_open(job, record)
        publish_once(job / "response.json", data)
        return {"mailbox_id": job.name, "response_sha256": digest(data)}

    def status(self, job):
        record = self.pending(job)
        if (job / "terminal.json").exists():
            record.update(json.loads(read_bounded(job / "terminal.json", METADATA_LIMIT)), status="finished")
        elif time.time() >= record["deadline_unix"]:
            record["status"] = "deadline_passed"
        elif (job / "response.json").exists():
            record["status"] = "response_published"
        elif (job / "claim.json").exists():
            record["status"] = "claimed"
        else:
            record["status"] = "pending"
        return record

    def list_status(self):
        if not self.root.exists():
            return []
        records = [
            self.status(self.job(path.name)) for path in sorted(self.root.iterdir())
            if HEX_ID.fullmatch(path.name) and (path / "pending.json").is_file()
        ]
        return [record for record in records if record["status"] in {"pending", "claimed", "response_published"}]


class ExchangeProvider:
    """GenerationProvider that waits briefly for one explicitly claimed response."""

    def __init__(self, workspace, *, owner, timeout=MAX_TIMEOUT, poll_seconds=0.25):
        self.mailbox = Mailbox(workspace)
        self.owner = text(owner, "request owner")
        self.timeout = finite_timeout(timeout)
        self.poll_seconds = finite_timeout(poll_seconds)

    def generate(self, request):
        started = time.monotonic()
        deadline = started + self.timeout
        model_time = None
        response_hash = None
        try:
            job, record = self.mailbox.create(request, self.owner, self.timeout)
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            return GenerationResult(
                request, b"", "file-exchange", time.monotonic() - started, "backend_error", error=str(exc),
            )
        try:
            result = None
            grant = None
            while time.monotonic() < deadline:
                refresh_active_mailbox(job)
                if grant is None:
                    try:
                        claim = self.mailbox.claim_record(job, record)
                    except FileNotFoundError:
                        pass
                    else:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            break
                        grant = self.mailbox.grant(job, claim, remaining)
                try:
                    raw = read_bounded(job / "response.json", RESPONSE_LIMIT)
                except FileNotFoundError:
                    time.sleep(max(0, min(self.poll_seconds, deadline - time.monotonic())))
                    continue
                response_hash = digest(raw)
                if grant is None:
                    raise ValueError("Response arrived without a controller grant")
                candidate_result, model_time = decode_response(
                    raw, request, record, claim, time.monotonic() - started,
                )
                if time.monotonic() < deadline:
                    result = candidate_result
                break
            if result is None:
                result = GenerationResult(
                    request, b"", "file-exchange", time.monotonic() - started, "timeout",
                    error=f"Mailbox {job.name} exceeded its {self.timeout:g}s response deadline",
                )
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            result = GenerationResult(
                request, b"", "file-exchange", time.monotonic() - started, "invalid_response",
                error=f"Mailbox {job.name} rejected its response: {exc}",
            )
        result = replace(result, elapsed_seconds=time.monotonic() - started)
        try:
            result.write_evidence(job / "generation")
            publish_once(job / "terminal.json", json_bytes({
                "outcome": result.outcome, "provider_elapsed_seconds": result.elapsed_seconds,
                "model_elapsed_seconds": model_time, "response_sha256": response_hash,
                "mailbox_id": job.name,
            }))
        except OSError as exc:
            result = replace(result, outcome="backend_error", candidates=(), error=f"Cannot persist mailbox evidence: {exc}")
        return result


def recover_model_evidence(result, native_dir, model):
    """Retain costs and rejected exact final messages from the local CLI wrapper."""
    try:
        completion = json.loads(read_bounded(native_dir / "completion.json", METADATA_LIMIT))
        if (
            not isinstance(completion, dict) or completion.get("completed_turn") is not True
            or completion.get("requested_model") != model
        ):
            return result
        usage = usage_tuple(completion.get("usage", {}))
    except (OSError, ValueError, TypeError):
        return result
    updated = replace(result, model_id=model, usage=usage)
    if result.outcome == "generated":
        return updated
    try:
        answer = read_bounded(native_dir / "last-message.json", RESPONSE_LIMIT)
    except (OSError, ValueError):
        return updated
    try:
        validate_response(result.request, answer)
    except (ValueError, RecursionError) as exc:
        return replace(updated, outcome="invalid_response", stdout=answer, error=str(exc))
    return updated


def remote_action(remote, action, mailbox_id=None, *, model=None, payload=None):
    argv = [
        "env", "PYTHONPATH=" + str(remote.repository / "src"),
        "python3", "-m", "civ.exchange", "_server", action, "--workspace", str(remote.workspace),
    ]
    if mailbox_id is not None:
        argv.extend(["--mailbox-id", identifier(mailbox_id)])
    if model is not None:
        argv.extend(["--model", text(model, "requested model")])
    return remote.call(argv, payload=payload)


def backend_options(provider_kind, *, effort=None, session_id=None, resume_session_id=None):
    """Validate one provider kind and its options before any model call starts."""
    if provider_kind not in PROVIDER_KINDS:
        raise ValueError(f"Unsupported provider kind; expected one of {list(PROVIDER_KINDS)}")
    if provider_kind == HISTORICAL_KIND:
        if effort is not None or session_id is not None or resume_session_id is not None:
            raise ValueError("The historical Codex backend has no effort or session options")
        return {"provider_kind": provider_kind, "backend_id": BACKEND_IDS[provider_kind]}
    if (session_id is None) == (resume_session_id is None):
        raise ValueError(
            "Supply exactly one caller-scoped session: a new session ID for a first "
            "generation turn or a resume ID for a related follow-up in the same proof job"
        )
    resume = resume_session_id is not None
    return {
        "provider_kind": provider_kind, "backend_id": BACKEND_IDS[provider_kind],
        "effort": claude_provider.effort_level(effort),
        "session_id": claude_provider.session_uuid(resume_session_id or session_id),
        "session_mode": "resume" if resume else "new", "resume": resume,
    }


def backend_command(options, model, native_dir, timeout, executable):
    if options["provider_kind"] == HISTORICAL_KIND:
        return provider_command(model, native_dir, timeout, executable)
    if options["provider_kind"] == "openrouter":
        return openrouter_provider.command_line(
            model=model, artifact_dir=native_dir, timeout=timeout,
            effort=options["effort"], session_id=options["session_id"], resume=options["resume"],
        )
    return claude_provider.command_line(
        model=model, artifact_dir=native_dir, timeout=timeout, executable=executable,
        effort=options["effort"], session_id=options["session_id"], resume=options["resume"],
    )


def backend_evidence(directory, native_dir, options):
    """Record the completed turn's own session and cost fields beside the worker log."""
    record = {key: value for key, value in options.items() if key != "resume"}
    try:
        completion = json.loads(read_bounded(native_dir / "completion.json", METADATA_LIMIT))
        if not isinstance(completion, dict):
            raise ValueError("Invalid native completion record")
    except (OSError, ValueError, TypeError) as exc:
        record.update(completed_turn=False, error=str(exc))
    else:
        for key in ("completed_turn", "task", "session_id", "session_mode", "usage", "usage_detail",
                    "turn_counters", "session_cumulative", "structured_output_shape",
                    "answer_source", "per_turn_cost_usd", "served_provider", "generation_id"):
            if key in completion:
                record["reported_" + key] = completion[key]
        scoped = record.get("session_id")
        if scoped is not None:
            record["session_matches_request"] = completion.get("session_id") == scoped
    (directory / "backend.json").write_bytes(json_bytes(record))


def serve_one(remote, mailbox_id, directory, model, model_timeout, executable="codex", *,
              provider_kind=HISTORICAL_KIND, effort=None, session_id=None, resume_session_id=None):
    """Claim one selected UUID, invoke once, then publish once."""
    options = backend_options(
        provider_kind, effort=effort, session_id=session_id, resume_session_id=resume_session_id,
    )
    model_timeout = finite_timeout(model_timeout)
    model = text(model, "requested model")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    record = json.loads(remote_action(remote, "status", mailbox_id))
    if record.get("mailbox_id") != mailbox_id or record.get("status") != "pending":
        raise ValueError("Selected mailbox is not pending")
    raw = remote_action(remote, "request", mailbox_id)
    if len(raw) > REQUEST_LIMIT or digest(raw) != record.get("request_sha256"):
        raise ValueError("Fetched bytes do not match the pending mailbox request")
    request = read_request(raw)
    if request.max_candidates != record.get("max_candidates"):
        raise ValueError("Fetched candidate budget does not match the pending mailbox request")
    (directory / "pending.json").write_bytes(json_bytes(record))
    claim_started = time.monotonic()
    claim = json.loads(remote_action(remote, "claim", mailbox_id, model=model))
    claim_rtt = time.monotonic() - claim_started
    if (
        claim.get("mailbox_id") != mailbox_id or claim.get("request_sha256") != record["request_sha256"]
        or claim.get("model") != model
    ):
        raise ValueError("Worker claim does not bind the fetched request and model")
    identifier(claim.get("claim_token"))
    (directory / "claim.json").write_bytes(json_bytes(claim))

    granted = finite_timeout(claim.get("remaining_server_seconds"))
    # Subtract the full round trip rather than comparing monotonic clocks on the machines.
    available = granted - (time.monotonic() - claim_started) - PUBLICATION_RESERVE_SECONDS
    effective_timeout = min(model_timeout, available - PROCESS_CLEANUP_SECONDS)
    command_launch_attempts = int(effective_timeout > 0)
    (directory / "budget.json").write_bytes(json_bytes({
        "remaining_server_seconds": granted, "claim_rtt_seconds": claim_rtt,
        "publication_reserve_seconds": PUBLICATION_RESERVE_SECONDS,
        "process_cleanup_seconds": PROCESS_CLEANUP_SECONDS,
        "requested_model_timeout_seconds": model_timeout,
        "effective_model_timeout_seconds": max(0, effective_timeout),
    }))
    if command_launch_attempts == 0:
        result = GenerationResult(
            request, b"", options["backend_id"], 0, "timeout",
            error="Remaining server budget is insufficient to start model generation",
        )
    else:
        native_dir = directory / "model-native"
        provider = CommandProvider(
            backend_command(options, model, native_dir, effective_timeout, executable),
            backend_id=options["backend_id"], timeout=effective_timeout + PROCESS_CLEANUP_SECONDS,
        )
        (directory / "command-launch.json").write_bytes(json_bytes({
            "mailbox_id": mailbox_id, "request_sha256": record["request_sha256"],
            "requested_model": model, "command_launch_attempts": command_launch_attempts,
            "started_unix": time.time(), **options,
        }))
        result = recover_model_evidence(provider.generate(request), native_dir, model)
        backend_evidence(directory, native_dir, options)
    result.write_evidence(directory / "generation")
    response = envelope(record, claim, result)
    if len(response) > RESPONSE_LIMIT:
        # Exact raw evidence remains local, while the server gets an immediate failure.
        transferred = replace(
            result, outcome="backend_error", candidates=(), stdout=b"", stderr=b"",
            error="Model artifacts exceed the exchange limit; exact bytes retained on the worker",
        )
        response = envelope(record, claim, transferred)
    (directory / "response.json").write_bytes(response)
    receipt = json.loads(remote_action(remote, "publish", mailbox_id, payload=response))
    if receipt != {"mailbox_id": mailbox_id, "response_sha256": digest(response)}:
        raise ValueError("Publication acknowledgement does not match the worker response")
    (directory / "receipt.json").write_bytes(json_bytes(receipt))
    return dict(
        receipt, outcome=json.loads(response)["outcome"],
        command_launch_attempts=command_launch_attempts, model_calls=command_launch_attempts,
    )


def _server(args):
    mailbox = Mailbox(args.workspace)
    if args.action == "status" and args.mailbox_id is None:
        print(json.dumps(mailbox.list_status()))
        return
    job = mailbox.job(args.mailbox_id)
    if args.action == "request":
        sys.stdout.buffer.write(mailbox.request(job, mailbox.pending(job)).payload)
        return
    if args.action == "status":
        result = mailbox.status(job)
    elif args.action == "claim":
        record = mailbox.pending(job)
        claim = mailbox.claim(job, args.model)
        result = mailbox.await_grant(job, record, claim)
    else:
        result = mailbox.respond(job, sys.stdin.buffer.read(RESPONSE_LIMIT + 1))
    print(json.dumps(result))


def invocation_journal(output):
    output = Path(output)
    root = output.with_name(output.name + "-ssh")
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="invocation-", dir=root))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    internal = commands.add_parser("_server", help=argparse.SUPPRESS)
    internal.add_argument("action", choices=("status", "request", "claim", "publish"))
    internal.add_argument("--workspace", required=True)
    internal.add_argument("--mailbox-id")
    internal.add_argument("--model")
    status = commands.add_parser("status")
    worker = commands.add_parser("serve-one")
    for command in (status, worker):
        command.add_argument("--host", default="eda-1")
        command.add_argument("--workspace", required=True)
        command.add_argument("--repository", required=True)
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--mailbox-id", required=command is worker)
        command.add_argument("--ssh-timeout", type=float, default=20)
    worker.add_argument("--model", required=True)
    worker.add_argument("--model-timeout", type=float, required=True)
    worker.add_argument("--provider", choices=PROVIDER_KINDS, default="claude")
    worker.add_argument("--claude", default="claude")
    worker.add_argument("--codex", default="codex", help="Historical reproduction only")
    worker.add_argument("--effort", choices=claude_provider.EFFORTS)
    sessions = worker.add_mutually_exclusive_group()
    sessions.add_argument("--session-id", help="New caller-scoped session UUID for a first turn")
    sessions.add_argument("--resume-session-id", help="Session UUID of a related turn in the same proof job")
    args = parser.parse_args()
    try:
        if args.command == "_server":
            _server(args)
        else:
            remote = SSHWorkspace(
                args.host, args.workspace, args.repository,
                invocation_journal(args.output), timeout=finite_timeout(args.ssh_timeout),
            )
            if args.command == "status":
                data = remote_action(remote, "status", args.mailbox_id)
                print(json.dumps(json.loads(data)))
            else:
                executable = args.codex if args.provider == HISTORICAL_KIND else args.claude
                print(json.dumps(serve_one(
                    remote, args.mailbox_id, args.output, args.model, args.model_timeout, executable,
                    provider_kind=args.provider, effort=args.effort,
                    session_id=args.session_id, resume_session_id=args.resume_session_id,
                )))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, RecursionError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"Exchange stopped: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
