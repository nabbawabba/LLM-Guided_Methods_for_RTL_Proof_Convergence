import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from civ import accounting, accounting_summary
from civ.experiments import ARMS, Case, execute, summarize


def property_event(target, status="proven", **updates):
    event = {
        "event": "property",
        "property": target,
        "query_kind": "initialized",
        "status": status,
        "validity_status": status,
        "raw_reason": status,
        "helper": "0",
        "sst": "0",
        "trace_length": "0",
        "trace_id": "",
    }
    event.update(updates)
    return event


class ExperimentTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.data = {
            "schema_version": 1,
            "case_id": "demo",
            "scope": "unbounded_safety",
            "original_targets": ["chip.P", "chip.Q"],
            "b0_script": "b0.tcl",
            "environment": ["load.tcl"],
            "inputs": {},
            "settings": {
                "execution_mode": "serial",
                "engine_mode": "auto",
                "engine_jobs": 2,
                "prove_limit_seconds": 30,
                "watchdog_seconds": 45,
                "queue_timeout_seconds": 90,
            },
        }
        for name, source in {"b0.tcl": "source load.tcl\n", "load.tcl": "clock clk\n"}.items():
            (self.directory / name).write_text(source)
            self.data["inputs"][name] = hashlib.sha256(source.encode()).hexdigest()
        self.case = self.load(self.data)
        self.run_dir = self.directory / "run"
        self.run_dir.mkdir()
        # The same fields the runner actually writes before it launches.
        self.runner_manifest = {
            "script_sha256": self.data["inputs"]["b0.tcl"],
            "git": {"commit": "original-revision", "worktree_status": ""},
            "queue_seconds": 0.3,
            "engine_jobs": 2,
            "watchdog_seconds": 45,
            "queue_timeout_seconds": 90,
        }
        (self.run_dir / "manifest.json").write_text(json.dumps(self.runner_manifest))

    def load(self, data):
        path = self.directory / "case.json"
        path.write_text(json.dumps(data))
        return Case.load(path)

    def result(self, *events, **updates):
        result = {
            "run_id": "demo-run",
            "run_dir": str(self.run_dir),
            "outcome": "completed",
            "returncode": 0,
            "elapsed_seconds": 2.5,
            "events": [
                {"event": "proof_policy", "prove_time_limit": "30s", "engine_mode": "auto"},
                *events,
            ],
        }
        result.update(updates)
        return result

    def test_policies_distinguish_bc_m1_and_m2(self):
        self.assertEqual([arm for arm, policy in ARMS.items() if policy.executable], ["B0"])
        self.assertEqual(ARMS["BH"].contract_search, "none")
        self.assertTrue(ARMS["BH"].global_cti_helpers)
        self.assertEqual(ARMS["BC"].contract_search, "iterative_requirement_driven")
        self.assertEqual(ARMS["M1"].contract_search, ARMS["BC"].contract_search)
        self.assertFalse(ARMS["BC"].local_cti_helpers)
        self.assertTrue(ARMS["M1"].local_cti_helpers)
        self.assertTrue(ARMS["M2"].global_cti_helpers)
        self.assertFalse(ARMS["M2"].local_cti_helpers)

    def test_validates_case_and_settings(self):
        mutations = (
            {"original_targets": ["chip.P", "chip.P"]},
            {"original_targets": []},
            {"scope": "bounded_safety"},
            {"environment": ["unpinned.tcl"]},
            {"inputs": {"../escape": "0" * 64}},
            {"inputs": {"b0.tcl": "invalid-sha"}},
            {"b0_script": "absent.tcl"},
            {"global_cti_helpers": True},
        )
        for mutation in mutations:
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                self.load({**self.data, **mutation})
        for key, value in (
            ("execution_mode", "parallel"),
            ("engine_mode", "bmc"),
            ("engine_jobs", True),
            ("engine_jobs", 3),
            ("prove_limit_seconds", 45),
            ("watchdog_seconds", float("nan")),
            ("queue_timeout_seconds", -1),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                data = copy.deepcopy(self.data)
                data["settings"][key] = value
                self.load(data)

    def test_proven_requires_entire_bundle_and_selects_latest(self):
        p, q = self.case.targets
        ok = self.result(property_event(p), property_event(q))
        self.assertEqual(summarize(self.case, "B0", ok)["case_verdict"], "proven")
        # Batch timeout leaves an individually proven target proven.
        latest = self.result(
            property_event(p), property_event(q, raw_reason="time_limit"),
            property_event(p, "undetermined", raw_reason="time_limit"),
            property_event(p, query_kind="sst"),
        )
        summary = summarize(self.case, "B0", latest)
        self.assertEqual(summary["targets"][p]["event_index"], 3)
        self.assertEqual(summary["targets"][q]["verdict"], "proven")
        self.assertEqual(summary["case_verdict"], "inconclusive")

    def test_conclusive_looking_events_with_bad_evidence_are_rejected(self):
        p, q = self.case.targets
        for fields in (
            {"helper": "1"},
            {"sst": "1"},
            {"raw_reason": "overconstrained"},
            {"raw_reason": "failed"},
            {"raw_reason": "max_trace_length"},
            {"raw_reason": "unexpected_reason"},
            {"validity_status": "bounded_proven_user"},
            {"validity_status": "bounded_proven_auto"},
            {"validity_status": "marked_proven"},
            {"validity_status": "unknown"},
            {"target_bound": "15"},
        ):
            with self.subTest(fields=fields):
                result = self.result(property_event(p, **fields), property_event(q))
                summary = summarize(self.case, "B0", result)
                self.assertEqual(summary["targets"][p]["verdict"], "inconclusive")
                self.assertEqual(summary["case_verdict"], "inconclusive")

    def test_refutation_requires_original_initialized_concrete_trace(self):
        p, q = self.case.targets
        cex = {"trace_length": "4", "trace_id": "2"}
        result = self.result(
            property_event(p, "cex", **cex),
            property_event(q),
        )
        self.assertEqual(summarize(self.case, "B0", result)["case_verdict"], "refuted")

        for fields in (
            {"query_kind": "sst"},
            {"query_kind": "bridge"},
            {"query_kind": "local"},
            {"query_kind": "bounded"},
            {"helper": "1"},
            {"sst": "1"},
            {"trace_id": ""},
            {"trace_length": "0"},
            {"validity_status": "ar_cex"},
        ):
            with self.subTest(fields=fields):
                result = self.result(property_event(p, "cex", **{**cex, **fields}), property_event(q))
                self.assertEqual(summarize(self.case, "B0", result)["case_verdict"], "inconclusive")

        helper_false = self.result(
            property_event("chip.H", "cex", query_kind="helper", **cex),
            property_event(p, "undetermined", raw_reason="time_limit"),
            property_event(q),
        )
        self.assertEqual(summarize(self.case, "B0", helper_false)["case_verdict"], "inconclusive")

    def test_run_or_artifact_failures_override_early_proof_events(self):
        events = tuple(property_event(target) for target in self.case.targets)
        policy = self.result()["events"][0]
        for fields in (
            {"outcome": "watchdog_timeout"},
            {"outcome": "interrupted"},
            {"returncode": 1},
            {"artifact_errors": ["truncated events"]},
            {"sources_changed": True},
            {"retained_slot": "/shared/slot"},
            {"events": [policy, *events, {"event": "tool_error"}]},
            {"events": [policy, *events, property_event("chip.H")]},
            {"events": [policy, *events[1:]]},
        ):
            with self.subTest(fields=fields):
                summary = summarize(self.case, "B0", self.result(*events, **fields))
                self.assertFalse(summary["execution"]["evidence_usable"])
                self.assertEqual(summary["case_verdict"], "inconclusive")

    def test_native_policy_must_match_the_case(self):
        events = [property_event(target) for target in self.case.targets]
        policy = self.result()["events"][0]
        for native_mode in ("{Hp Ht B N}", "engineHt engineHp engineB engineN", "B N Ht Hp"):
            valid = {**policy, "engine_mode": native_mode}
            result = self.result(events=[valid, *events])
            self.assertEqual(summarize(self.case, "B0", result)["case_verdict"], "proven")
        reordered = self.result(events=[*events, policy])
        self.assertEqual(summarize(self.case, "B0", reordered)["case_verdict"], "inconclusive")
        for policies in (
            [],
            [policy, policy],
            [{**policy, "prove_time_limit": "31s"}],
            [{**policy, "engine_mode": "B"}],
            [{**policy, "prove_time_limit": "unlimited"}],
        ):
            with self.subTest(policies=policies):
                result = self.result(events=[*policies, *events])
                summary = summarize(self.case, "B0", result)
                self.assertFalse(summary["execution"]["native_policy_verified"])
                self.assertEqual(summary["case_verdict"], "inconclusive")

    def test_execute_uses_common_runner_and_persists_provenance(self):
        result = self.result(*(property_event(target) for target in self.case.targets))
        with patch("civ.experiments.runner.run", return_value=result) as run:
            summary = execute(self.case, "B0", "/shared")
        run.assert_called_once_with(
            script=self.directory / "b0.tcl",
            label="demo-B0",
            timeout=45,
            jobs=2,
            workspace_root="/shared",
            queue_timeout=90,
        )
        self.assertEqual(summary["case_verdict"], "proven")
        self.assertEqual(summary["cost"]["generation_calls"], 0)
        self.assertIsNone(summary["cost"]["core_seconds"])
        self.assertEqual(summary["cost"]["queue_seconds"], 0.3)
        self.assertEqual(summary["execution"]["git"]["commit"], "original-revision")
        self.assertEqual(summary["case"]["inputs"], self.data["inputs"])
        self.assertEqual(json.loads((self.run_dir / "experiment.json").read_text()), summary)

    def test_no_launch_with_changed_inputs_or_unsupported_arms(self):
        with patch("civ.experiments.runner.run") as run:
            for arm in ("BH", "BC", "M1", "M2"):
                with self.assertRaisesRegex(ValueError, "Only B0"):
                    execute(self.case, arm)
            (self.directory / "load.tcl").write_text("changed")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                execute(self.case, "B0")
        run.assert_not_called()

    def test_different_source_after_launch_invalidates_result(self):
        def mutate(**_kwargs):
            (self.directory / "load.tcl").write_text("changed during run")
            return self.result(*(property_event(target) for target in self.case.targets))

        with patch("civ.experiments.runner.run", side_effect=mutate):
            summary = execute(self.case, "B0")
        self.assertIn("hash mismatch", summary["execution"]["integrity_error"])
        self.assertEqual(summary["case_verdict"], "inconclusive")

    def test_the_disabled_path_makes_no_accounting_calls_at_all(self):
        """Opt-out is a real pass-through: no envelope, no record, no reads."""
        minimal = {
            "run_id": "minimal-run", "run_dir": str(self.run_dir), "outcome": "completed",
            "returncode": 0, "elapsed_seconds": 1.0,
            "events": [self.result()["events"][0],
                       *(property_event(target) for target in self.case.targets)],
        }
        with patch("civ.experiments.accounting.record_native") as recorded, \
                patch("civ.experiments.accounting.Experiment.begin") as began, \
                patch("civ.experiments.runner.run", return_value=minimal) as run:
            for recorder in (None, accounting.NullRecorder()):
                with self.subTest(recorder=type(recorder).__name__):
                    summary = execute(self.case, "B0", "/shared", recorder)
                    self.assertEqual(summary["case_verdict"], "proven")
            self.assertEqual(run.call_count, 2)
        recorded.assert_not_called()
        began.assert_not_called()

    def test_the_disabled_path_propagates_a_launch_failure_untouched(self):
        with patch("civ.experiments.accounting.record_native") as recorded, \
                patch("civ.experiments.accounting.Experiment.begin") as began, \
                patch("civ.experiments.runner.run", side_effect=ValueError("no run slots")):
            with self.assertRaisesRegex(ValueError, "no run slots"):
                execute(self.case, "B0")
        recorded.assert_not_called()
        began.assert_not_called()

    def test_default_execution_writes_no_accounting_records(self):
        """Without a recorder the run is exactly the historical one."""
        result = self.result(*(property_event(target) for target in self.case.targets))
        with patch("civ.experiments.runner.run", return_value=result):
            summary = execute(self.case, "B0", "/shared")
        self.assertEqual(json.loads((self.run_dir / "experiment.json").read_text()), summary)
        self.assertEqual(sorted(item.name for item in self.directory.iterdir()),
                         ["b0.tcl", "case.json", "load.tcl", "run"])
        self.assertNotIn("accounting", summary)

    def test_opt_in_accounting_records_the_envelope_and_the_one_native_task(self):
        accounting_dir = self.directory / "accounting"
        recorder = accounting.recorder_for(accounting_dir, "uninterrupted_automatic")
        result = self.result(*(property_event(target) for target in self.case.targets))
        with patch("civ.experiments.runner.run", return_value=result) as run:
            summary = execute(self.case, "B0", "/shared", recorder)
        # The runner call itself is unchanged by the wrapper.
        run.assert_called_once_with(
            script=self.directory / "b0.tcl", label="demo-B0", timeout=45, jobs=2,
            workspace_root="/shared", queue_timeout=90,
        )
        # The published B0 artifact is untouched by accounting.
        self.assertEqual(json.loads((self.run_dir / "experiment.json").read_text()), summary)
        report = accounting_summary.summarize(accounting_dir)
        self.assertEqual(report["counts"], {"experiments": 1, "trusted_tasks": 1,
                                            "untrusted_tasks": 0, "incomplete_tasks": 0,
                                            "excluded_duplicate_tasks": 0})
        case = report["cases"][0]
        self.assertEqual((case["case_id"], case["arm"]), ("demo", "B0"))
        self.assertEqual(case["case_verdict"], "proven")
        self.assertEqual(case["comparability"], "uninterrupted_automatic")
        self.assertGreaterEqual(case["case_latency_seconds"], 0)
        jasper = case["accumulated_task_time"]["jasper"]
        self.assertEqual(jasper["evidenced_calls"], 1)
        self.assertEqual(case["per_purpose"]["jasper:original_property"]["tasks"], 1)
        task = json.loads(next(
            path for path in sorted((accounting_dir / "tasks").iterdir())
            if not path.name.endswith(".start.json")).read_bytes())
        self.assertEqual(task["targets"], list(self.case.targets))
        self.assertEqual(task["requested"]["job_limit_requested"], 2)
        self.assertEqual(task["requested"]["manifest_engine_jobs"], 2)
        self.assertEqual(task["applied"]["engine_mode"], "auto")
        self.assertEqual(task["applied"]["job_limit_evidence"], "unverified_no_readback")
        self.assertEqual(task["artifacts"]["run_id"], "demo-run")
        # The task carries raw query fields; the verdict stays with the summary.
        self.assertIsNone(task["proof_outcome"])
        self.assertEqual(len(task["diagnostics"]["property_outcomes"]), 2)
        # Code identity is recorded separately from the benchmark source hashes.
        implementation = case["implementation"]
        self.assertIn("civ.experiments", implementation["modules"])
        self.assertIn("civ.accounting", implementation["modules"])
        envelope = json.loads(next(
            path for path in sorted((accounting_dir / "experiments").iterdir())
            if path.name.endswith(".json") and not path.name.endswith(".start.json")
        ).read_bytes())
        self.assertEqual(envelope["source_sha256"], self.case.provenance()["source_sha256"])
        self.assertNotEqual(envelope["source_sha256"],
                            implementation["modules"]["civ.accounting"]["sha256"])

    def test_a_failed_arm_still_closes_its_envelope(self):
        accounting_dir = self.directory / "accounting-failed"
        recorder = accounting.recorder_for(accounting_dir, "development_control")
        (self.directory / "load.tcl").write_text("changed before launch")
        with patch("civ.experiments.runner.run") as run:
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                execute(self.case, "B0", None, recorder)
        run.assert_not_called()
        report = accounting_summary.summarize(accounting_dir)
        self.assertEqual(report["counts"]["experiments"], 1)
        self.assertEqual(report["counts"]["trusted_tasks"], 0)
        case = report["cases"][0]
        self.assertEqual(case["outcome"], "error")
        self.assertEqual(case["task_count"], 0)
        self.assertTrue(case["envelope_trusted"])
        self.assertFalse(case["totals_complete"])
        self.assertIn("envelope_outcome_not_completed", case["totals_incomplete_reasons"])
        self.assertEqual(case["comparability"],
                         "development_control_not_an_uninterrupted_measured_comparison")

    def test_the_cli_requires_both_accounting_arguments(self):
        from civ import experiments

        case_path = str(self.directory / "case.json")
        for argv in (
            ["--case", case_path, "--accounting-dir", str(self.directory / "acc")],
            ["--case", case_path, "--execution-class", "uninterrupted_automatic"],
        ):
            with self.subTest(argv=argv), patch("sys.argv", ["experiments", *argv]):
                with self.assertRaises(SystemExit):
                    experiments.main()
        self.assertFalse((self.directory / "acc").exists())
