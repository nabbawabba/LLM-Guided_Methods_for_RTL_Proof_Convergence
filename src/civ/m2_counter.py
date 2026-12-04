"""Request-bound M2 for the reviewed binary/Gray counter fixture."""

import argparse
from dataclasses import asdict, dataclass
import json
import re
from pathlib import Path

from . import facts, gate, generation, modular_helpers, runner
from .facts import FactStatus, ProofContext, ProofEvidence
from .generation import GenerationRequest, digest, interpret, json_bytes
from .modular_helpers import Attempt, Decision, MODULAR_STEPS, Phase, pin_files, route_helper


REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "examples" / "m2_counter"
PROMPT = REPO / "prompts" / "helper-generation.md"
SOURCE_PINS = {
    "design.sv": "35a5321eb4f98caec959ed510b103ff09ce94685d4c0a168941cc9867130ca26",
    "phase.tcl": "315bdf2e022ae28ccfd887786c7e9f79ac0b1138bc711b1a135e64f8a6187395",
}
P = "<embedded>::m2_connected.P"
H = "gray_count == (binary_count ^ (binary_count >> 1))"
B = "binary_count == shadow_count"
C = "gray_count == (shadow_count ^ (shadow_count >> 1))"
ALIGN = (
    "binary_count == b.count && gray_count == c.count && shadow_count == s.count && "
    "b.rst == rst && c.rst == rst && s.rst == rst && "
    "b.step == step && c.step == step && s.step == step"
)
MAX_TRACE = 65536
OFFLINE_RESPONSE = json_bytes({
    "candidates": [{
        "id": "h_gray_relation", "expression": H, "signals": ["gray_count", "binary_count"],
        "rationale": "Both counters start at zero and advance on the same enabled clock edge.",
    }]
})
# top, native target, asserted expression, derived assumptions, proof budget
PHASES = {
    "initial_p": ("m2_connected", P, "", (), 1),
    "sst_p": ("m2_connected", P, "", (), 5),
    "direct": ("m2_connected", "M2_HELPER", H, (), 2),
    "provider_b": ("m2_binary_check", "M2_PROVIDER_B", B, (), 5),
    "provider_c": ("m2_gray_check", "M2_PROVIDER_C", C, (), 15),
    "alignment": ("m2_connected", "M2_ALIGNMENT", ALIGN, (), 5),
    "bridge": ("m2_abstract_bridge", "M2_BRIDGE", H, (B, C), 5),
    "fallback": ("m2_connected", "M2_HELPER", H, (), 10),
    "original_conditional": ("m2_connected", P, "", (H,), 5),
}


H_TOKENS = ("gray_count", "==", "(", "binary_count", "^", "(", "binary_count", ">>", "1", ")", ")")
H_PATTERN = re.compile(r"[ \t]*".join(map(re.escape, H_TOKENS)))


def matches_template(expression):
    return H_PATTERN.fullmatch(expression.strip(" \t")) is not None


@dataclass(frozen=True)
class HelperCertificate:
    """Derived support for H, separate from any native property event."""

    route: str
    helper_context: ProofContext
    case_sha256: str
    request_sha256: str
    response_sha256: str
    selected_id: str
    dependencies: tuple[Attempt, ...]
    jasper_version: str


def certify(decision, phases, case_hash, request_hash, response_hash, candidate_id):
    if not decision.certified or decision.route not in {"modular", "direct", "fallback"}:
        return None
    required = MODULAR_STEPS if decision.route == "modular" else (decision.route,)
    dependencies = tuple(attempt for attempt in decision.attempts if attempt.phase.name in required)
    if tuple(attempt.phase for attempt in dependencies) != tuple(phases[name] for name in required):
        return None
    if any(attempt.verdict is not FactStatus.CONDITIONAL for attempt in dependencies):
        return None
    versions = {attempt.tool_version for attempt in dependencies}
    if len(versions) != 1 or not all(versions):
        return None
    return HelperCertificate(
        decision.route, phases["direct"].context, case_hash, request_hash, response_hash,
        candidate_id, dependencies, versions.pop(),
    )


def active_support_pins(workspace, job):
    support = (
        workspace / "cadencerc", REPO / "support" / "civ.tcl",
        Path(runner.__file__), Path(gate.__file__), Path(generation.__file__), Path(facts.__file__),
        Path(modular_helpers.__file__), Path(__file__),
        job / "design.sv", job / "phase.tcl", job / "prompt.md",
    )
    return pin_files(support)


