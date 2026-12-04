import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from civ.cti import CandidateStatus, classify_candidate, property_result


class CandidateStatusTest(unittest.TestCase):
    def test_initialized_independent_result(self):
        results = {
            "proven": CandidateStatus.VALIDATED,
            "cex": CandidateStatus.REFUTED,
            "undetermined": CandidateStatus.PENDING,
            "bounded_proven_auto": CandidateStatus.PENDING,
            "marked_proven": CandidateStatus.PENDING,
            "ar_cex": CandidateStatus.PENDING,
            "error": CandidateStatus.ERROR,
        }
        for status, expected in results.items():
            with self.subTest(status=status):
                self.assertEqual(
                    classify_candidate(
                        status, query_kind="initialized_proof", independent=True
                    ),
                    expected,
                )

    def test_non_initialized_or_dependent_proof_remains_pending(self):
        for kind, independent in [("sst", True), ("initialized_proof", False)]:
            with self.subTest(kind=kind, independent=independent):
                self.assertEqual(
                    classify_candidate("proven", query_kind=kind, independent=independent),
                    CandidateStatus.PENDING,
                )


class PropertyResultTest(unittest.TestCase):
    def test_task_qualified_lookup(self):
        row = {"name": "H", "status": "proven", "type": "assert"}
        with TemporaryDirectory() as directory:
            report = Path(directory) / "fpv.json"
            report.write_text(
                json.dumps({"fpv": {"task": {"child": {"results": [row]}}}}),
                encoding="utf-8",
            )
            self.assertEqual(property_result(report, "H", "child"), row)
            with self.assertRaises(ValueError):
                property_result(report, "P", "child")
