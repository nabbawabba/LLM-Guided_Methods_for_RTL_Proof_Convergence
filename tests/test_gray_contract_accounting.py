"""Offline guards for the opt-in BC and M1 native-call accounting.

No test launches Jasper and no test proves anything. A fake runner writes the
artifacts the lane reads back, so the real ``GrayCutCase`` boundary runs on a
temporary workspace: what is checked here is the measurement wrapper, its
declared semantics and its refusals, never a proof result.
"""

import contextlib
import io
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import uuid

from civ import accounting, accounting_summary, m2_accounting, m2_counter
from civ import gray_contract_accounting as measure
from civ import shared_gray_cut as gray
from civ import shared_gray_global as bh
from civ.generation import digest, json_bytes
from examples.shared_gray import run_bc, run_cut, run_m1


CONTRACT_EXPRESSION = "binary_count == gray_count"
HELPER_EXPRESSION = "binary_count == b.count"
STUB_VERSION = "jasper-stub-2026.11"


def contract_candidate():
    """One admissible contract candidate. It is not an answer and proves nothing."""
    return gray.admit_generated(
        CONTRACT_EXPRESSION, candidate_id="c_measurement_probe",
        rationale="A vocabulary-valid expression used only to exercise the measured boundary.",
    )


def helper_candidate():
    return gray.admit_helper(
        HELPER_EXPRESSION, candidate_id="h_measurement_probe",
        rationale="A vocabulary-valid expression used only to exercise the measured boundary.",
    )


class FakeRunner:
    """Stand in for ``civ.runner.run``: write what the lane reads, launch nothing.

    Every call gets its own run id and its own run directory, so two measured
    calls are two physical runs and never collapse into a duplicate.
    """

    MISSING = "queue_timeout_was_not_passed"

    def __init__(self, root):
        self.root = Path(root)
        self.calls = []

    def __call__(self, script, label, *, timeout=None, jobs=None, workspace_root=None,
                 queue_timeout=MISSING):
        script = Path(script)
        body = script.read_bytes()
        plan = json.loads(script.with_suffix(".json").read_bytes())
        self.calls.append({
            "script": str(script), "script_sha256": digest(body), "label": label,
            "timeout": timeout, "jobs": jobs, "workspace_root": workspace_root,
            "queue_timeout": queue_timeout,
        })
        run_id = f"{label}-{len(self.calls):02d}-{uuid.uuid4().hex[:12]}"
        run_dir = self.root / "runs" / run_id
        run_dir.mkdir(parents=True)
        (run_dir / "manifest.json").write_bytes(json_bytes({
            "script": str(script.resolve(strict=True)), "script_sha256": digest(body),
            "label": label, "engine_jobs": jobs, "queue_seconds": 0.25,
        }))
        (run_dir / run_cut.REPORT).write_bytes(json_bytes({"version": STUB_VERSION}))
        (run_dir / "console.log").write_text("synthetic console output\n", encoding="utf-8")
        (run_dir / "script-completed").write_text("", encoding="utf-8")
        kind = plan["query_kind"]
        events = [
            {"event": "proof_policy", "engine_mode": "auto",
             "prove_time_limit": plan["proof_time_limit_seconds"]},
            {"event": "property", "property": plan["context"]["target"], "query_kind": kind,
             "status": "proven", "validity_status": "proven", "raw_reason": "proven",
             "helper": "0", "sst": "1" if kind == gray.SST_KIND else "0", "target_bound": "0",
             "time": 0.125},
        ]
        return {
            "outcome": "completed", "returncode": 0, "run_id": run_id, "run_dir": str(run_dir),
            "events": events, "elapsed_seconds": 1.5, "sources_changed": False,
            "retained_slot": None, "error": None, "artifact_errors": [],
        }


class CaseIdentityTest(unittest.TestCase):
    """One original benchmark across the arms, checked against their constants."""

    def test_the_lane_reports_the_benchmark_identity_the_other_arms_report(self):
        self.assertEqual(measure.CASE_ID, m2_accounting.CASE_ID)
        self.assertEqual(measure.CASE_ID, "shared_gray_m2_connected")

    def test_the_arms_pin_the_same_original_rtl_and_original_assertion(self):
        self.assertEqual(gray.DESIGN_SHA256, bh.RTL_SHA256)
        self.assertEqual(gray.DESIGN_SHA256, m2_counter.SOURCE_PINS["design.sv"])
        self.assertEqual(
            gray.DESIGN_SHA256,
            "35a5321eb4f98caec959ed510b103ff09ce94685d4c0a168941cc9867130ca26",
        )
        self.assertEqual(gray.ORIGINAL_TARGET, m2_counter.P)

    def test_the_cut_target_is_the_reviewed_mapping_of_that_original_assertion(self):
        self.assertEqual(gray.TARGET_MAPPING,
                         ((m2_counter.P, gray.HOST_ORIGINAL_TARGET),))
        self.assertEqual(gray.host_target(m2_counter.P), gray.HOST_ORIGINAL_TARGET)
        self.assertNotEqual(gray.HOST_ORIGINAL_TARGET, m2_counter.P)

    def test_the_arm_and_role_carry_the_elaboration_not_the_case_id(self):
        self.assertEqual(sorted(measure.ARM_PHASES), [measure.BC, measure.M1])
        scopes = {scope for _, scope, _ in measure.PHASE_PLAN.values()}
        self.assertEqual(scopes, {measure.RETAINED_CUT, measure.CONNECTED_UNCUT,
                                  measure.PROVIDER_GROUP})
        self.assertIn("not a claim that the arms were run as a matched performance comparison",
                      measure.CASE_IDENTITY_NOTE)


