"""Offline guards for the requirement-driven BC lane on the shared Gray cut.

No test launches Jasper and no test proves anything: a synthetic stage adapter
returns scripted native records so the bounded requirement loop, the request
contents, candidate admission, feedback and every terminal route can be checked
without a tool. Outcomes printed here are routing decisions over fixtures, not
proof results.
"""

from dataclasses import replace
import fcntl
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from civ import shared_gray_contract_flow as bc
from civ import shared_gray_cut as gray
from civ.generation import CONTRACT_CANDIDATES, digest, json_bytes
from examples.shared_gray import run_cut
from test_shared_gray_cut import (
    ENV, cut_events, failure_samples, group_events, host_vcd, uncut_events,
)


ROOT = Path(__file__).resolve().parent.parent
DESIGN = ROOT / "examples" / "m2_counter" / gray.DESIGN
WRAPPERS = ROOT / "examples" / "shared_gray" / gray.WRAPPERS
# A safe interface formula that is deliberately not one of the reviewed templates.
GENERATED = "!(step && gray_count == 24'h800000) || binary_count == 24'hffffff"
PINS = (("/workspace/cadencerc", "7" * 64),)
LOADER_SHA = "9" * 64


def second_failure_samples():
    return (
        gray.VectorSample(1, 0, 1, 0x000002, gray.GRAY_FAILURE, 0x000000, 0),
        gray.VectorSample(0, 0, 0, 0x000003, 0x000003, 0x000001, 1),
    )


def response(expression=GENERATED, *, candidate_id="c_interface_guard", signals=None,
             rationale="Excludes the recorded spurious boundary pair.", extra=None, batch=None):
    record = {"candidates": batch if batch is not None else [{
        "id": candidate_id, "expression": expression, "rationale": rationale,
        "signals": signals if signals is not None else sorted(
            {"binary_count", "gray_count", "step"} & set(gray.CONTRACT_VOCABULARY)
        ),
    }]}
    record.update(extra or {})
    return json_bytes(record)


class FakeStages:
    """Scripted native stages. Nothing here proves anything about the design."""

    def __init__(self, job, **script):
        self.job = Path(job)
        self.job.mkdir(parents=True, exist_ok=True)
        self.environment = ENV
        self.version = "2024.12p002 64 bits"
        self.calls = []
        self.witness_rounds = 0
        self.script = {
            "cut": "cex", "conditional": ["proven"], "control": "covered",
            "replay": ["unreachable"], "contract": ["proven"],
            "cut_boundary": True, "control_boundary": True, "replay_boundary": True,
            "group_boundary": True, "verify_error": None, "witness": "valid",
            "contract_event": None, "contract_result": None, "contract_event_drop": (),
            "cex_export": "exported",
        }
        self.script.update(script)

    # -- adapter surface -------------------------------------------------------

    def verify(self):
        if self.script["verify_error"]:
            raise ValueError(self.script["verify_error"])

    def limits(self):
        return {"cut_seconds": 5, "anchor_seconds": 5, "replay_seconds": 5,
                "provider_seconds": 15, "conditional_seconds": 5}

    def case_record(self):
        return {"design_sha256": gray.DESIGN_SHA256, "wrappers_sha256": gray.WRAPPERS_SHA256,
                "original_target": gray.ORIGINAL_TARGET, "host_target": gray.HOST_ORIGINAL_TARGET}

    def loader_sha256(self):
        return LOADER_SHA

    def pin_pairs(self):
        return PINS

    def sources(self):
        return {
            gray.DESIGN: DESIGN.read_text(encoding="utf-8"),
            gray.WRAPPERS: WRAPPERS.read_text(encoding="utf-8"),
        }

    def witness_samples(self, result):
        if self.script["witness"] == "invalid":
            raise ValueError("synthetic unreadable witness")
        self.witness_rounds += 1
        samples = failure_samples() if self.witness_rounds == 1 else second_failure_samples()
        return samples, len(samples), host_vcd(samples).encode()

    def record_prefix(self, name, samples, length, raw_sha256, kind, raw=None):
        projection = gray.witness_projection(samples, length, raw_sha256, kind)
        payload = json_bytes(projection)
        path = self.job / f"{name}-projection.json"
        path.write_bytes(payload)
        entry = {
            "prefix_kind": kind, "trace_length": length, "raw_sha256": raw_sha256,
            "projection_path": str(path), "projection_sha256": digest(payload),
            "cover_target": projection["cover_target"], "cover": projection["cover"],
        }
        if raw is not None:
            raw_path = self.job / f"{name}.vcd"
            raw_path.write_bytes(raw)
            entry["raw_path"] = str(raw_path)
            entry["raw_copy_sha256"] = digest(raw)
        return entry

    # -- scripted queries ------------------------------------------------------

    def pop(self, key):
        """Consume one scripted status, keeping the last entry sticky."""
        value = self.script[key]
        if not isinstance(value, list):
            return value
        return value.pop(0) if len(value) > 1 else value[0]

    def native(self, context, kind, status, events, event_extra=None, result_extra=None,
               event_drop=()):
        """One scripted native query: its own run directory, named after its run id."""
        record = {
            "event": "property", "property": context.target, "query_kind": kind,
            "status": status, "validity_status": status, "raw_reason": status,
            "sst": "0", "target_bound": "0", "helper": "0",
        }
        if status == "cex":
            record.update(trace_id="7", trace_length="2", num_traces="1")
        record.update(event_extra or {})
        for key in event_drop:
            record.pop(key, None)
        run_id = f"synthetic-run-{len(self.calls)}"
        run_dir = str(self.job / run_id)
        result = {
            "outcome": "completed", "run_id": run_id,
            "run_dir": run_dir, "returncode": 0, "sources_changed": False,
            "artifact_errors": (), "retained_slot": None, "events": [record, *events],
        }
        result.update(result_extra or {})
        evidence = gray.native_evidence(result, context, kind)
        return evidence, result, {
            "run_id": result["run_id"], "run_dir": result["run_dir"],
            "artifact_errors": list(result["artifact_errors"]), "query_kind": kind,
            "target": context.target,
        }

    def group_counterexample(self, result, name, expected):
        """Scripted retention of one provider-group counterexample."""
        self.calls.append(("group_counterexample", name, dict(expected)))
        mode = self.script["cex_export"]
        if mode == "raise":
            raise OSError("synthetic provider export failure")
        if mode == "mismatched":
            return {"availability": "mismatched", "reason": "synthetic identity mismatch",
                    "expected_identity": dict(expected), "note": "synthetic record"}
        if mode != "exported":
            return {"availability": "unavailable", "reason": "synthetic skip",
                    "expected_identity": dict(expected), "note": "synthetic record"}
        raw = b"$date synthetic $end\n$var wire 24 a binary_count [23:0] $end\n"
        path = self.job / f"{name}.vcd"
        path.write_bytes(raw)
        return {
            "availability": "exported", "waveform_path": str(path),
            "waveform_sha256": digest(raw), "waveform_bytes": len(raw),
            "expected_identity": dict(expected), "native_trace_id": expected["trace_id"],
            "preview": raw.decode(), "preview_truncated": False, "preview_tail": "",
            "note": "synthetic record",
        }

    def cut(self, transfer=None):
        conditional = transfer is not None
        kind = gray.CONDITIONAL_KIND if conditional else gray.CUT_KIND
        status = self.pop("conditional" if conditional else "cut")
        context = gray.cut_context(self.environment)
        events = cut_events() if self.script["cut_boundary"] else []
        evidence, result, record = self.native(context, kind, status, events)
        self.calls.append(("conditional" if conditional else "cut", status))
        return evidence, gray.parse_cut_boundary(events) if events else None, result, record

    def cover(self, context, kind, status, enabled):
        events = uncut_events(context.target) if enabled else []
        evidence, result, record = self.native(context, kind, status, events)
        boundary = gray.parse_uncut_boundary(events, context.target) if events else None
        return evidence, boundary, result, record

    def anchor_control(self, samples):
        self.calls.append(("anchor_control", self.script["control"]))
        return self.cover(
            gray.anchor_context(self.environment, samples), gray.ANCHOR_KIND,
            self.script["control"], self.script["control_boundary"],
        )

    def replay(self, samples):
        status = self.pop("replay")
        self.calls.append(("replay", status))
        return self.cover(
            gray.replay_context(self.environment, samples), gray.REPLAY_KIND, status,
            self.script["replay_boundary"],
        )

    def contract(self, candidate):
        status = self.pop("contract")
        target = gray.contract_target(candidate)
        context = gray.group_context(self.environment, target)
        events = group_events(target) if self.script["group_boundary"] else []
        evidence, result, record = self.native(
            context, gray.CONTRACT_KIND, status, events,
            event_extra=self.script["contract_event"],
            result_extra=self.script["contract_result"],
            event_drop=self.script["contract_event_drop"],
        )
        self.calls.append(("contract", status))
        boundary = gray.parse_group_boundary(events, target) if events else None
        return evidence, boundary, result, record


