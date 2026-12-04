"""Offline guards for the M1 lane: outer contract, inner provider helpers.

No test launches Jasper and no test proves anything. A synthetic stage adapter
returns scripted native records so the stall classification, the step query, the
bounded helper batch, the independent helper proofs, the certified dependency
chain, the transfer gate and every refusal can be checked without a tool.
Outcomes printed here are routing decisions over fixtures, not proof results.
"""

from dataclasses import asdict
import fcntl
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from civ import shared_gray_contract_flow as bc
from civ import shared_gray_cut as gray
from civ import shared_gray_m1_flow as m1
from civ.generation import (
    CONTRACT_CANDIDATES, HELPER_CANDIDATES, GenerationRequest, digest, json_bytes,
)
from examples.shared_gray import run_cut
from test_shared_gray_contract_flow import FakeStages, contract_request, response
from test_shared_gray_cut import evidence as proof_evidence, group_events


GROUP_TRACE = "\n".join([
    "$date stub $end",
    "$version jasper-stub $end",
    "$timescale 1ns $end",
    f"$scope module {gray.GROUP_TOP} $end",
    "$var wire 1 ! clk $end",
    "$var wire 1 \" rst $end",
    "$var wire 1 # step $end",
    "$scope module b $end",
    "$var wire 24 $ count [23:0] $end",
    "$upscope $end",
    "$scope module c $end",
    "$var wire 24 % count [23:0] $end",
    "$var wire 24 & flip_mask [23:0] $end",
    "$var wire 1 ' lower_one_seen $end",
    "$upscope $end",
    "$upscope $end",
    "$enddefinitions $end",
    "#0",
    "0!",
    "b000000000000000000000001 $",
    "#1",
    "1!",
]) + "\n"
# Two provider-internal invariants used as scripted candidates. Nothing here is
# a claim that either holds: the native answer is scripted by each test.
TRUE_HELPERS = (
    ("h_gray_mask_nonzero", "c.flip_mask != 24'h000000", ["c.flip_mask"]),
    ("h_binary_count_alias", "b.count == binary_count", ["b.count", "binary_count"]),
)
ONE_HELPER = (TRUE_HELPERS[0],)
STALLED = {"contract": ["undetermined"], "contract_event": {"raw_reason": "time_limit"}}
FIXTURES = run_cut.HERE / "fixtures"


def clean_run(events, **overrides):
    """The clean result envelope the runner wraps native events in."""
    record = {
        "outcome": "completed", "returncode": 0, "sources_changed": False,
        "retained_slot": None, "artifact_errors": (), "events": list(events),
    }
    record.update(overrides)
    return record


def helper_response(helpers=TRUE_HELPERS, *, extra=None,
                    rationale="Blocks the recorded step without excluding reachable states."):
    record = {"candidates": [
        {"id": name, "expression": expression, "rationale": rationale, "signals": list(signals)}
        for name, expression, signals in helpers
    ]}
    record.update(extra or {})
    return json_bytes(record)


def helper_requirement(max_candidates=m1.MAX_HELPERS, task=HELPER_CANDIDATES, **context):
    """A minimal helper request whose bytes pass this lane's own payload audit."""
    payload = json_bytes({
        "schema_version": 1, "task": task, "instructions": "stub requirement",
        "max_candidates": max_candidates,
        "context": {"helper_interface": m1.helper_interface(), **context},
    })
    return GenerationRequest(payload, max_candidates, HELPER_CANDIDATES)


class M1FakeStages(FakeStages):
    """The scripted BC stages plus the scripted inner provider queries."""

    def __init__(self, job, **script):
        super().__init__(job, **script)
        # The retained attestations this fake "wrote": the narrow server-side
        # boundary a certificate re-check crosses, modelled explicitly.
        self.retained = {}
        self.script.setdefault("sst", "cti")
        self.script.setdefault("cti_export", "exported")
        self.script.setdefault("helpers", ["proven"])
        self.script.setdefault("helper_boundary", True)
        self.script.setdefault("helper_cex_export", "exported")
        self.script.setdefault("retry", ["proven"])
        self.script.setdefault("retry_assume", None)
        self.script.setdefault("retry_cex_export", "exported")
        self.script.setdefault("drop_attestation", False)
        self.script.setdefault("drop_identity", False)
        self.script.setdefault("drop_proof_summary", False)

    def inner_limits(self):
        return dict(run_cut.M1_LIMITS)

    def attested(self, record, target, kind, evidence=None, result=None, context=None):
        """Add the retained native identity the real driver reports per query.

        The retained bytes carry the run identity *and* the canonical proof
        summary of that run, exactly as the driver's attestation does.
        `drop_identity` models a phase record that cannot be pinned at all;
        `drop_attestation` models a run whose retained attestation is gone;
        `drop_proof_summary` models retained bytes from before that projection
        existed.
        """
        if self.script["drop_identity"]:
            return record
        run_id = record["run_id"]
        identity = dict(
            record, target=target, query_kind=kind,
            expected_script_sha256=digest(f"script-{run_id}".encode()),
            attestation_path=str(self.job / f"{run_id}-attestation.json"),
            attestation_sha256=digest(f"attestation-{run_id}".encode()),
        )
        if not self.script["drop_attestation"]:
            retained = dict(m1.native_identity(identity, target, kind))
            if evidence is not None and not self.script["drop_proof_summary"]:
                retained["proof_summary"] = gray.proof_summary(
                    evidence, (result or {}).get("events", ()), context,
                )
            self.retained[run_id] = retained
        return identity

    def recheck_native_run(self, identity):
        """Model the server-side re-read of one retained native attestation."""
        self.calls.append(("recheck_native_run", identity.get("run_id")))
        stored = self.retained.get(identity.get("run_id"))
        if stored is None:
            raise OSError(f"no retained attestation for {identity.get('run_id')}")
        if {key: stored.get(key) for key in m1.NATIVE_IDENTITY_KEYS} != identity:
            raise ValueError("the retained attestation describes a different run")
        return stored

    # -- the separate step query ----------------------------------------------

    def provider_sst(self, candidate):
        target = gray.contract_target(candidate)
        context = gray.group_context(self.environment, target)
        mode = self.script["sst"]
        events = group_events(target) if self.script["group_boundary"] else []
        step = {
            "event": "property", "property": target, "query_kind": gray.SST_KIND,
            "status": "undetermined", "validity_status": "undetermined",
            "raw_reason": "sst_cex", "sst": "1", "target_bound": "0", "helper": "0",
            "trace_id": "11 12", "trace_length": "2",
        }
        if mode == "no_step_record":
            step = None
        elif mode == "ordinary_record":
            step = dict(step, sst="0", query_kind=gray.CONTRACT_KIND)
        elif mode == "no_trace_identity":
            step = dict(step, trace_id="latest")
        records = [row for row in (step,) if row is not None]
        run_id = f"synthetic-sst-{len(self.calls)}"
        result = {
            "outcome": "completed", "run_id": run_id,
            "run_dir": str(self.job / run_id), "returncode": 0, "sources_changed": False,
            "artifact_errors": (), "retained_slot": None, "events": [*records, *events],
        }
        result.update(self.script.get("sst_result") or {})
        record = {"run_id": run_id, "query_kind": gray.SST_KIND,
                  "artifact_errors": list(result["artifact_errors"]),
                  "run_dir": result["run_dir"], "target": target}
        self.calls.append(("provider_sst", mode))
        boundary = gray.parse_group_boundary(events, target) if events else None
        return result, boundary, record

    def group_cti(self, result, name, expected):
        self.calls.append(("group_cti", name, dict(expected)))
        mode = self.script["cti_export"]
        if mode == "raise":
            raise OSError("synthetic step export failure")
        if mode in ("unavailable", "mismatched"):
            return {"availability": mode, "reason": f"synthetic {mode}",
                    "expected_identity": dict(expected), "note": "synthetic record"}
        raw = (b"x" * (bc.MAX_TRACE_BYTES + 1)) if mode == "too_large" else GROUP_TRACE.encode()
        path = self.job / f"{name}.vcd"
        path.write_bytes(raw)
        record = {
            "availability": "exported", "waveform_path": str(path),
            "waveform_sha256": digest(raw), "waveform_bytes": len(raw),
            "native_trace_id": "11", "native_length": "2",
            "expected_identity": dict(expected), "preview": GROUP_TRACE[:64],
            "preview_truncated": False, "preview_tail": "", "note": "synthetic record",
        }
        if mode == "changed":
            path.write_bytes(raw + b"$comment changed $end\n")
        return record

    # -- independent helper proofs and the one conditional retry --------------

    def helper(self, candidate):
        status = self.pop("helpers")
        target = gray.helper_target(candidate.expression)
        context = gray.group_context(self.environment, target)
        events = group_events(target) if self.script["helper_boundary"] else []
        evidence, result, record = self.native(
            context, gray.HELPER_KIND, status, events,
            event_extra=self.script.get("helper_event"),
            result_extra=self.script.get("helper_result"),
        )
        record = self.attested(
            record, target, gray.HELPER_KIND, evidence=evidence, result=result,
            context=context,
        )
        self.calls.append(("helper", status))
        boundary = gray.parse_group_boundary(events, target) if events else None
        return evidence, boundary, result, record

    def helper_counterexample(self, result, name, expected):
        self.calls.append(("helper_counterexample", name, dict(expected)))
        mode = self.script["helper_cex_export"]
        if mode == "raise":
            raise OSError("synthetic helper export failure")
        if mode != "exported":
            return {"availability": "unavailable", "reason": "synthetic skip",
                    "expected_identity": dict(expected), "note": "synthetic record"}
        raw = GROUP_TRACE.encode()
        path = self.job / f"{name}.vcd"
        path.write_bytes(raw)
        return {
            "availability": "exported", "waveform_path": str(path),
            "waveform_sha256": digest(raw), "waveform_bytes": len(raw),
            "native_trace_id": expected["trace_id"], "native_length": "2",
            "expected_identity": dict(expected), "preview": GROUP_TRACE[:64],
            "preview_truncated": False, "preview_tail": "", "note": "synthetic record",
        }

    def contract_with_support(self, candidate, support):
        status = self.pop("retry")
        target = gray.contract_target(candidate)
        context = gray.group_context(self.environment, target)
        names = tuple(name for name, _ in support)
        declared = self.script["retry_assume"]
        tails = " ".join(names if declared is None else declared)
        events = (group_events(target, assume_tails=tails)
                  if self.script["group_boundary"] else [])
        evidence, result, record = self.native(
            context, gray.CONTRACT_KIND, status, events,
            event_extra=self.script.get("retry_event"),
        )
        self.calls.append(("contract_with_support", status, names))
        boundary = None
        if events:
            try:
                boundary = gray.parse_group_boundary(events, target, names)
            except ValueError:
                boundary = None
        return evidence, boundary, result, record

    def group_counterexample(self, result, name, expected):
        """The conditional query exports its own counterexample like the standalone one."""
        if self.script["retry_cex_export"] != "exported":
            self.calls.append(("group_counterexample", name, dict(expected)))
            return {"availability": self.script["retry_cex_export"],
                    "reason": "synthetic skip", "expected_identity": dict(expected),
                    "note": "synthetic record"}
        return super().group_counterexample(result, name, expected)