class PhaseSemanticsTest(unittest.TestCase):
    """The declared table itself: one purpose per phase, refusals before anything."""

    def test_every_phase_declares_one_backend_purpose_and_a_scope(self):
        for phase, (purpose, scope, operations) in measure.PHASE_PLAN.items():
            with self.subTest(phase=phase):
                self.assertIn(purpose, accounting.PURPOSES["jasper"])
                self.assertNotEqual(purpose, accounting.MIXED)
                self.assertIn(scope, (measure.RETAINED_CUT, measure.CONNECTED_UNCUT,
                                      measure.PROVIDER_GROUP))
                self.assertTrue(operations)
                for name, role in operations:
                    self.assertTrue(name)
                    self.assertIn(role, (purpose, measure.ASSUMPTION))

    def test_the_eight_phases_are_exactly_the_launched_phases(self):
        self.assertEqual(sorted(measure.PHASE_PLAN), [
            "anchor", "conditional", "cut", "provider", "provider-helper",
            "provider-sst", "provider-with-helpers", "replay",
        ])
        source = (run_cut.HERE / "run_cut.py").read_text(encoding="utf-8")
        for phase in measure.PHASE_PLAN:
            with self.subTest(phase=phase):
                self.assertIn(f'"{phase}"', source)

    def test_the_two_cover_queries_share_a_purpose_and_differ_by_role(self):
        anchor = measure.phase_plan(measure.BC, "anchor")
        replay = measure.phase_plan(measure.BC, "replay")
        self.assertEqual(anchor[0], replay[0])
        self.assertEqual(anchor[0], measure.REPLAY)
        self.assertEqual(anchor[1], measure.CONNECTED_UNCUT)
        self.assertEqual(measure.phase_facts("anchor")["replay_role"],
                         "reachable_anchor_control")
        self.assertEqual(measure.phase_facts("replay")["replay_role"],
                         "exact_connected_failure_replay")

    def test_the_step_query_is_a_cti_and_the_support_proofs_say_what_they_prove(self):
        self.assertEqual(measure.phase_plan(measure.M1, "provider-sst")[0], measure.CTI)
        for phase in ("provider", "provider-with-helpers", "provider-helper"):
            with self.subTest(phase=phase):
                self.assertEqual(measure.phase_plan(measure.M1, phase)[0], measure.SUPPORT)
        self.assertEqual(measure.SUPPORT_KINDS["provider-helper"], "private_provider_helper")
        self.assertEqual(measure.SUPPORT_KINDS["provider"], "cut_interface_contract")

    def test_an_import_of_proved_support_is_not_a_second_proof(self):
        for phase in ("conditional", "provider-with-helpers"):
            with self.subTest(phase=phase):
                _, _, operations = measure.phase_plan(measure.M1, phase)
                roles = [role for _, role in operations]
                self.assertEqual(roles.count(measure.ASSUMPTION), 1)
                imported = [name for name, role in operations if role == measure.ASSUMPTION]
                self.assertTrue(imported[0].startswith("assume_"))
                self.assertIn(phase, measure.ASSUMPTION_TARGETS)

    def test_a_foreign_or_unknown_phase_or_arm_is_refused(self):
        for phase in ("provider-sst", "provider-helper", "provider-with-helpers"):
            with self.subTest(phase=phase):
                with self.assertRaisesRegex(ValueError, "does not run"):
                    measure.phase_plan(measure.BC, phase)
        with self.assertRaisesRegex(ValueError, "Unknown shared Gray contract proof phase"):
            measure.phase_plan(measure.M1, "sst_p")
        with self.assertRaisesRegex(ValueError, "Unknown shared Gray contract arm"):
            measure.phase_plan("BH", "cut")
        with self.assertRaisesRegex(ValueError, "Unknown shared Gray contract arm"):
            measure.task_factory("BH", "run-1")
        with self.assertRaisesRegex(ValueError, "run group"):
            measure.task_factory(measure.BC, "   ")


