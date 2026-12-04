"""In-memory proof obligations with exact contexts and dependency closure."""

from dataclasses import dataclass
from enum import Enum
from typing import Dict, Iterable, Mapping, Optional, Tuple, Union


@dataclass(frozen=True)
class ProofContext:
    """Adapter-supplied fingerprints and exact native target identity."""

    model: str
    environment: str
    reset: str
    scope: str
    target: str

    def __post_init__(self) -> None:
        if not all((self.model, self.environment, self.reset, self.scope, self.target)):
            raise ValueError("Every proof context field is required")

    def location(self) -> Tuple[str, str, str, str]:
        return self.model, self.environment, self.reset, self.scope


@dataclass(frozen=True)
class FactRef:
    name: str
    context: ProofContext


class FactKind(Enum):
    ORIGINAL = "original"
    HELPER = "helper"
    CONTRACT = "contract"
    BRIDGE = "bridge"


@dataclass(frozen=True)
class BridgeMapping:
    """An exact provider-to-consumer interpretation checked as a bridge fact."""

    provider: FactRef
    consumer: FactRef
    fingerprint: str


@dataclass(frozen=True)
class Dependency:
    fact: FactRef
    bridge: Optional[FactRef] = None


@dataclass(frozen=True)
class FactSpec:
    ref: FactRef
    kind: FactKind
    dependencies: Tuple[Dependency, ...] = ()
    mapping: Optional[BridgeMapping] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "dependencies", tuple(self.dependencies))
        if not self.ref.name:
            raise ValueError("A fact requires a name")
        if (self.kind is FactKind.BRIDGE) != (self.mapping is not None):
            raise ValueError("A bridge fact requires an explicit mapping")
        if self.mapping and self.mapping.fingerprint != self.ref.context.scope:
            raise ValueError("A bridge proof must use the declared mapping fingerprint")

    def requirements(self) -> Iterable[FactRef]:
        for edge in self.dependencies:
            yield edge.fact
            if edge.bridge is not None:
                yield edge.bridge


class FactStatus(Enum):
    CANDIDATE = "candidate"
    PENDING = "pending"
    REJECTED = "rejected"
    CONDITIONAL = "conditional"
    PROVED = "proved"


@dataclass(frozen=True)
class Attempt:
    """Opaque per-ledger handle returned when a proof becomes pending."""

    ref: FactRef
    revision: int


@dataclass(frozen=True)
class ProofEvidence:
    """Native proof event bound by the adapter to the actual checked context."""

    context: ProofContext
    dependencies: Tuple[Dependency, ...]
    run_id: str
    outcome: str
    query_kind: str
    native_target: str
    status: str
    validity: str
    sst: str
    raw_reason: str
    target_bound: Union[int, str]
    sources_changed: bool
    artifact_errors: Tuple[str, ...]
    retained_slot: Optional[str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "dependencies", tuple(self.dependencies))
        object.__setattr__(self, "artifact_errors", tuple(self.artifact_errors))

    @classmethod
    def from_run(
        cls,
        result: Mapping,
        context: ProofContext,
        dependencies: Iterable[Dependency] = (),
        query_kind: str = "initialized",
    ) -> "ProofEvidence":
        events = [
            event for event in result.get("events", ())
            if event.get("event") == "property"
            and event.get("property") == context.target
            and event.get("query_kind") == query_kind
        ]
        if len(events) > 1:
            raise ValueError("Ambiguous native result for " + context.target)
        event = events[0] if events else {}
        return cls(
            context=context,
            dependencies=tuple(dependencies),
            run_id=result.get("run_id", ""),
            outcome=result.get("outcome", ""),
            query_kind=event.get("query_kind", ""),
            native_target=event.get("property", ""),
            status=event.get("status", ""),
            validity=event.get("validity_status", ""),
            sst=event.get("sst", ""),
            raw_reason=event.get("raw_reason", ""),
            target_bound=event.get("target_bound", 0),
            sources_changed=result.get("sources_changed", False),
            artifact_errors=result.get("artifact_errors", ()),
            retained_slot=result.get("retained_slot"),
        )

    def verdict(self) -> FactStatus:
        initialized = self.query_kind == "initialized" or self.query_kind.startswith("initialized_")
        no_target_bound = (
            self.target_bound == "0" or (type(self.target_bound) is int and self.target_bound == 0)
        )
        if not (
            self.run_id and self.outcome == "completed" and initialized
            and self.native_target == self.context.target and self.sst == "0"
            and no_target_bound and self.sources_changed is False
            and not self.artifact_errors and self.retained_slot is None
        ):
            return FactStatus.PENDING
        if self.status == self.validity == "proven" and self.raw_reason in {"proven", "determined"}:
            # Dependency closure is checked separately before acceptance.
            return FactStatus.CONDITIONAL
        if self.status == self.validity == "cex" and self.raw_reason in {"cex", "determined"}:
            return FactStatus.REJECTED
        return FactStatus.PENDING


