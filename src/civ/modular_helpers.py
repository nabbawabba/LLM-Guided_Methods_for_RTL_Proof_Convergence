"""Bounded modular-helper routing and a connected two-provider Jasper fixture."""

import argparse
from dataclasses import asdict, dataclass, replace
import hashlib
import json
from pathlib import Path
from typing import Callable, Mapping, Optional

from . import facts, runner
from .facts import FactStatus, ProofContext, ProofEvidence
from .runner import find_workspace, run, tcl_string


MODULAR_STEPS = ("provider_b", "provider_c", "alignment", "bridge")
BUDGETS = {"direct": 2, "fallback": 10, "original_conditional": 5}
HELPER = "x == y"
# This composition rule describes the exact fixture source and query semantics.
FIXTURE_HASHES = {
    "design.sv": "708299c6ed3568debc3b060e6b9bfff016fd979119676e2fad4b6119d2abf711",
    "phase.tcl": "733e7d522085a47ec04c4f406f9c329dedb4ae4863136a4c0b28dd4e4a24caa4",
}


@dataclass(frozen=True)
class Phase:
    name: str
    context: ProofContext
    top: str
    budget_seconds: int


@dataclass(frozen=True)
class Attempt:
    phase: Phase
    evidence: ProofEvidence
    tool_version: Optional[str] = None

    @property
    def verdict(self) -> FactStatus:
        if self.evidence.context != self.phase.context or self.evidence.dependencies:
            return FactStatus.PENDING
        return self.evidence.verdict()


@dataclass(frozen=True)
class Decision:
    route: str
    helper_status: str
    attempts: tuple[Attempt, ...]

    @property
    def certified(self) -> bool:
        return self.helper_status == "certified"


def route_helper(
    phases: Mapping[str, Phase], attempt: Callable[[Phase], Attempt], *,
    representable: bool,
    force_modular: bool = False,
    allow_fallback: bool = False,
) -> Decision:
    """Route one H with a bounded two-provider template.

    The caller supplies immutable, correctly bound proof phases. Each modular
    phase includes its actual model, environment, sampling, and target context.
    A bridge CEX is a diagnostic only. A direct initialized H CEX refutes H.
    """
    attempts: list[Attempt] = []

    def check(name: str) -> FactStatus:
        expected = phases[name]
        observed = attempt(expected)
        attempts.append(observed)
        if expected.name != name or observed.phase != expected:
            return FactStatus.PENDING
        return observed.verdict

    if not force_modular:
        verdict = check("direct")
        if verdict is FactStatus.CONDITIONAL:
            return Decision("direct", "certified", tuple(attempts))
        if verdict is FactStatus.REJECTED:
            return Decision("direct", "refuted", tuple(attempts))

    blocked = "unrepresentable"
    if representable:
        for name in MODULAR_STEPS:
            verdict = check(name)
            if verdict is not FactStatus.CONDITIONAL:
                blocked = f"{name}_{'refuted' if verdict is FactStatus.REJECTED else 'pending'}"
                break
        else:
            return Decision("modular", "certified", tuple(attempts))

    if allow_fallback:
        verdict = check("fallback")
        if verdict is FactStatus.CONDITIONAL:
            return Decision("fallback", "certified", tuple(attempts))
        if verdict is FactStatus.REJECTED:
            return Decision("fallback", "refuted", tuple(attempts))
    return Decision(blocked, "pending", tuple(attempts))