class CounterCase:
    def __init__(self, job):
        self.job = job.resolve()
        self.workspace = runner.find_workspace(self.job / "design.sv")
        self.config_path = self.job / "context.json"
        self.config_bytes = self.config_path.read_bytes()
        self.config = json.loads(self.config_bytes)
        self.case_hash = digest(self.config_bytes)
        self.version = None
        self.phases = {
            name: Phase(name, self.context(name), data[0], data[4])
            for name, data in PHASES.items()
        }
        self.verify()

    @classmethod
    def create(cls, job, force_modular, allow_fallback):
        files = {name: (FIXTURE / name).read_bytes() for name in SOURCE_PINS}
        if {name: digest(data) for name, data in files.items()} != SOURCE_PINS:
            raise ValueError("Counter RTL or loader differs from the reviewed template")
        workspace = runner.find_workspace(FIXTURE / "phase.tcl")
        if runner.find_workspace(job / "design.sv") != workspace:
            raise ValueError("Place the job beneath the same shared Jasper workspace as the fixture")
        job.mkdir(parents=True, exist_ok=False)
        for name, data in files.items():
            (job / name).write_bytes(data)
        (job / "prompt.md").write_bytes(PROMPT.read_bytes())
        config = {
            "schema_version": 1, "job": str(job.resolve()), "workspace": str(workspace),
            "force_modular_diagnostic": force_modular, "allow_global_fallback": allow_fallback,
            "support_pins": active_support_pins(workspace, job), "rtl_sha256": SOURCE_PINS["design.sv"],
            "original_roster": [P], "direct_helper": H,
            "projection": {
                "clock_reset_step": "Direct same-net clk/rst/step aliases in connected and each projection",
                "initial": "Same positive synchronous reset to zero and Jasper reset expression",
                "step": "Unconstrained at both local provider inputs, covers all connected sequences",
                "counter_state": "Each local provider instantiates the identical connected provider module",
                "history": "Shadow clones have equal reset, modulo-2^24 increment, hold, and sampling",
                "passivity": "No shadow output feeds original provider transitions, bad, or P",
            },
        }
        (job / "context.json").write_bytes(json_bytes(config))
        return cls(job)

    def verify(self):
        if (
            self.config.get("job") != str(self.job)
            or self.config.get("workspace") != str(self.workspace)
            or self.config_path.read_bytes() != self.config_bytes
            or any(digest((self.job / name).read_bytes()) != expected for name, expected in SOURCE_PINS.items())
        ):
            raise ValueError("Counter proof context changed")
        if active_support_pins(self.workspace, self.job) != self.config["support_pins"]:
            raise ValueError("Active checkout or pinned counter proof support changed")

    def context(self, name):
        top, target, assertion, assumptions, _ = PHASES[name]
        environment = {
            "inputs": "free step, clock/reset as configured" if top != "m2_abstract_bridge" else "free vectors",
            "assumptions": assumptions,
        }
        return ProofContext(
            f"sha256:{SOURCE_PINS['design.sv']}:{top}", json.dumps(environment, sort_keys=True),
            "none" if name == "bridge" else "positive synchronous rst; Jasper reset -expression rst",
            f"{self.case_hash}:posedge clk:{digest(assertion.encode()) if assertion else P}", target,
        )

    def certificate_valid(self, certificate):
        if (
            not isinstance(certificate, HelperCertificate)
            or certificate.case_sha256 != self.case_hash
            or certificate.helper_context != self.phases["direct"].context
            or certificate.jasper_version != self.version
        ):
            return False
        request = (self.job / "request.json").read_bytes()
        response = (self.job / "response-accepted" / "generation" / "response.raw").read_bytes()
        candidate_batch = interpret(GenerationRequest(request, 1), response, "certificate-check", 0.0)
        if len(candidate_batch.candidates) != 1:
            return False
        candidate = candidate_batch.candidates[0]
        if candidate.id != certificate.selected_id or not matches_template(candidate.expression):
            return False
        closed = Decision(certificate.route, "certified", certificate.dependencies)
        return certify(
            closed, self.phases, self.case_hash, digest(request), digest(response),
            certificate.selected_id,
        ) == certificate

    def launch(self, phase, certificate=None):
        self.verify()
        if self.phases.get(phase.name) != phase:
            raise ValueError("Requested proof phase differs from the pinned fixture")
        _, _, assertion, assumptions, _ = PHASES[phase.name]
        if phase.name == "original_conditional" and not self.certificate_valid(certificate):
            raise ValueError("Conditional P requires an exact, closed H certificate")
        context_key = digest(json_bytes(asdict(phase.context)))
        values = {
            "phase": phase.name, "top": phase.top, "target": phase.context.target,
            "budget": f"{phase.budget_seconds}s", "context_key": context_key, "assertion": assertion,
        }
        commands = [f"set {key} {runner.tcl_string(value)}" for key, value in values.items()]
        commands.append("set assumptions [list " + " ".join(map(runner.tcl_string, assumptions)) + "]")
        commands.append("source [file join [file dirname [file normalize [info script]]] phase.tcl]")
        script = self.job / f"{phase.name}.tcl"
        script_bytes = ("\n".join(commands) + "\n").encode()
        with script.open("xb") as out:
            out.write(script_bytes)
        script_sha = digest(script_bytes)
        if digest(script.read_bytes()) != script_sha:
            raise ValueError("Generated proof script changed")
        result = runner.run(
            script, f"m2-counter-{phase.name}", timeout=65, jobs=1,
            workspace_root=self.workspace,
        )
        self.verify()
        errors = list(result.get("artifact_errors", ()))
        version = None
        marker = {
            "event": "m2_phase", "phase": phase.name, "context": context_key, "target": phase.context.target,
        }
        kind = "sst" if phase.name == "sst_p" else "initialized"
        events = result.get("events", ())
        properties = [event for event in events if event.get("event") == "property"
                      and event.get("property") == phase.context.target and event.get("query_kind") == kind]
        if result["outcome"] == "completed":
            try:
                path = Path(result["run_dir"])
                manifest = json.loads((path / "manifest.json").read_bytes())
                if (manifest["script"] != str(script.resolve())
                    or manifest["script_sha256"] != script_sha or digest(script.read_bytes()) != script_sha):
                    errors.append("Script identity mismatch")
                report = json.loads((path / "m2-counter-report.json").read_bytes())
                version = report["version"]
                if not isinstance(version, str) or not version:
                    raise ValueError("Missing Jasper version")
                if self.version is not None and version != self.version:
                    raise ValueError("Jasper version changed across phases")
                self.version = version
            except (OSError, ValueError, KeyError, TypeError) as exc:
                errors.append(str(exc))
            if (
                result.get("returncode") != 0 or result.get("error")
                or sum(event == marker for event in events) != 1
                or any(event.get("event") == "tool_error" for event in events)
                or len(properties) != 1 or properties[0].get("helper") != "0"
                or properties[0].get("target_bound") != "0"
            ):
                errors.append("Native query evidence did not match the requested phase")
            elif properties[0].get("status") == "cex" and not properties[0].get("trace_id"):
                errors.append("Native CEX has no trace identity")
        checked = dict(result, artifact_errors=errors, events=properties if len(properties) == 1 else [])
        evidence = ProofEvidence.from_run(checked, phase.context, query_kind=kind)
        attempt = Attempt(phase, evidence, version)
        (self.job / f"{phase.name}.json").write_bytes(json_bytes({
            "attempt": asdict(attempt), "run_dir": result["run_dir"], "script_sha256": script_sha,
            "context_sha256": context_key,
            "required_certificate_sha256": digest(json_bytes(asdict(certificate))) if certificate else None,
        }))
        return attempt, dict(result, artifact_errors=errors)

    def start(self):
        initial, _ = self.launch(self.phases["initial_p"])
        state = {
            "case_sha256": self.case_hash, "mode": "forced_modular_diagnostic"
            if self.config["force_modular_diagnostic"] else "normal",
            "initial_verdict": initial.verdict.value, "initial_run": initial.evidence.run_id,
        }
        if initial.verdict is FactStatus.REJECTED:
            state["status"] = "original_refuted"
        elif initial.verdict is FactStatus.CONDITIONAL and not self.config["force_modular_diagnostic"]:
            state["status"] = "original_proved"
        else:
            state["status"] = self.prepare_request(state)
        state["jasper_version"] = self.version
        (self.job / "start.json").write_bytes(json_bytes(state))
        return state

    def prepare_request(self, state):
        _, result = self.launch(self.phases["sst_p"])
        if (
            result.get("outcome") != "completed" or result.get("sources_changed")
            or result.get("artifact_errors") or result.get("retained_slot") is not None
        ):
            return "diagnostic_pending"
        traces = [event for event in result["events"] if event.get("event") == "m2_trace"]
        targets = [event for event in result["events"] if event.get("query_kind") == "sst"
                   and event.get("property") == P and event.get("sst") == "1"]
        if len(traces) != 1 or len(targets) != 1:
            return "diagnostic_pending"
        trace = traces[0]
        if (trace.get("tag") != "SST" or trace.get("target") != P
            or trace.get("waveform") != "m2-sst.vcd"
            or trace.get("trace_id") not in targets[0].get("trace_id", "").split()):
            return "diagnostic_pending"
        with (Path(result["run_dir"]) / trace["waveform"]).open("rb") as stream:
            wave = stream.read(MAX_TRACE + 1)
        if not wave or len(wave) > MAX_TRACE:
            return "diagnostic_pending"
        package = GenerationRequest.create(
            instructions=(
                (self.job / "prompt.md").read_text(encoding="utf-8")
                + "\nThis fixed template accepts one expression with optional spaces or tabs between complete tokens: "
                + H
                + ". Return it only if the design and trace support it. Otherwise return an empty batch.\n"
            ),
            context={
                "sources": {"design.sv": (self.job / "design.sv").read_text(encoding="utf-8")},
                "target": {"native": P, "expression": "!bad"},
                "environment": "step free, no added assumptions",
                "clock": "posedge clk", "reset": self.phases["initial_p"].context.reset,
                "trace": {**trace, "run_id": result["run_id"], "vcd": wave.decode("utf-8"),
                          "vcd_sha256": digest(wave)},
                "case_sha256": self.case_hash,
            },
            max_candidates=1,
        )
        self.verify()
        (self.job / "request.json").write_bytes(package.payload)
        state.update(request_path=str(self.job / "request.json"), request_sha256=digest(package.payload))
        return "awaiting_response"

    def resume(self, response, request_sha256, origin):
        self.verify()
        state = json.loads((self.job / "start.json").read_bytes())
        payload = (self.job / "request.json").read_bytes()
        if (state["status"] != "awaiting_response" or state["case_sha256"] != self.case_hash
            or state["request_sha256"] != request_sha256 or digest(payload) != request_sha256):
            raise ValueError("Response must bind to the exact saved counter request")
        self.version = state["jasper_version"]
        if not isinstance(self.version, str) or not self.version:
            raise ValueError("Missing Jasper version in saved request state")
        # Keep a one-shot landing point if an interrupted resume already started proof work.
        accepted = self.job / "response-accepted"
        accepted.mkdir()
        generated = interpret(GenerationRequest(payload, 1), response, origin, 0.0)
        generated.write_evidence(accepted / "generation")
        final = {
            **state, "status": "finished", "response_origin": origin,
            "original_status": "proved" if state["initial_verdict"] == FactStatus.CONDITIONAL.value else "pending",
        }
        if generated.outcome != "generated" or len(generated.candidates) != 1:
            final["route"] = "no_valid_candidate"
        elif not matches_template(generated.candidates[0].expression):
            final["route"] = "unrepresentable_helper"
        else:
            selected = generated.candidates[0]
            final["selected_expression"] = selected.expression
            final["applied_expression"] = H
            decision = route_helper(
                self.phases, lambda phase: self.launch(phase)[0], representable=True,
                force_modular=self.config["force_modular_diagnostic"],
                allow_fallback=self.config["allow_global_fallback"],
            )
            final["route"] = decision.route
            final["helper_status"] = decision.helper_status
            certificate = certify(
                decision, self.phases, self.case_hash, request_sha256, digest(response), selected.id,
            )
            if certificate:
                self.verify()
                cert_path = self.job / "helper-certificate.json"
                cert_path.write_bytes(json_bytes(asdict(certificate)))
                original, _ = self.launch(self.phases["original_conditional"], certificate)
                final["certificate"] = str(cert_path)
                final["original_conditional_run"] = original.evidence.run_id
                if original.verdict is FactStatus.CONDITIONAL:
                    final["original_status"] = "proved_with_certified_h"
        self.verify()
        (self.job / "summary.json").write_bytes(json_bytes(final))
        return final


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    start = actions.add_parser("start")
    start.add_argument("--force-modular", action="store_true")
    start.add_argument("--allow-fallback", action="store_true")
    start.add_argument("--request-only", action="store_true")
    resume = actions.add_parser("resume")
    resume.add_argument("--response", type=Path, required=True)
    resume.add_argument("--request-sha256", required=True)
    resume.add_argument("--response-origin", default="provided-response")
    for command in (start, resume):
        command.add_argument("--job", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "start":
        case = CounterCase.create(args.job.resolve(), args.force_modular, args.allow_fallback)
        result = case.start()
        if result["status"] == "awaiting_response" and not args.request_only:
            result = case.resume(OFFLINE_RESPONSE, result["request_sha256"], "offline-fixture")
    else:
        case = CounterCase(args.job)
        result = case.resume(args.response.read_bytes(), args.request_sha256, args.response_origin)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