class M1Case(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.jobs = 0

    def flow(self, **script):
        self.jobs += 1
        job = self.root / f"job-{self.jobs}"
        stages = M1FakeStages(job, **script)
        return m1.M1ContractFlow(job, stages), stages

    def started(self, **script):
        runner, stages = self.flow(**script)
        return runner, stages, runner.start()

    def resume_with(self, runner, state, payload, origin="offline-fixture"):
        path = runner.job / f"response-{state['round']}-{len(state['attempts'])}.json"
        path.write_bytes(payload)
        return runner.resume(path, state["request_sha256"], origin)

    def stalled(self, **script):
        """A started job whose first contract query is a legitimate stall."""
        return self.started(**{**STALLED, **script})

    def kinds(self, stages):
        return [call[0] for call in stages.calls]

    def phases(self, state):
        return [entry["phase"] for entry in state["phases"]]

    def payload(self, state):
        return json.loads(Path(state["request"]).read_bytes().decode("utf-8"))


class LaneIdentityTests(M1Case):
    def test_the_start_is_the_bc_start_and_asks_only_for_a_contract(self):
        runner, stages, state = self.started()
        self.assertEqual(state["lane"], m1.LANE)
        self.assertNotEqual(m1.LANE, bc.LANE)
        self.assertEqual(runner.path.name, "m1-state.json")
        self.assertEqual(self.phases(state), ["cut", "anchor_control", "replay"])
        self.assertEqual(state["stage"], bc.AWAITING)
        self.assertEqual(state["pending_task"], CONTRACT_CANDIDATES)
        self.assertEqual(Path(state["request"]).name, "m1-request-1.json")
        self.assertEqual(self.payload(state)["task"], CONTRACT_CANDIDATES)
        self.assertEqual(state["helper_rounds"], [])
        self.assertEqual(state["certified_helpers"], [])
        self.assertNotIn("provider_sst", self.kinds(stages))

    def test_the_inner_budgets_are_recorded_separately_from_the_shared_ones(self):
        runner, stages, state = self.started()
        self.assertEqual(state["limits"], dict(run_cut.LIMITS))
        self.assertEqual(state["inner_limits"], dict(run_cut.M1_LIMITS))
        self.assertFalse(set(run_cut.LIMITS) & set(run_cut.M1_LIMITS))
        report = runner.report(state)
        self.assertEqual(report["inner_limits"], dict(run_cut.M1_LIMITS))
        self.assertIn("recorded separately", report["inner_cost_note"])
        self.assertEqual(report["max_helpers_per_batch"], 2)
        self.assertEqual(report["max_helper_batches"], 1)

    def test_the_outer_request_policy_is_shared_while_the_lane_policy_is_not(self):
        """One outer generation policy; two distinct lane policies.

        The contract request of this lane must be the shared one, so the outer
        call stays aligned with the baseline and carries no lane-specific hint.
        What differs is each lane's own durable policy.
        """
        runner, stages, state = self.started()
        context = self.payload(state)["context"]
        self.assertEqual(context["helper_policy"], bc.REQUEST_HELPER_SCOPE)
        # The shared request never asserts the baseline's prohibition here, and
        # never advertises this lane's inner attempt either.
        self.assertNotEqual(context["helper_policy"], bc.HELPER_NOTE)
        self.assertNotEqual(context["helper_policy"], m1.HELPER_POLICY)
        payload = Path(state["request"]).read_bytes().decode("utf-8")
        for leak in ("runs no SST", "induction query", "helper_candidates",
                     "step query", "counterexample to induction", "DEPENDENCY_"):
            with self.subTest(leak=leak):
                self.assertNotIn(leak, payload)
        # The lane policies stay distinct, in the state and in the report.
        self.assertEqual(state["helper_policy"], m1.HELPER_POLICY)
        self.assertEqual(runner.report(state)["helper_policy"], m1.HELPER_POLICY)
        self.assertNotEqual(m1.HELPER_POLICY, bc.HELPER_NOTE)

    def test_a_directly_proved_contract_records_no_helper_needed(self):
        """The honest normal outcome of this toy: C proves on its own."""
        runner, stages, state = self.started()
        final = self.resume_with(runner, state, response())
        self.assertEqual((final["outcome"], final["reason"]),
                         ("proved", "native_cut_with_generated_contract"))
        self.assertEqual(final["helper_interaction"], m1.NO_HELPER_NEEDED)
        self.assertEqual(final["helper_rounds"], [])
        self.assertEqual(final["certified_helpers"], [])
        self.assertEqual(final["contract"]["imported_support"], "DEPENDENCY_0")
        for forbidden in ("provider_sst", "helper", "contract_with_support", "group_cti"):
            self.assertNotIn(forbidden, self.kinds(stages))
        self.assertEqual(runner.report(final)["helper_interaction"], m1.NO_HELPER_NEEDED)


class StallClassificationTests(M1Case):
    def classify(self, **script):
        runner, stages = self.flow(**script)
        candidate, _ = bc.admit_response(contract_request(), response())
        evidence, group, result, record = stages.contract(candidate)
        context = gray.group_context(stages.environment, gray.contract_target(candidate))
        return m1.stall_classification(evidence, context, group, result)

    def test_only_an_expired_clean_ordinary_query_is_a_stall(self):
        self.assertEqual(self.classify(**STALLED), "stalled")
        self.assertEqual(
            self.classify(contract=["unprocessed"],
                          contract_event={"raw_reason": "per_property_time_limit"}),
            "stalled",
        )

    def test_a_refuted_proved_dirty_bounded_or_unknown_result_is_not_a_stall(self):
        for name, script in {
            "proved": {"contract": ["proven"]},
            "refuted": {"contract": ["cex"]},
            "undetermined_reason": {"contract": ["undetermined"]},
            "bounded": {"contract": ["undetermined"],
                        "contract_event": {"raw_reason": "time_limit", "target_bound": "4"}},
            "sst_record": {"contract": ["undetermined"],
                           "contract_event": {"raw_reason": "time_limit", "sst": "1"}},
            "helper_record": {"contract": ["undetermined"],
                              "contract_event": {"raw_reason": "time_limit", "helper": "1"}},
            "dirty": {"contract": ["undetermined"],
                      "contract_event": {"raw_reason": "time_limit"},
                      "contract_result": {"artifact_errors": ("boom",)}},
            "sources_changed": {"contract": ["undetermined"],
                                "contract_event": {"raw_reason": "time_limit"},
                                "contract_result": {"sources_changed": True}},
            "retained_slot": {"contract": ["undetermined"],
                              "contract_event": {"raw_reason": "time_limit"},
                              "contract_result": {"retained_slot": "slot-1"}},
            "incomplete": {"contract": ["undetermined"],
                           "contract_event": {"raw_reason": "time_limit"},
                           "contract_result": {"outcome": "tool_error"}},
            "mismatched_validity": {"contract": ["undetermined"],
                                    "contract_event": {"raw_reason": "time_limit",
                                                       "validity_status": "proven"}},
            "unexpected_trace": {"contract": ["undetermined"],
                                 "contract_event": {"raw_reason": "time_limit", "trace_id": "7"}},
            "unverified_group": {**STALLED, "group_boundary": False},
        }.items():
            with self.subTest(case=name):
                self.assertEqual(self.classify(**script), "unusable")


class StalledContractTests(M1Case):
    def test_a_refuted_or_unusable_contract_never_opens_an_inner_attempt(self):
        for name, script in (
            ("refuted", {"contract": ["cex"]}),
            ("unusable", {"contract": ["undetermined"]}),
        ):
            with self.subTest(case=name):
                runner, stages, state = self.started(**script)
                second = self.resume_with(runner, state, response())
                feedback = second["feedback"][-1]
                self.assertEqual(feedback["stall_classification"], "unusable")
                self.assertIsNone(feedback["helper_attempt"])
                self.assertIn("never refutes the original property",
                              feedback["original_target"])
                self.assertEqual(second["helper_rounds"], [])
                self.assertEqual(second["pending_task"], CONTRACT_CANDIDATES)
                self.assertNotIn("provider_sst", self.kinds(stages))

    def test_a_stalled_contract_opens_one_step_query_and_one_requirement(self):
        runner, stages, state = self.stalled()
        second = self.resume_with(runner, state, response())
        self.assertEqual(second["stage"], bc.AWAITING)
        self.assertEqual(second["pending_task"], HELPER_CANDIDATES)
        self.assertEqual(second["pending_max_candidates"], 2)
        self.assertEqual(second["reason"], "awaiting_helper_candidates")
        self.assertEqual(second["round"], 1)
        self.assertEqual(self.kinds(stages)[-3:], ["contract", "provider_sst", "group_cti"])
        attempt = second["helper_rounds"][-1]
        self.assertEqual(attempt["round"], 1)
        self.assertEqual(attempt["status"], "awaiting_helpers")
        self.assertEqual(attempt["stall"]["classification"], "stalled")
        self.assertEqual(attempt["cti"]["availability"], "exported")
        self.assertEqual(len(attempt["batches"]), 1)
        self.assertIn("provider_sst", self.phases(second))
        self.assertEqual(Path(second["request"]).name, "m1-helper-request-1-1.json")
        self.assertIsNone(second["contract"])

    def test_the_step_query_record_is_never_read_as_a_verdict(self):
        runner, stages, state = self.stalled()
        second = self.resume_with(runner, state, response())
        step = [entry for entry in second["phases"] if entry["phase"] == "provider_sst"][-1]
        self.assertNotIn("evidence", step)
        self.assertEqual(step["sst_reason"], "sst_cex")
        self.assertIn("never a verdict", step["sst_note"])
        self.assertIsNone(second["contract"])
        self.assertEqual(second["outcome"], "pending")

    def test_a_dirty_step_run_is_unusable_however_many_events_survive(self):
        """Result-level provenance is checked before any step record is read."""
        for name, dirty in {
            "incomplete": {"outcome": "watchdog_timeout"},
            "nonzero_exit": {"returncode": 2},
            "runner_error": {"error": "boom"},
            "artifact_errors": {"artifact_errors": ("boom",)},
            "retained_slot": {"retained_slot": "slot-1"},
            "sources_changed": {"sources_changed": True},
            "tool_error_event": {"events": [{"event": "tool_error", "message": "boom"}]},
        }.items():
            with self.subTest(case=name):
                runner, stages, state = self.stalled(sst_result=dirty)
                second = self.resume_with(runner, state, response())
                step = [entry for entry in second["phases"]
                        if entry["phase"] == "provider_sst"][-1]
                self.assertFalse(step["clean_run"])
                self.assertIsNone(step["sst_reason"])
                self.assertEqual(step["step_provenance"], m1.STEP_PROVENANCE_RULE)
                feedback = second["feedback"][-1]
                self.assertEqual(feedback["helper_attempt"]["status"], "step_query_unusable")
                self.assertEqual(feedback["helper_attempt"]["cti"]["provenance"],
                                 m1.STEP_PROVENANCE_RULE)
                self.assertEqual(feedback["helper_attempt"]["cti"]["availability"],
                                 "unavailable")
                self.assertEqual(second["pending_task"], CONTRACT_CANDIDATES)
                self.assertNotIn("group_cti", self.kinds(stages))
                self.assertNotIn("helper", self.kinds(stages))
                self.assertIsNone(second["contract"])

    def test_a_dirty_step_run_keeps_its_matching_event_but_reads_nothing(self):
        runner, stages, state = self.stalled(sst_result={"artifact_errors": ("boom",)})
        second = self.resume_with(runner, state, response())
        events = [entry for entry in second["phases"]
                  if entry["phase"] == "provider_sst"][-1]["events"]
        self.assertTrue(events)
        context = gray.group_context(
            stages.environment,
            gray.contract_target(bc.admit_response(contract_request(), response())[0]),
        )
        dirty = {"outcome": "completed", "artifact_errors": ("boom",), "events": [{
            "event": "property", "property": context.target, "query_kind": gray.SST_KIND,
            "status": "undetermined", "validity_status": "undetermined",
            "raw_reason": "sst_cex", "sst": "1", "target_bound": "0", "helper": "0",
        }]}
        self.assertFalse(m1.clean_native_run(dirty))
        self.assertIsNone(m1.sst_record(dirty, context))
        clean = dict(dirty, artifact_errors=(), returncode=0, sources_changed=False,
                     retained_slot=None)
        self.assertTrue(m1.clean_native_run(clean))
        self.assertIsNotNone(m1.sst_record(clean, context))

    def test_no_usable_step_trace_stays_unknown_and_returns_to_the_contract_loop(self):
        for name, script in {
            "no_step_record": {"sst": "no_step_record"},
            "ordinary_record_instead": {"sst": "ordinary_record"},
            "no_trace_identity": {"sst": "no_trace_identity"},
            "export_unavailable": {"cti_export": "unavailable"},
            "export_mismatched": {"cti_export": "mismatched"},
            "export_failed": {"cti_export": "raise"},
            "trace_too_large": {"cti_export": "too_large"},
            "trace_changed": {"cti_export": "changed"},
        }.items():
            with self.subTest(case=name):
                runner, stages, state = self.stalled(**script)
                second = self.resume_with(runner, state, response())
                self.assertEqual(second["pending_task"], CONTRACT_CANDIDATES)
                self.assertEqual(second["round"], 2)
                feedback = second["feedback"][-1]
                self.assertIn(feedback["helper_attempt"]["status"],
                              ("step_query_unusable", "cti_unavailable"))
                self.assertIn("stays unknown", feedback["helper_attempt"]["note"])
                self.assertEqual(feedback["status"], "not_proved")
                self.assertIsNone(second["contract"])
                self.assertNotIn("helper", self.kinds(stages))
                self.assertNotEqual(second["outcome"], "refuted")

    def test_one_helper_batch_is_opened_for_one_stalled_contract(self):
        runner, stages, state = self.stalled()
        second = self.resume_with(runner, state, response())
        attempt = second["helper_rounds"][-1]
        self.assertEqual(len(attempt["batches"]), 1)
        self.assertEqual(m1.MAX_HELPER_BATCHES, 1)
        # A second stall in the same round finds the documented cap reached.
        live = runner.read_state()
        candidate, _ = bc.admit_response(contract_request(), response())
        evidence, group, result, record = stages.contract(candidate)
        context = gray.group_context(stages.environment, gray.contract_target(candidate))
        after = runner.stalled_contract(
            live, candidate, context, evidence, group, result, record, "not_proved",
            {"round": live["round"], "status": "not_proved"},
        )
        capped = after["feedback"][-1]["helper_attempt"]
        self.assertEqual(capped["status"], "batch_cap_reached")
        self.assertIn("at most 1 helper batch", capped["note"])
        self.assertEqual(len(after["helper_rounds"]), 1)


class HelperRequirementTests(M1Case):
    def awaiting_helpers(self, **script):
        runner, stages, state = self.stalled(**script)
        return runner, stages, self.resume_with(runner, state, response())

    def test_the_requirement_carries_the_contract_rtl_cti_and_vocabulary(self):
        runner, stages, state = self.awaiting_helpers()
        payload = self.payload(state)
        self.assertEqual(payload["task"], HELPER_CANDIDATES)
        self.assertEqual(payload["max_candidates"], 2)
        context = payload["context"]
        self.assertEqual(set(context["sources"]), {gray.DESIGN, gray.WRAPPERS})
        self.assertEqual(context["target"]["contract_expression"],
                         bc.admit_response(contract_request(), response())[0].expression)
        self.assertIn("Do not restate it", context["target"]["obligation"])
        self.assertEqual(context["target"]["original_target"], gray.ORIGINAL_TARGET)
        self.assertIn("never refutes the original property",
                      context["target"]["original_target_status"])
        self.assertEqual(context["environment"]["elaborated_top"], gray.GROUP_TOP)
        self.assertEqual(context["environment"]["added_assumptions"], "none")
        self.assertEqual(context["trace"]["tag"], "SST")
        self.assertIn("finite step trace", context["trace"]["note"])
        self.assertIn("no evidence about reachability either way", context["trace"]["note"])
        self.assertIn("step depth is a minimum", context["trace"]["note"])
        self.assertIn("tagged SST", context["trace"]["distinction"])
        self.assertIn("nothing here establishes that this state is unreachable",
                      context["trace"]["distinction"])
        self.assertIn("not guaranteed", context["trace"]["trace_length_note"])
        self.assertEqual(context["trace"]["step_query"]["provenance"],
                         m1.STEP_PROVENANCE_RULE)
        self.assertIn("$enddefinitions", context["trace"]["vcd"])
        self.assertIn("narrower rules here win",
                      context["helper_interface"]["precedence"])
        self.assertEqual(context["helper_grammar"]["precedence"],
                         context["helper_interface"]["precedence"])
        self.assertEqual(
            [row["name"] for row in context["helper_interface"]["signals"]],
            list(gray.HELPER_VOCABULARY),
        )
        widths = {row["name"]: row["width"] for row in context["helper_interface"]["signals"]}
        self.assertEqual(widths["c.flip_mask"], 24)
        self.assertEqual(widths["c.lower_one_seen"], 1)
        self.assertEqual(context["response_rules"]["candidate_id_prefix"], "h_")

    def test_the_requirement_names_the_provider_namespace_not_the_trace_prefix(self):
        runner, stages, state = self.awaiting_helpers()
        naming = self.payload(state)["context"]["signal_naming"]
        self.assertEqual(naming["elaborated_top"], gray.GROUP_TOP)
        self.assertEqual(naming["trace_names"]["mapping_status"], "exact_prefix_verified")
        mapping = naming["trace_names"]["trace_to_expression_names"]
        self.assertEqual(mapping[f"{gray.GROUP_TOP}.c.flip_mask"], "c.flip_mask")
        self.assertEqual(mapping[f"{gray.GROUP_TOP}.b.count"], "b.count")
        self.assertEqual(naming["trace_names"]["remove_leading_prefix"], gray.GROUP_TOP + ".")
        rule = self.payload(state)["context"]["helper_interface"]["rule"]
        self.assertIn("relative to the elaborated", rule)

    def test_the_requirement_refuses_consumer_and_undriven_names_explicitly(self):
        runner, stages, state = self.awaiting_helpers()
        refused = {
            row["name"]: row["reason"]
            for row in self.payload(state)["context"]["helper_interface"]["refused"]
        }
        for name in ("clk", "c.bit_index", "shadow_count", "bad", gray.ORIGINAL_TARGET):
            self.assertIn(name, refused)
        self.assertIn("undriven", refused["c.bit_index"])
        self.assertIn("No alias",
                      self.payload(state)["context"]["helper_interface"]["no_alias"])

    def test_the_requirement_never_declares_the_contract_dialect(self):
        runner, stages, state = self.awaiting_helpers()
        payload = self.payload(state)
        self.assertNotIn("contract_dialect", payload["context"])
        self.assertNotIn("contract_interface", payload["context"])
        self.assertNotIn(bc.VECTOR_DIALECT, json.dumps(payload))
        self.assertEqual(
            m1.audit_helper_request_payload(Path(state["request"]).read_bytes())["task"],
            HELPER_CANDIDATES,
        )

    def test_the_requirement_contains_no_candidate_invariant(self):
        runner, stages, state = self.awaiting_helpers()
        payload = Path(state["request"]).read_bytes().decode("utf-8")
        for leak in (
            "c.flip_mask !=", "c.flip_mask ==", "b.count ==", gray.GRAY_RELATION,
            gray.BAD_EXCLUSION, "h_gray_mask_nonzero", "h_binary_count_alias",
            "h_mask_always_one",
        ):
            with self.subTest(leak=leak):
                self.assertNotIn(leak, payload)

    def test_a_relabelled_helper_requirement_payload_is_refused(self):
        runner, stages, state = self.awaiting_helpers()
        raw = json.loads(Path(state["request"]).read_bytes().decode("utf-8"))
        for name, mutate in {
            "contract_task": lambda record: record.update(task=CONTRACT_CANDIDATES),
            "wrong_budget": lambda record: record.update(max_candidates=1),
            "wrong_schema": lambda record: record.update(schema_version=2),
            "no_interface": lambda record: record["context"].pop("helper_interface"),
            "inherited_dialect": lambda record: record["context"].update(
                contract_dialect=bc.VECTOR_DIALECT),
            "no_context": lambda record: record.update(context=None),
        }.items():
            with self.subTest(case=name):
                record = json.loads(json.dumps(raw))
                mutate(record)
                with self.assertRaises(bc.FlowError):
                    m1.audit_helper_request_payload(json_bytes(record))
        with self.assertRaises(bc.FlowError):
            m1.audit_helper_request_payload(b"not json")


class HelperAdmissionTests(unittest.TestCase):
    def admit(self, payload, request=None):
        return m1.admit_helper_response(request or helper_requirement(), payload)

    def test_two_provider_internal_invariants_are_admitted(self):
        candidates, metadata = self.admit(helper_response())
        self.assertEqual([item.candidate_id for item in candidates],
                         ["h_gray_mask_nonzero", "h_binary_count_alias"])
        self.assertEqual(candidates[0].signals, ("c.flip_mask",))
        self.assertEqual(candidates[1].signals, ("b.count", "binary_count"))
        for candidate in candidates:
            self.assertEqual(candidate.origin, gray.HELPER_RESPONSE_ORIGIN)
            self.assertEqual(candidate.discovery, gray.HELPER_RESPONSE_DISCOVERY)
            self.assertEqual(gray.readmit_helper(candidate), candidate)
        self.assertEqual(metadata, {})

    def test_an_empty_helper_batch_is_a_valid_answer(self):
        candidates, metadata = self.admit(helper_response(helpers=()))
        self.assertEqual(candidates, ())
        self.assertEqual(metadata, {})

    def test_a_contract_response_cannot_answer_a_helper_requirement(self):
        with self.assertRaises(bc.FlowError):
            self.admit(response(), request=contract_request())
        with self.assertRaises(bc.FlowError):
            m1.admit_helper_response(
                helper_requirement(task=CONTRACT_CANDIDATES), helper_response(),
            )
        with self.assertRaises(bc.FlowError):
            bc.admit_response(contract_request(), helper_response(helpers=ONE_HELPER))

    def test_refused_helper_shapes_and_signals(self):
        cases = {
            "three_candidates": helper_response(helpers=TRUE_HELPERS + (
                ("h_third", "step == 1'b1", ["step"]),
            )),
            "duplicate_id": helper_response(helpers=(
                TRUE_HELPERS[0], ("h_gray_mask_nonzero", "b.count == binary_count",
                                  ["b.count", "binary_count"]),
            )),
            "duplicate_expression": helper_response(helpers=(
                TRUE_HELPERS[0], ("h_other", "c.flip_mask != 24'h000000", ["c.flip_mask"]),
            )),
            "contract_prefix": helper_response(helpers=(
                ("c_mask", "c.flip_mask != 24'h000000", ["c.flip_mask"]),
            )),
            "host_name": helper_response(helpers=(
                ("h_host", "dut.binary_count == binary_count",
                 ["binary_count", "dut.binary_count"]),
            )),
            "consumer_state": helper_response(helpers=(
                ("h_shadow", "shadow_count == binary_count",
                 ["binary_count", "shadow_count"]),
            )),
            "consumer_failure": helper_response(helpers=(("h_bad", "!bad", ["bad"]),)),
            "undriven_signal": helper_response(helpers=(
                ("h_undriven", "c.bit_index == 24'h000000", ["c.bit_index"]),
            )),
            "clock": helper_response(helpers=(("h_clk", "clk == 1'b1", ["clk"]),)),
            "bit_select": helper_response(helpers=(
                ("h_bit", "c.flip_mask[0] == 1'b1", ["c.flip_mask[0]"]),
            )),
            "property_identifier": helper_response(helpers=(
                ("h_property", f"{gray.ORIGINAL_TARGET} == 1'b1", [gray.ORIGINAL_TARGET]),
            )),
            "mismatched_signals": helper_response(helpers=(
                ("h_mask", "c.flip_mask != 24'h000000", ["c.count"]),
            )),
            "empty_rationale": json_bytes({"candidates": [{
                "id": "h_mask", "expression": "c.flip_mask != 24'h000000", "rationale": " ",
                "signals": ["c.flip_mask"]}]}),
            "extra_field": json_bytes({"candidates": [{
                "id": "h_mask", "expression": "c.flip_mask != 24'h000000", "rationale": "r",
                "signals": ["c.flip_mask"], "confidence": 1}]}),
            "sequence": helper_response(helpers=(
                ("h_seq", "c.flip_mask |-> step", ["c.flip_mask", "step"]),
            )),
            "assignment": helper_response(helpers=(
                ("h_assign", "c.flip_mask = 24'h000001", ["c.flip_mask"]),
            )),
            "undeclared_literal_width": helper_response(helpers=(
                ("h_width", "c.flip_mask == 23'h7fffff", ["c.flip_mask"]),
            )),
            "unknown_envelope": helper_response(extra={"notes": "hello"}),
            "empty_expression": helper_response(helpers=(("h_empty", "   ", ["step"]),)),
        }
        for name, payload in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(bc.FlowError):
                    self.admit(payload)
        # JSON-level refusals surface as plain ValueError from the shared reader.
        with self.assertRaises(ValueError):
            self.admit(b'{"candidates": [], "candidates": []}')
        with self.assertRaises(ValueError):
            self.admit(b"nonsense")

    def test_response_metadata_is_recorded_but_never_attested(self):
        _, metadata = self.admit(helper_response(extra={
            "model_id": "some-model", "backend_id": "some-backend",
            "usage": {"input_tokens": 3},
        }))
        self.assertEqual(metadata["model_id"], "some-model")
        self.assertEqual(metadata["reported_backend_id"], "some-backend")
        self.assertEqual(dict(metadata["usage"]), {"input_tokens": 3})


class HelperProofTests(M1Case):
    def awaiting_helpers(self, **script):
        runner, stages, state = self.stalled(**script)
        return runner, stages, self.resume_with(runner, state, response())

    def test_each_helper_is_proved_independently_before_the_one_retry(self):
        runner, stages, state = self.awaiting_helpers()
        final = self.resume_with(runner, state, helper_response())
        self.assertEqual([call for call in self.kinds(stages) if call in
                          ("helper", "contract_with_support")],
                         ["helper", "helper", "contract_with_support"])
        helpers = final["helper_rounds"][-1]["batches"][-1]["helpers"]
        self.assertEqual([helper["status"] for helper in helpers], ["proved", "proved"])
        for helper in helpers:
            self.assertEqual(helper["assumed_during_own_proof"], [])
            self.assertIn("empty assumption roster", helper["reason"])
        retry = [call for call in stages.calls if call[0] == "contract_with_support"][-1]
        self.assertEqual(retry[2], ("DEPENDENCY_0", "DEPENDENCY_1"))

    def test_a_contract_closed_with_helpers_transfers_only_the_contract(self):
        runner, stages, state = self.awaiting_helpers()
        final = self.resume_with(runner, state, helper_response())
        self.assertEqual((final["outcome"], final["reason"]),
                         ("proved", "native_cut_with_generated_contract"))
        self.assertEqual(final["helper_interaction"], "contract_proved_with_certified_helpers")
        self.assertEqual(len(final["certified_helpers"]), 2)
        transfer = json.loads(Path(final["contract"]["transfer_path"]).read_bytes())
        self.assertEqual(len(transfer["contract"]["support"]), 2)
        self.assertEqual(
            [link["candidate"]["candidate_id"] for link in transfer["contract"]["support"]],
            ["h_gray_mask_nonzero", "h_binary_count_alias"],
        )
        self.assertEqual(transfer["contract"]["group"]["assume_tails"],
                         ["DEPENDENCY_0", "DEPENDENCY_1"])
        # The host import is the contract alone: no helper is renamed into it.
        self.assertEqual(final["contract"]["imported_support"], "DEPENDENCY_0")
        self.assertNotIn("flip_mask", final["contract"]["host_predicate"])
        self.assertEqual(transfer["host_predicate"], final["contract"]["host_predicate"])
        attempt = final["helper_rounds"][-1]
        self.assertEqual(attempt["status"], "contract_proved_with_helpers")
        self.assertIn("closed by construction", attempt["retry"]["closed_chain"])

    def test_a_refuted_helper_is_discarded_and_refutes_nothing(self):
        runner, stages, state = self.awaiting_helpers(helpers=["cex"])
        second = self.resume_with(runner, state, helper_response(helpers=ONE_HELPER))
        helper = second["helper_rounds"][-1]["batches"][-1]["helpers"][0]
        self.assertEqual(helper["status"], "refuted")
        self.assertIn("nothing about the original property", helper["reason"])
        self.assertEqual(helper["counterexample"]["availability"], "exported")
        self.assertIn("refutes neither", helper["counterexample"]["verdict_note"])
        self.assertEqual(second["certified_helpers"], [])
        self.assertNotIn("contract_with_support", self.kinds(stages))
        self.assertEqual(second["pending_task"], CONTRACT_CANDIDATES)
        self.assertEqual(second["round"], 2)
        self.assertIsNone(second["contract"])
        self.assertNotEqual(second["outcome"], "refuted")
        feedback = second["feedback"][-1]
        self.assertEqual(feedback["helper_attempt"]["status"], "no_certified_helper")
        self.assertIn("never refutes the original property", feedback["original_target"])

    def test_an_unproved_helper_is_never_assumed(self):
        for name, script in {
            "pending": {"helpers": ["undetermined"]},
            "bounded": {"helpers": ["proven"], "helper_event": {"target_bound": "4"}},
            "sst": {"helpers": ["proven"], "helper_event": {"sst": "1"}},
            "helper_mode": {"helpers": ["proven"], "helper_event": {"helper": "1"}},
            "unverified_group": {"helpers": ["proven"], "helper_boundary": False},
        }.items():
            with self.subTest(case=name):
                runner, stages, state = self.awaiting_helpers(**script)
                second = self.resume_with(runner, state, helper_response(helpers=ONE_HELPER))
                helper = second["helper_rounds"][-1]["batches"][-1]["helpers"][0]
                self.assertEqual(helper["status"], "not_proved")
                self.assertIn("never assumed", helper["reason"])
                self.assertEqual(second["certified_helpers"], [])
                self.assertNotIn("contract_with_support", self.kinds(stages))
                self.assertIsNone(second["contract"])

    def test_a_rejected_or_empty_helper_batch_returns_to_the_contract_loop(self):
        for name, payload in (
            ("rejected", helper_response(helpers=(("h_bad", "!bad", ["bad"]),))),
            ("empty", helper_response(helpers=())),
        ):
            with self.subTest(case=name):
                runner, stages, state = self.awaiting_helpers()
                second = self.resume_with(runner, state, payload)
                batch = second["helper_rounds"][-1]["batches"][-1]
                self.assertIn(batch["status"], ("helper_batch_rejected", "empty_helper_batch"))
                self.assertEqual(second["pending_task"], CONTRACT_CANDIDATES)
                self.assertEqual(second["round"], 2)
                self.assertNotIn("helper", self.kinds(stages))
                generation = Path(second["attempts"][-1]["generation"], "generation.json")
                self.assertEqual(json.loads(generation.read_text())["task"], HELPER_CANDIDATES)

    def test_a_contract_refuted_under_certified_helpers_is_refuted_not_unknown(self):
        """The latest conditional result replaces the earlier timeout feedback."""
        runner, stages, state = self.awaiting_helpers(retry=["cex"])
        second = self.resume_with(runner, state, helper_response(helpers=ONE_HELPER))
        attempt = second["helper_rounds"][-1]
        self.assertEqual(attempt["status"], "contract_refuted_with_helpers")
        self.assertEqual(attempt["retry"]["contract_status"], "refuted")
        feedback = second["feedback"][-1]
        self.assertEqual(feedback["status"], "refuted")
        self.assertIn("even with the certified helpers assumed", feedback["reason"])
        self.assertEqual(feedback["native_status"], "cex")
        self.assertEqual(feedback["native_run"], attempt["retry"]["native_run"])
        # Its own bound counterexample, from its own conditional run.
        self.assertEqual(feedback["counterexample"]["availability"], "exported")
        self.assertEqual(feedback["counterexample"]["trace_identity"]["trace_id"], "7")
        self.assertEqual(
            Path(feedback["counterexample"]["waveform_path"]).name,
            "provider-cex-with-helpers-round-1.vcd",
        )
        # The earlier standalone timeout is preserved, not replayed as the result.
        self.assertEqual(feedback["standalone_result"]["status"], "not_proved")
        self.assertEqual(feedback["standalone_result"]["native_reason"], "time_limit")
        self.assertEqual(feedback["stall_classification"], "stalled")
        self.assertEqual(feedback["helper_attempt"]["assumed_support"],
                         [["DEPENDENCY_0", TRUE_HELPERS[0][1]]])
        # A refuted contract is still no statement about the original property.
        self.assertIn("never refutes the original property", feedback["original_target"])
        self.assertIsNone(second["contract"])
        self.assertNotEqual(second["outcome"], "refuted")
        self.assertEqual(second["pending_task"], CONTRACT_CANDIDATES)
        self.assertEqual(second["requests"][-1]["reason"], "contract_refuted")
        payload = json.loads(Path(second["request"]).read_bytes().decode("utf-8"))
        latest = payload["context"]["prior_attempts"][-1]
        self.assertEqual(latest["status"], "refuted")
        self.assertIn("even with the certified helpers assumed", latest["reason"])

    def test_a_conditional_refutation_without_a_bound_trace_stays_recorded(self):
        """An unavailable export keeps the refutation; an ambiguous trace is unknown."""
        runner, stages, state = self.awaiting_helpers(
            retry=["cex"], retry_cex_export="unavailable",
        )
        second = self.resume_with(runner, state, helper_response(helpers=ONE_HELPER))
        feedback = second["feedback"][-1]
        self.assertEqual(feedback["status"], "refuted")
        self.assertEqual(feedback["counterexample"]["availability"], "unavailable")
        self.assertIn("reconstructed or invented", feedback["counterexample"]["trace_note"])
        self.assertIsNone(second["contract"])

        runner, stages, state = self.awaiting_helpers(
            retry=["cex"], retry_event={"trace_id": "4 5"},
        )
        second = self.resume_with(runner, state, helper_response(helpers=ONE_HELPER))
        attempt = second["helper_rounds"][-1]
        self.assertEqual(attempt["retry"]["contract_status"], "refuted_trace_ambiguous")
        self.assertEqual(attempt["status"], "contract_not_proved_with_helpers")
        feedback = second["feedback"][-1]
        self.assertEqual(feedback["status"], "not_proved")
        self.assertEqual(feedback["counterexample"]["availability"],
                         "ambiguous_no_identifiable_trace")
        self.assertIsNone(second["contract"])

    def test_a_contract_still_unproved_with_helpers_stays_unknown(self):
        for name, script in (
            ("pending", {"retry": ["undetermined"]}),
            ("unverified_roster", {"retry_assume": ["DEPENDENCY_0"]}),
        ):
            with self.subTest(case=name):
                runner, stages, state = self.awaiting_helpers(**script)
                second = self.resume_with(runner, state, helper_response())
                attempt = second["helper_rounds"][-1]
                self.assertEqual(attempt["status"], "contract_not_proved_with_helpers")
                self.assertEqual(attempt["retry"]["note"], m1.CONDITIONAL_C_NOTE)
                self.assertEqual(attempt["retry"]["verdict_note"], m1.RETRY_NOT_A_VERDICT)
                # Unknown, not refuted: no verdict and no counterexample.
                feedback = second["feedback"][-1]
                self.assertEqual(feedback["status"], "not_proved")
                self.assertEqual(feedback["reason"], m1.RETRY_UNKNOWN_REASON)
                self.assertIsNone(feedback["counterexample"])
                self.assertIsNone(second["contract"])
                self.assertEqual(second["round"], 2)
                self.assertEqual(second["pending_task"], CONTRACT_CANDIDATES)
                self.assertNotEqual(second["outcome"], "proved")
                self.assertNotEqual(second["outcome"], "refuted")

    def test_the_budget_caps_the_whole_job_at_two_contract_rounds(self):
        runner, stages, state = self.stalled(
            contract=["undetermined", "undetermined"], helpers=["cex"],
        )
        second = self.resume_with(runner, state, response())
        third = self.resume_with(runner, state=second, payload=helper_response(helpers=ONE_HELPER))
        self.assertEqual(third["round"], 2)
        fourth = self.resume_with(runner, third, response())
        self.assertEqual(fourth["pending_task"], HELPER_CANDIDATES)
        self.assertEqual(len(fourth["helper_rounds"]), 2)
        final = self.resume_with(runner, fourth, helper_response(helpers=ONE_HELPER))
        self.assertEqual(final["stage"], bc.FINISHED)
        self.assertEqual((final["outcome"], final["reason"]),
                         ("pending", "contract_not_proved"))
        self.assertEqual(len([request for request in final["requests"]
                              if request["task"] == HELPER_CANDIDATES]), 2)
        self.assertEqual(len([request for request in final["requests"]
                              if request["task"] == CONTRACT_CANDIDATES]), 2)

    def test_the_original_connected_replay_still_decides_the_original_target(self):
        """A covered replay refutes P; a helper attempt never does."""
        runner, stages, state = self.started(replay=["covered"])
        self.assertEqual((state["outcome"], state["reason"]),
                         ("refuted", "exact_connected_replay"))
        self.assertEqual(state["helper_rounds"], [])
        runner, stages, state = self.stalled(conditional=["cex"], retry=["proven"],
                                             replay=["unreachable", "covered"])
        second = self.resume_with(runner, state, response())
        final = self.resume_with(runner, second, helper_response())
        self.assertEqual((final["outcome"], final["reason"]),
                         ("refuted", "exact_connected_replay"))


class HelperResumeTests(M1Case):
    def awaiting_helpers(self, **script):
        runner, stages, state = self.stalled(**script)
        return runner, stages, self.resume_with(runner, state, response())

    def test_a_helper_response_must_bind_to_the_exact_pending_request(self):
        runner, stages, state = self.awaiting_helpers()
        path = runner.job / "helpers.json"
        path.write_bytes(helper_response())
        with self.assertRaises(bc.FlowError):
            runner.resume(path, "0" * 64, "offline-fixture")
        with self.assertRaises(bc.FlowError):
            runner.resume(path, state["request_sha256"][::-1], "offline-fixture")

    def test_a_tampered_helper_request_or_context_refuses_the_resume(self):
        runner, stages, state = self.awaiting_helpers()
        Path(state["request"]).write_bytes(b'{"tampered": true}\n')
        path = runner.job / "helpers.json"
        path.write_bytes(helper_response())
        with self.assertRaises(bc.FlowError):
            runner.resume(path, state["request_sha256"], "offline-fixture")
        runner, stages, state = self.awaiting_helpers()
        stages.script["verify_error"] = "The shared Gray proof context changed"
        with self.assertRaises(ValueError):
            self.resume_with(runner, state, helper_response())

    def test_a_concurrent_helper_resume_is_refused_while_the_job_is_held(self):
        runner, stages, state = self.awaiting_helpers()
        path = runner.job / "helpers.json"
        path.write_bytes(helper_response())
        with (runner.job / ".bc-lock").open("a") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(bc.FlowError):
                runner.resume(path, state["request_sha256"], "offline-fixture")
        self.assertEqual(runner.read_state()["stage"], bc.AWAITING)

    def test_a_closed_helper_batch_cannot_be_resumed_again(self):
        runner, stages, state = self.awaiting_helpers(helpers=["cex"])
        second = self.resume_with(runner, state, helper_response(helpers=ONE_HELPER))
        self.assertEqual(second["pending_task"], CONTRACT_CANDIDATES)
        self.assertEqual(second["helper_rounds"][-1]["batches"][-1]["status"],
                         "no_certified_helper")
        proved = self.kinds(stages).count("helper")
        path = runner.job / "helpers-again.json"
        path.write_bytes(helper_response(helpers=ONE_HELPER))
        # The pending requirement is a contract requirement again, so the saved
        # helper batch is refused by the contract admission, not replayed.
        third = runner.resume(path, second["request_sha256"], "offline-fixture")
        self.assertEqual(third["feedback"][-1]["status"], "rejected_before_any_proof")
        self.assertEqual(self.kinds(stages).count("helper"), proved)
        # The closed batch is also refused directly, with the job no longer
        # awaiting helper candidates.
        with self.assertRaises(bc.FlowError):
            runner.resume_helpers(path, third.get("request_sha256", "0" * 64), "offline-fixture")

    def test_a_finished_job_refuses_a_helper_resume(self):
        runner, stages, state = self.started(cut="proven")
        path = runner.job / "helpers.json"
        path.write_bytes(helper_response())
        with self.assertRaises(bc.FlowError):
            runner.resume_helpers(path, state.get("request_sha256", "0" * 64), "offline-fixture")

    def test_each_helper_batch_keeps_its_own_request_response_and_evidence(self):
        runner, stages, state = self.awaiting_helpers()
        final = self.resume_with(runner, state, helper_response())
        attempt = final["attempts"][-1]
        self.assertEqual(Path(attempt["response_path"]).name,
                         "m1-helper-round-1-batch-1-response.json")
        self.assertEqual(digest(Path(attempt["response_path"]).read_bytes()),
                         attempt["response_sha256"])
        self.assertEqual(len(attempt["candidates"]), 2)
        self.assertIsNone(attempt["attested_model_calls"])
        self.assertIn("not evidence of a model call", attempt["origin_note"])
        record = json.loads(Path(attempt["generation"], "generation.json").read_text())
        self.assertEqual(record["task"], HELPER_CANDIDATES)
        self.assertEqual(len(record["candidates"]), 2)
        self.assertIsNone(runner.report(final)["actual_model_calls"])


class CertificateTests(M1Case):
    """The closed dependency chain, checked from durable records."""

    def certified(self, **script):
        runner, stages, state = self.stalled(**script)
        second = self.resume_with(runner, state, response())
        final = self.resume_with(runner, second, helper_response(helpers=ONE_HELPER))
        return runner, stages, final

    def rebuild(self, records, stages, expression="step"):
        return m1.certified_links(
            records, stages.environment, exclude_expression=expression,
            recheck=stages.recheck_native_run,
        )

    def dependency(self, name, context):
        """One durable dependency declaration, as the shared fact model writes it."""
        return {"fact": {"name": name, "context": dict(context)}, "bridge": None}

    def test_one_certificate_rebuilds_into_one_typed_link(self):
        runner, stages, final = self.certified()
        links = self.rebuild(final["certified_helpers"], stages)
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].candidate.candidate_id, "h_gray_mask_nonzero")
        self.assertIsNone(links[0].template)
        self.assertEqual(links[0].context.target,
                         gray.helper_target(TRUE_HELPERS[0][1]))
        self.assertEqual(links[0].evidence.dependencies, ())
        self.assertEqual(gray.helper_assumptions(links), (("DEPENDENCY_0", TRUE_HELPERS[0][1]),))
        record = final["certified_helpers"][0]
        self.assertIn("re-checked at every use", record["certificate_rule"])
        self.assertIn("not a defence against an adversary", record["certificate_rule"])
        # The recorded run identity is one run: its directory carries its id.
        self.assertEqual(Path(record["native"]["run_dir"]).name,
                         record["native"]["run_id"])
        self.assertEqual(record["run"], record["native"]["run_dir"])
        self.assertEqual(record["native"]["query_kind"], gray.HELPER_KIND)
        self.assertEqual(record["native"]["target"], record["target"])
        self.assertIn(("recheck_native_run", record["native"]["run_id"]), stages.calls)

    def test_a_declared_dependency_makes_a_certificate_unusable(self):
        """Self, contract, peer-helper and foreign dependencies all fail closed."""
        runner, stages, final = self.certified()
        record = final["certified_helpers"][0]
        context = record["context"]
        contract_target = final["helper_rounds"][-1]["contract_target"]
        for name, declared in {
            "self": self.dependency(record["target"], context),
            "contract": self.dependency(contract_target, context),
            "other_helper": self.dependency(
                gray.helper_target(TRUE_HELPERS[1][1]), context),
            "foreign": self.dependency("SOME_OTHER_FACT", context),
        }.items():
            with self.subTest(case=name):
                row = json.loads(json.dumps(record))
                row["evidence"]["dependencies"] = [declared]
                with self.assertRaises(bc.FlowError) as caught:
                    self.rebuild([row], stages)
                self.assertIn("dependencies", str(caught.exception))
                # The native verdict of that same result still looks proved, so
                # the refusal cannot come from the verdict alone.
                rebuilt = dict(row["evidence"])
                rebuilt.pop("dependencies")
                self.assertTrue(gray.proved(
                    bc.rehydrate_evidence(rebuilt),
                    gray.group_context(stages.environment, row["target"]),
                    gray.HELPER_KIND,
                ))

    def test_missing_forged_circular_or_changed_certificates_are_refused(self):
        runner, stages, final = self.certified()
        record = final["certified_helpers"][0]
        mutations = {
            "no_candidate": lambda row: row.update(candidate={}),
            "changed_expression": lambda row: row["candidate"].update(
                expression="c.count == binary_count"),
            "changed_signals": lambda row: row["candidate"].update(signals=["c.count"]),
            "forged_origin": lambda row: row["candidate"].update(origin="reviewed-template"),
            "wrong_target": lambda row: row.update(target="GRAY_HELPER_0"),
            "foreign_context": lambda row: row["context"].update(
                model=gray.host_model(), scope=gray.CUT_SCOPE),
            "changed_environment": lambda row: row["context"].update(
                environment=gray.environment("1" * 64)),
            "pending_evidence": lambda row: row["evidence"].update(
                status="undetermined", validity="undetermined", raw_reason="time_limit"),
            "dirty_evidence": lambda row: row["evidence"].update(artifact_errors=["boom"]),
            "wrong_kind": lambda row: row["evidence"].update(
                query_kind=gray.CONTRACT_KIND),
            "no_events": lambda row: row.update(events=[]),
            "assumed_peer": lambda row: row.update(events=group_events(
                row["target"], assume_tails="DEPENDENCY_0")),
            "no_run": lambda row: row.update(run=""),
            "no_native_identity": lambda row: row.pop("native"),
            "partial_native_identity": lambda row: row["native"].pop("attestation_sha256"),
            "run_is_not_its_own_result": lambda row: row["native"].update(
                run_dir="/runs/other-run"),
            "run_id_is_not_its_own_result": lambda row: row["native"].update(
                run_id="other-run"),
            "run_differs_from_native_run": lambda row: row.update(run="/runs/other-run"),
            "foreign_native_query": lambda row: row["native"].update(
                query_kind=gray.CONTRACT_KIND),
            "foreign_native_target": lambda row: row["native"].update(target="GRAY_HELPER_0"),
            "missing_attestation": lambda row: row["native"].update(
                attestation_path="/runs/other-run/none.json",
                attestation_sha256="0" * 64),
            "changed_script": lambda row: row["native"].update(script_sha256="0" * 64),
        }
        for name, mutate in mutations.items():
            with self.subTest(case=name):
                row = json.loads(json.dumps(record))
                mutate(row)
                with self.assertRaises((bc.FlowError, ValueError)):
                    self.rebuild([row], stages)

    def test_a_certificate_whose_retained_run_is_gone_fails_closed(self):
        runner, stages, final = self.certified()
        record = json.loads(json.dumps(final["certified_helpers"][0]))
        stages.retained.clear()
        with self.assertRaises(bc.FlowError) as caught:
            self.rebuild([record], stages)
        self.assertIn("no longer re-checks", str(caught.exception))

    def test_a_helper_without_a_pinnable_native_identity_is_not_certified(self):
        runner, stages, final = self.certified(drop_identity=True)
        # The native query answered proven, but its record pins no run, so the
        # helper is recorded as unusable instead of certified.
        self.assertEqual(final["certified_helpers"], [])
        helper = final["helper_rounds"][-1]["batches"][-1]["helpers"][0]
        self.assertEqual(helper["status"], "not_proved")
        self.assertIn("missing its", helper["certificate_error"])
        self.assertEqual(final["helper_rounds"][-1]["batches"][-1]["status"],
                         "no_certified_helper")
        self.assertIsNone(final["contract"])
        self.assertNotIn("contract_with_support", self.kinds(stages))

    def test_a_certificate_whose_attestation_was_never_retained_fails_closed(self):
        runner, stages, final = self.certified(drop_attestation=True)
        self.assertEqual(len(final["certified_helpers"]), 1)
        self.assertEqual(final["helper_rounds"][-1]["batches"][-1]["status"],
                         "helper_certificate_refused")
        self.assertIn("no longer re-checks",
                      final["helper_rounds"][-1]["batches"][-1]["reason"])
        self.assertIsNone(final["contract"])
        self.assertNotIn("contract_with_support", self.kinds(stages))

    def test_a_duplicated_certificate_or_the_contract_itself_is_refused(self):
        runner, stages, final = self.certified()
        record = final["certified_helpers"][0]
        with self.assertRaises(bc.FlowError):
            self.rebuild([record, json.loads(json.dumps(record))], stages)
        with self.assertRaises(bc.FlowError):
            self.rebuild([record], stages, expression=record["candidate"]["expression"])

    def test_a_proved_contract_must_assume_exactly_the_certified_set(self):
        runner, stages, final = self.certified()
        candidate = m1.recorded_contract(final["helper_rounds"][-1]["candidate"])
        target = gray.contract_target(candidate)
        two = gray.parse_group_boundary(
            group_events(target, assume_tails="DEPENDENCY_0 DEPENDENCY_1"), target,
            ("DEPENDENCY_0", "DEPENDENCY_1"),
        )
        with self.assertRaises(bc.FlowError):
            runner.contract_support(final, candidate, two)
        one = gray.parse_group_boundary(
            group_events(target, assume_tails="DEPENDENCY_0"), target, ("DEPENDENCY_0",),
        )
        self.assertEqual(len(runner.contract_support(final, candidate, one)), 1)
        plain = gray.parse_group_boundary(group_events(target), target)
        self.assertEqual(runner.contract_support(final, candidate, plain), ())
        for name, drift in {
            "no_recorded_roster": {"support_in_use": {}},
            "foreign_target": {"support_in_use": dict(
                final["support_in_use"], targets=["GRAY_HELPER_other"])},
            "other_contract": {"support_in_use": dict(
                final["support_in_use"], contract_target="GRAY_CONTRACT_other")},
            "other_predicate": {"support_in_use": dict(
                final["support_in_use"], pairs=[["DEPENDENCY_0", "step"]])},
        }.items():
            with self.subTest(case=name):
                with self.assertRaises(bc.FlowError):
                    runner.contract_support(dict(final, **drift), candidate, one)

    def test_a_swapped_certificate_cannot_keep_the_recorded_assumption_name(self):
        """The assumed predicate is bound, not just the DEPENDENCY_0 name.

        Both helpers here are genuinely certified, so every certificate still
        re-checks; what fails is that the rebuilt set is not the set the
        conditional query recorded under that same roster name.
        """
        runner, stages, state = self.stalled()
        second = self.resume_with(runner, state, response())
        final = self.resume_with(runner, second, helper_response())
        self.assertEqual(len(final["certified_helpers"]), 2)
        candidate = m1.recorded_contract(final["helper_rounds"][-1]["candidate"])
        target = gray.contract_target(candidate)
        one = gray.parse_group_boundary(
            group_events(target, assume_tails="DEPENDENCY_0"), target, ("DEPENDENCY_0",),
        )
        second_helper = final["certified_helpers"][1]
        swapped = dict(
            final, certified_helpers=[second_helper],
            support_in_use={
                "contract_target": target,
                "pairs": [["DEPENDENCY_0", TRUE_HELPERS[0][1]]],
                "targets": [final["certified_helpers"][0]["target"]],
            },
        )
        # The one rebuilt link is a real certificate of this job.
        self.assertEqual(len(self.rebuild(swapped["certified_helpers"], stages)), 1)
        with self.assertRaises(bc.FlowError) as caught:
            runner.contract_support(swapped, candidate, one)
        self.assertIn("changed after the conditional query", str(caught.exception))

    def test_a_stale_proof_summary_is_refused_although_the_run_identity_matches(self):
        """A success-shaped record cannot be reused beside a run that produced it not.

        The run identity, the run directory and the retained attestation are all
        untouched in every case here: only the separately persisted proof
        summary, native result or boundary inventory differs from what that run
        captured.
        """
        # A retained run whose helper was left pending: nothing was certified.
        runner, stages, pending_state = self.certified(helpers=["undetermined"])
        self.assertEqual(pending_state["certified_helpers"], [])
        self.assertEqual(len(stages.retained), 1)
        retained = next(iter(stages.retained.values()))
        self.assertEqual(retained["proof_summary"]["evidence"]["status"], "undetermined")
        expression = TRUE_HELPERS[0][1]
        target = gray.helper_target(expression)
        context = gray.group_context(stages.environment, target)
        candidate = gray.admit_helper(
            expression, candidate_id=TRUE_HELPERS[0][0], rationale="r",
            signals=list(TRUE_HELPERS[0][2]),
        )
        forged = {
            "round": 1, "batch": 1, "candidate": asdict(candidate), "target": target,
            "context": asdict(context), "run": retained["run_dir"],
            "native": {key: retained[key] for key in m1.NATIVE_IDENTITY_KEYS},
            "evidence": asdict(proof_evidence(
                context, gray.HELPER_KIND, run=retained["run_id"],
            )),
            "events": group_events(target),
        }
        # The success-shaped record passes the ordinary verdict gate on its own.
        self.assertTrue(gray.proved(
            bc.rehydrate_evidence(forged["evidence"]), context, gray.HELPER_KIND,
        ))
        with self.assertRaises(bc.FlowError) as caught:
            self.rebuild([forged], stages)
        self.assertIn("not the one the retained native run captured", str(caught.exception))

        # The same check on a genuinely proved run: a result or an inventory
        # that this run did not produce is refused even though it still proves.
        runner, stages, final = self.certified()
        record = final["certified_helpers"][0]
        mutations = {
            "other_proved_result": lambda row: row["evidence"].update(
                raw_reason="determined"),
            "other_boundary_inventory": lambda row: row["events"][0].update(
                parameters="W=24"),
        }
        for name, mutate in mutations.items():
            with self.subTest(case=name):
                row = json.loads(json.dumps(record))
                mutate(row)
                self.assertTrue(gray.proved(
                    bc.rehydrate_evidence(row["evidence"]),
                    gray.group_context(stages.environment, row["target"]),
                    gray.HELPER_KIND,
                ))
                with self.assertRaises(bc.FlowError) as caught:
                    self.rebuild([row], stages)
                self.assertIn("not the one the retained native run captured",
                              str(caught.exception))

    def test_retained_bytes_without_a_proof_summary_fail_closed(self):
        runner, stages, final = self.certified(drop_proof_summary=True)
        self.assertEqual(len(final["certified_helpers"]), 1)
        batch = final["helper_rounds"][-1]["batches"][-1]
        self.assertEqual(batch["status"], "helper_certificate_refused")
        self.assertIn("no proof summary", batch["reason"])
        self.assertIsNone(final["contract"])
        self.assertNotIn("contract_with_support", self.kinds(stages))

    def test_the_recorded_proof_summary_is_serialization_stable(self):
        """A state-file round trip must not change the captured projection."""
        runner, stages, final = self.certified()
        record = final["certified_helpers"][0]
        context = gray.group_context(stages.environment, record["target"])
        live = gray.proof_summary(
            bc.rehydrate_evidence(record["evidence"]), record["events"], context,
        )
        restored = json.loads(json.dumps(record))
        rebuilt = gray.proof_summary(
            bc.rehydrate_evidence(restored["evidence"]), restored["events"], context,
        )
        self.assertEqual(live, rebuilt)
        self.assertEqual(gray.proof_summary_digest(live), record["proof_summary_sha256"])
        retained = stages.retained[record["native"]["run_id"]]
        self.assertEqual(retained["proof_summary"], live)

    def test_a_refused_certificate_cannot_close_the_contract(self):
        """A chain this lane cannot re-check stops the retry, not just the import."""
        runner, stages, state = self.stalled()
        second = self.resume_with(runner, state, response())
        with patch.object(m1, "certified_links",
                          side_effect=bc.FlowError("synthetic broken certificate")):
            final = self.resume_with(runner, second, helper_response(helpers=ONE_HELPER))
        batch = final["helper_rounds"][-1]["batches"][-1]
        self.assertEqual(batch["status"], "helper_certificate_refused")
        self.assertIn("synthetic broken certificate", batch["reason"])
        self.assertIsNone(final["contract"])
        self.assertNotIn("contract_with_support", self.kinds(stages))


