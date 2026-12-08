"""OpenRouter command adapter for CIV candidate generation.

Same CLI, prompt, schema, validation and artifacts as civ.claude_provider;
sessions are kept as transcript files. Key: OPENROUTER_API_KEY (never written).
"""

import argparse
import json
import math
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, Mapping, Optional
import urllib.error
import urllib.request

from . import claude_provider
from .claude_provider import candidate_schema, read_request, render_prompt, request_task, session_uuid
from .generation import (
    GenerationRequest, contract_dialect, contract_shapes, json_bytes, unique_object, validate_response,
)


BACKEND_ID = "openrouter-api"
ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
API_KEY_VARIABLE = "OPENROUTER_API_KEY"
SESSION_DIR_VARIABLE = "CIV_OPENROUTER_SESSIONS"
EXACT_MODELS = frozenset({
    "moonshotai/kimi-k2.5",
    "deepseek/deepseek-v4.1-flash",
    "deepseek/deepseek-v4-flash-0731",
})
EFFORTS = claude_provider.EFFORTS
RETRY_STATUS = {429, 502, 503, 504}
# json_object / prompt_only are for providers that reject strict json_schema.
RESPONSE_FORMATS = ("strict", "json_object", "prompt_only")
MAX_ATTEMPTS = 3
PROVIDER_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._/-]{0,63}")
FENCE = re.compile(r"\A\s*```(?:json)?\s*\n(.*?)\n?```\s*\Z", re.S)
USAGE_DEFINITIONS = {
    "source": "All counts come from the response's usage object for this single HTTP call.",
    "input_tokens": "usage.prompt_tokens: every prompt token sent in this call, including resent session turns.",
    "cached_input_tokens": "usage.prompt_tokens_details.cached_tokens when the provider reports it, else null.",
    "output_tokens": "usage.completion_tokens: answer plus reasoning tokens.",
    "reasoning_tokens": "usage.completion_tokens_details.reasoning_tokens when reported, else null.",
    "per_turn_cost_usd": "usage.cost as charged by OpenRouter for this call; null when absent.",
}


def exact_model(value: Any) -> str:
    if value not in EXACT_MODELS:
        raise ValueError(f"Requested model must be one of the exact IDs {sorted(EXACT_MODELS)}")
    return value


def provider_order(value: Optional[str]) -> tuple:
    if value is None or value == "":
        return ()
    names = tuple(part.strip() for part in value.split(","))
    if any(PROVIDER_NAME.fullmatch(name) is None for name in names) or len(set(names)) != len(names):
        raise ValueError("Provider order must be a comma-separated list of distinct provider names")
    return names


def session_path(session_dir: Path, session_id: str) -> Path:
    return session_dir / f"{session_uuid(session_id)}.json"


def load_session(path: Path, *, resume: bool, model: str) -> list:
    if not resume:
        if path.exists():
            raise ValueError("A new session ID was supplied, but that session already exists")
        return []
    if not path.is_file():
        raise ValueError("Cannot resume: no transcript exists for this session ID")
    record = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    if not isinstance(record, dict) or record.get("model") != model or not isinstance(record.get("messages"), list):
        raise ValueError("Session transcript belongs to a different model or is malformed")
    for message in record["messages"]:
        if (not isinstance(message, dict) or message.keys() != {"role", "content"}
                or message["role"] not in ("user", "assistant") or not isinstance(message["content"], str)):
            raise ValueError("Session transcript holds a malformed message")
    return record["messages"]


def save_session(path: Path, *, model: str, messages: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(json_bytes({"model": model, "messages": messages}))
    temporary.replace(path)


def request_body(model: str, effort: str, messages: list, schema: dict, providers: tuple,
                 response_format: str = "strict") -> dict:
    if response_format not in RESPONSE_FORMATS:
        raise ValueError(f"Response format must be one of {list(RESPONSE_FORMATS)}")
    provider = {"require_parameters": response_format != "prompt_only"}
    if providers:
        provider.update(order=list(providers), allow_fallbacks=False)
    body = {
        "model": model,
        "messages": messages,
        "reasoning": {"effort": effort},
        "provider": provider,
        "usage": {"include": True},
        "stream": False,
    }
    if response_format == "strict":
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "candidate_batch", "strict": True, "schema": schema},
        }
    elif response_format == "json_object":
        body["response_format"] = {"type": "json_object"}
    return body


