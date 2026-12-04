"""Offline tests for the accounting summarizer. Synthetic records only."""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import uuid

from civ import accounting, accounting_summary


def interval(name, seconds, overlaps=()):
    return {"name": name, "seconds": seconds, "includes": "test interval",
            "source": "accounting_wrapper", "overlaps": list(overlaps)}


class SummaryTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name) / "accounting"
        self.recorder = accounting.recorder_for(self.directory, "uninterrupted_automatic")

    # --- builders ------------------------------------------------------------

    def envelope(self, *, latency=31.0, state="finished", publish=True, **updates):
        identifier = uuid.uuid4().hex
        record = {
            "schema_version": 1, "kind": "experiment", "experiment_id": identifier,
            "case_id": "demo", "arm": "B0", "repetition": 1, "seed": None,
            "original_targets": ["chip.P"], "execution_mode": "serial",
            "resource_policy": {"job_limit_requested": 2},
            "execution_class": "uninterrupted_automatic",
            "clock": {"host": "test-host", "pid": 1, "source": "time.monotonic"},
            "state": state, "outcome": "completed", "case_verdict": "proven",
            "case_latency_seconds": latency, "case_latency_status": "measured",
            "case_latency_includes": "coordinator envelope",
            "declared_pause_seconds": None, "unmatched_pause_markers": 0,
            "markers": [], "tasks": [],
        }
        record.update(updates)
        if publish and record["state"] == "finished":
            self.recorder.write_final("experiments", identifier, record)
        elif publish:
            self.recorder.write_start("experiments", identifier, record)
        return record

    def task(self, *, experiment=None, seconds=10.0, publish=True, start_only=False,
             run_id=None, **updates):
        identifier = uuid.uuid4().hex
        record = {
            "schema_version": 1, "kind": "task", "task_id": identifier, "state": "finished",
            "backend": "jasper", "purpose": "original_property", "purpose_mix": [],
            "operations": [], "case_id": "demo", "arm": "B0",
            "experiment_id": None if experiment is None else experiment["experiment_id"],
            "group_id": None, "parent_task_id": None, "leaf": True, "attempt": 1,
            "iteration": None, "role_scope": "global", "targets": ["chip.P"],
            "qualifiers": {}, "launch_requires": [], "accept_requires": [], "note": None,
            "process_status": "completed", "primary_interval": "wrapper_span",
            "intervals": [interval("wrapper_span", seconds),
                          interval("queue_wait", 5.0, ("wrapper_span",))],
            "launch": {"count": 1, "uncertain": False, "basis": ["returncode_present"]},
            "artifacts": {} if run_id is None else {"run_id": run_id},
            "start_utc": "2026-11-18T00:00:00+00:00",
        }
        record.update(updates)
        if publish:
            if start_only:
                self.recorder.write_start("tasks", record["task_id"], record)
            else:
                self.recorder.write_final("tasks", record["task_id"], record)
        return record

    def summarize(self):
        return accounting_summary.summarize(self.directory)

    def only_case(self):
        summary = self.summarize()
        self.assertEqual(len(summary["cases"]), 1)
        return summary, summary["cases"][0]

    def case_of(self, envelope):
        summary = self.summarize()
        return next(case for case in summary["cases"]
                    if case["experiment_id"] == envelope["experiment_id"])

    # --- latency and work time ----------------------------------------------

    def test_latency_comes_from_the_envelope_and_never_from_task_spans(self):
        serial = self.envelope(latency=31.0)
        self.task(experiment=serial, seconds=10.0)
        self.task(experiment=serial, seconds=20.0)
        _, case = self.only_case()
        self.assertEqual(case["case_latency_seconds"], 31.0)
        self.assertEqual(case["case_latency_status"], "measured")
        self.assertTrue(case["envelope_trusted"])
        self.assertTrue(case["totals_trusted"])
        self.assertTrue(case["totals_complete"])
        self.assertEqual(case["comparability"], "uninterrupted_automatic")
        jasper = case["accumulated_task_time"]["jasper"]
        # Work time is the sum of leaf primary spans. The queue wait sits inside
        # one of them and is never added.
        self.assertEqual(jasper["work_seconds"], 30.0)
        self.assertEqual(jasper["evidenced_calls"], 2)

    def test_overlapped_work_changes_latency_but_not_accumulated_time(self):
        overlapped = self.envelope(latency=21.0)
        self.task(experiment=overlapped, seconds=10.0)
        self.task(experiment=overlapped, seconds=20.0)
        _, case = self.only_case()
        self.assertEqual(case["case_latency_seconds"], 21.0)
        self.assertEqual(case["accumulated_task_time"]["jasper"]["work_seconds"], 30.0)

    def test_a_missing_or_unfinished_envelope_reports_unknown_latency(self):
        started = self.envelope(state="started", latency=None)
        self.task(experiment=started, seconds=12.0)
        summary, case = self.only_case()
        self.assertIsNone(case["case_latency_seconds"])
        self.assertEqual(case["case_latency_status"], "incomplete")
        self.assertEqual(case["comparability"],
                         "unfinished_envelope_not_a_measured_comparison")
        self.assertIn("envelope_never_finished", case["totals_incomplete_reasons"])
        self.assertEqual(case["accumulated_task_time"]["jasper"]["work_seconds"], 12.0)
        self.assertEqual(summary["counts"]["trusted_tasks"], 1)

    def test_standalone_tasks_are_grouped_by_their_own_case_and_arm(self):
        self.task(seconds=9.0)
        self.task(seconds=4.0, case_id="other", arm="B0")
        self.task(seconds=2.0, case_id="demo", arm="M2")
        summary = self.summarize()
        self.assertEqual(len(summary["cases"]), 3)
        for case in summary["cases"]:
            with self.subTest(case=(case["case_id"], case["arm"])):
                self.assertIsNone(case["experiment_id"])
                self.assertEqual(case["grouping"],
                                 "standalone_tasks_by_case_and_arm_ungrouped")
                self.assertIsNone(case["group_id"])
                self.assertIsNone(case["case_latency_seconds"])
                self.assertEqual(case["case_latency_status"],
                                 accounting_summary.UNKNOWN_LATENCY)
                self.assertEqual(case["task_count"], 1)
                self.assertIn("no_experiment_envelope", case["totals_incomplete_reasons"])
        work = {(case["case_id"], case["arm"]):
                case["accumulated_task_time"]["jasper"]["work_seconds"]
                for case in summary["cases"]}
        self.assertEqual(work, {("demo", "B0"): 9.0, ("other", "B0"): 4.0,
                                ("demo", "M2"): 2.0})

    # --- graph validation ----------------------------------------------------

    def test_group_spans_are_never_added_to_their_children(self):
        envelope = self.envelope()
        parent = self.task(experiment=envelope, seconds=100.0, leaf=False)
        self.task(experiment=envelope, seconds=10.0, parent_task_id=parent["task_id"])
        _, case = self.only_case()
        jasper = case["accumulated_task_time"]["jasper"]
        self.assertEqual(jasper["work_seconds"], 10.0)
        self.assertEqual(jasper["group_tasks_excluded"], 1)
        self.assertEqual(jasper["evidenced_calls"], 1)
        self.assertTrue(case["totals_trusted"])

    def test_a_parent_that_is_marked_leaf_makes_both_records_untrusted(self):
        envelope = self.envelope()
        parent = self.task(experiment=envelope, seconds=100.0, leaf=True)
        child = self.task(experiment=envelope, seconds=10.0,
                          parent_task_id=parent["task_id"])
        summary = self.summarize()
        self.assertEqual(summary["counts"]["trusted_tasks"], 0)
        reported = {item["task_id"] for item in summary["untrusted_tasks"]}
        self.assertEqual(reported, {parent["task_id"], child["task_id"]})
        case = self.case_of(envelope)
        self.assertEqual(case["accumulated_task_time"], {})
        self.assertFalse(case["totals_trusted"])
        self.assertIn("untrusted_task_records_excluded", case["totals_incomplete_reasons"])

    def test_orphan_cross_case_and_cyclic_parents_are_refused(self):
        envelope = self.envelope()
        other = self.envelope(case_id="elsewhere")
        orphan = self.task(experiment=envelope, parent_task_id="a" * 32)
        foreign_parent = self.task(experiment=other, case_id="elsewhere", leaf=False)
        crossing = self.task(experiment=envelope, parent_task_id=foreign_parent["task_id"])
        first = uuid.uuid4().hex
        second = uuid.uuid4().hex
        self.task(experiment=envelope, task_id=first, leaf=False, parent_task_id=second)
        self.task(experiment=envelope, task_id=second, leaf=False, parent_task_id=first)
        self.task(experiment=envelope, seconds=5.0)
        summary = self.summarize()
        reported = {item["task_id"]: item["problems"] for item in summary["untrusted_tasks"]}
        self.assertIn("parent_task_id has no record in this directory",
                      reported[orphan["task_id"]])
        self.assertTrue(any("another case" in problem
                            for problem in reported[crossing["task_id"]]))
        self.assertTrue(any("cycle" in problem for problem in reported[first]))
        self.assertTrue(any("cycle" in problem for problem in reported[second]))
        self.assertEqual(summary["counts"]["trusted_tasks"], 1)

    def test_a_parent_from_another_run_group_is_not_a_parent(self):
        parent = self.task(seconds=100.0, leaf=False, group_id="run-a")
        child = self.task(seconds=10.0, group_id="run-b",
                          parent_task_id=parent["task_id"])
        summary = self.summarize()
        reported = {item["task_id"]: item["problems"] for item in summary["untrusted_tasks"]}
        self.assertEqual(sorted(reported), sorted([parent["task_id"], child["task_id"]]))
        self.assertTrue(any("run group" in problem
                            for problem in reported[child["task_id"]]))
        self.assertEqual(summary["counts"]["trusted_tasks"], 0)

    # --- physical run identity ----------------------------------------------

    def test_one_native_run_counts_once_across_duplicate_records(self):
        envelope = self.envelope()
        first = self.task(experiment=envelope, seconds=10.0, run_id="run-a")
        second = self.task(experiment=envelope, seconds=10.0, run_id="run-a")
        self.task(experiment=envelope, seconds=3.0, run_id="run-b")
        summary = self.summarize()
        case = self.case_of(envelope)
        jasper = case["accumulated_task_time"]["jasper"]
        self.assertEqual(jasper["work_seconds"], 13.0)
        self.assertEqual(jasper["evidenced_calls"], 2)
        self.assertEqual(summary["counts"]["excluded_duplicate_tasks"], 1)
        report = summary["duplicate_runs"][0]
        self.assertEqual(report["run_id"], "run-a")
        self.assertEqual(report["resolution"], "identical_duplicate_counted_once")
        self.assertEqual(sorted(report["task_ids"]),
                         sorted([first["task_id"], second["task_id"]]))
        self.assertTrue(case["totals_trusted"])

    def test_conflicting_duplicates_of_one_run_make_totals_untrusted(self):
        envelope = self.envelope()
        self.task(experiment=envelope, seconds=10.0, run_id="run-a")
        self.task(experiment=envelope, seconds=25.0, run_id="run-a")
        self.task(experiment=envelope, seconds=3.0, run_id="run-b")
        summary = self.summarize()
        case = self.case_of(envelope)
        jasper = case["accumulated_task_time"]["jasper"]
        # Neither conflicting record stands for the run.
        self.assertEqual(jasper["work_seconds"], 3.0)
        self.assertFalse(case["totals_trusted"])
        self.assertEqual(len(case["untrusted_task_ids"]), 2)
        self.assertEqual(summary["duplicate_runs"][0]["resolution"],
                         "conflicting_duplicate_excluded_totals_untrusted")
        self.assertNotEqual(case["comparability"], "uninterrupted_automatic")

    def test_one_physical_run_claimed_by_two_groups_is_a_conflict(self):
        first = self.task(seconds=10.0, run_id="run-shared", group_id="run-a")
        second = self.task(seconds=10.0, run_id="run-shared", group_id="run-b")
        summary = self.summarize()
        report = summary["duplicate_runs"][0]
        self.assertEqual(report["resolution"],
                         "conflicting_duplicate_excluded_totals_untrusted")
        self.assertEqual(sorted(report["task_ids"]),
                         sorted([first["task_id"], second["task_id"]]))
        self.assertEqual(summary["counts"]["trusted_tasks"], 0)
        self.assertEqual(sorted(case["group_id"] for case in summary["cases"]),
                         ["run-a", "run-b"])
        for case in summary["cases"]:
            with self.subTest(group=case["group_id"]):
                self.assertFalse(case["totals_trusted"])
                self.assertEqual(case["accumulated_task_time"], {})

    # --- launch states -------------------------------------------------------

    def test_only_evidenced_launches_are_counted_as_calls(self):
        envelope = self.envelope()
        self.task(experiment=envelope, seconds=10.0)
        self.task(experiment=envelope, seconds=300.0, process_status="not_launched",
                  launch={"count": 0, "uncertain": False,
                          "basis": ["queue_timeout_before_launch"]})
        self.task(experiment=envelope, seconds=4.0, process_status="error",
                  launch={"count": None, "uncertain": True,
                          "basis": ["no_positive_or_negative_evidence"]})
        _, case = self.only_case()
        jasper = case["accumulated_task_time"]["jasper"]
        self.assertEqual(jasper["evidenced_calls"], 1)
        self.assertEqual(jasper["work_seconds"], 10.0)
        self.assertEqual(jasper["not_launched_attempts"], 1)
        self.assertEqual(jasper["not_launched_seconds"], 300.0)
        self.assertEqual(jasper["uncertain_launch_attempts"], 1)
        self.assertEqual(jasper["uncertain_launch_seconds"], 4.0)

    def test_an_unknown_duration_is_counted_rather_than_treated_as_zero(self):
        envelope = self.envelope()
        self.task(experiment=envelope, seconds=None)
        _, case = self.only_case()
        jasper = case["accumulated_task_time"]["jasper"]
        self.assertEqual(jasper["work_seconds"], 0.0)
        self.assertEqual(jasper["unknown_duration_tasks"], 1)
        self.assertEqual(jasper["evidenced_calls"], 1)
        self.assertFalse(case["totals_complete"])
        self.assertIn("tasks_without_a_usable_duration", case["totals_incomplete_reasons"])

    # --- purposes ------------------------------------------------------------

    def test_a_mixed_invocation_is_counted_once_in_its_own_bucket(self):
        envelope = self.envelope()
        self.task(experiment=envelope, seconds=7.0, purpose="mixed",
                  purpose_mix=["original_property", "cti"],
                  operations=["prove", "sst_step"])
        self.task(experiment=envelope, seconds=3.0, purpose="bridge")
        _, case = self.only_case()
        purposes = case["per_purpose"]
        self.assertEqual(sorted(purposes), ["jasper:bridge", "jasper:mixed"])
        self.assertEqual(purposes["jasper:mixed"]["seconds"], 7.0)
        self.assertEqual(purposes["jasper:mixed"]["covers"], ["original_property", "cti"])
        self.assertEqual(purposes["jasper:bridge"]["seconds"], 3.0)
        self.assertEqual(case["accumulated_task_time"]["jasper"]["work_seconds"], 10.0)

    # --- record validation ---------------------------------------------------

    def test_malformed_records_are_listed_and_excluded_from_totals(self):
        envelope = self.envelope()
        other = self.envelope(case_id="elsewhere")
        broken = {
            "unknown_backend": {"backend": "wizard"},
            "unhashable_backend": {"backend": ["jasper"]},
            "wrong_purpose": {"purpose": "prepare"},
            "thin_mix": {"purpose": "mixed", "purpose_mix": ["cti"]},
            "unhashable_mix": {"purpose": "mixed", "purpose_mix": [["cti"], ["replay"]]},
            "negative_time": {"intervals": [interval("wrapper_span", -1.0)]},
            "text_time": {"intervals": [interval("wrapper_span", "fast")]},
            "no_intervals": {"intervals": []},
            "repeated_interval": {"intervals": [interval("wrapper_span", 1.0),
                                                interval("wrapper_span", 2.0)]},
            "absent_primary": {"primary_interval": "other_span"},
            "missing_case": {"case_id": ""},
            "bad_status": {"process_status": "finished-ish"},
            "leaf_is_truthy": {"leaf": 1},
            "count_is_boolean": {"launch": {"count": True, "uncertain": False,
                                            "basis": ["returncode_present"]}},
            "count_is_two": {"launch": {"count": 2, "uncertain": False,
                                        "basis": ["returncode_present"]}},
            "no_basis": {"launch": {"count": 1, "uncertain": False, "basis": []}},
            "no_launch": {"launch": None},
            "bad_attempt": {"attempt": 0},
            "wrong_kind": {"kind": "experiment"},
            "unfinished_state": {"state": "started"},
            "unknown_experiment": {"experiment_id": "f" * 32},
            "case_mismatch": {"experiment_id": other["experiment_id"]},
            "unhashable_owner": {"experiment_id": ["x"]},
        }
        for name, updates in broken.items():
            self.task(experiment=envelope, seconds=11.0, **updates)
        self.task(experiment=envelope, seconds=5.0)
        summary = self.summarize()
        self.assertEqual(summary["counts"]["untrusted_tasks"], len(broken))
        self.assertEqual(summary["counts"]["trusted_tasks"], 1)
        self.assertTrue(all(item["problems"] for item in summary["untrusted_tasks"]))
        case = self.case_of(envelope)
        self.assertEqual(case["accumulated_task_time"]["jasper"]["work_seconds"], 5.0)
        self.assertFalse(case["totals_trusted"])

    def test_a_record_whose_filename_is_not_its_identifier_is_refused(self):
        envelope = self.envelope()
        record = self.task(experiment=envelope, seconds=6.0, publish=False,
                           task_id="not-hex-at-all")
        accounting.publish(self.directory / "tasks" / "not-hex-at-all.json", record)
        copied = self.task(experiment=envelope, seconds=6.0)
        accounting.publish(self.directory / "tasks" / "copy.json", copied)
        summary = self.summarize()
        self.assertEqual(summary["counts"]["trusted_tasks"], 1)
        self.assertEqual(len(summary["file_problems"]), 2)
        self.assertTrue(any("malformed task_id" in problem
                            for problem in summary["file_problems"]))
        self.assertTrue(any("filename does not match" in problem
                            for problem in summary["file_problems"]))

    def test_unreadable_files_are_reported_not_trusted(self):
        (self.directory / "tasks" / "broken.json").write_text("{not json")
        (self.directory / "tasks" / "list.json").write_text("[]")
        summary = self.summarize()
        self.assertEqual(summary["counts"]["trusted_tasks"], 0)
        self.assertEqual(len(summary["file_problems"]), 2)

    def test_an_arbitrary_finished_envelope_is_not_a_measured_comparison(self):
        for name, updates in (
            ("no_clock", {"clock": None}),
            ("wrong_clock_source", {"clock": {"host": "h", "source": "wall"}}),
            ("no_execution_class", {"execution_class": None}),
            ("unknown_execution_class", {"execution_class": "fast"}),
            ("no_case_id", {"case_id": ""}),
            ("no_outcome", {"outcome": None}),
            ("text_latency", {"case_latency_seconds": "quick"}),
            ("latency_without_definition", {"case_latency_includes": None}),
            ("wrong_kind", {"kind": "task"}),
            ("bad_pause", {"declared_pause_seconds": -5}),
        ):
            with self.subTest(case=name):
                envelope = self.envelope(**updates)
                self.task(experiment=envelope, seconds=8.0,
                          case_id=envelope.get("case_id") or "demo")
                case = self.case_of(envelope)
                self.assertFalse(case["envelope_trusted"])
                self.assertTrue(case["envelope_problems"])
                self.assertIsNone(case["case_latency_seconds"])
                self.assertEqual(case["case_latency_status"], "untrusted_envelope")
                self.assertEqual(case["comparability"],
                                 "untrusted_envelope_not_a_measured_comparison")

    def test_incomplete_tasks_keep_their_start_evidence_without_a_finish(self):
        envelope = self.envelope()
        self.task(experiment=envelope, seconds=8.0)
        unfinished = self.task(experiment=envelope, seconds=None, start_only=True,
                               state="started")
        summary = self.summarize()
        self.assertEqual(summary["counts"]["incomplete_tasks"], 1)
        self.assertEqual(summary["incomplete_tasks"][0]["state"],
                         "started_without_published_finish")
        self.assertNotIn("finish_utc", json.dumps(summary["incomplete_tasks"]))
        case = summary["cases"][0]
        self.assertEqual(case["accumulated_task_time"]["jasper"]["work_seconds"], 8.0)
        self.assertEqual(case["incomplete_task_ids"], [unfinished["task_id"]])
        self.assertFalse(case["totals_complete"])
        # An automatic envelope cannot advertise a measured comparison while a
        # task it started never finished.
        self.assertEqual(case["comparability"],
                         "incomplete_records_not_a_measured_comparison")

    def test_an_unclosed_pause_marker_blocks_a_measured_comparison(self):
        envelope = self.envelope(unmatched_pause_markers=1,
                                 markers=[{"marker": "pause_begin", "utc": "now",
                                           "offset_seconds": 1.0, "note": None}])
        self.task(experiment=envelope)
        case = self.case_of(envelope)
        self.assertEqual(case["unmatched_pause_markers"], 1)
        self.assertIn("declared_pause_never_closed", case["totals_incomplete_reasons"])
        self.assertEqual(case["comparability"],
                         "declared_pause_present_not_an_uninterrupted_measured_comparison")

    def test_marker_files_are_read_for_an_unfinished_envelope(self):
        envelope = self.envelope(state="started", latency=None)
        for sequence, kind in ((1, "pause_begin"), (2, "pause_end"), (3, "pause_begin")):
            marker = {"schema_version": 1, "kind": "marker",
                      "experiment_id": envelope["experiment_id"],
                      "marker_id": uuid.uuid4().hex, "marker": kind, "utc": "now",
                      "offset_seconds": float(sequence), "sequence": sequence, "note": None}
            accounting.publish(
                self.directory / "experiments"
                / f"{envelope['experiment_id']}.{marker['marker_id']}.marker.json", marker)
        self.task(experiment=envelope)
        case = self.case_of(envelope)
        self.assertEqual([item["marker"] for item in case["markers"]],
                         ["pause_begin", "pause_end", "pause_begin"])
        self.assertEqual(case["unmatched_pause_markers"], 1)
        self.assertNotEqual(case["comparability"], "uninterrupted_automatic")

    # --- model records -------------------------------------------------------

    def model_task(self, envelope, **updates):
        fields = {
            "backend": "llm", "purpose": "generate_helper", "role_scope": "global",
            "model": {"usage": {"input_tokens": 10, "output_tokens": 4}, "usage_known": True},
            "launch": {"count": 1, "uncertain": False, "basis": ["caller_attestation"]},
        }
        fields.update(updates)
        return self.task(experiment=envelope, seconds=2.0, **fields)

    def test_each_token_side_is_counted_on_its_own(self):
        envelope = self.envelope()
        self.model_task(envelope)
        self.model_task(envelope, model={"usage": None, "usage_known": False})
        self.model_task(envelope, model={"usage": {"input_tokens": 7}, "usage_known": True})
        self.model_task(envelope, model={"usage": {"output_tokens": 3, "input_tokens": "many"},
                                         "usage_known": True})
        _, case = self.only_case()
        tokens = case["reported_tokens"]
        self.assertEqual(tokens["input_tokens"], 17)
        self.assertEqual(tokens["output_tokens"], 7)
        self.assertEqual(tokens["fully_known_calls"], 1)
        self.assertEqual(tokens["partially_known_calls"], 2)
        self.assertEqual(tokens["unknown_calls"], 1)
        self.assertEqual(tokens["calls_missing_input_tokens"], 2)
        self.assertEqual(tokens["calls_missing_output_tokens"], 2)

    def test_group_tasks_never_contribute_tokens_or_cost(self):
        envelope = self.envelope()
        self.model_task(envelope)
        self.model_task(
            envelope, leaf=False,
            model={"usage": {"input_tokens": 999, "output_tokens": 999}, "usage_known": True},
            session_cost_snapshots=[{"session_id": "s-group",
                                     "cumulative_total_cost_usd": 9.0,
                                     "dedicated_session": True, "session_complete": True}])
        _, case = self.only_case()
        self.assertEqual(case["reported_tokens"]["input_tokens"], 10)
        self.assertEqual(case["reported_tokens"]["fully_known_calls"], 1)
        self.assertEqual(case["session_costs"], [])

    def test_a_two_turn_session_attributes_its_final_total_once(self):
        envelope = self.envelope()
        early = {"session_id": "s-1", "cumulative_total_cost_usd": 0.2,
                 "dedicated_session": True, "session_complete": False}
        final = {"session_id": "s-1", "cumulative_total_cost_usd": 0.5,
                 "dedicated_session": True, "session_complete": True}
        first = self.model_task(envelope, session_cost_snapshots=[early])
        second = self.model_task(
            envelope,
            session_cost_snapshots=[dict(early, cumulative_total_cost_usd=0.4), final])
        _, case = self.only_case()
        self.assertEqual(len(case["session_costs"]), 1)
        session = case["session_costs"][0]
        self.assertEqual(session["cost_attribution"], "single_dedicated_session_total")
        self.assertEqual(session["attributed_total_cost_usd"], 0.5)
        self.assertEqual(session["snapshot_count"], 3)
        self.assertEqual(session["unknown_reasons"], [])
        # Raw snapshots are preserved in the order each task recorded them. No
        # order is claimed across tasks, so they are compared per task.
        self.assertEqual(session["ordering"], "within_task_only")
        by_task = {}
        for item in session["snapshots"]:
            by_task.setdefault(item["task_id"], []).append(
                item["snapshot"]["cumulative_total_cost_usd"])
        self.assertEqual(by_task[first["task_id"]], [0.2])
        self.assertEqual(by_task[second["task_id"]], [0.4, 0.5])

    def test_a_repeated_identical_final_snapshot_is_still_attributable(self):
        envelope = self.envelope()
        final = {"session_id": "s-1", "cumulative_total_cost_usd": 0.5,
                 "dedicated_session": True, "session_complete": True}
        self.model_task(envelope, session_cost_snapshots=[final, dict(final)])
        _, case = self.only_case()
        self.assertEqual(case["session_costs"][0]["cost_attribution"],
                         "single_dedicated_session_total")
        self.assertEqual(case["session_costs"][0]["attributed_total_cost_usd"], 0.5)

    def test_cost_stays_unknown_without_clear_provenance(self):
        envelope = self.envelope()
        cases = {
            "conflicting_finals": ([
                {"session_id": "c-1", "cumulative_total_cost_usd": 0.5,
                 "dedicated_session": True, "session_complete": True},
                {"session_id": "c-1", "cumulative_total_cost_usd": 0.7,
                 "dedicated_session": True, "session_complete": True}],
                "conflicting_final_snapshots"),
            "never_complete": ([
                {"session_id": "c-2", "cumulative_total_cost_usd": 0.5,
                 "dedicated_session": True, "session_complete": False}],
                "no_final_complete_dedicated_snapshot"),
            "shared_session": ([
                {"session_id": "c-3", "cumulative_total_cost_usd": 0.5,
                 "dedicated_session": False, "session_complete": True}],
                "no_final_complete_dedicated_snapshot"),
            "string_flags": ([
                {"session_id": "c-4", "cumulative_total_cost_usd": 0.5,
                 "dedicated_session": "yes", "session_complete": "yes"}],
                "non_boolean_session_flags"),
            "no_identity": ([
                {"session_id": "", "cumulative_total_cost_usd": 0.5,
                 "dedicated_session": True, "session_complete": True}],
                "missing_session_identity"),
            "text_cost": ([
                {"session_id": "c-5", "cumulative_total_cost_usd": "0.50",
                 "dedicated_session": True, "session_complete": True}],
                "final_cost_is_not_a_finite_number"),
        }
        for name, (snapshots, reason) in cases.items():
            self.model_task(envelope, session_cost_snapshots=snapshots)
        _, case = self.only_case()
        sessions = {entry["session_id"]: entry for entry in case["session_costs"]}
        for name, (snapshots, reason) in cases.items():
            with self.subTest(case=name):
                identity = snapshots[0]["session_id"] or None
                entry = sessions[identity]
                self.assertEqual(entry["cost_attribution"], "unknown")
                self.assertIsNone(entry["attributed_total_cost_usd"])
                self.assertIn(reason, entry["unknown_reasons"])

    def test_a_session_spanning_two_cases_is_not_attributed_to_either(self):
        first = self.envelope()
        second = self.envelope(case_id="elsewhere")
        snapshot = {"session_id": "shared", "cumulative_total_cost_usd": 0.5,
                    "dedicated_session": True, "session_complete": True}
        self.model_task(first, session_cost_snapshots=[snapshot])
        self.model_task(second, case_id="elsewhere", session_cost_snapshots=[dict(snapshot)])
        for envelope in (first, second):
            with self.subTest(experiment=envelope["experiment_id"]):
                entry = self.case_of(envelope)["session_costs"][0]
                self.assertEqual(entry["snapshot_count"], 1)
                self.assertEqual(entry["cost_attribution"], "unknown")
                self.assertIsNone(entry["attributed_total_cost_usd"])
                self.assertIn("session_spans_more_than_one_experiment_or_case",
                              entry["unknown_reasons"])

    # --- comparability and CLI ----------------------------------------------

    def test_attended_or_paused_runs_are_not_measured_comparisons(self):
        cases = {
            "uninterrupted_automatic": "uninterrupted_automatic",
            "attended_manual": "attended_manual_not_an_uninterrupted_measured_comparison",
            "development_control": "development_control_not_an_uninterrupted_measured_comparison",
        }
        for execution_class, expected in cases.items():
            with self.subTest(execution_class=execution_class):
                envelope = self.envelope(execution_class=execution_class)
                self.task(experiment=envelope)
                self.assertEqual(self.case_of(envelope)["comparability"], expected)
        paused = self.envelope(declared_pause_seconds=1800.0)
        self.task(experiment=paused)
        case = self.case_of(paused)
        self.assertEqual(case["comparability"],
                         "declared_pause_present_not_an_uninterrupted_measured_comparison")
        self.assertEqual(case["declared_pause_seconds"], 1800.0)
        self.assertEqual(case["case_latency_seconds"], 31.0)

    def test_an_empty_directory_summarizes_without_inventing_anything(self):
        summary = self.summarize()
        self.assertEqual(summary["cases"], [])
        self.assertEqual(summary["counts"],
                         {"experiments": 0, "trusted_tasks": 0, "untrusted_tasks": 0,
                          "incomplete_tasks": 0, "excluded_duplicate_tasks": 0})

    def test_the_cli_writes_a_json_summary(self):
        envelope = self.envelope()
        self.task(experiment=envelope)
        output = self.directory / "summary.json"
        with contextlib.redirect_stdout(io.StringIO()):
            status = accounting_summary.main(
                ["--dir", str(self.directory), "--out", str(output)])
        self.assertEqual(status, 0)
        written = json.loads(output.read_text())
        self.assertEqual(written["counts"]["trusted_tasks"], 1)
        self.assertIn("case_latency", written["definitions"])


if __name__ == "__main__":
    unittest.main()
