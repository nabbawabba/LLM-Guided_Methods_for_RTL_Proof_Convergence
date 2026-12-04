"""Offline tests for the opt-in accounting recorder. No Jasper, no model, no commands."""

import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from civ import accounting


RUN_KWARGS = {
    "script": Path("/tmp/b0.tcl"), "label": "demo-B0", "timeout": 45, "jobs": 2,
    "workspace_root": "/shared", "queue_timeout": 90,
}


class AccountingTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.directory = self.root / "accounting"
        self.run_dir = self.root / "run"
        self.run_dir.mkdir()
        (self.run_dir / "manifest.json").write_text(json.dumps(
            {"run_id": "demo-run", "engine_jobs": 2, "queue_seconds": 0.4}))

    def recorder(self, execution_class="uninterrupted_automatic"):
        return accounting.recorder_for(self.directory, execution_class)

    def result(self, **updates):
        base = {
            "run_id": "demo-run", "run_dir": str(self.run_dir), "outcome": "completed",
            "returncode": 0, "error": None, "elapsed_seconds": 12.0,
            "sources_changed": False, "artifact_errors": [], "retained_slot": None,
            "events": [
                {"event": "proof_policy", "prove_time_limit": "30s", "engine_mode": "auto"},
                {"event": "property", "property": "chip.P", "query_kind": "initialized",
                 "time": "4.2s", "raw_reason": "proven"},
            ],
        }
        base.update(updates)
        return base

    def meta(self, **updates):
        fields = {"backend": "jasper", "purpose": "original_property", "case_id": "demo",
                  "arm": "B0", "targets": ("chip.P",)}
        fields.update(updates)
        return accounting.TaskMeta(**fields)

    def files(self, final=True):
        folder = self.directory / "tasks"
        if not folder.is_dir():
            return []
        return sorted(
            path for path in folder.iterdir()
            if path.name.endswith(".start.json") != final
        )

    def native(self, recorder, result=None, meta=None, **overrides):
        launched = self.result() if result is None else result
        kwargs = dict(RUN_KWARGS)
        kwargs.update(overrides)
        return accounting.record_native(
            recorder, lambda **_: launched, meta or self.meta(), **kwargs)[1]

    # --- activation ----------------------------------------------------------

    def test_a_disabled_recorder_passes_through_and_writes_nothing(self):
        calls = []

        def launch(**kwargs):
            calls.append(kwargs)
            return self.result()

        result, record = accounting.record_native(None, launch, self.meta(), **RUN_KWARGS)
        self.assertEqual(calls, [RUN_KWARGS])
        self.assertEqual(result["run_id"], "demo-run")
        self.assertIsNone(record)
        self.assertFalse(self.directory.exists())

    def test_accounting_needs_both_a_directory_and_an_execution_class(self):
        self.assertFalse(accounting.recorder_for().enabled)
        for arguments in ((self.directory, None), (None, "uninterrupted_automatic")):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                accounting.recorder_for(*arguments)
        with self.assertRaises(ValueError):
            accounting.recorder_for(self.directory, "fast")
        self.assertTrue(self.recorder().enabled)

    # --- one invocation, one span -------------------------------------------

    def test_one_invocation_is_one_task_with_one_measured_span(self):
        record = self.native(self.recorder())
        self.assertEqual(len(self.files()), 1)
        self.assertEqual(json.loads(self.files()[0].read_bytes()), record)
        start = json.loads(self.files(final=False)[0].read_bytes())
        self.assertEqual(start["state"], "started")
        self.assertNotIn("finish_utc", start)
        self.assertEqual(record["state"], "finished")
        self.assertEqual(record["primary_interval"], "wrapper_span")
        spans = {item["name"]: item for item in record["intervals"]}
        self.assertEqual(sorted(spans), ["queue_wait", "runner_elapsed", "wrapper_span"])
        self.assertGreaterEqual(spans["wrapper_span"]["seconds"], 0)
        self.assertEqual(spans["wrapper_span"]["overlaps"], [])
        # The runner's own timer starts later and the queue wait is inside it;
        # neither may be added to the wrapper span.
        self.assertEqual(spans["runner_elapsed"]["seconds"], 12.0)
        self.assertEqual(spans["runner_elapsed"]["overlaps"], ["wrapper_span"])
        self.assertEqual(spans["queue_wait"]["seconds"], 0.4)
        self.assertEqual(spans["queue_wait"]["overlaps"], ["wrapper_span", "runner_elapsed"])
        self.assertEqual(record["purpose"], "original_property")
        self.assertEqual(record["targets"], ["chip.P"])
        self.assertEqual(record["process_status"], "completed")
        self.assertTrue(record["evidence_usable"])

    def test_a_mixed_invocation_keeps_one_span_and_lists_its_operations(self):
        meta = self.meta(purpose="mixed", purpose_mix=("original_property", "cti"),
                         operations=("prove_original_target", "sst_step", "trace_export"))
        record = self.native(self.recorder(), meta=meta)
        self.assertEqual(record["purpose"], "mixed")
        self.assertEqual(record["purpose_mix"], ["original_property", "cti"])
        self.assertEqual(record["operations"],
                         ["prove_original_target", "sst_step", "trace_export"])
        self.assertEqual([item["name"] for item in record["intervals"]].count("wrapper_span"), 1)

    def test_several_targets_in_one_call_stay_one_task(self):
        meta = self.meta(targets=("chip.P", "chip.Q"))
        record = self.native(self.recorder(), meta=meta)
        self.assertEqual(record["targets"], ["chip.P", "chip.Q"])
        self.assertEqual(len(self.files()), 1)
        self.assertNotIn("per_target_seconds", record)

    def test_purpose_and_scope_are_explicit_caller_metadata(self):
        for broken in (
            {"purpose": "whatever"}, {"purpose": "prepare"}, {"backend": "wizard"},
            {"purpose": "mixed"}, {"purpose": "mixed", "purpose_mix": ("cti",)},
            {"purpose": "mixed", "purpose_mix": ("cti", "prepare")},
            {"purpose": "original_property", "purpose_mix": ("cti",)},
            {"case_id": "  "}, {"arm": ""}, {"attempt": 0}, {"attempt": True},
            # An empty group would be dropped silently when recorded.
            {"group_id": ""}, {"group_id": "   "}, {"group_id": 7},
        ):
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                self.meta(**broken)
        mixed = self.meta(purpose="mixed", purpose_mix=("cti", "replay"))
        self.assertEqual(mixed.purpose_mix, ("cti", "replay"))

    def test_launch_prerequisites_stay_apart_from_acceptance_dependencies(self):
        meta = self.meta(
            purpose="support_property",
            launch_requires=("pinned_sources", "run_slot"),
            accept_requires=("initialized_proof_of_exact_c",))
        record = self.native(self.recorder(), meta=meta)
        self.assertEqual(record["launch_requires"], ["pinned_sources", "run_slot"])
        self.assertEqual(record["accept_requires"], ["initialized_proof_of_exact_c"])

    # --- launch evidence -----------------------------------------------------

    def test_a_queue_timeout_is_a_known_absence_of_launch(self):
        record = self.native(self.recorder(), self.result(
            outcome="queue_timeout", returncode=None, error="waited 300s", events=[],
            elapsed_seconds=300.0))
        self.assertEqual(record["launch"]["count"], 0)
        self.assertEqual(record["launch"]["basis"], ["queue_timeout_before_launch"])
        self.assertFalse(record["launch"]["uncertain"])
        self.assertIs(record["slot"]["acquired"], False)
        self.assertEqual(record["process_status"], "not_launched")
        # The attempt still spent time, which stays recorded.
        self.assertIsNotNone(record["intervals"][0]["seconds"])
        self.assertFalse(record["evidence_usable"])

    def test_ambiguous_runner_failures_leave_the_launch_count_unknown(self):
        for outcome in ("cleanup_error", "runner_error", "interrupted"):
            with self.subTest(outcome=outcome):
                record = self.native(self.recorder(), self.result(
                    outcome=outcome, returncode=None, events=[], error="unclear"))
                self.assertIsNone(record["launch"]["count"])
                self.assertTrue(record["launch"]["uncertain"])
                self.assertEqual(record["launch"]["basis"],
                                 ["no_positive_or_negative_evidence"])
                self.assertIsNone(record["slot"]["acquired"])
                self.assertEqual(record["artifacts"]["run_dir"], str(self.run_dir))
                self.assertIsNotNone(record["artifacts"]["manifest_sha256"])

    def test_a_launch_is_counted_only_on_actual_evidence(self):
        cases = {
            "returncode_present": (self.result(outcome="cleanup_error", events=[]), None),
            "outcome_after_process_wait": (self.result(returncode=None), None),
            "native_events_present": (self.result(outcome="interrupted", returncode=None), None),
            "console_output_nonempty": (
                self.result(outcome="runner_error", returncode=None, events=[]), "console.log"),
            "script_completed_marker": (
                self.result(outcome="cleanup_error", returncode=None, events=[]),
                "script-completed"),
        }
        for basis, (result, artifact) in cases.items():
            with self.subTest(basis=basis):
                path = self.run_dir / artifact if artifact else None
                if path is not None:
                    path.write_text("output\n")
                record = self.native(self.recorder(), result)
                if path is not None:
                    path.unlink()
                self.assertEqual(record["launch"]["count"], 1)
                self.assertIn(basis, record["launch"]["basis"])
                self.assertIs(record["slot"]["acquired"], True)

    def test_unusable_evidence_is_still_spent_time(self):
        for updates, problem in (
            ({"outcome": "source_changed", "sources_changed": True}, "sources_changed"),
            ({"outcome": "artifact_error", "artifact_errors": ["truncated"]}, "artifact_errors"),
            ({"retained_slot": "/shared/slot"}, "retained_slot"),
        ):
            with self.subTest(problem=problem):
                record = self.native(self.recorder(), self.result(**updates))
                self.assertFalse(record["evidence_usable"])
                self.assertIn(problem, record["evidence_problems"])
                self.assertEqual(record["launch"]["count"], 1)
                self.assertIsNotNone(record["intervals"][0]["seconds"])

    # --- configuration -------------------------------------------------------

    def test_requested_and_reported_configuration_stay_separate(self):
        record = self.native(self.recorder())
        requested = record["requested"]
        self.assertEqual(requested["job_limit_requested"], 2)
        self.assertEqual(requested["tcl_settings"],
                         ["set_proofgrid_max_jobs", "set_proofgrid_max_local_jobs"])
        self.assertEqual(requested["job_limit_policy_range"], [1, 2])
        self.assertFalse(requested["clamped"])
        self.assertEqual(requested["manifest_engine_jobs"], 2)
        applied = record["applied"]
        self.assertEqual(applied["engine_mode"], "auto")
        self.assertEqual(applied["prove_time_limit"], "30s")
        self.assertEqual(applied["source"], "native_proof_policy_event")
        # No native script reports a proofgrid readback, so this stays unverified.
        self.assertIsNone(applied["job_limit"])
        self.assertEqual(applied["job_limit_evidence"], "unverified_no_readback")

    def test_a_successful_launch_is_not_evidence_of_applied_configuration(self):
        record = self.native(self.recorder(), self.result(events=[]))
        self.assertEqual(record["launch"]["count"], 1)
        self.assertEqual(record["applied"]["source"], "unavailable")
        self.assertIsNone(record["applied"]["engine_mode"])
        self.assertIsNone(record["applied"]["prove_time_limit"])
        self.assertIsNone(record["applied"]["job_limit"])
        policy = {"event": "proof_policy", "prove_time_limit": "30s", "engine_mode": "auto"}
        twice = self.native(self.recorder(), self.result(events=[policy, policy]))
        self.assertEqual(twice["applied"]["proof_policy_events"], 2)
        self.assertEqual(twice["applied"]["source"], "unavailable")

    def test_native_property_times_stay_raw_diagnostics(self):
        record = self.native(self.recorder())
        self.assertEqual(record["diagnostics"]["native_property_times"], [
            {"property": "chip.P", "query_kind": "initialized", "time": "4.2s",
             "raw_reason": "proven"},
        ])
        self.assertNotIn("native_property_time",
                         [item["name"] for item in record["intervals"]])

    def test_the_task_reports_raw_query_fields_and_no_verdict(self):
        record = self.native(self.recorder())
        self.assertEqual(record["diagnostics"]["property_outcomes"], [
            {"property": "chip.P", "query_kind": "initialized", "raw_reason": "proven",
             "time": "4.2s"},
        ])
        # The verdict belongs to the controller summary, which the envelope
        # references; this immutable record never claims one.
        self.assertIsNone(record["proof_outcome"])
        self.assertEqual(record["proof_outcome_evidence"]["authority"],
                         "controller_experiment_summary")
        self.assertNotIn("proof_outcome_source", record)

    def test_a_setup_failure_before_any_launch_is_still_recorded_as_spent(self):
        recorder = self.recorder()

        def launch(**_kwargs):
            raise ValueError("Initial policy permits 1 or 2 engine jobs per run")

        with self.assertRaises(ValueError):
            accounting.record_native(recorder, launch, self.meta(), **dict(RUN_KWARGS, jobs=7))
        record = json.loads(self.files()[0].read_bytes())
        self.assertEqual(record["process_status"], "error")
        self.assertEqual(record["failure_stage"], "before_runner_result")
        self.assertIsNone(record["launch"]["count"])
        self.assertGreaterEqual(record["intervals"][0]["seconds"], 0)
        self.assertEqual(record["requested"]["job_limit_requested"], 7)
        self.assertEqual(record["applied"]["job_limit_evidence"], "unverified_no_readback")

    # --- publication and interruption ---------------------------------------

    def test_start_evidence_survives_an_interrupted_task(self):
        recorder = self.recorder("attended_manual")

        def launch(**_kwargs):
            raise KeyboardInterrupt("operator stopped the run")

        with self.assertRaises(KeyboardInterrupt):
            accounting.record_native(recorder, launch, self.meta(), **RUN_KWARGS)
        start = json.loads(self.files(final=False)[0].read_bytes())
        self.assertEqual(start["state"], "started")
        final = json.loads(self.files()[0].read_bytes())
        self.assertEqual(final["process_status"], "cancelled")
        self.assertIn("KeyboardInterrupt", final["failure"])
        self.assertIsNone(final["launch"]["count"])
        self.assertEqual(final["launch"]["basis"], ["no_runner_result"])
        self.assertEqual(final["artifacts"], {})
        self.assertFalse(final["evidence_usable"])

    def test_a_published_record_is_never_replaced(self):
        recorder = self.recorder()
        path = recorder.path("tasks", "a" * 32, True)
        accounting.publish(path, {"first": True})
        with self.assertRaisesRegex(ValueError, "Refusing to republish"):
            accounting.publish(path, {"second": True})
        self.assertEqual(json.loads(path.read_bytes()), {"first": True})
        # No partial or temporary file is left behind.
        self.assertEqual([item.name for item in path.parent.iterdir()], [path.name])

    def test_each_task_owns_its_files_with_no_shared_counter(self):
        recorder = self.recorder()
        first = self.native(recorder)
        second = self.native(recorder)
        self.assertNotEqual(first["task_id"], second["task_id"])
        self.assertEqual(len(first["task_id"]), 32)
        self.assertEqual(len(self.files()), 2)
        self.assertEqual(len(self.files(final=False)), 2)
        self.assertEqual(sorted(item.name for item in self.directory.iterdir()),
                         ["experiments", "tasks"])

    # --- envelope ------------------------------------------------------------

    def begin(self, recorder, **updates):
        fields = {
            "case_id": "demo", "arm": "B0", "targets": ("chip.P",),
            "execution_mode": "serial", "resource_policy": {"job_limit_requested": 2},
            "provenance": {"source_sha256": "a" * 64, "environment_sha256": "b" * 64},
            "settings": {"engine_jobs": 2},
        }
        fields.update(updates)
        return accounting.Experiment.begin(recorder, **fields)

    def test_the_envelope_owns_case_latency_and_declared_pauses(self):
        recorder = self.recorder("attended_manual")
        experiment = self.begin(recorder)
        experiment.mark("pause_begin", note="waiting for the operator")
        experiment.mark("pause_end")
        record = experiment.finish(outcome="completed", case_verdict="proven",
                                   evidence_usable=True,
                                   completion_route="b0_single_native_attempt")
        self.assertEqual(record["execution_class"], "attended_manual")
        self.assertEqual(record["case_latency_status"], "measured")
        self.assertGreaterEqual(record["case_latency_seconds"], 0)
        self.assertIsNotNone(record["declared_pause_seconds"])
        self.assertEqual([item["marker"] for item in record["markers"]],
                         ["pause_begin", "pause_end"])
        self.assertEqual(record["source_sha256"], "a" * 64)
        self.assertEqual(record["case_verdict"], "proven")
        self.assertEqual(record["unmatched_pause_markers"], 0)
        published = json.loads(
            recorder.path("experiments", record["experiment_id"], True).read_bytes())
        self.assertEqual(published, record)
        with self.assertRaises(ValueError):
            experiment.finish(outcome="completed")

    def test_markers_are_published_immediately_in_their_own_files(self):
        recorder = self.recorder("attended_manual")
        experiment = self.begin(recorder)
        experiment.mark("pause_begin")
        # The marker is evidence on disk before the envelope is ever finished.
        files = sorted((self.directory / "experiments").glob("*.marker.json"))
        self.assertEqual(len(files), 1)
        marker = json.loads(files[0].read_bytes())
        self.assertEqual(marker["kind"], "marker")
        self.assertEqual(marker["marker"], "pause_begin")
        self.assertEqual(marker["experiment_id"], experiment.experiment_id)
        self.assertTrue(files[0].name.startswith(experiment.experiment_id + "."))
        record = experiment.finish(outcome="completed")
        self.assertEqual(record["unmatched_pause_markers"], 1)
        self.assertIsNone(record["declared_pause_seconds"])

    def test_the_envelope_records_the_implementation_that_produced_it(self):
        record = self.begin(self.recorder()).finish(outcome="completed")
        implementation = record["implementation"]
        self.assertEqual(
            sorted(implementation["modules"]),
            ["civ.accounting", "civ.accounting_summary", "civ.bh_accounting",
             "civ.claude_provider", "civ.experiments", "civ.gate", "civ.generation",
             "civ.gray_contract_accounting", "civ.helper_flow", "civ.m2_accounting",
             "civ.measured_claude_provider", "civ.model_evidence", "civ.runner",
             "civ.shared_gray_m2"],
        )
        for name, entry in implementation["modules"].items():
            with self.subTest(module=name):
                self.assertRegex(entry["sha256"], r"\A[0-9a-f]{64}\Z")
        repository = implementation["repository"]
        self.assertEqual(sorted(repository),
                         ["available", "commit", "dirty", "worktree_status"])
        if repository["available"]:
            self.assertIsInstance(repository["commit"], str)
            self.assertIsInstance(repository["dirty"], bool)
        else:
            # Never a fabricated clean commit when no repository is available.
            self.assertIsNone(repository["commit"])
            self.assertIsNone(repository["dirty"])
        # The benchmark source hashes stay separate from the code identity.
        self.assertEqual(record["source_sha256"], "a" * 64)

    def test_pauses_are_never_inferred_from_a_gap(self):
        recorder = self.recorder()
        quiet = self.begin(recorder).finish(outcome="completed")
        self.assertIsNone(quiet["declared_pause_seconds"])
        self.assertEqual(quiet["markers"], [])
        dangling = self.begin(recorder)
        dangling.mark("pause_begin")
        unfinished = dangling.finish(outcome="completed")
        self.assertIsNone(unfinished["declared_pause_seconds"])
        with self.assertRaises(ValueError):
            self.begin(recorder).mark("idle")

    def test_an_incomplete_envelope_reports_unknown_latency(self):
        record = self.begin(self.recorder()).finish(outcome="incomplete")
        self.assertIsNone(record["case_latency_seconds"])
        self.assertEqual(record["case_latency_status"], "incomplete")

    def test_the_envelope_registers_task_identity_without_summing_spans(self):
        recorder = self.recorder()
        experiment = self.begin(recorder)
        accounting.record_native(recorder, lambda **_: self.result(), self.meta(),
                                 experiment=experiment, **RUN_KWARGS)
        accounting.record_native(recorder, lambda **_: self.result(), self.meta(),
                                 experiment=experiment, **RUN_KWARGS)
        record = experiment.finish(outcome="completed")
        self.assertEqual(len(record["tasks"]), 2)
        self.assertEqual({entry["purpose"] for entry in record["tasks"]},
                         {"original_property"})
        self.assertEqual({entry["launch_count"] for entry in record["tasks"]}, {1})
        self.assertNotIn("seconds", json.dumps(record["tasks"]))
        self.assertNotIn("accumulated", json.dumps(record))

    # --- model boundary ------------------------------------------------------

    def provider_result(self, **updates):
        fields = {
            "request": SimpleNamespace(payload=b'{"request": true}'),
            "stdout": b'{"candidates": []}', "backend_id": "claude-cli",
            "model_id": "claude-opus-5", "outcome": "generated", "error": None,
            "elapsed_seconds": 2.0, "usage": (("input_tokens", 10), ("output_tokens", 4)),
        }
        fields.update(updates)
        return SimpleNamespace(**fields)

    def model_meta(self, **updates):
        fields = {"backend": "llm", "purpose": "generate_local_guarantees",
                  "case_id": "demo", "arm": "M2", "role_scope": "provider"}
        fields.update(updates)
        return accounting.TaskMeta(**fields)

    def test_the_model_wrapper_records_reported_usage_and_raw_session_cost(self):
        recorder = self.recorder()
        provider = self.provider_result()
        snapshot = {"session_id": "s-1", "cumulative_total_cost_usd": 0.5,
                    "dedicated_session": True, "session_complete": True}
        outcome, record = accounting.record_model(
            recorder, lambda: provider, self.model_meta(),
            session={"session_id": "s-1", "session_mode": "new"},
            cli_duration_seconds=1.25, cost_snapshots=(snapshot,))
        self.assertIs(outcome, provider)
        self.assertEqual(record["purpose"], "generate_local_guarantees")
        self.assertEqual(record["model"]["usage"], {"input_tokens": 10, "output_tokens": 4})
        self.assertTrue(record["model"]["usage_known"])
        self.assertEqual(record["model"]["request_sha256"],
                         hashlib.sha256(b'{"request": true}').hexdigest())
        self.assertEqual(record["model"]["response_sha256"],
                         hashlib.sha256(b'{"candidates": []}').hexdigest())
        spans = {item["name"]: item for item in record["intervals"]}
        self.assertGreaterEqual(spans["wrapper_span"]["seconds"], 0)
        self.assertEqual(spans["adapter_reported_elapsed"]["seconds"], 2.0)
        # A CLI duration is its own turn, not the controller's whole call.
        self.assertEqual(spans["model_cli_duration"]["seconds"], 1.25)
        self.assertEqual(spans["model_cli_duration"]["overlaps"], ["wrapper_span"])
        self.assertIn("CLI", spans["model_cli_duration"]["includes"])
        self.assertEqual(record["session_cost_snapshots"], [snapshot])
        self.assertNotIn("per_call_cost", json.dumps(record))
        self.assertEqual(record["model_session"]["session_id"], "s-1")
        # Returning a result is an attempt, not evidence that a model ran.
        self.assertTrue(record["invocation_attempted"])
        self.assertIsNone(record["launch"]["count"])
        self.assertTrue(record["launch"]["uncertain"])
        self.assertEqual(record["launch"]["basis"], ["provider_result_returned"])
        self.assertEqual(record["process_status"], "completed")

    def test_a_model_launch_is_counted_only_on_an_explicit_attestation(self):
        recorder = self.recorder()
        _, record = accounting.record_model(
            recorder, lambda: self.provider_result(), self.model_meta(),
            launch_attestation={"source": "provider_artifact_dir", "completed_turn": True,
                                "path": "/tmp/model-native-01"})
        self.assertEqual(record["launch"]["count"], 1)
        self.assertFalse(record["launch"]["uncertain"])
        self.assertEqual(record["launch"]["basis"], ["caller_attestation:provider_artifact_dir"])
        self.assertEqual(record["launch"]["attestation"]["path"], "/tmp/model-native-01")
        for attestation in ({"source": "x", "completed_turn": False},
                            {"source": "x", "completed_turn": "yes"}, {"source": "x"}):
            with self.subTest(attestation=attestation):
                _, weak = accounting.record_model(
                    recorder, lambda: self.provider_result(), self.model_meta(),
                    launch_attestation=attestation)
                self.assertIsNone(weak["launch"]["count"])

    def test_a_refused_provider_result_is_not_a_completed_model_turn(self):
        recorder = self.recorder()
        for outcome, status in (("invalid_response", "error"), ("generated", "completed"),
                                (None, "incomplete")):
            with self.subTest(outcome=outcome):
                _, record = accounting.record_model(
                    recorder, lambda: self.provider_result(outcome=outcome, usage=None),
                    self.model_meta())
                self.assertEqual(record["process_status"], status)
                self.assertEqual(record["model"]["outcome"], outcome)
                self.assertIsNone(record["launch"]["count"])

    def test_unknown_model_usage_is_unknown_and_not_zero(self):
        recorder = self.recorder()
        _, record = accounting.record_model(
            recorder, lambda: self.provider_result(usage=None), self.model_meta())
        self.assertIsNone(record["model"]["usage"])
        self.assertFalse(record["model"]["usage_known"])
        self.assertNotIn("model_cli_duration",
                         [item["name"] for item in record["intervals"]])

    def test_a_failed_model_call_keeps_its_evidence(self):
        recorder = self.recorder()

        def call():
            raise ValueError("refused candidate batch")

        with self.assertRaises(ValueError):
            accounting.record_model(recorder, call, self.model_meta())
        final = json.loads(self.files()[0].read_bytes())
        self.assertEqual(final["process_status"], "error")
        self.assertIn("refused candidate batch", final["failure"])
        self.assertIsNone(final["launch"]["count"])
        self.assertFalse(final["model"]["usage_known"])

    def test_each_wrapper_refuses_the_other_backend(self):
        recorder = self.recorder()
        with self.assertRaises(ValueError):
            accounting.record_native(recorder, lambda **_: self.result(), self.model_meta(),
                                     **RUN_KWARGS)
        with self.assertRaises(ValueError):
            accounting.record_model(recorder, lambda: None, self.meta())


if __name__ == "__main__":
    unittest.main()