class MeasuredLaunchTests(unittest.TestCase):
    """The real GrayCutCase boundary on a temporary workspace. No Jasper runs."""

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        (self.workspace / "cadencerc").write_text("# synthetic setup\n", encoding="utf-8")
        patcher = patch.dict(os.environ, {"CIV_WORKSPACE_ROOT": str(self.workspace)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.accounting_dir = self.root / "accounting"
        self.fake = FakeRunner(self.root)
        runner_patch = patch.object(run_cut.runner, "run", self.fake)
        runner_patch.start()
        self.addCleanup(runner_patch.stop)

    def recorder(self):
        return accounting.recorder_for(self.accounting_dir, "development_control")

    def case(self, name, *, arm=measure.M1, mode=None, measured=True, group="gray-run-1",
             origin=None, fixtures=(), factory=None, recorder=None):
        mode = mode or (run_cut.M1_MODE if arm == measure.M1 else run_cut.BC_MODE)
        if not measured:
            return run_cut.GrayCutCase.create(self.workspace / name, None, mode)
        recorder = self.recorder() if recorder is None else recorder
        if factory is None:
            factory = measure.task_factory(arm, group, origin=origin, fixtures=fixtures)
        return run_cut.GrayCutCase.create(
            self.workspace / name, None, mode, recorder=recorder, task_factory=factory,
        )

    def tasks(self, final=True):
        suffix = ".start.json" if not final else ".json"
        return [
            json.loads(path.read_bytes())
            for path in sorted((self.accounting_dir / "tasks").glob("*" + suffix))
            if final != path.name.endswith(".start.json")
        ]

    # --- the default path stays exactly what it was ---------------------------

    def test_an_unmeasured_job_launches_the_same_unchanged_runner_call(self):
        case = self.case("plain-job", measured=False)
        self.assertIsNone(case.recorder)
        self.assertIsNone(case.task_factory)
        case.cut()
        self.assertEqual(len(self.fake.calls), 1)
        call = self.fake.calls[0]
        self.assertEqual(call["label"], "shared-gray-cut")
        self.assertEqual(call["jobs"], 1)
        self.assertEqual(call["timeout"],
                         run_cut.WATCHDOG_MARGIN + run_cut.LIMITS["cut_seconds"])
        self.assertEqual(call["workspace_root"], case.workspace)
        # The queue timeout stays omitted, so the runner's own default applies.
        self.assertEqual(call["queue_timeout"], FakeRunner.MISSING)
        self.assertFalse(self.accounting_dir.exists())

    def test_a_harness_built_case_keeps_the_class_defaults(self):
        """A test harness that never runs __init__ still measures nothing."""
        case = object.__new__(run_cut.GrayCutCase)
        self.assertIsNone(case.recorder)
        self.assertIsNone(case.task_factory)
        self.assertIsNone(run_cut.GrayCutCase.recorder)
        self.assertIsNone(run_cut.GrayCutCase.task_factory)

    def test_the_measured_path_passes_the_same_arguments_as_the_plain_path(self):
        """The same pinned job, the same phase, once unmeasured and once measured.

        One job is used for both calls on purpose: a proof script sources this
        job's own loader, so two jobs could not produce the same script bytes
        and comparing them would prove nothing about the wrapper.
        """
        plain = self.case("same-job", measured=False)
        plain.cut()
        measured = run_cut.GrayCutCase(
            plain.job, recorder=self.recorder(),
            task_factory=measure.task_factory(measure.M1, "gray-run-1"),
        )
        measured.cut()
        self.assertEqual(len(self.fake.calls), 2)
        first, second = self.fake.calls
        # Same job, same phase, same commands: the generated bytes are identical
        # and only the durable script sequence number differs.
        self.assertEqual(first["script_sha256"], second["script_sha256"])
        self.assertEqual(Path(first["script"]).name, "01-cut.tcl")
        self.assertEqual(Path(second["script"]).name, "02-cut.tcl")
        self.assertEqual(Path(first["script"]).parent, Path(second["script"]).parent)
        for key in ("label", "timeout", "jobs", "queue_timeout"):
            with self.subTest(argument=key):
                self.assertEqual(first[key], second[key])
        self.assertEqual(first["workspace_root"], second["workspace_root"])
        self.assertEqual(second["queue_timeout"], FakeRunner.MISSING)
        self.assertEqual(self.tasks()[0]["qualifiers"]["script_sha256"],
                         second["script_sha256"])
        record = self.tasks()[0]
        self.assertIsNone(record["requested"]["queue_timeout_seconds"])
        self.assertIs(record["qualifiers"]["queue_timeout_passed"], False)

    # --- one record per external call ----------------------------------------

    def test_one_task_is_published_for_each_external_call(self):
        case = self.case("recorded-job", origin=None)
        case.cut()
        case.anchor_control(gray.anchor_control_samples())
        case.contract(contract_candidate())
        case.helper(helper_candidate())
        case.provider_sst(contract_candidate())
        records = self.tasks()
        self.assertEqual(len(records), 5)
        self.assertEqual([record["qualifiers"]["phase"] for record in records].count("cut"), 1)
        by_phase = {record["qualifiers"]["phase"]: record for record in records}
        self.assertEqual(sorted(by_phase), [
            "anchor", "cut", "provider", "provider-helper", "provider-sst",
        ])
        self.assertEqual(by_phase["cut"]["purpose"], measure.ORIGINAL)
        self.assertEqual(by_phase["anchor"]["purpose"], measure.REPLAY)
        self.assertEqual(by_phase["provider"]["purpose"], measure.SUPPORT)
        self.assertEqual(by_phase["provider-helper"]["purpose"], measure.SUPPORT)
        self.assertEqual(by_phase["provider-sst"]["purpose"], measure.CTI)
        self.assertEqual(by_phase["cut"]["role_scope"], measure.RETAINED_CUT)
        self.assertEqual(by_phase["anchor"]["role_scope"], measure.CONNECTED_UNCUT)
        self.assertEqual(by_phase["provider-sst"]["role_scope"], measure.PROVIDER_GROUP)
        for phase, record in by_phase.items():
            with self.subTest(phase=phase):
                self.assertEqual(record["backend"], "jasper")
                self.assertEqual(record["purpose_mix"], [])
                self.assertEqual(record["process_status"], "completed")
                self.assertIsNone(record["proof_outcome"])
                self.assertEqual(record["launch"]["count"], 1)
                self.assertEqual(record["primary_interval"], "wrapper_span")
                self.assertTrue(record["evidence_usable"])
                self.assertEqual(record["execution_class"], "development_control")
                self.assertEqual(record["group_id"], "gray-run-1")
                self.assertEqual(record["arm"], measure.M1)
                self.assertEqual(record["case_id"], measure.CASE_ID)
        self.assertEqual(
            len({record["artifacts"]["run_id"] for record in records}), 5,
        )
        self.assertEqual(len({record["artifacts"]["run_dir"] for record in records}), 5)

    def test_each_record_keeps_the_native_target_and_query_kind_of_its_own_call(self):
        case = self.case("identity-job")
        case.cut()
        case.contract(contract_candidate())
        cut, contract = sorted(self.tasks(), key=lambda record: record["attempt"])
        self.assertEqual(cut["qualifiers"]["query_kind"], gray.CUT_KIND)
        self.assertEqual(cut["qualifiers"]["top"], gray.CUT_HOST)
        self.assertEqual(cut["targets"], [gray.HOST_ORIGINAL_TARGET])
        self.assertEqual(contract["qualifiers"]["query_kind"], gray.CONTRACT_KIND)
        self.assertEqual(contract["qualifiers"]["top"], gray.GROUP_TOP)
        self.assertEqual(contract["targets"],
                         [gray.contract_target(contract_candidate())])
        self.assertEqual(
            contract["qualifiers"]["script_sha256"],
            digest((case.job / "02-provider.tcl").read_bytes()),
        )
        self.assertEqual(
            contract["qualifiers"]["proof_time_limit_seconds"],
            run_cut.LIMITS["provider_seconds"],
        )
        self.assertEqual(
            contract["qualifiers"]["process_watchdog_seconds"],
            run_cut.WATCHDOG_MARGIN + run_cut.LIMITS["provider_seconds"],
        )
        self.assertEqual(contract["qualifiers"]["engine_jobs_requested"], 1)
        self.assertEqual(contract["qualifiers"]["engine_mode_requested"], "auto")

    def test_attempt_is_the_durable_native_sequence_and_no_round_is_invented(self):
        case = self.case("sequence-job")
        case.cut()
        case.contract(contract_candidate())
        reopened = run_cut.GrayCutCase(
            case.job, recorder=self.recorder(),
            task_factory=measure.task_factory(measure.M1, "gray-run-1", origin="offline-fixture"),
        )
        reopened.helper(helper_candidate())
        records = sorted(self.tasks(), key=lambda record: record["attempt"])
        self.assertEqual([record["attempt"] for record in records], [1, 2, 3])
        for record in records:
            with self.subTest(attempt=record["attempt"]):
                self.assertIsNone(record["iteration"])
                self.assertEqual(record["qualifiers"]["native_sequence"], record["attempt"])
                note = record["qualifiers"]["attempt_note"]
                # The rounds and batches exist above this boundary; they simply
                # do not reach it, and nothing invents them here.
                self.assertIn("not a round or batch index", note)
                self.assertIn("do run contract rounds", note)
                self.assertIn("does run bounded helper batches", note)
                self.assertIn("run_id", note)

    def test_the_case_identity_is_the_benchmark_and_the_job_is_recorded_apart(self):
        case = self.case("identity-fields")
        case.cut()
        qualifiers = self.tasks()[0]["qualifiers"]
        self.assertEqual(qualifiers["case_identity"], {
            "design_sha256": gray.DESIGN_SHA256,
            "wrappers_sha256": gray.WRAPPERS_SHA256,
            "original_target": gray.ORIGINAL_TARGET,
            "host_target": gray.HOST_ORIGINAL_TARGET,
        })
        for value in qualifiers["case_identity"].values():
            self.assertNotIn(str(self.root), str(value))
        self.assertEqual(qualifiers["original_target_mapping"],
                         [[gray.ORIGINAL_TARGET, gray.HOST_ORIGINAL_TARGET]])
        self.assertIn("shared with the B0, BH and M2 arms",
                      qualifiers["case_identity_note"])
        self.assertEqual(qualifiers["job"], str(case.job))
        self.assertEqual(qualifiers["lane_mode"], run_cut.M1_MODE)
        self.assertEqual(qualifiers["case_config_sha256"],
                         digest((case.job / "context.json").read_bytes()))
        self.assertIn("includes the job path", qualifiers["case_config_note"])
        self.assertEqual(qualifiers["loader_sha256"], case.config["loader_sha256"])
        self.assertEqual(qualifiers["support_pins_sha256"],
                         digest(json_bytes(case.config["support_pins"])))
        pinned = {Path(path).name: pin["sha256"]
                  for path, pin in case.config["support_pins"].items()}
        self.assertEqual(qualifiers["driver_sha256"]["run_cut.py"], pinned["run_cut.py"])
        self.assertEqual(qualifiers["driver_sha256"]["run_m1.py"], pinned["run_m1.py"])
        self.assertEqual(qualifiers["driver_sha256"]["shared_gray_m1_flow.py"],
                         pinned["shared_gray_m1_flow.py"])

    def test_a_bc_job_records_the_bc_arm_and_pins_no_m1_controller(self):
        case = self.case("bc-job", arm=measure.BC)
        case.cut()
        record = self.tasks()[0]
        self.assertEqual(record["arm"], measure.BC)
        self.assertEqual(record["case_id"], measure.CASE_ID)
        self.assertEqual(record["qualifiers"]["lane_mode"], run_cut.BC_MODE)
        self.assertNotIn("run_m1.py", record["qualifiers"]["driver_sha256"])

    def test_the_proof_job_never_pins_the_optional_measurement_modules(self):
        case = self.case("unpinned-job")
        names = {Path(path).name for path in case.config["support_pins"]}
        self.assertNotIn("accounting.py", names)
        self.assertNotIn("gray_contract_accounting.py", names)

    # --- what the record may claim about models -------------------------------

    def test_a_saved_response_proves_nothing_about_upstream_model_calls(self):
        case = self.case("origin-job", origin="offline-fixture")
        case.cut()
        qualifiers = self.tasks()[0]["qualifiers"]
        self.assertEqual(qualifiers["controller_model_calls"], 0)
        self.assertEqual(qualifiers["upstream_model_calls"], "unknown")
        self.assertEqual(qualifiers["declared_response_origin"], "offline-fixture")
        self.assertEqual(qualifiers["declared_probe_fixtures"], [])
        self.assertIn("stay unknown", qualifiers["upstream_model_calls_note"])
        self.assertIn("not a count of model calls", qualifiers["upstream_model_calls_note"])

    def test_an_invocation_that_read_no_response_declares_no_origin(self):
        case = self.case("start-job")
        case.cut()
        qualifiers = self.tasks()[0]["qualifiers"]
        self.assertIsNone(qualifiers["declared_response_origin"])
        self.assertEqual(qualifiers["upstream_model_calls"], "unknown")

    def test_a_probe_records_its_fixture_paths_literally_and_no_origin(self):
        fixtures = (self.root / "contract-fixture.json", self.root / "helper-fixture.json")
        case = self.case("probe-job", fixtures=fixtures)
        case.provider_sst(contract_candidate())
        qualifiers = self.tasks()[0]["qualifiers"]
        self.assertEqual(qualifiers["declared_probe_fixtures"],
                         [str(path) for path in fixtures])
        self.assertIsNone(qualifiers["declared_response_origin"])
        self.assertEqual(qualifiers["upstream_model_calls"], "unknown")

    def test_phases_of_one_job_may_carry_different_declared_origins(self):
        case = self.case("first-origin", origin="offline-fixture")
        case.cut()
        reopened = run_cut.GrayCutCase(
            case.job, recorder=self.recorder(),
            task_factory=measure.task_factory(measure.M1, "gray-run-1", origin="second-response"),
        )
        reopened.contract(contract_candidate())
        origins = {
            record["qualifiers"]["phase"]: record["qualifiers"]["declared_response_origin"]
            for record in self.tasks()
        }
        self.assertEqual(origins, {"cut": "offline-fixture", "provider": "second-response"})

    # --- the declared plan is a plan ------------------------------------------

    def test_the_operation_list_is_a_declared_plan_not_observed_events(self):
        case = self.case("plan-job")
        case.contract(contract_candidate())
        record = self.tasks()[0]
        self.assertEqual(record["qualifiers"]["operations_basis"],
                         measure.OPERATIONS_BASIS)
        self.assertIn("only authority on what happened",
                      record["qualifiers"]["operations_note"])
        self.assertEqual(
            [entry["operation"] for entry in record["qualifiers"]["operation_targets"]],
            list(record["operations"]),
        )
        self.assertIn("export_group_counterexample_if_requested", record["operations"])

    def test_an_imported_assumption_names_what_it_imported(self):
        factory = measure.task_factory(measure.M1, "gray-run-1")
        meta = factory(
            phase="provider-with-helpers", top=gray.GROUP_TOP,
            query_kind=gray.CONTRACT_KIND, target="GRAY_CONTRACT_x",
            budget_seconds=15, watchdog_seconds=60, script_sha256="0" * 64, sequence=4,
            config={"case": {}, "support_pins": {}},
        )
        entries = {entry["operation"]: entry for entry in meta.qualifiers["operation_targets"]}
        imported = entries["assume_certified_provider_helpers"]
        self.assertEqual(imported["role"], measure.ASSUMPTION)
        self.assertEqual(imported["target"], "certified_provider_helpers")
        self.assertEqual(entries["prove_contract_under_certified_helpers"]["target"],
                         "GRAY_CONTRACT_x")
        self.assertEqual(meta.qualifiers["attempt_kind"],
                         "contract_retry_under_certified_helpers")

    def test_the_record_points_at_its_run_and_claims_no_acceptance(self):
        case = self.case("join-job")
        case.cut()
        record = self.tasks()[0]
        self.assertIn("authority on whether the result was accepted",
                      record["qualifiers"]["join_note"])
        self.assertEqual(record["qualifiers"]["binding"], "unbound_standalone")
        self.assertIsNone(record["proof_outcome"])
        attestation = json.loads((case.job / "01-cut-attestation.json").read_bytes())
        self.assertEqual(attestation["run_id"], record["artifacts"]["run_id"])

    # --- refusals, all of them before the launch ------------------------------

    def test_a_phase_the_arm_cannot_run_is_refused_before_any_launch(self):
        case = self.case("bc-armed-job", mode=run_cut.M1_MODE, arm=measure.BC)
        with self.assertRaisesRegex(ValueError, "does not run"):
            case.helper(helper_candidate())
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.tasks(), [])
        self.assertEqual(self.tasks(final=False), [])

    def test_a_factory_that_returns_the_wrong_thing_is_refused_before_any_launch(self):
        for name, factory in (
            ("not_metadata", lambda **_: {"backend": "jasper"}),
            ("wrong_backend", lambda **_: accounting.TaskMeta(
                backend="llm", purpose="generate_contract", case_id="x", arm="M1")),
        ):
            with self.subTest(factory=name):
                case = self.case(f"typed-{name}", factory=factory)
                with self.assertRaisesRegex(ValueError, "Jasper TaskMeta"):
                    case.cut()
                self.assertEqual(self.fake.calls, [])

    def test_an_enabled_recorder_without_a_factory_is_refused_before_any_launch(self):
        case = run_cut.GrayCutCase.create(
            self.workspace / "factoryless", None, run_cut.M1_MODE, recorder=self.recorder(),
        )
        with self.assertRaisesRegex(ValueError, "task metadata factory"):
            case.cut()
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.tasks(), [])

    def test_a_null_recorder_measures_nothing_and_needs_no_factory(self):
        case = run_cut.GrayCutCase.create(
            self.workspace / "null-recorder", None, run_cut.M1_MODE,
            recorder=accounting.recorder_for(),
        )
        case.cut()
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual(self.fake.calls[0]["queue_timeout"], FakeRunner.MISSING)
        self.assertFalse(self.accounting_dir.exists())

    def test_a_publication_failure_keeps_the_one_call_and_never_relaunches(self):
        recorder = self.recorder()
        case = self.case("publication-job", recorder=recorder)
        with patch.object(recorder, "write_final", side_effect=ValueError("disk full")):
            with self.assertRaisesRegex(ValueError, "disk full"):
                case.cut()
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual(self.tasks(), [])
        started = self.tasks(final=False)
        self.assertEqual(len(started), 1)
        self.assertEqual(started[0]["qualifiers"]["phase"], "cut")
        self.assertEqual(started[0]["state"], "started")
        # The call is not relabelled and the lane publishes no attestation for it.
        self.assertFalse((case.job / "01-cut-attestation.json").exists())

    # --- what the summarizer may say about these records ----------------------

    def test_the_summary_groups_the_lane_without_claiming_a_case_latency(self):
        case = self.case("summarized-job", group="gray-run-7")
        case.cut()
        case.contract(contract_candidate())
        summary = accounting_summary.summarize(self.accounting_dir)
        self.assertEqual(len(summary["cases"]), 1)
        reported = summary["cases"][0]
        self.assertEqual(reported["case_id"], measure.CASE_ID)
        self.assertEqual(reported["arm"], measure.M1)
        self.assertEqual(reported["group_id"], "gray-run-7")
        self.assertEqual(reported["grouping"],
                         "standalone_tasks_by_case_arm_and_declared_group")
        self.assertIsNone(reported["experiment_id"])
        self.assertIsNone(reported["case_latency_seconds"])
        self.assertEqual(reported["case_latency_status"], accounting_summary.UNKNOWN_LATENCY)
        self.assertEqual(reported["task_count"], 2)
        self.assertEqual(reported["accumulated_task_time"]["jasper"]["evidenced_calls"], 2)
        self.assertEqual(summary["duplicate_runs"], [])
        self.assertEqual(summary["counts"]["experiments"], 0)
        self.assertEqual(summary["counts"]["trusted_tasks"], 2)

    def test_two_declared_groups_stay_separate_cases(self):
        self.case("group-a", group="gray-run-a").cut()
        self.case("group-b", group="gray-run-b").cut()
        summary = accounting_summary.summarize(self.accounting_dir)
        self.assertEqual(sorted(case["group_id"] for case in summary["cases"]),
                         ["gray-run-a", "gray-run-b"])
        self.assertEqual(summary["duplicate_runs"], [])


