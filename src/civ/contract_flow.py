"""Bounded requirement-driven contract search over a proof/replay backend."""

from dataclasses import dataclass, replace
from enum import Enum
from typing import Callable, Optional, Protocol, Tuple

from .facts import ProofContext


class Scope(str, Enum):
    CONSUMER = "consumer"
    PROVIDER = "provider"
    BRIDGE = "bridge"
    REPLAY = "replay"


class Verdict(str, Enum):
    PROVED = "proved"
    CEX = "cex"
    PENDING = "pending"
    INVALID = "invalid"
    CONTEXT_MISMATCH = "context_mismatch"
    SAT = "sat"
    UNSAT = "unsat"


class Outcome(str, Enum):
    PROVED = "proved"
    REFUTED = "refuted"
    PENDING = "pending"


@dataclass(frozen=True)
class Candidate:
    expression: str


@dataclass(frozen=True)
class Witness:
    artifact: str
    length: int
    sha256: str


@dataclass(frozen=True)
class ProofLink:
    candidate: Candidate
    run: str
    context: ProofContext


@dataclass(frozen=True)
class StructuralTransfer:
    """A reviewed projection rule applied to native provider proof evidence."""

    template: str
    source_sha256: str
    loader_sha256: str
    contract: ProofLink
    consumer_context: ProofContext
    private_helpers: Tuple[ProofLink, ...]
    projection: Tuple[Tuple[str, str], ...]
    kind: str = "structural_transfer"


@dataclass(frozen=True)
class Support:
    """Proved local support with a native bridge or structural transfer if imported."""

    candidate: Candidate
    proof_run: str
    proof_context: ProofContext
    bridge_run: Optional[str] = None
    bridge_context: Optional[ProofContext] = None
    consumer_context: Optional[ProofContext] = None
    dependencies: Tuple["Support", ...] = ()
    transfer: Optional[StructuralTransfer] = None


@dataclass(frozen=True)
class Query:
    scope: Scope
    goal: str
    candidate: Optional[Candidate] = None
    assumptions: Tuple[Support, ...] = ()
    helper: bool = False


@dataclass(frozen=True)
class Check:
    verdict: Verdict
    run: str
    context: ProofContext
    witness: Optional[Witness] = None
    detail: str = ""
    dependencies: Tuple[Support, ...] = ()


class Backend(Protocol):
    """Proof adapter for fixed, trace-preserving cuts and their original model.

    PROVED on a check certifies the exact query and listed assumptions.
    SAT on replay certifies the target's failure on the original connected
    model under its original environment.
    """
    def expected_context(self, query: Query, witness: Optional[Witness] = None) -> ProofContext: ...
    def check(self, query: Query) -> Check: ...
    def replay(self, query: Query, witness: Witness) -> Check: ...


@dataclass(frozen=True)
class Transition:
    action: str
    query: Query
    check: Optional[Check] = None
    witness: Optional[Witness] = None


@dataclass(frozen=True)
class ContractRequest:
    goal: str
    witness: Witness
    replay: Check
    accepted: Tuple[Support, ...]
    rejected: Tuple[Transition, ...]
    local: Optional[Check] = None


@dataclass(frozen=True)
class HelperRequest:
    query: Query
    unresolved: Check
    prior_attempts: Tuple[Transition, ...] = ()


ContractProvider = Callable[[ContractRequest], Optional[Candidate]]
HelperProvider = Callable[[HelperRequest], Optional[Candidate]]
TransferProvider = Callable[[Query, Check, ProofContext], Optional[StructuralTransfer]]


@dataclass(frozen=True)
class Limits:
    candidates: int = 3
    checks: int = 16
    helpers: int = 2

    def __post_init__(self) -> None:
        if min(self.candidates, self.helpers) < 0 or self.checks <= 0:
            raise ValueError("Candidate/helper limits must be nonnegative; check limit must be positive")


@dataclass(frozen=True)
class FlowResult:
    outcome: Outcome
    reason: str
    accepted: Tuple[Support, ...]
    transitions: Tuple[Transition, ...]


class _CheckLimit(Exception):
    pass


