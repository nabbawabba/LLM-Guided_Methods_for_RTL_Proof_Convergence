"""Offline tests for the opt-in BH per-call accounting hook.

No Jasper and no model: `runner.run` is replaced by a stub returning the shape
the real runner returns, and the snapshot check is bypassed so these tests
exercise the hook rather than proof-context verification.
"""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

from civ import accounting, accounting_summary, bh_accounting, helper_flow, shared_gray_global
from civ.generation import Candidate, digest


CASE = {"rtl": "rtl.sv", "top": "m2_connected", "target": "P", "clock": "clk", "reset": "rst"}
TARGET = "m2_connected.P"
CASE_ID = "shared_gray_m2_connected"
SOURCE = digest(b"module m2_connected; endmodule\n")


def candidate(name, expression="q != 7"):
    return Candidate(name, expression, "because the reset and both branches keep it", ("q",))


class BHAccountingTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.job = self.root / "job"
        self.job.mkdir()
        (self.job / "rtl.sv").write_bytes(b"module m2_connected; endmodule\n")
        self.accounting_dir = self.root / "accounting"
        self.runs = 0

    # --- helpers -------------------------------------------------------------

    def flow(self, *, group_id="bh-run-1", case_id=CASE_ID, accounting_on=True, factory=None):
        recorder = None
        if accounting_on:
            recorder = accounting.recorder_for(self.accounting_dir, "attended_manual")
            factory = factory or bh_accounting.task_factory(case_id, group_id)
        flow = helper_flow.Flow(self.job, str(self.root), recorder=recorder,
                                task_factory=factory if accounting_on else None)
        flow.state = {
            "schema_version": 1, "stage": "running", "round": 0, "mode": "normal",
            "context": {"case": CASE, "source_sha256": SOURCE,
                        "workspace_root": str(self.root), "support_files": {},
                        "environment": "embedded_assumes_positive_reset_expression",
                        "scope": "connected_unbounded_initialized"},
            "context_sha256": "c" * 64, "queries": [], "attempts": [], "admitted_helpers": [],
        }
        return flow

    def native(self, **updates):
        """One distinct native run, as separate invocations really are."""
        self.runs += 1
        run_id = f"bh-run-{self.runs}"
        run_dir = self.root / run_id
        run_dir.mkdir()
        (run_dir / "manifest.json").write_text(json.dumps(
            {"run_id": run_id, "engine_jobs": 1, "queue_seconds": 0.2,
             "watchdog_seconds": 35, "queue_timeout_seconds": 300}))
        result = {
            "run_id": run_id, "run_dir": str(run_dir), "outcome": "completed",
            "returncode": 0, "error": None, "elapsed_seconds": 3.5,
            "sources_changed": False, "artifact_errors": [], "retained_slot": None,
            "events": [{"event": "property", "property": TARGET, "query_kind": "initialized",
                        "status": "proven", "raw_reason": "proven", "time": "1.2s"}],
        }
        result.update(updates)
        return result

    def run_query(self, flow, phase, candidates=(), result=None):
        captured = {}

        def fake_run(**kwargs):
            captured.update(kwargs)
            return self.native() if result is None else result

        with patch.object(helper_flow.Flow, "check_snapshot", lambda self: b""), \
                patch.object(helper_flow.runner, "run", fake_run):
            returned = flow.query(phase, candidates)
        return captured, returned

    def tasks(self):
        folder = self.accounting_dir / "tasks"
        if not folder.is_dir():
            return []
        records = [json.loads(path.read_bytes()) for path in folder.iterdir()
                   if not path.name.endswith(".start.json")]
        return sorted(records, key=lambda record: record["attempt"])

    def by_phase(self):
        return {record["qualifiers"]["phase"]: record for record in self.tasks()}

    # --- the unmeasured path stays the old path ------------------------------

    def test_the_unmeasured_flow_calls_the_runner_exactly_as_before(self):
        flow = self.flow(accounting_on=False)
        with patch.object(accounting, "record_native") as recorded:
            captured, result = self.run_query(flow, "initial")
        recorded.assert_not_called()
        self.assertEqual(sorted(captured),
                         ["jobs", "label", "queue_timeout", "script", "timeout",
                          "workspace_root"])
        self.assertEqual(captured["label"], "helper-flow-initial")
        self.assertEqual(captured["jobs"], 1)
        self.assertEqual(captured["timeout"], 35)
        self.assertEqual(captured["queue_timeout"], 300)
        self.assertEqual(captured["workspace_root"], str(self.root))
        self.assertEqual(result["run_id"], "bh-run-1")
        self.assertFalse(self.accounting_dir.exists())

    def test_accounting_adds_nothing_to_the_proof_state_or_evidence(self):
        measured = self.flow()
        self.run_query(measured, "initial")
        state = (self.job / "state.json").read_text(encoding="utf-8")
        record = json.loads(Path(measured.state["queries"][0]["record"]).read_bytes())
        self.assertEqual(measured.state["queries"][0]["run_id"], "bh-run-1")
        self.assertEqual(record["phase"], "initial")
        self.assertEqual(record["context_sha256"], "c" * 64)
        # The proof state and its native evidence carry no accounting field.
        for leaked in ("task_id", "group_id", "accounting", "wrapper_span", "execution_class"):
            with self.subTest(field=leaked):
                self.assertNotIn(leaked, state)
                self.assertNotIn(leaked, json.dumps(record))

    # --- declared phase semantics -------------------------------------------

    def test_each_phase_declares_the_operations_its_script_performs(self):
        flow = self.flow()
        helper = candidate("h_q")
        self.run_query(flow, "initial")
        self.run_query(flow, "sst")
        flow.state["round"] = 1
        self.run_query(flow, "candidate", (helper,))
        self.run_query(flow, "sst", (helper,))
        self.run_query(flow, "final", (helper,))
        tasks = self.tasks()
        self.assertEqual([record["qualifiers"]["phase"] for record in tasks],
                         ["initial", "sst", "candidate", "sst", "final"])
        initial, pure_sst, cand, mixed_sst, final = tasks
        self.assertEqual((initial["purpose"], initial["purpose_mix"]),
                         ("original_property", []))
        self.assertEqual(initial["operations"], ["prove_original_target_initialized"])
        # With no admitted helper the step query is purely a CTI query.
        self.assertEqual((pure_sst["purpose"], pure_sst["purpose_mix"]), ("cti", []))
        self.assertEqual(pure_sst["operations"],
                         ["sst_step_on_original_target", "export_sst_trace_if_one_is_tagged"])
        self.assertEqual((cand["purpose"], cand["purpose_mix"]), ("support_property", []))
        self.assertEqual(cand["targets"], ["h_q"])
        # With one admitted helper the same call reproves and registers it first.
        self.assertEqual(mixed_sst["purpose"], "mixed")
        self.assertEqual(mixed_sst["purpose_mix"], ["cti", "support_property"])
        self.assertEqual(mixed_sst["operations"],
                         ["reprove_admitted_helper_independently",
                          "register_helper_if_its_reprove_succeeded",
                          "sst_step_on_original_target", "export_sst_trace_if_one_is_tagged"])
        self.assertEqual(final["purpose"], "mixed")
        self.assertEqual(final["purpose_mix"], ["original_property", "support_property"])
        self.assertEqual(final["operations"][-1],
                         "prove_original_target_if_any_helper_was_registered")
        for record in tasks:
            with self.subTest(phase=record["qualifiers"]["phase"]):
                spans = [item for item in record["intervals"]
                         if item["name"] == "wrapper_span"]
                self.assertEqual(len(spans), 1)
                self.assertEqual(record["primary_interval"], "wrapper_span")
                self.assertGreaterEqual(spans[0]["seconds"], 0)

    def test_each_operation_keeps_its_own_target_identity(self):
        flow = self.flow()
        flow.state["round"] = 1
        self.run_query(flow, "sst", (candidate("h_q"),))
        record = self.tasks()[0]
        self.assertEqual(record["targets"], [TARGET])
        roles = {(item["operation"], item["target"], item["role"])
                 for item in record["qualifiers"]["operation_targets"]}
        self.assertIn(("reprove_admitted_helper_independently", "h_q", "support_property"), roles)
        self.assertIn(("register_helper_if_its_reprove_succeeded", "h_q", "support_property"),
                      roles)
        self.assertIn(("sst_step_on_original_target", TARGET, "cti"), roles)
        # A helper proof is never reported as a result about the original target.
        self.assertNotIn(("sst_step_on_original_target", "h_q", "cti"), roles)

    def test_the_operation_list_is_a_declared_plan_and_not_an_outcome(self):
        flow = self.flow()
        flow.state["round"] = 1
        self.run_query(flow, "final", (candidate("h_q"),))
        record = self.tasks()[0]
        qualifiers = record["qualifiers"]
        self.assertEqual(qualifiers["operations_basis"],
                         bh_accounting.OPERATIONS_BASIS)
        self.assertEqual(qualifiers["operations_note"], bh_accounting.OPERATIONS_NOTE)
        # Every conditional step names its condition, so the record never claims
        # that a helper was registered or that the guarded query ran.
        for conditional in ("register_helper_if_its_reprove_succeeded",
                            "prove_original_target_if_any_helper_was_registered"):
            self.assertIn(conditional, record["operations"])
        self.assertNotIn("register_reproved_helper", record["operations"])
        # The native events stay the outcome authority.
        self.assertIsNone(record["proof_outcome"])
        self.assertEqual(record["proof_outcome_evidence"]["authority"],
                         "controller_experiment_summary")

    def test_candidate_calls_keep_their_identity_and_call_order(self):
        flow = self.flow()
        flow.state["round"] = 1
        self.run_query(flow, "candidate", (candidate("h_a"),))
        self.run_query(flow, "candidate", (candidate("h_b"),))
        tasks = self.tasks()
        self.assertEqual([record["attempt"] for record in tasks], [1, 2])
        self.assertEqual([record["qualifiers"]["candidate_ids"] for record in tasks],
                         [["h_a"], ["h_b"]])
        self.assertEqual([record["targets"] for record in tasks], [["h_a"], ["h_b"]])
        self.assertEqual([record["iteration"] for record in tasks], [1, 1])

    def test_the_initial_call_claims_no_search_round(self):
        self.run_query(self.flow(), "initial")
        record = self.tasks()[0]
        self.assertIsNone(record["iteration"])
        self.assertIsNone(record["qualifiers"]["round"])
        self.assertEqual(record["attempt"], 1)

    def test_an_unknown_phase_is_refused_and_never_guessed(self):
        with self.assertRaisesRegex(ValueError, "Unknown BH proof phase"):
            bh_accounting.phase_semantics("recheck", (), TARGET)
        flow = self.flow()
        with patch.object(helper_flow.Flow, "check_snapshot", lambda self: b""), \
                patch.object(helper_flow.runner, "run") as run:
            with self.assertRaises(ValueError):
                flow.query("recheck")
        run.assert_not_called()
        self.assertEqual(self.tasks(), [])

    def test_invalid_metadata_is_refused_before_the_native_launch(self):
        for broken in ("", "   ", None):
            with self.subTest(group_id=broken), self.assertRaises(ValueError):
                bh_accounting.task_factory(CASE_ID, broken)
        with self.assertRaises(ValueError):
            bh_accounting.task_factory("", "run-1")
        flow = self.flow(factory=lambda **kwargs: "not a task")
        with patch.object(helper_flow.Flow, "check_snapshot", lambda self: b""), \
                patch.object(helper_flow.runner, "run") as run:
            with self.assertRaisesRegex(ValueError, "must return a Jasper TaskMeta"):
                flow.query("initial")
        run.assert_not_called()
        self.assertEqual(self.tasks(), [])

    # --- failures ------------------------------------------------------------

    def test_failed_and_queued_calls_keep_their_spent_time(self):
        flow = self.flow()
        self.run_query(flow, "initial", result=self.native(
            outcome="queue_timeout", returncode=None, events=[], error="waited 300s",
            elapsed_seconds=300.0))
        self.run_query(flow, "initial", result=self.native(
            outcome="watchdog_timeout", returncode=None))
        queued, timed_out = self.tasks()
        self.assertEqual(queued["process_status"], "not_launched")
        self.assertEqual(queued["launch"]["count"], 0)
        self.assertGreaterEqual(queued["intervals"][0]["seconds"], 0)
        self.assertEqual(timed_out["process_status"], "timeout")
        self.assertEqual(timed_out["launch"]["count"], 1)
        self.assertGreaterEqual(timed_out["intervals"][0]["seconds"], 0)

    # --- run groups ----------------------------------------------------------

    def test_start_and_resume_are_two_processes_in_one_declared_group(self):
        first = self.flow(group_id="run-7")
        self.run_query(first, "initial")
        # A resume is a different process that reloaded the same state.
        second = self.flow(group_id="run-7")
        second.state["queries"] = list(first.state["queries"])
        second.state["round"] = 1
        self.run_query(second, "candidate", (candidate("h_q"),))
        summary = accounting_summary.summarize(self.accounting_dir)
        self.assertEqual(len(summary["cases"]), 1)
        case = summary["cases"][0]
        self.assertEqual(case["group_id"], "run-7")
        self.assertEqual(case["grouping"], "standalone_tasks_by_case_arm_and_declared_group")
        self.assertEqual((case["case_id"], case["arm"]), (CASE_ID, "BH"))
        self.assertIsNone(case["experiment_id"])
        self.assertIsNone(case["case_latency_seconds"])
        self.assertEqual(case["case_latency_status"], accounting_summary.UNKNOWN_LATENCY)
        self.assertEqual(case["task_count"], 2)
        self.assertEqual(case["accumulated_task_time"]["jasper"]["evidenced_calls"], 2)
        self.assertEqual([record["attempt"] for record in self.tasks()], [1, 2])
        # No envelope is invented for the flow.
        self.assertEqual(summary["counts"]["experiments"], 0)
        self.assertEqual(list((self.accounting_dir / "experiments").iterdir()), [])
        self.assertIn("not a proof certificate", summary["definitions"]["run_groups"])

    def test_separate_groups_and_separate_cases_never_merge(self):
        self.run_query(self.flow(group_id="run-a"), "initial")
        self.run_query(self.flow(group_id="run-b"), "initial")
        self.run_query(self.flow(group_id="run-a", case_id="other_case"), "initial")
        summary = accounting_summary.summarize(self.accounting_dir)
        self.assertEqual(
            sorted((case["case_id"], case["group_id"]) for case in summary["cases"]),
            [("other_case", "run-a"), (CASE_ID, "run-a"), (CASE_ID, "run-b")],
        )
        for case in summary["cases"]:
            with self.subTest(case=(case["case_id"], case["group_id"])):
                self.assertEqual(case["task_count"], 1)

    def test_an_ungrouped_record_keeps_the_legacy_grouping_and_stays_apart(self):
        self.run_query(self.flow(group_id="run-a"), "initial")
        recorder = accounting.recorder_for(self.accounting_dir, "attended_manual")
        meta = accounting.TaskMeta(backend="jasper", purpose="original_property",
                                   case_id=CASE_ID, arm="BH")
        accounting.record_native(recorder, lambda **kwargs: self.native(), meta,
                                 script=self.job / "run.tcl", label="legacy", timeout=35,
                                 jobs=1, workspace_root=str(self.root), queue_timeout=300)
        summary = accounting_summary.summarize(self.accounting_dir)
        labels = {case["grouping"]: case for case in summary["cases"]}
        self.assertEqual(sorted(labels), ["standalone_tasks_by_case_and_arm_ungrouped",
                                          "standalone_tasks_by_case_arm_and_declared_group"])
        self.assertIsNone(labels["standalone_tasks_by_case_and_arm_ungrouped"]["group_id"])
        for case in summary["cases"]:
            self.assertEqual(case["task_count"], 1)

    def test_a_group_with_only_incomplete_or_untrusted_records_keeps_its_identity(self):
        recorder = accounting.recorder_for(self.accounting_dir, "attended_manual")
        started = uuid.uuid4().hex
        recorder.write_start("tasks", started, {
            "schema_version": 1, "kind": "task", "task_id": started, "state": "started",
            "backend": "jasper", "purpose": "original_property", "case_id": CASE_ID,
            "arm": "BH", "group_id": "run-9", "start_utc": "2026-11-18T00:00:00+00:00",
        })
        broken = uuid.uuid4().hex
        recorder.write_final("tasks", broken, {
            "schema_version": 1, "kind": "task", "task_id": broken, "state": "finished",
            "backend": "wizard", "purpose": "original_property", "case_id": CASE_ID,
            "arm": "BH", "group_id": "run-9", "leaf": True, "attempt": 1,
            "process_status": "completed", "primary_interval": "wrapper_span",
            "intervals": [{"name": "wrapper_span", "seconds": 1.0}],
            "launch": {"count": 1, "uncertain": False, "basis": ["returncode_present"]},
        })
        summary = accounting_summary.summarize(self.accounting_dir)
        self.assertEqual(len(summary["cases"]), 1)
        case = summary["cases"][0]
        self.assertEqual(case["group_id"], "run-9")
        self.assertEqual(case["grouping"], "standalone_tasks_by_case_arm_and_declared_group")
        self.assertEqual(case["task_count"], 0)
        self.assertEqual(case["untrusted_task_ids"], [broken])
        self.assertEqual(case["incomplete_task_ids"], [started])
        self.assertFalse(case["totals_trusted"])
        self.assertIsNone(case["case_latency_seconds"])

    # --- standalone identity -------------------------------------------------

    def test_a_standalone_native_task_carries_its_class_and_code_identity(self):
        self.run_query(self.flow(), "initial")
        record = self.tasks()[0]
        self.assertEqual(record["execution_class"], "attended_manual")
        self.assertIsNone(record["experiment_id"])
        self.assertEqual(record["group_id"], "bh-run-1")
        modules = record["implementation"]["modules"]
        for name in ("civ.helper_flow", "civ.bh_accounting", "civ.accounting", "civ.runner"):
            with self.subTest(module=name):
                self.assertRegex(modules[name]["sha256"], r"\A[0-9a-f]{64}\Z")
        qualifiers = record["qualifiers"]
        self.assertEqual(qualifiers["context_sha256"], "c" * 64)
        self.assertEqual(qualifiers["source_sha256"], SOURCE)
        self.assertRegex(qualifiers["script_sha256"], r"\A[0-9a-f]{64}\Z")
        self.assertEqual(qualifiers["engine_jobs_requested"], 1)
        self.assertEqual(qualifiers["binding"], "unbound_standalone")
        self.assertEqual(qualifiers["group_ownership"], bh_accounting.GROUP_NOTE)
        self.assertEqual(record["artifacts"]["run_id"], "bh-run-1")
        self.assertEqual(record["requested"]["job_limit_requested"], 1)
        self.assertEqual(record["requested"]["manifest_engine_jobs"], 1)
        self.assertEqual(record["intervals"][1]["seconds"], 3.5)


