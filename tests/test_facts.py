import unittest
from dataclasses import replace

from civ.facts import (
    BridgeMapping,
    Dependency,
    FactKind,
    FactRef,
    FactSpec,
    FactStatus,
    ProofContext,
    ProofEvidence,
    ProofLedger,
)


def ref(name, **changes):
    context = ProofContext("rtl-v1", "env-v1", "reset-v1", "connected", f"top.{name}")
    return FactRef(name, replace(context, **changes))


def evidence(
    spec, status="proven", outcome="completed", query_kind="initialized",
    runner_fields=None, **changes
):
    event = {
        "event": "property", "property": spec.ref.context.target, "query_kind": query_kind,
        "status": status, "validity_status": status, "sst": "0", "raw_reason": status,
    }
    event.update(changes)
    result = {"run_id": "native-run", "outcome": outcome, "events": [event]}
    result.update(runner_fields or {})
    return ProofEvidence.from_run(result, spec.ref.context, spec.dependencies, query_kind)


class ProofLedgerTests(unittest.TestCase):
    def setUp(self):
        self.p = ref("P")
        self.h = ref("H")
        self.ledger = ProofLedger((self.p,))

    def close(self, spec, **result):
        return self.ledger.finish(self.ledger.begin(spec.ref.name), evidence(spec, **result))

    def test_legitimate_chain_closes_in_dependency_order(self):
        helper = FactSpec(self.h, FactKind.HELPER)
        contract = FactSpec(ref("C"), FactKind.CONTRACT, (Dependency(self.h),))
        original = FactSpec(self.p, FactKind.ORIGINAL, (Dependency(contract.ref),))
        for spec in (helper, contract, original):
            self.ledger.declare(spec)
        self.assertEqual(self.ledger.status("P"), FactStatus.CANDIDATE)
        self.assertEqual(self.close(original), FactStatus.CONDITIONAL)
        self.assertEqual(self.close(contract), FactStatus.CONDITIONAL)
        self.assertFalse(self.ledger.whole_case_proved())
        self.assertEqual(self.close(helper), FactStatus.PROVED)
        self.assertEqual(self.ledger.status("P"), FactStatus.PROVED)
        self.assertTrue(self.ledger.whole_case_proved())

    def test_mutual_certification_and_self_certification_are_atomic_errors(self):
        helper = FactSpec(self.h, FactKind.HELPER)
        original = FactSpec(self.p, FactKind.ORIGINAL, (Dependency(self.h),))
        self.ledger.declare(helper)
        self.ledger.declare(original)
        with self.assertRaisesRegex(ValueError, "Cyclic"):
            self.ledger.declare(replace(helper, dependencies=(Dependency(self.p),)))
        with self.assertRaisesRegex(ValueError, "Cyclic"):
            self.ledger.declare(replace(helper, dependencies=(Dependency(self.h),)))
        self.assertEqual(self.close(helper), FactStatus.PROVED)
        self.assertEqual(self.close(original), FactStatus.PROVED)

    def test_invalidation_rejects_stale_attempts_and_contexts_transitively(self):
        helper = FactSpec(self.h, FactKind.HELPER)
        contract = FactSpec(ref("C"), FactKind.CONTRACT, (Dependency(self.h),))
        original = FactSpec(self.p, FactKind.ORIGINAL, (Dependency(contract.ref),))
        for spec in (helper, contract, original):
            self.ledger.declare(spec)
        self.close(helper)
        self.close(contract)
        old_attempt = self.ledger.begin("P")
        self.ledger.declare(replace(helper, ref=ref("H", model="rtl-v2")))
        self.assertEqual(self.ledger.status("C"), FactStatus.CANDIDATE)
        self.assertEqual(self.ledger.status("P"), FactStatus.CANDIDATE)
        self.assertIsNone(self.ledger.evidence("C"))
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.ledger.finish(old_attempt, evidence(original))
        with self.assertRaisesRegex(ValueError, "stale dependency"):
            self.ledger.begin("C")

    def test_explicit_invalidation_clears_whole_case_success(self):
        helper = FactSpec(self.h, FactKind.HELPER)
        original = FactSpec(self.p, FactKind.ORIGINAL, (Dependency(self.h),))
        self.ledger.declare(helper)
        self.ledger.declare(original)
        self.close(helper)
        self.close(original)
        self.assertTrue(self.ledger.whole_case_proved())
        self.ledger.invalidate("H")
        self.assertFalse(self.ledger.whole_case_proved())
        self.assertIsNone(self.ledger.evidence("P"))
        self.close(helper)
        self.assertEqual(self.ledger.status("P"), FactStatus.CANDIDATE)

    def test_false_helper_does_not_refute_original(self):
        helper = FactSpec(self.h, FactKind.HELPER)
        original = FactSpec(self.p, FactKind.ORIGINAL, (Dependency(self.h),))
        self.ledger.declare(helper)
        self.ledger.declare(original)
        self.assertEqual(self.close(original), FactStatus.CONDITIONAL)
        self.assertEqual(self.close(helper, status="cex"), FactStatus.REJECTED)
        self.assertEqual(self.ledger.status("P"), FactStatus.CANDIDATE)
        self.assertFalse(self.ledger.whole_case_proved())
        original = replace(original, dependencies=())
        self.ledger.declare(original)
        self.assertEqual(self.close(original), FactStatus.PROVED)
        self.assertTrue(self.ledger.whole_case_proved())

    def test_case_roster_blocks_partial_and_retargeted_success(self):
        p2 = ref("P2")
        self.ledger = ProofLedger((self.p, p2))
        p1_spec = FactSpec(self.p, FactKind.ORIGINAL)
        p2_spec = FactSpec(p2, FactKind.ORIGINAL)
        self.ledger.declare(p1_spec)
        self.close(p1_spec)
        self.assertFalse(self.ledger.whole_case_proved())
        self.ledger.declare(p2_spec)
        self.close(p2_spec)
        self.assertTrue(self.ledger.whole_case_proved())
        changed = replace(p1_spec, ref=ref("P", environment="env-v2"))
        self.ledger.declare(changed)
        self.close(changed)
        self.assertFalse(self.ledger.whole_case_proved())

    def test_return_code_missing_event_and_non_initialized_results_cannot_close(self):
        original = FactSpec(self.p, FactKind.ORIGINAL)
        self.ledger.declare(original)
        for result in (
            {"outcome": "watchdog_timeout"},
            {"property": "wrong_target"},
            {"query_kind": "sst", "sst": "1"},
            {"sst": "1"},
            {"status": "undetermined"},
            {"status": "marked_proven"},
            {"validity_status": "unknown"},
        ):
            with self.subTest(result=result):
                self.assertEqual(self.close(original, **result), FactStatus.PENDING)
        attempt = self.ledger.begin("P")
        with self.assertRaisesRegex(ValueError, "different context"):
            self.ledger.finish(attempt, replace(evidence(original), context=ref("P", reset="other").context))
        with self.assertRaisesRegex(ValueError, "different context"):
            self.ledger.finish(attempt, replace(evidence(original), dependencies=(Dependency(self.h),)))
        self.assertFalse(self.ledger.whole_case_proved())
        self.assertEqual(self.ledger.finish(attempt, evidence(original)), FactStatus.PROVED)

    def test_inconclusive_native_reasons_cannot_admit_proven_status(self):
        spec = FactSpec(self.p, FactKind.ORIGINAL)
        self.ledger.declare(spec)
        for reason in (
            "overconstrained", "resource_limit", "per_property_time_limit", "time_limit",
            "determined_or_skipped", "aborted", "failed", "error", "stopped",
            "unprocessed", "no_properties", "",
        ):
            with self.subTest(reason=reason):
                self.assertEqual(self.close(spec, raw_reason=reason), FactStatus.PENDING)
                self.assertEqual(self.ledger.evidence("P").raw_reason, reason)
        self.assertEqual(self.close(spec, raw_reason="determined"), FactStatus.PROVED)

    def test_bounded_or_compromised_artifacts_cannot_close_fact(self):
        spec = FactSpec(self.p, FactKind.ORIGINAL)
        self.ledger.declare(spec)
        for bound in (1, "4", "infinite", "", None, False):
            with self.subTest(bound=bound):
                self.assertEqual(self.close(spec, target_bound=bound), FactStatus.PENDING)
                self.assertIs(self.ledger.evidence("P").target_bound, bound)
        for integrity_field in (
            {"sources_changed": True},
            {"artifact_errors": ["truncated event"]},
            {"retained_slot": "/shared/runner/slot"},
        ):
            with self.subTest(integrity_field=integrity_field):
                self.assertEqual(self.close(spec, runner_fields=integrity_field), FactStatus.PENDING)
        self.assertEqual(self.close(spec, target_bound="0"), FactStatus.PROVED)

    def test_contaminated_cex_cannot_reject_candidate(self):
        spec = FactSpec(self.h, FactKind.HELPER)
        self.ledger.declare(spec)
        self.assertEqual(
            self.close(spec, status="cex", raw_reason="overconstrained"), FactStatus.PENDING
        )
        self.assertEqual(
            self.close(spec, status="cex", runner_fields={"sources_changed": True}),
            FactStatus.PENDING,
        )
        self.assertEqual(self.close(spec, status="cex"), FactStatus.REJECTED)

    def test_exact_cross_context_mapping_and_bridge_proof_required(self):
        helper = FactSpec(ref("provider", model="provider-v1", scope="provider"), FactKind.CONTRACT)
        bridge_ref = ref("align", model="bridge-model", scope="alignment-v1")
        bridge = FactSpec(
            bridge_ref, FactKind.BRIDGE,
            mapping=BridgeMapping(helper.ref, self.p, "alignment-v1"),
        )
        self.ledger.declare(helper)
        self.ledger.declare(bridge)
        original = FactSpec(self.p, FactKind.ORIGINAL, (Dependency(helper.ref),))
        with self.assertRaisesRegex(ValueError, "explicit bridge"):
            self.ledger.declare(original)
        wrong_goal = replace(original, ref=ref("P", target="top.another_property"),
                             dependencies=(Dependency(helper.ref, bridge_ref),))
        with self.assertRaisesRegex(ValueError, "does not certify"):
            self.ledger.declare(wrong_goal)
        original = replace(original, dependencies=(Dependency(helper.ref, bridge_ref),))
        self.ledger.declare(original)
        self.assertEqual(self.close(helper), FactStatus.PROVED)
        self.assertEqual(self.close(original), FactStatus.CONDITIONAL)
        self.assertEqual(self.close(bridge), FactStatus.PROVED)
        self.assertEqual(self.ledger.status("P"), FactStatus.PROVED)
        self.ledger.invalidate("align")
        self.assertFalse(self.ledger.whole_case_proved())

    def test_cycle_hidden_in_bridge_certificate_is_rejected(self):
        helper = FactSpec(ref("provider", model="provider-v1"), FactKind.CONTRACT)
        original = FactSpec(self.p, FactKind.ORIGINAL)
        bridge_ref = ref("align")  # same proof location, distinct obligation
        bridge = FactSpec(
            bridge_ref, FactKind.BRIDGE, (Dependency(self.p),),
            BridgeMapping(helper.ref, self.p, self.p.context.scope),
        )
        for spec in (helper, original, bridge):
            self.ledger.declare(spec)
        with self.assertRaisesRegex(ValueError, "Cyclic"):
            self.ledger.declare(replace(original, dependencies=(Dependency(helper.ref, bridge_ref),)))

    def test_attempt_cannot_be_reused_in_another_ledger(self):
        spec = FactSpec(self.p, FactKind.ORIGINAL)
        other = ProofLedger((self.p,))
        for book in (self.ledger, other):
            book.declare(spec)
        attempt = self.ledger.begin("P")
        other.begin("P")
        with self.assertRaisesRegex(ValueError, "Stale"):
            other.finish(attempt, evidence(spec))