class OfflineFixtureTests(unittest.TestCase):
    """The hand-written offline control responses of the inner lane."""

    def fixture(self, name):
        return (FIXTURES / name).read_bytes()

    def test_both_helper_controls_are_admitted_as_helper_responses(self):
        candidates, metadata = m1.admit_helper_response(
            helper_requirement(), self.fixture("helper-response.json"),
        )
        self.assertEqual([item.candidate_id for item in candidates],
                         ["h_gray_mask_nonzero", "h_binary_count_alias"])
        self.assertEqual(metadata["model_id"], gray.OFFLINE_ORIGIN)
        self.assertEqual(metadata["reported_backend_id"], gray.OFFLINE_ORIGIN)
        for candidate in candidates:
            self.assertIn("Offline control fixture", candidate.rationale)
            self.assertIn("not model output", candidate.rationale)
            self.assertEqual(gray.readmit_helper(candidate), candidate)
        refuted, _ = m1.admit_helper_response(
            helper_requirement(), self.fixture("helper-response-false.json"),
        )
        self.assertEqual([item.candidate_id for item in refuted], ["h_mask_always_one"])
        self.assertIn("expected to be refuted", refuted[0].rationale)

    def test_the_weak_contract_control_is_the_reviewed_template_not_a_new_answer(self):
        """A capability control for the stalled path, at the unchanged budget."""
        payload = self.fixture("weak-contract-response.json")
        candidate, metadata = bc.admit_response(contract_request(), payload)
        self.assertEqual(candidate.candidate_id, "c_bad_exclusion_weak_control")
        self.assertEqual(candidate.expression, gray.BAD_EXCLUSION)
        self.assertEqual(candidate.template, "bad_exclusion")
        self.assertEqual(candidate.origin, gray.RESPONSE_ORIGIN)
        self.assertEqual(metadata["model_id"], gray.OFFLINE_ORIGIN)
        self.assertEqual(gray.readmit_candidate(candidate), candidate)
        rationale = candidate.rationale
        self.assertIn("Offline capability control", rationale)
        self.assertIn("already reviewed bad_exclusion template", rationale)
        self.assertIn("not a claim that the inner lane is needed", rationale)
        self.assertIn("15 second provider budget", rationale)

    def test_the_controls_claim_no_model_and_stay_outside_the_lane(self):
        for name in ("helper-response.json", "helper-response-false.json"):
            with self.subTest(fixture=name):
                record = json.loads(self.fixture(name).decode("utf-8"))
                self.assertEqual(record["model_id"], gray.OFFLINE_ORIGIN)
                self.assertEqual(record["backend_id"], gray.OFFLINE_ORIGIN)
                self.assertLessEqual(len(record["candidates"]), m1.MAX_HELPERS)
                for entry in record["candidates"]:
                    self.assertTrue(entry["id"].startswith("h_"))
        for path in (Path(m1.__file__), Path(bc.__file__), run_cut.HERE / "run_cut.py",
                     run_cut.HERE / "run_m1.py", run_cut.HERE / "run_bc.py"):
            with self.subTest(module=path.name):
                text = path.read_text(encoding="utf-8")
                for literal in ('"fixtures"', "'fixtures'", "fixtures/",
                                "h_gray_mask_nonzero", "h_mask_always_one",
                                "c.flip_mask !=", "c.flip_mask =="):
                    self.assertNotIn(literal, text)


