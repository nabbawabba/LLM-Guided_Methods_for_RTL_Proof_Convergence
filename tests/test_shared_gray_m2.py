"""Offline tests for the normal shared-Gray M2 adapter. No Jasper, no model calls."""

from dataclasses import asdict, replace
import fcntl
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from civ import helper_flow, m2_counter, shared_gray_m2 as sgm2
from civ.facts import FactStatus, ProofEvidence
from civ.generation import HELPER_CANDIDATES, Candidate, GenerationRequest, digest, json_bytes
from civ.modular_helpers import MODULAR_STEPS, Attempt, Decision, Phase


VERSION = "2024.12p002"
OTHER = "binary_count == shadow_count"
SPACED_TEMPLATE = "gray_count ==  (binary_count ^ (binary_count >> 1))"
# Opt-in generated-plan fixtures. Deliberately not the reviewed answer: these
# stand in for one model batch in the offline tests and are never a runtime
# fallback anywhere in the adapter.
GENERATED_H = "gray_count != 24'h800000"
G_B = "binary_count != 24'h000001"
G_C = "gray_count != 24'h000002"
PLAN_PAIR = (("h_g_b", G_B), ("h_g_c", G_C))
VCD = (
    "$date today $end\n$version fake $end\n$timescale 1ns $end\n"
    "$scope module m2_connected $end\n"
    "$var wire 1 ! clk $end\n$var wire 24 \" binary_count [23:0] $end\n"
    "$upscope $end\n$enddefinitions $end\n#0\n0!\n"
)


def property_event(target, kind="initialized", **fields):
    event = {
        "event": "property", "property": target, "query_kind": kind, "status": "proven",
        "validity_status": "proven", "raw_reason": "proven", "target_bound": "0",
        "sst": "0", "helper": "0", "engine": "N",
    }
    event.update(fields)
    return event


VERDICT_FIELDS = {
    FactStatus.CONDITIONAL: {},
    FactStatus.REJECTED: {"status": "cex", "validity_status": "cex", "raw_reason": "cex",
                          "trace_id": "7", "trace_length": "3"},
    FactStatus.PENDING: {"status": "undetermined", "validity_status": "unknown",
                         "raw_reason": "time_limit"},
}


def evidence_for(phase, kind="initialized", events=None, errors=(), **fields):
    if events is None:
        events = [property_event(phase.context.target, kind, **fields)]
    return ProofEvidence.from_run(
        {"run_id": "run-" + phase.name, "outcome": "completed", "events": events,
         "sources_changed": False, "artifact_errors": tuple(errors), "retained_slot": None},
        phase.context, query_kind=kind,
    )


def attempt_for(phase, verdict=FactStatus.CONDITIONAL, version=VERSION, fields=None):
    fields = dict(VERDICT_FIELDS[verdict]) if fields is None else fields
    return Attempt(phase, evidence_for(phase, **fields), version)


def batch_response(pairs, signals=("binary_count",)):
    """One response batch with exactly these (id, expression) candidates."""
    return json_bytes({"candidates": [
        {"id": name, "expression": expression, "rationale": "why", "signals": list(signals)}
        for name, expression in pairs
    ]})


def sst_result(run_dir, **overrides):
    """One clean SST result over a real waveform file in run_dir."""
    trace = {"event": "m2_trace", "target": sgm2.P, "trace_id": "4", "tag": "SST",
             "length": "2", "waveform": "m2-sst.vcd"}
    trace.update(overrides)
    return {
        "outcome": "completed", "run_id": "sst-run", "run_dir": str(run_dir),
        "returncode": 0, "error": None, "sources_changed": False, "artifact_errors": [],
        "retained_slot": None,
        "events": [trace, property_event(sgm2.P, "sst", sst="1", trace_id="4 9",
                                         status="undetermined", validity_status="unknown",
                                         raw_reason="time_limit")],
    }


def export_request(case, result):
    """Export one candidate request with the SST phase stubbed by a result."""
    state = {}
    phase = case.phases()["sst_p"]
    with patch.object(case, "launch",
                      return_value=(attempt_for(phase, FactStatus.PENDING), result)):
        status = case.prepare_request(state)
    return status, state


def start_job(case, run_dir, verdict=FactStatus.PENDING):
    """Run the real start(), stubbing only the two native phases it launches.

    Everything a later resume checks - the mode fields, the exported request and
    the recorded Jasper version - is written by the production code path here, so
    a fixture can never claim a mode this job does not have. Returns the start
    state and the phase names it actually launched.
    """
    phases = case.phases()
    calls = []

    def launch(target, expression=None, certificate=None):
        calls.append(target.name)
        if target.name == "initial_p":
            return attempt_for(phases["initial_p"], verdict), {}
        return attempt_for(phases["sst_p"], FactStatus.PENDING), sst_result(run_dir)

    with patch.object(case, "launch", side_effect=launch):
        return case.start(), calls


def start_record(case, request_sha256, **overrides):
    """Write the start state one response must bind to."""
    state = {
        "adapter": sgm2.ADAPTER, "mode": sgm2.MODE, "status": "awaiting_response",
        "case_sha256": case.case_hash, "request_sha256": request_sha256,
        "initial_verdict": FactStatus.PENDING.value, "jasper_version": VERSION,
    }
    state.update(overrides)
    (case.job / "start.json").write_bytes(json_bytes(state))
    return state


class Harness:
    """A SharedGrayCase bound to a temporary job, with native launching stubbed."""

    def __init__(self, job, *, allow_fallback=False, allow_modular=True, force_modular=False,
                 generated_plan=False, verdicts=None, fields=None, errors=None, drop_events=(),
                 case_hash="case-hash"):
        self.case = sgm2.SharedGrayCase.__new__(sgm2.SharedGrayCase)
        self.case.job = Path(job)
        self.case.workspace = Path(job).parent
        self.case.case_hash = case_hash
        self.case.version = VERSION
        self.case.config = {
            "adapter": sgm2.ADAPTER, "mode": sgm2.MODE,
            "allow_global_fallback": allow_fallback, "allow_modular_route": allow_modular,
            "forced_modular": force_modular, "forced_timeout": False,
            "diagnostic_control": sgm2.FORCED_MODE if force_modular else None,
            "generated_plan": generated_plan,
            "job_mode": sgm2.job_mode(force_modular, allow_fallback, generated_plan),
            "environment": {"inputs": "free step; original clk and rst"},
            "naming_metadata": sgm2.naming_metadata(),
        }
        self.case.config_bytes = json_bytes(self.case.config)
        self.case.config_path = Path(job) / "context.json"
        self.case.verify = lambda: None
        self.launched = []
        self.certificates = []
        self.verdicts = verdicts or {}
        self.fields = fields or {}
        self.errors = errors or {}
        self.drop_events = set(drop_events)
        self.case.launch = self.launch

    def launch(self, phase, expression=None, certificate=None):
        if phase.name == "original_conditional" and not self.case.certificate_valid(
            certificate, expression,
        ):
            raise ValueError("Conditional P requires an exact, closed certificate")
        self.launched.append(phase.name)
        self.certificates.append(certificate)
        verdict = self.verdicts.get(phase.name, FactStatus.CONDITIONAL)
        fields = self.fields.get(phase.name, dict(VERDICT_FIELDS[verdict]))
        events = [] if phase.name in self.drop_events else [
            property_event(phase.context.target, "initialized", **fields)
        ]
        evidence = evidence_for(
            phase, events=events, errors=self.errors.get(phase.name, ()),
        )
        return (
            Attempt(phase, evidence, VERSION),
            {"outcome": "completed", "run_id": "run-" + phase.name, "events": events},
        )