class FlowCase(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.jobs = 0

    def flow(self, **script):
        self.jobs += 1
        job = self.root / f"job-{self.jobs}"
        stages = FakeStages(job, **script)
        return bc.ContractFlow(job, stages), stages

    def started(self, **script):
        runner, stages = self.flow(**script)
        state = runner.start()
        return runner, stages, state

    def phases(self, state):
        return [entry["phase"] for entry in state["phases"]]

    def resume_with(self, runner, state, payload, origin="offline-fixture"):
        path = runner.job / f"response-{state['round']}-{len(state['attempts'])}.json"
        path.write_bytes(payload)
        return runner.resume(path, state["request_sha256"], origin)


class GroundingTests(FlowCase):
    def test_a_spurious_cut_counterexample_is_grounded_before_any_requirement(self):
        runner, stages, state = self.started()
        self.assertEqual(state["stage"], bc.AWAITING)
        self.assertEqual(state["reason"], "awaiting_contract_candidate")
        self.assertEqual(self.phases(state), ["cut", "anchor_control", "replay"])
        self.assertEqual([call[0] for call in stages.calls], ["cut", "anchor_control", "replay"])
        self.assertEqual(state["round"], 1)
        self.assertEqual(len(state["requests"]), 1)
        self.assertTrue(Path(state["request"]).exists())
        self.assertEqual(digest(Path(state["request"]).read_bytes()), state["request_sha256"])

    def test_an_unconditionally_proved_cut_never_asks_for_a_contract(self):
        runner, stages, state = self.started(cut="proven")
        self.assertEqual((state["outcome"], state["reason"]),
                         ("proved", "unconditional_native_cut"))
        self.assertEqual(self.phases(state), ["cut"])
        self.assertEqual(state["requests"], [])

    def test_a_covered_replay_refutes_the_original_target_instead_of_asking(self):
        runner, stages, state = self.started(replay=["covered"])
        self.assertEqual((state["outcome"], state["reason"]),
                         ("refuted", "exact_connected_replay"))
        self.assertEqual(state["requests"], [])

    def test_an_unavailable_anchor_control_blocks_the_replay_and_the_requirement(self):
        for control in ("unreachable", "undetermined", "proven"):
            with self.subTest(control=control):
                runner, stages, state = self.started(control=control)
                self.assertEqual((state["outcome"], state["reason"]),
                                 ("pending", "anchor_control_pending"))
                self.assertEqual(self.phases(state), ["cut", "anchor_control"])
                self.assertNotIn("replay", [call[0] for call in stages.calls])

    def test_pending_or_unusable_native_stages_stay_pending(self):
        for script, reason in (
            ({"cut": "undetermined"}, "native_cut_pending"),
            ({"cut_boundary": False}, "native_cut_pending"),
            ({"witness": "invalid"}, "invalid_cut_witness"),
            ({"replay": ["undetermined"]}, "connected_replay_pending"),
            ({"replay_boundary": False}, "replay_anchor_mismatch"),
        ):
            with self.subTest(script=script):
                _, _, state = self.started(**script)
                self.assertEqual((state["outcome"], state["reason"]), ("pending", reason))
                self.assertEqual(state["requests"], [])

    def test_a_second_start_on_the_same_job_is_refused(self):
        runner, _, _ = self.started()
        with self.assertRaises(bc.FlowError):
            runner.start()


class RequestContentTests(FlowCase):
    def request_payload(self, state):
        return json.loads(Path(state["request"]).read_bytes().decode("utf-8"))

    def test_the_requirement_carries_the_case_trace_interface_and_grammar(self):
        _, _, state = self.started()
        payload = self.request_payload(state)
        self.assertEqual(payload["task"], CONTRACT_CANDIDATES)
        self.assertEqual(payload["max_candidates"], 1)
        context = payload["context"]
        self.assertEqual(set(context["sources"]), {gray.DESIGN, gray.WRAPPERS})
        self.assertEqual(context["sources"][gray.DESIGN], DESIGN.read_text(encoding="utf-8"))
        self.assertEqual(context["target"]["original_target"], gray.ORIGINAL_TARGET)
        self.assertEqual(context["environment"]["free_primary_inputs"], list(gray.FREE_INPUTS))
        self.assertIn("de-asserts", context["environment"]["reset_during_verification"])
        self.assertEqual(context["trace"]["kind"], "initialized_cut_counterexample")
        self.assertEqual(context["trace"]["trace_length"], 2)
        self.assertIn("24'h800000", context["trace"]["cover"])
        self.assertIn("$var", context["trace"]["vcd"])
        self.assertEqual(context["native_boundary"]["cut"]["target"], gray.HOST_ORIGINAL_TARGET)
        self.assertIsNone(context["native_boundary"]["provider_group"])
        self.assertEqual(
            [row["name"] for row in context["contract_interface"]["signals"]],
            list(gray.CONTRACT_VOCABULARY),
        )
        widths = {row["name"]: row["width"] for row in context["contract_interface"]["signals"]}
        self.assertEqual(widths, {"binary_count": 24, "gray_count": 24, "rst": 1, "step": 1})
        self.assertEqual(context["response_rules"]["candidate_id_prefix"], "c_")
        self.assertIn("24'h", json.dumps(context["contract_grammar"]["literals"]))

    def test_the_requirement_states_the_contract_namespace_against_the_trace_paths(self):
        _, _, state = self.started()
        names = self.request_payload(state)["context"]["trace_names"]
        self.assertEqual(names["mapping_status"], "exact_declared_interface_rows")
        self.assertEqual(names["trace_to_contract_names"], {
            "m2_cut_host.rst": "rst", "m2_cut_host.step": "step",
            "m2_cut_host.dut.binary_count": "binary_count",
            "m2_cut_host.dut.gray_count": "gray_count",
        })
        self.assertIn("m2_cut_host.dut.bad", names["observation_only_paths"])
        self.assertIn("m2_cut_host.dut.shadow_count", names["observation_only_paths"])
        interface = self.request_payload(state)["context"]["contract_interface"]
        self.assertIn(gray.ORIGINAL_TARGET, interface["property_namespace"]["original_target"])
        self.assertIn("Never use it", interface["property_namespace"]["note"])

    def test_the_requirement_scopes_its_helper_policy_to_this_call(self):
        """The shared outer request describes this call, not the whole method.

        Several lanes reuse this request. The baseline's own prohibition belongs
        to its durable state and report, so the request may not assert it on
        every reuser's behalf.
        """
        _, _, state = self.started()
        context = self.request_payload(state)["context"]
        self.assertEqual(context["helper_policy"], bc.REQUEST_HELPER_SCOPE)
        self.assertNotEqual(context["helper_policy"], bc.HELPER_NOTE)
        payload = Path(state["request"]).read_bytes().decode("utf-8")
        # The request asks for one contract and says the standalone provider
        # check comes first; it claims nothing about later method behaviour.
        self.assertIn("no private helper is requested here", context["helper_policy"])
        self.assertIn("proved on", context["helper_policy"])
        for overclaim in ("runs no SST", "induction query", "This baseline generates"):
            with self.subTest(overclaim=overclaim):
                self.assertNotIn(overclaim, payload)
        # No lane-specific hint or preference reaches the shared request.
        for leak in ("helper_candidates", "provider helper attempt", "DEPENDENCY_"):
            with self.subTest(leak=leak):
                self.assertNotIn(leak, payload)

    def test_the_requirement_contains_no_answer_formula_or_template_choice(self):
        _, _, state = self.started()
        payload = Path(state["request"]).read_bytes().decode("utf-8")
        for leak in (gray.GRAY_RELATION, gray.BAD_EXCLUSION, *gray.STAGE_TEMPLATES,
                     "reviewed-template", "handwritten"):
            with self.subTest(leak=leak):
                self.assertNotIn(leak, payload)
        self.assertNotIn("binary_count ^ (binary_count >> 1)", payload)
        self.assertNotIn("accepted if it matches", payload)


def contract_request(max_candidates=bc.MAX_CANDIDATES, task=CONTRACT_CANDIDATES, **context):
    """A minimal request whose bytes pass this lane's own payload audit."""
    payload = json_bytes({
        "schema_version": 1, "task": task, "instructions": "stub requirement",
        "max_candidates": max_candidates,
        "context": {"contract_dialect": bc.VECTOR_DIALECT, **context},
    })
    return bc.GenerationRequest(payload, max_candidates, CONTRACT_CANDIDATES)


class AdmissionTests(FlowCase):
    def admit(self, payload):
        return bc.admit_response(contract_request(), payload)

    def test_a_general_interface_formula_is_admitted_without_a_template(self):
        candidate, metadata = self.admit(response())
        self.assertEqual(candidate.expression, GENERATED)
        self.assertIsNone(candidate.template)
        self.assertEqual(candidate.origin, gray.RESPONSE_ORIGIN)
        self.assertEqual(candidate.discovery, gray.RESPONSE_DISCOVERY)
        self.assertEqual(candidate.signals, ("binary_count", "gray_count", "step"))
        self.assertEqual(metadata, {})
        self.assertEqual(gray.readmit_candidate(candidate), candidate)

    def test_a_reviewed_formula_is_admitted_and_only_labelled_informationally(self):
        candidate, _ = self.admit(response(
            gray.GRAY_RELATION, signals=["binary_count", "gray_count"],
        ))
        self.assertEqual(candidate.template, "gray_relation")
        self.assertEqual(candidate.origin, gray.RESPONSE_ORIGIN)

    def test_response_metadata_is_recorded_but_never_attested(self):
        _, metadata = self.admit(response(extra={
            "model_id": "some-model", "backend_id": "some-backend",
            "usage": {"input_tokens": 10, "output_tokens": 2},
        }))
        self.assertEqual(metadata["model_id"], "some-model")
        self.assertEqual(metadata["reported_backend_id"], "some-backend")
        self.assertEqual(dict(metadata["usage"]), {"input_tokens": 10, "output_tokens": 2})

    def test_an_empty_batch_is_a_valid_answer(self):
        candidate, metadata = self.admit(response(batch=[]))
        self.assertIsNone(candidate)
        self.assertEqual(metadata, {})

    def test_unsupported_responses_and_expressions_are_refused(self):
        cases = {
            "two_candidates": response(batch=[
                {"id": "c_a", "expression": "step", "rationale": "r", "signals": ["step"]},
                {"id": "c_b", "expression": "rst", "rationale": "r", "signals": ["rst"]},
            ]),
            "helper_prefix": response(candidate_id="h_guard"),
            "no_prefix": response(candidate_id="guard"),
            "foreign_signal": response("shadow_count == binary_count",
                                       signals=["shadow_count", "binary_count"]),
            "internal_name": response("dut.bad == 1'b0", signals=["dut.bad"]),
            "property_name": response("m2_connected.P", signals=["m2_connected.P"]),
            "bit_select": response("binary_count[0] == 1'b1", signals=["binary_count"]),
            "sequence": response("step ##1 gray_count == binary_count",
                                 signals=["step", "gray_count", "binary_count"]),
            "implication": response("step |-> gray_count == binary_count",
                                    signals=["step", "gray_count", "binary_count"]),
            "assignment": response("gray_count = binary_count",
                                   signals=["gray_count", "binary_count"]),
            "call": response("gray_count == $past(binary_count)",
                             signals=["gray_count", "binary_count"]),
            "reserved": response("assert gray_count == binary_count",
                                 signals=["gray_count", "binary_count"]),
            "comment": response("gray_count == binary_count // note",
                                signals=["gray_count", "binary_count"]),
            "wrong_width": response("gray_count == 23'h7fffff", signals=["gray_count"]),
            "signals_mismatch": response(signals=["gray_count"]),
            "extra_signal": response(signals=["binary_count", "gray_count", "step", "rst"]),
            "missing_rationale": response(rationale=" "),
            "extra_field": response(batch=[{
                "id": "c_guard", "expression": "step", "rationale": "r",
                "signals": ["step"], "confidence": 1,
            }]),
            "unknown_envelope": response(extra={"notes": "hello"}),
            "empty_expression": response("   ", signals=["step"]),
        }
        for name, payload in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(bc.FlowError):
                    self.admit(payload)
        # JSON-level refusals surface as plain ValueError from the shared reader.
        with self.assertRaises(ValueError):
            self.admit(b'{"candidates": [], "candidates": []}')
        with self.assertRaises(ValueError):
            self.admit(b"not json")
        # A relabelled budget is caught on the object, a relabelled payload on
        # the bytes; neither is allowed to pass for the other's reason.
        with self.assertRaises(bc.FlowError):
            bc.admit_response(contract_request(max_candidates=2), response())
        relabelled = contract_request(task="helper_candidates")
        self.assertEqual(relabelled.task, CONTRACT_CANDIDATES)
        with self.assertRaises(bc.FlowError) as caught:
            bc.admit_response(relabelled, response())
        self.assertIn("not a contract requirement", str(caught.exception))

    def test_an_offline_artifact_still_refuses_a_forged_model_origin(self):
        record = {
            "schema_version": 1, "origin": gray.RESPONSE_ORIGIN,
            "discovery": gray.RESPONSE_DISCOVERY, "model_id": None, "id": "c_forged",
            "expression": GENERATED, "rationale": "r",
            "signals": ["binary_count", "gray_count", "step"],
        }
        with self.assertRaises(ValueError):
            gray.read_candidate_artifact(json_bytes(record))
        with self.assertRaises(ValueError):
            gray.read_candidate_artifact(json_bytes({**record, "origin": gray.OFFLINE_ORIGIN}))


class ResumeTests(FlowCase):
    def test_a_proved_contract_is_imported_and_closes_the_original_target(self):
        runner, stages, state = self.started()
        final = self.resume_with(runner, state, response())
        self.assertEqual((final["outcome"], final["reason"]),
                         ("proved", "native_cut_with_generated_contract"))
        self.assertEqual(self.phases(final),
                         ["cut", "anchor_control", "replay", "provider_contract", "conditional"])
        contract = final["contract"]
        self.assertEqual(contract["candidate"]["expression"], GENERATED)
        self.assertEqual(contract["imported_support"], "DEPENDENCY_0")
        self.assertIn("dut.gray_count", contract["host_predicate"])
        self.assertTrue(Path(contract["transfer_path"]).exists())
        self.assertEqual(
            digest(Path(contract["transfer_path"]).read_bytes()), contract["transfer_sha256"],
        )
        attempt = final["attempts"][0]
        self.assertTrue(attempt["admitted"])
        self.assertIsNone(attempt["attested_model_calls"])
        self.assertTrue(Path(attempt["generation"], "response.raw").exists())
        self.assertEqual(runner.report(final)["response_batches_admitted"], 1)

    def test_a_false_contract_is_never_imported_and_feeds_its_values_back(self):
        runner, stages, state = self.started(contract=["cex", "proven"],
                                             replay=["unreachable", "unreachable"])
        second = self.resume_with(runner, state, response())
        self.assertEqual(second["stage"], bc.AWAITING)
        self.assertEqual(second["round"], 2)
        self.assertIsNone(second["contract"])
        feedback = second["feedback"][-1]
        self.assertEqual(feedback["status"], "refuted")
        self.assertEqual(feedback["expression"], GENERATED)
        self.assertTrue(feedback["provider_group_verified"])
        self.assertIn("ordinary native gate", feedback["reason"])
        self.assertIn("never refutes the original property", feedback["original_target"])
        counterexample = feedback["counterexample"]
        self.assertEqual(counterexample["availability"], "exported")
        self.assertEqual(counterexample["trace_identity"]["trace_id"], "7")
        self.assertTrue(Path(counterexample["waveform_path"]).exists())
        self.assertEqual(
            digest(Path(counterexample["waveform_path"]).read_bytes()),
            counterexample["waveform_sha256"],
        )
        payload = json.loads(Path(second["request"]).read_bytes().decode("utf-8"))
        self.assertEqual(payload["context"]["prior_attempts"][-1]["expression"], GENERATED)

    def test_the_export_reader_is_given_the_validated_query_identity(self):
        """The reader is told what to require; it never learns it from the export."""
        runner, stages, state = self.started(contract=["cex", "proven"],
                                             replay=["unreachable", "unreachable"])
        self.resume_with(runner, state, response())
        call = [entry for entry in stages.calls if entry[0] == "group_counterexample"][-1]
        self.assertEqual(call[1], "provider-cex-round-1")
        self.assertEqual(call[2], {
            "property": gray.CONTRACT_PREFIX + digest(GENERATED.encode()), "trace_id": "7",
            "query_trace_ids": ["7"], "query_trace_length": "2",
        })

    def test_mismatched_export_metadata_leaves_the_refutation_intact(self):
        """Unknown counterexample values are not an unknown contract outcome."""
        runner, stages, state = self.started(contract=["cex"], cex_export="mismatched")
        second = self.resume_with(runner, state, response())
        feedback = second["feedback"][-1]
        self.assertEqual(feedback["status"], "refuted")
        self.assertIn("ordinary native gate", feedback["reason"])
        record = feedback["counterexample"]
        self.assertEqual(record["availability"], "mismatched")
        self.assertNotIn("waveform_path", record)
        self.assertIn("does not make the contract outcome unknown", record["verdict_note"])
        self.assertIn("no other trace's metadata is substituted", record["trace_note"])

    def test_an_unusable_native_contract_result_is_unknown_not_false(self):
        """Pending, bounded, SST, dirty or unverified results never say 'did not hold'."""
        for name, script in {
            "pending": {"contract": ["undetermined"]},
            "time_limit": {"contract": ["time_limit"]},
            "bounded_cex": {"contract": ["cex"], "contract_event": {"target_bound": "4"}},
            "sst_cex": {"contract": ["cex"], "contract_event": {"sst": "1"}},
            "helper_cex": {"contract": ["cex"], "contract_event": {"helper": "1"}},
            "dirty_cex": {"contract": ["cex"], "contract_result": {"artifact_errors": ("boom",)}},
            "sources_changed_cex": {"contract": ["cex"],
                                    "contract_result": {"sources_changed": True}},
            "retained_slot_cex": {"contract": ["cex"],
                                  "contract_result": {"retained_slot": "slot-1"}},
            "incomplete_cex": {"contract": ["cex"], "contract_result": {"outcome": "tool_error"}},
            "mismatched_validity": {"contract": ["cex"],
                                    "contract_event": {"validity_status": "undetermined"}},
            "unverified_group": {"contract": ["cex"], "group_boundary": False},
        }.items():
            with self.subTest(case=name):
                runner, stages, state = self.started(**script)
                second = self.resume_with(runner, state, response())
                feedback = second["feedback"][-1]
                self.assertEqual(feedback["status"], "not_proved")
                self.assertIn("Nothing is claimed", feedback["reason"])
                self.assertIsNone(feedback["counterexample"])
                self.assertIsNone(second["contract"])
                self.assertNotIn("conditional", self.phases(second))
                self.assertNotIn("group_counterexample", [call[0] for call in stages.calls])

    def test_a_refutation_without_one_integer_trace_is_labelled_ambiguous(self):
        for name, script in {
            "two_traces": {"contract_event": {"trace_id": "4 5"}},
            "no_trace": {"contract_event_drop": ("trace_id",)},
            "symbolic_trace": {"contract_event": {"trace_id": "latest"}},
        }.items():
            with self.subTest(case=name):
                runner, stages, state = self.started(contract=["cex"], **script)
                second = self.resume_with(runner, state, response())
                feedback = second["feedback"][-1]
                self.assertEqual(feedback["status"], "refuted_trace_ambiguous")
                self.assertEqual(feedback["counterexample"]["availability"],
                                 "ambiguous_no_identifiable_trace")
                self.assertIn("no single integer trace identity", feedback["reason"])
                self.assertIsNone(second["contract"])

    def test_a_missing_or_failing_provider_export_licenses_nothing(self):
        for mode, availability in (("not_exported", "unavailable"), ("raise", "export_failed")):
            with self.subTest(mode=mode):
                runner, stages, state = self.started(contract=["cex"], cex_export=mode)
                second = self.resume_with(runner, state, response())
                feedback = second["feedback"][-1]
                self.assertEqual(feedback["status"], "refuted")
                self.assertEqual(feedback["counterexample"]["availability"], availability)
                self.assertEqual(feedback["counterexample"]["trace_identity"]["trace_id"], "7")
                self.assertIsNone(second["contract"])
                self.assertIn(
                    "reconstructed or invented", feedback["counterexample"]["trace_note"],
                )

    def test_a_rejected_or_empty_batch_asks_once_more_within_the_cap(self):
        for payload, status in (
            (response("shadow_count == 1'b0", signals=["shadow_count"]), "rejected_before_any_proof"),
            (response(batch=[]), "empty_batch"),
        ):
            with self.subTest(status=status):
                runner, stages, state = self.started()
                second = self.resume_with(runner, state, payload)
                self.assertEqual(second["stage"], bc.AWAITING)
                self.assertEqual(second["round"], 2)
                self.assertEqual(second["feedback"][-1]["status"], status)
                self.assertFalse(second["attempts"][0]["admitted"])
                generation = Path(second["attempts"][0]["generation"], "generation.json")
                self.assertEqual(json.loads(generation.read_text())["outcome"],
                                 "generated" if status == "empty_batch" else "invalid_response")
                self.assertNotIn("contract", [call[0] for call in stages.calls])

    def test_the_requirement_budget_caps_the_lane_at_two_batches(self):
        runner, stages, state = self.started(contract=["cex", "cex"],
                                             replay=["unreachable", "unreachable"])
        second = self.resume_with(runner, state, response())
        final = self.resume_with(runner, second, response("gray_count == binary_count",
                                                          signals=["binary_count", "gray_count"]))
        self.assertEqual((final["outcome"], final["reason"]), ("pending", "contract_not_proved"))
        self.assertEqual(final["stage"], bc.FINISHED)
        self.assertEqual(len(final["requests"]), 2)
        self.assertEqual(len(final["attempts"]), 2)
        self.assertEqual(len(final["feedback"]), 2)
        with self.assertRaises(bc.FlowError):
            self.resume_with(runner, final, response())

    def test_a_true_but_insufficient_contract_replays_before_asking_again(self):
        runner, stages, state = self.started(
            conditional=["cex"], replay=["unreachable", "unreachable"],
        )
        second = self.resume_with(runner, state, response())
        self.assertEqual(second["stage"], bc.AWAITING)
        self.assertEqual(second["round"], 2)
        feedback = second["feedback"][-1]
        self.assertEqual(feedback["status"], "proved_but_insufficient")
        self.assertIn("24'h", feedback["new_spurious_witness"])
        self.assertEqual(self.phases(second)[-2:], ["conditional", "replay"])
        self.assertIsNotNone(second["contract"])

    def test_a_conditional_counterexample_that_replays_refutes_the_original_target(self):
        runner, stages, state = self.started(
            conditional=["cex"], replay=["unreachable", "covered"],
        )
        final = self.resume_with(runner, state, response())
        self.assertEqual((final["outcome"], final["reason"]),
                         ("refuted", "exact_connected_replay"))
        self.assertEqual(final["stage"], bc.FINISHED)

    def test_a_conditional_counterexample_alone_is_not_an_original_bug(self):
        runner, stages, state = self.started(
            conditional=["cex"], replay=["unreachable", "undetermined"],
        )
        final = self.resume_with(runner, state, response())
        self.assertEqual((final["outcome"], final["reason"]),
                         ("pending", "connected_replay_pending"))
        self.assertNotEqual(final["outcome"], "refuted")


class BindingTests(FlowCase):
    def test_a_response_must_bind_to_the_exact_pending_request(self):
        runner, stages, state = self.started()
        path = runner.job / "response.json"
        path.write_bytes(response())
        with self.assertRaises(bc.FlowError):
            runner.resume(path, "0" * 64, "offline-fixture")
        with self.assertRaises(bc.FlowError):
            runner.resume(path, state["request_sha256"][::-1], "offline-fixture")

    def test_a_modified_request_or_source_refuses_the_resume(self):
        runner, stages, state = self.started()
        Path(state["request"]).write_bytes(b'{"tampered": true}\n')
        path = runner.job / "response.json"
        path.write_bytes(response())
        with self.assertRaises(bc.FlowError):
            runner.resume(path, state["request_sha256"], "offline-fixture")
        runner, stages, state = self.started()
        stages.script["verify_error"] = "The shared Gray proof context changed"
        with self.assertRaises(ValueError):
            self.resume_with(runner, state, response())

    def test_a_finished_or_unstarted_job_refuses_resume_and_request(self):
        runner, stages, state = self.started(cut="proven")
        path = runner.job / "response.json"
        path.write_bytes(response())
        with self.assertRaises(bc.FlowError):
            runner.resume(path, "0" * 64, "offline-fixture")
        with self.assertRaises(bc.FlowError):
            runner.pending_request()
        empty, _ = self.flow()
        with self.assertRaises(bc.FlowError):
            empty.read_state()

    def test_a_concurrent_resume_is_refused_while_the_job_is_held(self):
        runner, stages, state = self.started()
        path = runner.job / "response.json"
        path.write_bytes(response())
        with (runner.job / ".bc-lock").open("a") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(bc.FlowError):
                runner.resume(path, state["request_sha256"], "offline-fixture")
        self.assertEqual(runner.read_state()["stage"], bc.AWAITING)

    def test_each_round_keeps_its_own_request_response_and_evidence(self):
        runner, stages, state = self.started(contract=["cex", "proven"],
                                             replay=["unreachable", "unreachable"])
        second = self.resume_with(runner, state, response())
        final = self.resume_with(runner, second, response("gray_count == binary_count",
                                                          signals=["binary_count", "gray_count"]))
        paths = [item["path"] for item in final["requests"]]
        self.assertEqual(len(set(paths)), 2)
        self.assertTrue(all(Path(item).exists() for item in paths))
        self.assertNotEqual(final["requests"][0]["sha256"], final["requests"][1]["sha256"])
        generations = [attempt["generation"] for attempt in final["attempts"]]
        self.assertEqual(len(set(generations)), 2)
        self.assertTrue(all(Path(item, "request.json").exists() for item in generations))
        self.assertEqual((final["outcome"], final["reason"]),
                         ("proved", "native_cut_with_generated_contract"))

    def test_the_pending_request_report_binds_the_job_and_task(self):
        runner, stages, state = self.started()
        report = runner.pending_request()
        self.assertEqual(report["task"], CONTRACT_CANDIDATES)
        self.assertEqual(report["max_candidates"], 1)
        self.assertEqual(report["request_sha256"], state["request_sha256"])
        self.assertEqual(report["round"], 1)

    def test_the_status_report_never_attests_a_model_call(self):
        runner, stages, state = self.started()
        report = runner.status()
        self.assertEqual(report["lane"], bc.LANE)
        self.assertIsNone(report["actual_model_calls"])
        self.assertIn("unknown here", report["model_call_accounting"])
        self.assertIn("replaces the earlier one", report["accumulation"])
        # This lane's own prohibition stays in its state and report.
        self.assertEqual(report["helper_policy"], bc.HELPER_NOTE)
        self.assertIn("no private helper", report["helper_policy"])
        self.assertIn("runs no SST or induction query", report["helper_policy"])
        self.assertEqual(runner.read_state()["helper_policy"], bc.HELPER_NOTE)
        self.assertEqual(report["requests_created"], 1)
        self.assertEqual(report["jasper_report_version"], stages.version)


class DialectTests(FlowCase):
    """The agreed discriminator for the shared contract task."""

    def test_the_request_declares_the_agreed_vector_dialect(self):
        _, _, state = self.started()
        payload = Path(state["request"]).read_bytes()
        record = json.loads(payload.decode("utf-8"))
        self.assertEqual(bc.VECTOR_DIALECT, "vector_interface_v1")
        self.assertEqual(record["task"], CONTRACT_CANDIDATES)
        self.assertEqual(record["context"]["contract_dialect"], bc.VECTOR_DIALECT)
        self.assertIn("contract_interface", record["context"])
        self.assertIn("contract_grammar", record["context"])
        self.assertEqual(bc.audit_request_payload(payload)["task"], CONTRACT_CANDIDATES)

    def test_a_relabelled_or_undeclared_request_payload_is_refused(self):
        _, _, state = self.started()
        raw = json.loads(Path(state["request"]).read_bytes().decode("utf-8"))
        for name, mutate in {
            "helper_task": lambda record: record.update(task="helper_candidates"),
            "wrong_budget": lambda record: record.update(max_candidates=2),
            "wrong_schema": lambda record: record.update(schema_version=2),
            "absent_dialect": lambda record: record["context"].pop("contract_dialect"),
            "unknown_dialect": lambda record: record["context"].update(
                contract_dialect="scalar_left_right_v1"),
            "no_context": lambda record: record.update(context=None),
        }.items():
            with self.subTest(case=name):
                record = json.loads(json.dumps(raw))
                mutate(record)
                with self.assertRaises(bc.FlowError):
                    bc.audit_request_payload(json_bytes(record))
        with self.assertRaises(bc.FlowError):
            bc.audit_request_payload(b"not json")

    def test_a_resume_refuses_a_request_payload_that_lost_its_dialect(self):
        """The relabel refusal must come from the payload audit, not a hash mismatch."""
        runner, stages, state = self.started()
        record = json.loads(Path(state["request"]).read_bytes().decode("utf-8"))
        record["context"].pop("contract_dialect")
        payload = json_bytes(record)
        Path(state["request"]).write_bytes(payload)
        live = runner.read_state()
        live["request_sha256"] = digest(payload)
        runner.checkpoint(live)
        path = runner.job / "response.json"
        path.write_bytes(response())
        final = runner.resume(path, digest(payload), "offline-fixture")
        feedback = final["feedback"][-1]
        self.assertEqual(feedback["status"], "rejected_before_any_proof")
        self.assertIn("vector contract dialect", feedback["reason"])
        self.assertNotIn("contract", [call[0] for call in stages.calls])

    def test_an_offline_response_stays_labelled_offline(self):
        runner, stages, state = self.started()
        final = self.resume_with(runner, state, response(), origin="offline-fixture")
        attempt = final["attempts"][0]
        self.assertEqual(attempt["response_origin"], "offline-fixture")
        self.assertIn("not evidence of a model call", attempt["origin_note"])
        self.assertIsNone(attempt["attested_model_calls"])
        self.assertEqual(attempt["request_sha256"], state["request_sha256"])
        self.assertTrue(Path(attempt["response_path"]).exists())
        self.assertEqual(
            digest(Path(attempt["response_path"]).read_bytes()), attempt["response_sha256"],
        )
        self.assertEqual(runner.report(final)["actual_model_calls"], None)


class NoHelperLaneTests(FlowCase):
    """This lane generates no helper and issues no step or induction query."""

    def test_no_request_of_this_lane_is_ever_a_helper_requirement(self):
        runner, stages, state = self.started(contract=["cex", "cex"],
                                             replay=["unreachable", "unreachable"])
        second = self.resume_with(runner, state, response())
        final = self.resume_with(runner, second, response(
            "gray_count == binary_count", signals=["binary_count", "gray_count"],
        ))
        self.assertEqual(final["stage"], bc.FINISHED)
        for request in final["requests"]:
            self.assertEqual(request["task"], CONTRACT_CANDIDATES)
            payload = json.loads(Path(request["path"]).read_bytes().decode("utf-8"))
            self.assertEqual(payload["task"], CONTRACT_CANDIDATES)
            self.assertNotIn("helper_interface", payload["context"])
            self.assertNotIn("helper_candidates", json.dumps(payload))
        self.assertEqual(final["pending_task"], CONTRACT_CANDIDATES)
        self.assertIn("no private helper", runner.report(final)["helper_policy"])
        self.assertNotIn("sst", [call[0] for call in stages.calls])

    def test_the_lane_hooks_are_inert_here(self):
        """A stalled contract refines; no support is ever attached to an import."""
        runner, stages, state = self.started(contract=["undetermined"],
                                             contract_event={"raw_reason": "time_limit"})
        second = self.resume_with(runner, state, response())
        self.assertEqual(second["feedback"][-1]["status"], "not_proved")
        self.assertNotIn("helper_attempt", second["feedback"][-1])
        self.assertEqual(second["round"], 2)
        self.assertEqual(second["pending_task"], CONTRACT_CANDIDATES)
        self.assertEqual(bc.ContractFlow.lane, bc.LANE)
        self.assertEqual(bc.ContractFlow.state_file, bc.STATE_FILE)
        self.assertEqual(bc.ContractFlow.artifact_prefix, "bc")
        self.assertEqual(runner.extra_state(), {})
        boundary = gray.parse_group_boundary(
            group_events("GRAY_CONTRACT_x"), "GRAY_CONTRACT_x",
        )
        self.assertEqual(runner.contract_support(second, None, boundary), ())

    def test_a_recorded_dependency_is_never_dropped_by_rehydration(self):
        """A serialized conditional result must not reopen as an independent one."""
        runner, stages, state = self.started()
        entry = [item for item in state["phases"] if item["phase"] == "anchor_control"][-1]
        # In memory the projection keeps the typed empty tuple; after the state
        # file round trip it is an empty JSON list. Both are empty, and both
        # rebuild to no dependency.
        self.assertEqual(entry["evidence"]["dependencies"], ())
        record = [item for item in runner.read_state()["phases"]
                  if item["phase"] == "anchor_control"][-1]["evidence"]
        self.assertEqual(record["dependencies"], [])
        rebuilt = bc.rehydrate_evidence(record)
        self.assertEqual(rebuilt.dependencies, ())
        self.assertEqual(bc.rehydrate_evidence(entry["evidence"]).dependencies, ())
        for name, declared in {
            "self": [{"fact": {"name": record["context"]["target"],
                               "context": record["context"]}, "bridge": None}],
            "other": [{"fact": {"name": "GRAY_HELPER_x", "context": record["context"]},
                       "bridge": None}],
            "opaque": ["something"],
        }.items():
            with self.subTest(case=name):
                with self.assertRaises(bc.FlowError) as caught:
                    bc.rehydrate_evidence(dict(record, dependencies=declared))
                self.assertIn("dependencies", str(caught.exception))
        # The durable path a reopened job actually uses fails closed too.
        live = runner.read_state()
        for item in live["phases"]:
            if item["phase"] == "anchor_control":
                item["evidence"]["dependencies"] = [{"fact": {
                    "name": "GRAY_HELPER_x", "context": record["context"]}, "bridge": None}]
        runner.checkpoint(live)
        with self.assertRaises(bc.FlowError):
            runner.admitted_control(runner.read_state())

    def test_a_proved_contract_of_this_lane_imports_no_assumption(self):
        runner, stages, state = self.started()
        final = self.resume_with(runner, state, response())
        transfer = json.loads(Path(final["contract"]["transfer_path"]).read_bytes())
        self.assertEqual(transfer["contract"]["support"], [])
        self.assertEqual(transfer["contract"]["group"]["assume_tails"], [])
        self.assertEqual(final["contract"]["imported_support"], "DEPENDENCY_0")


class RealAdapterTests(unittest.TestCase):
    """The actual GrayCutCase on a temporary workspace. No Jasper is launched."""

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        (self.workspace / "cadencerc").write_text("# synthetic setup\n", encoding="utf-8")
        patcher = patch.dict(os.environ, {"CIV_WORKSPACE_ROOT": str(self.workspace)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_bc_job_pins_and_reverifies_the_new_controllers(self):
        case = run_cut.GrayCutCase.create(self.workspace / "bc-job", None, run_cut.BC_MODE)
        pinned = set(case.config["support_pins"])
        for path in run_cut.CONTROLLER_FILES:
            self.assertIn(str(path.absolute()), pinned)
        self.assertIsNone(case.config["candidate"])
        case.verify()
        run_cut.GrayCutCase(self.workspace / "bc-job").verify()

    def test_a_template_job_does_not_depend_on_the_new_controllers(self):
        case = run_cut.GrayCutCase.create(
            self.workspace / "prove-job", gray.stage_candidate("gray_relation"), "prove",
        )
        pinned = set(case.config["support_pins"])
        for path in run_cut.CONTROLLER_FILES:
            self.assertNotIn(str(path.absolute()), pinned)
        case.verify()

    def test_a_changed_controller_refuses_the_job(self):
        copies = self.root / "controllers"
        copies.mkdir()
        staged = []
        for path in run_cut.CONTROLLER_FILES:
            target = copies / path.name
            target.write_bytes(path.read_bytes())
            staged.append(target)
        job = self.workspace / "pinned-job"
        with patch.object(run_cut, "CONTROLLER_FILES", tuple(staged)):
            case = run_cut.GrayCutCase.create(job, None, run_cut.BC_MODE)
            case.verify()
            staged[0].write_bytes(staged[0].read_bytes() + b"\n# edited controller\n")
            with self.assertRaises(ValueError):
                case.verify()
            with self.assertRaises(ValueError):
                run_cut.GrayCutCase(job)

    def test_phase_filenames_continue_after_a_reopen(self):
        job = self.workspace / "sequence-job"
        case = run_cut.GrayCutCase.create(job, None, run_cut.BC_MODE)
        self.assertEqual(case.sequence, 0)
        for name in ("01-cut.tcl", "02-anchor.tcl"):
            (job / name).write_text("# synthetic\n", encoding="utf-8")
        self.assertEqual(run_cut.GrayCutCase(job).sequence, 2)

    # The identity the validated provider query licenses, and the actual event
    # shape gray_save_group_cex emits for it.
    EXPECTED = {
        "property": "GRAY_CONTRACT_x", "trace_id": "7",
        "query_trace_ids": ["7"], "query_trace_length": "3",
    }
    EXPORT = {
        "event": "gray_group_cex", "property": "GRAY_CONTRACT_x", "trace_id": "7",
        "tag": "", "waveform": f"{run_cut.GROUP_CEX_STEM}.vcd", "length": "3",
    }

    def exported_run(self, name, raw, length="3"):
        """A run directory holding the fixed export artifacts of one query."""
        run_dir = self.root / name
        run_dir.mkdir()
        (run_dir / f"{run_cut.GROUP_CEX_STEM}.vcd").write_bytes(raw)
        (run_dir / f"{run_cut.GROUP_CEX_STEM}.length").write_text(f"{length}\n")
        return run_dir

    def test_the_provider_export_is_retained_hashed_and_bounded(self):
        case = run_cut.GrayCutCase.create(self.workspace / "cex-job", None, run_cut.BC_MODE)
        head = "$date synthetic $end\n" + "x" * run_cut.MAX_CEX_PREVIEW
        raw = (head + "y" * run_cut.MAX_CEX_TAIL + "#9 b0 a\n").encode()
        run_dir = self.exported_run("run", raw)
        record = case.group_counterexample(
            {"run_dir": str(run_dir), "events": [dict(self.EXPORT)]},
            "provider-cex-round-1", self.EXPECTED,
        )
        self.assertEqual(record["availability"], "exported")
        self.assertEqual(record["waveform_sha256"], digest(raw))
        self.assertEqual(record["waveform_bytes"], len(raw))
        self.assertEqual(record["native_trace_id"], "7")
        self.assertEqual(record["native_length"], "3")
        self.assertEqual(record["length_agreement"],
                         "equal_to_recorded_query_trace_length")
        self.assertEqual(record["expected_identity"], self.EXPECTED)
        self.assertTrue(record["preview_truncated"])
        self.assertEqual(len(record["preview"]), run_cut.MAX_CEX_PREVIEW)
        self.assertEqual(record["preview_tail"],
                         raw.decode()[-run_cut.MAX_CEX_TAIL:])
        self.assertTrue(record["preview_tail"].endswith("#9 b0 a\n"))
        self.assertEqual(Path(record["waveform_path"]).read_bytes(), raw)
        self.assertIn("not projected", record["note"])
        self.assertIn("may omit the later samples", record["preview_note"])

    def test_an_export_of_another_query_is_mismatched_not_a_counterexample(self):
        """Wrong property, foreign or malformed id, tag, filename or length."""
        case = run_cut.GrayCutCase.create(self.workspace / "cex-bind-job", None, run_cut.BC_MODE)
        cases = {
            "wrong_property": ({"property": "GRAY_CONTRACT_other"}, "instead of the validated"),
            "foreign_trace_id": ({"trace_id": "9"}, "is not the validated"),
            "symbolic_trace_id": ({"trace_id": "latest"}, "is not an integer"),
            "tagged_trace": ({"tag": "sst"}, "tagged"),
            "wrong_waveform": ({"waveform": "other.vcd"}, "instead of"),
            "wrong_length": ({"length": "5"}, "differs from the length"),
            "malformed_length": ({"length": "many"}, "not a positive integer"),
            "missing_field": ({"tag": None}, "has no tag field"),
        }
        for name, (change, phrase) in cases.items():
            with self.subTest(case=name):
                run_dir = self.exported_run(f"bind-{name}", b"$date synthetic $end\n")
                event = {**self.EXPORT, **change}
                record = case.group_counterexample(
                    {"run_dir": str(run_dir), "events": [event]}, name, self.EXPECTED,
                )
                self.assertEqual(record["availability"], "mismatched")
                self.assertIn(phrase, record["reason"])
                self.assertEqual(record["native_records"], [event])
                self.assertNotIn("waveform_path", record)
                self.assertFalse((case.job / f"{name}.vcd").exists())

    def test_a_trace_id_outside_the_reported_query_ids_is_refused(self):
        """Even a self-consistent expectation must name an id that query reported."""
        case = run_cut.GrayCutCase.create(self.workspace / "cex-foreign-job", None,
                                          run_cut.BC_MODE)
        run_dir = self.exported_run("foreign-run", b"$date synthetic $end\n")
        record = case.group_counterexample(
            {"run_dir": str(run_dir), "events": [dict(self.EXPORT)]}, "foreign",
            {**self.EXPECTED, "query_trace_ids": ["4", "5"]},
        )
        self.assertEqual(record["availability"], "mismatched")
        self.assertIn("this provider query reported", record["reason"])

    def test_a_retained_length_artifact_must_agree_with_the_export(self):
        case = run_cut.GrayCutCase.create(self.workspace / "cex-length-job", None,
                                          run_cut.BC_MODE)
        run_dir = self.exported_run("length-run", b"$date synthetic $end\n", length="4")
        record = case.group_counterexample(
            {"run_dir": str(run_dir), "events": [dict(self.EXPORT)]}, "length", self.EXPECTED,
        )
        self.assertEqual(record["availability"], "mismatched")
        self.assertIn("length artifact", record["reason"])

    def test_a_missing_or_repeated_export_is_recorded_not_invented(self):
        case = run_cut.GrayCutCase.create(
            self.workspace / "cex-missing-job", None, run_cut.BC_MODE,
        )
        run_dir = self.root / "empty-run"
        run_dir.mkdir()
        skipped = {
            "event": "gray_group_cex_skipped", "property": "GRAY_CONTRACT_x",
            "reason": "no_single_integer_trace", "ids": "4 5",
        }
        record = case.group_counterexample(
            {"run_dir": str(run_dir), "events": [skipped]}, "skipped", self.EXPECTED,
        )
        self.assertEqual(record["availability"], "unavailable")
        self.assertEqual(record["native_records"], [skipped])
        self.assertEqual(record["expected_identity"], self.EXPECTED)
        unreadable = case.group_counterexample(
            {"run_dir": str(run_dir), "events": [dict(self.EXPORT)]}, "unreadable",
            self.EXPECTED,
        )
        self.assertEqual(unreadable["availability"], "export_unreadable")
        self.assertFalse((case.job / "unreadable.vcd").exists())
        duplicates = self.exported_run("duplicate-run", b"$date synthetic $end\n")
        repeated = case.group_counterexample(
            {"run_dir": str(duplicates), "events": [dict(self.EXPORT), dict(self.EXPORT)]},
            "repeated", self.EXPECTED,
        )
        self.assertEqual(repeated["availability"], "mismatched")
        self.assertIn("2 counterexample exports", repeated["reason"])
        self.assertFalse((case.job / "repeated.vcd").exists())

    def test_the_loader_exports_a_group_counterexample_without_host_signals(self):
        text = (run_cut.HERE / gray.LOADER).read_text(encoding="utf-8")
        start = text.index("proc gray_save_group_cex")
        body = text[start:text.index("proc gray_export_witness")]
        self.assertIn("visualize -violation -property $property -trace_id $id", body)
        self.assertIn("visualize -save -vcd ${stem}.vcd -force", body)
        self.assertIn("string is integer -strict", body)
        self.assertIn("gray_group_cex_skipped", body)
        self.assertIn("gray_group_cex_error", body)
        self.assertNotIn("visualize -add_sig", body)
        self.assertNotIn("dut.", body)


class OfflineFixtureTests(unittest.TestCase):
    """The two hand-written offline control responses.

    These files are controls for exercising the lane's two outcome paths with no
    model and no network. They are not model-discovery evidence, they are never
    shown in a real prompt, and nothing in the lane reads them on its own.
    """

    FIXTURES = run_cut.HERE / "fixtures"

    def fixture(self, name):
        return (self.FIXTURES / name).read_bytes()

    def test_both_control_responses_are_admitted_as_response_candidates(self):
        for name, expression, candidate_id in (
            ("false-contract-response.json", "gray_count == binary_count",
             "c_counters_agree"),
            ("true-contract-response.json", gray.GRAY_RELATION,
             "c_gray_binary_relation"),
        ):
            with self.subTest(fixture=name):
                payload = self.fixture(name)
                candidate, metadata = bc.admit_response(contract_request(), payload)
                self.assertEqual(candidate.candidate_id, candidate_id)
                self.assertEqual(candidate.expression, expression)
                self.assertEqual(candidate.signals, ("binary_count", "gray_count"))
                self.assertEqual(candidate.origin, gray.RESPONSE_ORIGIN)
                self.assertEqual(candidate.discovery, gray.RESPONSE_DISCOVERY)
                self.assertEqual(gray.readmit_candidate(candidate), candidate)
                self.assertEqual(metadata["model_id"], gray.OFFLINE_ORIGIN)
                self.assertEqual(metadata["reported_backend_id"], gray.OFFLINE_ORIGIN)
                self.assertIn("Offline control fixture", candidate.rationale)
                self.assertIn("not model output", candidate.rationale)

    def test_the_controls_claim_no_model_and_label_their_own_intent(self):
        for name in ("false-contract-response.json", "true-contract-response.json"):
            with self.subTest(fixture=name):
                record = json.loads(self.fixture(name).decode("utf-8"))
                self.assertEqual(record["model_id"], gray.OFFLINE_ORIGIN)
                self.assertEqual(record["backend_id"], gray.OFFLINE_ORIGIN)
                self.assertNotIn("usage", record)
                self.assertEqual(len(record["candidates"]), bc.MAX_CANDIDATES)
                self.assertTrue(record["candidates"][0]["id"].startswith("c_"))

    def test_no_controller_reads_a_fixture_on_its_own(self):
        """A real job's response must arrive through the operator, never by default."""
        for path in (Path(bc.__file__), run_cut.HERE / "run_cut.py",
                     run_cut.HERE / "run_bc.py"):
            with self.subTest(module=path.name):
                text = path.read_text(encoding="utf-8")
                for literal in ('"fixtures"', "'fixtures'", "fixtures/"):
                    self.assertNotIn(literal, text)
                for name in ("c_counters_agree", "c_gray_binary_relation"):
                    self.assertNotIn(name, text)


class TransferAdmissionTests(unittest.TestCase):
    """The transfer validator must re-admit a generated formula, not a template."""

    def test_a_generated_candidate_survives_transfer_re_admission(self):
        candidate = gray.admit_generated(
            GENERATED, candidate_id="c_interface_guard", rationale="r",
            signals=["binary_count", "gray_count", "step"],
        )
        self.assertEqual(gray.readmit_candidate(candidate), candidate)
        self.assertIsNone(candidate.template)

    def test_a_forged_provenance_or_expression_is_refused(self):
        candidate = gray.admit_generated(
            GENERATED, candidate_id="c_guard", rationale="r",
            signals=["binary_count", "gray_count", "step"],
        )
        # Relabelling a generated formula as a reviewed template sends it to the
        # template matcher, which does not know it.
        with self.assertRaises(ValueError):
            gray.readmit_candidate(
                replace(candidate, origin=gray.REVIEWED_ORIGIN, discovery=gray.HANDWRITTEN),
            )
        with self.assertRaises(ValueError):
            gray.readmit_candidate(
                replace(candidate, expression="shadow_count == 1'b0", signals=("shadow_count",)),
            )
        with self.assertRaises(ValueError):
            gray.readmit_candidate(replace(candidate, candidate_id="h_guard"))
        with self.assertRaises(ValueError):
            gray.readmit_candidate(replace(candidate, rationale="  "))
        forged = replace(candidate, template="gray_relation")
        self.assertNotEqual(gray.readmit_candidate(forged), forged)
        with self.assertRaises(ValueError):
            gray.admit_generated(GENERATED, candidate_id="c_guard", rationale="r",
                                 origin=gray.REVIEWED_ORIGIN)
        with self.assertRaises(ValueError):
            gray.readmit_candidate("c_guard")


if __name__ == "__main__":
    unittest.main()
