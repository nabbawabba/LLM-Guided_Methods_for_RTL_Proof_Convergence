"""Requirement-driven BC CLI on the reviewed shared Gray vector cut.

`start` makes the pinned job, cuts the two provider outputs, grounds the
initialized counterexample with the reachable anchor control and the exact
connected replay, and only then writes one contract requirement. `request`
reports the pending requirement, `resume` admits exactly one saved candidate
batch, and `status` reprints the durable record. No model call happens here.
"""

import argparse
import json
from pathlib import Path

from civ import gray_contract_accounting as measure
from civ import shared_gray_contract_flow as flow
from civ import shared_gray_cut as gray

from examples.shared_gray.run_cut import LIMITS, GrayCutCase


class GrayCutStages:
    """Adapt the audited native case to the bounded requirement loop."""

    def __init__(self, case):
        self.case = case

    @property
    def environment(self):
        return self.case.environment

    @property
    def version(self):
        return self.case.version

    @version.setter
    def version(self, value):
        self.case.version = value

    def verify(self):
        self.case.verify()

    def limits(self):
        return dict(LIMITS)

    def case_record(self):
        return dict(self.case.config["case"])

    def loader_sha256(self):
        return self.case.config["loader_sha256"]

    def pin_pairs(self):
        return self.case.pin_pairs()

    def sources(self):
        """The exact pinned bytes this job elaborates, as text for the request."""
        return {
            name: (self.case.job / name).read_text(encoding="utf-8")
            for name in (gray.DESIGN, gray.WRAPPERS)
        }

    def witness_samples(self, result):
        return self.case.witness_samples(result)

    def record_prefix(self, name, samples, length, raw_sha256, kind, raw=None):
        return self.case.record_prefix(name, samples, length, raw_sha256, kind, raw)

    def cut(self, transfer=None):
        return self.case.cut(transfer)

    def anchor_control(self, samples):
        return self.case.anchor_control(samples)

    def replay(self, samples):
        return self.case.replay(samples)

    def contract(self, candidate):
        # The requirement lane exports a provider counterexample so a refuted
        # contract can be fed back with its actual values.
        return self.case.contract(candidate, export=True)

    def group_counterexample(self, result, name, expected):
        return self.case.group_counterexample(result, name, expected)


def open_job(job, state=None, recorder=None, task_factory=None):
    """Reopen a pinned job and restore the Jasper version recorded for it."""
    case = GrayCutCase(job, recorder=recorder, task_factory=task_factory)
    stages = GrayCutStages(case)
    if state is not None:
        stages.version = state.get("jasper_version")
    return flow.ContractFlow(job, stages)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    start = actions.add_parser("start", help="pin the job, cut, ground the witness, ask once")
    request = actions.add_parser("request", help="report the pending contract requirement")
    resume = actions.add_parser("resume", help="admit one saved candidate batch and continue")
    status = actions.add_parser("status", help="reprint the durable record")
    resume.add_argument("--response", type=Path, required=True)
    resume.add_argument("--request-sha256", required=True)
    resume.add_argument("--response-origin", default="offline-fixture")
    # Opt-in per-call accounting on the two actions that launch Jasper. `request`
    # and `status` stay read-only reports and take no accounting flag.
    for command in (start, resume):
        measure.add_flags(command)
    for command in (start, request, resume, status):
        command.add_argument("--job", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "start":
            # A start reads no response at all, so it declares no origin.
            measured = measure.measured_arguments(parser, args, measure.BC)
            case = GrayCutCase.create(args.job, None, "bc", **measured)
            runner = flow.ContractFlow(args.job, GrayCutStages(case))
            report = runner.report(runner.start())
        elif args.action == "request":
            runner = open_job(args.job)
            report = runner.pending_request()
        elif args.action == "resume":
            measured = measure.measured_arguments(
                parser, args, measure.BC, origin=args.response_origin,
            )
            runner = open_job(args.job, **measured)
            # Keep the Jasper version this job already pinned across the resume.
            runner.stages.version = runner.read_state().get("jasper_version")
            report = runner.report(runner.resume(
                args.response, args.request_sha256, args.response_origin,
            ))
        else:
            runner = open_job(args.job)
            report = runner.status()
    except (OSError, ValueError) as error:
        parser.exit(1, f"Shared Gray BC failed: {error}\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
