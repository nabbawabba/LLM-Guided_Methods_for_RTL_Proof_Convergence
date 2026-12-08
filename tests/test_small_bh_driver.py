"""Offline end-to-end check of benchmarks/small/flows/run_bh.py: fake Jasper, fake OpenRouter."""

import argparse
import http.server
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
DRIVER = REPO / "benchmarks/small/flows/run_bh.py"


def load_driver():
    spec = importlib.util.spec_from_file_location("run_bh", DRIVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def event(target, kind, status, **updates):
    return {"event": "property", "property": target, "query_kind": kind, "status": status,
            "validity_status": status, "raw_reason": status, "target_bound": "0", "sst": "0",
            "helper": "0", "trace_id": "", "trace_length": "0", **updates}


class Fake(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        content = json.dumps({"candidates": [{"id": "h_inv", "expression": "occ <= 64",
                                              "rationale": "r", "signals": ["occ"]}]})
        data = json.dumps({"id": "g", "model": "moonshotai/kimi-k2.5", "provider": "Amazon Bedrock",
                           "choices": [{"finish_reason": "stop", "message": {"content": content}}],
                           "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.5}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@unittest.skipUnless(DRIVER.is_file(), "small benchmarks not present")
class SmallBhDriverTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "cadencerc").touch()
        self.driver = load_driver()
        self.count = 0

    def result(self, *events, vcd=False):
        self.count += 1
        directory = self.root / f"run-{self.count}"
        directory.mkdir()
        if vcd:
            (directory / "cti.vcd").write_text("$scope module sf_top $end $var wire 1 ! occ $end "
                                                "$upscope $end $enddefinitions $end")
        return {"run_dir": str(directory), "run_id": directory.name, "events": list(events),
                "outcome": "completed", "returncode": 0}

    def jasper(self, target, helper):
        return [
            self.result(event(target, "initialized", "undetermined", raw_reason="time_limit")),
            self.result(event(target, "sst", "undetermined", sst="1", trace_id="1", trace_length="2"),
                        {"event": "trace", "tag": "SST", "waveform": "cti.vcd", "trace_id": "1"}, vcd=True),
            self.result(event(helper, "independent", "proven")),
            self.result(event(helper, "independent_recheck", "proven"),
                        {"event": "selected_helper", "property": helper},
                        event(target, "initialized_with_helpers", "proven")),
        ]

    def args(self, model, out, **extra):
        values = dict(model=model, out=str(out), effort="high", model_timeout=60,
                      workspace_root=str(self.root), claude="claude", provider_order="Amazon Bedrock",
                      response_format="strict", session_dir=out / "sessions",
                      helper_mode="independent", replay_from=None, strict_replay=False)
        values.update(extra)
        return argparse.Namespace(**values)

    def test_replay_with_assume_proven_reuses_stored_answer(self):
        first = self.root / "out-first"
        first.mkdir()
        with patch("civ.helper_flow.runner.run", side_effect=self.jasper("sf_top.P_data", "h_oracle")):
            self.driver.run_job("sync_fifo_data_AW4", 1, self.args("fixture", first))
        again = self.root / "out-replay"
        again.mkdir()
        with patch("civ.helper_flow.runner.run", side_effect=self.jasper("sf_top.P_data", "h_oracle")):
            record = self.driver.run_job("sync_fifo_data_AW4", 1, self.args(
                "fixture", again, helper_mode="assume_proven", replay_from=str(first)))
        self.assertIsNone(record["error"], record)
        self.assertEqual(record["turns"][0]["outcome"], "replayed")
        self.assertEqual(record["verdict"], "proven")
        case = json.loads((again / "sync_fifo_data_AW4/draw-1/case/case.json").read_text())
        self.assertEqual(case["helper_mode"], "assume_proven")

    def test_replay_stops_when_request_differs(self):
        first = self.root / "out-first"
        first.mkdir()
        with patch("civ.helper_flow.runner.run", side_effect=self.jasper("sf_top.P_data", "h_oracle")):
            self.driver.run_job("sync_fifo_data_AW4", 1, self.args("fixture", first))
        path = first / "sync_fifo_data_AW4/draw-1/job/request-1.json"
        stored = json.loads(path.read_text())
        stored["context"]["target"] = "sf_top.other"
        path.write_text(json.dumps(stored))
        again = self.root / "out-replay"
        again.mkdir()
        with patch("civ.helper_flow.runner.run", side_effect=self.jasper("sf_top.P_data", "h_oracle")):
            record = self.driver.run_job("sync_fifo_data_AW4", 1, self.args("fixture", again, replay_from=str(first)))
        self.assertEqual(record["turns"][0]["outcome"], "replay_diverged")
        self.assertIsNone(record["verdict"])

    def test_trace_change_is_replayed_and_marked(self):
        first = self.root / "out-first"
        first.mkdir()
        with patch("civ.helper_flow.runner.run", side_effect=self.jasper("sf_top.P_data", "h_oracle")):
            self.driver.run_job("sync_fifo_data_AW4", 1, self.args("fixture", first))
        path = first / "sync_fifo_data_AW4/draw-1/job/request-1.json"
        stored = json.loads(path.read_text())
        stored["context"]["trace"]["vcd"] += " #99"
        path.write_text(json.dumps(stored))
        loose, strict = self.root / "loose", self.root / "strict"
        loose.mkdir()
        strict.mkdir()
        with patch("civ.helper_flow.runner.run", side_effect=self.jasper("sf_top.P_data", "h_oracle")):
            record = self.driver.run_job("sync_fifo_data_AW4", 1, self.args("fixture", loose, replay_from=str(first)))
        self.assertEqual(record["turns"][0]["outcome"], "replayed")
        self.assertEqual(record["turns"][0]["trace_changed"], "/context/trace/vcd")
        with patch("civ.helper_flow.runner.run", side_effect=self.jasper("sf_top.P_data", "h_oracle")):
            record = self.driver.run_job("sync_fifo_data_AW4", 1, self.args(
                "fixture", strict, replay_from=str(first), strict_replay=True))
        self.assertEqual(record["turns"][0]["outcome"], "replay_diverged")

    def test_joint_mode_admits_conjunction_of_undetermined_helpers(self):
        def jasper(target):
            return [
                self.result(event(target, "initialized", "undetermined", raw_reason="time_limit")),
                self.result(event(target, "sst", "undetermined", sst="1", trace_id="1", trace_length="2"),
                            {"event": "trace", "tag": "SST", "waveform": "cti.vcd", "trace_id": "1"}, vcd=True),
                self.result(event("h_oracle", "independent", "undetermined", raw_reason="time_limit")),
                self.result(event("h_joint_1", "independent", "proven")),
                self.result(event("h_joint_1", "independent_recheck", "proven"),
                            {"event": "selected_helper", "property": "h_joint_1"},
                            event(target, "initialized_with_helpers", "proven")),
            ]
        out = self.root / "out-joint"
        out.mkdir()
        fixture = json.loads((REPO / "benchmarks/small/flows/fixtures/sync_fifo_data_AW4.json").read_text())
        second = dict(fixture["candidates"][0], id="h_second", expression="occ <= 16", signals=["occ"])
        fixture["candidates"].append(second)
        path = REPO / "benchmarks/small/flows/fixtures/sync_fifo_data_AW4.json"
        original = path.read_text()
        try:
            path.write_text(json.dumps(fixture))
            runs = jasper("sf_top.P_data")
            runs.insert(3, self.result(event("h_second", "independent", "undetermined", raw_reason="time_limit")))
            with patch("civ.helper_flow.runner.run", side_effect=runs):
                record = self.driver.run_job("sync_fifo_data_AW4", 1, self.args("fixture", out, helper_mode="joint"))
        finally:
            path.write_text(original)
        self.assertIsNone(record["error"], record)
        self.assertEqual(record["verdict"], "proven")
        joint = [h for h in record["helpers"] if h["id"] == "h_joint_1"]
        self.assertEqual(joint[0]["verdict"], "proven")
        self.assertIn("(occ <= 16)", joint[0]["expression"])

    def test_assume_proven_scripts(self):
        from civ.helper_flow import script_for
        from civ.generation import parse_candidate
        case = json.loads((REPO / "benchmarks/small/flows/cases/sync_fifo_AW6/case.json").read_text())
        case["helper_mode"] = "assume_proven"
        prior = parse_candidate({"id": "h_a", "expression": "occ <= 64", "rationale": "r", "signals": ["occ"]})
        new = parse_candidate({"id": "h_b", "expression": "occ >= 0", "rationale": "r", "signals": ["occ"]})
        candidate = script_for(self.root, case, "candidate", [new], (prior,))
        self.assertIn("lappend prior_helpers [list h_a {occ <= 64}]", candidate)
        self.assertLess(candidate.index("assert -set_helper $name"), candidate.index("assert -name $candidate_name"))
        final = script_for(self.root, case, "final", [prior, new])
        self.assertIn("lappend selected $name\n    assert -set_helper $name", final)
        case.pop("helper_mode")
        self.assertNotIn("prior_helpers", script_for(self.root, case, "candidate", [new]))

    def test_fixture_mode_proves_with_oracle_helper(self):
        out = self.root / "out-fixture"
        out.mkdir()
        with patch("civ.helper_flow.runner.run", side_effect=self.jasper("sf_top.P_data", "h_oracle")):
            record = self.driver.run_job("sync_fifo_data_AW4", 1, self.args("fixture", out))
        self.assertIsNone(record["error"])
        self.assertEqual(record["verdict"], "proven")
        self.assertEqual(record["helpers"][0]["verdict"], "proven")
        self.assertEqual(len((out / "results.jsonl").read_text().splitlines()), 1)
        self.assertIsNone(self.driver.run_job("sync_fifo_data_AW4", 1, self.args("fixture", out)))

    def test_openrouter_mode_calls_model_and_sums_cost(self):
        server = http.server.HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        out = self.root / "out-kimi"
        out.mkdir()
        env = {"OPENROUTER_API_KEY": "sk-or-test",
               "CIV_OPENROUTER_TEST_ENDPOINT": "http://127.0.0.1:%d/v1/chat" % server.server_address[1]}
        with patch.dict(os.environ, env), \
                patch("civ.helper_flow.runner.run", side_effect=self.jasper("sf_top.P", "h_inv")):
            record = self.driver.run_job("sync_fifo_AW6", 1, self.args("moonshotai/kimi-k2.5", out))
        self.assertIsNone(record["error"], record)
        self.assertEqual(record["verdict"], "proven")
        self.assertEqual(record["cost_usd"], 0.5)
        self.assertEqual(record["turns"][0]["served_provider"], "Amazon Bedrock")
        prompt = (out / "sync_fifo_AW6/draw-1/model-1/prompt.txt").read_text()
        self.assertIn("module sf_top", prompt)
        self.assertNotIn("oracle", prompt)


if __name__ == "__main__":
    unittest.main()
