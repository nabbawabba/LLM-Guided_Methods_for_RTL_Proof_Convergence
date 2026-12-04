"""M1 CLI on the reviewed shared Gray vector cut: outer contract, inner helpers.

`start` makes the pinned M1 job, cuts the two provider outputs, grounds the
initialized counterexample with the reachable anchor control and the exact
connected replay, and writes one contract requirement — exactly the BC start.
`request` reports the pending requirement and its task, which may be a contract
requirement or, after a stalled contract, one bounded provider helper
requirement. `resume` admits exactly one saved batch for whichever requirement
is pending. `status` reprints the durable record. `probe-capability` runs the
separate provider step and helper capability queries on supplied offline
fixtures without touching any normal budget. No model call happens here.
"""

import argparse
import json
from pathlib import Path

from civ import gray_contract_accounting as measure
from civ import shared_gray_cut as gray
from civ import shared_gray_m1_flow as m1

from examples.shared_gray.run_bc import GrayCutStages
from examples.shared_gray.run_cut import M1_LIMITS, M1_MODE, GrayCutCase


class M1Stages(GrayCutStages):
    """The BC stages plus the bounded inner provider queries of the M1 lane."""

    def inner_limits(self):
        """Recorded separately: the shared BC phase budgets are unchanged."""
        return dict(M1_LIMITS)

    def provider_sst(self, candidate):
        """One separate provider step query; returns no typed proof evidence."""
        return self.case.provider_sst(candidate)

    def group_cti(self, result, name, expected):
        return self.case.group_cti(result, name, expected)

    def helper(self, candidate):
        # Each helper is proved on its own, and a refuted helper exports its own
        # initialized counterexample for the next requirement.
        return self.case.helper(candidate, export=True)

    def helper_counterexample(self, result, name, expected):
        return self.case.helper_counterexample(result, name, expected)

    def contract_with_support(self, candidate, support):
        # The conditional query exports its own counterexample, so a refutation
        # under certified helpers can be fed back with its own bound values.
        return self.case.contract_with_support(candidate, support, export=True)

    def recheck_native_run(self, identity):
        """The narrow server-side re-read one helper certificate depends on."""
        return self.case.recheck_native_run(identity)


def open_job(job, state=None, recorder=None, task_factory=None):
    """Reopen a pinned M1 job and restore the Jasper version recorded for it."""
    case = GrayCutCase(job, recorder=recorder, task_factory=task_factory)
    stages = M1Stages(case)
    if state is not None:
        stages.version = state.get("jasper_version")
    return m1.M1ContractFlow(job, stages)


def capability_probe(case, contract_candidate, helper_candidate, selection=None):
    """Record what the installed tool actually answers for the two inner queries.

    This is a capability probe, not a proof and not part of any normal run: it
    reads one provider step query and one independent helper query on supplied
    offline fixture expressions and records the raw native events, the step
    reason and the bound step trace. No verdict is derived, no contract is
    transferred and no normal budget is changed.
    """
    summary = {
        "schema_version": 1, "mode": "capability_probe", "job": str(case.job),
        "case": case.config["case"], "inner_limits": dict(M1_LIMITS),
        "note": m1.SST_NOTE, "helper_policy": m1.HELPER_POLICY,
        "licenses": "nothing: a capability probe is not a proof and not a lane outcome",
        "fixture_selection": selection, "phases": [],
    }
    target = gray.contract_target(contract_candidate)
    context = gray.group_context(case.environment, target)
    result, boundary, record = case.provider_sst(contract_candidate)
    # The same step provenance gate the lane uses: a dirty or incomplete run is
    # unusable here too, however many matching events survive in it.
    step = m1.sst_record(result, context)
    identity = None if step is None else m1.cti_identity(context, step)
    summary["phases"].append({
        "phase": "provider_sst", "record": record,
        "step_record": step, "step_identity": identity,
        "clean_run": m1.clean_native_run(result),
        "step_provenance": m1.STEP_PROVENANCE_RULE,
        "provider_group_verified": boundary is not None,
        "cti": None if identity is None else case.group_cti(result, "probe-cti", identity),
        "events": [event for event in result.get("events", ())
                   if isinstance(event, dict) and event.get("event", "").startswith("gray_")],
    })
    helper_target = gray.helper_target(helper_candidate.expression)
    helper_context = gray.group_context(case.environment, helper_target)
    evidence, helper_boundary, helper_result, helper_record = case.helper(helper_candidate)
    summary["phases"].append({
        "phase": "provider_helper", "record": helper_record,
        "helper_target": helper_target,
        "helper_status": m1.helper_outcome(evidence, helper_context, helper_boundary),
        "provider_group_verified": helper_boundary is not None,
        "events": [event for event in helper_result.get("events", ())
                   if isinstance(event, dict) and event.get("event", "").startswith("gray_")],
    })
    complete = not any(phase["record"]["artifact_errors"] for phase in summary["phases"])
    return case.finish(
        summary, "probed" if complete else "pending",
        "inner_capability_recorded" if complete else "inner_capability_pending",
        probe_complete=complete,
    )


