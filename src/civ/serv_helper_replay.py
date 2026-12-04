"""Recheck previously admitted generated SERV helpers in a separate gated job."""

import argparse
import json
from pathlib import Path

from . import serv_helper
from .generation import GenerationRequest, digest, json_bytes, parse_candidate, validate_response
from .helper_flow import (
    MAX_CANDIDATES, MAX_ROUNDS, Flow, checked_selection, clean_result, lock_job, verdict,
)


def read_prior(prior_job):
    prior_job = Path(prior_job).resolve(strict=True)
    state_bytes = (prior_job / "state.json").read_bytes()
    state = json.loads(state_bytes)
    context = state["context"]
    case = context["case"]
    if (
        state["stage"] != "finished" or state["mode"] != "normal"
        or case.get("adapter") != serv_helper.ADAPTER
        or not isinstance(state.get("jasper_version"), str) or not state["jasper_version"]
        or digest(json_bytes(context)) != state["context_sha256"]
    ):
        raise ValueError("Prior job must be a finished pinned SERV normal helper run")
    serv_helper.check_prepared(prior_job, case)
    admitted = state["admitted_helpers"]
    if not 1 <= len(admitted) <= MAX_ROUNDS * MAX_CANDIDATES:
        raise ValueError("Expected a bounded nonempty roster of previously admitted helpers")
    archives = {}
    candidates = []
    for row in admitted:
        candidate = parse_candidate(row["candidate"])
        if row["context_sha256"] != state["context_sha256"] or candidate.id in {h.id for h in candidates}:
            raise ValueError("Prior helper identity or context does not match")
        matches = [
            attempt for attempt in state["attempts"]
            if any(
                helper["id"] == candidate.id and helper.get("expression") == candidate.expression
                and helper["verdict"] == "proven" and helper.get("run_id") == row["run_id"]
                for helper in attempt["helpers"]
            )
        ]
        if len(matches) != 1:
            raise ValueError("Missing unique prior independent helper admission")
        attempt = matches[0]
        if type(attempt["round"]) is not int or not 1 <= attempt["round"] <= MAX_ROUNDS:
            raise ValueError("Invalid prior generation round")
        generation_dir = Path(attempt["generation"]).resolve(strict=True)
        if not generation_dir.is_relative_to(prior_job):
            raise ValueError("Prior generation archive escapes its job directory")
        request_bytes = (generation_dir / "request.json").read_bytes()
        response_bytes = (generation_dir / "response.raw").read_bytes()
        meta = json.loads((generation_dir / "generation.json").read_bytes())
        request_context = json.loads(request_bytes)["context"]
        response = validate_response(GenerationRequest(request_bytes, MAX_CANDIDATES), response_bytes)
        if (
            meta.get("outcome") != "generated"
            or meta.get("request_sha256") != digest(request_bytes)
            or meta.get("response_sha256") != digest(response_bytes)
            or request_context["context_sha256"] != state["context_sha256"]
            or request_context["target"] != case["target"]
            or candidate not in response["candidates"]
        ):
            raise ValueError("Prior generation response does not bind this admitted helper")
        archive = (attempt, request_bytes, response_bytes)
        if archives.get(attempt["round"], archive) != archive:
            raise ValueError("Conflicting prior generation records for one round")
        archives[attempt["round"]] = archive
        candidates.append(candidate)
    return state, state_bytes, candidates, archives


def verify_same_model(prior_case, new_case):
    fields = (
        "target", "original_targets", "original_assumptions", "source_sha256",
        "environment_sha256", "prepared_case_sha256", "prepared_manifest_sha256",
    )
    if any(prior_case[field] != new_case[field] for field in fields):
        raise ValueError("Fresh preparation does not exactly match the prior SERV model")


def archive_origin(job, prior_job, state, state_bytes, archives):
    directory = job / "origin"
    directory.mkdir()
    (directory / "state.json").write_bytes(state_bytes)
    responses = []
    for number, (attempt, request, response) in sorted(archives.items()):
        request_name = f"request-{number}.json"
        response_name = f"response-{number}.raw"
        (directory / request_name).write_bytes(request)
        (directory / response_name).write_bytes(response)
        responses.append({
            "round": number, "response_origin": attempt["response_origin"],
            "request_sha256": digest(request), "response_sha256": digest(response),
            "request_file": f"origin/{request_name}", "response_file": f"origin/{response_name}",
        })
    return {
        "kind": serv_helper.REPLAY_MODE, "prior_job": str(Path(prior_job).resolve()),
        "prior_state_sha256": digest(state_bytes), "prior_context_sha256": state["context_sha256"],
        "selected_prior_helpers": state["admitted_helpers"], "generation_calls": 0,
        "responses": responses,
    }


def replay_prior(flow, prior_job, cill_exp):
    state, state_bytes, candidates, archives = read_prior(prior_job)
    prior_case = state["context"]["case"]
    choice = next(alias for alias, target in serv_helper.TARGETS.items() if target == prior_case["target"])
    flow.job.mkdir(parents=True, exist_ok=False)
    with lock_job(flow.job):
        context = flow.prepare_serv_context(cill_exp, choice)
        verify_same_model(prior_case, context["case"])
        context["continuation"] = archive_origin(flow.job, prior_job, state, state_bytes, archives)
        flow.initialize_state(context, serv_helper.REPLAY_MODE)
        flow.state["jasper_version"] = state["jasper_version"]
        flow.checkpoint()
        result = flow.query("final", candidates)
        if not clean_result(result):
            return flow.finish("error")
        selected = checked_selection(result, candidates)
        flow.state["freshly_selected_helpers"] = selected
        target_result = verdict(result, flow.target, "initialized_with_helpers") if selected else "inconclusive"
        return flow.finish(target_result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", required=True)
    parser.add_argument("--prior-job", required=True)
    parser.add_argument("--serv-cill-exp", required=True)
    parser.add_argument("--workspace-root")
    args = parser.parse_args()
    flow = Flow(args.job, args.workspace_root)
    try:
        state = replay_prior(flow, args.prior_job, args.serv_cill_exp)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"SERV candidate replay failed: {exc}\n")
    status = flow.public_status(state)
    status["freshly_selected_helpers"] = state.get("freshly_selected_helpers", [])
    status["continuation"] = state["context"]["continuation"]
    print(json.dumps(status))
    return int(state.get("verdict") == "error")


if __name__ == "__main__":
    raise SystemExit(main())
