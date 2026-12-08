"""Run the BH helper flow on the small-benchmark cases with one model. See flows/README.md."""
import shutil
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "src"))

from civ import claude_provider, openrouter_provider  # noqa: E402
from civ.helper_flow import Flow  # noqa: E402

FIXTURE = "fixture"
MODELS = sorted(claude_provider.EXACT_MODELS | openrouter_provider.EXACT_MODELS | {FIXTURE})


def safe(text):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", text)


def model_command(model, artifact_dir, timeout, effort, session_id, resume, args):
    if model in openrouter_provider.EXACT_MODELS:
        providers = openrouter_provider.provider_order(args.provider_order)
        return openrouter_provider.command_line(
            model=model, artifact_dir=artifact_dir, timeout=timeout, effort=effort,
            session_id=session_id, resume=resume, providers=providers,
            session_dir=args.session_dir, response_format=args.response_format,
        ), "openrouter-api:" + model
    return claude_provider.command_line(
        model=model, artifact_dir=artifact_dir, timeout=timeout, executable=args.claude,
        effort=effort, session_id=session_id, resume=resume,
    ), "claude-cli:" + model


def turn_cost(model, completion):
    usage = completion.get("usage", {})
    if model in openrouter_provider.EXACT_MODELS:
        return completion.get("per_turn_cost_usd"), usage
    # Claude CLI cost is session-cumulative.
    cumulative = (completion.get("session_cumulative") or {}).get("cumulative_total_cost_usd")
    return cumulative, usage


def variant_case(case_name, base, helper_mode):
    source = HERE / "cases" / case_name
    if helper_mode == "independent":
        return source / "case.json"
    target = base / "case"
    target.mkdir()
    case = json.loads((source / "case.json").read_text())
    case["helper_mode"] = helper_mode
    shutil.copyfile(source / case["rtl"], target / case["rtl"])
    (target / "case.json").write_text(json.dumps(case, indent=2) + "\n")
    return target / "case.json"


VOLATILE_KEYS = {"run_id", "context_sha256", "run_dir", "record", "waveform"}
VCD_STAMP = re.compile(r"\$(date|version)\b.*?\$end", re.S)


def comparable_request(path):
    def clean(value, key=None):
        if isinstance(value, dict):
            return {k: clean(v, k) for k, v in value.items() if k not in VOLATILE_KEYS}
        if isinstance(value, list):
            return [clean(v) for v in value]
        if key == "vcd" and isinstance(value, str):
            return VCD_STAMP.sub("", value)
        return value
    data = json.loads(Path(path).read_text())
    context = data.get("context", data)
    if isinstance(context, dict) and "prior_helper_checks" in context:
        context["prior_helper_checks"] = [
            {k: check.get(k) for k in ("id", "expression", "verdict")} for check in context["prior_helper_checks"]
            if not str(check.get("id", "")).startswith("h_joint_")]
    if isinstance(context, dict) and isinstance(context.get("sst_helpers"), list):
        context["sst_helpers"] = [name for name in context["sst_helpers"] if not str(name).startswith("h_joint_")]
    return clean(data)


def first_difference(a, b, path=""):
    if type(a) is not type(b):
        return path or "/"
    if isinstance(a, dict):
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                return f"{path}/{key}"
            found = first_difference(a[key], b[key], f"{path}/{key}")
            if found:
                return found
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return f"{path}[len]"
        for index, (x, y) in enumerate(zip(a, b)):
            found = first_difference(x, y, f"{path}[{index}]")
            if found:
                return found
        return None
    return None if a == b else (path or "/")


def stored_turns(args, case_name, draw):
    if not args.replay_from:
        return None
    record = Path(args.replay_from).resolve() / case_name / f"draw-{draw}" / "record.json"
    if not record.is_file():
        raise ValueError(f"No earlier run to replay at {record}")
    stored = json.loads(record.read_text())
    return {turn["round"]: turn for turn in stored.get("turns", [])}, record.parent, stored


