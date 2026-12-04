"""Exercise a private provider helper within the requirement-driven contract flow."""

import argparse
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
from tempfile import mkdtemp
from uuid import uuid4

from civ import generation, runner
from civ.contract_flow import Candidate, Limits, Outcome, Scope, Verdict, run_flow
from civ.generation import FixtureProvider, GenerationRequest, digest, json_bytes
from examples.contracts.run_flow import JasperBackend, OfflineCandidates, TOPS, expression
from civ.contract_candidates import ExchangeContracts


FIXTURE = Path(__file__).resolve().parent
PROMPT = FIXTURE.parents[1] / "prompts" / "helper-generation.md"
@dataclass(frozen=True)
class FixtureProfile:
    source: str
    transfer_template: str
    private_alias: str
    trace_signals: tuple
    response: bytes


def offline_response(candidate_id, expression, rationale, signal):
    return json_bytes({
        "candidates": [{
            "id": candidate_id, "expression": expression,
            "rationale": rationale, "signals": [signal],
        }],
    })


PROFILES = {
    "default": FixtureProfile(
        "shared_input.sv", "sequential-provider-pair", "q_high", ("q", "q_high"),
        offline_response(
            "h_q_reachable", "!q_high",
            "Reset and both reachable state transitions preserve a zero high bit.", "q_high",
        ),
    ),
    "gray-counter": FixtureProfile(
        "gray_shared_input.sv", "gray-counter-provider-pair", "gray_matches_binary",
        ("binary_count", "gray_count", "bad", "gray_matches_binary"),
        offline_response(
            "h_gray_alignment", "gray_matches_binary",
            "The binary and Gray representations start at zero and advance on the same edge.",
            "gray_matches_binary",
        ),
    ),
}
MAX_TRACE_BYTES = 65536


class NativeM1Backend(JasperBackend):
    def __init__(self, output, timeout, jobs, profile=PROFILES["default"]):
        self.profile = profile
        super().__init__(
            output, timeout, jobs, fixture=FIXTURE,
            extra_setup=(Path(__file__), Path(generation.__file__), PROMPT),
            transfer_template=profile.transfer_template, source_name=profile.source,
        )
        self.instructions = PROMPT.read_text(encoding="utf-8")

    def helper_names(self, top):
        names = super().helper_names(top)
        return names | {self.profile.private_alias} if top == "provider_pair" else names

    def induction_request(self, request):
        query = request.query
        context = self.expected_context(query)
        if (
            context != request.unresolved.context
            or request.unresolved.dependencies != query.assumptions
        ):
            return None
        target = context.target
        top = TOPS[query.scope]
        kind = f"sst_{query.scope.value}"
        signals = self.profile.trace_signals if top == "provider_pair" else ()
        extra = "".join(f"    visualize -add_sig {signal}\n" for signal in signals)
        commands = self.query_commands(query, target)
        commands.extend([
            f"set target {runner.tcl_string(target)}",
            "civ::limits",
            "set reason [prove -property $target -sst 2 -time_limit 5s]",
            f"civ::record $target {kind} $reason",
            """foreach id [get_property_info -list trace_id $target] {
    if {![string is integer -strict $id]} {continue}
    set info [get_trace_info $id]
    if {[dict get $info tag] ne "SST"} {continue}
    visualize -violation -property $target -trace_id $id
""" + extra + """
    visualize -save -vcd helper-sst.vcd -force
    civ::emit [dict create event local_sst property $target trace_id $id tag SST length [dict get $info length] waveform helper-sst.vcd]
    break
}""",
        ])
        result = self.launch(top, commands, query, context)
        record = {
            "kind": kind, "obligation": asdict(query), "context": asdict(context),
            "source_run": request.unresolved.run, "source_verdict": request.unresolved.verdict,
            "sst_run": result.get("run_id"), "sst_run_dir": result["run_dir"],
        }
        evidence = Path(mkdtemp(prefix="local-helper-", dir=self.output))
        (evidence / "diagnostic.json").write_bytes(json_bytes(record))
        if (
            result["outcome"] != "completed" or result.get("returncode") != 0
            or any(result.get(key) for key in ("sources_changed", "error", "retained_slot", "artifact_errors"))
        ):
            return None
        traces = [event for event in result["events"] if event.get("event") == "local_sst"]
        properties = [
            event for event in result["events"]
            if event.get("event") == "property" and event.get("property") == target
            and event.get("query_kind") == kind and event.get("sst") == "1"
        ]
        if len(traces) != 1 or len(properties) != 1:
            return None
        trace = traces[0]
        if (
            trace.get("tag") != "SST" or trace.get("property") != target
            or trace.get("waveform") != "helper-sst.vcd"
            or trace.get("trace_id") not in properties[0].get("trace_id", "").split()
        ):
            return None
        source = self.output / "shared_input.sv"
        try:
            with (Path(result["run_dir"]) / trace["waveform"]).open("rb") as stream:
                vcd = stream.read(MAX_TRACE_BYTES + 1)
            rtl = source.read_bytes()
            trace_text = vcd.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        if (
            not vcd or len(vcd) > MAX_TRACE_BYTES
            or digest(rtl) != self.snapshots[source] or not self.inputs_intact()
        ):
            return None
        package = GenerationRequest.create(
            instructions=self.instructions + (
                "\nThis fixed local adapter accepts a narrower grammar than the general helper provider: "
                "ATOM is an allowed bare signal or !signal. An expression is one ATOM, or "
                "ATOM OP ATOM with exactly one space around OP; OP is ==, !=, && or ||. "
                "No other identifiers, constants, parentheses, bit selects or operators are supported here. "
                "Choose only from context.candidate_language.allowed_signals. "
                "Returning an empty list is valid. This is a restricted capability fixture, "
                "not arbitrary invariant synthesis."
            ),
            context={
                "sources": {"shared_input.sv": rtl.decode("utf-8")},
                "target": {
                    "goal": query.goal, "native": target,
                    "statement": query.candidate.expression if query.candidate else query.goal,
                    "scope": query.scope,
                },
                "environment": {
                    "original": context.environment,
                    "selected_support": [asdict(support) for support in query.assumptions],
                    "previous_helper_attempts": [asdict(attempt) for attempt in request.prior_attempts],
                },
                "candidate_language": {
                    "kind": "fixed-scalar-boolean-fixture",
                    "allowed_signals": sorted(self.helper_names(top)),
                    "atoms": "signal or !signal",
                    "operators": ["==", "!=", "&&", "||"],
                    "max_operators": 1,
                },
                "clock": "posedge clk",
                "reset": context.reset,
                "trace": {**trace, "run_id": result["run_id"],
                          "vcd": trace_text, "vcd_sha256": digest(vcd)},
            },
            max_candidates=1,
        )
        return package, evidence