class CaseIdentityTests(unittest.TestCase):
    def test_case_identity_is_the_reviewed_shared_gray_source(self):
        fixture = Path(__file__).resolve().parent.parent / "examples" / "m2_counter"
        self.assertEqual(
            {name: digest((fixture / name).read_bytes()) for name in sgm2.SOURCE_PINS},
            sgm2.SOURCE_PINS,
        )
        self.assertEqual(
            sgm2.SOURCE_PINS["design.sv"],
            "35a5321eb4f98caec959ed510b103ff09ce94685d4c0a168941cc9867130ca26",
        )
        self.assertEqual(sgm2.P, "<embedded>::m2_connected.P")
        self.assertEqual((sgm2.TOP, sgm2.TARGET_EXPRESSION, sgm2.CLOCK), ("m2_connected", "!bad", "posedge clk"))
        self.assertIn("reset -expression rst", sgm2.RESET)
        self.assertEqual(sgm2.ENGINE_JOBS, 1)
        self.assertEqual(sgm2.MAX_CANDIDATES, 1)
        self.assertEqual(sgm2.BUDGETS, {
            "initial_p": 5, "sst_p": 5, "direct": 5, "provider_b": 5, "provider_c": 15,
            "alignment": 5, "bridge": 5, "fallback": 10, "original_conditional": 5,
        })
        # The reviewed loader keys its SST branch on this exact phase name.
        self.assertEqual(sgm2.SPECS["sst_p"][0], "m2_connected")
        self.assertIn("sst_p", sgm2.BUDGETS)

    def test_create_refuses_a_changed_fixture_source(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "fixture"
            fixture.mkdir()
            for name in sgm2.SOURCE_PINS:
                shutil.copyfile(m2_counter.FIXTURE / name, fixture / name)
            (fixture / "design.sv").write_bytes(
                (fixture / "design.sv").read_bytes() + b"// edited\n")
            job = root / "job"
            with patch.object(sgm2, "FIXTURE", fixture):
                with self.assertRaisesRegex(ValueError, "differs from the reviewed template"):
                    sgm2.SharedGrayCase.create(job)
            self.assertFalse(job.exists())


class VerifyTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.workspace = Path(scratch.name)
        (self.workspace / "cadencerc").touch()
        self.job = self.workspace / "job"
        self.job.mkdir()
        for name in sgm2.SOURCE_PINS:
            shutil.copyfile(m2_counter.FIXTURE / name, self.job / name)
        shutil.copyfile(m2_counter.PROMPT, self.job / "prompt.md")
        self.case = sgm2.SharedGrayCase.__new__(sgm2.SharedGrayCase)
        self.case.job, self.case.workspace = self.job, self.workspace
        self.case.config = {
            "job": str(self.job), "workspace": str(self.workspace),
            "support_pins": sgm2.support_pins(self.workspace, self.job),
            "naming_metadata": sgm2.naming_metadata(),
        }
        self.case.config_bytes = json_bytes(self.case.config)
        self.case.config_path = self.job / "context.json"
        self.case.config_path.write_bytes(self.case.config_bytes)
        self.case.case_hash = digest(self.case.config_bytes)
        self.case.version = None

    def test_unchanged_inputs_verify(self):
        self.case.verify()

    def test_changed_rtl_or_context_bytes_are_refused(self):
        original = (self.job / "design.sv").read_bytes()
        (self.job / "design.sv").write_bytes(original + b"// edited\n")
        with self.assertRaisesRegex(ValueError, "proof context changed"):
            self.case.verify()
        (self.job / "design.sv").write_bytes(original)
        self.case.config_path.write_bytes(self.case.config_bytes + b"\n")
        with self.assertRaisesRegex(ValueError, "proof context changed"):
            self.case.verify()

    def test_changed_checkout_or_naming_metadata_is_refused(self):
        self.case.config_path.write_bytes(self.case.config_bytes)
        actual = Path(sgm2.runner.__file__)
        alternate = self.workspace / "alternate" / "runner.py"
        alternate.parent.mkdir()
        alternate.write_bytes(actual.read_bytes())
        with patch.object(sgm2.runner, "__file__", str(alternate)):
            with self.assertRaisesRegex(ValueError, "Active checkout"):
                self.case.verify()
        with patch.object(helper_flow, "NAMING_RULE", helper_flow.NAMING_RULE + " changed"):
            with self.assertRaisesRegex(ValueError, "naming metadata changed"):
                self.case.verify()
        self.assertTrue(actual.is_file())


class PhaseBindingTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.harness = Harness(Path(scratch.name))
        self.case = self.harness.case

    def test_static_phases_need_no_expression_and_dynamic_phases_require_one(self):
        self.assertEqual(set(self.case.phases()), {"initial_p", "sst_p"})
        self.assertEqual(set(self.case.phases(OTHER)), set(sgm2.SPECS))
        for name in sgm2.DYNAMIC_PHASES:
            with self.subTest(phase=name):
                with self.assertRaises(ValueError):
                    if name == "original_conditional":
                        sgm2.assumptions_for(name, None)
                    else:
                        sgm2.expression_for(name, None)

    def test_phases_use_the_returned_expression_and_never_the_template(self):
        phases = self.case.phases(OTHER)
        self.assertEqual(sgm2.expression_for("direct", OTHER), OTHER)
        self.assertEqual(sgm2.expression_for("bridge", OTHER), OTHER)
        self.assertEqual(sgm2.assumptions_for("bridge", OTHER), (m2_counter.B, m2_counter.C))
        self.assertEqual(sgm2.assumptions_for("original_conditional", OTHER), (OTHER,))
        self.assertEqual(sgm2.expression_for("provider_b", OTHER), m2_counter.B)
        self.assertEqual(sgm2.expression_for("provider_c", OTHER), m2_counter.C)
        self.assertEqual(sgm2.expression_for("alignment", OTHER), m2_counter.ALIGN)
        for name in sgm2.DYNAMIC_PHASES:
            with self.subTest(phase=name):
                script = sgm2.script_text(phases[name], OTHER)[0].decode("utf-8")
                self.assertIn(OTHER, script)
                self.assertNotIn(m2_counter.H, script)
                self.assertIn("phase.tcl", script)
        self.assertEqual(phases["direct"].context.target, sgm2.HELPER_TARGET)
        self.assertEqual(phases["fallback"].context.target, sgm2.FALLBACK_TARGET)
        self.assertEqual(phases["bridge"].top, "m2_abstract_bridge")
        self.assertEqual(phases["bridge"].context.reset, sgm2.BRIDGE_RESET)
        self.assertEqual(phases["original_conditional"].context.target, sgm2.P)

    def test_expression_identity_reaches_every_dynamic_proof_context(self):
        first = self.case.phases(OTHER)
        second = self.case.phases(SPACED_TEMPLATE)
        for name in sgm2.DYNAMIC_PHASES:
            with self.subTest(phase=name):
                if name == "original_conditional":
                    self.assertNotEqual(first[name].context.environment,
                                        second[name].context.environment)
                else:
                    self.assertNotEqual(first[name].context.scope, second[name].context.scope)
        self.assertEqual(first["provider_b"].context, second["provider_b"].context)

    def test_script_sets_the_reviewed_loader_variables(self):
        phase = self.case.phases(OTHER)["original_conditional"]
        script, context_key = sgm2.script_text(phase, OTHER)
        text = script.decode("utf-8")
        self.assertIn('set phase "original_conditional"', text)
        self.assertIn('set top "m2_connected"', text)
        self.assertIn('set assertion ""', text)
        self.assertIn(f'set assumptions [list "{OTHER}"]', text)
        self.assertIn(f'set context_key "{context_key}"', text)
        self.assertIn('set budget "5s"', text)
        self.assertTrue(text.rstrip().endswith("phase.tcl]"))
        # The reviewed loader creates and audits the native inventory, not this adapter.
        self.assertNotIn("assume -name", text)
        self.assertNotIn("assert -name", text)
        self.assertNotIn("prove", text)


class NativeEvidenceTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.harness = Harness(self.root)
        self.phase = self.harness.case.phases(OTHER)["direct"]
        self.script = self.root / "direct.tcl"
        self.script_bytes, self.context_key = sgm2.script_text(self.phase, OTHER)
        self.script.write_bytes(self.script_bytes)
        self.script_sha = digest(self.script_bytes)
        self.run_dir = self.root / "run"
        self.run_dir.mkdir()
        (self.run_dir / "manifest.json").write_bytes(json_bytes({
            "script": str(self.script.resolve()), "script_sha256": self.script_sha,
        }))
        (self.run_dir / "m2-counter-report.json").write_bytes(json_bytes({"version": VERSION}))

    def result(self, events, **extra):
        data = {
            "run_id": "run-1", "run_dir": str(self.run_dir), "outcome": "completed",
            "returncode": 0, "error": None, "events": events, "sources_changed": False,
            "artifact_errors": [], "retained_slot": None,
        }
        data.update(extra)
        return data

    def marker(self):
        return {"event": "m2_phase", "phase": self.phase.name, "context": self.context_key,
                "target": self.phase.context.target}

    def check(self, events, **extra):
        return sgm2.native_errors(
            self.result(events, **extra), self.phase, self.script, self.script_sha,
            self.context_key, "initialized",
        )

    def test_clean_run_reports_no_errors_and_the_report_version(self):
        errors, properties, version = self.check(
            [self.marker(), property_event(sgm2.HELPER_TARGET)])
        self.assertEqual(errors, [])
        self.assertEqual(len(properties), 1)
        self.assertEqual(version, VERSION)

    def test_native_exit_zero_is_not_a_proof(self):
        cases = {
            "helper_flag": [self.marker(), property_event(sgm2.HELPER_TARGET, helper="1")],
            "target_bound": [self.marker(), property_event(sgm2.HELPER_TARGET, target_bound="2")],
            "wrong_target": [self.marker(), property_event("SOMETHING_ELSE")],
            "sst_instead_of_initialized": [
                self.marker(), property_event(sgm2.HELPER_TARGET, "sst", sst="1")],
            "missing_marker": [property_event(sgm2.HELPER_TARGET)],
            "tool_error": [self.marker(), property_event(sgm2.HELPER_TARGET),
                           {"event": "tool_error", "message": "boom"}],
            "cex_without_trace": [
                self.marker(), property_event(sgm2.HELPER_TARGET, status="cex",
                                              validity_status="cex", raw_reason="cex")],
        }
        for name, events in cases.items():
            with self.subTest(case=name):
                errors, _, _ = self.check(events)
                self.assertTrue(errors)
                attempt = Attempt(
                    self.phase,
                    ProofEvidence.from_run(
                        {"run_id": "r", "outcome": "completed", "events": [],
                         "sources_changed": False, "artifact_errors": errors,
                         "retained_slot": None},
                        self.phase.context, query_kind="initialized"),
                    VERSION,
                )
                self.assertIs(attempt.verdict, FactStatus.PENDING)
        errors, _, _ = self.check([self.marker(), property_event(sgm2.HELPER_TARGET)], returncode=1)
        self.assertTrue(errors)

    def test_script_identity_mismatch_is_an_error(self):
        (self.run_dir / "manifest.json").write_bytes(json_bytes({
            "script": str(self.script.resolve()), "script_sha256": "0" * 64,
        }))
        errors, _, version = self.check([self.marker(), property_event(sgm2.HELPER_TARGET)])
        self.assertIn("Script identity mismatch", errors)
        self.assertEqual(version, VERSION)


class RouteTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def harness(self, **kwargs):
        job = self.root / f"job-{len(list(self.root.iterdir()))}"
        job.mkdir()
        harness = Harness(job, **kwargs)
        return harness

    def route(self, harness, expression):
        # Seeded exactly as resume() seeds it before routing.
        final = {"integrity_notes": [], "original_status": "pending"}
        request = b'{"request": "bytes"}'
        with patch.object(harness.case, "certificate_valid", return_value=True):
            harness.case.route_candidate(
                final, Candidate("h_x", expression, "why", ("a",)),
                digest(request), b'{"response": "bytes"}',
            )
        return final

    def test_direct_literal_attempt_runs_first_for_an_unrecognized_expression(self):
        harness = self.harness(verdicts={"direct": FactStatus.PENDING})
        final = self.route(harness, OTHER)
        self.assertEqual(harness.launched, ["direct"])
        self.assertEqual(final["modular_route_support"], "unsupported_modular")
        self.assertEqual(final["route"], "unsupported_modular")
        self.assertEqual(final["decision_route"], "unrepresentable")
        self.assertEqual(final["helper_status"], "pending")
        self.assertNotIn("certificate", final)
        self.assertEqual(final["selected_expression"], OTHER)
        self.assertEqual(final["applied_expression"], OTHER)
        self.assertEqual(final["m2_interaction"], "none_helper_unestablished")

    def test_direct_proof_wins_and_records_no_modular_interaction(self):
        harness = self.harness()
        final = self.route(harness, OTHER)
        self.assertEqual(harness.launched, ["direct", "original_conditional"])
        self.assertEqual(final["route"], "direct")
        self.assertEqual(final["helper_status"], "certified")
        self.assertEqual(final["m2_interaction"], "none_direct_global_proof")
        self.assertEqual(final["original_status"], "proved_with_certified_h")
        certificate = harness.certificates[-1]
        self.assertEqual(certificate.selected_expression, OTHER)
        self.assertEqual(certificate.base.route, "direct")
        self.assertEqual(certificate.modular_support, "unsupported_modular")

    def test_direct_cex_refutes_the_helper_not_the_original(self):
        harness = self.harness(verdicts={"direct": FactStatus.REJECTED})
        final = self.route(harness, SPACED_TEMPLATE)
        self.assertEqual(harness.launched, ["direct"])
        self.assertEqual((final["route"], final["helper_status"]), ("direct", "refuted"))
        self.assertTrue(final["helper_refuted_does_not_refute_original"])
        self.assertEqual(final["original_status"], "pending")
        self.assertNotIn("certificate", final)

    def test_template_candidate_routes_the_fixed_plan_after_a_pending_direct(self):
        harness = self.harness(verdicts={"direct": FactStatus.PENDING})
        final = self.route(harness, SPACED_TEMPLATE)
        self.assertEqual(harness.launched,
                         ["direct", *MODULAR_STEPS, "original_conditional"])
        self.assertEqual(final["route"], "modular")
        self.assertEqual(final["modular_route_support"], "reviewed_gray_encoding_template")
        self.assertEqual(final["m2_interaction"], "fixed_plan_decomposition")
        self.assertEqual(final["original_status"], "proved_with_certified_h")
        certificate = harness.certificates[-1]
        self.assertEqual(certificate.base.route, "modular")
        self.assertEqual(certificate.selected_expression, SPACED_TEMPLATE)
        self.assertEqual([attempt["phase"] for attempt in final["attempts"]],
                         ["direct", *MODULAR_STEPS])

    def test_certified_helper_with_an_initialized_original_cex_refutes_the_original(self):
        """A proved assumption restricts traces, so this CEX is an original trace."""
        for name, expression, verdicts, support in (
            ("direct_support", OTHER,
             {"original_conditional": FactStatus.REJECTED}, "direct"),
            ("modular_support", SPACED_TEMPLATE,
             {"direct": FactStatus.PENDING, "original_conditional": FactStatus.REJECTED},
             "modular"),
        ):
            with self.subTest(case=name):
                harness = self.harness(verdicts=verdicts)
                final = self.route(harness, expression)
                self.assertEqual(harness.launched[-1], "original_conditional")
                self.assertEqual(final["helper_status"], "certified")
                self.assertEqual(final["original_status"], "refuted")
                self.assertNotIn("refuted_under_certified_h", json.dumps(final))
                self.assertEqual(final["integrity_notes"], [])
                record = final["original_refutation"]
                self.assertEqual(record["phase"], "original_conditional")
                self.assertEqual(record["support_route"], support)
                self.assertEqual(record["support_expression"], expression)
                self.assertEqual(record["certificate_sha256"], final["certificate_sha256"])
                self.assertEqual(record["run_id"], "run-original_conditional")
                self.assertEqual(record["trace"], {"trace_id": "7", "trace_length": "3"})
                self.assertIn("restricts traces", record["soundness"])
                self.assertIn("original-environment", record["soundness"])

    def test_helper_and_bridge_counterexamples_never_refute_the_original(self):
        for name, verdicts in (
            ("helper_cex", {"direct": FactStatus.REJECTED}),
            ("bridge_cex", {"direct": FactStatus.PENDING, "bridge": FactStatus.REJECTED}),
            ("provider_cex", {"direct": FactStatus.PENDING, "provider_c": FactStatus.REJECTED}),
        ):
            with self.subTest(case=name):
                harness = self.harness(verdicts=verdicts)
                final = self.route(harness, SPACED_TEMPLATE)
                self.assertNotIn("original_conditional", harness.launched)
                self.assertEqual(final["original_status"], "pending")
                self.assertNotIn("original_refutation", final)
                self.assertNotIn("certificate", final)
                self.assertEqual(final["integrity_notes"], [])

    def test_unusable_conditional_original_evidence_keeps_the_original_pending(self):
        rejected = dict(VERDICT_FIELDS[FactStatus.REJECTED])
        cases = {
            "undetermined": {"verdicts": {"original_conditional": FactStatus.PENDING}},
            "bounded": {"fields": {"original_conditional": dict(rejected, target_bound="4")}},
            "sst_trace": {"fields": {"original_conditional": dict(rejected, sst="1")}},
            "no_property_event": {"drop_events": ("original_conditional",)},
            "gated_out": {"fields": {"original_conditional": rejected},
                          "errors": {"original_conditional": [
                              "Native query evidence did not match the requested phase"]}},
        }
        for name, kwargs in cases.items():
            with self.subTest(case=name):
                harness = self.harness(**kwargs)
                final = self.route(harness, OTHER)
                self.assertEqual(harness.launched, ["direct", "original_conditional"])
                self.assertEqual(final["helper_status"], "certified")
                self.assertEqual(final["original_status"], "pending")
                self.assertNotIn("original_refutation", final)
                self.assertEqual(final["integrity_notes"], [])

    def test_bridge_outcomes_keep_the_original_pending_without_refuting_the_helper(self):
        for verdict, route in ((FactStatus.PENDING, "bridge_pending"),
                               (FactStatus.REJECTED, "bridge_refuted")):
            with self.subTest(verdict=verdict):
                harness = self.harness(verdicts={"direct": FactStatus.PENDING, "bridge": verdict})
                final = self.route(harness, SPACED_TEMPLATE)
                self.assertEqual(harness.launched, ["direct", *MODULAR_STEPS])
                self.assertEqual(final["route"], route)
                self.assertEqual(final["helper_status"], "pending")
                self.assertEqual(final["original_status"], "pending")
                self.assertNotIn("certificate", final)

    def test_fallback_is_off_by_default_and_explicit_when_enabled(self):
        pending = {"direct": FactStatus.PENDING, "provider_c": FactStatus.PENDING}
        closed = self.harness(verdicts=pending)
        self.route(closed, SPACED_TEMPLATE)
        self.assertNotIn("fallback", closed.launched)
        opened = self.harness(allow_fallback=True, verdicts=pending)
        final = self.route(opened, SPACED_TEMPLATE)
        self.assertEqual(opened.launched,
                         ["direct", "provider_b", "provider_c", "fallback", "original_conditional"])
        self.assertEqual(final["route"], "fallback")
        self.assertEqual(final["m2_interaction"], "none_global_fallback")
        self.assertEqual(opened.certificates[-1].base.route, "fallback")

    def test_disabled_modular_route_never_blocks_the_direct_proof(self):
        harness = self.harness(allow_modular=False)
        final = self.route(harness, SPACED_TEMPLATE)
        self.assertEqual(harness.launched, ["direct", "original_conditional"])
        self.assertEqual(final["modular_route_support"], "modular_route_disabled")
        self.assertEqual(final["route"], "direct")
        pending = self.harness(allow_modular=False, verdicts={"direct": FactStatus.PENDING})
        self.route(pending, SPACED_TEMPLATE)
        self.assertEqual(pending.launched, ["direct"])


class ForcedControlTests(unittest.TestCase):
    """The separately labelled forced-modular control on the unseeded adapter."""

    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def harness(self, **kwargs):
        job = self.root / f"job-{len(list(self.root.iterdir()))}"
        job.mkdir()
        return Harness(job, force_modular=True, **kwargs)

    def route(self, harness, expression):
        final = {"integrity_notes": [], "original_status": "pending"}
        with patch.object(harness.case, "certificate_valid", return_value=True):
            harness.case.route_candidate(
                final, Candidate("h_x", expression, "why", ("a",)),
                digest(b"request"), b'{"response": "bytes"}',
            )
        return final

    def test_forced_control_closes_the_plan_without_the_direct_attempt(self):
        harness = self.harness()
        final = self.route(harness, SPACED_TEMPLATE)
        self.assertNotIn("direct", harness.launched)
        self.assertEqual(harness.launched, [*MODULAR_STEPS, "original_conditional"])
        self.assertEqual(final["route"], "modular")
        self.assertEqual(final["helper_status"], "certified")
        self.assertEqual(final["original_status"], "proved_with_certified_h")
        # A forced control is never reported as the unforced interaction.
        self.assertEqual(final["m2_interaction"], "forced_fixed_plan_decomposition")
        self.assertNotEqual(final["m2_interaction"], "fixed_plan_decomposition")
        self.assertTrue(final["forced_diagnostic"])
        self.assertEqual(final["diagnostic_control"], sgm2.FORCED_MODE)
        self.assertEqual(final["job_mode"], sgm2.job_mode(True))
        self.assertFalse(final["job_mode"]["direct_connected_attempt"])
        self.assertIn("unobserved", final["natural_route"])
        self.assertNotIn("forced_unresolved", final)
        # Exactly the four reviewed obligations, bound to the returned text.
        certificate = harness.certificates[-1]
        self.assertEqual([item.phase.name for item in certificate.base.dependencies],
                         list(MODULAR_STEPS))
        self.assertEqual(certificate.base.route, "modular")
        self.assertEqual(certificate.selected_expression, SPACED_TEMPLATE)
        self.assertEqual(final["applied_expression"], SPACED_TEMPLATE)

    def test_forced_control_with_an_unsupported_expression_assumes_nothing(self):
        harness = self.harness()
        final = self.route(harness, OTHER)
        self.assertEqual(harness.launched, [])
        self.assertEqual(final["decision_route"], "unrepresentable")
        self.assertEqual(final["route"], "unsupported_modular")
        self.assertEqual(final["helper_status"], "pending")
        self.assertEqual(final["m2_interaction"], "none_forced_modular_unsupported")
        self.assertIn("unresolved, not refuted", final["forced_unresolved"])
        self.assertEqual(final["attempts"], [])
        self.assertNotIn("certificate", final)
        self.assertEqual(final["original_status"], "pending")
        self.assertFalse(final["helper_refuted_does_not_refute_original"])
        self.assertEqual(final["integrity_notes"], [])

    def test_every_failed_local_or_bridge_phase_leaves_both_unestablished(self):
        for name in MODULAR_STEPS:
            for verdict in (FactStatus.PENDING, FactStatus.REJECTED):
                with self.subTest(phase=name, verdict=verdict.value):
                    harness = self.harness(verdicts={name: verdict})
                    final = self.route(harness, SPACED_TEMPLATE)
                    expected = "refuted" if verdict is FactStatus.REJECTED else "pending"
                    self.assertEqual(final["route"], f"{name}_{expected}")
                    self.assertEqual(final["helper_status"], "pending")
                    self.assertFalse(final["helper_refuted_does_not_refute_original"])
                    self.assertEqual(final["m2_interaction"],
                                     "none_forced_modular_unestablished")
                    self.assertNotIn("original_conditional", harness.launched)
                    self.assertNotIn("certificate", final)
                    self.assertEqual(final["original_status"], "pending")
                    self.assertEqual(harness.launched[-1], name)

    def test_optional_fallback_keeps_honest_labels_and_a_real_certificate(self):
        harness = self.harness(allow_fallback=True)
        final = self.route(harness, OTHER)
        self.assertEqual(harness.launched, ["fallback", "original_conditional"])
        self.assertEqual(final["route"], "fallback")
        self.assertEqual(final["m2_interaction"], "none_global_fallback")
        self.assertTrue(final["forced_diagnostic"])
        self.assertNotIn("forced_unresolved", final)
        # Skipping the direct-first attempt and allowing a later global attempt
        # are reported as the two separate decisions they are.
        self.assertEqual(final["job_mode"], sgm2.job_mode(True, True))
        self.assertFalse(final["job_mode"]["direct_connected_attempt"])
        self.assertTrue(final["job_mode"]["global_fallback_allowed"])
        certificate = harness.certificates[-1]
        self.assertEqual(certificate.base.route, "fallback")
        self.assertEqual([item.phase.name for item in certificate.base.dependencies],
                         ["fallback"])
        self.assertEqual(certificate.modular_support, "unsupported_modular")
        self.assertEqual(final["original_status"], "proved_with_certified_h")

    def test_a_fallback_result_other_than_a_proof_certifies_nothing(self):
        """The three fallback outcomes, as route_helper actually classifies them."""
        refuted = self.harness(allow_fallback=True, verdicts={"fallback": FactStatus.REJECTED})
        final = self.route(refuted, OTHER)
        self.assertEqual(refuted.launched, ["fallback"])
        self.assertEqual(final["route"], "fallback")
        self.assertEqual(final["helper_status"], "refuted")
        # The expression is false; the original target is not.
        self.assertTrue(final["helper_refuted_does_not_refute_original"])
        self.assertEqual(final["original_status"], "pending")
        self.assertNotIn("certificate", final)
        self.assertNotIn("forced_unresolved", final)
        self.assertEqual(final["integrity_notes"], [])

        pending = self.harness(allow_fallback=True, verdicts={"fallback": FactStatus.PENDING})
        final = self.route(pending, OTHER)
        self.assertEqual(pending.launched, ["fallback"])
        self.assertEqual(final["helper_status"], "pending")
        self.assertEqual(final["original_status"], "pending")
        self.assertNotIn("certificate", final)
        self.assertIn("neither established nor refuted", final["forced_unresolved"])

    def test_the_fallback_also_follows_a_fixed_route_that_did_not_close(self):
        harness = self.harness(allow_fallback=True, verdicts={"bridge": FactStatus.PENDING})
        final = self.route(harness, SPACED_TEMPLATE)
        self.assertEqual(harness.launched,
                         [*MODULAR_STEPS, "fallback", "original_conditional"])
        self.assertEqual(final["route"], "fallback")
        self.assertEqual(final["m2_interaction"], "none_global_fallback")
        self.assertEqual(harness.certificates[-1].base.route, "fallback")
        self.assertEqual(final["original_status"], "proved_with_certified_h")

    def test_interaction_labels_separate_forced_from_unforced_routes(self):
        self.assertEqual(sgm2.interaction_label("modular", False), "fixed_plan_decomposition")
        self.assertEqual(sgm2.interaction_label("modular", True),
                         "forced_fixed_plan_decomposition")
        self.assertEqual(sgm2.interaction_label("direct", False), "none_direct_global_proof")
        self.assertEqual(sgm2.interaction_label("fallback", True), "none_global_fallback")
        self.assertEqual(sgm2.interaction_label("bridge_pending", True),
                         "none_forced_modular_unestablished")
        self.assertEqual(sgm2.interaction_label("bridge_pending", False),
                         "none_helper_unestablished")

    def test_contradictory_or_malformed_diagnostic_metadata_is_refused(self):
        job = self.root / "refused"
        with self.assertRaisesRegex(ValueError, "contradictory"):
            sgm2.SharedGrayCase.create(job, allow_modular=False, force_modular=True)
        self.assertFalse(job.exists())
        with self.assertRaises(SystemExit):
            sgm2.main(["start", "--job", str(job), "--force-modular", "--no-modular"])
        self.assertFalse(job.exists())
        case = self.harness().case
        self.assertTrue(case.consistent_mode())
        healthy = dict(case.config)
        for broken in (
            {"allow_modular_route": False}, {"forced_timeout": True},
            {"diagnostic_control": None}, {"forced_modular": "yes"},
            {"forced_modular": 1}, {"allow_global_fallback": "yes"},
            {"forced_modular": None}, {"allow_modular_route": None},
            # A present null is malformed, unlike an absent historical field.
            {"job_mode": None},
            # The recorded mode record must agree with the flags beside it.
            {"job_mode": sgm2.job_mode(False)},
            {"job_mode": sgm2.job_mode(True, True)},
            {"job_mode": {"mode": sgm2.FORCED_MODE}},
            {"job_mode": "forced"},
            {"job_mode": dict(sgm2.job_mode(True), forced_timeout=True)},
            {"job_mode": dict(sgm2.job_mode(True), direct_connected_attempt=True)},
        ):
            with self.subTest(broken=broken):
                case.config.update(broken)
                self.assertFalse(case.consistent_mode())
                case.config.clear()
                case.config.update(healthy)
                self.assertTrue(case.consistent_mode())
        normal = Harness(self.root / "normal-mode").case
        self.assertTrue(normal.consistent_mode())
        normal.config["diagnostic_control"] = sgm2.FORCED_MODE
        self.assertFalse(normal.consistent_mode())
        # An absent mode record is a historical job and still opens; an explicit
        # null in the same place is malformed and does not.
        legacy = Harness(self.root / "legacy-mode").case
        legacy.config.pop("job_mode")
        self.assertTrue(legacy.consistent_mode())
        self.assertEqual(legacy.expected_job_mode(), sgm2.job_mode(False))
        legacy.config["job_mode"] = None
        self.assertFalse(legacy.consistent_mode())


class CertificateTests(unittest.TestCase):
    def phases(self, case, expression):
        return case.phases(expression)

    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.job = Path(scratch.name) / "job"
        self.job.mkdir()
        self.harness = Harness(self.job)
        self.case = self.harness.case
        self.request = GenerationRequest.create(
            instructions="candidate only", max_candidates=1, task=HELPER_CANDIDATES,
            context={"sources": {}, "target": {}, "environment": {}, "clock": "posedge clk",
                     "reset": sgm2.RESET, "trace": {}, "case_sha256": self.case.case_hash},
        )
        (self.job / "request.json").write_bytes(self.request.payload)
        self.candidate = Candidate("h_x", OTHER, "why", ("binary_count",))
        self.response = json_bytes({"candidates": [{
            "id": "h_x", "expression": OTHER, "rationale": "why", "signals": ["binary_count"],
        }]})
        evidence = self.job / "response-accepted" / "generation"
        evidence.mkdir(parents=True)
        (evidence / "response.raw").write_bytes(self.response)
        self.phases_map = self.case.phases(OTHER)
        self.decision = Decision("direct", "certified", (attempt_for(self.phases_map["direct"]),))
        self.certificate = sgm2.certify(
            self.decision, self.phases_map, self.case.case_hash,
            digest(self.request.payload), digest(self.response), self.candidate,
        )

    def test_certificate_binds_the_expression_request_and_response(self):
        self.assertIsNotNone(self.certificate)
        self.assertEqual(self.certificate.selected_expression, OTHER)
        self.assertEqual(self.certificate.expression_sha256, digest(OTHER.encode()))
        self.assertEqual(self.certificate.base.request_sha256, digest(self.request.payload))
        self.assertEqual(self.certificate.base.response_sha256, digest(self.response))
        self.assertTrue(self.case.certificate_valid(self.certificate, OTHER))

    def test_certificate_is_invalid_for_a_substituted_expression_or_response(self):
        self.assertFalse(self.case.certificate_valid(self.certificate, m2_counter.H))
        self.assertFalse(self.case.certificate_valid(
            replace(self.certificate, selected_expression=m2_counter.H), m2_counter.H))
        self.assertFalse(self.case.certificate_valid(
            replace(self.certificate, expression_sha256="0" * 64), OTHER))
        self.assertFalse(self.case.certificate_valid(
            replace(self.certificate, base=replace(self.certificate.base, case_sha256="other")),
            OTHER))
        self.assertFalse(self.case.certificate_valid(
            replace(self.certificate, base=replace(self.certificate.base, jasper_version="old")),
            OTHER))
        self.assertFalse(self.case.certificate_valid(None, OTHER))
        (self.job / "response-accepted" / "generation" / "response.raw").write_bytes(
            json_bytes({"candidates": [{
                "id": "h_x", "expression": m2_counter.H, "rationale": "why",
                "signals": ["gray_count"],
            }]}))
        self.assertFalse(self.case.certificate_valid(self.certificate, OTHER))

    def test_modular_certificate_requires_the_reviewed_template(self):
        attempts = tuple(attempt_for(self.phases_map[name]) for name in MODULAR_STEPS)
        modular = Decision("modular", "certified", attempts)
        self.assertIsNone(sgm2.certify(
            modular, self.phases_map, self.case.case_hash, digest(self.request.payload),
            digest(self.response), self.candidate,
        ))
        template_phases = self.case.phases(SPACED_TEMPLATE)
        template_attempts = tuple(attempt_for(template_phases[name]) for name in MODULAR_STEPS)
        certificate = sgm2.certify(
            Decision("modular", "certified", template_attempts), template_phases,
            self.case.case_hash, digest(self.request.payload), digest(self.response),
            Candidate("h_t", SPACED_TEMPLATE, "why", ("gray_count",)),
        )
        self.assertIsNotNone(certificate)
        self.assertEqual(certificate.base.dependencies, template_attempts)

    def test_pending_or_incomplete_dependencies_never_certify(self):
        pending = Decision(
            "direct", "certified",
            (attempt_for(self.phases_map["direct"], FactStatus.PENDING),),
        )
        self.assertIsNone(sgm2.certify(
            pending, self.phases_map, self.case.case_hash, "req", "res", self.candidate))
        uncertified = Decision("direct", "pending", (attempt_for(self.phases_map["direct"]),))
        self.assertIsNone(sgm2.certify(
            uncertified, self.phases_map, self.case.case_hash, "req", "res", self.candidate))
        unversioned = Decision("direct", "certified", (
            attempt_for(self.phases_map["direct"], version=None),))
        self.assertIsNone(sgm2.certify(
            unversioned, self.phases_map, self.case.case_hash, "req", "res", self.candidate))
        template_phases = self.case.phases(SPACED_TEMPLATE)
        template_candidate = Candidate("h_t", SPACED_TEMPLATE, "why", ("gray_count",))
        attempts = [attempt_for(template_phases[name]) for name in MODULAR_STEPS]
        attempts[1] = replace(attempts[1], tool_version="2024.12p001")
        self.assertIsNone(sgm2.certify(
            Decision("modular", "certified", tuple(attempts)), template_phases,
            self.case.case_hash, "req", "res", template_candidate))
        missing = Decision("modular", "certified", tuple(
            attempt_for(template_phases[name]) for name in MODULAR_STEPS[:-1]))
        self.assertIsNone(sgm2.certify(
            missing, template_phases, self.case.case_hash, "req", "res", template_candidate))

    def test_conditional_original_refuses_a_missing_certificate(self):
        case = sgm2.SharedGrayCase.__new__(sgm2.SharedGrayCase)
        case.job, case.workspace = self.job, self.job.parent
        case.case_hash, case.version = self.case.case_hash, VERSION
        case.config = dict(self.case.config)
        case.config_bytes, case.config_path = self.case.config_bytes, self.case.config_path
        case.verify = lambda: None
        with self.assertRaisesRegex(ValueError, "exact, closed certificate"):
            case.launch(self.phases_map["original_conditional"], OTHER, None)
        self.assertFalse((self.job / "original_conditional.tcl").exists())


class RequestAndResumeTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.job = self.root / "job"
        self.job.mkdir()
        shutil.copyfile(m2_counter.FIXTURE / "design.sv", self.job / "design.sv")
        shutil.copyfile(m2_counter.PROMPT, self.job / "prompt.md")
        self.harness = Harness(self.job)
        self.case = self.harness.case
        self.run_dir = self.root / "run"
        self.run_dir.mkdir()
        (self.run_dir / "m2-sst.vcd").write_text(VCD, encoding="utf-8")

    def sst_result(self, **overrides):
        return sst_result(self.run_dir, **overrides)

    def prepare(self, result=None, case=None):
        case = case or self.case
        return export_request(case, self.sst_result() if result is None else result)

    def forced_case(self, **kwargs):
        """The same job files, opened as the labelled forced control."""
        return Harness(self.job, force_modular=True, **kwargs).case

    def test_the_normal_request_wording_and_policy_are_unchanged(self):
        for name, case in (("default", self.case),
                           ("with_fallback", Harness(self.job, allow_fallback=True).case)):
            with self.subTest(case=name):
                (self.job / "request.json").unlink(missing_ok=True)
                status, _ = self.prepare(case=case)
                self.assertEqual(status, "awaiting_response")
                record = json.loads((self.job / "request.json").read_bytes())
                # Normal mode always attempts the direct proof first, so its
                # wording stays correct and byte-identical in both cases.
                self.assertEqual(
                    record["instructions"],
                    (self.job / "prompt.md").read_text(encoding="utf-8")
                    + sgm2.INSTRUCTION_NOTE,
                )
                self.assertEqual(record["context"]["candidate_policy"], sgm2.CANDIDATE_POLICY)
                self.assertNotIn("job_mode", record["context"])

    def test_the_forced_request_with_the_opt_in_fallback_says_so(self):
        case = self.forced_case(allow_fallback=True)
        status, _ = self.prepare(case=case)
        self.assertEqual(status, "awaiting_response")
        payload = (self.job / "request.json").read_bytes()
        record = json.loads(payload)
        instructions = record["instructions"]
        self.assertEqual(
            instructions,
            (self.job / "prompt.md").read_text(encoding="utf-8")
            + sgm2.FORCED_INSTRUCTION_NOTE + sgm2.FORCED_FALLBACK_NOTE,
        )
        # "checked only by the fixed route" is amended, not left standing, and
        # the three real outcomes are stated.
        self.assertIn("amends the paragraph above", instructions)
        self.assertIn("separately labelled global attempt", instructions)
        self.assertIn("exactly three possible outcomes", instructions)
        self.assertIn("initialized counterexample", instructions)
        self.assertIn("original target is neither proved nor refuted", instructions)
        self.assertIn("never makes your expression false by itself", instructions)
        self.assertNotIn("proves the exact expression you return", instructions)
        context = record["context"]
        policy = context["candidate_policy"]
        self.assertEqual(policy, sgm2.FORCED_FALLBACK_CANDIDATE_POLICY)
        self.assertIn("global_fallback", policy)
        # The machine-readable policy must not contradict the appended wording.
        self.assertNotEqual(policy["independent_proof"],
                            sgm2.FORCED_CANDIDATE_POLICY["independent_proof"])
        for field in ("independent_proof", "unsupported_expression", "global_fallback"):
            with self.subTest(field=field):
                self.assertNotIn("only through", policy[field])
        self.assertIn("global attempt", policy["independent_proof"])
        self.assertIn("not false on that basis", policy["unsupported_expression"])
        self.assertIn("three outcomes", policy["global_fallback"])
        self.assertIn("refutes neither the original target", policy["global_fallback"])
        self.assertEqual(context["job_mode"], sgm2.job_mode(True, True))
        self.assertTrue(context["job_mode"]["global_fallback_allowed"])
        self.assertFalse(context["job_mode"]["direct_connected_attempt"])
        outside_source = json.dumps(
            {key: value for key, value in context.items() if key != "sources"}, sort_keys=True,
        ) + instructions
        for seed in (m2_counter.H, m2_counter.B, m2_counter.C, m2_counter.ALIGN,
                     "gray_count ==", "binary_count ^", "decomposition", "bridge",
                     "m2_binary_check", "m2_gray_check", "m2_abstract_bridge",
                     "shadow_count", "seed bank", "expected formula", "example answer"):
            with self.subTest(seed=seed):
                self.assertNotIn(seed, outside_source)

    def test_the_forced_request_states_its_actual_task_and_seeds_nothing(self):
        case = self.forced_case()
        status, state = self.prepare(case=case)
        self.assertEqual(status, "awaiting_response")
        payload = (self.job / "request.json").read_bytes()
        self.assertEqual(state["request_sha256"], digest(payload))
        record = json.loads(payload)
        self.assertEqual(record["task"], HELPER_CANDIDATES)
        self.assertEqual(record["max_candidates"], 1)
        instructions = record["instructions"]
        self.assertEqual(
            instructions,
            (self.job / "prompt.md").read_text(encoding="utf-8") + sgm2.FORCED_INSTRUCTION_NOTE,
        )
        # The normal promise of a direct connected proof first is not repeated here.
        self.assertNotIn("proves the exact expression you return", instructions)
        self.assertIn("does not attempt the direct proof", instructions)
        self.assertIn("no route is guaranteed", instructions)
        self.assertIn("empty candidates array", instructions)
        self.assertNotIn("global fallback", instructions)
        context = record["context"]
        self.assertEqual(context["candidate_policy"], sgm2.FORCED_CANDIDATE_POLICY)
        self.assertNotIn("global_fallback", context["candidate_policy"])
        self.assertEqual(context["job_mode"], sgm2.job_mode(True))
        self.assertFalse(context["job_mode"]["direct_connected_attempt"])
        self.assertFalse(context["job_mode"]["global_fallback_allowed"])
        self.assertFalse(context["job_mode"]["forced_timeout"])
        # Same evidence as the normal request, and still no answer or plan.
        self.assertEqual(context["trace"]["vcd"], VCD)
        self.assertEqual(context["case_sha256"], case.case_hash)
        outside_source = json.dumps(
            {key: value for key, value in context.items() if key != "sources"}, sort_keys=True,
        ) + instructions
        for seed in (m2_counter.H, m2_counter.B, m2_counter.C, m2_counter.ALIGN,
                     "gray_count ==", "binary_count ^", "decomposition", "bridge",
                     "m2_binary_check", "m2_gray_check", "m2_abstract_bridge",
                     "shadow_count", "seed bank", "expected formula", "example answer"):
            with self.subTest(seed=seed):
                self.assertNotIn(seed, outside_source)
        self.assertNotIn(m2_counter.H, payload.decode("utf-8"))

    def test_resume_refuses_each_incoherent_recorded_mode_field(self):
        self.prepare()
        sha = digest((self.job / "request.json").read_bytes())
        forced = self.forced_case()
        empty = json_bytes({"candidates": []})
        # Each meaningful mode field is corrupted on its own, in the state of
        # the job it contradicts.
        cases = (
            (self.case, {"forced_modular": True}),
            (self.case, {"forced_modular": "yes"}),
            (self.case, {"forced_modular": 1}),
            # A present null mode flag is malformed, not a historical record.
            (self.case, {"forced_modular": None}),
            (forced, {"forced_modular": None}),
            (self.case, {"forced_timeout": True}),
            (self.case, {"diagnostic_control": sgm2.FORCED_MODE}),
            (self.case, {"job_mode": sgm2.job_mode(True)}),
            (self.case, {"job_mode": dict(sgm2.job_mode(False), forced_timeout=True)}),
            (forced, {"forced_modular": False}),
            (forced, {"forced_modular": "yes"}),
            (forced, {"forced_modular": True, "forced_timeout": True}),
            (forced, {"forced_modular": True, "diagnostic_control": None}),
            (forced, {"forced_modular": True, "job_mode": sgm2.job_mode(False)}),
            (forced, {"forced_modular": True, "job_mode": sgm2.job_mode(True, True)}),
        )
        for case, overrides in cases:
            with self.subTest(forced=case is forced, overrides=sorted(overrides)):
                self.write_state(sha, **overrides)
                with self.assertRaisesRegex(ValueError, "recorded diagnostic mode"):
                    case.resume(empty, sha, "test")
                self.assertFalse((self.job / "response-accepted").exists())
        # A forced job needs its flag: an absent one is not that job's record.
        self.write_state(sha)
        with self.assertRaisesRegex(ValueError, "recorded diagnostic mode"):
            forced.resume(empty, sha, "test")
        # The coherent records of both modes still resume, including a start
        # record that predates the mode fields entirely.
        self.write_state(sha)
        self.assertEqual(self.case.resume(empty, sha, "test")["route"], "no_valid_candidate")
        shutil.rmtree(self.job / "response-accepted")
        self.write_state(sha, forced_modular=True,
                         diagnostic_control=sgm2.FORCED_MODE,
                         job_mode=sgm2.job_mode(True))
        self.assertEqual(forced.resume(empty, sha, "test")["route"], "no_valid_candidate")

    def test_request_carries_the_case_evidence_and_no_seeded_answer(self):
        status, state = self.prepare()
        self.assertEqual(status, "awaiting_response")
        payload = (self.job / "request.json").read_bytes()
        self.assertEqual(state["request_sha256"], digest(payload))
        record = json.loads(payload)
        self.assertEqual(record["task"], HELPER_CANDIDATES)
        self.assertEqual(record["max_candidates"], 1)
        context = record["context"]
        self.assertIn("m2_binary_provider", context["sources"]["design.sv"])
        self.assertEqual(context["target"]["native"], sgm2.P)
        self.assertEqual(context["target"]["expression"], "!bad")
        self.assertEqual(context["trace"]["kind"], "sst_induction_gap")
        self.assertEqual(context["trace"]["vcd"], VCD)
        self.assertEqual(context["signal_naming"]["elaborated_top"], "m2_connected")
        self.assertEqual(
            context["signal_naming"]["trace_names"]["trace_to_expression_names"],
            {"m2_connected.binary_count": "binary_count", "m2_connected.clk": "clk"},
        )
        self.assertEqual(context["naming_metadata"], sgm2.naming_metadata())
        self.assertEqual(context["case_sha256"], self.case.case_hash)
        self.assertEqual(context["candidate_policy"]["max_candidates"], 1)
        # The source is forwarded byte for byte, with nothing appended to it.
        self.assertEqual(digest(context["sources"]["design.sv"].encode("utf-8")),
                         digest((self.job / "design.sv").read_bytes()))
        # Outside the source, nothing names the historical answer or its decomposition.
        # (`gray_count ==` legitimately occurs inside the unchanged RTL itself.)
        outside_source = json.dumps(
            {key: value for key, value in context.items() if key != "sources"}, sort_keys=True,
        ) + record["instructions"]
        for seed in (m2_counter.H, m2_counter.B, m2_counter.C, m2_counter.ALIGN,
                     "gray_count ==", "binary_count ^", "Return it only if", "seed bank",
                     "expected formula", "example answer"):
            with self.subTest(seed=seed):
                self.assertNotIn(seed, outside_source)
        self.assertNotIn(m2_counter.H, payload.decode("utf-8"))
        for promised in ("at most one candidate", "proves the exact expression you return",
                         "rewrites nothing", "empty candidates array"):
            with self.subTest(promised=promised):
                self.assertIn(promised, record["instructions"])

    def test_unusable_sst_evidence_produces_no_request(self):
        for name, result in {
            "wrong_waveform": self.sst_result(waveform="other.vcd"),
            "wrong_target": self.sst_result(target="OTHER"),
            "wrong_tag": self.sst_result(tag=""),
            "unlinked_trace": self.sst_result(trace_id="11"),
        }.items():
            with self.subTest(case=name):
                status, _ = self.prepare(result)
                self.assertEqual(status, "sst_unavailable")
                self.assertFalse((self.job / "request.json").exists())
        dirty = self.sst_result()
        dirty["artifact_errors"] = ["native evidence problem"]
        self.assertEqual(self.prepare(dirty)[0], "sst_unavailable")

    def write_state(self, request_sha256, **overrides):
        return start_record(self.case, request_sha256, **overrides)

    def test_resume_binds_the_exact_request_and_accepts_one_batch_only(self):
        self.prepare()
        payload = (self.job / "request.json").read_bytes()
        sha = digest(payload)
        self.write_state(sha)
        empty = json_bytes({"candidates": []})
        with self.assertRaisesRegex(ValueError, "exact saved shared Gray request"):
            self.case.resume(empty, "0" * 64, "test")
        self.write_state(sha, status="finished")
        with self.assertRaisesRegex(ValueError, "exact saved shared Gray request"):
            self.case.resume(empty, sha, "test")
        self.write_state(sha, jasper_version=None)
        with self.assertRaisesRegex(ValueError, "Missing Jasper version"):
            self.case.resume(empty, sha, "test")
        self.write_state(sha)
        final = self.case.resume(empty, sha, "test-origin")
        self.assertEqual(final["route"], "no_valid_candidate")
        self.assertEqual(final["helper_status"], "none")
        self.assertEqual(final["original_status"], "pending")
        self.assertEqual(final["m2_interaction"], "none_no_candidate")
        self.assertEqual(self.harness.launched, [])
        self.assertEqual(final["model_call_accounting"]["response_batches_accepted"], 1)
        self.assertIn("unknown", final["model_call_accounting"]["actual_model_calls"])
        self.assertTrue((self.job / "summary.json").is_file())
        with self.assertRaisesRegex(ValueError, "already accepted a response batch"):
            self.case.resume(empty, sha, "test-origin")

    def test_concurrent_resume_is_refused_while_the_job_is_locked(self):
        self.prepare()
        sha = digest((self.job / "request.json").read_bytes())
        self.write_state(sha)
        with (self.job / ".lock").open("a") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(OSError):
                self.case.resume(json_bytes({"candidates": []}), sha, "test")
        self.assertFalse((self.job / "response-accepted").exists())

    def test_tampered_saved_request_is_refused(self):
        self.prepare()
        payload = (self.job / "request.json").read_bytes()
        sha = digest(payload)
        self.write_state(sha)
        (self.job / "request.json").write_bytes(payload + b"\n")
        with self.assertRaisesRegex(ValueError, "exact saved shared Gray request"):
            self.case.resume(json_bytes({"candidates": []}), sha, "test")


class StartClassificationTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.job = Path(scratch.name) / "job"
        self.job.mkdir()
        self.harness = Harness(self.job)
        self.case = self.harness.case

    def start_with(self, verdict, case=None):
        case = case or self.case
        phase = case.phases()["initial_p"]
        calls = []

        def launch(target, expression=None, certificate=None):
            calls.append(target.name)
            return attempt_for(phase if target.name == "initial_p" else target, verdict), {}

        with patch.object(case, "launch", side_effect=launch), \
                patch.object(case, "prepare_request", return_value="awaiting_response"):
            state = case.start()
        return state, calls

    def test_original_proved_or_refuted_needs_no_generation(self):
        proved, calls = self.start_with(FactStatus.CONDITIONAL)
        self.assertEqual(proved["status"], "original_proved")
        self.assertEqual(proved["m2_interaction"], "none_original_proved_without_a_helper")
        self.assertEqual(calls, ["initial_p"])
        refuted, calls = self.start_with(FactStatus.REJECTED)
        self.assertEqual(refuted["status"], "original_refuted")
        self.assertEqual(calls, ["initial_p"])
        self.assertNotIn("request_sha256", refuted)

    def test_pending_original_requests_one_candidate(self):
        pending, calls = self.start_with(FactStatus.PENDING)
        self.assertEqual(pending["status"], "awaiting_response")
        self.assertFalse(pending["forced_modular"])
        self.assertFalse(pending["forced_timeout"])
        self.assertEqual(pending["initial_original_status"], "pending_before_any_helper")
        self.assertEqual(pending["job_mode"], sgm2.job_mode(False))
        self.assertEqual(pending["jasper_version"], VERSION)
        self.assertIn("budget_scope", pending)
        self.assertTrue((self.job / "start.json").is_file())

    def test_the_forced_control_still_decides_the_original_target_first(self):
        """No forced run skips initial P, shortens it or fabricates a gap."""
        forced = Harness(self.job, force_modular=True).case
        for verdict, status, label in (
            (FactStatus.CONDITIONAL, "original_proved", "proved_before_any_helper"),
            (FactStatus.REJECTED, "original_refuted", "refuted_before_any_helper"),
        ):
            with self.subTest(verdict=verdict.value):
                state, calls = self.start_with(verdict, forced)
                self.assertEqual(calls, ["initial_p"])
                self.assertEqual(state["status"], status)
                self.assertEqual(state["initial_original_status"], label)
                self.assertNotIn("request_sha256", state)
                self.assertTrue(state["forced_modular"])
                self.assertFalse(state["forced_timeout"])
                self.assertEqual(state["diagnostic_control"], sgm2.FORCED_MODE)
                self.assertIn("none_original", state["m2_interaction"])
        pending, calls = self.start_with(FactStatus.PENDING, forced)
        self.assertEqual(calls, ["initial_p"])
        self.assertEqual(pending["status"], "awaiting_response")
        self.assertEqual(pending["initial_original_status"], "pending_before_any_helper")
        self.assertEqual(pending["job_mode"], sgm2.job_mode(True))
        self.assertFalse(pending["forced_timeout"])


class PlanAdmissionTests(unittest.TestCase):
    """Role-labelled admission of one generated local-guarantee batch."""

    def candidates(self, pairs, signals=("binary_count",)):
        return tuple(
            Candidate(name, expression, "why", tuple(signals)) for name, expression in pairs
        )

    def test_roles_come_from_the_declared_ids_the_request_asked_for(self):
        admitted = sgm2.admit_plan(self.candidates(PLAN_PAIR))
        self.assertEqual(sorted(admitted), ["provider_b", "provider_c"])
        self.assertEqual(admitted["provider_b"].expression, G_B)
        self.assertEqual(admitted["provider_c"].expression, G_C)
        self.assertEqual(
            [role[:3] for role in sgm2.PLAN_ROLES],
            [("h_g_b", "provider_b", "m2_binary_check"),
             ("h_g_c", "provider_c", "m2_gray_check")],
        )
        # Order in the batch never decides the role.
        swapped = sgm2.admit_plan(self.candidates((("h_g_c", G_C), ("h_g_b", G_B))))
        self.assertEqual(swapped["provider_b"].expression, G_B)
        # A guarantee over the shared history name alone is legitimate: the role
        # is declared, never guessed from the signals an expression uses.
        shadow = sgm2.admit_plan(
            self.candidates((("h_g_b", "shadow_count != 24'h1"), ("h_g_c", G_C))))
        self.assertEqual(shadow["provider_b"].expression, "shadow_count != 24'h1")

    def test_each_expression_is_checked_against_its_own_role_vocabulary(self):
        for name, pairs in (
            ("foreign_name_b", (("h_g_b", "gray_count != 24'h1"), ("h_g_c", G_C))),
            ("foreign_name_c", (("h_g_b", G_B), ("h_g_c", "binary_count != 24'h1"))),
            ("hierarchical", (("h_g_b", "binary_count == b.count"), ("h_g_c", G_C))),
            ("bit_select", (("h_g_b", "binary_count[0] != shadow_count[0]"), ("h_g_c", G_C))),
            ("undeclared_width", (("h_g_b", "binary_count != 32'h1"), ("h_g_c", G_C))),
            ("control_name", (("h_g_b", "step && binary_count != 24'h1"), ("h_g_c", G_C))),
        ):
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    sgm2.admit_plan(self.candidates(pairs))
        # A guarantee naming nothing declared is refused rather than proved.
        with self.assertRaisesRegex(ValueError, "references none of its declared names"):
            sgm2.admit_plan(self.candidates((("h_g_b", "24'h1 != 24'h2"), ("h_g_c", G_C))))

    def test_admission_reads_the_expression_not_the_returned_metadata(self):
        # Metadata naming a foreign signal does not narrow a valid expression.
        admitted = sgm2.admit_plan((
            Candidate("h_g_b", G_B, "why", ("c.count",)),
            Candidate("h_g_c", G_C, "why", ("gray_count",)),
        ))
        self.assertEqual(admitted["provider_b"].expression, G_B)
        self.assertEqual(
            sgm2.referenced_names(G_B, sgm2.declared_interface(
                ("binary_count", "shadow_count"), "m2_binary_check")),
            ("binary_count",),
        )
        # And declared-looking metadata cannot rescue an out-of-role expression.
        with self.assertRaisesRegex(ValueError, "outside the declared"):
            sgm2.admit_plan((
                Candidate("h_g_b", "gray_count != 24'h1", "why", ("binary_count",)),
                Candidate("h_g_c", G_C, "why", ("gray_count",)),
            ))

    def test_missing_extra_duplicate_or_empty_batches_are_refused_in_full(self):
        for name, pairs, message in (
            ("empty", (), "offered no local guarantee"),
            ("one_role", (("h_g_b", G_B),), "exactly the declared role ids"),
            ("extra_role", PLAN_PAIR + (("h_g_x", G_B),), "exactly the declared role ids"),
            ("wrong_id", (("h_g_b", G_B), ("h_other", G_C)), "exactly the declared role ids"),
            ("duplicate", (("h_g_b", G_B), ("h_g_b", G_C)), "Duplicate local guarantee"),
        ):
            with self.subTest(case=name):
                with self.assertRaisesRegex(ValueError, message):
                    sgm2.admit_plan(self.candidates(pairs))

    def test_bridge_representability_decides_whether_a_plan_is_asked_for(self):
        for expression in (GENERATED_H, m2_counter.H, SPACED_TEMPLATE, G_B, G_C,
                           "gray_count != (binary_count ^ shadow_count)"):
            with self.subTest(carried=expression):
                self.assertTrue(sgm2.representable_in_bridge(expression))
        for expression in ("gray_count == b.count", "gray_count != 0", "step && gray_count != 24'h1",
                           "gray_count[0] != 24'h1", "gray_count != 32'h1", "", None):
            with self.subTest(refused=expression):
                self.assertFalse(sgm2.representable_in_bridge(expression))


class GeneratedPlanTests(unittest.TestCase):
    """The opt-in generated local guarantees on the same fixed partition."""

    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.run_dir = self.root / "run"
        self.run_dir.mkdir()
        (self.run_dir / "m2-sst.vcd").write_text(VCD, encoding="utf-8")

    def make_job(self):
        job = self.root / f"job-{len(list(self.root.iterdir()))}"
        job.mkdir()
        shutil.copyfile(m2_counter.FIXTURE / "design.sv", job / "design.sv")
        shutil.copyfile(m2_counter.PROMPT, job / "prompt.md")
        return job

    def harness(self, *, generated_plan=True, **kwargs):
        kwargs.setdefault("verdicts", {"direct": FactStatus.PENDING})
        return Harness(self.make_job(), generated_plan=generated_plan, **kwargs)

    def stage_one(self, harness=None, expression=GENERATED_H, candidate_id="h_x"):
        """Run start() and the first resume, exactly as the CLI does."""
        harness = harness or self.harness()
        case = harness.case
        state, _ = start_job(case, self.run_dir)
        self.assertEqual(state["status"], "awaiting_response")
        final = case.resume(
            batch_response(((candidate_id, expression),)), state["request_sha256"], "h-origin",
        )
        return harness, final

    def complete_plan(self, harness=None, pairs=PLAN_PAIR, expression=GENERATED_H):
        harness, stage = self.stage_one(harness, expression)
        final = harness.case.resume_plan(
            batch_response(pairs), stage["plan_request_sha256"], "plan-origin",
        )
        return harness, final

    def selection(self, pairs=PLAN_PAIR, expression=GENERATED_H):
        return sgm2.Selection(h=expression, g_b=pairs[0][1], g_c=pairs[1][1])

    # --- phase binding -------------------------------------------------------

    def test_generated_phases_assert_and_assume_exactly_the_admitted_texts(self):
        case = self.harness().case
        selection = sgm2.plan_selection(
            GENERATED_H, sgm2.admit_plan((Candidate("h_g_b", G_B, "why", ("binary_count",)),
                                          Candidate("h_g_c", G_C, "why", ("gray_count",)))))
        self.assertEqual((selection.g_b, selection.g_c), (G_B, G_C))
        self.assertEqual(sgm2.expression_for("provider_b", selection), G_B)
        self.assertEqual(sgm2.assumptions_for("provider_b", selection), ())
        self.assertEqual(sgm2.expression_for("provider_c", selection), G_C)
        self.assertEqual(sgm2.assumptions_for("provider_c", selection), ())
        # The fixed obligations are untouched by the generated texts.
        self.assertEqual(sgm2.expression_for("alignment", selection), m2_counter.ALIGN)
        self.assertEqual(sgm2.expression_for("bridge", selection), GENERATED_H)
        self.assertEqual(sgm2.assumptions_for("bridge", selection), (G_B, G_C))
        self.assertEqual(sgm2.assumptions_for("original_conditional", selection),
                         (GENERATED_H,))
        phases = case.phases(selection)
        self.assertEqual([phases[name].top for name in MODULAR_STEPS],
                         ["m2_binary_check", "m2_gray_check", "m2_connected",
                          "m2_abstract_bridge"])
        self.assertEqual([phases[name].context.target for name in MODULAR_STEPS],
                         [sgm2.SPECS[name][1] for name in MODULAR_STEPS])
        self.assertEqual(phases["bridge"].context.reset, sgm2.BRIDGE_RESET)
        self.assertEqual(phases["bridge"].budget_seconds, sgm2.BUDGETS["bridge"])
        # Each generated phase is bound to its own text, not the reviewed one.
        fixed = case.phases(GENERATED_H)
        for name in ("provider_b", "provider_c", "bridge"):
            with self.subTest(phase=name):
                self.assertNotEqual(phases[name].context, fixed[name].context)
        self.assertEqual(phases["alignment"], fixed["alignment"])
        self.assertEqual(phases["direct"], fixed["direct"])

    def test_no_hand_authored_guarantee_reaches_a_generated_phase_script(self):
        case = self.harness().case
        selection = self.selection()
        for name in MODULAR_STEPS:
            script, _ = sgm2.script_text(case.phases(selection)[name], selection)
            text = script.decode("utf-8")
            with self.subTest(phase=name):
                self.assertNotIn(m2_counter.B, text)
                self.assertNotIn(m2_counter.C, text)
        for name in ("provider_b", "provider_c"):
            script, _ = sgm2.script_text(case.phases(selection)[name], selection)
            with self.subTest(phase=name):
                # Each guarantee is proved alone, with nothing assumed.
                self.assertIn("set assumptions [list ]", script.decode("utf-8"))
        bridge, _ = sgm2.script_text(case.phases(selection)["bridge"], selection)
        text = bridge.decode("utf-8")
        self.assertIn(f'set assertion "{GENERATED_H}"', text)
        self.assertIn(f'set assumptions [list "{G_B}" "{G_C}"]', text)
        self.assertLess(text.index(G_B), text.index(G_C))

    # --- stage one -----------------------------------------------------------

    def test_stage_one_attempts_the_direct_proof_before_asking_for_a_plan(self):
        harness, final = self.stage_one()
        job = harness.case.job
        self.assertEqual(harness.launched, ["direct"])
        self.assertEqual(final["status"], "awaiting_plan_response")
        self.assertEqual(final["plan_stage"], "awaiting_plan_response")
        self.assertEqual(final["route"], "awaiting_generated_plan")
        self.assertEqual(final["helper_status"], "pending")
        # The stage-one record never reports a verdict it did not reach.
        self.assertEqual(final["stage_one_route"], "direct")
        self.assertNotIn("decision_route", final)
        self.assertEqual(final["modular_route_support"], sgm2.GENERATED_SUPPORT)
        self.assertEqual(final["m2_interaction"], "none_generated_plan_requested")
        self.assertEqual(final["native_phase_scope"], sgm2.PLAN_PHASE_COUNTS)
        self.assertEqual(final["plan_request_sha256"],
                         digest((job / sgm2.PLAN_REQUEST).read_bytes()))
        self.assertEqual(json.loads((job / sgm2.STAGE_RECORD).read_bytes()), final)
        self.assertNotIn("certificate", final)
        self.assertEqual(final["original_status"], "pending")

    def test_a_direct_proof_closes_a_generated_job_with_no_plan_request(self):
        harness, final = self.stage_one(self.harness(verdicts={}))
        self.assertEqual(harness.launched, ["direct", "original_conditional"])
        self.assertEqual(final["route"], "direct")
        self.assertEqual(final["status"], "finished")
        self.assertEqual(final["plan_stage"], "not_needed_direct_proof")
        self.assertEqual(final["m2_interaction"], "none_direct_global_proof")
        self.assertEqual(final["original_status"], "proved_with_certified_h")
        self.assertIsNone(harness.certificates[-1].plan)
        self.assertFalse((harness.case.job / sgm2.PLAN_REQUEST).exists())

    def test_an_initialized_direct_counterexample_asks_for_no_plan(self):
        harness, final = self.stage_one(
            self.harness(verdicts={"direct": FactStatus.REJECTED}))
        self.assertEqual(harness.launched, ["direct"])
        self.assertEqual(final["helper_status"], "refuted")
        self.assertTrue(final["helper_refuted_does_not_refute_original"])
        self.assertEqual(final["original_status"], "pending")
        self.assertEqual(final["plan_stage"], "not_asked_expression_refuted")
        self.assertEqual(final["m2_interaction"], "none_direct_initialized_counterexample")
        self.assertEqual(final["generated_plan_not_asked"], sgm2.DIRECT_REFUTED_NOTE)
        self.assertFalse((harness.case.job / sgm2.PLAN_REQUEST).exists())
        self.assertNotIn("certificate", final)

    def test_an_expression_the_bridge_cannot_carry_opens_no_plan_stage(self):
        for expression in ("gray_count == b.count", "gray_count != 0"):
            with self.subTest(expression=expression):
                harness, final = self.stage_one(expression=expression)
                self.assertEqual(harness.launched, ["direct"])
                self.assertEqual(final["route"], "unsupported_modular")
                self.assertEqual(final["decision_route"], "unrepresentable")
                self.assertEqual(final["modular_route_support"], "unsupported_modular")
                self.assertEqual(final["plan_stage"], "not_asked_unsupported_expression")
                self.assertEqual(final["m2_interaction"],
                                 "none_generated_plan_unsupported_expression")
                self.assertEqual(final["helper_status"], "pending")
                self.assertFalse(final["helper_refuted_does_not_refute_original"])
                self.assertEqual(final["original_status"], "pending")
                self.assertEqual(final["generated_plan_not_asked"],
                                 sgm2.GENERATED_UNSUPPORTED_NOTE)
                self.assertFalse((harness.case.job / sgm2.PLAN_REQUEST).exists())
                self.assertNotIn("certificate", final)

    def test_an_unsupported_expression_may_use_the_enabled_global_attempt(self):
        harness, final = self.stage_one(
            self.harness(allow_fallback=True), expression="gray_count != 0")
        self.assertEqual(harness.launched, ["direct", "fallback", "original_conditional"])
        self.assertEqual(final["route"], "fallback")
        self.assertEqual(final["m2_interaction"], "none_global_fallback")
        self.assertEqual(final["global_fallback_outcome"],
                         "global_proof_of_the_returned_expression")
        self.assertEqual(final["original_status"], "proved_with_certified_h")
        self.assertIsNone(harness.certificates[-1].plan)
        self.assertEqual(harness.certificates[-1].base.route, "fallback")
        self.assertFalse((harness.case.job / sgm2.PLAN_REQUEST).exists())

    def test_the_forced_generated_control_skips_only_the_direct_attempt(self):
        harness, final = self.stage_one(self.harness(force_modular=True))
        self.assertEqual(harness.launched, [])
        self.assertEqual(final["status"], "awaiting_plan_response")
        self.assertEqual(final["stage_one_route"], "no_phase_attempted")
        self.assertNotIn("decision_route", final)
        self.assertTrue(final["forced_diagnostic"])
        self.assertEqual(final["diagnostic_control"], sgm2.FORCED_MODE)
        self.assertEqual(final["job_mode"], sgm2.job_mode(True, False, True))
        self.assertFalse(final["job_mode"]["direct_connected_attempt"])
        self.assertFalse(final["job_mode"]["forced_timeout"])
        self.assertTrue(final["job_mode"]["generated_local_guarantees"])
        self.assertEqual(final["natural_route"], sgm2.NATURAL_ROUTE_NOTE)
        # The request exists only because initial P and the SST step ran.
        self.assertIn("request_sha256", final)

    def test_a_generated_job_still_decides_the_original_target_first(self):
        """No generated or forced-generated job skips initial P or the SST step."""
        for forced in (False, True):
            with self.subTest(forced=forced):
                decided, calls = start_job(
                    self.harness(force_modular=forced).case, self.run_dir,
                    FactStatus.CONDITIONAL,
                )
                self.assertEqual(calls, ["initial_p"])
                self.assertEqual(decided["status"], "original_proved")
                self.assertTrue(decided["generated_plan"])
                self.assertNotIn("request_sha256", decided)
                pending, calls = start_job(
                    self.harness(force_modular=forced).case, self.run_dir)
                self.assertEqual(calls, ["initial_p", "sst_p"])
                self.assertEqual(pending["status"], "awaiting_response")
                self.assertIn("request_sha256", pending)
                self.assertEqual(pending["job_mode"], sgm2.job_mode(forced, False, True))
                self.assertFalse(pending["forced_timeout"])

    # --- plan stage ----------------------------------------------------------

    def test_a_closed_generated_plan_certifies_four_obligations_and_queries_p(self):
        harness, final = self.complete_plan()
        job = harness.case.job
        self.assertEqual(harness.launched,
                         ["direct", *MODULAR_STEPS, "original_conditional"])
        self.assertEqual(final["status"], "finished")
        self.assertEqual(final["route"], "modular")
        self.assertEqual(final["helper_status"], "certified")
        self.assertEqual(final["m2_interaction"], "generated_plan_decomposition")
        self.assertEqual(final["plan_outcome"],
                         "obligation_proved_from_generated_guarantees")
        self.assertEqual(final["original_status"], "proved_with_certified_h")
        self.assertEqual(final["integrity_notes"], [])
        self.assertEqual([attempt["phase"] for attempt in final["attempts"]],
                         ["direct", *MODULAR_STEPS])
        self.assertEqual(final["model_call_accounting"]["response_batches_accepted"], 2)
        self.assertEqual([record["id"] for record in final["generated_guarantees"]],
                         ["h_g_b", "h_g_c"])
        self.assertEqual(final["generated_guarantees"][0]["referenced_names"],
                         ["binary_count"])
        certificate = harness.certificates[-1]
        self.assertEqual([item.phase.name for item in certificate.base.dependencies],
                         list(MODULAR_STEPS))
        self.assertEqual(certificate.modular_support, sgm2.GENERATED_SUPPORT)
        self.assertEqual(certificate.selected_expression, GENERATED_H)
        plan = certificate.plan
        self.assertEqual((plan.provider_b_id, plan.provider_b_expression), ("h_g_b", G_B))
        self.assertEqual((plan.provider_c_id, plan.provider_c_expression), ("h_g_c", G_C))
        self.assertEqual(plan.provider_b_sha256, digest(G_B.encode("utf-8")))
        self.assertEqual(plan.provider_c_sha256, digest(G_C.encode("utf-8")))
        self.assertEqual(plan.plan_request_sha256,
                         digest((job / sgm2.PLAN_REQUEST).read_bytes()))
        self.assertEqual(plan.plan_response_sha256, digest(batch_response(PLAN_PAIR)))
        self.assertEqual(final["generated_plan_record"], asdict(plan))
        # The mode flag keeps its own key beside the plan record.
        self.assertTrue(final["generated_plan"])
        self.assertTrue(harness.case.certificate_valid(certificate, self.selection()))

    def test_the_generated_route_needs_a_plan_and_no_recognized_formula(self):
        case = self.harness().case
        selection = self.selection()
        phases = case.phases(selection)
        candidate = Candidate("h_x", GENERATED_H, "why", ("gray_count",))
        plan = sgm2.generated_plan_record(
            sgm2.admit_plan((Candidate("h_g_b", G_B, "why", ("binary_count",)),
                             Candidate("h_g_c", G_C, "why", ("gray_count",)))),
            "plan-request-hash", "plan-response-hash",
        )
        modular = Decision("modular", "certified", tuple(
            attempt_for(phases[name]) for name in MODULAR_STEPS))
        self.assertFalse(m2_counter.matches_template(GENERATED_H))
        certificate = sgm2.certify(
            modular, phases, case.case_hash, "req", "res", candidate, plan=plan)
        self.assertIsNotNone(certificate)
        self.assertEqual(certificate.plan, plan)
        # The same four proofs without the plan record have no licence here.
        self.assertIsNone(sgm2.certify(
            modular, phases, case.case_hash, "req", "res", candidate))
        # A plan never licenses a direct or global result.
        for route in ("direct", "fallback"):
            with self.subTest(route=route):
                decision = Decision(route, "certified", (attempt_for(phases[route]),))
                self.assertIsNone(sgm2.certify(
                    decision, phases, case.case_hash, "req", "res", candidate, plan=plan))
        # Every one of the four obligations is required.
        for dropped in MODULAR_STEPS:
            with self.subTest(dropped=dropped):
                kept = tuple(attempt_for(phases[name]) for name in MODULAR_STEPS
                             if name != dropped)
                self.assertIsNone(sgm2.certify(
                    Decision("modular", "certified", kept), phases, case.case_hash,
                    "req", "res", candidate, plan=plan))
        # A pending obligation never certifies either.
        pending = tuple(
            attempt_for(phases[name], FactStatus.PENDING if name == "bridge"
                        else FactStatus.CONDITIONAL)
            for name in MODULAR_STEPS)
        self.assertIsNone(sgm2.certify(
            Decision("modular", "certified", pending), phases, case.case_hash,
            "req", "res", candidate, plan=plan))

    def test_a_swapped_guarantee_or_plan_response_invalidates_the_certificate(self):
        harness, _ = self.complete_plan()
        case, selection = harness.case, self.selection()
        certificate = harness.certificates[-1]
        self.assertTrue(case.certificate_valid(certificate, selection))
        for name, broken in (
            ("other_text", replace(certificate,
                                   plan=replace(certificate.plan, provider_b_expression=OTHER))),
            ("other_id", replace(certificate,
                                 plan=replace(certificate.plan, provider_b_id="h_g_x"))),
            ("other_digest", replace(certificate,
                                     plan=replace(certificate.plan,
                                                  provider_c_sha256="0" * 64))),
            ("other_response", replace(certificate,
                                       plan=replace(certificate.plan,
                                                    plan_response_sha256="0" * 64))),
            ("other_request", replace(certificate,
                                      plan=replace(certificate.plan,
                                                   plan_request_sha256="0" * 64))),
            ("no_plan", replace(certificate, plan=None)),
            ("other_support", replace(certificate, modular_support="reviewed_gray_encoding_template")),
        ):
            with self.subTest(case=name):
                self.assertFalse(case.certificate_valid(broken, selection))
        # The proved selection must be the one the plan record binds.
        self.assertFalse(case.certificate_valid(
            certificate, sgm2.Selection(h=GENERATED_H, g_b=OTHER, g_c=G_C)))
        self.assertFalse(case.certificate_valid(certificate, GENERATED_H))
        # Rewriting the retained plan response breaks the re-derivation.
        (case.job / sgm2.PLAN_ACCEPTED / "generation" / "response.raw").write_bytes(
            batch_response((("h_g_b", OTHER), ("h_g_c", G_C))))
        self.assertFalse(case.certificate_valid(certificate, selection))

    def test_fixed_and_generated_certificates_are_not_interchangeable(self):
        harness, _ = self.complete_plan()
        certificate = harness.certificates[-1]
        selection = self.selection()
        # The same bytes read as a default-mode job: a plan has no licence there.
        plain = Harness(harness.case.job)
        plain.case.version = VERSION
        self.assertFalse(plain.case.certificate_valid(certificate, selection))
        # And a generated job refuses a modular certificate with no plan record.
        self.assertFalse(harness.case.certificate_valid(
            replace(certificate, plan=None), selection))

    def test_local_refutation_insufficiency_and_unknown_are_distinguished(self):
        for name, verdicts, route, outcome, note in (
            ("local_cex", {"provider_b": FactStatus.REJECTED}, "provider_b_refuted",
             "local_guarantee_refuted_obligation_untouched", "guarantee_refuted"),
            ("insufficient_pair", {"bridge": FactStatus.REJECTED}, "bridge_refuted",
             "guarantee_pair_insufficient_for_the_obligation", "plan_insufficient"),
            ("unknown", {"provider_c": FactStatus.PENDING}, "provider_c_pending",
             "unresolved_no_phase_closed", None),
            ("fixed_alignment", {"alignment": FactStatus.REJECTED}, "alignment_refuted",
             "fixed_alignment_obligation_refuted", None),
        ):
            with self.subTest(case=name):
                harness, final = self.complete_plan(self.harness(verdicts={
                    "direct": FactStatus.PENDING, **verdicts}))
                self.assertEqual(final["route"], route)
                self.assertEqual(final["plan_outcome"], outcome)
                self.assertEqual(final["helper_status"], "pending")
                self.assertNotEqual(final["helper_status"], "refuted")
                self.assertFalse(final["helper_refuted_does_not_refute_original"])
                self.assertEqual(final["original_status"], "pending")
                self.assertNotIn("certificate", final)
                self.assertNotIn("original_conditional", harness.launched)
                self.assertEqual(final["m2_interaction"],
                                 "none_generated_plan_unestablished")
                # No global attempt is enabled in these jobs, so none is reported.
                self.assertNotIn("global_fallback_attempted", final)
                self.assertNotIn("fallback", harness.launched)
                if note:
                    # Each negative outcome carries its own named explanation.
                    self.assertEqual(
                        final[note],
                        {"guarantee_refuted": sgm2.GUARANTEE_REFUTED_NOTE,
                         "plan_insufficient": sgm2.PLAN_INSUFFICIENT_NOTE}[note],
                    )

    def test_the_optional_global_fallback_reports_its_three_real_outcomes(self):
        for name, verdict, route, outcome in (
            ("proved", FactStatus.CONDITIONAL, "fallback",
             "global_proof_of_the_returned_expression"),
            ("counterexample", FactStatus.REJECTED, "fallback",
             "initialized_counterexample_the_returned_expression_is_false"),
            ("unknown", FactStatus.PENDING, "bridge_pending",
             "timeout_error_or_unknown_unresolved"),
        ):
            with self.subTest(case=name):
                harness, final = self.complete_plan(self.harness(
                    allow_fallback=True,
                    verdicts={"direct": FactStatus.PENDING,
                              "bridge": FactStatus.PENDING, "fallback": verdict}))
                self.assertIn("fallback", harness.launched)
                self.assertEqual(final["route"], route)
                self.assertEqual(final["global_fallback_outcome"], outcome)
                # An enabled attempt that ends unknown is still recorded as run.
                self.assertTrue(final["global_fallback_attempted"])
                self.assertEqual(final["global_fallback_run"], "run-fallback")
                if verdict is FactStatus.CONDITIONAL:
                    self.assertEqual(final["helper_status"], "certified")
                    self.assertEqual(final["m2_interaction"], "none_global_fallback")
                    self.assertEqual(final["original_status"], "proved_with_certified_h")
                    self.assertIsNone(harness.certificates[-1].plan)
                elif verdict is FactStatus.REJECTED:
                    self.assertEqual(final["helper_status"], "refuted")
                    self.assertTrue(final["helper_refuted_does_not_refute_original"])
                    self.assertEqual(final["original_status"], "pending")
                    self.assertNotIn("certificate", final)
                else:
                    self.assertEqual(final["helper_status"], "pending")
                    self.assertEqual(final["original_status"], "pending")
                    self.assertNotIn("certificate", final)

    def test_a_refused_plan_batch_runs_no_phase_and_refutes_nothing(self):
        for name, pairs, label in (
            ("empty", (), "PLAN_EMPTY_NOTE"),
            ("one_role", (("h_g_b", G_B),), "PLAN_REFUSED_NOTE"),
            ("wrong_role", (("h_g_b", G_B), ("h_other", G_C)), "PLAN_REFUSED_NOTE"),
            ("out_of_vocabulary", (("h_g_b", "gray_count != 24'h1"), ("h_g_c", G_C)),
             "PLAN_REFUSED_NOTE"),
            ("stage_one_answer", (("h_x", GENERATED_H),), "PLAN_REFUSED_NOTE"),
        ):
            with self.subTest(case=name):
                harness, final = self.complete_plan(pairs=pairs)
                self.assertEqual(harness.launched, ["direct"])
                self.assertEqual(final["route"], "plan_refused")
                self.assertEqual(final["helper_status"], "pending")
                self.assertEqual(final["plan_outcome"], "unresolved_no_phase_ran")
                self.assertEqual(final["m2_interaction"], "none_generated_plan_refused")
                self.assertEqual(final["original_status"], "pending")
                self.assertEqual(final["plan_refusal_note"], getattr(sgm2, label))
                self.assertNotIn("certificate", final)
                self.assertNotIn("generated_plan_record", final)
                self.assertNotIn("generated_guarantees", final)
        # An oversized batch is refused by the response budget itself.
        harness, final = self.complete_plan(pairs=PLAN_PAIR + (("h_g_x", G_B),))
        self.assertEqual(final["plan_response_outcome"], "invalid_response")
        self.assertEqual(final["route"], "plan_refused")
        self.assertEqual(final["plan_candidate_count"], 0)
        self.assertIsNotNone(final["plan_generation_error"])
        self.assertEqual(harness.launched, ["direct"])

    def test_a_refused_plan_batch_may_still_use_the_enabled_global_attempt(self):
        harness, final = self.complete_plan(self.harness(allow_fallback=True), pairs=())
        self.assertEqual(harness.launched, ["direct", "fallback", "original_conditional"])
        self.assertEqual(final["route"], "fallback")
        self.assertEqual(final["global_fallback_outcome"],
                         "global_proof_of_the_returned_expression")
        self.assertEqual(final["plan_outcome"], "unresolved_no_phase_ran")
        self.assertEqual(final["original_status"], "proved_with_certified_h")

    # --- two-stage binding ---------------------------------------------------

    def test_the_plan_response_binds_to_the_saved_request_and_is_accepted_once(self):
        harness, stage = self.stage_one()
        case = harness.case
        sha = stage["plan_request_sha256"]
        response = batch_response(PLAN_PAIR)
        for wrong in ("0" * 64, stage["request_sha256"]):
            with self.subTest(sha=wrong):
                with self.assertRaisesRegex(ValueError, "exact saved generated-plan request"):
                    case.resume_plan(response, wrong, "test")
                self.assertFalse((case.job / sgm2.PLAN_ACCEPTED).exists())
        payload = (case.job / sgm2.PLAN_REQUEST).read_bytes()
        (case.job / sgm2.PLAN_REQUEST).write_bytes(payload + b"\n")
        with self.assertRaisesRegex(ValueError, "exact saved"):
            case.resume_plan(response, sha, "test")
        (case.job / sgm2.PLAN_REQUEST).write_bytes(payload)
        final = case.resume_plan(response, sha, "plan-origin")
        self.assertEqual(final["plan_response_origin"], "plan-origin")
        self.assertEqual(final["plan_response_sha256"], digest(response))
        self.assertEqual(json.loads((case.job / "summary.json").read_bytes()), final)
        with self.assertRaisesRegex(ValueError, "already accepted a plan batch"):
            case.resume_plan(response, sha, "plan-origin")

    def test_the_plan_stage_refuses_an_incoherent_or_wrong_stage_record(self):
        harness, stage = self.stage_one()
        case = harness.case
        sha = stage["plan_request_sha256"]
        response = batch_response(PLAN_PAIR)
        without_flag = {key: value for key, value in stage.items() if key != "generated_plan"}
        for name, record in (
            ("finished", {**stage, "status": "finished"}),
            ("other_case", {**stage, "case_sha256": "other"}),
            ("other_request", {**stage, "plan_request_sha256": "0" * 64}),
            ("mode_off", {**stage, "generated_plan": False}),
            ("mode_null", {**stage, "generated_plan": None}),
            ("mode_absent", without_flag),
            ("forced_mismatch", {**stage, "forced_modular": True}),
            ("job_mode_mismatch", {**stage, "job_mode": sgm2.job_mode(False)}),
        ):
            with self.subTest(case=name):
                (case.job / sgm2.STAGE_RECORD).write_bytes(json_bytes(record))
                with self.assertRaisesRegex(ValueError, "exact saved generated-plan request"):
                    case.resume_plan(response, sha, "test")
                self.assertFalse((case.job / sgm2.PLAN_ACCEPTED).exists())
        (case.job / sgm2.STAGE_RECORD).write_bytes(json_bytes(stage))
        # A default-mode job cannot resume a generated-plan stage at all.
        plain = Harness(case.job)
        plain.case.case_hash = case.case_hash
        with self.assertRaisesRegex(ValueError, "exact saved generated-plan request"):
            plain.case.resume_plan(response, sha, "test")
        # Nor can one whose first-stage answer no longer matches its own record.
        (case.job / "response-accepted" / "generation" / "response.raw").write_bytes(
            batch_response((("h_x", OTHER),)))
        with self.assertRaisesRegex(ValueError, "differs from the saved stage record"):
            case.resume_plan(response, sha, "test")

    def test_a_rewritten_plan_request_is_refused_even_with_refreshed_hashes(self):
        """The saved request must be the one this job's accepted H implies."""
        harness, stage = self.stage_one()
        case = harness.case
        payload = (case.job / sgm2.PLAN_REQUEST).read_bytes()
        record = json.loads(payload)
        context = record["context"]
        target, partition = context["target"], context["fixed_partition"]
        wider = [dict(role) for role in partition["roles"]]
        wider[0] = {**wider[0], "declared_names": wider[0]["declared_names"] + [
            {"name": "gray_count", "width": sgm2.VECTOR_WIDTH, "signedness": "unsigned"}]}
        variants = (
            ("other_obligation", {**context, "target": {
                **target, "obligation": OTHER,
                "obligation_sha256": digest(OTHER.encode("utf-8"))}}),
            ("other_obligation_id", {**context, "target": {
                **target, "obligation_id": "h_other"}}),
            ("other_obligation_hash", {**context, "target": {
                **target, "obligation_sha256": "0" * 64}}),
            ("widened_role", {**context, "fixed_partition": {
                **partition, "roles": wider}}),
            ("other_bridge_semantics", {**context, "fixed_partition": {
                **partition, "bridge": {**partition["bridge"], "reset": sgm2.RESET}}}),
            ("other_policy", {**context, "candidate_policy": {
                **sgm2.PLAN_POLICY, "vocabulary": "any name you like"}}),
            ("other_trace", {**context, "trace": {**context["trace"], "vcd": VCD + "#1\n"}}),
        )
        for name, edited_context in variants:
            with self.subTest(case=name):
                edited = json_bytes({**record, "context": edited_context})
                self.assertNotEqual(edited, payload)
                (case.job / sgm2.PLAN_REQUEST).write_bytes(edited)
                refreshed = digest(edited)
                (case.job / sgm2.STAGE_RECORD).write_bytes(
                    json_bytes({**stage, "plan_request_sha256": refreshed}))
                with self.assertRaisesRegex(ValueError, "accepted expression and fixed partition"):
                    case.resume_plan(batch_response(PLAN_PAIR), refreshed, "test")
                self.assertFalse((case.job / sgm2.PLAN_ACCEPTED).exists())
                self.assertEqual(harness.launched, ["direct"])
        # A rewritten task note is refused on the same basis.
        edited = json_bytes({**record, "instructions": record["instructions"] + "Also fine.\n"})
        (case.job / sgm2.PLAN_REQUEST).write_bytes(edited)
        refreshed = digest(edited)
        (case.job / sgm2.STAGE_RECORD).write_bytes(
            json_bytes({**stage, "plan_request_sha256": refreshed}))
        with self.assertRaisesRegex(ValueError, "accepted expression and fixed partition"):
            case.resume_plan(batch_response(PLAN_PAIR), refreshed, "test")
        # The untouched request still closes, and its certificate re-derives.
        (case.job / sgm2.PLAN_REQUEST).write_bytes(payload)
        (case.job / sgm2.STAGE_RECORD).write_bytes(json_bytes(stage))
        final = case.resume_plan(
            batch_response(PLAN_PAIR), stage["plan_request_sha256"], "plan-origin")
        self.assertEqual(final["route"], "modular")
        self.assertEqual(final["original_status"], "proved_with_certified_h")
        self.assertTrue(case.certificate_valid(harness.certificates[-1], self.selection()))

    def test_a_certificate_whose_plan_request_was_rewritten_is_refused(self):
        harness, _ = self.complete_plan()
        case, selection = harness.case, self.selection()
        certificate = harness.certificates[-1]
        self.assertTrue(case.certificate_valid(certificate, selection))
        payload = (case.job / sgm2.PLAN_REQUEST).read_bytes()
        record = json.loads(payload)
        edited = json_bytes({**record, "context": {
            **record["context"], "target": {**record["context"]["target"],
                                            "obligation": OTHER}}})
        (case.job / sgm2.PLAN_REQUEST).write_bytes(edited)
        # Even with the plan record's own hash refreshed to the edited bytes.
        self.assertFalse(case.certificate_valid(certificate, selection))
        self.assertFalse(case.certificate_valid(
            replace(certificate, plan=replace(certificate.plan,
                                              plan_request_sha256=digest(edited))),
            selection))
        (case.job / sgm2.PLAN_REQUEST).write_bytes(payload)
        self.assertTrue(case.certificate_valid(certificate, selection))

    def test_a_changed_proof_context_stops_the_plan_stage_before_any_phase(self):
        harness, stage = self.stage_one()
        case = harness.case

        def changed():
            raise ValueError("Shared Gray proof context changed")

        case.verify = changed
        with self.assertRaisesRegex(ValueError, "proof context changed"):
            case.resume_plan(batch_response(PLAN_PAIR), stage["plan_request_sha256"], "test")
        self.assertEqual(harness.launched, ["direct"])
        self.assertFalse((case.job / sgm2.PLAN_ACCEPTED).exists())

    def test_a_locked_job_refuses_the_plan_stage(self):
        harness, stage = self.stage_one()
        case = harness.case
        with (case.job / ".lock").open("a") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(OSError):
                case.resume_plan(batch_response(PLAN_PAIR), stage["plan_request_sha256"], "t")
        self.assertFalse((case.job / sgm2.PLAN_ACCEPTED).exists())

    # --- request wording -----------------------------------------------------

    def test_the_plan_request_quotes_the_obligation_and_seeds_no_answer(self):
        harness, _ = self.stage_one()
        payload = (harness.case.job / sgm2.PLAN_REQUEST).read_bytes()
        record = json.loads(payload)
        self.assertEqual(record["task"], HELPER_CANDIDATES)
        self.assertEqual(record["max_candidates"], 2)
        context = record["context"]
        self.assertEqual(context["target"]["obligation"], GENERATED_H)
        self.assertEqual(context["target"]["obligation_id"], "h_x")
        self.assertEqual(context["target"]["obligation_sha256"],
                         digest(GENERATED_H.encode("utf-8")))
        self.assertEqual(context["case_sha256"], harness.case.case_hash)
        self.assertEqual(context["trace"]["vcd"], VCD)
        self.assertEqual(context["candidate_policy"], sgm2.PLAN_POLICY)
        self.assertEqual(context["job_mode"], sgm2.job_mode(False, False, True))
        self.assertEqual(context["naming_metadata"], sgm2.naming_metadata())
        partition = context["fixed_partition"]
        self.assertEqual([role["id"] for role in partition["roles"]], ["h_g_b", "h_g_c"])
        self.assertEqual(
            [[name["name"] for name in role["declared_names"]] for role in partition["roles"]],
            [["binary_count", "shadow_count"], ["gray_count", "shadow_count"]],
        )
        self.assertEqual(
            {name["width"] for role in partition["roles"] for name in role["declared_names"]},
            {24},
        )
        self.assertEqual(partition["bridge"]["reset"], "none")
        self.assertEqual([name["name"] for name in partition["bridge"]["declared_names"]],
                         list(sgm2.BRIDGE_NAMES))
        self.assertEqual(digest(context["sources"]["design.sv"].encode("utf-8")),
                         digest((harness.case.job / "design.sv").read_bytes()))
        outside_source = json.dumps(
            {key: value for key, value in context.items() if key != "sources"}, sort_keys=True,
        ) + record["instructions"]
        for seed in (m2_counter.H, m2_counter.B, m2_counter.C, m2_counter.ALIGN,
                     "binary_count ^", "shadow_count ^", "seed bank",
                     "expected formula", "example answer", G_B, G_C):
            with self.subTest(seed=seed):
                self.assertNotIn(seed, outside_source)

    def test_the_generated_request_wording_matches_what_each_job_does(self):
        default = Harness(self.make_job())
        start_job(default.case, self.run_dir)
        plain = json.loads((default.case.job / "request.json").read_bytes())
        self.assertEqual(
            plain["instructions"],
            (default.case.job / "prompt.md").read_text(encoding="utf-8") + sgm2.INSTRUCTION_NOTE,
        )
        self.assertEqual(plain["context"]["candidate_policy"], sgm2.CANDIDATE_POLICY)
        self.assertNotIn("job_mode", plain["context"])
        cases = {
            "generated": (self.harness(), sgm2.GENERATED_INSTRUCTION_NOTE, "", (False, False)),
            "generated_fallback": (self.harness(allow_fallback=True),
                                   sgm2.GENERATED_INSTRUCTION_NOTE,
                                   sgm2.GENERATED_FALLBACK_NOTE, (False, True)),
            "forced_generated": (self.harness(force_modular=True),
                                 sgm2.FORCED_GENERATED_INSTRUCTION_NOTE, "", (True, False)),
            "forced_generated_fallback": (
                self.harness(force_modular=True, allow_fallback=True),
                sgm2.FORCED_GENERATED_INSTRUCTION_NOTE, sgm2.GENERATED_FALLBACK_NOTE,
                (True, True)),
        }
        for name, (harness, note, appended, flags) in cases.items():
            with self.subTest(case=name):
                case = harness.case
                start_job(case, self.run_dir)
                record = json.loads((case.job / "request.json").read_bytes())
                instructions = record["instructions"]
                # Each job sends the note and the policy of its own mode, and no
                # other: the wording is selected, never assembled ad hoc.
                self.assertEqual(
                    instructions,
                    (case.job / "prompt.md").read_text(encoding="utf-8") + note + appended,
                )
                policy = record["context"]["candidate_policy"]
                self.assertEqual(policy, sgm2.generated_policy(*flags))
                self.assertEqual(record["context"]["job_mode"],
                                 sgm2.job_mode(flags[0], flags[1], True))
                self.assertIn("second_request", policy)
                # An enabled global attempt is stated in the policy, and the
                # clause it contradicts is replaced rather than left standing.
                self.assertEqual("global_fallback" in policy, flags[1])
                self.assertEqual(
                    policy["independent_proof"] == sgm2.generated_policy(
                        flags[0], False)["independent_proof"],
                    not flags[1],
                )
                outside_source = json.dumps(
                    {key: value for key, value in record["context"].items()
                     if key != "sources"}, sort_keys=True,
                ) + instructions
                # The mode record names the mode in general terms, as it must to
                # be honest; the first request still carries no formula, no name
                # from the route and no role to fill.
                for seed in (m2_counter.H, m2_counter.B, m2_counter.C, m2_counter.ALIGN,
                             "gray_count ==", "binary_count ^", "shadow_count",
                             "m2_binary_check", "m2_gray_check", "m2_abstract_bridge",
                             "h_g_b", "h_g_c", "seed bank", "expected formula",
                             "example answer"):
                    with self.subTest(seed=seed):
                        self.assertNotIn(seed, outside_source)

    def test_only_the_mode_that_attempts_the_direct_proof_promises_it(self):
        direct = "proves the exact expression you return, by itself"
        self.assertIn(direct, sgm2.GENERATED_INSTRUCTION_NOTE)
        self.assertNotIn(direct, sgm2.FORCED_GENERATED_INSTRUCTION_NOTE)
        # Only the mode that makes that attempt states what its counterexample
        # does, because only there can one happen before the plan stage.
        self.assertIn("initialized_counterexample", sgm2.GENERATED_CANDIDATE_POLICY)
        self.assertNotIn("initialized_counterexample", sgm2.FORCED_GENERATED_CANDIDATE_POLICY)
        self.assertEqual(sgm2.GENERATED_CANDIDATE_POLICY["max_candidates"], sgm2.MAX_CANDIDATES)
        self.assertTrue(sgm2.GENERATED_CANDIDATE_POLICY["empty_batch_allowed"])

    # --- mode metadata -------------------------------------------------------

    def test_generated_mode_metadata_must_be_coherent(self):
        job = self.root / "refused"
        with self.assertRaisesRegex(ValueError, "contradictory"):
            sgm2.SharedGrayCase.create(job, allow_modular=False, generated_plan=True)
        self.assertFalse(job.exists())
        with self.assertRaises(SystemExit):
            sgm2.main(["start", "--job", str(job), "--generated-plan", "--no-modular"])
        self.assertFalse(job.exists())
        case = self.harness().case
        self.assertTrue(case.consistent_mode())
        healthy = dict(case.config)
        for broken in (
            {"generated_plan": "yes"}, {"generated_plan": 1}, {"generated_plan": None},
            {"generated_plan": False}, {"allow_modular_route": False},
            {"job_mode": sgm2.job_mode(False, False, False)},
            {"job_mode": dict(sgm2.job_mode(False, False, True),
                              generated_local_guarantees=False)},
        ):
            with self.subTest(broken=broken):
                case.config.update(broken)
                self.assertFalse(case.consistent_mode())
                case.config.clear()
                case.config.update(healthy)
                self.assertTrue(case.consistent_mode())
        # A generated job needs its own mode record; no historical job has one.
        case.config.pop("job_mode")
        self.assertFalse(case.consistent_mode())
        self.assertEqual(case.expected_job_mode(), sgm2.job_mode(False, False, True))

    def test_the_job_mode_record_reports_each_decision_separately(self):
        for forced, fallback, generated in (
            (False, False, False), (True, False, False), (False, True, False),
            (False, False, True), (True, True, True),
        ):
            with self.subTest(forced=forced, fallback=fallback, generated=generated):
                mode = sgm2.job_mode(forced, fallback, generated)
                self.assertEqual(mode["diagnostic_control"], forced)
                self.assertEqual(mode["direct_connected_attempt"], not forced)
                self.assertEqual(mode["global_fallback_allowed"], fallback)
                self.assertEqual(mode["generated_local_guarantees"], generated)
                self.assertFalse(mode["forced_timeout"])
                self.assertEqual(generated, sgm2.GENERATED_MODE_NOTE in mode["note"])
                self.assertEqual(forced, sgm2.FORCED_MODE_NOTE in mode["note"])
                self.assertEqual(fallback, sgm2.FALLBACK_MODE_NOTE in mode["note"])

    def test_the_generated_job_record_never_claims_the_hand_authored_plan(self):
        template = sgm2.generated_plan_template()
        self.assertEqual(template["provider_b"]["top"], "m2_binary_check")
        self.assertNotIn(m2_counter.B, json.dumps(template))
        self.assertNotIn(m2_counter.C, json.dumps(template))
        self.assertNotIn("no LLM-generated contract", template["not_included"])
        self.assertEqual(template["alignment"], sgm2.FIXED_PLAN["alignment"])
        self.assertEqual(template["projection"], sgm2.FIXED_PLAN["projection"])
        self.assertEqual(sgm2.FIXED_PLAN["provider_b"]["guarantee"], m2_counter.B)

    def test_the_closed_phase_count_matches_what_each_mode_actually_runs(self):
        normal, _ = self.complete_plan()
        forced, _ = self.complete_plan(self.harness(force_modular=True))
        # Two further gated phases, initial P and the SST step, ran before the
        # first request in both jobs.
        self.assertEqual(normal.launched, ["direct", *MODULAR_STEPS, "original_conditional"])
        self.assertEqual(forced.launched, [*MODULAR_STEPS, "original_conditional"])
        self.assertEqual(len(normal.launched) - len(forced.launched), 1)
        self.assertEqual(len(normal.launched) + 2, 8)
        self.assertEqual(len(forced.launched) + 2, 7)

    def test_status_reports_a_suspended_generated_plan_stage(self):
        harness, stage = self.stage_one()
        record = sgm2.status_of(harness.case.job)
        self.assertEqual(record["stage1"]["status"], "awaiting_plan_response")
        self.assertEqual(record["stage1"]["plan_request_sha256"],
                         stage["plan_request_sha256"])
