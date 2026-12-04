"""The exact structural projection rule for the reviewed contract fixtures."""

import hashlib
import re
from typing import Optional

from .contract_flow import Check, ProofLink, Query, Scope, StructuralTransfer, Verdict
from .facts import ProofContext


# The byte pins cover precisely the port declarations, bodies, hierarchy,
# consumer/checker identity and loader that establish the projection argument.
SOURCE_PINS = {
    "stateless-provider-pair": "db8cfc577de72665d00540f697fca91cae1054b0e8ed17c53b5bb8be215b1d55",
    "sequential-provider-pair": "d14727ece161166c6a8fbde04328ab2af64d1f6561d81a09983dcf9ed2e0ef5a",
    "gray-counter-provider-pair": "c2fff83023e3be9256e90aeddb7c1913bd9358726c2ed2ffaf1d722062ae5f76",
}
LOADER_PIN = "359d987b18de75442d107383903432a7a0b82d2fe107d98961ab65129bd929a7"
BASE_ENVIRONMENT = "toy-original-E:free-inputs"
RESET = "posedge-clk:initialized-rst;disable-while-rst"
MAPPING = "shared-input-toy-v1:cycle-identical-left-right"

PROVIDER_STATE = {
    "stateless-provider-pair": "provider has no state",
    "sequential-provider-pair": (
        "q mapped by identity; first admitted q follows the same synchronous reset assignment q=0"
    ),
    "gray-counter-provider-pair": (
        "binary_count[23:0], gray_count[23:0], and bad mapped by bit identity; "
        "the same synchronous reset initializes all three to zero; shared is the free step "
        "and data input in both elaborations"
    ),
}



def expression(candidate, names):
    options = "|".join(sorted(names))
    atom = rf"!?(?:{options})"
    grammar = rf"{atom}(?: (?:==|!=|&&|\|\|) {atom})?"
    if not re.fullmatch(grammar, candidate.expression, flags=re.ASCII):
        raise ValueError("Expected a simple one-cycle Boolean expression on declared cut ports")
    return f"rst || ({candidate.expression})"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def mint_transfer(
    *, template: str, source: bytes, loader: bytes, query: Query, proof: Check,
    consumer: ProofContext,
) -> Optional[StructuralTransfer]:
    """Apply the pinned rule. The caller owns native proof/dependency validation."""
    source_sha = sha(source)
    loader_sha = sha(loader)
    if (
        SOURCE_PINS.get(template) != source_sha or LOADER_PIN != loader_sha
        or query.scope is not Scope.PROVIDER or query.candidate is None or query.helper
        or proof.verdict is not Verdict.PROVED or not proof.run
        or proof.dependencies != query.assumptions
        or re.fullmatch(re.escape(BASE_ENVIRONMENT) + ":setup-sha256:[a-f0-9]{64}",
                        proof.context.environment) is None
        or proof.context.environment != consumer.environment
        or proof.context.reset != RESET or consumer.reset != RESET
        or proof.context.model != f"sha256:{source_sha}:provider_pair"
        or consumer.model != f"sha256:{source_sha}:local_cut"
        or proof.context.scope != f"{MAPPING}:provider_pair"
        or consumer.scope != f"{MAPPING}:local_cut"
        or consumer.target != f"local_cut.check_targets.{query.goal}"
    ):
        return None
    try:
        expression(query.candidate, {"left", "right"})
    except ValueError:
        return None
    predicate_id = sha(query.candidate.expression.encode())
    if proof.context.target != "FLOW_TARGET_" + predicate_id:
        return None
    helper_runs = set()
    for dep in proof.dependencies:
        if (
            not dep.proof_run or dep.proof_run == proof.run or dep.proof_run in helper_runs
            or dep.proof_context.location() != proof.context.location()
            or dep.proof_context.target != "FLOW_TARGET_" + sha(dep.candidate.expression.encode())
            or dep.bridge_run is not None or dep.bridge_context is not None
            or dep.consumer_context is not None or dep.transfer is not None or dep.dependencies
        ):
            return None
        helper_runs.add(dep.proof_run)
    projection = (
        ("provider_instance", "connected.original_providers:provider_pair"),
        ("clock", "connected.clk is original_providers.clk; local uses the same posedge sample"),
        ("reset", "connected.rst is original_providers.rst; local and connected use reset -expression rst"),
        ("provider_input", "connected.shared is original_providers.shared; local shared is free"),
        ("provider_outputs", "connected.left/right are original_providers.left/right, same bit and cycle"),
        ("consumer_cut", "same consumer and targets, free left/right and identical clk/rst/tag/history"),
        ("contract_guard", "same rst || interface predicate at each admitted sample"),
        ("provider_state", PROVIDER_STATE[template]),
    )
    return StructuralTransfer(
        template=template, source_sha256=source_sha, loader_sha256=loader_sha,
        contract=ProofLink(query.candidate, proof.run, proof.context), consumer_context=consumer,
        private_helpers=tuple(
            ProofLink(dep.candidate, dep.proof_run, dep.proof_context) for dep in proof.dependencies
        ),
        projection=projection,
    )
