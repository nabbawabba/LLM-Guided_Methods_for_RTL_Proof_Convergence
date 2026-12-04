import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from civ import shared_gray_global as arm
from civ.shared_gray_global import (
    CASE_ID, NATIVE_TARGET, RTL_SHA256, load_case, pending_request, resume_bh, run_b0,
    start_bh, status,
)


MANIFEST = Path(__file__).resolve().parents[1] / "examples/shared_gray_global/case.json"
DESIGN = Path(__file__).resolve().parents[1] / "examples/m2_counter/design.sv"
FLOW_TARGET = "m2_connected.P"
POLICY = {"event": "helper_flow_policy", "engine_mode": "auto"}
B0_POLICY = {"event": "proof_policy", "prove_time_limit": "5s", "engine_mode": "auto"}
GOOD = "h_shadow_matches_binary"
FALSE = "h_never_steps"


def event(target, kind, status, **updates):
    record = {
        "event": "property", "property": target, "query_kind": kind,
        "status": status, "validity_status": status, "raw_reason": status,
        "target_bound": "0", "sst": "0", "helper": "0", "trace_id": "", "trace_length": "0",
        "time": "0.4", "engine": "engineN",
    }
    record.update(updates)
    return record


def batch(*candidates):
    return {"candidates": [
        {"id": name, "expression": expression, "rationale": "Proposed from the SST trace.",
         "signals": signals}
        for name, expression, signals in candidates
    ]}


class FakeJasper:
    """Record the runner contract and return scripted native evidence only."""

    def __init__(self, root, engine_jobs=1):
        self.root = Path(root)
        self.engine_jobs = engine_jobs
        self.queue = []
        self.calls = []
        self.scripts = []
        self.count = 0

    def push(self, *events, waveform=None):
        self.queue.append((list(events), waveform))
        return self

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        self.count += 1
        script = Path(kwargs["script"])
        self.scripts.append(script.read_text(encoding="utf-8"))
        run_dir = self.root / ("run-%d" % self.count)
        run_dir.mkdir(parents=True)
        (run_dir / "manifest.json").write_text(json.dumps({
            "run_id": run_dir.name, "engine_jobs": self.engine_jobs, "queue_seconds": 0.25,
            "script_sha256": hashlib.sha256(script.read_bytes()).hexdigest(),
            "git": {"commit": "fake-revision", "worktree_status": ""},
        }) + "\n")
        events, waveform = self.queue.pop(0)
        if waveform is not None:
            (run_dir / "cti.vcd").write_text(waveform)
        return {
            "schema_version": 1, "run_id": run_dir.name, "run_dir": str(run_dir),
            "outcome": "completed", "returncode": 0, "error": None, "elapsed_seconds": 1.5,
            "events": events, "sources_changed": False, "artifact_errors": [],
            "retained_slot": None,
        }


class SharedGrayGlobalTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / "cadencerc").touch()
        self.job = self.root / "job"
        self.jasper = FakeJasper(self.root / "runs")

    def manifest(self, **changes):
        """Copy the committed manifest into the sandbox with optional drift."""
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
        data.update(changes)
        data["rtl"] = os.path.relpath(DESIGN.resolve(), self.root)
        path = self.root / "case.json"
        path.write_text(json.dumps(data) + "\n", encoding="utf-8")
        (self.root / "b0.tcl").write_bytes((MANIFEST.parent / "b0.tcl").read_bytes())
        return path

    def start(self, *, initial="time_limit"):
        if initial == "time_limit":
            self.jasper.push(POLICY, event(FLOW_TARGET, "initialized", "undetermined",
                                           raw_reason="time_limit"))
            self.jasper.push(
                POLICY,
                event(FLOW_TARGET, "sst", "undetermined", sst="1", trace_id="1", trace_length="2"),
                {"event": "trace", "tag": "SST", "waveform": "cti.vcd", "trace_id": "1"},
                waveform="$enddefinitions $end\n",
            )
        else:
            self.jasper.push(POLICY, event(FLOW_TARGET, "initialized", initial))
        with patch("civ.runner.run", self.jasper):
            return start_bh(self.job, self.root, self.manifest())

    def response(self, *candidates):
        path = self.root / ("response-%d.json" % (self.jasper.count + 1))
        path.write_text(json.dumps(batch(*candidates)), encoding="utf-8")
        return path

    def prove_through_resume(self, origin="claude-cli"):
        """Start BH, answer round one, and let only the proved helper reach P."""
        report = self.start()
        self.jasper.push(POLICY, event(GOOD, "independent", "proven"))
        self.jasper.push(POLICY, event(FALSE, "independent", "cex", trace_id="1", trace_length="2"))
        self.jasper.push(
            POLICY, event(GOOD, "independent_recheck", "proven"),
            {"event": "selected_helper", "property": GOOD},
            event(FLOW_TARGET, "initialized_with_helpers", "proven"),
        )
        response = self.response(
            (GOOD, "shadow_count == binary_count", ["shadow_count", "binary_count"]),
            (FALSE, "!step", ["step"]),
        )
        with patch("civ.runner.run", self.jasper):
            return resume_bh(self.job, response, report["flow"]["request_sha256"], origin)

    # Case identity ----------------------------------------------------------

    def test_committed_manifest_pins_the_frozen_shared_case(self):
        case = load_case(MANIFEST)
        self.assertEqual(case.rtl_path, DESIGN.resolve())
        self.assertEqual(hashlib.sha256(DESIGN.read_bytes()).hexdigest(), RTL_SHA256)
        self.assertEqual(dict(case.budgets)["initial"], case.settings.prove_limit_seconds)
        self.assertEqual(case.settings.engine_jobs, 1)
        self.assertEqual(dict(case.limits), {"max_rounds": 2, "max_candidates_per_round": 2})
        record = arm.case_record(case)
        self.assertEqual(record["native_assertion_roster"], [NATIVE_TARGET])
        self.assertEqual(record["native_assumption_roster"], [])
        self.assertEqual(record["original_target_count"], 1)
        self.assertEqual(record["clock_sampling"], "posedge clk")
        self.assertIn("m2_shadow", record["passive_shadow"])

    def test_manifest_drift_is_rejected(self):
        settings = json.loads(MANIFEST.read_text(encoding="utf-8"))["settings"]
        for changes in (
            {"top": "m2_binary_check"},
            {"target": "Q"},
            {"clock_sampling": "negedge clk"},
            {"reset": "reset_n"},
            {"rtl_sha256": "0" * 64},
            {"native_assumption_roster": ["<embedded>::m2_connected.A"]},
            {"native_assertion_roster": []},
            {"original_property": "@(posedge clk) rst || !bad"},
            {"settings": dict(settings, engine_jobs=2)},
            {"settings": dict(settings, prove_limit_seconds=4)},
            {"settings": dict(settings, watchdog_seconds=60)},
            {"bh_budgets": {"initial": 5, "sst": 2, "candidate": 5, "recheck": 5, "target_retry": 5}},
            {"limits": {"max_rounds": 3, "max_candidates_per_round": 2}},
        ):
            with self.subTest(changes=sorted(changes)):
                with self.assertRaises(ValueError):
                    load_case(self.manifest(**changes))
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
        data["extra"] = 1
        path = self.root / "extra.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "must contain exactly"):
            load_case(path)

    # B0 ---------------------------------------------------------------------

    def test_b0_proves_only_the_original_property_with_no_helper_search(self):
        self.jasper.push(B0_POLICY, event(NATIVE_TARGET, "initialized", "proven"))
        with patch("civ.runner.run", self.jasper):
            report = run_b0(self.job, self.root, self.manifest())
        self.assertEqual(len(self.jasper.calls), 1)
        call = self.jasper.calls[0]
        self.assertEqual((call["jobs"], call["timeout"], call["queue_timeout"]), (1, 35, 300))
        self.assertEqual(report["arm"], "B0")
        self.assertEqual(report["target_status"], {NATIVE_TARGET: "proved"})
        self.assertEqual(report["case_status"], "proved")
        self.assertEqual(report["audit_errors"], [])
        self.assertTrue(report["evidence_usable"])
        self.assertEqual(report["flow"], {
            "helper_search": False, "admitted_helpers": [],
            "native_verdict": "proven", "experiment": "proven",
        })
        self.assertEqual(report["evaluation_scope"]["stage"], "plumbing")
        self.assertIn("not an end-to-end fairness comparison",
                      report["evaluation_scope"]["budget_comparability"])
        self.assertEqual(report["cost"]["actual_model_calls"], 0)
        self.assertEqual(report["cost"]["response_batches_received"], 0)
        self.assertEqual(report["cost"]["generation_requests_submitted"], 0)
        self.assertEqual(report["cost"]["model_input_tokens"], 0)
        self.assertEqual(report["cost"]["attempts"], [])
        self.assertEqual(report["cost"]["native_queries"][0]["queue_seconds"], 0.25)
        self.assertEqual(report["cost"]["native_queries"][0]["native_property_times"],
                         [{"property": NATIVE_TARGET, "query_kind": "initialized",
                           "time": "0.4", "engine": "engineN"}])
        self.assertIsNone(report["cost"]["setup_seconds"])
        script = self.jasper.scripts[0].replace("type assume", "roster")
        for forbidden in ("assume", "sst", "assert -name", "set_helper", "visualize", "h_"):
            self.assertNotIn(forbidden, script)
        staged = self.root / "job-case"
        self.assertEqual(hashlib.sha256((staged / "design.sv").read_bytes()).hexdigest(), RTL_SHA256)
        self.assertEqual(json.loads((self.job / "summary.json").read_text())["case_status"], "proved")
        self.assertEqual(json.loads((self.job / "case-identity.json").read_text())["mode"], "b0")
        self.assertEqual(status(self.job), report)

    def test_b0_rejects_evidence_that_breaks_the_frozen_settings(self):
        self.jasper.engine_jobs = 2
        self.jasper.push(B0_POLICY, event(NATIVE_TARGET, "initialized", "proven"))
        with patch("civ.runner.run", self.jasper):
            report = run_b0(self.job, self.root, self.manifest())
        self.assertEqual(report["case_status"], "error")
        self.assertFalse(report["evidence_usable"])
        self.assertTrue(any("engine jobs" in reason for reason in report["audit_errors"]))

    def test_b0_script_must_keep_the_pinned_budget_and_roster_guards(self):
        path = self.manifest()
        script = self.root / "b0.tcl"
        original = script.read_text(encoding="utf-8")
        for index, (text, reason) in enumerate((
            (original.replace("set prove_limit_seconds 5", "set prove_limit_seconds 60"),
             "set prove_limit_seconds 5"),
            (original.replace("type assume", "type assert"), "type assume"),
            (original + "\nassume -name extra {step}\n", "forbidden assume"),
        )):
            with self.subTest(reason=reason):
                script.write_text(text, encoding="utf-8")
                with patch("civ.runner.run", self.jasper), self.assertRaisesRegex(ValueError, reason):
                    run_b0(self.root / ("b0-%d" % index), self.root, path)
        self.assertEqual(self.jasper.calls, [])

    # BH ---------------------------------------------------------------------

    def test_bh_requests_a_candidate_batch_without_injecting_a_seed(self):
        report = self.start()
        self.assertEqual(report["arm"], "BH")
        self.assertEqual(report["method_path"], "global_helper")
        self.assertEqual(report["target_status"], {NATIVE_TARGET: "awaiting_response"})
        self.assertEqual(report["case_status"], "awaiting_response")
        self.assertEqual(report["audit_errors"], [])
        self.assertEqual(report["flow"]["phases"], ["initial", "sst"])
        self.assertEqual(report["flow"]["initial_verdict"], "inconclusive")
        self.assertEqual(report["flow"]["native_query_target"], FLOW_TARGET)
        # Both arms run under the same recorded serial resource policy and first budget.
        self.assertEqual([(call["jobs"], call["timeout"], call["queue_timeout"])
                          for call in self.jasper.calls], [(1, 35, 300)] * 2)
        self.assertIn("civ::prove $target initialized -time_limit 5s", self.jasper.scripts[0])
        pending = pending_request(self.job)
        self.assertEqual(pending["request_sha256"], report["flow"]["request_sha256"])
        self.assertEqual((pending["round"], pending["max_candidates"], pending["max_rounds"]),
                         (1, 2, 2))
        payload = json.loads(Path(pending["request_path"]).read_text())
        context = payload["context"]
        self.assertEqual(payload["max_candidates"], 2)
        self.assertEqual(context["sources"]["rtl.sv"], DESIGN.read_text())
        self.assertEqual(context["target"], FLOW_TARGET)
        self.assertEqual(context["prior_helper_checks"], [])
        self.assertEqual(context["sst_helpers"], [])
        self.assertIn("$enddefinitions", context["trace"]["vcd"])
        # The naming contract names this elaboration and the property namespace only.
        naming = context["signal_naming"]
        self.assertEqual(naming["elaborated_top"], "m2_connected")
        self.assertEqual(naming["property_namespace"]["original_target"], FLOW_TARGET)
        self.assertEqual(naming["trace_names"]["remove_leading_prefix"], "m2_connected.")
        self.assertEqual(naming["trace_names"]["mapping_status"], "omitted_no_declarations")
        # Only the unchanged RTL and the partial CTI carry design detail: no seed,
        # no expected relation and no pre-filled candidate reaches the model.
        self.assertNotIn("candidates", context)
        # Everything except the unchanged RTL and the partial CTI waveform.
        carrier = json.dumps({
            key: context[key] for key in
            ("environment", "reset", "target", "clock", "mode", "prior_helper_checks", "sst_helpers")
        })
        for seed in ("gray_count", "binary_count", "shadow_count", "flip_mask", "bad", "^"):
            self.assertNotIn(seed, carrier)
            self.assertNotIn(seed, payload["instructions"])
        self.assertNotIn("==", payload["instructions"])

    def test_bh_closes_p_only_with_an_independently_proven_helper(self):
        final = self.prove_through_resume()
        self.assertEqual(final["case_status"], "proved")
        self.assertEqual(final["target_status"], {NATIVE_TARGET: "proved"})
        self.assertEqual(final["audit_errors"], [])
        self.assertTrue(final["evidence_usable"])
        self.assertEqual(final["flow"]["admitted_helpers"], [GOOD])
        self.assertEqual(final["flow"]["phases"],
                         ["initial", "sst", "candidate", "candidate", "final"])
        attempt, = final["cost"]["attempts"]
        self.assertEqual(attempt["response_origin"], "claude-cli")
        self.assertEqual(attempt["selected_helpers"], [GOOD])
        self.assertEqual([row["id"] for row in attempt["candidate_checks"]], [GOOD, FALSE])
        self.assertEqual([row["verdict"] for row in attempt["candidate_checks"]],
                         ["proven", "refuted"])
        self.assertEqual(attempt["returned_candidates"], [GOOD, FALSE])
        self.assertIsNone(attempt["model_seconds"])
        self.assertEqual(final["cost"]["response_batches_received"], 1)
        self.assertEqual(final["cost"]["generation_requests_submitted"], 1)
        self.assertIsNone(final["cost"]["actual_model_calls"])
        self.assertEqual(final["evaluation_scope"]["stage"], "plumbing")

    def test_offline_fixture_batch_is_never_counted_as_an_actual_model_call(self):
        final = self.prove_through_resume(origin="offline-fixture")
        cost = final["cost"]
        self.assertEqual(cost["response_batches_received"], 1)
        self.assertEqual(cost["generation_requests_submitted"], 1)
        self.assertIsNone(cost["actual_model_calls"])
        self.assertIn("unknown here", cost["model_call_accounting"])
        self.assertIn("not aggregated across hosts", cost["model_call_accounting"])
        attempt, = cost["attempts"]
        self.assertEqual(attempt["response_origin"], "offline-fixture")
        self.assertIsNone(attempt["model_id"])
        self.assertIsNone(attempt["usage"])
        self.assertFalse(attempt["carries_model_metadata"])
        self.assertIsNone(attempt["attested_model_calls"])
        self.assertEqual(attempt["generation_outcome"], "generated")

    def test_request_export_refuses_stale_source_or_changed_request_bytes(self):
        report = self.start()
        pending = pending_request(self.job, self.root)
        self.assertEqual(pending["request_sha256"], report["flow"]["request_sha256"])
        self.assertEqual(pending["request_bytes"],
                         len(Path(pending["request_path"]).read_bytes()))
        request = Path(pending["request_path"])
        original = request.read_bytes()
        request.write_bytes(original + b"\n")
        with self.assertRaisesRegex(ValueError, "do not match the recorded request hash"):
            pending_request(self.job, self.root)
        request.write_bytes(original)
        self.assertEqual(pending_request(self.job, self.root), pending)
        source = self.job / "rtl.sv"
        source.write_text(source.read_text() + "\n// edited after the request\n")
        with self.assertRaisesRegex(ValueError, "context or source changed"):
            pending_request(self.job, self.root)

    def test_bh_initial_success_finishes_without_any_request(self):
        report = self.start(initial="proven")
        self.assertEqual(report["case_status"], "proved")
        self.assertIsNone(report["flow"]["request_path"])
        self.assertEqual(report["cost"]["response_batches_received"], 0)
        self.assertEqual(report["cost"]["generation_requests_submitted"], 0)
        self.assertEqual(report["flow"]["phases"], ["initial"])

    def test_bh_audit_downgrades_a_proof_whose_script_added_an_assumption(self):
        final = self.prove_through_resume()
        self.assertEqual(final["case_status"], "proved")
        queries = json.loads((self.job / "state.json").read_text())["queries"]
        record = json.loads(Path(queries[-1]["record"]).read_text())
        script = Path(record["script"])
        script.write_text(script.read_text() + "\nassume -name injected {!step}\n", encoding="utf-8")
        downgraded = status(self.job)
        self.assertEqual(downgraded["case_status"], "error")
        self.assertEqual(downgraded["target_status"], {NATIVE_TARGET: "error"})
        self.assertFalse(downgraded["evidence_usable"])
        self.assertTrue(any("forbidden assume" in reason for reason in downgraded["audit_errors"]))

    def test_mode_switch_and_identity_drift_are_refused(self):
        report = self.start()
        request_sha = report["flow"]["request_sha256"]
        response = self.response((GOOD, "shadow_count == binary_count",
                                  ["shadow_count", "binary_count"]))
        before = len(self.jasper.calls)
        with patch("civ.runner.run", self.jasper):
            with self.assertRaisesRegex(ValueError, "exact current"):
                resume_bh(self.job, response, "0" * 64, "offline-fixture")
            staged = self.root / "job-case" / "design.sv"
            staged.write_text(staged.read_text() + "\n// edited\n")
            with self.assertRaisesRegex(ValueError, "identity drifted: staged_sha256"):
                resume_bh(self.job, response, request_sha, "offline-fixture")
            staged.write_bytes(DESIGN.read_bytes())
            manifest = self.root / "case.json"
            manifest.write_text(manifest.read_text().replace('"initial": 5', '"initial": 4'))
            with self.assertRaisesRegex(ValueError, "identity drifted|prove limit"):
                resume_bh(self.job, response, request_sha, "offline-fixture")
        self.assertEqual(len(self.jasper.calls), before)
        self.jasper.push(B0_POLICY, event(NATIVE_TARGET, "initialized", "proven"))
        with patch("civ.runner.run", self.jasper):
            with self.assertRaises(OSError):
                run_b0(self.job, self.root, MANIFEST)
            baseline = run_b0(self.root / "b0job", self.root, self.manifest())
        self.assertEqual(baseline["case"]["case_id"], CASE_ID)
        for command in (
            lambda: pending_request(self.root / "b0job"),
            lambda: resume_bh(self.root / "b0job", response, request_sha, "offline-fixture"),
        ):
            with self.assertRaisesRegex(ValueError, "do not apply"):
                command()
