"""Offline tests for the opt-in M2 per-call accounting hook.

No Jasper and no model. `runner.run` is replaced by a stub that writes the run
directory shape `native_errors` actually audits - manifest with the real script
path and hash, plus the counter report version - and each invocation gets its own
physical run identity, as separate calls really do.
"""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from civ import accounting, accounting_summary, m2_accounting
from civ import shared_gray_m2 as sgm2
from civ.facts import FactStatus
from civ.generation import digest, json_bytes
from test_shared_gray_m2 import G_B, G_C, GENERATED_H, Harness, OTHER, VERSION, property_event


GROUP = "m2-run-1"


class M2LaunchTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.accounting_dir = self.root / "accounting"
        self.runs = 0
        self.jobs = 0

    # --- helpers -------------------------------------------------------------

    def case(self, *, group=GROUP, accounting_on=True, factory=None, **harness):
        """One real case object whose native launch is the real one."""
        self.jobs += 1
        job = self.root / f"job-{self.jobs}"
        job.mkdir()
        case = Harness(job, **harness).case
        # The shared harness stubs launch; these tests exercise the real one.
        del case.launch
        if accounting_on:
            case.recorder = accounting.recorder_for(self.accounting_dir, "attended_manual")
            case.task_factory = factory or m2_accounting.task_factory(group)
        return case

    def completed(self, kwargs, phase, context_key, **updates):
        """One distinct native run, in the shape the adapter audits."""
        self.runs += 1
        run_id = f"m2-native-{self.runs}"
        run_dir = self.root / run_id
        run_dir.mkdir()
        script = Path(kwargs["script"])
        (run_dir / "manifest.json").write_bytes(json_bytes({
            "run_id": run_id, "script": str(script.resolve()),
            "script_sha256": digest(script.read_bytes()),
            "engine_jobs": kwargs["jobs"], "watchdog_seconds": kwargs["timeout"],
            "queue_seconds": 0.4,
        }))
        (run_dir / "m2-counter-report.json").write_bytes(json_bytes({"version": VERSION}))
        kind = "sst" if phase.name == "sst_p" else "initialized"
        marker = {"event": "m2_phase", "phase": phase.name, "context": context_key,
                  "target": phase.context.target}
        data = {
            "run_id": run_id, "run_dir": str(run_dir), "outcome": "completed",
            "returncode": 0, "error": None, "elapsed_seconds": 4.25,
            "sources_changed": False, "artifact_errors": [], "retained_slot": None,
            "events": [marker, property_event(phase.context.target, kind,
                                              **({"sst": "1"} if kind == "sst" else {}))],
        }
        data.update(updates)
        return data

    def launch(self, case, name, expression=None, certificate=None, result=None, error=None):
        phase = case.phases(expression)[name]
        _, context_key = sgm2.script_text(phase, expression)
        calls = []

        def fake_run(**kwargs):
            calls.append(kwargs)
            if error is not None:
                raise error
            if result is not None:
                return self.completed(kwargs, phase, context_key, **result)
            return self.completed(kwargs, phase, context_key)

        with patch.object(sgm2.runner, "run", fake_run):
            returned = case.launch(phase, expression, certificate)
        return calls, returned

    def tasks(self):
        folder = self.accounting_dir / "tasks"
        if not folder.is_dir():
            return []
        return [json.loads(path.read_bytes()) for path in folder.iterdir()
                if not path.name.endswith(".start.json")]

    def by_phase(self):
        return {record["qualifiers"]["phase"]: record for record in self.tasks()}

    def one(self):
        records = self.tasks()
        self.assertEqual(len(records), 1)
        return records[0]

    # --- the unmeasured path stays the old path ------------------------------

    def test_the_unmeasured_launch_calls_the_runner_as_before(self):
        case = self.case(accounting_on=False)
        with patch.object(accounting, "record_native") as recorded:
            calls, (attempt, raw) = self.launch(case, "direct", OTHER)
        recorded.assert_not_called()
        self.assertEqual(len(calls), 1)
        kwargs = calls[0]
        # The same arguments and the same omitted queue timeout as before.
        self.assertEqual(sorted(kwargs), ["jobs", "label", "script", "timeout",
                                          "workspace_root"])
        self.assertEqual(kwargs["label"], "shared-gray-m2-direct")
        self.assertEqual(kwargs["jobs"], 1)
        self.assertEqual(kwargs["timeout"], 65)
        self.assertEqual(kwargs["workspace_root"], case.workspace)
        self.assertEqual(kwargs["script"], case.job / "direct.tcl")
        self.assertIs(attempt.verdict, FactStatus.CONDITIONAL)
        self.assertEqual(raw["artifact_errors"], [])
        self.assertFalse(self.accounting_dir.exists())

    def test_default_off_leaves_the_proof_artifacts_untouched(self):
        plain = self.case(accounting_on=False)
        self.launch(plain, "direct", OTHER)
        measured = self.case()
        self.launch(measured, "direct", OTHER)
        self.assertEqual((plain.job / "direct.tcl").read_bytes(),
                         (measured.job / "direct.tcl").read_bytes())
        first = json.loads((plain.job / "direct.json").read_bytes())
        second = json.loads((measured.job / "direct.json").read_bytes())
        self.assertEqual(sorted(first), sorted(second))
        for field in ("adapter", "script_sha256", "context_sha256", "selected_expression",
                      "required_certificate_sha256"):
            with self.subTest(field=field):
                self.assertEqual(first[field], second[field])
        for leaked in ("task_id", "group_id", "wrapper_span", "execution_class"):
            with self.subTest(field=leaked):
                self.assertNotIn(leaked, json.dumps(second))

    # --- declared semantics --------------------------------------------------

    def test_each_phase_records_one_task_with_its_declared_plan(self):
        case = self.case()
        expected = {
            "initial_p": ("original_property", ["prove_original_target_initialized"],
                          "connected"),
            "sst_p": ("cti", ["prove_original_target_sst_step",
                              "export_sst_trace_if_one_is_tagged"], "connected"),
            "direct": ("support_property", ["assert_returned_expression",
                                            "prove_returned_expression_alone"], "connected"),
            "provider_b": ("support_property", ["assert_local_guarantee",
                                                "prove_local_guarantee_alone"],
                           "provider_local"),
            "provider_c": ("support_property", ["assert_local_guarantee",
                                                "prove_local_guarantee_alone"],
                           "provider_local"),
            "alignment": ("alignment", ["prove_fixed_alignment_obligation"], "connected"),
            # The bridge elaborates the abstract free-vector top, not the
            # connected design.
            "bridge": ("bridge", ["assume_declared_proved_guarantees",
                                  "prove_returned_expression_over_free_vectors"],
                       "free_vector_abstract_bridge"),
            "fallback": ("support_property", ["assert_returned_expression",
                                              "prove_returned_expression_alone"], "connected"),
        }
        for name in expected:
            calls, _ = self.launch(case, name, OTHER)
            self.assertEqual(len(calls), 1)
        with patch.object(case, "certificate_valid", return_value=True):
            self.launch(case, "original_conditional", OTHER)
        records = self.by_phase()
        self.assertEqual(len(records), len(expected) + 1)
        for name, (purpose, operations, scope) in expected.items():
            with self.subTest(phase=name):
                record = records[name]
                self.assertEqual(record["purpose"], purpose)
                self.assertEqual(record["purpose_mix"], [])
                self.assertEqual(record["operations"], operations)
                self.assertEqual(record["role_scope"], scope)
                self.assertEqual(record["targets"],
                                 [case.phases(OTHER)[name].context.target])
                self.assertEqual(record["attempt"], 1)
                self.assertIsNone(record["iteration"])
                spans = [item for item in record["intervals"]
                         if item["name"] == "wrapper_span"]
                self.assertEqual(len(spans), 1)
                self.assertEqual(record["primary_interval"], "wrapper_span")
                self.assertEqual(record["qualifiers"]["prove_budget_seconds"],
                                 sgm2.BUDGETS[name])
        conditional = records["original_conditional"]
        self.assertEqual(conditional["purpose"], "original_property")
        self.assertEqual(conditional["role_scope"], "connected")
        self.assertEqual(conditional["operations"],
                         ["assume_certified_support", "prove_original_target_initialized"])

    def test_no_phase_is_mixed_and_assuming_is_not_a_reproof(self):
        case = self.case()
        self.launch(case, "bridge", OTHER)
        with patch.object(case, "certificate_valid", return_value=True):
            self.launch(case, "original_conditional", OTHER)
        for record in self.tasks():
            with self.subTest(phase=record["qualifiers"]["phase"]):
                self.assertNotEqual(record["purpose"], "mixed")
                self.assertEqual(record["purpose_mix"], [])
                roles = {item["role"] for item
                         in record["qualifiers"]["operation_targets"]}
                self.assertIn("assumption_registration", roles)
                # An assumption is never recorded as a support proof.
                self.assertNotIn("support_property", roles)
                assumed = [item for item in record["qualifiers"]["operation_targets"]
                           if item["role"] == "assumption_registration"]
                self.assertEqual([item["target"] for item in assumed],
                                 ["declared_dependencies"])
                self.assertEqual(record["qualifiers"]["operations_basis"],
                                 m2_accounting.OPERATIONS_BASIS)
                self.assertIsNone(record["proof_outcome"])

    def test_generated_guarantee_roles_use_exact_hashes_and_no_invented_ids(self):
        case = self.case(generated_plan=True)
        selection = sgm2.Selection(h=GENERATED_H, g_b=G_B, g_c=G_C)
        for name in ("provider_b", "bridge"):
            self.launch(case, name, selection)
        records = self.by_phase()
        for name in ("provider_b", "bridge"):
            with self.subTest(phase=name):
                qualifiers = records[name]["qualifiers"]
                self.assertEqual(qualifiers["guarantee_source"], "generated_local_guarantee")
                self.assertEqual(qualifiers["guarantee_sha256"], {
                    "provider_b": digest(G_B.encode("utf-8")),
                    "provider_c": digest(G_C.encode("utf-8")),
                })
                self.assertTrue(qualifiers["generated_plan"])
                # No candidate identifier is invented and no response file is read.
                self.assertNotIn("candidate_id", qualifiers)
                self.assertNotIn("selected_id", qualifiers)
        self.assertEqual(records["bridge"]["qualifiers"]["selection_sha256"],
                         digest(GENERATED_H.encode("utf-8")))
        self.assertNotIn("selection_sha256", records["provider_b"]["qualifiers"])

    def test_fixed_plan_roles_are_recorded_as_reviewed(self):
        case = self.case()
        self.launch(case, "provider_c", OTHER)
        qualifiers = self.one()["qualifiers"]
        self.assertEqual(qualifiers["guarantee_source"], "reviewed_fixed_plan")
        self.assertNotIn("guarantee_sha256", qualifiers)
        self.assertFalse(qualifiers["generated_plan"])

    def test_forced_and_fallback_modes_are_recorded_honestly(self):
        case = self.case(force_modular=True, allow_fallback=True)
        case.entry_point = "resume"
        self.launch(case, "fallback", OTHER)
        qualifiers = self.one()["qualifiers"]
        self.assertTrue(qualifiers["forced_modular"])
        self.assertTrue(qualifiers["global_fallback_allowed"])
        self.assertFalse(qualifiers["generated_plan"])
        self.assertEqual(qualifiers["attempt_kind"], "separately_labelled_global_attempt")
        self.assertEqual(qualifiers["entry_point"], "resume")
        self.assertEqual(qualifiers["selection_sha256"], digest(OTHER.encode("utf-8")))

    def test_the_job_script_and_limit_identity_are_recorded(self):
        case = self.case()
        phase = case.phases(OTHER)["provider_c"]
        _, context_key = sgm2.script_text(phase, OTHER)
        self.launch(case, "provider_c", OTHER)
        record = self.one()
        qualifiers = record["qualifiers"]
        self.assertEqual(qualifiers["case_sha256"], case.case_hash)
        self.assertEqual(qualifiers["context_sha256"], context_key)
        self.assertEqual(qualifiers["script_sha256"],
                         digest((case.job / "provider_c.tcl").read_bytes()))
        self.assertEqual(qualifiers["top"], "m2_gray_check")
        self.assertEqual(qualifiers["prove_budget_seconds"], 15)
        self.assertEqual(qualifiers["job_limit_requested"], 1)
        self.assertEqual(qualifiers["watchdog_seconds"], 65)
        self.assertIn("not a portable equivalence", qualifiers["job_identity_note"])
        # The adapter passes no queue timeout, and none is invented.
        self.assertFalse(qualifiers["queue_timeout_passed"])
        self.assertIsNone(record["requested"]["queue_timeout_seconds"])
        self.assertEqual(record["requested"]["job_limit_requested"], 1)
        self.assertEqual(record["requested"]["manifest_engine_jobs"], 1)
        self.assertEqual(record["applied"]["job_limit_evidence"], "unverified_no_readback")
        self.assertEqual(record["execution_class"], "attended_manual")
        self.assertIn("civ.m2_accounting", record["implementation"]["modules"])
        self.assertIn("civ.shared_gray_m2", record["implementation"]["modules"])

    # --- failures ------------------------------------------------------------

    def test_a_timeout_and_an_exception_are_retained_unchanged(self):
        case = self.case()
        _, (attempt, _) = self.launch(case, "direct", OTHER, result={
            "outcome": "watchdog_timeout", "returncode": None, "events": []})
        self.assertIs(attempt.verdict, FactStatus.PENDING)
        timed_out = self.by_phase()["direct"]
        self.assertEqual(timed_out["process_status"], "timeout")
        self.assertEqual(timed_out["launch"]["count"], 1)
        self.assertGreaterEqual(timed_out["intervals"][0]["seconds"], 0)
        with self.assertRaisesRegex(OSError, "no run slot"):
            self.launch(case, "fallback", OTHER, error=OSError("no run slot"))
        failed = self.by_phase()["fallback"]
        self.assertEqual(failed["process_status"], "error")
        self.assertIn("no run slot", failed["failure"])
        self.assertIsNone(failed["launch"]["count"])
        self.assertGreaterEqual(failed["intervals"][0]["seconds"], 0)
        # The failing phase wrote its script but no phase record.
        self.assertTrue((case.job / "fallback.tcl").is_file())
        self.assertFalse((case.job / "fallback.json").exists())

    def test_metadata_is_refused_before_the_native_launch(self):
        with self.assertRaisesRegex(ValueError, "Unknown M2 proof phase"):
            m2_accounting.phase_plan("recheck")
        for broken in ("", "   ", None):
            with self.subTest(group=broken), self.assertRaises(ValueError):
                m2_accounting.task_factory(broken)
        with self.assertRaises(ValueError):
            m2_accounting.task_factory(GROUP, case_id=" ")
        case = self.case(factory=lambda **kwargs: "not a task")
        with self.assertRaisesRegex(ValueError, "must return a Jasper TaskMeta"):
            self.launch(case, "direct", OTHER)
        self.assertEqual(self.tasks(), [])
        without = self.case()
        without.task_factory = None
        with self.assertRaisesRegex(ValueError, "task metadata factory"):
            self.launch(without, "direct", OTHER)
        self.assertEqual(self.tasks(), [])

    # --- run groups ----------------------------------------------------------

    def test_distinct_groups_and_jobs_stay_separate_without_an_envelope(self):
        self.launch(self.case(group="run-a"), "initial_p")
        self.launch(self.case(group="run-b"), "initial_p")
        summary = accounting_summary.summarize(self.accounting_dir)
        self.assertEqual(sorted(case["group_id"] for case in summary["cases"]),
                         ["run-a", "run-b"])
        for case in summary["cases"]:
            with self.subTest(group=case["group_id"]):
                self.assertEqual(case["case_id"], m2_accounting.CASE_ID)
                self.assertEqual(case["arm"], "M2")
                self.assertEqual(case["grouping"],
                                 "standalone_tasks_by_case_arm_and_declared_group")
                self.assertIsNone(case["experiment_id"])
                self.assertIsNone(case["case_latency_seconds"])
                self.assertEqual(case["case_latency_status"],
                                 accounting_summary.UNKNOWN_LATENCY)
                self.assertEqual(case["task_count"], 1)
                self.assertEqual(case["accumulated_task_time"]["jasper"]["evidenced_calls"], 1)
        self.assertEqual(summary["counts"]["experiments"], 0)
        self.assertEqual(summary["counts"]["trusted_tasks"], 2)

    def test_several_calls_of_one_group_are_separate_physical_runs(self):
        case = self.case(group="run-c")
        for name in ("initial_p", "sst_p", "direct"):
            self.launch(case, name, None if name != "direct" else OTHER)
        summary = accounting_summary.summarize(self.accounting_dir)
        self.assertEqual(len(summary["cases"]), 1)
        reported = summary["cases"][0]
        self.assertEqual(reported["task_count"], 3)
        self.assertEqual(reported["accumulated_task_time"]["jasper"]["evidenced_calls"], 3)
        self.assertEqual(summary["duplicate_runs"], [])
        self.assertEqual(len({record["artifacts"]["run_id"] for record in self.tasks()}), 3)


