"""Offline tests for the measured provider CLI and the turn-evidence reader.

No model is called. Most tests replace `claude_provider.invoke` with a stub that
writes the artifacts the real adapter writes; one test runs the real `invoke`
with only `subprocess.run` stubbed, replaying a recorded CLI envelope, so the
actual artifact shapes, response normalization and recorded usage are exercised.
"""

import contextlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from civ import accounting, accounting_summary, claude_provider, model_evidence
from civ import measured_claude_provider as measured
from civ.generation import HELPER_CANDIDATES, GenerationRequest, digest, json_bytes
from test_claude_provider import ANSWER, MODEL_5_5, RESUMED, SESSION_ID, answered, as_model, emitted


SESSION = SESSION_ID
MODEL = "claude-opus-5"
# What the adapter returns: the model's batch plus the backend's own metadata.
RESPONSE = json_bytes({"candidates": [], "model_id": MODEL, "backend_id": "claude-cli",
                       "usage": {"input_tokens": 1200, "output_tokens": 90}})
# What the model answered: candidates only.
NATIVE_ANSWER = json_bytes({"candidates": []})


def request_payload(task=HELPER_CANDIDATES):
    return GenerationRequest.create(
        instructions="candidate only", max_candidates=1, task=task,
        context={"sources": {}, "target": {}, "environment": {}, "clock": "posedge clk",
                 "reset": "none", "trace": {}},
    ).payload


class Capture:
    """Stand in for sys.stdout/sys.stdin, which the CLI uses as byte streams."""

    def __init__(self, data=b""):
        self.buffer = io.BytesIO(data)


def completion_record(**updates):
    record = {
        "requested_model": MODEL, "backend_id": "claude-cli", "effort": "high",
        "completed_turn": True, "command_launch_attempts": 1, "task": HELPER_CANDIDATES,
        "contract_dialect": None, "contract_interface_sha256": None,
        "session_id": SESSION, "session_mode": "new",
        "structured_output_shape": "structured_output_object",
        "answer_source": "verified_result_text",
        "usage": {"input_tokens": 1200, "output_tokens": 90},
        "usage_detail": {"output_tokens": 90, "total_input_tokens": 1200,
                         "uncached_input_tokens": 200},
        # A schema-delivering invocation reports two CLI-internal turns.
        "turn_counters": {"num_turns": 2, "stop_reason": "tool_use", "duration_ms": 63868},
        "session_cumulative": {"scope": "session_cumulative", "canonical_model": MODEL,
                               "cumulative_cost_usd": 0.41,
                               "cumulative_total_cost_usd": 0.41},
        "per_turn_cost_usd": None,
    }
    record.update(updates)
    return record


