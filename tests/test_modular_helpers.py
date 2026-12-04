from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from civ.facts import ProofContext, ProofEvidence
from civ.modular_helpers import (
    Attempt, HELPER, MODULAR_STEPS, Phase, pin_files, route_helper, run_fixture, verify_pins,
)


def evidence(name, verdict):
    context = ProofContext("model", "E", "reset", "mapping", name)
    return Attempt(
        Phase(name, context, "top", 2),
        ProofEvidence(
            context=context,
            dependencies=(),
            run_id="run-" + name,
            outcome="completed",
            query_kind="initialized",
            native_target=name,
            status=verdict,
            validity=verdict,
            sst="0",
            raw_reason=verdict,
            target_bound=0,
            sources_changed=False,
            artifact_errors=(),
            retained_slot=None,
        ),
    )


class RoutingTests(unittest.TestCase):
    def route(self, verdicts, **options):
        attempts = {name: evidence(name, verdict) for name, verdict in verdicts.items()}
        phases = {name: attempt.phase for name, attempt in attempts.items()}
        return route_helper(phases, lambda phase: attempts[phase.name], **options)

    def test_direct_proof_and_refutation_bypass_modular(self):
        for native, expected in (("proven", "certified"), ("cex", "refuted")):
            decision = self.route({"direct": native}, representable=True)
            self.assertEqual((decision.route, decision.helper_status), ("direct", expected))

    def test_modular_requires_every_provider_alignment_and_bridge(self):
        verdicts = {name: "proven" for name in MODULAR_STEPS}
        decision = self.route(
            {"direct": "undetermined", **verdicts}, representable=True
        )
        self.assertTrue(decision.certified)
        self.assertEqual(decision.route, "modular")
        self.assertEqual([item.phase.name for item in decision.attempts], ["direct", *MODULAR_STEPS])
        for name in MODULAR_STEPS:
            with self.subTest(name=name):
                decision = self.route(
                    {**verdicts, name: "cex"}, representable=True, force_modular=True,
                )
                self.assertFalse(decision.certified)
                self.assertEqual(decision.route, f"{name}_refuted")
                self.assertEqual(decision.helper_status, "pending")

    def test_pending_provider_and_opt_in_capped_fallback(self):
        outcomes = {"direct": "undetermined", "provider_b": "undetermined", "fallback": "proven"}
        decision = self.route(outcomes, representable=True)
        self.assertEqual(decision.route, "provider_b_pending")
        self.assertFalse(decision.certified)
        decision = self.route(outcomes, representable=True, allow_fallback=True)
        self.assertEqual(decision.route, "fallback")
        self.assertTrue(decision.certified)

    def test_unrepresentable_h_can_fallback_but_cannot_split(self):
        decision = self.route({"direct": "undetermined"}, representable=False)
        self.assertEqual((decision.route, decision.helper_status), ("unrepresentable", "pending"))
        decision = self.route(
            {"direct": "undetermined", "fallback": "cex"},
            representable=False, allow_fallback=True,
        )
        self.assertEqual((decision.route, decision.helper_status), ("fallback", "refuted"))

    def test_context_mismatch_and_compromised_run_cannot_certify(self):
        for key, value in (
            ("context", ProofContext("other", "E", "reset", "mapping", "direct")),
            ("sources_changed", True),
            ("target_bound", 4),
            ("outcome", "watchdog_timeout"),
        ):
            with self.subTest(key=key):
                native = evidence("direct", "proven")
                bad = replace(native, evidence=replace(native.evidence, **{key: value}))
                decision = route_helper({"direct": native.phase}, lambda _: bad, representable=False)
                self.assertFalse(decision.certified)

    def test_changed_template_is_rejected_before_any_proof(self):
        fixture = Path(__file__).resolve().parent.parent / "examples" / "modular_helpers"
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "cadencerc").touch()
            (root / "phase.tcl").write_bytes((fixture / "phase.tcl").read_bytes())
            (root / "design.sv").write_bytes((fixture / "design.sv").read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "reviewed composition template"):
                run_fixture(
                    root, root / "output", "shared", force_modular=True,
                    allow_fallback=False, helper=HELPER,
                )
            self.assertFalse((root / "output").exists())

    def test_altered_phase_cannot_supply_evidence_for_requested_helper(self):
        approved = evidence("direct", "proven")
        other_context = replace(approved.phase.context, model="other-model")
        substituted = replace(
            approved,
            phase=replace(approved.phase, context=other_context),
            evidence=replace(approved.evidence, context=other_context),
        )
        decision = route_helper(
            {"direct": approved.phase}, lambda _: substituted, representable=False,
        )
        self.assertFalse(decision.certified)

    def test_proof_support_detects_content_and_resolved_path_changes(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = root / "original"
            replacement = root / "replacement"
            original.write_text("same")
            replacement.write_text("same")
            link = root / "setup"
            link.symlink_to(original)
            pins = pin_files((link,))
            verify_pins(pins)
            link.unlink()
            link.symlink_to(replacement)
            with self.assertRaisesRegex(ValueError, "changed across"):
                verify_pins(pins)
            link.unlink()
            link.symlink_to(original)
            original.write_text("reconfigured")
            with self.assertRaisesRegex(ValueError, "changed across"):
                verify_pins(pins)