class RealAdapterTests(unittest.TestCase):
    """The actual GrayCutCase on a temporary workspace. No Jasper is launched."""

    EXPECTED = {
        "property": "GRAY_CONTRACT_x", "trace_id": None, "query_trace_ids": ["11", "12"],
        "query_trace_length": None, "expected_tag": "SST",
    }
    EXPORT = {
        "event": "gray_group_sst_cti", "property": "GRAY_CONTRACT_x", "trace_id": "11",
        "tag": "SST", "waveform": f"{run_cut.GROUP_CTI_STEM}.vcd", "length": "2",
        "reported_ids": "11 12",
    }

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

    def case(self, name):
        return run_cut.GrayCutCase.create(self.workspace / name, None, run_cut.M1_MODE)

    def exported_run(self, name, raw, length="2", stem=run_cut.GROUP_CTI_STEM):
        run_dir = self.root / name
        run_dir.mkdir()
        (run_dir / f"{stem}.vcd").write_bytes(raw)
        (run_dir / f"{stem}.length").write_text(f"{length}\n")
        return run_dir

    def test_an_m1_job_pins_both_controller_sets_its_cli_and_its_dependency(self):
        case = self.case("m1-job")
        pinned = set(case.config["support_pins"])
        for path in (run_cut.CONTROLLER_FILES + run_cut.M1_CONTROLLER_FILES
                     + run_cut.M1_DEPENDENCY_FILES):
            self.assertIn(str(path.absolute()), pinned)
        self.assertIn("M1 job", case.config["helper_lane"])
        case.verify()
        run_cut.GrayCutCase(self.workspace / "m1-job").verify()

    def test_a_bc_job_does_not_depend_on_the_m1_controllers(self):
        case = run_cut.GrayCutCase.create(self.workspace / "bc-job", None, run_cut.BC_MODE)
        pinned = set(case.config["support_pins"])
        for path in run_cut.M1_CONTROLLER_FILES + run_cut.M1_DEPENDENCY_FILES:
            self.assertNotIn(str(path.absolute()), pinned)
        self.assertIn("never generates, proves or assumes", case.config["helper_lane"])

    def test_a_changed_m1_controller_refuses_the_job(self):
        copies = self.root / "controllers"
        copies.mkdir()
        staged = []
        for path in run_cut.M1_CONTROLLER_FILES:
            target = copies / path.name
            target.write_bytes(path.read_bytes())
            staged.append(target)
        job = self.workspace / "pinned-m1-job"
        with patch.object(run_cut, "M1_CONTROLLER_FILES", tuple(staged)):
            case = run_cut.GrayCutCase.create(job, None, run_cut.M1_MODE)
            case.verify()
            staged[0].write_bytes(staged[0].read_bytes() + b"\n# edited controller\n")
            with self.assertRaises(ValueError):
                case.verify()
            with self.assertRaises(ValueError):
                run_cut.GrayCutCase(job)

    def test_a_dependency_changed_between_request_and_resume_refuses_the_resume(self):
        """The lane reads civ.helper_flow for naming metadata, so an M1 job pins it."""
        from examples.shared_gray import run_m1
        copies = self.root / "dependency"
        copies.mkdir()
        staged = []
        for path in run_cut.M1_DEPENDENCY_FILES:
            target = copies / path.name
            target.write_bytes(path.read_bytes())
            staged.append(target)
        job = self.workspace / "dependency-job"
        with patch.object(run_cut, "M1_DEPENDENCY_FILES", tuple(staged)):
            case = run_cut.GrayCutCase.create(job, None, run_cut.M1_MODE)
            self.assertIn(str(staged[0].absolute()), case.config["support_pins"])
            # The request window: the job still verifies.
            case.verify()
            staged[0].write_bytes(staged[0].read_bytes() + b"\n# edited dependency\n")
            # The resume window: every resume verifies the stages first.
            with self.assertRaises(ValueError):
                run_m1.M1Stages(case).verify()
            with self.assertRaises(ValueError):
                run_cut.GrayCutCase(job)

    def test_a_retained_attestation_re_reads_or_fails_closed(self):
        case = self.case("attestation-job")
        identity = {
            "run_id": "20261118T000000Z-shared-gray-provider-helper-abcdef123456",
            "run_dir": "/runs/20261118T000000Z-shared-gray-provider-helper-abcdef123456",
            "query_kind": gray.HELPER_KIND, "target": "GRAY_HELPER_x",
            "script_sha256": "a" * 64,
        }
        context = gray.group_context(gray.environment("5" * 64), identity["target"])
        summary = gray.proof_summary(
            proof_evidence(context, gray.HELPER_KIND, run=identity["run_id"]),
            group_events(identity["target"]), context,
        )
        stored = {
            "run_id": identity["run_id"], "run_dir": identity["run_dir"],
            "query_kind": identity["query_kind"], "target": identity["target"],
            "expected_script_sha256": identity["script_sha256"], "artifact_errors": [],
            "proof_summary": summary,
        }
        path = case.job / "attestation.json"
        payload = json_bytes(stored)
        path.write_bytes(payload)
        identity.update(attestation_path=str(path), attestation_sha256=digest(payload))
        # The re-read returns the captured projection, which is what a
        # certificate is compared against; the digest covers it.
        returned = case.recheck_native_run(dict(identity))
        self.assertEqual(returned, stored)
        self.assertEqual(returned["proof_summary"], summary)
        self.assertEqual(
            gray.proof_summary_digest(returned["proof_summary"]),
            gray.proof_summary_digest(summary),
        )
        for name, change in {
            "wrong_digest": {"attestation_sha256": "0" * 64},
            "other_run": {"run_id": "other-run"},
            "other_directory": {"run_dir": "/runs/other-run"},
            "other_kind": {"query_kind": gray.CONTRACT_KIND},
            "other_target": {"target": "GRAY_HELPER_other"},
            "other_script": {"script_sha256": "b" * 64},
            "missing_file": {"attestation_path": str(case.job / "absent.json")},
        }.items():
            with self.subTest(case=name):
                with self.assertRaises((OSError, ValueError)):
                    case.recheck_native_run(dict(identity, **change))
        dirty = json_bytes(dict(stored, artifact_errors=["boom"]))
        path.write_bytes(dirty)
        with self.assertRaises(ValueError):
            case.recheck_native_run(
                dict(identity, attestation_sha256=digest(dirty)),
            )

    def test_a_launched_phase_reports_its_retained_attestation(self):
        """The record a certificate pins is written by the driver, not invented."""
        case = self.case("identity-job")
        record = {
            "run_id": "run-7", "run_dir": "/runs/run-7", "query_kind": gray.HELPER_KIND,
            "target": "GRAY_HELPER_x", "expected_script_sha256": "a" * 64,
            "attestation_path": str(case.job / "x-attestation.json"),
            "attestation_sha256": "b" * 64,
        }
        identity = m1.native_identity(record, "GRAY_HELPER_x", gray.HELPER_KIND)
        self.assertEqual(set(identity), m1.NATIVE_IDENTITY_KEYS)
        self.assertEqual(identity["script_sha256"], "a" * 64)
        for name, change in {
            "other_kind": {"query_kind": gray.CONTRACT_KIND},
            "other_target": {"target": "GRAY_HELPER_other"},
            "run_not_its_own": {"run_dir": "/runs/other-run"},
            "no_attestation": {"attestation_path": None},
            "no_script": {"expected_script_sha256": ""},
        }.items():
            with self.subTest(case=name):
                with self.assertRaises(bc.FlowError):
                    m1.native_identity(
                        dict(record, **change), "GRAY_HELPER_x", gray.HELPER_KIND,
                    )

    def test_a_bound_step_trace_is_retained_hashed_and_bounded(self):
        case = self.case("cti-job")
        raw = GROUP_TRACE.encode()
        run_dir = self.exported_run("cti-run", raw)
        record = case.group_cti(
            {"run_dir": str(run_dir), "events": [dict(self.EXPORT)]},
            "provider-cti-round-1", self.EXPECTED,
        )
        self.assertEqual(record["availability"], "exported")
        self.assertEqual(record["waveform_sha256"], digest(raw))
        self.assertEqual(record["native_trace_id"], "11")
        self.assertEqual(record["native_length"], "2")
        self.assertEqual(record["length_agreement"], "not_compared")
        self.assertEqual(record["expected_identity"], self.EXPECTED)
        self.assertFalse(record["preview_truncated"])
        self.assertIn("finite step trace", record["note"])
        self.assertIn("no evidence about reachability", record["note"])
        self.assertIn("step depth is a minimum", record["note"])
        self.assertEqual(Path(record["waveform_path"]).read_bytes(), raw)
        text, problem = m1.readable_trace(record)
        self.assertIsNone(problem)
        self.assertEqual(text, GROUP_TRACE)

    def test_a_step_export_of_another_query_is_mismatched(self):
        case = self.case("cti-bind-job")
        cases = {
            "wrong_property": ({"property": "GRAY_CONTRACT_other"}, "instead of the validated"),
            "untagged_trace": ({"tag": ""}, "rather than the SST step trace"),
            "wrong_tag": ({"tag": "max_trace"}, "rather than the SST step trace"),
            "foreign_trace_id": ({"trace_id": "13"}, "this provider query reported"),
            "symbolic_trace_id": ({"trace_id": "latest"}, "is not an integer"),
            "wrong_waveform": ({"waveform": f"{run_cut.GROUP_CEX_STEM}.vcd"}, "instead of"),
            "malformed_length": ({"length": "many"}, "not a positive integer"),
            "missing_field": ({"tag": None}, "has no tag field"),
            "other_reported_ids": ({"reported_ids": "11"}, "instead of the ids"),
        }
        for name, (change, phrase) in cases.items():
            with self.subTest(case=name):
                run_dir = self.exported_run(f"bind-{name}", GROUP_TRACE.encode())
                event = {**self.EXPORT, **change}
                record = case.group_cti(
                    {"run_dir": str(run_dir), "events": [event]}, name, self.EXPECTED,
                )
                self.assertEqual(record["availability"], "mismatched")
                self.assertIn(phrase, record["reason"])
                self.assertFalse((case.job / f"{name}.vcd").exists())

    def test_a_missing_unreadable_or_duplicated_step_export_is_recorded(self):
        case = self.case("cti-missing-job")
        empty = self.root / "empty-run"
        empty.mkdir()
        skipped = {"event": "gray_group_sst_skipped", "property": "GRAY_CONTRACT_x",
                   "reason": "no_single_sst_trace", "ids": "11 12"}
        record = case.group_cti(
            {"run_dir": str(empty), "events": [skipped]}, "skipped", self.EXPECTED,
        )
        self.assertEqual(record["availability"], "unavailable")
        self.assertEqual(record["native_records"], [skipped])
        self.assertIn("no step trace export", record["reason"])
        unreadable = case.group_cti(
            {"run_dir": str(empty), "events": [dict(self.EXPORT)]}, "unreadable", self.EXPECTED,
        )
        self.assertEqual(unreadable["availability"], "export_unreadable")
        duplicated = self.exported_run("cti-duplicate-run", GROUP_TRACE.encode())
        repeated = case.group_cti(
            {"run_dir": str(duplicated), "events": [dict(self.EXPORT), dict(self.EXPORT)]},
            "repeated", self.EXPECTED,
        )
        self.assertEqual(repeated["availability"], "mismatched")
        self.assertIn("2 step trace exports", repeated["reason"])
        wrong_length = self.exported_run("cti-length-run", GROUP_TRACE.encode(), length="9")
        mismatched = case.group_cti(
            {"run_dir": str(wrong_length), "events": [dict(self.EXPORT)]}, "length",
            self.EXPECTED,
        )
        self.assertEqual(mismatched["availability"], "mismatched")
        self.assertIn("length artifact", mismatched["reason"])

    def test_a_counterexample_and_a_step_trace_are_never_confused(self):
        case = self.case("mixup-job")
        run_dir = self.exported_run("mixup-run", GROUP_TRACE.encode())
        (run_dir / f"{run_cut.GROUP_CEX_STEM}.vcd").write_bytes(GROUP_TRACE.encode())
        (run_dir / f"{run_cut.GROUP_CEX_STEM}.length").write_text("2\n")
        initialized = {
            "event": "gray_group_cex", "property": "GRAY_CONTRACT_x", "trace_id": "11",
            "tag": "", "waveform": f"{run_cut.GROUP_CEX_STEM}.vcd", "length": "2",
        }
        as_step = case.group_cti(
            {"run_dir": str(run_dir), "events": [initialized]}, "as-step", self.EXPECTED,
        )
        self.assertEqual(as_step["availability"], "unavailable")
        as_cex = case.group_counterexample(
            {"run_dir": str(run_dir), "events": [dict(self.EXPORT)]}, "as-cex",
            {"property": "GRAY_CONTRACT_x", "trace_id": "11", "query_trace_ids": ["11"],
             "query_trace_length": "2"},
        )
        self.assertEqual(as_cex["availability"], "unavailable")
        self.assertFalse((case.job / "as-step.vcd").exists())
        self.assertFalse((case.job / "as-cex.vcd").exists())

    def test_the_helper_query_asserts_one_property_and_assumes_nothing(self):
        case = object.__new__(run_cut.GrayCutCase)
        candidate = gray.admit_helper(
            TRUE_HELPERS[0][1], candidate_id="h_mask", rationale="r",
            signals=list(TRUE_HELPERS[0][2]),
        )
        target = gray.helper_target(candidate.expression)
        commands = case.group_commands(
            candidate.expression, target, f'"{target}"', gray.HELPER_KIND, 15,
            run_cut.HELPER_CEX_STEM,
        )
        self.assertEqual(commands[0], "gray_require_original_roster {}")
        self.assertNotIn("assume -name", "\n".join(commands))
        self.assertEqual(commands.count("gray_require_tails assume {}"), 2)
        self.assertIn(f'set created [assert -name "{target}" {{{candidate.expression}}}]',
                      commands)
        self.assertIn(f'civ::prove "{target}" {gray.HELPER_KIND} -time_limit 15s', commands)
        self.assertIn(f'gray_save_group_cex "{target}" {run_cut.HELPER_CEX_STEM}',
                      "\n".join(commands))
        self.assertNotIn("m2_cut_host", "\n".join(commands))

    def test_the_conditional_contract_query_assumes_only_the_given_helpers(self):
        case = object.__new__(run_cut.GrayCutCase)
        candidate = gray.stage_candidate("gray_relation")
        target = gray.contract_target(candidate)
        support = (("DEPENDENCY_0", TRUE_HELPERS[0][1]), ("DEPENDENCY_1", TRUE_HELPERS[1][1]))
        commands = case.contract_commands(
            candidate, target, f'"{target}"', gray.CONTRACT_KIND, 15, support=support,
        )
        body = "\n".join(commands)
        for name, predicate in support:
            self.assertIn(f"assume -name {name} {{{predicate}}}", commands)
        self.assertIn("gray_require_tails assume {DEPENDENCY_0 DEPENDENCY_1}", commands)
        self.assertEqual(commands.count("gray_require_tails assume {}"), 1)
        self.assertLess(body.index("assume -name DEPENDENCY_0"), body.index("assert -name"))
        self.assertNotIn("gray_save_group_cex", body)

    def test_a_step_record_is_never_an_ordinary_verdict_record(self):
        case = object.__new__(run_cut.GrayCutCase)
        candidate = gray.stage_candidate("gray_relation")
        target = gray.contract_target(candidate)
        # The step query creates the contract exactly as its standalone query
        # does and proves nothing in that step: the step command follows.
        commands = case.group_commands(candidate.expression, target, f'"{target}"', None, 0)
        self.assertNotIn("civ::prove", "\n".join(commands))
        context = gray.group_context(gray.environment("0" * 64), target)
        step = {
            "event": "property", "property": target, "query_kind": gray.SST_KIND,
            "status": "undetermined", "validity_status": "undetermined",
            "raw_reason": "sst_cex", "sst": "1", "target_bound": "0", "helper": "0",
        }
        self.assertIsNone(gray.ordinary_property([step], context, gray.SST_KIND))
        # A step record is read only out of a clean run envelope, which the
        # runner supplies around these events.
        self.assertEqual(m1.sst_record(clean_run([step]), context), step)
        self.assertIsNone(m1.sst_record(clean_run([dict(step, sst="0")]), context))
        self.assertIsNone(m1.sst_record(clean_run([dict(step, helper="1")]), context))
        self.assertIsNone(m1.sst_record(clean_run([step, step]), context))
        self.assertIsNone(m1.sst_record(clean_run([]), context))
        self.assertIsNone(m1.sst_record({"events": [step]}, context))

    def test_the_loader_step_query_binds_one_sst_tagged_trace(self):
        text = (run_cut.HERE / gray.LOADER).read_text(encoding="utf-8")
        body = text[text.index("proc gray_group_sst"):text.index("proc gray_export_witness")]
        self.assertIn("::prove -property $property -force -sst 2 -time_limit ${seconds}s", body)
        self.assertIn("civ::record $property $kind $reason", body)
        self.assertIn("string is integer -strict", body)
        self.assertIn('if {$tag eq "SST"}', body)
        self.assertIn("visualize -violation -property $property -trace_id $id", body)
        self.assertIn("visualize -save -vcd ${stem}.vcd -force", body)
        self.assertIn("gray_group_sst_skipped", body)
        self.assertIn("gray_group_sst_error", body)
        self.assertNotIn("visualize -add_sig", body)
        self.assertNotIn("dut.", body)


