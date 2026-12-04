"""Exercise a native instance cut on the reviewed connected toy."""

import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from civ import native_cut, runner, structural_transfer
from civ.contract_flow import Candidate, Query, Scope, Verdict, Witness
from civ.contracts import TARGETS, read_witness
from civ.facts import FactStatus, ProofContext
from civ.generation import digest, json_bytes
from civ.native_cut import (
    INSTANCE, NATIVE_SCOPE, OUTPUTS, NativeCutTransfer,
    normalized_trace, parse_boundary, transfer_native,
)
from examples.contracts.run_flow import FIXTURE, JasperBackend


HERE = Path(__file__).resolve().parent
TCL = HERE / "native.tcl"
SEQUENTIAL = HERE.parent / "m1_native"
CONTRACT = Candidate("left == right")


class NativeBackend(JasperBackend):
    def __init__(self, output, sequential):
        super().__init__(
            output, timeout=45, jobs=1, fixture=SEQUENTIAL if sequential else FIXTURE,
            transfer_template="sequential-provider-pair" if sequential else "stateless-provider-pair",
            extra_setup=(Path(__file__), Path(native_cut.__file__), TCL),
        )
        self.require_transfer_template()

    def launch(self, top, commands, query, context):
        setup = [f"source {runner.tcl_string(TCL)}", "native_require_uncut"]
        return super().launch(top, [*setup, *commands], query, context)

    def context_for_cut(self, goal):
        original = self.expected_context(Query(Scope.CONSUMER, goal))
        return ProofContext(
            original.model.removesuffix(":local_cut") + ":connected",
            original.environment, original.reset, NATIVE_SCOPE,
            f"connected.check_targets.{goal}",
        )

    def cut(self, goal, certificate=None):
        context = self.context_for_cut(goal)
        target = context.target
        commands = ["native_cut_boundary"]
        conditional = certificate is not None
        if conditional:
            if (not isinstance(certificate, NativeCutTransfer)
                    or certificate.native_context != context
                    or certificate.provider_projection.contract.candidate != CONTRACT):
                raise ValueError("Conditional cut requires the exact discharged transfer")
            # Assume exactly the guarded contract the transfer certificate carries.
            guard = structural_transfer.expression(
                certificate.provider_projection.contract.candidate, set(OUTPUTS),
            )
            commands.append(f"assume -name SUPPORT_0 {{{guard}}}")
        commands.extend(self.assumption_inventory(int(conditional)))
        kind = "initialized_native_cut_conditional" if conditional else "initialized_native_cut"
        commands.append(f"civ::prove {target} {kind} -prefer_shortest -time_limit 5s")
        if not conditional:
            commands.append(
                f'if {{[get_property_info -list status {target}] eq "cex"}} '
                f'{{ contract_export_witness {target} native-cut }}'
            )
        result = self.launch("connected", commands, Query(Scope.CONSUMER, goal), context)
        evidence = self.native_evidence(result, context, kind)
        path = Path(result["run_dir"])
        try:
            boundary = parse_boundary(result.get("events", ()))
        except ValueError:
            boundary = None
        if conditional and boundary != certificate.boundary:
            boundary = None
        return evidence, boundary, path

    def projection(self, goal, provider, boundary, context):
        query = Query(Scope.PROVIDER, goal, CONTRACT)
        if provider.context != self.expected_context(query) or not self.inputs_intact():
            raise ValueError("Local contract proof context differs from the reviewed provider")
        structural = structural_transfer.mint_transfer(
            template=self.transfer_template,
            source=(self.output / "shared_input.sv").read_bytes(),
            loader=(self.output / "fixture.tcl").read_bytes(),
            query=query, proof=provider,
            consumer=self.expected_context(Query(Scope.CONSUMER, goal)),
        )
        return transfer_native(structural, boundary, context)


