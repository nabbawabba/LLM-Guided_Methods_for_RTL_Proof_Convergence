import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from civ.contract_flow import Scope
from civ.generation import FixtureProvider, GenerationRequest
from examples.m1_native.run_m1 import LocalHelpers, PROFILES, offline_response


class M1GenerationAdmissionTests(unittest.TestCase):
    def exercise(self, root, expression):
        package = GenerationRequest.create(instructions="fixture", context={
            "sources": {}, "target": {}, "environment": {}, "clock": "clk",
            "reset": "rst", "trace": {},
        }, max_candidates=1)
        backend = SimpleNamespace(
            profile=PROFILES["default"],
            induction_request=lambda request: (package, root),
            helper_names=lambda top: {"q_high"},
        )
        generator = FixtureProvider(offline_response("h_test", expression, "fixture", "q_high"))
        candidate = LocalHelpers(backend, generator)(SimpleNamespace(
            query=SimpleNamespace(scope=Scope.PROVIDER)))
        return candidate, json.loads((root / "admission.json").read_bytes())

    def test_generated_candidate_remains_unproved_and_keeps_raw_evidence(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            candidate, record = self.exercise(root, "!q_high")
            self.assertEqual(candidate.expression, "!q_high")
            self.assertEqual(record["outcome"], "candidate_only")
            self.assertTrue((root / "generation" / "response.raw").is_file())

    def test_broader_generation_syntax_is_rejected_with_adapter_reason(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            candidate, record = self.exercise(root, "q_high == 1'b0")
            self.assertIsNone(candidate)
            self.assertEqual(record["outcome"], "invalid_adapter_expression")
            self.assertIn("one-cycle", record["error"])
            self.assertTrue((root / "generation" / "response.raw").is_file())