class DriverRoutingTests(unittest.TestCase):
    """The two CLIs: which verbs take the flags, and what they forward."""

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.job = self.root / "job"
        self.accounting_dir = self.root / "accounting"
        self.response = self.root / "response.json"
        self.response.write_bytes(json_bytes({"candidates": []}))
        self.contract_fixture = self.root / "contract-fixture.json"
        self.helper_fixture = self.root / "helper-fixture.json"

    def measured(self, group="gray-run-9"):
        return ("--accounting-dir", str(self.accounting_dir),
                "--execution-class", "attended_manual", "--group-id", group)

    REPORT = {"status": "finished"}

    def route(self, module, action, *flags):
        """Run one CLI action with every proof step replaced by a mock."""
        argv = [action, "--job", str(self.job), *flags]
        if action == "resume":
            argv += ["--response", str(self.response), "--request-sha256", "a" * 64]
        elif action == "probe-capability":
            argv += ["--contract-fixture", str(self.contract_fixture),
                     "--helper-fixture", str(self.helper_fixture)]
        with contextlib.ExitStack() as stack:
            cls = stack.enter_context(patch.object(module, "GrayCutCase"))
            opened = stack.enter_context(patch.object(module, "open_job"))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            opened.return_value.read_state.return_value = {}
            for name in ("report", "pending_request", "status"):
                getattr(opened.return_value, name).return_value = self.REPORT
            if module is run_bc:
                flow = stack.enter_context(patch.object(module, "flow"))
                flow.ContractFlow.return_value.report.return_value = self.REPORT
            else:
                lane = stack.enter_context(patch.object(module, "m1"))
                lane.M1ContractFlow.return_value.report.return_value = self.REPORT
                stack.enter_context(patch.object(
                    module, "fixture_candidates", return_value=(None, None, {})))
                stack.enter_context(patch.object(
                    module, "capability_probe", return_value={"probe_complete": True}))
            status = module.main(argv)
        return status, cls, opened

    def forwarded(self, action, cls, opened):
        return cls.create.call_args.kwargs if action in ("start", "probe-capability") \
            else opened.call_args.kwargs

    def test_both_clis_forward_the_recorder_and_the_factory_on_their_proof_verbs(self):
        for module, arm, actions in (
            (run_bc, measure.BC, ("start", "resume")),
            (run_m1, measure.M1, ("start", "resume", "probe-capability")),
        ):
            for action in actions:
                with self.subTest(module=module.__name__, action=action):
                    status, cls, opened = self.route(module, action, *self.measured())
                    self.assertEqual(status, 0)
                    forwarded = self.forwarded(action, cls, opened)
                    recorder = forwarded["recorder"]
                    self.assertTrue(recorder.enabled)
                    self.assertEqual(recorder.execution_class, "attended_manual")
                    self.assertEqual(recorder.directory, self.accounting_dir)
                    meta = forwarded["task_factory"](
                        phase="cut", top=gray.CUT_HOST, query_kind=gray.CUT_KIND,
                        target=gray.HOST_ORIGINAL_TARGET, budget_seconds=5,
                        watchdog_seconds=50, script_sha256="0" * 64, sequence=1,
                        config={"case": {}, "support_pins": {}},
                    )
                    self.assertIsInstance(meta, accounting.TaskMeta)
                    self.assertEqual((meta.case_id, meta.arm, meta.group_id),
                                     (measure.CASE_ID, arm, "gray-run-9"))

    def test_each_verb_declares_the_origin_or_the_fixtures_of_its_own_invocation(self):
        status, cls, opened = self.route(run_bc, "resume", *self.measured())
        self.assertEqual(status, 0)
        meta = self.declared(opened.call_args.kwargs)
        self.assertEqual(meta.qualifiers["declared_response_origin"], "offline-fixture")
        self.assertEqual(meta.qualifiers["declared_probe_fixtures"], [])
        status, cls, opened = self.route(
            run_bc, "resume", *self.measured(), "--response-origin", "operator-pasted",
        )
        meta = self.declared(opened.call_args.kwargs)
        self.assertEqual(meta.qualifiers["declared_response_origin"], "operator-pasted")
        status, cls, opened = self.route(run_m1, "start", *self.measured())
        meta = self.declared(cls.create.call_args.kwargs)
        self.assertIsNone(meta.qualifiers["declared_response_origin"])
        status, cls, opened = self.route(run_m1, "probe-capability", *self.measured())
        meta = self.declared(cls.create.call_args.kwargs)
        self.assertIsNone(meta.qualifiers["declared_response_origin"])
        self.assertEqual(meta.qualifiers["declared_probe_fixtures"],
                         [str(self.contract_fixture), str(self.helper_fixture)])
        self.assertEqual(meta.qualifiers["controller_model_calls"], 0)
        self.assertEqual(meta.qualifiers["upstream_model_calls"], "unknown")

    def declared(self, forwarded):
        return forwarded["task_factory"](
            phase="cut", top=gray.CUT_HOST, query_kind=gray.CUT_KIND,
            target=gray.HOST_ORIGINAL_TARGET, budget_seconds=5, watchdog_seconds=50,
            script_sha256="0" * 64, sequence=1, config={"case": {}, "support_pins": {}},
        )

    def test_an_unmeasured_invocation_forwards_nothing(self):
        for module, actions in ((run_bc, ("start", "resume")),
                                (run_m1, ("start", "resume", "probe-capability"))):
            for action in actions:
                with self.subTest(module=module.__name__, action=action):
                    status, cls, opened = self.route(module, action)
                    self.assertEqual(status, 0)
                    forwarded = self.forwarded(action, cls, opened)
                    self.assertNotIn("recorder", forwarded)
                    self.assertNotIn("task_factory", forwarded)
        self.assertFalse(self.accounting_dir.exists())

    def test_partial_or_blank_flags_are_refused_before_any_job_is_created(self):
        cases = {
            "no_group": ("--accounting-dir", str(self.accounting_dir),
                         "--execution-class", "attended_manual"),
            "no_class": ("--accounting-dir", str(self.accounting_dir),
                         "--group-id", "gray-run-9"),
            "no_directory": ("--execution-class", "attended_manual",
                             "--group-id", "gray-run-9"),
            "group_only": ("--group-id", "gray-run-9"),
            "blank_group": ("--accounting-dir", str(self.accounting_dir),
                            "--execution-class", "attended_manual", "--group-id", "  "),
        }
        for module, actions in ((run_bc, ("start", "resume")),
                                (run_m1, ("start", "resume", "probe-capability"))):
            for name, flags in cases.items():
                for action in actions:
                    with self.subTest(module=module.__name__, case=name, action=action):
                        with self.assertRaises(SystemExit):
                            self.route(module, action, *flags)
                        self.assertFalse(self.accounting_dir.exists())
                        self.assertFalse(self.job.exists())

    def test_the_read_only_verbs_take_no_accounting_flag_and_write_nothing(self):
        for module, actions in ((run_bc, ("request", "status")),
                                (run_m1, ("request", "status"))):
            for action in actions:
                with self.subTest(module=module.__name__, action=action):
                    with self.assertRaises(SystemExit):
                        self.route(module, action, *self.measured())
                    self.assertFalse(self.accounting_dir.exists())
        for module in (run_bc, run_m1):
            source = (run_cut.HERE / f"{module.__name__.rsplit('.', 1)[-1]}.py").read_text(
                encoding="utf-8")
            with self.subTest(module=module.__name__):
                # The flags are added to the proof verbs only, in one place.
                self.assertEqual(len(re.findall(r"measure\.add_flags\(", source)), 1)


if __name__ == "__main__":
    unittest.main()
