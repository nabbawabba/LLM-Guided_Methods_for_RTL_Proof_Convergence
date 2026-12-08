"""Offline tests for the OpenRouter adapter against a local fake chat-completions server."""

import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid

from civ import openrouter_provider as op
from civ.generation import GenerationRequest, HELPER_CANDIDATES, validate_response


def helper_request():
    return GenerationRequest.create(
        instructions="Suggest invariants.",
        context={"sources": {"rtl.sv": "module m; endmodule"}, "target": "m.P", "clock": "clk",
                 "reset": "rst", "environment": "none", "trace": {"vcd": "", "trace_id": "1"}},
        max_candidates=2, task=HELPER_CANDIDATES,
    )


GOOD = {"candidates": [{"id": "h_one", "expression": "a == b", "rationale": "r", "signals": ["a", "b"]}]}


class Fake(http.server.BaseHTTPRequestHandler):
    replies = []
    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Fake.seen.append({"body": body, "auth": self.headers.get("Authorization")})
        status, payload = Fake.replies.pop(0)
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def completion(content, model="moonshotai/kimi-k2.5", finish="stop", cost=0.0012):
    return {
        "id": "gen-1", "model": model, "provider": "Amazon Bedrock",
        "choices": [{"finish_reason": finish, "message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 1000, "completion_tokens": 200, "cost": cost,
                  "completion_tokens_details": {"reasoning_tokens": 150}},
    }


class OpenRouterProviderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), Fake)
        cls.endpoint = "http://127.0.0.1:%d/v1/chat/completions" % cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        Fake.replies, Fake.seen = [], []
        self.tmp = Path(tempfile.mkdtemp())
        self.session = str(uuid.uuid4())

    def call(self, *, resume=False, artifact="a1", **kw):
        return op.invoke(
            helper_request(), model=kw.pop("model", "moonshotai/kimi-k2.5"), effort="high",
            artifact_dir=self.tmp / artifact, timeout=30, session_id=self.session, resume=resume,
            session_dir=self.tmp / "sessions", endpoint=self.endpoint, key="sk-or-test", **kw,
        )

    def test_generates_valid_response_and_records_cost(self):
        Fake.replies = [(200, completion(json.dumps(GOOD)))]
        response = self.call(providers=("Amazon Bedrock",))
        record = validate_response(helper_request(), response)
        self.assertEqual(record["candidates"][0].id, "h_one")
        body = Fake.seen[0]["body"]
        self.assertEqual(body["response_format"]["type"], "json_schema")
        self.assertEqual(body["provider"], {"require_parameters": True, "order": ["Amazon Bedrock"],
                                            "allow_fallbacks": False})
        self.assertEqual(body["reasoning"], {"effort": "high"})
        done = json.loads((self.tmp / "a1/completion.json").read_text())
        self.assertEqual(done["per_turn_cost_usd"], 0.0012)
        self.assertEqual(done["served_provider"], "Amazon Bedrock")
        self.assertEqual(done["usage"], {"input_tokens": 1000, "output_tokens": 200})
        for path in (self.tmp / "a1").iterdir():
            self.assertNotIn("sk-or-test", path.read_text())

    def test_prompt_matches_claude_adapter(self):
        from civ.claude_provider import render_prompt
        Fake.replies = [(200, completion(json.dumps(GOOD)))]
        self.call()
        self.assertEqual(Fake.seen[0]["body"]["messages"][0]["content"],
                         render_prompt(helper_request()).decode())

    def test_resume_resends_transcript_and_new_session_refuses_reuse(self):
        Fake.replies = [(200, completion(json.dumps(GOOD))), (200, completion(json.dumps(GOOD)))]
        self.call()
        self.call(resume=True, artifact="a2")
        self.assertEqual([m["role"] for m in Fake.seen[1]["body"]["messages"]], ["user", "assistant", "user"])
        with self.assertRaises(ValueError):
            self.call(artifact="a3")

    def test_code_fence_accepted_and_recorded(self):
        Fake.replies = [(200, completion("```json\n" + json.dumps(GOOD) + "\n```"))]
        self.call()
        done = json.loads((self.tmp / "a1/completion.json").read_text())
        self.assertEqual(done["answer_source"], "message_content_code_fence")

    def test_embedded_object_accepted_and_ambiguous_refused(self):
        Fake.replies = [(200, completion("Here are my helpers:\n```json\n" + json.dumps(GOOD) + "\n```\nHope this helps."))]
        self.call()
        done = json.loads((self.tmp / "a1/completion.json").read_text())
        self.assertEqual(done["answer_source"], "message_content_embedded_object")
        Fake.replies = [(200, completion(json.dumps(GOOD) + " or " + json.dumps(GOOD)))]
        self.session = str(uuid.uuid4())
        with self.assertRaises(ValueError):
            self.call(artifact="a2")
        rejection = json.loads((self.tmp / "a2/rejection.json").read_text())
        self.assertEqual(rejection["per_turn_cost_usd"], 0.0012)

    def test_rejections(self):
        cases = [
            completion(json.dumps(GOOD), finish="length"),
            completion(json.dumps(GOOD), model="deepseek/deepseek-v4.1-flash"),
            completion("not json"),
            completion(json.dumps({"candidates": [{"id": "x1", "expression": "a", "rationale": "r",
                                                   "signals": ["a"]}]})),
        ]
        for index, payload in enumerate(cases):
            Fake.replies = [(200, payload)]
            self.session = str(uuid.uuid4())
            with self.assertRaises(ValueError):
                self.call(artifact=f"r{index}")

    def test_retries_rate_limit_then_succeeds(self):
        Fake.replies = [(429, {"error": {"message": "slow down"}}), (200, completion(json.dumps(GOOD)))]
        self.call()
        attempts = json.loads((self.tmp / "a1/http-attempts.json").read_text())
        self.assertEqual([a["http_status"] for a in attempts], [429, 200])

    def test_http_error_is_backend_failure(self):
        Fake.replies = [(401, {"error": {"message": "bad key"}})]
        with self.assertRaises(ValueError):
            self.call()

    def test_refuses_alias_and_missing_key(self):
        with self.assertRaises(ValueError):
            self.call(model="kimi")
        with self.assertRaises(ValueError):
            op.invoke(helper_request(), model="moonshotai/kimi-k2.5", effort="high",
                      artifact_dir=self.tmp / "k", timeout=30, session_id=self.session, resume=False,
                      session_dir=self.tmp / "s", endpoint=self.endpoint, key="")

    def test_prompt_only_mode_puts_schema_in_prompt(self):
        Fake.replies = [(200, completion(json.dumps(GOOD)))]
        self.call(response_format="prompt_only")
        body = Fake.seen[0]["body"]
        self.assertNotIn("response_format", body)
        self.assertFalse(body["provider"]["require_parameters"])
        self.assertIn("JSON Schema", body["messages"][0]["content"])

    def test_command_line_round_trip(self):
        argv = op.command_line(model="deepseek/deepseek-v4.1-flash", artifact_dir=self.tmp / "c",
                               timeout=30, session_id=self.session, session_dir=self.tmp / "s")
        self.assertIn("--response-format", argv)
        result = subprocess.run(argv + ["--help"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)

    def test_exchange_registers_openrouter(self):
        from civ import exchange
        options = exchange.backend_options("openrouter", effort="high", session_id=self.session)
        argv = exchange.backend_command(options, "moonshotai/kimi-k2.5", self.tmp / "n", 30, "unused")
        self.assertIn("civ.openrouter_provider", argv[2])
        self.assertEqual(options["backend_id"], "openrouter-api")


if __name__ == "__main__":
    unittest.main()