@dataclass
class _Entry:
    spec: FactSpec
    attempt: Optional[Attempt] = None
    evidence: Optional[ProofEvidence] = None


class ProofLedger:
    """One case with a fixed roster of original targets."""

    def __init__(self, originals: Iterable[FactRef]) -> None:
        self._originals = tuple(originals)
        self._original_names = {ref.name for ref in self._originals}
        if not self._originals or len(self._original_names) != len(self._originals):
            raise ValueError("A case requires nonempty, unique original targets")
        self._entries: Dict[str, _Entry] = {}
        self._revision = 0

    def _validate_edges(self, spec: FactSpec, specs: Mapping[str, FactSpec]) -> None:
        for ref in spec.requirements():
            if ref.name not in specs or specs[ref.name].ref != ref:
                raise ValueError("Missing or stale dependency context: " + ref.name)
        for edge in spec.dependencies:
            same_location = edge.fact.context.location() == spec.ref.context.location()
            if same_location and edge.bridge is None:
                continue
            if edge.bridge is None:
                raise ValueError("Cross-context dependency requires an explicit bridge")
            bridge = specs[edge.bridge.name]
            if (
                bridge.kind is not FactKind.BRIDGE
                or bridge.mapping is None
                or bridge.mapping.provider != edge.fact
                or bridge.mapping.consumer != spec.ref
            ):
                raise ValueError("Bridge does not certify this dependency edge")

    def declare(self, spec: FactSpec) -> None:
        name = spec.ref.name
        if (name in self._original_names) != (spec.kind is FactKind.ORIGINAL):
            raise ValueError("Original status must match the case roster: " + name)

        specs = {key: entry.spec for key, entry in self._entries.items()}
        specs[name] = spec
        self._validate_edges(spec, specs)
        remaining = list(spec.requirements())
        seen = set()
        while remaining:
            ref = remaining.pop()
            if ref.name == name:
                raise ValueError("Cyclic proof dependency involving " + name)
            if ref.name not in seen:
                seen.add(ref.name)
                remaining.extend(specs[ref.name].requirements())

        if name in self._entries:
            if self._entries[name].spec == spec:
                return
            self.invalidate(name)
        self._entries[name] = _Entry(spec)

    def _clear_dependents(self, name: str) -> None:
        remaining = [name]
        seen = {name}
        while remaining:
            changed = remaining.pop()
            for key, entry in self._entries.items():
                if key not in seen and any(ref.name == changed for ref in entry.spec.requirements()):
                    entry.attempt = None
                    entry.evidence = None
                    remaining.append(key)
                    seen.add(key)

    def invalidate(self, name: str) -> None:
        entry = self._entries[name]
        entry.attempt = None
        entry.evidence = None
        self._clear_dependents(name)

    def begin(self, name: str) -> Attempt:
        entry = self._entries[name]
        self._validate_edges(entry.spec, {key: row.spec for key, row in self._entries.items()})
        if entry.attempt is not None or self.status(name) not in (FactStatus.CANDIDATE, FactStatus.PENDING):
            raise ValueError("Fact is already running or has a completed native verdict: " + name)
        self._revision += 1
        entry.attempt = Attempt(entry.spec.ref, self._revision)
        return entry.attempt

    def finish(self, attempt: Attempt, evidence: ProofEvidence) -> FactStatus:
        entry = self._entries[attempt.ref.name]
        if entry.attempt is not attempt:
            raise ValueError("Stale or unknown proof attempt: " + attempt.ref.name)
        if evidence.context != entry.spec.ref.context or evidence.dependencies != entry.spec.dependencies:
            raise ValueError("Native evidence has a different context or declared dependency set")
        entry.evidence = evidence
        entry.attempt = None
        if evidence.verdict() is FactStatus.REJECTED:
            self._clear_dependents(attempt.ref.name)
        return self.status(attempt.ref.name)

    def evidence(self, name: str) -> Optional[ProofEvidence]:
        return self._entries[name].evidence

    def _status(self, name: str, cache: Dict[str, FactStatus]) -> FactStatus:
        if name in cache:
            return cache[name]
        entry = self._entries[name]
        if entry.attempt is not None:
            verdict = FactStatus.PENDING
        elif entry.evidence is None:
            verdict = FactStatus.CANDIDATE
        else:
            verdict = entry.evidence.verdict()
            if verdict is FactStatus.CONDITIONAL and all(
                self._entries[ref.name].spec.ref == ref
                and self._status(ref.name, cache) is FactStatus.PROVED
                for ref in entry.spec.requirements()
            ):
                verdict = FactStatus.PROVED
        cache[name] = verdict
        return verdict

    def status(self, name: str) -> FactStatus:
        return self._status(name, {})

    def whole_case_proved(self) -> bool:
        cache: Dict[str, FactStatus] = {}
        return all(
            ref.name in self._entries
            and self._entries[ref.name].spec.ref == ref
            and self._status(ref.name, cache) is FactStatus.PROVED
            for ref in self._originals
        )