class CliTests(unittest.TestCase):
    """The M1 CLI adapter surface and the probe's fixture admission."""

    # Every stage the M1 lane calls, including the ones it inherits from BC.
    STAGES = (
        "verify", "limits", "case_record", "loader_sha256", "pin_pairs", "sources",
        "witness_samples", "record_prefix", "cut", "anchor_control", "replay", "contract",
        "group_counterexample", "inner_limits", "provider_sst", "group_cti", "helper",
        "helper_counterexample", "contract_with_support", "recheck_native_run",
    )

    def test_the_adapter_exposes_every_stage_the_lane_calls(self):
        from examples.shared_gray import run_bc, run_m1
        for name in self.STAGES:
            with self.subTest(stage=name):
                self.assertTrue(callable(getattr(run_m1.M1Stages, name)))
        self.assertTrue(issubclass(run_m1.M1Stages, run_bc.GrayCutStages))
        self.assertIsInstance(run_m1.M1Stages.environment, property)

    def test_the_probe_selection_is_explicit_about_fixture_cardinality(self):
        from examples.shared_gray import run_m1
        single = FIXTURES / "helper-response-false.json"
        pair = FIXTURES / "helper-response.json"
        contract_fixture = FIXTURES / "true-contract-response.json"
        contract, helper, selection = run_m1.fixture_candidates(contract_fixture, single)
        self.assertEqual(contract.candidate_id, "c_gray_binary_relation")
        self.assertEqual(contract.origin, gray.RESPONSE_ORIGIN)
        self.assertEqual(helper.candidate_id, "h_mask_always_one")
        self.assertEqual(helper.origin, gray.HELPER_RESPONSE_ORIGIN)
        self.assertEqual(selection["probed_helper"], "h_mask_always_one")
        self.assertEqual(selection["helper_candidates"], ["h_mask_always_one"])
        # A fixture with more than one candidate is never silently narrowed.
        with self.assertRaises(ValueError) as caught:
            run_m1.fixture_candidates(contract_fixture, pair)
        self.assertIn("carries 2 helper candidates", str(caught.exception))
        self.assertIn("--helper-id", str(caught.exception))
        _, chosen, selection = run_m1.fixture_candidates(
            contract_fixture, pair, helper_id="h_binary_count_alias",
        )
        self.assertEqual(chosen.candidate_id, "h_binary_count_alias")
        self.assertEqual(selection["helper_candidates"],
                         ["h_gray_mask_nonzero", "h_binary_count_alias"])
        self.assertEqual(selection["probed_helper"], "h_binary_count_alias")
        self.assertIn("not probed", selection["note"])
        with self.assertRaises(ValueError):
            run_m1.fixture_candidates(contract_fixture, pair, helper_id="h_absent")
        self.assertIn("not a proof", run_m1.capability_probe.__doc__)
        self.assertIn("not part of any normal run", run_m1.capability_probe.__doc__)
        self.assertIn("no normal budget is changed", run_m1.capability_probe.__doc__)

    def test_an_unknown_action_is_refused(self):
        from examples.shared_gray import run_m1
        with self.assertRaises(SystemExit):
            run_m1.main(["bogus", "--job", "ignored"])


if __name__ == "__main__":
    unittest.main()