def run_job(case_name, draw, args):
    base = Path(args.out).resolve() / case_name / f"draw-{draw}"
    if base.exists():
        return None  # already done: rerunning the command resumes a batch where it stopped
    base.mkdir(parents=True)
    case_file = variant_case(case_name, base, args.helper_mode)
    replay = stored_turns(args, case_name, draw)
    job = base / "job"
    flow = Flow(job, args.workspace_root)
    session_id = str(uuid.uuid4())
    started = time.monotonic()
    turns = []
    error = None
    try:
        state = flow.start(case_file)
        while state["stage"] == "awaiting_response":
            round_no = state["round"]
            request_path = Path(state["request"])
            response_path = base / f"response-{round_no}.json"
            turn = {"round": round_no, "request_sha256": state["request_sha256"]}
            t0 = time.monotonic()
            if replay is not None:
                turns_by_round, source_dir, _ = replay
                old = turns_by_round.get(round_no)
                old_request = source_dir / "job" / f"request-{round_no}.json"
                difference = "no earlier response for this round" if old is None or not old_request.is_file() \
                    else first_difference(comparable_request(old_request), comparable_request(state["request"]))
                if difference and difference.startswith("/context/trace") and not args.strict_replay:
                    # SST traces vary between runs once helpers are registered.
                    turn["trace_changed"] = difference
                    difference = None
                if difference:
                    turn["outcome"] = "replay_diverged"
                    turn["difference"] = difference
                    turn["model_seconds"] = 0.0
                    turns.append(turn)
                    break
                shutil.copyfile(source_dir / f"response-{round_no}.json", response_path)
                origin = "replay:" + args.model
                turn.update(outcome="replayed", original_outcome=old.get("outcome"),
                            original_cost_usd=old.get("cost_usd"))
            elif args.model == FIXTURE:
                response_path.write_bytes((HERE / "fixtures" / f"{case_name}.json").read_bytes())
                origin = "offline-fixture"
                turn["outcome"] = "fixture"
            else:
                artifact_dir = base / f"model-{round_no}"
                argv, origin = model_command(args.model, artifact_dir, args.model_timeout, args.effort,
                                             session_id, round_no > 1, args)
                with request_path.open("rb") as stdin, response_path.open("wb") as stdout:
                    proc = subprocess.run(argv, stdin=stdin, stdout=stdout, stderr=subprocess.PIPE,
                                          timeout=args.model_timeout + 30, check=False)
                turn["returncode"] = proc.returncode
                turn["stderr"] = proc.stderr.decode("utf-8", "replace")[-2000:]
                completion_path = artifact_dir / "completion.json"
                rejection_path = artifact_dir / "rejection.json"
                if completion_path.is_file():
                    completion = json.loads(completion_path.read_text())
                    turn["cost_usd"], turn["usage"] = turn_cost(args.model, completion)
                    turn["served_provider"] = completion.get("served_provider")
                    turn["answer_source"] = completion.get("answer_source")
                elif rejection_path.is_file():
                    rejection = json.loads(rejection_path.read_text())
                    detail = rejection.get("usage_detail") or {}
                    turn["cost_usd"] = rejection.get("per_turn_cost_usd")
                    turn["usage"] = {k: detail.get(k) for k in ("input_tokens", "output_tokens")} if detail else None
                    turn["served_provider"] = rejection.get("served_provider")
                # Failed turn -> empty response -> round inconclusive.
                turn["outcome"] = "generated" if proc.returncode == 0 else "model_error"
            turn["model_seconds"] = time.monotonic() - t0
            turns.append(turn)
            state = flow.resume(str(response_path), state["request_sha256"], origin)
    except Exception as exc:  # recorded per job so one broken case does not stop the batch
        error = f"{type(exc).__name__}: {exc}"
        try:
            state = flow.read_state()
        except Exception:
            state = {}
    wall = time.monotonic() - started
    helpers = [helper for attempt in state.get("attempts", []) for helper in attempt.get("helpers", [])]
    costs = [t.get("cost_usd") for t in turns if t.get("cost_usd") is not None]
    if args.model in openrouter_provider.EXACT_MODELS:
        cost = sum(costs) if costs else None
    else:
        cost = costs[-1] if costs else None   # Claude: the last cumulative session value
    record = {
        "case": case_name, "draw": draw, "model": args.model, "effort": args.effort,
        "helper_mode": args.helper_mode, "replay_from": args.replay_from,
        "verdict": state.get("verdict"), "initial_verdict": state.get("initial_verdict"),
        "rounds": state.get("round"), "stage": state.get("stage"),
        "helpers": [{"id": h.get("id"), "verdict": h.get("verdict"), "expression": h.get("expression")}
                    for h in helpers],
        "selected": [attempt.get("selected") for attempt in state.get("attempts", [])],
        "trace_issue": state.get("trace_issue"),
        "wall_seconds": wall, "model_seconds": sum(t["model_seconds"] for t in turns),
        "cost_usd": cost, "turns": turns, "error": error, "job": str(job),
    }
    (base / "record.json").write_text(json.dumps(record, indent=2) + "\n")
    with (Path(args.out) / "results.jsonl").open("a") as stream:
        stream.write(json.dumps(record) + "\n")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", required=True, choices=MODELS)
    parser.add_argument("--out", required=True)
    parser.add_argument("--cases", nargs="*", help="Case names (default: all in flows/cases/index.json)")
    parser.add_argument("--draws", type=int, default=1)
    parser.add_argument("--effort", choices=claude_provider.EFFORTS, default="high")
    parser.add_argument("--model-timeout", type=float, default=180, help="Seconds per model turn (max 180)")
    parser.add_argument("--workspace-root", default=os.environ.get("CIV_WORKSPACE_ROOT"))
    parser.add_argument("--claude", default="claude", help="Claude CLI executable")
    parser.add_argument("--provider-order", help="OpenRouter providers to pin, comma-separated")
    parser.add_argument("--response-format", default="strict", choices=openrouter_provider.RESPONSE_FORMATS)
    parser.add_argument("--session-dir", type=Path, help="OpenRouter transcript directory (default <out>/sessions)")
    parser.add_argument("--helper-mode", default="independent", choices=["independent", "assume_proven", "joint"])
    parser.add_argument("--replay-from", help="Answer each round with this earlier run's stored response")
    parser.add_argument("--strict-replay", action="store_true",
                        help="Also require the SST trace to match exactly (default: replay and mark the turn)")
    args = parser.parse_args()
    if not args.workspace_root or not (Path(args.workspace_root) / "cadencerc").is_file():
        parser.error("Set CIV_WORKSPACE_ROOT (or --workspace-root) to a directory holding cadencerc")
    if not 0 < args.model_timeout <= 180:
        parser.error("--model-timeout must be in (0, 180]")
    if args.model in openrouter_provider.EXACT_MODELS and not os.environ.get("OPENROUTER_API_KEY") \
            and not args.replay_from:
        parser.error("Set OPENROUTER_API_KEY for OpenRouter models")
    Path(args.out).mkdir(parents=True, exist_ok=True)
    if args.session_dir is None:
        args.session_dir = Path(args.out).resolve() / "sessions"
    index = json.loads((HERE / "cases" / "index.json").read_text())
    names = args.cases or [item["case"] for item in index]
    unknown = set(names) - {item["case"] for item in index}
    if unknown:
        parser.error(f"Unknown cases: {sorted(unknown)}")
    for draw in range(1, args.draws + 1):
        for name in names:
            print(f"{time.strftime('%H:%M:%S')}  {args.model}  {name}  draw {draw}", flush=True)
            record = run_job(name, draw, args)
            if record is None:
                print("             already done, skipped")
                continue
            cost = "" if record["cost_usd"] is None else f"  ${record['cost_usd']:.4f}"
            print(f"             verdict {record['verdict']}  rounds {record['rounds']}  "
                  f"{record['wall_seconds']:.0f}s{cost}" + (f"  ERROR {record['error']}" if record["error"] else ""),
                  flush=True)


if __name__ == "__main__":
    main()
