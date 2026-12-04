import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from civ.facts import FactStatus, ProofContext
from examples.contracts.run_flow import JasperBackend


TARGET = ProofContext("model", "E", "reset", "scope", "target")
PROPERTY = {
    "event": "property", "property": "target", "query_kind": "initialized_provider",
    "target_bound": "0", "helper": "0", "sst": "0",
    "status": "proven", "validity_status": "proven", "raw_reason": "proven",
}


class NativeEvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.script = self.root / "run.tcl"
        self.script.write_bytes(b"immutable query")
        self.sha = hashlib.sha256(self.script.read_bytes()).hexdigest()
        self.backend = JasperBackend.__new__(JasperBackend)
        self.backend.jasper_version = None
        self.backend.version_mismatch = False
        self.result = {
            "outcome": "completed", "run_id": "run", "run_dir": str(self.root),
            "returncode": 0, "events": [PROPERTY.copy()],
        }
        self.manifest = {"script": str(self.script), "script_sha256": self.sha}
        self.write("manifest.json", self.manifest)
        self.write("contract-flow-report.json", {"version": "2024.12p002 64 bits"})

    def write(self, name, payload):
        (self.root / name).write_text(json.dumps(payload), encoding="utf-8")

    def attest(self, **fields):
        result, record = self.backend.attest_run({**self.result, **fields}, self.script, self.sha)
        evidence = self.backend.native_evidence(result, TARGET, "initialized_provider")
        return evidence, record

    def test_completed_run_binds_exact_script_and_version(self):
        evidence, record = self.attest()
        self.assertIs(evidence.verdict(), FactStatus.CONDITIONAL)
        self.assertEqual(record["runner_script_sha256"], self.sha)
        self.assertEqual(record["jasper_report_version"], self.backend.jasper_version)

    def test_rejects_wrong_manifest_and_post_launch_script_bytes(self):
        self.write("manifest.json", {**self.manifest, "script_sha256": "other"})
        self.assertIs(self.attest()[0].verdict(), FactStatus.PENDING)
        self.write("manifest.json", self.manifest)
        self.script.write_bytes(b"different actual query")
        self.assertIs(self.attest()[0].verdict(), FactStatus.PENDING)

    def test_cross_phase_version_is_pinned(self):
        self.assertIs(self.attest()[0].verdict(), FactStatus.CONDITIONAL)
        self.write("contract-flow-report.json", {"version": "another-version"})
        self.assertIs(self.attest()[0].verdict(), FactStatus.PENDING)
        self.assertTrue(self.backend.version_mismatch)

    def test_rejects_nonzero_or_missing_exit_status_and_tool_errors(self):
        self.assertIs(self.attest(returncode=1)[0].verdict(), FactStatus.PENDING)
        self.assertIs(self.attest(returncode=None)[0].verdict(), FactStatus.PENDING)
        self.assertIs(
            self.attest(events=[PROPERTY, {"event": "tool_error"}])[0].verdict(), FactStatus.PENDING,
        )

    def test_missing_or_nonzero_bound_and_helper_flag_cannot_close(self):
        for field in ("target_bound", "helper"):
            with self.subTest(field=field):
                event = PROPERTY.copy()
                event.pop(field)
                self.assertIs(self.attest(events=[event])[0].verdict(), FactStatus.PENDING)
                event[field] = "1"
                self.assertIs(self.attest(events=[event])[0].verdict(), FactStatus.PENDING)

    def test_missing_or_malformed_report_cannot_close(self):
        (self.root / "contract-flow-report.json").unlink()
        self.assertIs(self.attest()[0].verdict(), FactStatus.PENDING)
        self.write("contract-flow-report.json", {"version": ""})
        self.assertIs(self.attest()[0].verdict(), FactStatus.PENDING)