def post(body: bytes, key: str, timeout: float, endpoint: str = ENDPOINT) -> tuple:
    request = urllib.request.Request(endpoint, data=body, method="POST", headers={
        "Authorization": "Bearer " + key,
        "Content-Type": "application/json",
        "X-Title": "CIV candidate generation",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def count(value: Any, label: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"Invalid {label} in the OpenRouter response")
    return value


def optional_count(value: Any, label: str) -> Optional[int]:
    return None if value is None else count(value, label)


def money(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError("Invalid reported cost")
    return float(value)


def usage_detail(record: Mapping[str, Any]) -> dict:
    usage = record.get("usage")
    if not isinstance(usage, dict) or "prompt_tokens" not in usage or "completion_tokens" not in usage:
        raise ValueError("OpenRouter response has no usage object with prompt and completion tokens")
    prompt_details = usage.get("prompt_tokens_details") or {}
    completion_details = usage.get("completion_tokens_details") or {}
    return {
        "input_tokens": count(usage["prompt_tokens"], "prompt_tokens"),
        "cached_input_tokens": optional_count(prompt_details.get("cached_tokens"), "cached_tokens"),
        "output_tokens": count(usage["completion_tokens"], "completion_tokens"),
        "reasoning_tokens": optional_count(completion_details.get("reasoning_tokens"), "reasoning_tokens"),
        "cost_usd": money(usage.get("cost")),
        "definitions": USAGE_DEFINITIONS,
    }


def extract_answer(record: Mapping[str, Any], model: str) -> tuple:
    if "error" in record:
        raise ValueError(f"OpenRouter reported an error: {record['error']!r}")
    reported = record.get("model")
    if not isinstance(reported, str) or not (reported == model or reported.startswith(model + "-")
                                             or model.startswith(reported + "-")):
        raise ValueError(f"OpenRouter served model {reported!r} instead of {model}")
    choices = record.get("choices")
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise ValueError("OpenRouter response must contain exactly one choice")
    choice = choices[0]
    finish = choice.get("finish_reason")
    if finish != "stop":
        raise ValueError(f"Model turn ended with finish_reason {finish!r}, not a complete answer")
    message = choice.get("message")
    if not isinstance(message, dict) or message.get("tool_calls"):
        raise ValueError("Model reply is missing or attempted a tool call")
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Model reply has no text content")
    source = "message_content"
    fenced = FENCE.match(content)
    if fenced:
        content, source = fenced.group(1), "message_content_code_fence"
    try:
        parsed = json.loads(content, object_pairs_hook=unique_object)
    except ValueError:
        # Without enforced output, accept exactly one embedded candidates object.
        content = embedded_object(content)
        parsed = json.loads(content, object_pairs_hook=unique_object)
        source = "message_content_embedded_object"
    if not isinstance(parsed, dict):
        raise ValueError("Model reply is not one JSON object")
    return content.encode("utf-8"), source, record.get("provider"), finish


def embedded_object(text: str) -> str:
    decoder = json.JSONDecoder()
    found = []
    index = text.find("{")
    while index != -1:
        try:
            value, end = decoder.raw_decode(text, index)
        except ValueError:
            index = text.find("{", index + 1)
            continue
        if isinstance(value, dict) and "candidates" in value:
            found.append(text[index:end])
        index = text.find("{", end)
    if len(found) != 1:
        raise ValueError(f"Model reply holds {len(found)} candidate objects, not exactly one")
    return found[0]


def invoke(
    request: GenerationRequest, *,
    model: str, effort: str, artifact_dir: Path, timeout: float,
    session_id: str, resume: bool, session_dir: Path, providers: tuple = (),
    response_format: str = "strict", endpoint: str = ENDPOINT, key: Optional[str] = None,
) -> bytes:
    model = exact_model(model)
    effort = claude_provider.effort_level(effort)
    session_id = session_uuid(session_id)
    task = request_task(request)
    dialect = contract_dialect(request)
    schema = candidate_schema(request.max_candidates, task, dialect, contract_shapes(request))
    key = key if key is not None else os.environ.get(API_KEY_VARIABLE, "")
    if not key.strip():
        raise ValueError(f"Set {API_KEY_VARIABLE} to an OpenRouter API key")
    transcript = session_path(session_dir, session_id)
    earlier = load_session(transcript, resume=resume, model=model)

    artifact_dir.mkdir(parents=True, exist_ok=False)
    prompt = render_prompt(request)
    (artifact_dir / "request.json").write_bytes(request.payload)
    (artifact_dir / "schema.json").write_bytes(json_bytes(schema))
    (artifact_dir / "prompt.txt").write_bytes(prompt)
    text = prompt.decode("utf-8")
    if response_format != "strict":
        text += "\n\nReturn exactly one JSON object matching this JSON Schema:\n" + json.dumps(schema, sort_keys=True)
    messages = earlier + [{"role": "user", "content": text}]
    body = request_body(model, effort, messages, schema, providers, response_format)
    body_bytes = json.dumps(body, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")
    (artifact_dir / "invocation.json").write_bytes(json_bytes({
        "requested_model": model, "effort": effort, "timeout_seconds": timeout,
        "backend_id": BACKEND_ID, "task": task, "endpoint": endpoint,
        "provider_order": list(providers), "allow_fallbacks": not providers,
        "response_format": response_format,
        "contract_dialect": None if dialect is None else dialect.dialect,
        "contract_interface_sha256": None if dialect is None else dialect.fingerprint,
        "session_id": session_id, "session_mode": "resume" if resume else "new",
        "resent_session_messages": len(earlier), "request_body_source": "request-body.json",
    }))
    (artifact_dir / "request-body.json").write_bytes(body_bytes)
    (artifact_dir / "launch.json").write_bytes(json_bytes({
        "command_launch_attempts": 1, "completed_turn": False,
        "requested_model": model, "session_id": session_id,
    }))

    deadline = time.monotonic() + timeout
    attempts = []
    status = raw = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 1:
            break
        started = time.monotonic()
        status, raw = post(body_bytes, key, remaining, endpoint)
        attempts.append({"attempt": attempt, "http_status": status, "seconds": time.monotonic() - started})
        if status not in RETRY_STATUS:
            break
        time.sleep(min(2 ** attempt, max(0, deadline - time.monotonic() - 1)))
    (artifact_dir / "http-attempts.json").write_bytes(json_bytes(attempts))
    if raw is None:
        raise ValueError("Timeout budget exhausted before any HTTP attempt")
    (artifact_dir / "stdout.json").write_bytes(raw)
    if status != 200:
        raise ValueError(f"OpenRouter returned HTTP {status} after {len(attempts)} attempt(s)")

    try:
        record = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
        if not isinstance(record, dict):
            raise ValueError("OpenRouter did not return a JSON object")
        detail = usage_detail(record)
        answer, source, served, finish = extract_answer(record, model)
    except (ValueError, UnicodeDecodeError) as exc:
        rejection = {
            "stage": "result_envelope", "error": str(exc), "completed_turn": False,
            "requested_model": model, "session_id": session_id,
        }
        try:
            rejection["usage_detail"] = usage_detail(record)
            rejection["per_turn_cost_usd"] = rejection["usage_detail"]["cost_usd"]
            rejection["served_provider"] = record.get("provider")
        except Exception:
            pass
        (artifact_dir / "rejection.json").write_bytes(json_bytes(rejection))
        raise
    (artifact_dir / "last-message.json").write_bytes(answer)
    usage = {"input_tokens": detail["input_tokens"], "output_tokens": detail["output_tokens"]}
    (artifact_dir / "completion.json").write_bytes(json_bytes({
        "requested_model": model, "reported_model": record.get("model"), "backend_id": BACKEND_ID,
        "effort": effort, "completed_turn": True, "command_launch_attempts": 1,
        "http_attempts": len(attempts), "task": task,
        "contract_dialect": None if dialect is None else dialect.dialect,
        "contract_interface_sha256": None if dialect is None else dialect.fingerprint,
        "session_id": session_id, "session_mode": "resume" if resume else "new",
        "answer_source": source, "finish_reason": finish, "served_provider": served,
        "generation_id": record.get("id"),
        "usage": usage, "usage_detail": detail,
        "per_turn_cost_usd": detail["cost_usd"],
        "per_turn_cost_note": USAGE_DEFINITIONS["per_turn_cost_usd"],
    }))
    save_session(transcript, model=model, messages=messages + [
        {"role": "assistant", "content": answer.decode("utf-8")}])

    parsed = json.loads(answer.decode("utf-8"), object_pairs_hook=unique_object)
    if parsed.keys() != {"candidates"}:
        raise ValueError("Structured output must contain only candidates")
    parsed.update(model_id=model, backend_id=BACKEND_ID, usage=usage)
    response = json_bytes(parsed)
    try:
        validate_response(request, response)
    except ValueError as exc:
        (artifact_dir / "validation.json").write_bytes(json_bytes({
            "outcome": "rejected", "error": str(exc), "task": task,
            "contract_dialect": None if dialect is None else dialect.dialect,
        }))
        raise
    return response


def configured_endpoint() -> str:
    # Test override is loopback-only so the key cannot leave the machine.
    override = os.environ.get("CIV_OPENROUTER_TEST_ENDPOINT")
    if not override:
        return ENDPOINT
    if re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}/[A-Za-z0-9/_.-]*", override) is None:
        raise ValueError("CIV_OPENROUTER_TEST_ENDPOINT must be a http://127.0.0.1:<port>/ URL")
    return override


def default_session_dir() -> Path:
    configured = os.environ.get(SESSION_DIR_VARIABLE)
    if configured:
        return Path(configured)
    return Path.home() / ".cache/civ-openrouter/sessions"


def command_line(
    *, model: str, artifact_dir: Path, timeout: float, effort: str = "high",
    session_id: str, resume: bool = False, providers: tuple = (), session_dir: Optional[Path] = None,
    response_format: str = "strict",
) -> list:
    source_root = str(Path(__file__).resolve().parents[1])
    bootstrap = (
        "import sys; sys.path.insert(0,sys.argv.pop(1)); "
        "from civ.openrouter_provider import main; raise SystemExit(main())"
    )
    argv = [
        sys.executable, "-c", bootstrap, source_root,
        "--model", exact_model(model), "--effort", claude_provider.effort_level(effort),
        "--artifact-dir", str(Path(artifact_dir).resolve()), "--timeout", str(timeout),
    ]
    if providers:
        argv.extend(["--provider-order", ",".join(provider_order(",".join(providers)))])
    if session_dir is not None:
        argv.extend(["--session-dir", str(Path(session_dir).resolve())])
    if response_format not in RESPONSE_FORMATS:
        raise ValueError(f"Response format must be one of {list(RESPONSE_FORMATS)}")
    argv.extend(["--response-format", response_format])
    argv.extend(["--resume" if resume else "--session-id", session_uuid(session_id)])
    return argv


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="Exact OpenRouter model slug")
    parser.add_argument("--effort", choices=EFFORTS, required=True)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--provider-order", help="Comma-separated OpenRouter providers; disables fallbacks")
    parser.add_argument("--response-format", choices=RESPONSE_FORMATS, default="strict")
    parser.add_argument("--session-dir", type=Path, help=f"Transcript directory (default ${SESSION_DIR_VARIABLE} "
                        "or ~/.cache/civ-openrouter/sessions)")
    sessions = parser.add_mutually_exclusive_group(required=True)
    sessions.add_argument("--session-id", help="New caller-scoped session UUID")
    sessions.add_argument("--resume", help="Resume this caller-scoped session UUID")
    args = parser.parse_args(argv)
    if args.model not in EXACT_MODELS:
        parser.error(f"Supply an exact model ID: {sorted(EXACT_MODELS)}")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("Supply a finite positive timeout")
    if not args.artifact_dir.is_absolute():
        parser.error("Use an absolute artifact directory")
    try:
        session = session_uuid(args.resume or args.session_id)
        providers = provider_order(args.provider_order)
    except ValueError as exc:
        parser.error(str(exc))
    artifact_dir = args.artifact_dir.resolve()
    try:
        request = read_request(sys.stdin.buffer.read())
        response = invoke(
            request, model=args.model, effort=args.effort, artifact_dir=artifact_dir,
            timeout=args.timeout, session_id=session, resume=args.resume is not None,
            session_dir=(args.session_dir or default_session_dir()).resolve(), providers=providers,
            response_format=args.response_format, endpoint=configured_endpoint(),
        )
    except (OSError, ValueError, RecursionError) as exc:
        print(f"OpenRouter candidate generation failed: {exc}. Artifacts: {artifact_dir}", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(response)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