def write_turn(directory, payload, *, completion=True, rejection=False, validation=False,
               stdout=b'{"type": "result"}', launch=True, invocation=True,
               response=None, launch_attempts=1, invocation_updates=None,
               **completion_updates):
    """Write exactly what the real adapter writes, at the point the stub stops."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "request.json").write_bytes(payload)
    (directory / "prompt.txt").write_bytes(b"prompt")
    (directory / "schema.json").write_bytes(b"{}")
    if invocation:
        record = {
            "requested_model": MODEL, "effort": "high", "timeout_seconds": 120,
            "backend_id": "claude-cli", "task": HELPER_CANDIDATES, "command": ["claude"],
            "contract_dialect": None, "contract_interface_sha256": None,
            "session_id": SESSION, "session_mode": "new", "session_flag": "--session-id",
            "request_sha256_source": "request.json",
        }
        record.update(invocation_updates or {})
        (directory / "invocation.json").write_bytes(json_bytes(record))
    if launch:
        (directory / "launch.json").write_bytes(json_bytes({
            "command_launch_attempts": launch_attempts, "completed_turn": False,
            "requested_model": MODEL, "session_id": SESSION,
        }))
    if stdout is not None:
        (directory / "stdout.json").write_bytes(stdout)
    if completion:
        (directory / "completion.json").write_bytes(json_bytes(
            completion_record(**completion_updates)))
        # The adapter's answer file is candidates only.
        (directory / "last-message.json").write_bytes(NATIVE_ANSWER)
    if rejection:
        (directory / "rejection.json").write_bytes(json_bytes({
            "stage": "result_envelope", "error": "Claude CLI result text is not a JSON object",
            "completed_turn": False, "requested_model": MODEL, "session_id": SESSION,
        }))
    if validation:
        # Exactly the adapter's shape: no model or session identity is written
        # here, so the reader must not demand any.
        (directory / "validation.json").write_bytes(json_bytes({
            "outcome": "rejected", "error": "Candidate IDs must start with h_",
            "task": HELPER_CANDIDATES, "contract_dialect": None,
        }))
    if response is not None:
        (directory / measured.RESPONSE_FILE).write_bytes(response)
    return directory


class MeasuredProviderTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        # Resolved, so recorded absolute paths compare equal on a symlinked tmp.
        self.root = Path(scratch.name).resolve()
        self.artifacts = self.root / "model-native"
        self.accounting_dir = self.root / "accounting"
        self.payload = request_payload()

    # --- helpers -------------------------------------------------------------

    def argv(self, *, accounting_on=True, **overrides):
        argv = ["--model", MODEL, "--effort", "high", "--timeout", "120",
                "--artifact-dir", str(self.artifacts), "--session-id", SESSION]
        if accounting_on:
            argv += ["--accounting-dir", str(self.accounting_dir),
                     "--execution-class", "attended_manual",
                     "--case-id", "m2-demo", "--arm", "M2", "--purpose", "generate_helper"]
        for flag, value in overrides.items():
            name = "--" + flag.replace("_", "-")
            if name in argv:
                index = argv.index(name)
                del argv[index:index + 2]
            if value is not None:
                argv += [name, str(value)]
        return argv

    def invoke_cli(self, argv, patched, payload=None, module=measured):
        output, errors = Capture(), io.StringIO()
        with patched, patch("sys.stdin", Capture(self.payload if payload is None else payload)), \
                patch("sys.stdout", output), contextlib.redirect_stderr(errors):
            status = module.main(argv)
        return status, output.buffer.getvalue(), errors.getvalue()

    def run_cli(self, argv, stub, payload=None, module=measured):
        return self.invoke_cli(argv, patch.object(claude_provider, "invoke", stub),
                               payload=payload, module=module)

    def run_real_cli(self, argv, envelope, payload=None):
        """Run the real adapter with only the CLI process stubbed."""
        def fake_run(command, **kwargs):
            kwargs["stdout"].write(envelope)
            kwargs["stdout"].flush()
            return SimpleNamespace(returncode=0, args=command)

        return self.invoke_cli(argv, patch("civ.claude_provider.subprocess.run", fake_run),
                               payload=payload)

    def succeeding_stub(self, **turn):
        def stub(request, **kwargs):
            write_turn(kwargs["artifact_dir"], request.payload, **turn)
            return RESPONSE
        return stub

    def failing_stub(self, error, **turn):
        def stub(request, **kwargs):
            write_turn(kwargs["artifact_dir"], request.payload, **turn)
            raise error
        return stub

    def tasks(self):
        folder = self.accounting_dir / "tasks"
        return sorted(path for path in folder.iterdir()
                      if not path.name.endswith(".start.json")) if folder.is_dir() else []

    def task(self):
        files = self.tasks()
        self.assertEqual(len(files), 1)
        return json.loads(files[0].read_bytes())

    def case(self):
        summary = accounting_summary.summarize(self.accounting_dir)
        self.assertEqual(len(summary["cases"]), 1)
        return summary, summary["cases"][0]

    # --- the original CLI stays the original ---------------------------------

    def test_the_measured_cli_matches_the_original_when_accounting_is_off(self):
        seen = []

        def stub(request, **kwargs):
            seen.append(dict(kwargs, payload=request.payload))
            write_turn(kwargs["artifact_dir"], request.payload)
            return RESPONSE

        # Each run owns a fresh directory, as the adapter requires.
        plain = self.root / "plain-native"
        measured_dir = self.root / "measured-native"
        original = self.run_cli(
            ["--model", MODEL, "--effort", "high", "--artifact-dir", str(plain),
             "--session-id", SESSION], stub, module=claude_provider)
        measured_run = self.run_cli(
            self.argv(accounting_on=False, artifact_dir=measured_dir), stub)
        self.assertEqual(original[0], 0)
        self.assertEqual(measured_run[0], 0)
        self.assertEqual(measured_run[1], original[1])
        self.assertEqual(measured_run[1], RESPONSE)
        self.assertEqual(measured_run[2], "")
        self.assertFalse(self.accounting_dir.exists())
        # The provider saw the same arguments and request bytes both times.
        self.assertEqual([call["model"] for call in seen], [MODEL, MODEL])
        self.assertEqual([call["effort"] for call in seen], ["high", "high"])
        self.assertEqual([call["session_id"] for call in seen], [SESSION, SESSION])
        self.assertEqual([call["resume"] for call in seen], [False, False])
        self.assertEqual([call["payload"] for call in seen], [self.payload, self.payload])
        self.assertEqual([call["artifact_dir"] for call in seen], [plain, measured_dir])
        # The unaccounted run adds no artifact of its own.
        self.assertEqual(sorted(path.name for path in measured_dir.iterdir()),
                         sorted(path.name for path in plain.iterdir()))
        self.assertFalse((measured_dir / measured.RESPONSE_FILE).exists())

    def test_the_measured_cli_passes_the_providers_own_arguments_through(self):
        seen = {}

        def stub(request, **kwargs):
            seen.update(kwargs)
            seen["payload"] = request.payload
            write_turn(kwargs["artifact_dir"], request.payload)
            return RESPONSE

        status, response, _ = self.run_cli(self.argv(), stub)
        self.assertEqual(status, 0)
        self.assertEqual(response, RESPONSE)
        self.assertEqual(seen["model"], MODEL)
        self.assertEqual(seen["effort"], "high")
        self.assertEqual(seen["session_id"], SESSION)
        self.assertFalse(seen["resume"])
        self.assertEqual(seen["timeout"], 120)
        self.assertEqual(seen["artifact_dir"], self.artifacts)
        # The request bytes reach the provider unchanged.
        self.assertEqual(seen["payload"], self.payload)

    # --- one measured turn ---------------------------------------------------

    def test_an_accounted_success_records_one_attempt_and_one_completed_turn(self):
        status, response, errors = self.run_cli(self.argv(), self.succeeding_stub())
        self.assertEqual((status, response, errors), (0, RESPONSE, ""))
        record = self.task()
        self.assertEqual(record["backend"], "llm")
        self.assertEqual(record["purpose"], "generate_helper")
        self.assertEqual(record["case_id"], "m2-demo")
        self.assertIsNone(record["experiment_id"])
        self.assertEqual(record["qualifiers"]["binding"], "unbound_standalone")
        self.assertEqual(record["process_status"], "completed")
        self.assertEqual(record["primary_interval"], "wrapper_span")
        self.assertGreaterEqual(record["intervals"][0]["seconds"], 0)
        # One attempt, one completed turn, and a CLI counter of 2 that is counted
        # as neither of them.
        self.assertEqual(record["launch_attempts"]["command_launch_attempts"], 1)
        self.assertEqual(record["completed_turns"]["count"], 1)
        self.assertEqual(record["launch"]["count"], 1)
        self.assertEqual(
            record["turn_evidence"]["diagnostics"]["turn_counters"]["num_turns"], 2)
        self.assertEqual(record["turn_evidence"]["diagnostics"]["cli_duration_ms"], 63868)
        self.assertTrue(record["evidence_trusted"])
        self.assertEqual(record["model"]["usage"], {"input_tokens": 1200, "output_tokens": 90})
        self.assertEqual(record["model"]["request_sha256"], digest(self.payload))
        self.assertEqual(record["model"]["adapter_recorded_effort"], "high")
        self.assertEqual(record["model"]["requested_effort"], "high")
        self.assertEqual(record["rejections"], [])
        self.assertEqual(record["artifacts"]["root"], str(self.artifacts))
        self.assertIn("completion.json", record["artifacts"]["sha256"])

    def test_a_standalone_task_carries_its_class_and_code_identity(self):
        self.run_cli(self.argv(), self.succeeding_stub())
        record = self.task()
        self.assertEqual(record["execution_class"], "attended_manual")
        modules = record["implementation"]["modules"]
        for name in ("civ.measured_claude_provider", "civ.claude_provider", "civ.accounting",
                     "civ.model_evidence", "civ.generation"):
            with self.subTest(module=name):
                self.assertRegex(modules[name]["sha256"], r"\A[0-9a-f]{64}\Z")
        repository = record["implementation"]["repository"]
        if not repository["available"]:
            self.assertIsNone(repository["commit"])
            self.assertIsNone(repository["dirty"])

    def test_the_returned_response_is_persisted_and_bound_to_stdout(self):
        status, response, _ = self.run_cli(self.argv(), self.succeeding_stub())
        self.assertEqual(status, 0)
        persisted = (self.artifacts / measured.RESPONSE_FILE).read_bytes()
        self.assertEqual(persisted, response)
        record = self.task()
        self.assertEqual(record["model"]["normalized_response_sha256"], digest(response))
        self.assertEqual(record["model"]["response_sha256"], digest(response))
        # The adapter's own answer file is a different artifact.
        self.assertEqual(record["model"]["native_answer_sha256"], digest(NATIVE_ANSWER))
        self.assertNotEqual(record["model"]["native_answer_sha256"],
                            record["model"]["normalized_response_sha256"])

    def test_a_local_guarantee_turn_is_its_own_purpose_on_the_shared_task(self):
        status, _, _ = self.run_cli(
            self.argv(purpose="generate_local_guarantees"), self.succeeding_stub())
        self.assertEqual(status, 0)
        record = self.task()
        self.assertEqual(record["purpose"], "generate_local_guarantees")
        self.assertEqual(record["qualifiers"]["wire_task"], HELPER_CANDIDATES)
        self.assertNotEqual(record["purpose"], "generate_helper")

    def test_the_session_cost_snapshot_stays_raw_and_incomplete(self):
        self.run_cli(self.argv(), self.succeeding_stub())
        snapshots = self.task()["session_cost_snapshots"]
        self.assertEqual(len(snapshots), 1)
        snapshot = snapshots[0]
        self.assertEqual(snapshot["session_id"], SESSION)
        self.assertEqual(snapshot["completeness"], "unknown_at_turn_boundary")
        self.assertEqual(snapshot["cumulative"]["cumulative_total_cost_usd"], 0.41)
        self.assertIsNone(snapshot["per_turn_cost_usd"])
        for absent in ("session_complete", "dedicated_session", "cost_usd"):
            self.assertNotIn(absent, snapshot)
        _, case = self.case()
        self.assertEqual(case["session_costs"][0]["cost_attribution"], "unknown")
        self.assertIn("session_completeness_unknown",
                      case["session_costs"][0]["unknown_reasons"])

    # --- failures ------------------------------------------------------------

    def test_a_rejected_candidate_batch_still_counts_its_completed_turn(self):
        error = ValueError("Candidate IDs must start with h_")
        status, response, errors = self.run_cli(
            self.argv(), self.failing_stub(error, validation=True))
        self.assertEqual(status, 1)
        self.assertEqual(response, b"")
        self.assertIn("Claude candidate generation failed", errors)
        record = self.task()
        self.assertEqual(record["process_status"], "error")
        self.assertIn("Candidate IDs must start with h_", record["failure"])
        self.assertEqual(record["completed_turns"]["count"], 1)
        self.assertEqual(record["launch_attempts"]["command_launch_attempts"], 1)
        self.assertEqual([item["stage"] for item in record["rejections"]],
                         ["candidate_validation"])
        self.assertEqual(record["model"]["usage"]["output_tokens"], 90)
        self.assertGreaterEqual(record["intervals"][0]["seconds"], 0)

    def test_a_timeout_is_recorded_as_a_timeout_and_leaves_the_turn_unresolved(self):
        error = subprocess.TimeoutExpired(cmd=["claude"], timeout=120)
        status, _, errors = self.run_cli(
            self.argv(), self.failing_stub(error, completion=False, stdout=None))
        self.assertEqual(status, 1)
        self.assertIn("Claude candidate generation failed", errors)
        record = self.task()
        self.assertEqual(record["process_status"], "timeout")
        self.assertIn("TimeoutExpired", record["failure"])
        self.assertEqual(record["launch_attempts"]["command_launch_attempts"], 1)
        self.assertIsNone(record["completed_turns"]["count"])
        self.assertIsNone(record["launch"]["count"])
        self.assertFalse(record["model"]["usage_known"])
        self.assertEqual(record["session_cost_snapshots"], [])

    def test_a_missing_launch_record_is_not_evidence_of_zero_attempts(self):
        error = ValueError("A vector contract interface needs a declared namespace")
        status, _, _ = self.run_cli(self.argv(), self.failing_stub(
            error, completion=False, launch=False, stdout=None, invocation=False))
        self.assertEqual(status, 1)
        record = self.task()
        self.assertIsNone(record["launch_attempts"]["command_launch_attempts"])
        self.assertIsNone(record["completed_turns"]["count"])
        self.assertIsNone(record["launch"]["count"])
        self.assertGreaterEqual(record["intervals"][0]["seconds"], 0)

    def test_mismatched_evidence_counts_nothing_and_is_kept_raw(self):
        status, _, _ = self.run_cli(self.argv(), self.succeeding_stub(
            session_id="11111111-2222-4333-8444-555566667777"))
        self.assertEqual(status, 0)
        record = self.task()
        self.assertFalse(record["evidence_trusted"])
        self.assertTrue(any("session_id" in reason
                            for reason in record["untrusted_evidence_reasons"]))
        # Nothing from the disagreeing directory is counted.
        self.assertIsNone(record["launch"]["count"])
        self.assertIsNone(record["completed_turns"]["count"])
        self.assertTrue(record["completed_turns"]["untrusted"])
        self.assertEqual(record["session_cost_snapshots"], [])
        self.assertFalse(record["model"]["usage_known"])
        # The disagreeing value is preserved where it was observed: in the
        # conflict and in the file. Validated metadata may keep the requested
        # identity, which is what the invocation record actually says.
        self.assertTrue(any("11111111-2222-4333-8444-555566667777" in reason
                            for reason in record["untrusted_evidence_reasons"]))
        completion = json.loads((self.artifacts / "completion.json").read_bytes())
        self.assertEqual(completion["session_id"], "11111111-2222-4333-8444-555566667777")
        self.assertEqual(record["turn_evidence"]["model"]["session_id"], SESSION)
        self.assertEqual(record["model_session"]["session_id"], SESSION)
        _, case = self.case()
        self.assertEqual(case["untrusted_evidence_task_ids"], [record["task_id"]])
        self.assertIn("tasks_with_untrusted_provider_evidence",
                      case["totals_incomplete_reasons"])
        self.assertEqual(case["model_turns"]["completed_turns"], 0)
        self.assertEqual(case["model_turns"]["attempts_unknown"], 1)
        self.assertEqual(case["reported_tokens"]["unknown_calls"], 1)
        self.assertEqual(case["session_costs"], [])

    def test_corrupt_evidence_is_reported_rather_than_guessed(self):
        def stub(request, **kwargs):
            directory = write_turn(kwargs["artifact_dir"], request.payload)
            (directory / "completion.json").write_bytes(b"{truncated")
            return RESPONSE

        status, response, _ = self.run_cli(self.argv(), stub)
        self.assertEqual((status, response), (0, RESPONSE))
        record = self.task()
        self.assertFalse(record["evidence_trusted"])
        self.assertTrue(any("completion.json" in problem
                            for problem in record["turn_evidence"]["problems"]))
        self.assertIsNone(record["completed_turns"]["count"])
        self.assertIsNone(record["launch"]["count"])
        self.assertFalse(record["model"]["usage_known"])
        _, case = self.case()
        self.assertEqual(case["model_turns"]["completed_turns"], 0)
        self.assertEqual(case["model_turns"]["completed_turns_unknown"], 1)
        self.assertEqual(case["reported_tokens"]["input_tokens"], 0)
        self.assertNotEqual(case["comparability"], "uninterrupted_automatic")

    def test_a_completion_record_must_say_it_completed_one_attempt(self):
        for name, updates in (
            ("not_completed", {"completed_turn": False}),
            ("no_attempt_count", {"command_launch_attempts": None}),
            ("two_attempts", {"command_launch_attempts": 2}),
            ("no_backend", {"backend_id": ""}),
            ("string_usage", {"usage": {"input_tokens": "many"}}),
        ):
            with self.subTest(case=name):
                scratch = self.root / f"turn-{name}"
                write_turn(scratch, self.payload, **updates)
                evidence = model_evidence.read_turn_evidence(scratch, expected={
                    "model": MODEL, "effort": "high", "session_id": SESSION,
                    "session_mode": "new", "task": HELPER_CANDIDATES})
                self.assertFalse(evidence["completion_usable"])
                self.assertIsNone(evidence["completed_turns"]["count"])
                self.assertFalse(evidence["evidence_trusted"])
                self.assertEqual(evidence["cost_snapshots"], [])
                self.assertFalse(evidence["model"]["usage_known"])
                # The raw record is still available as evidence.
                self.assertIsNotNone(evidence["diagnostics"]["raw_session_cumulative"])

    def test_a_recorder_failure_never_hides_or_repeats_the_paid_turn(self):
        calls = []

        def stub(request, **kwargs):
            calls.append(kwargs["session_id"])
            write_turn(kwargs["artifact_dir"], request.payload)
            return RESPONSE

        with patch.object(accounting.Recorder, "write_final",
                          side_effect=OSError("read-only accounting share")):
            status, response, errors = self.run_cli(self.argv(), stub)
        self.assertEqual(status, 0)
        self.assertEqual(response, RESPONSE)
        self.assertEqual(len(calls), 1)
        self.assertIn("accounting failed", errors)

    # --- artifact ownership --------------------------------------------------

    def test_an_existing_artifact_directory_is_refused_before_the_model(self):
        write_turn(self.artifacts, self.payload)
        calls = []

        def stub(request, **kwargs):
            calls.append(kwargs)
            return RESPONSE

        status, response, errors = self.run_cli(self.argv(), stub)
        self.assertEqual(status, 1)
        self.assertEqual(response, b"")
        self.assertIn("refused before any model call", errors)
        self.assertIn("already exists", errors)
        self.assertEqual(calls, [])
        self.assertEqual(self.tasks(), [])

    def test_losing_the_directory_race_never_ingests_foreign_artifacts(self):
        def stub(request, **kwargs):
            # Another invocation won the race: its complete, valid turn is in
            # that directory, and the adapter refuses to reuse it.
            write_turn(kwargs["artifact_dir"], request.payload)
            raise FileExistsError(f"File exists: {kwargs['artifact_dir']}")

        status, response, errors = self.run_cli(self.argv(), stub)
        self.assertTrue((self.artifacts / "completion.json").is_file())
        self.assertEqual(status, 1)
        self.assertEqual(response, b"")
        self.assertIn("Claude candidate generation failed", errors)
        record = self.task()
        self.assertEqual(record["turn_evidence_skipped"], measured.NOT_OWNED)
        self.assertNotIn("turn_evidence", record)
        self.assertFalse(record["evidence_trusted"])
        self.assertIsNone(record["launch"]["count"])
        self.assertIsNone(record["completed_turns"]["count"])
        self.assertTrue(record["completed_turns"]["untrusted"])
        self.assertFalse(record["model"]["usage_known"])
        self.assertEqual(record["session_cost_snapshots"], [])
        self.assertGreaterEqual(record["intervals"][0]["seconds"], 0)

    # --- refusals before the model ------------------------------------------

    def test_metadata_that_cannot_be_true_is_refused_before_the_model(self):
        calls = []

        def stub(request, **kwargs):
            calls.append(kwargs)
            return RESPONSE

        status, response, errors = self.run_cli(
            self.argv(purpose="generate_contract"), stub)
        self.assertEqual(status, 1)
        self.assertEqual(response, b"")
        self.assertIn("refused before any model call", errors)
        self.assertEqual(calls, [])
        self.assertEqual(self.tasks(), [])
        status, _, errors = self.run_cli(self.argv(), stub, payload=b"{not a request")
        self.assertEqual(status, 1)
        self.assertIn("refused before any model call", errors)
        self.assertEqual(calls, [])

    def test_a_declared_request_binding_is_verified_before_any_model_call(self):
        calls = []

        def stub(request, **kwargs):
            calls.append(kwargs)
            return RESPONSE

        status, response, errors = self.run_cli(
            self.argv(bound_request_sha256="0" * 64), stub)
        self.assertEqual(status, 1)
        self.assertEqual(response, b"")
        self.assertIn("refused before any model call", errors)
        self.assertEqual(calls, [])
        self.assertEqual(self.tasks(), [])
        # The real hash passes, is reported on stderr and recorded as verified.
        status, response, errors = self.run_cli(
            self.argv(bound_request_sha256=digest(self.payload), group_id="run-7"),
            self.succeeding_stub())
        self.assertEqual(status, 0)
        self.assertEqual(response, RESPONSE)
        self.assertIn("Verified request binding", errors)
        record = self.task()
        self.assertEqual(record["group_id"], "run-7")
        self.assertEqual(record["qualifiers"]["bound_request_sha256"], digest(self.payload))
        self.assertTrue(record["qualifiers"]["request_binding_verified"])
        self.assertEqual(record["model"]["request_sha256"], digest(self.payload))

    def test_a_turn_without_group_or_binding_flags_is_unchanged(self):
        self.run_cli(self.argv(), self.succeeding_stub())
        record = self.task()
        self.assertIsNone(record["group_id"])
        for absent in ("bound_request_sha256", "request_binding_verified"):
            self.assertNotIn(absent, record["qualifiers"])

    def test_incomplete_accounting_arguments_are_refused_by_the_parser(self):
        for argv in (
            self.argv(case_id=None), self.argv(arm=None), self.argv(purpose=None),
            ["--model", MODEL, "--effort", "high", "--artifact-dir", str(self.artifacts),
             "--session-id", SESSION, "--accounting-dir", str(self.accounting_dir)],
        ):
            with self.subTest(argv=argv), self.assertRaises(SystemExit):
                self.run_cli(argv, self.succeeding_stub())
        self.assertFalse(self.accounting_dir.exists())

    # --- the real adapter, with only the process stubbed ---------------------

    def test_the_real_adapter_produces_the_shapes_this_recorder_reads(self):
        envelope = emitted(answered(ANSWER))
        status, response, errors = self.run_real_cli(self.argv(), envelope)
        self.assertEqual(status, 0, errors)
        # The response is the adapter's own normalization of the model's answer.
        answer = json.loads(response)
        self.assertEqual(answer["candidates"], ANSWER["candidates"])
        self.assertEqual(answer["model_id"], MODEL)
        self.assertEqual((self.artifacts / measured.RESPONSE_FILE).read_bytes(), response)
        native = json.loads((self.artifacts / "last-message.json").read_bytes())
        self.assertEqual(native, ANSWER)
        record = self.task()
        self.assertTrue(record["evidence_trusted"], record["turn_evidence"]["conflicts"])
        self.assertEqual(record["launch_attempts"]["command_launch_attempts"], 1)
        self.assertEqual(record["completed_turns"]["count"], 1)
        self.assertEqual(record["process_status"], "completed")
        # Real counters: this turn's own usage, a session-cumulative cost and a
        # CLI turn counter of 2 that is not a call.
        self.assertEqual(record["model"]["usage"], {"input_tokens": 3678, "output_tokens": 54})
        self.assertEqual(record["turn_evidence"]["diagnostics"]["turn_counters"]["num_turns"], 2)
        snapshot = record["session_cost_snapshots"][0]
        self.assertEqual(snapshot["cumulative"]["cumulative_total_cost_usd"], 0.0629345)
        self.assertEqual(snapshot["completeness"], "unknown_at_turn_boundary")
        self.assertEqual(record["model"]["normalized_response_sha256"], digest(response))
        self.assertNotEqual(record["model"]["native_answer_sha256"],
                            record["model"]["normalized_response_sha256"])
        _, case = self.case()
        self.assertEqual(case["model_turns"]["launch_attempts"], 1)
        self.assertEqual(case["model_turns"]["completed_turns"], 1)
        self.assertEqual(case["reported_tokens"]["fully_known_calls"], 1)
        self.assertEqual(case["session_costs"][0]["cost_attribution"], "unknown")

    def test_the_real_adapter_keeps_a_paid_turn_whose_candidates_are_rejected(self):
        illegal = {"candidates": [dict(ANSWER["candidates"][0], id="x_not_a_helper")]}
        status, response, errors = self.run_real_cli(self.argv(), emitted(answered(illegal)))
        self.assertEqual(status, 1)
        self.assertEqual(response, b"")
        self.assertIn("Claude candidate generation failed", errors)
        # No response was returned, so no normalized response exists.
        self.assertFalse((self.artifacts / measured.RESPONSE_FILE).exists())
        record = self.task()
        # The adapter's real validation record carries no model or session, which
        # must not make this completed, paid turn untrusted.
        self.assertTrue(record["evidence_trusted"],
                        record.get("untrusted_evidence_reasons"))
        self.assertEqual(record["process_status"], "error")
        self.assertEqual(record["completed_turns"]["count"], 1)
        self.assertEqual(record["launch_attempts"]["command_launch_attempts"], 1)
        self.assertEqual([item["stage"] for item in record["rejections"]],
                         ["candidate_validation"])
        self.assertEqual(record["model"]["usage"], {"input_tokens": 3678, "output_tokens": 54})
        self.assertEqual(
            record["session_cost_snapshots"][0]["cumulative"]["cumulative_total_cost_usd"],
            0.0629345)
        _, case = self.case()
        self.assertEqual(case["model_turns"]["completed_turns"], 1)
        self.assertEqual(case["reported_tokens"]["fully_known_calls"], 1)

    def test_the_real_adapter_records_an_opus_5_5_turn_under_its_exact_request(self):
        envelope = emitted(answered(ANSWER, as_model(RESUMED, MODEL_5_5)))
        bound = digest(self.payload)
        status, response, errors = self.run_real_cli(
            self.argv(model=MODEL_5_5, bound_request_sha256=bound), envelope)
        self.assertEqual(status, 0, errors)
        self.assertEqual(json.loads(response)["model_id"], MODEL_5_5)
        record = self.task()
        self.assertTrue(record["evidence_trusted"], record["turn_evidence"]["conflicts"])
        self.assertEqual(record["qualifiers"]["requested_model"], MODEL_5_5)
        self.assertEqual(record["qualifiers"]["bound_request_sha256"], bound)
        self.assertEqual(record["model"]["request_sha256"], bound)
        self.assertEqual(record["completed_turns"]["count"], 1)
        completion = json.loads((self.artifacts / "completion.json").read_bytes())
        self.assertEqual(completion["requested_model"], MODEL_5_5)
        self.assertEqual(completion["session_cumulative"]["canonical_model"], MODEL_5_5)

    def test_an_opus_5_5_request_answered_by_another_model_counts_no_turn(self):
        # The unmodified recorded envelope is billed to claude-opus-5.
        status, response, errors = self.run_real_cli(
            self.argv(model=MODEL_5_5), emitted(answered(ANSWER)))
        self.assertEqual(status, 1)
        self.assertEqual(response, b"")
        self.assertIn("billed models", errors)
        self.assertFalse((self.artifacts / "completion.json").exists())
        rejection = json.loads((self.artifacts / "rejection.json").read_bytes())
        self.assertEqual(rejection["requested_model"], MODEL_5_5)
        record = self.task()
        self.assertEqual(record["completed_turns"]["count"], 0)
        self.assertEqual([item["stage"] for item in record["rejections"]], ["result_envelope"])
        self.assertFalse(record["model"]["usage_known"])

    def test_model_lookalikes_are_refused_before_any_record(self):
        for model in ("claude-opus-5.5", "opus", "claude-opus-5-5-latest"):
            with self.subTest(model=model), self.assertRaises(SystemExit):
                self.run_cli(self.argv(model=model), self.succeeding_stub())
        self.assertFalse(self.accounting_dir.exists())

    def test_an_evidence_resolver_failure_keeps_the_record_and_the_exception(self):
        recorder = accounting.recorder_for(self.accounting_dir, "attended_manual")
        meta = accounting.TaskMeta(backend="llm", purpose="generate_helper",
                                   case_id="m2-demo", arm="M2")

        def resolver():
            raise RuntimeError("resolver blew up")

        def failing_call():
            raise ValueError("the provider failed first")

        with self.assertRaisesRegex(ValueError, "the provider failed first"):
            accounting.record_model(recorder, failing_call, meta, evidence_dir=resolver)
        record = self.task()
        self.assertEqual(record["process_status"], "error")
        self.assertIn("the provider failed first", record["failure"])
        self.assertFalse(record["evidence_trusted"])
        self.assertTrue(any("resolver blew up" in reason
                            for reason in record["untrusted_evidence_reasons"]))
        self.assertIsNone(record["completed_turns"]["count"])
        self.assertGreaterEqual(record["intervals"][0]["seconds"], 0)
        # A read failure never falls back to a caller's own attestation.
        _, attested = accounting.record_model(
            recorder, lambda: SimpleNamespace(outcome="generated", stdout=b"{}"), meta,
            evidence_dir=resolver,
            launch_attestation={"source": "operator", "completed_turn": True})
        self.assertIsNone(attested["launch"]["count"])
        self.assertFalse(attested["evidence_trusted"])


class TurnEvidenceTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.payload = request_payload()

    def read(self, directory, **expected):
        base = {"model": MODEL, "effort": "high", "session_id": SESSION,
                "session_mode": "new", "task": HELPER_CANDIDATES,
                "request_sha256": digest(self.payload)}
        base.update(expected)
        return model_evidence.read_turn_evidence(directory, expected=base)

    def test_an_absent_directory_invents_nothing(self):
        evidence = self.read(self.root / "missing")
        self.assertFalse(evidence["evidence_trusted"])
        self.assertIn("provider artifact directory is absent", evidence["problems"])
        self.assertIsNone(evidence["attempts"]["command_launch_attempts"])
        self.assertIsNone(evidence["completed_turns"]["count"])
        self.assertIsNone(evidence["launch"]["count"])
        self.assertEqual(evidence["cost_snapshots"], [])
        self.assertFalse(evidence["model"]["usage_known"])

    def test_a_completed_turn_is_trusted_and_fully_described(self):
        directory = write_turn(self.root / "turn", self.payload, response=RESPONSE)
        evidence = self.read(directory)
        self.assertTrue(evidence["evidence_trusted"])
        self.assertEqual(evidence["conflicts"], [])
        self.assertEqual(evidence["problems"], [])
        self.assertEqual(evidence["attempts"]["command_launch_attempts"], 1)
        self.assertEqual(evidence["completed_turns"]["count"], 1)
        self.assertEqual(evidence["launch"]["count"], 1)
        self.assertIn("usable_completion_record", evidence["launch"]["basis"])
        self.assertEqual(evidence["model"]["task"], HELPER_CANDIDATES)
        self.assertEqual(evidence["model"]["request_sha256"], digest(self.payload))
        self.assertEqual(evidence["model"]["normalized_response_sha256"], digest(RESPONSE))
        self.assertEqual(evidence["model"]["native_answer_sha256"], digest(NATIVE_ANSWER))
        # The CLI counter is retained and is not any of the counts above.
        self.assertEqual(evidence["diagnostics"]["turn_counters"]["num_turns"], 2)
        self.assertEqual(evidence["diagnostics"]["cli_duration_ms"], 63868)

    def test_an_envelope_rejection_is_a_launch_without_a_completed_turn(self):
        directory = write_turn(self.root / "turn", self.payload,
                               completion=False, rejection=True)
        evidence = self.read(directory)
        self.assertEqual(evidence["attempts"]["command_launch_attempts"], 1)
        self.assertEqual(evidence["completed_turns"]["count"], 0)
        self.assertEqual(evidence["launch"]["count"], 1)
        self.assertEqual([item["stage"] for item in evidence["rejections"]],
                         ["result_envelope"])
        self.assertEqual(evidence["cost_snapshots"], [])
        self.assertTrue(evidence["evidence_trusted"])

    def test_a_validation_rejection_keeps_the_completed_turn(self):
        directory = write_turn(self.root / "turn", self.payload, validation=True)
        evidence = self.read(directory)
        self.assertEqual(evidence["completed_turns"]["count"], 1)
        self.assertEqual([item["stage"] for item in evidence["rejections"]],
                         ["candidate_validation"])
        self.assertEqual(len(evidence["cost_snapshots"]), 1)

    def test_each_identity_disagreement_is_a_conflict(self):
        directory = write_turn(self.root / "turn", self.payload)
        for field, value in (("model", "claude-other-9"), ("effort", "medium"),
                             ("session_id", "99999999-2222-4333-8444-555566667777"),
                             ("session_mode", "resume"),
                             ("task", "contract_candidates"),
                             ("request_sha256", "0" * 64)):
            with self.subTest(field=field):
                evidence = self.read(directory, **{field: value})
                self.assertFalse(evidence["evidence_trusted"])
                self.assertTrue(evidence["conflicts"])
                if field != "request_sha256":
                    # The completion itself disagrees, so it establishes nothing.
                    self.assertIsNone(evidence["completed_turns"]["count"])

    def test_absent_identity_in_the_record_is_a_conflict_not_a_pass(self):
        directory = self.root / "turn"
        write_turn(directory, self.payload)
        record = completion_record()
        record.pop("session_mode")
        (directory / "completion.json").write_bytes(json_bytes(record))
        evidence = self.read(directory)
        self.assertFalse(evidence["evidence_trusted"])
        self.assertTrue(any("absent" in conflict for conflict in evidence["conflicts"]))
        self.assertIsNone(evidence["completed_turns"]["count"])

    def test_duplicate_keys_and_non_finite_numbers_never_become_counts(self):
        directory = write_turn(self.root / "turn", self.payload)
        for name, raw in (
            ("duplicate_keys", b'{"completed_turn": true, "completed_turn": false}'),
            ("not_a_number", b'{"completed_turn": true, "command_launch_attempts": NaN}'),
        ):
            with self.subTest(case=name):
                (directory / "completion.json").write_bytes(raw)
                evidence = self.read(directory)
                self.assertFalse(evidence["evidence_trusted"])
                self.assertIsNone(evidence["completed_turns"]["count"])
                self.assertFalse(evidence["model"]["usage_known"])

    def test_a_declared_request_hash_must_be_met_by_a_present_file(self):
        directory = write_turn(self.root / "turn", self.payload)
        (directory / "request.json").unlink()
        evidence = self.read(directory)
        self.assertFalse(evidence["evidence_trusted"])
        self.assertTrue(any("request.json is absent" in conflict
                            for conflict in evidence["conflicts"]))
        self.assertIsNone(evidence["model"]["request_sha256"])
        # The reader still reports what the completion says; the recorder is the
        # layer that refuses to count it.
        self.assertEqual(evidence["completed_turns"]["count"], 1)

    def test_a_returned_response_must_be_persisted_and_identical(self):
        absent = write_turn(self.root / "no-response", self.payload)
        evidence = self.read(absent, response_sha256=digest(RESPONSE))
        self.assertFalse(evidence["evidence_trusted"])
        self.assertTrue(any("normalized-response.json is absent" in conflict
                            for conflict in evidence["conflicts"]))
        other = write_turn(self.root / "other-response", self.payload,
                           response=NATIVE_ANSWER)
        evidence = self.read(other, response_sha256=digest(RESPONSE))
        self.assertFalse(evidence["evidence_trusted"])
        self.assertTrue(any("does not hash to the returned response" in conflict
                            for conflict in evidence["conflicts"]))
        # A rejected turn returns nothing, so no response is required.
        rejected = write_turn(self.root / "rejected", self.payload, validation=True)
        self.assertTrue(self.read(rejected)["evidence_trusted"])

    def test_the_recorded_backend_must_be_this_adapter(self):
        for name, turn in (
            ("completion", {"backend_id": "some-other-cli"}),
            ("invocation", {"invocation_updates": {"backend_id": "some-other-cli"}}),
        ):
            with self.subTest(record=name):
                directory = write_turn(self.root / f"backend-{name}", self.payload, **turn)
                evidence = self.read(directory)
                self.assertFalse(evidence["evidence_trusted"])
                self.assertTrue(any("backend_id is not claude-cli" in problem
                                    for problem in evidence["problems"]))

    def test_exactly_one_launch_attempt_is_accepted(self):
        for index, attempts in enumerate((0, 2, True, "1", None)):
            with self.subTest(attempts=attempts):
                directory = write_turn(self.root / f"attempts-{index}", self.payload,
                                       launch_attempts=attempts)
                evidence = self.read(directory)
                self.assertIsNone(evidence["attempts"]["command_launch_attempts"])
                self.assertEqual(evidence["attempts"]["basis"], ["unusable_launch_record"])
                self.assertFalse(evidence["evidence_trusted"])

    def test_a_declared_attempt_without_output_is_not_a_launch(self):
        directory = write_turn(self.root / "turn", self.payload,
                               completion=False, stdout=None)
        evidence = self.read(directory)
        self.assertEqual(evidence["attempts"]["command_launch_attempts"], 1)
        self.assertIsNone(evidence["launch"]["count"])
        self.assertTrue(evidence["launch"]["uncertain"])
        self.assertEqual(evidence["launch"]["basis"], ["no_launch_evidence"])

    def test_the_summary_counts_turns_only_from_evidence(self):
        directory = self.root / "accounting"
        recorder = accounting.recorder_for(directory, "attended_manual")
        meta = accounting.TaskMeta(backend="llm", purpose="generate_helper",
                                   case_id="demo", arm="M2")
        expected = {"model": MODEL, "effort": "high", "session_id": SESSION,
                    "session_mode": "new", "task": HELPER_CANDIDATES}
        tasks = []
        for index in (1, 2):
            turn = write_turn(self.root / f"turn-{index}", self.payload)
            _, record = accounting.record_model(
                recorder, lambda: None, meta, evidence_dir=turn, evidence_expected=expected)
            tasks.append(record["task_id"])
        summary = accounting_summary.summarize(directory)
        case = summary["cases"][0]
        turns = case["model_turns"]
        self.assertEqual(turns["launch_attempts"], 2)
        self.assertEqual(turns["completed_turns"], 2)
        self.assertEqual(turns["attempts_unknown"], 0)
        # Two snapshots of one session, reported per task and never summed.
        session = case["session_costs"][0]
        self.assertEqual(session["snapshot_count"], 2)
        self.assertEqual(session["ordering"], "within_task_only")
        self.assertEqual(sorted(item["task_id"] for item in session["snapshots"]),
                         sorted(tasks))
        self.assertEqual(session["cost_attribution"], "unknown")
        self.assertIn("session_completeness_unknown", session["unknown_reasons"])
        self.assertIsNone(session["attributed_total_cost_usd"])
        self.assertNotIn("0.82", json.dumps(summary))


if __name__ == "__main__":
    unittest.main()