class M2RoutingTest(unittest.TestCase):
    """The adapter's own CLI wiring, with no proof work at all."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.job = self.root / "job"
        self.accounting_dir = self.root / "accounting"
        self.response = self.root / "response.json"
        self.response.write_bytes(json_bytes({"candidates": []}))

    def route(self, action, *flags):
        argv = [action, "--job", str(self.job), *flags]
        if action == "resume":
            argv += ["--response", str(self.response), "--request-sha256", "a" * 64,
                     "--response-origin", "test"]
        elif action == "resume-plan":
            argv += ["--response", str(self.response), "--plan-request-sha256", "b" * 64,
                     "--response-origin", "test"]
        with patch.object(sgm2, "SharedGrayCase") as cls, \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            cls.create.return_value.start.return_value = {"status": "finished"}
            cls.return_value.resume.return_value = {"status": "finished"}
            cls.return_value.resume_plan.return_value = {"status": "finished"}
            status = sgm2.main(argv)
        return status, cls

    def measured(self, group="m2-run-9"):
        return ("--accounting-dir", str(self.accounting_dir),
                "--execution-class", "attended_manual", "--group-id", group)

    def test_the_cli_forwards_the_recorder_and_factory_on_all_three_actions(self):
        for action in ("start", "resume", "resume-plan"):
            with self.subTest(action=action):
                status, cls = self.route(action, *self.measured())
                self.assertEqual(status, 0)
                call = cls.create.call_args if action == "start" else cls.call_args
                recorder = call.kwargs["recorder"]
                self.assertTrue(recorder.enabled)
                self.assertEqual(recorder.execution_class, "attended_manual")
                self.assertEqual(recorder.directory, self.accounting_dir)
                meta = call.kwargs["task_factory"](
                    phase="initial_p", selection=sgm2.Selection(h=OTHER),
                    script_sha256="0" * 64,
                    context={"target": sgm2.P, "top": sgm2.TOP},
                )
                self.assertIsInstance(meta, accounting.TaskMeta)
                self.assertEqual((meta.case_id, meta.arm, meta.group_id),
                                 (m2_accounting.CASE_ID, "M2", "m2-run-9"))

    def test_an_unmeasured_invocation_forwards_nothing(self):
        for action in ("start", "resume", "resume-plan"):
            with self.subTest(action=action):
                status, cls = self.route(action)
                self.assertEqual(status, 0)
                call = cls.create.call_args if action == "start" else cls.call_args
                self.assertNotIn("recorder", call.kwargs)
                self.assertNotIn("task_factory", call.kwargs)
        self.assertFalse(self.accounting_dir.exists())

    def test_partial_or_blank_accounting_flags_are_refused_before_anything_runs(self):
        cases = {
            "no_group": ("--accounting-dir", str(self.accounting_dir),
                         "--execution-class", "attended_manual"),
            "no_class": ("--accounting-dir", str(self.accounting_dir),
                         "--group-id", "m2-run-9"),
            "no_directory": ("--execution-class", "attended_manual",
                             "--group-id", "m2-run-9"),
            "group_only": ("--group-id", "m2-run-9",),
            "blank_group": ("--accounting-dir", str(self.accounting_dir),
                            "--execution-class", "attended_manual", "--group-id", "   "),
        }
        for name, flags in cases.items():
            for action in ("start", "resume", "resume-plan"):
                with self.subTest(case=name, action=action):
                    with self.assertRaises(SystemExit):
                        self.route(action, *flags)
                    self.assertFalse(self.accounting_dir.exists())

    def test_status_is_read_only_and_takes_no_accounting_flags(self):
        with self.assertRaises(SystemExit):
            self.route("status", *self.measured())
        self.assertFalse(self.accounting_dir.exists())


if __name__ == "__main__":
    unittest.main()
