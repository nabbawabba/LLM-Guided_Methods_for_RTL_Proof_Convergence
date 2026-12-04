"""Request an interface-only contract for the exact reviewed fixture cut."""

from dataclasses import asdict
from pathlib import Path
from tempfile import mkdtemp

from .contract_flow import Candidate, ContractRequest, Query, Scope, Verdict
from .contracts import TARGETS, read_witness, replay_sequence
from .generation import (
    CONTRACT_CANDIDATES, CONTRACT_PORTS, GenerationRequest, candidate_prefix, digest, json_bytes,
)
from .structural_transfer import expression


MAX_WITNESS_BYTES = 65536
PINNED_INPUTS = ("shared_input.sv", "fixture.tcl")
PORTS = set(CONTRACT_PORTS)
INSTRUCTIONS = (
    "The selected assertion failed in the retained consumer, and exact initialized replay of "
    "that witness in the original connected design was UNSAT. Propose at most one unproved "
    "constraint on the cut interface that excludes this spurious behavior without excluding "
    "reachable provider behavior. Use the original provider logic and the accepted/rejected "
    "contracts to refine your proposal. Provider proof and transfer will be checked separately. "
    "Any listed active local helper is private consumer-local support already discharged by the "
    "proof flow in that same local context; it is not an exportable guarantee, it is not part of "
    "the contract vocabulary, and the provider proof and connected replay do not assume it. "
    "Return an empty batch if you cannot propose a justified next candidate."
)


def interface_predicate(candidate):
    """Admit only the reviewed single-cycle left/right grammar, guarded by reset."""
    return expression(candidate, PORTS)


def local_helpers(backend, goal, local, supports):
    """Recheck the receipt shape of consumer-local helpers active in the failing check.

    The flow proved each support against its own expected context before returning
    this Check, so this only rebinds the receipt to the expected native helper
    identity in this consumer context and refuses anything shaped like an exported
    contract or an unresolved obligation. It does not re-establish the proof.
    """
    for support in supports:
        if (
            not support.proof_run or support.bridge_run is not None
            or support.bridge_context is not None or support.consumer_context is not None
            or support.transfer is not None or support.dependencies
        ):
            raise ValueError("Active local support must be an independently proved private helper")
        helper = Query(Scope.CONSUMER, goal, support.candidate, helper=True)
        if (
            support.proof_context != backend.expected_context(helper)
            or support.proof_context.location() != local.context.location()
        ):
            raise ValueError("Active local helper was not proved in this consumer proof context")
    return supports


def build_request(backend, request: ContractRequest, evidence: Path):
    backend.require_transfer_template()
    local = request.local
    replay = request.replay
    if (
        request.goal not in TARGETS or local is None or replay is None
        or local.verdict is not Verdict.CEX
    ):
        raise ValueError("A fixed original consumer goal and initialized local CEX are required")
    # The flow assumes the imported contracts first and may append independently proved
    # consumer-local helpers, so the accepted contracts are an exact ordered prefix and
    # the remainder is the active private support for this same obligation.
    accepted = tuple(request.accepted)
    if tuple(local.dependencies[:len(accepted)]) != accepted:
        raise ValueError("Accepted contracts are not the exact prefix of the failing local check")
    helpers = local_helpers(backend, request.goal, local, tuple(local.dependencies[len(accepted):]))
    for support in accepted:
        try:
            interface_predicate(support.candidate)
        except ValueError as error:
            # A private helper relabeled as accepted support must never be described
            # to the model as an established interface guarantee.
            raise ValueError(f"Accepted support is not an interface contract: {error}") from error
        if not support.proof_run or (support.bridge_run is None and support.transfer is None):
            # The dual of the private-helper shape: an accepted entry carries the
            # native bridge or the reviewed transfer that discharged its import.
            raise ValueError("Accepted support is not a discharged interface contract")
        if support.consumer_context != local.context:
            raise ValueError("Accepted support was not imported into this consumer context")
    local_query = Query(Scope.CONSUMER, request.goal, assumptions=local.dependencies)
    replay_query = Query(Scope.REPLAY, request.goal)
    if (
        replay.context.environment != local.context.environment
        or replay.context.reset != local.context.reset
    ):
        raise ValueError("Connected replay did not use the original environment and reset")
    if (
        not backend.inputs_intact()
        or local.context != backend.expected_context(local_query)
        or local.witness != request.witness
        or replay.verdict is not Verdict.UNSAT or replay.dependencies
        or replay.context != backend.expected_context(replay_query, request.witness)
        or Path(request.witness.artifact).resolve() != (Path(local.run) / "local.vcd").resolve()
    ):
        raise ValueError("Local CEX and connected replay do not match the pinned fixture query")
    witness = Path(request.witness.artifact)
    with witness.open("rb") as stream:
        raw = stream.read(MAX_WITNESS_BYTES + 1)
    if not raw or len(raw) > MAX_WITNESS_BYTES or digest(raw) != request.witness.sha256:
        raise ValueError("Local CEX waveform is missing, changed, or oversized")
    snapshot = evidence / "local.vcd"
    snapshot.write_bytes(raw)
    samples = read_witness(snapshot, request.goal, request.witness.length)
    sources = {}
    source_hashes = {}
    for name in PINNED_INPUTS:
        path = backend.output / name
        data = path.read_bytes()
        source_hashes[name] = digest(data)
        if source_hashes[name] != backend.snapshots.get(path):
            raise ValueError(f"Pinned fixture input changed: {name}")
        sources[name] = data.decode("utf-8")
    context = {
        "sources": sources,
        "source_sha256": source_hashes,
        "target": {"goal": request.goal, "native": local.context.target,
                   "failure_predicate": TARGETS[request.goal]},
        "cut": {"consumer_model": local.context.model, "consumer_scope": local.context.scope,
                "interface_ports": list(CONTRACT_PORTS)},
        "environment": {"fingerprint": local.context.environment,
                        "interface_ports": list(CONTRACT_PORTS)},
        "clock": "posedge clk", "reset": local.context.reset,
        "trace": {"kind": "initialized_local_cex", "receipt": asdict(local),
                  "samples": [asdict(sample) for sample in samples], "vcd": raw.decode("utf-8")},
        "connected_replay": {"kind": "initialized_exact_prefix", "receipt": asdict(replay),
                             "cover": replay_sequence(request.goal, samples)},
        "accepted": [asdict(support) for support in accepted],
        "active_local_helpers": [
            {"expression": support.candidate.expression, "proof_run": support.proof_run,
             "proof_context": asdict(support.proof_context), "vocabulary": "consumer_local",
             "admission": "independently_checked_local_support", "exportable": False}
            for support in helpers
        ],
        "rejected": [asdict(step) for step in request.rejected],
        "structural_template": backend.transfer_template,
    }
    context["context_sha256"] = digest(json_bytes(context))
    return GenerationRequest.create(
        instructions=INSTRUCTIONS, context=context, max_candidates=1, task=CONTRACT_CANDIDATES,
    )