class BHRoutingTest(unittest.TestCase):
    """The controller's own CLI wiring, with no proof or model work at all."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.job = self.root / "job"
        self.accounting_dir = self.root / "accounting"

    def route(self, command, *flags, response=None):
        """Run main() with the proof entry points replaced by capturing stubs."""
        captured = {}

        def start(job, workspace_root=None, manifest=None, flow=None):
            captured.update(command="start", job=job, flow=flow)
            return {"case_status": "proved"}

        def resume(job, response_file, request_sha256, origin, workspace_root=None, flow=None):
            captured.update(command="resume", job=job, flow=flow)
            return {"case_status": "proved"}

        argv = [command, "--job", str(self.job), *flags]
        if command == "resume":
            argv += ["--response", str(response or self.root / "response.json"),
                     "--request-sha256", "a" * 64]
        with patch.object(shared_gray_global, "start_bh", start), \
                patch.object(shared_gray_global, "resume_bh", resume), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            status = shared_gray_global.main(argv)
        return status, captured

    def measured_flags(self, group="run-13"):
        return ("--accounting-dir", str(self.accounting_dir),
                "--execution-class", "attended_manual", "--group-id", group)

    def test_the_cli_passes_a_measured_flow_to_start_and_resume(self):
        for command in ("start", "resume"):
            with self.subTest(command=command):
                status, captured = self.route(command, *self.measured_flags())
                self.assertEqual(status, 0)
                self.assertEqual(captured["command"], command)
                flow = captured["flow"]
                self.assertIsInstance(flow, helper_flow.Flow)
                self.assertTrue(flow.recorder.enabled)
                self.assertEqual(flow.recorder.execution_class, "attended_manual")
                self.assertEqual(flow.recorder.directory, self.accounting_dir)
                # The injected factory declares this run's identity.
                meta = flow.task_factory(
                    phase="initial", candidates=(), target=TARGET, script_sha256="0" * 64,
                    state={"round": 0, "queries": [], "context": {"case": CASE}})
                self.assertIsInstance(meta, accounting.TaskMeta)
                self.assertEqual((meta.case_id, meta.arm, meta.group_id),
                                 (shared_gray_global.CASE_ID, "BH", "run-13"))

    def test_an_unmeasured_invocation_still_gets_a_plain_flow(self):
        for command in ("start", "resume"):
            with self.subTest(command=command):
                status, captured = self.route(command)
                self.assertEqual(status, 0)
                flow = captured["flow"]
                self.assertIsInstance(flow, helper_flow.Flow)
                self.assertIsNone(flow.recorder)
                self.assertIsNone(flow.task_factory)
                self.assertFalse(self.accounting_dir.exists())

    def test_partial_accounting_flags_are_refused_and_record_nothing(self):
        cases = {
            "no_group": ("--accounting-dir", str(self.accounting_dir),
                         "--execution-class", "attended_manual"),
            "group_only": ("--group-id", "run-13",),
            "no_class": ("--accounting-dir", str(self.accounting_dir),
                         "--group-id", "run-13"),
            "no_directory": ("--execution-class", "attended_manual",
                             "--group-id", "run-13"),
        }
        for name, flags in cases.items():
            for command in ("start", "resume"):
                with self.subTest(case=name, command=command):
                    with self.assertRaises(SystemExit):
                        self.route(command, *flags)
                    self.assertFalse(self.accounting_dir.exists())

    def test_the_other_commands_take_no_accounting_flags(self):
        for command in ("b0", "request", "status"):
            with self.subTest(command=command), self.assertRaises(SystemExit):
                self.route(command, *self.measured_flags())
        self.assertFalse(self.accounting_dir.exists())


if __name__ == "__main__":
    unittest.main()