def run_cut(backend, goal):
    initial, boundary, cut_run = backend.cut(goal)
    summary = {
        "goal": goal, "outcome": "pending", "cut_run": str(cut_run),
        "cut_evidence": asdict(initial), "boundary": asdict(boundary) if boundary else None,
    }
    if boundary is None or initial.verdict() is not FactStatus.REJECTED:
        if boundary and initial.verdict() is FactStatus.CONDITIONAL and backend.inputs_intact():
            # A proof with free provider outputs over-approximates the original design.
            summary.update(outcome="proved", reason="unconditional_native_cut")
        else:
            summary["reason"] = "native_cut_pending"
        return summary

    raw = cut_run / "native-cut.vcd"
    parent_view = backend.output / "replay-observation.vcd"
    try:
        raw_bytes = raw.read_bytes()
        samples_bytes = normalized_trace(raw_bytes)
        length = int((cut_run / "native-cut.length").read_text())
        parent_view.write_bytes(samples_bytes)
        samples = read_witness(parent_view, goal, length)
    except (OSError, ValueError) as error:
        summary.update(reason="invalid_cut_witness", error=str(error))
        return summary
    witness = Witness(str(parent_view), length, digest(samples_bytes))
    summary["witness"] = {
        "raw_path": str(raw), "raw_sha256": digest(raw_bytes),
        "projection": asdict(witness), "samples": [asdict(sample) for sample in samples],
    }
    replay = backend.replay(Query(Scope.REPLAY, goal), witness)
    summary["uncut_replay"] = asdict(replay)
    if replay.verdict is Verdict.SAT:
        summary.update(outcome="refuted", reason="exact_connected_replay")
        return summary
    if replay.verdict is not Verdict.UNSAT:
        summary["reason"] = "connected_replay_pending"
        return summary

    provider = backend.check(Query(Scope.PROVIDER, goal, CONTRACT))
    summary["provider"] = asdict(provider)
    if provider.verdict is not Verdict.PROVED:
        summary["reason"] = "provider_pending"
        return summary
    try:
        certificate = backend.projection(goal, provider, boundary, initial.context)
        certificate_bytes = json_bytes(asdict(certificate))
        artifact = backend.output / "native-cut-transfer.json"
        artifact.write_bytes(certificate_bytes)
        conditional, conditional_boundary, conditional_run = backend.cut(goal, certificate)
    except (OSError, ValueError) as error:
        # An uncertified projection leaves the original target pending.
        summary.update(reason="transfer_pending", error=str(error))
        return summary
    summary.update(
        conditional_run=str(conditional_run), conditional_evidence=asdict(conditional),
        required_transfer_sha256=hashlib.sha256(certificate_bytes).hexdigest(),
        transfer=str(artifact),
    )
    if (
        conditional_boundary == boundary and conditional.verdict() is FactStatus.CONDITIONAL
        and backend.inputs_intact() and artifact.read_bytes() == certificate_bytes
    ):
        summary.update(outcome="proved", reason="native_cut_with_structural_transfer")
    else:
        summary["reason"] = "conditional_cut_pending"
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", choices=("stateless", "sequential"), required=True)
    parser.add_argument("--goal", choices=tuple(TARGETS), default="P_EQ")
    parser.add_argument("--instance", default=INSTANCE)
    args = parser.parse_args()
    if args.instance != INSTANCE:
        parser.error("Only the reviewed original_providers instance is supported")
    workspace = runner.find_workspace(TCL)
    output = workspace / "artifacts" / "native-cuts" / uuid4().hex
    output.mkdir(parents=True, exist_ok=False)
    backend = NativeBackend(output, args.fixture == "sequential")
    summary = run_cut(backend, args.goal)
    summary["fixture"] = args.fixture
    summary["artifact_dir"] = str(output)
    summary["jasper_report_version"] = backend.jasper_version
    summary["proof_setup_intact"] = backend.inputs_intact()
    if not summary["proof_setup_intact"]:
        summary.update(outcome="pending", reason="proof_setup_changed")
    (output / "summary.json").write_bytes(json_bytes(summary))
    print(json.dumps(summary))
    expected = "proved" if args.goal == "P_EQ" else "refuted"
    return int(summary["outcome"] != expected)


if __name__ == "__main__":
    raise SystemExit(main())