class ExchangeContracts:
    """Ask a generation provider for one unproved interface contract per refinement."""

    def __init__(self, backend, generator):
        self.backend = backend
        self.generator = generator

    def __call__(self, request):
        try:
            evidence = Path(mkdtemp(prefix="contract-generation-", dir=self.backend.output))
        except OSError:
            return None
        try:
            package = build_request(self.backend, request, evidence)
        except (OSError, ValueError) as error:
            return self._refuse(evidence, "request_rejected", str(error))
        try:
            generated = self.generator.generate(package)
            generated.write_evidence(evidence / "generation")
        except OSError as error:
            return self._refuse(evidence, "generation_unavailable", str(error))
        reason = self._reject_reason(package, generated)
        if reason is not None:
            return self._refuse(evidence, "candidate_rejected", reason, generated)
        proposal = generated.candidates[0]
        candidate = Candidate(proposal.expression)
        self._record(evidence, {
            "outcome": "candidate_only", "candidate_id": proposal.id,
            "expression": proposal.expression, "signals": list(proposal.signals),
            "guarded_predicate": interface_predicate(candidate),
            "request_sha256": digest(package.payload),
            "backend_id": generated.backend_id, "model_id": generated.model_id,
        })
        return candidate

    def _reject_reason(self, package, generated):
        """Rebind the answer to this exact request and the interface grammar."""
        if generated.request != package:
            return "Generated result does not bind the exact contract request"
        if generated.outcome != "generated":
            return f"Generation outcome {generated.outcome}: {generated.error}"
        if len(generated.candidates) != 1:
            return f"Expected one contract candidate, received {len(generated.candidates)}"
        proposal = generated.candidates[0]
        if not proposal.id.startswith(candidate_prefix(package.task)):
            return f"Candidate {proposal.id} is not an interface contract proposal"
        if set(proposal.signals) - PORTS:
            return f"Candidate {proposal.id} names signals outside the cut interface"
        if not self.backend.inputs_intact():
            return "Pinned proof inputs changed while the candidate was generated"
        try:
            self.backend.require_transfer_template()
            interface_predicate(Candidate(proposal.expression))
        except ValueError as error:
            return str(error)
        return None

    def _refuse(self, evidence, outcome, reason, generated=None):
        record = {"outcome": outcome, "reason": reason}
        if generated is not None:
            record["generation_outcome"] = generated.outcome
            record["candidate_ids"] = [proposal.id for proposal in generated.candidates]
        self._record(evidence, record)
        return None

    @staticmethod
    def _record(evidence, record):
        try:
            (evidence / "admission.json").write_bytes(json_bytes(record))
        except OSError:
            pass
