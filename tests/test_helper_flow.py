import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from civ.helper_flow import Flow, lock_job, support_fingerprints, verdict


FIXTURE = Path(__file__).resolve().parents[1] / "examples/cti/flow"
TARGET = "helper_flow_fixture.P"


def event(target, kind, status, **updates):
    return {
        "event": "property", "property": target, "query_kind": kind,
        "status": status, "validity_status": status, "raw_reason": status,
        "target_bound": "0", "sst": "0", "helper": "0",
        "trace_id": "", "trace_length": "0", **updates,
    }


class HelperFlowTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "cadencerc").touch()
        self.flow = Flow(self.root / "job", self.root)
        self.case = FIXTURE / "case.json"
        self.response = FIXTURE / "response.json"
        self.count = 0

    def result(self, *events):
        self.count += 1
        directory = self.root / f"run-{self.count}"
        directory.mkdir()
        return {"run_dir": str(directory), "run_id": directory.name, "events": list(events),
                "outcome": "completed", "returncode": 0}

    def unknown(self):
        return self.result(event(TARGET, "initialized", "undetermined", raw_reason="time_limit"))

    def sst(self):
        result = self.result(
            event(TARGET, "sst", "undetermined", sst="1", trace_id="1", trace_length="2"),
            {"event": "trace", "tag": "SST", "waveform": "cti.vcd", "trace_id": "1"},
        )
        (Path(result["run_dir"]) / "cti.vcd").write_text("$enddefinitions $end")
        return result

    def test_normal_proven_and_refuted_bypass_sst(self):
        for event_state, expected in (("proven", "proven"), ("cex", "refuted")):
            flow = Flow(self.root / expected, self.root)
            result = self.result(event(TARGET, "initialized", event_state, trace_id="1", trace_length="3"))
            with patch("civ.helper_flow.runner.run", return_value=result) as run:
                state = flow.start(self.case)
            run.assert_called_once()
            self.assertEqual(state["verdict"], expected)
            self.assertIsNone(flow.public_status()["request_path"])

    def test_selects_only_independently_proven_helper(self):
        good = "h_small_q"
        false = "h_q_zero"
        results = [
            self.unknown(), self.sst(),
            self.result(event(good, "independent", "proven")),
            self.result(event(false, "independent", "cex", trace_id="1", trace_length="2")),
            self.result(
                event(good, "independent_recheck", "proven"),
                {"event": "selected_helper", "property": good},
                event(TARGET, "initialized_with_helpers", "proven"),
            ),
        ]
        with patch("civ.helper_flow.runner.run", side_effect=results) as run:
            state = self.flow.start(self.case)
            state = self.flow.resume(self.response, state["request_sha256"])
        self.assertEqual(state["verdict"], "proven")
        self.assertEqual(state["attempts"][0]["selected"], [good])
        self.assertEqual([row["verdict"] for row in state["attempts"][0]["helpers"]],
                         ["proven", "refuted"])
        self.assertNotIn(false, run.call_args.kwargs["script"].read_text())

    def test_two_rounds_with_no_helpers(self):
        empty = self.root / "empty.json"
        empty.write_text(json.dumps({"candidates": []}))
        with patch("civ.helper_flow.runner.run", side_effect=[self.unknown(), self.sst(), self.sst()]) as run:
            first = self.flow.start(self.case)
            second = self.flow.resume(empty, first["request_sha256"])
            self.assertEqual(second["round"], 2)
            state = self.flow.resume(empty, second["request_sha256"])
        self.assertEqual(state["verdict"], "inconclusive")
        self.assertEqual(run.call_count, 3)

    def test_resume_pins_hash_source_and_support(self):
        with patch("civ.helper_flow.runner.run", side_effect=[self.unknown(), self.sst()]):
            state = self.flow.start(self.case)
        request_hash = state["request_sha256"]
        with patch("civ.helper_flow.runner.run") as run:
            with self.assertRaisesRegex(ValueError, "exact current"):
                self.flow.resume(self.response, "wrong")
            with lock_job(self.flow.job), self.assertRaises(BlockingIOError):
                self.flow.resume(self.response, request_hash)
            original = support_fingerprints(self.root)
            substituted = {f"/other-checkout/{Path(path).name}": digest for path, digest in original.items()}
            with patch("civ.helper_flow.support_fingerprints", return_value=substituted):
                with self.assertRaisesRegex(ValueError, "active checkout differs"):
                    self.flow.resume(self.response, request_hash)
            setup = self.root / "cadencerc"
            setup.write_text("changed")
            with self.assertRaisesRegex(ValueError, "support file changed"):
                self.flow.resume(self.response, request_hash)
            setup.write_text("")
            (self.flow.job / "rtl.sv").write_text("changed")
            with self.assertRaisesRegex(ValueError, "context or source changed"):
                self.flow.resume(self.response, request_hash)
        run.assert_not_called()

    def test_interrupted_resume_is_not_replayed(self):
        with patch("civ.helper_flow.runner.run", side_effect=[self.unknown(), self.sst(), KeyboardInterrupt]):
            state = self.flow.start(self.case)
            with self.assertRaises(KeyboardInterrupt):
                self.flow.resume(self.response, state["request_sha256"])
        self.assertEqual(self.flow.public_status()["status"], "processing_response")
        with self.assertRaisesRegex(ValueError, "not waiting"):
            self.flow.resume(self.response, state["request_sha256"])

    def test_candidate_evidence_is_rejected_on_wrong_reason_or_bounds(self):
        for fields in ({"raw_reason": "cex"}, {"target_bound": "7"}, {"sst": "1"}):
            result = self.result(event("h_one", "independent", "proven", **fields))
            self.assertEqual(verdict(result, "h_one", "independent"), "inconclusive")
        result = self.result(event("h_one", "independent", "proven"))
        result["retained_slot"] = "reserved"
        self.assertEqual(verdict(result, "h_one", "independent"), "error")

    def test_round_two_reuses_only_freshly_checked_proven_helpers(self):
        good = "h_small_q"
        selected = {"event": "selected_helper", "property": good}
        rechecked = event(good, "independent_recheck", "proven")
        later_sst = self.sst()
        later_sst["events"][:0] = [rechecked, selected]
        results = [
            self.unknown(), self.sst(),
            self.result(event(good, "independent", "proven")),
            self.result(event("h_q_zero", "independent", "cex", trace_id="1", trace_length="2")),
            self.result(rechecked, selected, event(
                TARGET, "initialized_with_helpers", "undetermined", raw_reason="time_limit"
            )),
            later_sst,
            self.result(rechecked, selected, event(TARGET, "initialized_with_helpers", "proven")),
        ]
        empty = self.root / "empty.json"
        empty.write_text(json.dumps({"candidates": []}))
        with patch("civ.helper_flow.runner.run", side_effect=results) as run:
            first = self.flow.start(self.case)
            second = self.flow.resume(self.response, first["request_sha256"])
            request = json.loads(Path(second["request"]).read_text())["context"]
            self.assertEqual(request["sst_helpers"], [good])
            self.assertEqual(request["prior_helper_checks"][0]["expression"], "q[2:1] == 2'b00")
            state = self.flow.resume(empty, second["request_sha256"])
            sst_script = run.call_args_list[-2].kwargs["script"].read_text()
            final_script = run.call_args.kwargs["script"].read_text()
        self.assertEqual(state["verdict"], "proven")
        self.assertIn("lappend candidates [list h_small_q", sst_script)
        self.assertIn("assert -set_helper $name", sst_script)
        self.assertIn("prove -property $target -force -sst", sst_script)
        self.assertIn("lappend candidates [list h_small_q", final_script)
        self.assertNotIn("h_q_zero", final_script)