def fixture_batch(path):
    """Every candidate entry of one supplied offline fixture response file."""
    record = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = record.get("candidates")
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"{path} carries no candidate to probe")
    return entries


def select_entry(entries, path, wanted, kind):
    """Pick exactly one candidate explicitly: by id, or because there is one."""
    identifiers = [entry.get("id") for entry in entries]
    if wanted is None:
        if len(entries) != 1:
            raise ValueError(
                f"{path} carries {len(entries)} {kind} candidates {identifiers}; select one "
                f"explicitly with --{kind}-id"
            )
        return entries[0], identifiers
    matching = [entry for entry in entries if entry.get("id") == wanted]
    if len(matching) != 1:
        raise ValueError(f"{path} carries no single {kind} candidate {wanted!r} in {identifiers}")
    return matching[0], identifiers


def fixture_candidates(contract_file, helper_file, contract_id=None, helper_id=None):
    """Admit the supplied offline probe fixtures through the real admission.

    Each fixture is read as one response file. Its candidate cardinality is
    explicit: with more than one candidate the probe refuses to guess and the
    operator names the one to probe, and the admitted ids of the whole file are
    reported either way. Both go through the same vocabulary admission as a real
    response. These are hand-written controls for the probe only: no normal
    run reads them, and the probe proves nothing.
    """
    entries = fixture_batch(contract_file)
    entry, contract_ids = select_entry(entries, contract_file, contract_id, "contract")
    contract = gray.admit_generated(
        entry["expression"], candidate_id=entry["id"], rationale=entry["rationale"],
        signals=entry["signals"],
    )
    entries = fixture_batch(helper_file)
    entry, helper_ids = select_entry(entries, helper_file, helper_id, "helper")
    helper = gray.admit_helper(
        entry["expression"], candidate_id=entry["id"], rationale=entry["rationale"],
        signals=entry["signals"],
    )
    return contract, helper, {
        "contract_fixture": str(contract_file), "contract_candidates": contract_ids,
        "probed_contract": contract.candidate_id,
        "helper_fixture": str(helper_file), "helper_candidates": helper_ids,
        "probed_helper": helper.candidate_id,
        "note": (
            "Hand-written offline controls selected explicitly for this probe. Candidates "
            "listed here but not probed were admitted as part of the same file and checked "
            "nowhere else by this command."
        ),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    start = actions.add_parser("start", help="pin the job, cut, ground the witness, ask once")
    request = actions.add_parser("request", help="report the pending requirement and its task")
    resume = actions.add_parser("resume", help="admit one saved batch for the pending requirement")
    status = actions.add_parser("status", help="reprint the durable record")
    probe = actions.add_parser(
        "probe-capability", help="record the installed step and helper answers; proves nothing",
    )
    resume.add_argument("--response", type=Path, required=True)
    resume.add_argument("--request-sha256", required=True)
    resume.add_argument("--response-origin", default="offline-fixture")
    probe.add_argument("--contract-fixture", type=Path, required=True)
    probe.add_argument("--helper-fixture", type=Path, required=True)
    probe.add_argument("--contract-id", help="which contract candidate of that fixture to probe")
    probe.add_argument("--helper-id", help="which helper candidate of that fixture to probe")
    # Opt-in per-call accounting on the three actions that launch Jasper.
    # `request` and `status` stay read-only reports and take no accounting flag.
    for command in (start, resume, probe):
        measure.add_flags(command)
    for command in (start, request, resume, status, probe):
        command.add_argument("--job", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "start":
            # A start reads no response at all, so it declares no origin.
            measured = measure.measured_arguments(parser, args, measure.M1)
            case = GrayCutCase.create(args.job, None, M1_MODE, **measured)
            runner = m1.M1ContractFlow(args.job, M1Stages(case))
            report = runner.report(runner.start())
        elif args.action == "request":
            report = open_job(args.job).pending_request()
        elif args.action == "resume":
            measured = measure.measured_arguments(
                parser, args, measure.M1, origin=args.response_origin,
            )
            runner = open_job(args.job, **measured)
            # Keep the Jasper version this job already pinned across the resume.
            runner.stages.version = runner.read_state().get("jasper_version")
            report = runner.report(runner.resume(
                args.response, args.request_sha256, args.response_origin,
            ))
        elif args.action == "probe-capability":
            # A probe reads supplied offline fixtures, not a response: the
            # fixture paths are recorded literally and no origin is declared.
            measured = measure.measured_arguments(
                parser, args, measure.M1,
                fixtures=(args.contract_fixture, args.helper_fixture),
            )
            contract, helper, selection = fixture_candidates(
                args.contract_fixture, args.helper_fixture, args.contract_id, args.helper_id,
            )
            case = GrayCutCase.create(args.job, None, M1_MODE, **measured)
            report = capability_probe(case, contract, helper, selection)
        else:
            report = open_job(args.job).status()
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Shared Gray M1 failed: {error}\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    if args.action == "probe-capability":
        return 0 if report.get("probe_complete") else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