def fingerprint(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pin_files(paths: tuple[Path, ...]) -> dict[str, dict[str, str]]:
    pins = {}
    for path in paths:
        resolved = path.resolve(strict=True)
        pins[str(path.absolute())] = {
            "resolved": str(resolved),
            "sha256": fingerprint(resolved.read_bytes()),
        }
    return pins


def verify_pins(pins: dict[str, dict[str, str]]) -> None:
    try:
        current = pin_files(tuple(Path(path) for path in pins))
    except OSError as exc:
        raise ValueError("Could not verify pinned proof support") from exc
    if current != pins:
        raise ValueError("Pinned proof support changed across modular-helper phases")


def bind_fixture(variant: str, source_hash: str) -> dict:
    shared = variant != "independent"
    return {
        "variant": variant,
        "source_sha256": source_hash,
        "helper": HELPER,
        "clock": "posedge clk",
        "reset": "none",
        "original_environment": [],
        "provider_b": {"cut": "b", "port_mapping": {"u": "u", "x": "x"}, "guarantee": "x == u"},
        "provider_c": {
            "cut": "c",
            "port_mapping": {"v": "u" if shared else "v", "y": "y"},
            "guarantee": "y != v" if variant == "false-provider" else "y == v",
        },
        "bridge": {"shared_input": shared},
    }


def phase_for(name: str, binding: dict, scope: str) -> Phase:
    connected = "mh_shared" if binding["bridge"]["shared_input"] else "mh_independent"
    targets = {
        "direct": (connected, f"<embedded>::{connected}.connected_h"),
        "provider_b": ("mh_b", "provider_b"),
        "provider_c": ("mh_c", "provider_c"),
        "alignment": (connected, f"<embedded>::{connected}.alignment"),
        "bridge": ("mh_bridge", "<embedded>::mh_bridge.bridge_h"),
        "fallback": (connected, f"<embedded>::{connected}.connected_h"),
        "original_conditional": (connected, f"<embedded>::{connected}.original_p"),
    }
    top, target = targets[name]
    environment = []
    if name == "bridge":
        environment = [binding["provider_b"]["guarantee"], binding["provider_c"]["guarantee"]]
        if binding["bridge"]["shared_input"]:
            environment.append("u == v")
    if name == "original_conditional":
        environment = [binding["helper"]]
    context = ProofContext(
        model=f"{binding['source_sha256']}:{top}",
        environment=json.dumps(environment),
        reset=binding["reset"],
        scope=f"{scope}:{binding['clock']}",
        target=target,
    )
    return Phase(name, context, top, BUDGETS.get(name, 5))


def prepare_launcher(directory: Path, phase: Phase, binding: dict) -> tuple[Path, str]:
    context_key = fingerprint(json.dumps(asdict(phase.context), sort_keys=True).encode())
    values = {
        "phase": phase.name,
        "top": phase.top,
        "target": phase.context.target,
        "budget": f"{phase.budget_seconds}s",
        "context_key": context_key,
        "provider_c_expression": binding["provider_c"]["guarantee"],
        "shared_input": int(binding["bridge"]["shared_input"]),
    }
    launcher = directory / f"{phase.name}.tcl"
    launcher.write_text(
        "".join(f"set {key} {tcl_string(value)}\n" for key, value in values.items())
        + "source [file join [file dirname [file normalize [info script]]] phase.tcl]\n",
        encoding="utf-8",
    )
    return launcher, context_key


def run_fixture(
    fixture: Path, evidence_dir: Path, variant: str, *,
    force_modular: bool, allow_fallback: bool, helper: str,
) -> dict:
    workspace = find_workspace(fixture / "phase.tcl")
    files = {name: (fixture / name).read_bytes() for name in FIXTURE_HASHES}
    if {name: fingerprint(data) for name, data in files.items()} != FIXTURE_HASHES:
        raise ValueError("Fixture source or driver differs from the reviewed composition template")
    design, driver = files["design.sv"], files["phase.tcl"]
    if variant not in ("shared", "independent", "false-provider"):
        raise ValueError("Unknown fixture variant")
    binding = bind_fixture(variant, fingerprint(design))
    proof_support_paths = (
        workspace / "cadencerc",
        Path(runner.__file__).resolve().parents[2] / "support" / "civ.tcl",
        Path(runner.__file__),
        Path(facts.__file__),
        Path(__file__),
    )
    proof_support = pin_files(proof_support_paths)
    binding["proof_support"] = proof_support
    binding["query_driver_sha256"] = fingerprint(driver)
    binding["requested_helper"] = helper
    mapping = json.dumps(binding, sort_keys=True, indent=2) + "\n"
    scope = fingerprint(mapping.encode())
    evidence_dir.mkdir(parents=True, exist_ok=False)
    (evidence_dir / "design.sv").write_bytes(design)
    (evidence_dir / "phase.tcl").write_bytes(driver)
    (evidence_dir / "binding.json").write_text(mapping, encoding="utf-8")

    tool_version: Optional[str] = None

    def run_step(phase: Phase) -> Attempt:
        nonlocal tool_version
        verify_pins(proof_support)
        name = phase.name
        launcher, context_key = prepare_launcher(evidence_dir, phase, binding)
        launcher_bytes = launcher.read_bytes()

        def unchanged() -> bool:
            return (
                (evidence_dir / "design.sv").read_bytes() == design
                and (evidence_dir / "phase.tcl").read_bytes() == driver
                and launcher.read_bytes() == launcher_bytes
                and (evidence_dir / "binding.json").read_text(encoding="utf-8") == mapping
            )

        if not unchanged():
            raise ValueError("Fixture source changed before phase " + name)
        result = run(
            launcher, f"m2-{variant}-{name}", timeout=60, jobs=1, workspace_root=workspace,
        )
        verify_pins(proof_support)
        native = ProofEvidence.from_run(result, phase.context)
        version = None
        if native.outcome == "completed":
            try:
                report = json.loads(
                    (Path(result["run_dir"]) / "modular-helper-report.json").read_bytes()
                )
                version = report.get("version") if isinstance(report, dict) else None
            except (OSError, ValueError):
                pass
            if not isinstance(version, str) or not version.strip():
                native = replace(
                    native, artifact_errors=(*native.artifact_errors, "Missing Jasper report version")
                )
                version = None
            elif tool_version is None:
                tool_version = version
            elif tool_version != version:
                raise ValueError("Jasper report version changed across modular-helper phases")
        marker = {
            "event": "modular_helper_phase", "phase": name,
            "context": context_key, "target": phase.context.target,
        }
        count = sum(event == marker for event in result.get("events", ()))
        if not unchanged() or count != 1:
            native = replace(native, sources_changed=True)
        return Attempt(phase, native, version)

    phases = {
        name: phase_for(name, binding, scope)
        for name in ("direct", *MODULAR_STEPS, "fallback", "original_conditional")
    }
    if helper == HELPER:
        decision = route_helper(
            phases, run_step, representable=True, force_modular=force_modular,
            allow_fallback=allow_fallback,
        )
    else:
        # This fixture has an embedded H. Never run it under a different H label.
        decision = Decision("unrepresentable", "pending", ())

    verify_pins(proof_support)
    original: Optional[Attempt] = None
    if decision.certified:
        original = run_step(phases["original_conditional"])
    original_status = (
        "proved_with_certified_h" if original and original.verdict is FactStatus.CONDITIONAL
        else "pending"
    )
    verify_pins(proof_support)
    establishing_phases = (
        MODULAR_STEPS if decision.route == "modular" else (decision.route,)
    )
    helper_dependencies = [
        {"phase": item.phase.name, "run_id": item.evidence.run_id}
        for item in decision.attempts
        if decision.certified and item.phase.name in establishing_phases
    ]
    record = {
        "schema_version": 1,
        "diagnostic_forced_modular": force_modular,
        "binding_sha256": scope,
        "jasper_report_version": tool_version,
        "route": decision.route,
        "helper_status": decision.helper_status,
        "helper_dependencies": helper_dependencies,
        "attempts": [asdict(item) for item in decision.attempts],
        "conditional_original": asdict(original) if original else None,
        "original_status": original_status,
    }
    (evidence_dir / "certificate.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-dir", type=Path, required=True)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--variant", choices=("shared", "independent", "false-provider"), default="shared")
    parser.add_argument("--helper", default=HELPER)
    parser.add_argument("--force-modular", action="store_true", help="Skip fast proof for capability testing")
    parser.add_argument("--allow-fallback", action="store_true")
    args = parser.parse_args()
    record = run_fixture(
        args.fixture_dir.resolve(), args.evidence_dir.resolve(), args.variant,
        force_modular=args.force_modular, allow_fallback=args.allow_fallback, helper=args.helper,
    )
    print(json.dumps(record))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
