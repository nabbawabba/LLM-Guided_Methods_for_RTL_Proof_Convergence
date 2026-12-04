import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from civ import claude_provider, exchange, exchange_costs
from civ.generation import GenerationRequest, GenerationResult, json_bytes


MODEL = "claude-opus-5"
SESSION_ID = "6f9619ff-8b86-d011-b42d-00c04fc964ff"
OTHER_SESSION = "11111111-2222-3333-4444-555555555555"


def make_request():
    return GenerationRequest.create(
        instructions="Propose one helper",
        context={"sources": {"toy.sv": "module toy; endmodule"}, "target": "P",
                 "environment": "E", "clock": "clk", "reset": "rst",
                 "trace": {"tag": "SST"}, "context_sha256": "f" * 64},
        max_candidates=1,
    )


def answer():
    return json_bytes({
        "candidates": [{"id": "h_q_zero", "expression": "q == 0", "rationale": "test",
                        "signals": ["q"]}],
        "model_id": MODEL, "backend_id": "claude-cli",
        "usage": {"input_tokens": 3678, "output_tokens": 54},
    })


class ClaudeExchangeOptionTests(unittest.TestCase):
    def test_historical_codex_kind_takes_no_claude_options(self):
        self.assertEqual(
            exchange.backend_options("codex"),
            {"provider_kind": "codex", "backend_id": "codex-cli"},
        )
        for extra in ({"effort": "high"}, {"session_id": SESSION_ID},
                      {"resume_session_id": SESSION_ID}):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, "historical"):
                exchange.backend_options("codex", **extra)

    def test_claude_kind_requires_exactly_one_caller_scoped_session(self):
        with self.assertRaisesRegex(ValueError, "exactly one caller-scoped session"):
            exchange.backend_options("claude", effort="high")
        with self.assertRaisesRegex(ValueError, "exactly one caller-scoped session"):
            exchange.backend_options(
                "claude", effort="high", session_id=SESSION_ID, resume_session_id=SESSION_ID,
            )
        with self.assertRaises(ValueError):
            exchange.backend_options("claude", effort="low", session_id=SESSION_ID)
        with self.assertRaises(ValueError):
            exchange.backend_options("claude", effort="high", session_id="proof-job-1")
        with self.assertRaises(ValueError):
            exchange.backend_options("unknown", effort="high", session_id=SESSION_ID)

    def test_claude_command_carries_exact_model_effort_and_session_mode(self):
        for mode, key in (("new", "session_id"), ("resume", "resume_session_id")):
            with self.subTest(mode=mode):
                options = exchange.backend_options("claude", effort="medium", **{key: SESSION_ID})
                self.assertEqual(options["session_mode"], mode)
                self.assertEqual(options["backend_id"], "claude-cli")
                argv = exchange.backend_command(options, MODEL, Path("/tmp/native"), 30, "claude")
                self.assertEqual(argv[argv.index("--model") + 1], MODEL)
                self.assertEqual(argv[argv.index("--effort") + 1], "medium")
                flag = "--resume" if mode == "resume" else "--session-id"
                self.assertEqual(argv[argv.index(flag) + 1], SESSION_ID)
                self.assertEqual(argv[argv.index("--claude") + 1], "claude")

    def test_command_builder_refuses_model_aliases(self):
        options = exchange.backend_options("claude", effort="high", session_id=SESSION_ID)
        for alias in ("opus", "claude-opus", "claude-opus-5.5", "claude-sonnet-5-5"):
            with self.subTest(alias=alias), self.assertRaises(ValueError):
                exchange.backend_command(options, alias, Path("/tmp/native"), 30, "claude")

    def test_command_builder_carries_opus_5_5_exactly(self):
        options = exchange.backend_options("claude", effort="high", session_id=SESSION_ID)
        argv = exchange.backend_command(options, "claude-opus-5-5", Path("/tmp/native"), 30, "claude")
        self.assertEqual(argv[argv.index("--model") + 1], "claude-opus-5-5")


class ClaudeWorkerTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.mailbox = exchange.Mailbox(self.root)
        self.request = make_request()

    def remote(self, job):
        def action(_, name, mailbox_id, *, model=None, payload=None):
            if name == "status":
                return json_bytes(self.mailbox.status(job))
            if name == "request":
                return self.mailbox.request(job, self.mailbox.pending(job)).payload
            if name == "claim":
                return json_bytes(self.mailbox.grant(job, self.mailbox.claim(job, model), 25))
            return json_bytes(self.mailbox.respond(job, payload))
        return action

    def test_missing_session_blocks_the_worker_before_any_call(self):
        job, _ = self.mailbox.create(self.request, "claude fixture", 30)
        with patch("civ.exchange.remote_action") as remote, \
                patch("civ.exchange.CommandProvider") as backend:
            with self.assertRaisesRegex(ValueError, "exactly one caller-scoped session"):
                exchange.serve_one(
                    object(), job.name, self.root / "worker", MODEL, 10,
                    "claude", provider_kind="claude", effort="high",
                )
            remote.assert_not_called()
            backend.assert_not_called()
        self.assertEqual(self.mailbox.status(job)["status"], "pending")

    def serve(self, directory, reported_session):
        job, record = self.mailbox.create(self.request, "claude fixture", 30)
        output = self.root / directory

        def generate(request):
            native = output / "model-native"
            native.mkdir(parents=True)
            (native / "completion.json").write_bytes(json_bytes({
                "requested_model": MODEL, "backend_id": "claude-cli", "completed_turn": True,
                "task": "helper_candidates",
                "session_id": reported_session, "session_mode": "new",
                "structured_output_shape": "structured_output_object",
                "answer_source": "verified_result_text",
                "usage": {"input_tokens": 3678, "output_tokens": 54},
                "usage_detail": {"total_input_tokens": 3678, "uncached_input_tokens": 2,
                                 "cache_creation_input_tokens": 3676,
                                 "cache_read_input_tokens": 0,
                                 "missing_input_components": []},
                "turn_counters": {"num_turns": 2, "stop_reason": "tool_use",
                                  "server_tool_requests": {"web_search_requests": 0}},
                "session_cumulative": {"scope": "session_cumulative",
                                       "cumulative_cost_usd": 0.0629345},
                "per_turn_cost_usd": None,
            }))
            return GenerationResult(
                request, answer(), "claude-cli", .02, "generated", model_id=MODEL,
                usage=(("input_tokens", 3678), ("output_tokens", 54)), returncode=0,
            )

        with patch("civ.exchange.remote_action", side_effect=self.remote(job)), \
                patch("civ.exchange.CommandProvider") as factory, \
                patch("civ.exchange.claude_provider.command_line") as command:
            command.return_value = ["/bin/false"]
            factory.return_value.generate.side_effect = generate
            receipt = exchange.serve_one(
                object(), job.name, output, MODEL, 20, "claude", provider_kind="claude",
                effort="high", session_id=SESSION_ID,
            )
        return job, output, receipt, command

    def test_claude_worker_records_session_and_reported_cache_usage(self):
        job, output, receipt, command = self.serve("worker-match", SESSION_ID)
        self.assertEqual(receipt["outcome"], "generated")
        self.assertEqual(receipt["command_launch_attempts"], 1)
        self.assertEqual(command.call_args.kwargs["effort"], "high")
        self.assertEqual(command.call_args.kwargs["session_id"], SESSION_ID)
        self.assertFalse(command.call_args.kwargs["resume"])
        launch = json.loads((output / "command-launch.json").read_bytes())
        self.assertEqual(launch["provider_kind"], "claude")
        self.assertEqual(launch["session_mode"], "new")
        backend = json.loads((output / "backend.json").read_bytes())
        self.assertTrue(backend["session_matches_request"])
        self.assertTrue(backend["reported_completed_turn"])
        self.assertEqual(backend["reported_usage_detail"]["total_input_tokens"], 3678)
        self.assertEqual(backend["reported_task"], "helper_candidates")
        self.assertEqual(backend["reported_turn_counters"]["num_turns"], 2)
        self.assertEqual(backend["reported_session_cumulative"]["scope"], "session_cumulative")
        self.assertIsNone(backend["reported_per_turn_cost_usd"])
        published = json.loads((job / "response.json").read_bytes())
        self.assertEqual(published["backend_id"], "claude-cli")
        self.assertEqual(published["usage"], {"input_tokens": 3678, "output_tokens": 54})

    def native_archive(self, name, *, task="helper_candidates", completion=None, omit=()):
        """One native archive with an explicit invocation side and completion side.

        ``task`` sets the invocation task and the matching completion task, so a
        mismatch must be requested through ``completion`` or ``omit``; otherwise a
        negative case would silently change both sides into a consistent archive.
        """
        native = self.root / name
        native.mkdir()
        # model_costs.inside compares resolved paths, so resolve the fixture root too.
        native = native.resolve()
        bound = {
            "backend_id": "claude-cli", "requested_model": MODEL,
            "session_id": SESSION_ID, "session_mode": "new", "task": task,
        }
        (native / "invocation.json").write_bytes(json_bytes(dict(bound, effort="high")))
        completed = dict(
            bound, completed_turn=True, usage={"input_tokens": 3678, "output_tokens": 54},
            usage_detail={"total_input_tokens": 3678, "missing_input_components": []},
            **(completion or {}),
        )
        for field in omit:
            completed.pop(field)
        (native / "completion.json").write_bytes(json_bytes(completed))
        return native

    def assert_single_mismatch(self, native, field):
        """Confirm the fixture really disagrees on exactly the intended field."""
        absent = object()
        invocation = json.loads((native / "invocation.json").read_bytes())
        completed = json.loads((native / "completion.json").read_bytes())
        for other in exchange_costs.BOUND_NATIVE_FIELDS + ("task",):
            values = (invocation.get(other, absent), completed.get(other, absent))
            with self.subTest(field=other):
                if other == field:
                    self.assertNotEqual(*values)
                else:
                    self.assertEqual(*values)

    def test_accounting_reads_claude_usage_from_the_completed_turn(self):
        native = self.native_archive("native")
        backend_id, usage, detail = exchange_costs.native_usage(native, MODEL)
        self.assertEqual(backend_id, "claude-cli")
        self.assertEqual(usage, {"input_tokens": 3678, "output_tokens": 54})
        self.assertEqual(detail["total_input_tokens"], 3678)
        with self.assertRaisesRegex(ValueError, "invocation differs from claim"):
            exchange_costs.native_usage(native, "claude-opus-5-5")

    def test_accounting_rejects_a_mixed_native_archive(self):
        mismatches = (
            ("model", {"completion": {"requested_model": "claude-opus-5-5"}}, "requested_model"),
            ("session", {"completion": {"session_id": OTHER_SESSION}}, "session_id"),
            ("mode", {"completion": {"session_mode": "resume"}}, "session_mode"),
            ("backend", {"completion": {"backend_id": "codex-cli"}}, "backend_id"),
            # Only the completed turn is relabeled; the invocation stays a helper turn.
            ("completion task", {"completion": {"task": "contract_candidates"}}, "task"),
            ("invocation task", {"task": "contract_candidates",
                                 "completion": {"task": "helper_candidates"}}, "task"),
            ("absent model", {"completion": {"requested_model": None}}, "requested_model"),
            ("absent session", {"omit": ("session_id",)}, "session_id"),
            ("absent backend", {"omit": ("backend_id",)}, "backend_id"),
        )
        for name, fixture, field in mismatches:
            with self.subTest(mismatch=name):
                native = self.native_archive("mixed-" + name.replace(" ", "-"), **fixture)
                self.assert_single_mismatch(native, field)
                with self.assertRaisesRegex(
                    ValueError, f"Completed turn {field} differs from its native invocation",
                ):
                    exchange_costs.native_usage(native, MODEL)
        # Controls: consistent archives of either task still count normally.
        for task in ("helper_candidates", "contract_candidates"):
            with self.subTest(task=task):
                native = self.native_archive("bound-" + task, task=task)
                self.assert_single_mismatch(native, None)
                _, usage, detail = exchange_costs.native_usage(native, MODEL)
                self.assertEqual(usage, {"input_tokens": 3678, "output_tokens": 54})
                self.assertEqual(detail["total_input_tokens"], 3678)
        # A completion recorded before task binding omits the field and still counts.
        legacy = self.native_archive("legacy-no-task", omit=("task",))
        self.assertNotIn("task", json.loads((legacy / "completion.json").read_bytes()))
        self.assertEqual(json.loads((legacy / "invocation.json").read_bytes())["task"],
                         "helper_candidates")
        _, usage, _ = exchange_costs.native_usage(legacy, MODEL)
        self.assertEqual(usage, {"input_tokens": 3678, "output_tokens": 54})

    def test_accounting_keeps_an_unknown_input_total_unknown(self):
        usage, detail = claude_provider.completion_usage({
            "completed_turn": True, "usage": {"output_tokens": 54},
            "usage_detail": {"total_input_tokens": None,
                             "missing_input_components": ["cache_read_input_tokens"]},
        })
        self.assertEqual(usage, {"output_tokens": 54})
        self.assertIsNone(detail["total_input_tokens"])
        with self.assertRaises(ValueError):
            claude_provider.completion_usage({"completed_turn": False, "usage": {}})

    def test_session_mismatch_in_native_evidence_is_recorded(self):
        _, output, _, _ = self.serve("worker-mismatch", OTHER_SESSION)
        backend = json.loads((output / "backend.json").read_bytes())
        self.assertFalse(backend["session_matches_request"])
        self.assertEqual(backend["session_id"], SESSION_ID)