class _Flow:
    def __init__(
        self, backend, candidates, limits, helpers, on_transition,
        diagnostic_helper_scope, transfer_contract,
    ):
        self.backend = backend
        self.candidates = candidates
        self.limits = limits
        self.helpers = helpers
        self.on_transition = on_transition
        self.diagnostic_helper_scope = diagnostic_helper_scope
        self.transfer_contract = transfer_contract
        self.proved = {}
        self.checks = 0
        self.helper_requests = 0
        self.candidate_requests = 0
        self.accepted = []
        self.transitions = []
        self.rejected = []
        self.seen = set()

    def record(self, action, query, check=None, witness=None):
        step = Transition(action, query, check, witness)
        self.transitions.append(step)
        if self.on_transition is not None:
            self.on_transition(step)
        return step

    def helper_matches(self, scope, goal, expected, support):
        if (
            support.bridge_run is not None or support.transfer is not None
            or support.dependencies or support.proof_context.location() != expected.location()
        ):
            return False
        helper = Query(scope, goal, support.candidate, helper=True)
        proof = self.proved.get(support.proof_run)
        return (
            proof is not None and proof.query == helper
            and proof.check.context == support.proof_context == self.backend.expected_context(helper)
        )

    def support_matches(self, query, expected, support):
        if support.bridge_run is None and support.transfer is None:
            return self.helper_matches(query.scope, query.goal, expected, support)
        provider = Query(Scope.PROVIDER, query.goal, support.candidate, support.dependencies)
        proof = self.proved.get(support.proof_run)
        if not (
            query.scope is Scope.CONSUMER and support.consumer_context == expected
            and proof is not None and proof.query == provider
            and proof.check.context == support.proof_context == self.backend.expected_context(provider)
            and all(self.helper_matches(Scope.PROVIDER, query.goal, support.proof_context, dep)
                    for dep in support.dependencies)
        ):
            return False
        if support.transfer is not None:
            return (
                support.bridge_run is None and support.bridge_context is None
                and self.transfer_matches(support.transfer, support)
            )
        bridge = Query(Scope.BRIDGE, query.goal, support.candidate)
        bridge_proof = self.proved.get(support.bridge_run)
        return (
            bridge_proof is not None and bridge_proof.query == bridge
            and bridge_proof.check.context == support.bridge_context == self.backend.expected_context(bridge)
        )

    @staticmethod
    def transfer_matches(certificate, support):
        return (
            isinstance(certificate, StructuralTransfer)
            and certificate.kind == "structural_transfer"
            and certificate.contract == ProofLink(support.candidate, support.proof_run, support.proof_context)
            and certificate.consumer_context == support.consumer_context
            and certificate.private_helpers == tuple(
                ProofLink(dep.candidate, dep.proof_run, dep.proof_context)
                for dep in support.dependencies
            )
        )

    def check(self, query, witness=None, *, baseline=None, exact=None):
        if self.checks >= self.limits.checks:
            raise _CheckLimit
        self.checks += 1
        expected = self.backend.expected_context(query, witness)
        same_environment = baseline is None or (
            expected.environment == baseline.environment and expected.reset == baseline.reset
        )
        if not same_environment or (exact is not None and exact != expected) or any(
            not self.support_matches(query, expected, support) for support in query.assumptions
        ):
            result = Check(
                Verdict.CONTEXT_MISMATCH, "context_validation", expected,
                detail="Checked environment/reset or assumption use differs from its original context",
            )
        else:
            result = self.backend.check(query) if witness is None else self.backend.replay(query, witness)
            if result.context != expected:
                result = replace(
                    result, verdict=Verdict.CONTEXT_MISMATCH, witness=None,
                    detail=f"Returned proof context differs from expected {expected!r}: {result.detail}",
                )
        if not result.run:
            raise ValueError("Proof backend must identify each run")
        result = replace(result, dependencies=query.assumptions)
        step = self.record("checked", query, result, witness)
        if result.verdict is Verdict.PROVED:
            self.proved[result.run] = step
        return result

    def check_with_helper(self, query, *, baseline=None):
        original = self.check(query, baseline=baseline)
        diagnostic = original.verdict is Verdict.PROVED and query.scope is self.diagnostic_helper_scope
        if (
            (original.verdict is not Verdict.PENDING and not diagnostic) or self.helpers is None
            or self.helper_requests >= self.limits.helpers
        ):
            return original
        if diagnostic:
            self.record("helper_diagnostic", query, original)

        latest = original
        current = query
        attempted = {support.candidate.expression for support in query.assumptions}
        if query.candidate is not None:
            attempted.add(query.candidate.expression)
        prior_attempts = []
        try:
            while self.helper_requests < self.limits.helpers:
                self.helper_requests += 1
                helper = self.helpers(HelperRequest(current, latest, tuple(prior_attempts)))
                if helper is None:
                    self.record("no_helper", current)
                    break
                helper_query = Query(query.scope, query.goal, helper, helper=True)
                if helper.expression in attempted:
                    prior_attempts.append(self.record("duplicate_helper", helper_query))
                    continue
                attempted.add(helper.expression)
                self.record("helper_proposed", helper_query)
                if self.backend.expected_context(helper_query).location() != original.context.location():
                    self.record("helper_context_mismatch", helper_query)
                    break

                # Discharge each new H under base E before adding it to the current obligation.
                helper_result = self.check(helper_query, baseline=original.context)
                prior_attempts.append(self.record("helper_checked", helper_query, helper_result))
                if helper_result.verdict is Verdict.CONTEXT_MISMATCH:
                    break
                if helper_result.verdict is not Verdict.PROVED:
                    continue
                support = Support(helper, helper_result.run, helper_result.context)
                current = replace(current, assumptions=current.assumptions + (support,))
                latest = self.check(current, exact=original.context)
                if latest.verdict is Verdict.PROVED:
                    return latest
                if latest.verdict is not Verdict.PENDING:
                    break
        except _CheckLimit:
            if not diagnostic:
                raise
        return original if diagnostic else latest

    def refine(self, goal, witness, replay, local):
        original_context = local.context
        while self.candidate_requests < self.limits.candidates:
            self.candidate_requests += 1
            request = ContractRequest(
                goal, witness, replay, tuple(self.accepted), tuple(self.rejected), local=local
            )
            candidate = self.candidates(request)
            query = Query(Scope.PROVIDER, goal, candidate)
            if candidate is None:
                self.record("no_contract", query)
                return "no_contract"
            if candidate.expression in self.seen:
                self.record("duplicate_contract", query)
                continue
            self.seen.add(candidate.expression)
            self.record("contract_proposed", query)
            provider = self.check_with_helper(query, baseline=original_context)
            if provider.verdict in (Verdict.CEX, Verdict.INVALID):
                self.rejected.append(self.record("contract_rejected", query, provider))
                continue
            if provider.verdict is not Verdict.PROVED:
                return "provider_pending"
            support = Support(
                candidate, provider.run, provider.context, consumer_context=original_context,
                dependencies=provider.dependencies,
            )
            if self.transfer_contract is not None:
                checked_query = replace(query, assumptions=provider.dependencies)
                certificate = self.transfer_contract(checked_query, provider, original_context)
                if not self.transfer_matches(certificate, support):
                    self.record("transfer_rejected", checked_query)
                    return "transfer_pending"
                support = replace(support, transfer=certificate)
                if not self.support_matches(Query(Scope.CONSUMER, goal), original_context, support):
                    self.record("transfer_rejected", checked_query)
                    return "transfer_pending"
            else:
                bridge = self.check(Query(Scope.BRIDGE, goal, candidate), baseline=original_context)
                if bridge.verdict is not Verdict.PROVED:
                    return "bridge_pending"
                support = replace(support, bridge_run=bridge.run, bridge_context=bridge.context)
            self.accepted.append(support)
            self.record("contract_discharged", Query(Scope.CONSUMER, goal, assumptions=(support,)))
            return None
        return "candidate_limit"

    def solve(self, goal):
        while True:
            query = Query(Scope.CONSUMER, goal, assumptions=tuple(self.accepted))
            local = self.check_with_helper(query)
            if local.verdict is Verdict.PROVED:
                return Outcome.PROVED, "consumer_proved"
            if local.verdict is not Verdict.CEX:
                return Outcome.PENDING, "consumer_pending"
            if local.witness is None:
                return Outcome.PENDING, "missing_local_witness"
            replay = self.check(Query(Scope.REPLAY, goal), local.witness, baseline=local.context)
            if replay.verdict is Verdict.SAT:
                return Outcome.REFUTED, "connected_counterexample"
            if replay.verdict is not Verdict.UNSAT:
                return Outcome.PENDING, "replay_pending"
            reason = self.refine(goal, local.witness, replay, local)
            if reason is not None:
                return Outcome.PENDING, reason


def run_flow(
    goal: str,
    backend: Backend,
    contract_provider: ContractProvider,
    limits: Limits = Limits(),
    helper_provider: Optional[HelperProvider] = None,
    on_transition: Optional[Callable[[Transition], None]] = None,
    *,
    diagnostic_helper_scope: Optional[Scope] = None,
    transfer_contract: Optional[TransferProvider] = None,
) -> FlowResult:
    """Run BC, or the same policy with M1's locally scoped helper hook."""
    if diagnostic_helper_scope is not None and (
        helper_provider is None or diagnostic_helper_scope not in (Scope.PROVIDER, Scope.CONSUMER)
    ):
        raise ValueError("A helper diagnostic must select a provider or consumer with a helper provider")
    flow = _Flow(
        backend, contract_provider, limits, helper_provider, on_transition,
        diagnostic_helper_scope, transfer_contract,
    )
    try:
        outcome, reason = flow.solve(goal)
    except _CheckLimit:
        outcome, reason = Outcome.PENDING, "check_limit"
    return FlowResult(outcome, reason, tuple(flow.accepted), tuple(flow.transitions))