class LocalHelpers:
    def __init__(self, backend, generator):
        self.backend = backend
        self.generator = generator

    def __call__(self, request):
        if self.backend.profile is PROFILES["gray-counter"] and request.query.scope is not Scope.PROVIDER:
            return None
        diagnostic = self.backend.induction_request(request)
        if diagnostic is None:
            return None
        package, evidence = diagnostic
        generated = self.generator.generate(package)
        generated.write_evidence(evidence / "generation")
        if generated.outcome != "generated" or not generated.candidates:
            return None
        candidate = Candidate(generated.candidates[0].expression)
        try:
            expression(candidate, self.backend.helper_names(TOPS[request.query.scope]))
        except ValueError as exc:
            (evidence / "admission.json").write_bytes(json_bytes({
                "outcome": "invalid_adapter_expression", "expression": candidate.expression,
                "error": str(exc),
            }))
            return None
        (evidence / "admission.json").write_bytes(json_bytes({
            "outcome": "candidate_only", "expression": candidate.expression,
        }))
        return candidate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("bc", "m1", "m1-diagnostic"), required=True)
    parser.add_argument("--transfer", choices=("structural", "global_reproof"), default="structural")
    parser.add_argument("--fixture", choices=tuple(PROFILES), default="default")
    parser.add_argument("--max-helpers", type=int, default=1)
    parser.add_argument("--helper-provider", choices=("offline", "exchange"), default="offline")
    parser.add_argument("--contract-provider", choices=("offline", "exchange"), default="offline")
    parser.add_argument("--exchange-timeout", type=float, default=180)
    args = parser.parse_args()
    if args.fixture == "gray-counter" and args.mode == "m1-diagnostic":
        parser.error("The Gray-counter stress fixture uses only normal BC or M1")
    if args.max_helpers < 0:
        parser.error("--max-helpers must be nonnegative")
    if not math.isfinite(args.exchange_timeout) or not 0 < args.exchange_timeout <= 180:
        parser.error("--exchange-timeout must be finite and between 0 (exclusive) and 180 seconds")
    if args.helper_provider == "exchange" and (args.mode == "bc" or args.max_helpers == 0):
        parser.error("Exchange requires M1 with a positive helper budget")
    profile = PROFILES[args.fixture]
    root = runner.find_workspace(FIXTURE / "fixture.tcl")
    label = args.mode if args.fixture == "default" else f"{args.fixture}-{args.mode}"
    output = root / "artifacts" / "m1-native" / f"{label}-{uuid4().hex}"
    output.mkdir(parents=True, exist_ok=False)
    backend = NativeM1Backend(output, timeout=60, jobs=1, profile=profile)
    backend.require_transfer_template()

    def record(step):
        with (output / "transitions.jsonl").open("ab") as stream:
            stream.write(json_bytes(asdict(step)))

    # Separate owners keep private-helper and interface-contract mailboxes distinguishable
    # in server status even though the request payload already carries the task.
    providers = {}
    roles = {"helper": args.helper_provider, "contract": args.contract_provider}
    if "exchange" in roles.values():
        from civ.exchange import ExchangeProvider
        providers = {
            role: ExchangeProvider(root, owner=f"{output.name}-{role}", timeout=args.exchange_timeout)
            for role, selection in roles.items() if selection == "exchange"
        }
    owners = {role: provider.owner for role, provider in providers.items()}
    generator = providers["helper"] if "helper" in providers else FixtureProvider(profile.response)
    contracts = (
        ExchangeContracts(backend, providers["contract"]) if "contract" in providers
        else OfflineCandidates()
    )
    (output / "configuration.json").write_bytes(json_bytes({
        "mode": args.mode, "fixture": args.fixture, "max_helpers": args.max_helpers,
        "helper_provider": args.helper_provider, "contract_provider": args.contract_provider,
        "exchange_owners": owners,
        "exchange_timeout_seconds": args.exchange_timeout,
        "candidate_language": "fixed-scalar-boolean-fixture",
    }))
    print(json.dumps({"event": "flow_started", "artifact_dir": str(output),
                      "helper_provider": args.helper_provider,
                      "contract_provider": args.contract_provider,
                      "exchange_owners": owners}), flush=True)
    helpers = None if args.mode == "bc" else LocalHelpers(backend, generator)
    result = run_flow(
        "P_EQ", backend, contracts, Limits(helpers=args.max_helpers), helpers, record,
        diagnostic_helper_scope=Scope.PROVIDER if args.mode == "m1-diagnostic" else None,
        transfer_contract=backend.transfer if args.transfer == "structural" else None,
    )
    provider_dependencies = [dep for support in result.accepted for dep in support.dependencies]
    # A consumer-local helper is not a contract dependency, so record it separately
    # instead of leaving that interaction invisible in the summary.
    consumer_helper_proved = any(
        step.action == "helper_checked" and step.query.scope is Scope.CONSUMER
        and step.check is not None and step.check.verdict is Verdict.PROVED
        for step in result.transitions
    )
    intact = backend.inputs_intact()
    outcome = result.outcome if intact else Outcome.PENDING
    observed_local_helper = bool(provider_dependencies)
    passed = (
        outcome is Outcome.PROVED
        and (args.mode != "m1-diagnostic" or observed_local_helper)
        and (args.mode != "bc" or not observed_local_helper)
    )
    summary = {
        "mode": args.mode, "fixture": args.fixture, "max_helpers": args.max_helpers,
        "helper_provider": args.helper_provider, "contract_provider": args.contract_provider,
        "exchange_owners": owners, "candidate_language": "fixed-scalar-boolean-fixture",
        "transfer_policy": args.transfer, "outcome": outcome,
        "reason": result.reason if intact else "proof_setup_changed",
        "provider_helper_dependency_observed": observed_local_helper,
        "consumer_helper_proved": consumer_helper_proved,
        "jasper_report_version": backend.jasper_version,
        "accepted": [asdict(support) for support in result.accepted],
        "artifact_dir": str(output), "fixture_passed": passed,
    }
    (output / "summary.json").write_bytes(json_bytes(summary))
    print(json.dumps(summary))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
