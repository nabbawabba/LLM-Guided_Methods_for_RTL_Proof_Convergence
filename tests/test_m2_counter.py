from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from civ.facts import ProofContext, ProofEvidence
from civ.generation import digest, json_bytes
from civ import m2_counter
from civ.m2_counter import (
    B, C, H, MODULAR_STEPS, PHASES, SOURCE_PINS, CounterCase, certify, matches_template,
)
from civ.modular_helpers import Attempt, Decision, Phase


def proof(name):
    top, target, _, assumptions, budget = PHASES[name]
    context = ProofContext(top, str(assumptions), "reset", "projection", target)
    evidence = ProofEvidence(
        context=context, dependencies=(), run_id=name, outcome="completed",
        query_kind="initialized", native_target=target, status="proven",
        validity="proven", sst="0", raw_reason="proven", target_bound=0,
        sources_changed=False, artifact_errors=(), retained_slot=None,
    )
    return Attempt(Phase(name, context, top, budget), evidence, "2024.12p002")


class GrayCounterTests(unittest.TestCase):
    def test_fixed_wiring_and_proof_phases_are_pinned(self):
        fixture = Path(__file__).resolve().parent.parent / "examples" / "m2_counter"
        self.assertEqual({name: digest((fixture / name).read_bytes()) for name in SOURCE_PINS},
                         SOURCE_PINS)
        self.assertEqual(PHASES["direct"][4], 2)
        self.assertEqual(PHASES["provider_b"][3], ())
        self.assertEqual(PHASES["provider_c"][3], ())
        self.assertEqual(PHASES["bridge"][3], (B, C))
        self.assertEqual(PHASES["original_conditional"][3], (H,))

    def test_modular_certificate_requires_exact_complete_current_obligations(self):
        attempts = tuple(proof(name) for name in MODULAR_STEPS)
        phases = {attempt.phase.name: attempt.phase for attempt in (*attempts, proof("direct"))}
        decision = Decision("modular", "certified", attempts)
        certificate = certify(decision, phases, "case", "req", "res", "h_gray")
        self.assertIsNotNone(certificate)
        self.assertEqual(certificate.helper_context, phases["direct"].context)
        self.assertEqual(certificate.dependencies, attempts)
        provider = attempts[1]
        for invalid in (
            attempts[:-1],
            (attempts[0], replace(provider, tool_version="different"), *attempts[2:]),
            (attempts[0], replace(provider, evidence=replace(provider.evidence, sst="1")), *attempts[2:]),
            (attempts[0], replace(provider, phase=replace(provider.phase, top="other")), *attempts[2:]),
        ):
            with self.subTest(invalid=invalid):
                self.assertIsNone(certify(
                    replace(decision, attempts=invalid), phases, "case", "req", "res", "h_gray",
                ))

    def test_expired_response_cannot_launch_proof_work(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            case = CounterCase.__new__(CounterCase)
            case.verify = lambda: None
            case.job = root
            case.case_hash = "current"
            request = b'{"request":"exact"}'
            (root / "request.json").write_bytes(request)
            (root / "start.json").write_bytes(json_bytes({
                "status": "awaiting_response", "case_sha256": "current", "request_sha256": digest(request),
            }))
            with self.assertRaisesRegex(ValueError, "exact saved counter request"):
                case.resume(b'{"candidates":[]}', "stale", "test")
            self.assertFalse((root / "response-accepted").exists())

    def test_conditional_original_requires_derived_certificate(self):
        case = CounterCase.__new__(CounterCase)
        case.verify = lambda: None
        phase = proof("original_conditional").phase
        case.phases = {phase.name: phase}
        with self.assertRaisesRegex(ValueError, "exact, closed H certificate"):
            case.launch(phase)

    def test_fixed_template_does_not_replace_other_candidate_expressions(self):
        self.assertTrue(matches_template("gray_count==(binary_count^(binary_count>>1))"))
        self.assertFalse(matches_template("binary_count == gray_count"))
        self.assertFalse(matches_template("gray_count == (binary_count ^ (binary_count >> 2))"))

    def test_formatting_may_only_change_space_between_whole_tokens(self):
        self.assertTrue(matches_template("  gray_count ==  ( binary_count ^ (binary_count >> 1 ) )\t"))
        for altered in (
            "gra y_count == (binary_count ^ (binary_count >> 1))",
            "gray_count = = (binary_count ^ (binary_count >> 1))",
            "gray_count == (binary_count ^ (binary_count > > 1))",
            "gray_count == (binar y_count ^ (binary_count >> 1))",
            "gray_count == (binary_count ^ (binary_count >> 0 1))",
        ):
            with self.subTest(altered=altered):
                self.assertFalse(matches_template(altered))

    def test_active_checkout_must_match_saved_paths_even_with_identical_bytes(self):
        with TemporaryDirectory() as directory:
            workspace = Path(directory)
            job = workspace / "job"
            job.mkdir()
            (workspace / "cadencerc").touch()
            for name in SOURCE_PINS:
                (job / name).write_bytes((m2_counter.FIXTURE / name).read_bytes())
            (job / "prompt.md").write_text("prompt")
            case = CounterCase.__new__(CounterCase)
            case.workspace, case.job = workspace, job
            case.config = {
                "workspace": str(workspace), "job": str(job),
                "support_pins": m2_counter.active_support_pins(workspace, job),
            }
            case.config_bytes = json_bytes(case.config)
            case.config_path = job / "context.json"
            case.config_path.write_bytes(case.config_bytes)
            case.verify()

            actual_runner = Path(m2_counter.runner.__file__)
            alternate_runner = workspace / "alternate_checkout" / "runner.py"
            alternate_runner.parent.mkdir()
            alternate_runner.write_bytes(actual_runner.read_bytes())
            with patch.object(m2_counter.runner, "__file__", str(alternate_runner)):
                with self.assertRaisesRegex(ValueError, "Active checkout"):
                    case.verify()
            self.assertTrue(actual_runner.is_file())
