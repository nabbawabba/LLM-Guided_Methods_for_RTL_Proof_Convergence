from dataclasses import replace
import unittest

from civ.contract_flow import (
    Candidate, Check, Limits, Outcome, Scope, Verdict, Witness, run_flow,
)
from civ.facts import ProofContext


WRONG = Candidate("!right")
RIGHT = Candidate("left == right")
HELPER = Candidate("private invariant")
WITNESS = Witness("local.vcd", 2, "test-digest")


class SimulatedBackend:
    """A scripted outcome source for testing control flow, with no HDL claims."""

    def __init__(self, *results, drift=None, received=None):
        self.results = iter(results)
        self.calls = []
        self.drift = drift
        self.received = received

    def expected_context(self, query, witness=None):
        target = query.candidate.expression if query.candidate else query.goal
        context = ProofContext(query.scope.value, "E", "reset", "mapping", target)
        return self.drift(query, context) if self.drift else context

    def _next(self, query, witness=None):
        verdict, result_witness = next(self.results)
        self.calls.append((query, witness))
        n = len(self.calls)
        context = self.expected_context(query, witness)
        if self.received:
            context = self.received(query, context)
        return Check(verdict, f"run-{n}", context, result_witness)

    def check(self, query):
        return self._next(query)

    def replay(self, query, witness):
        return self._next(query, witness)


class ContractFlowTests(unittest.TestCase):
    def test_unsat_replay_requests_refinement_after_false_provider_candidate(self):
        backend = SimulatedBackend(
            (Verdict.CEX, WITNESS), (Verdict.UNSAT, None),
            (Verdict.CEX, None), (Verdict.PROVED, None), (Verdict.PROVED, None),
            (Verdict.PROVED, None),
        )
        requests = []

        def provider(request):
            requests.append(request)
            return RIGHT if request.rejected else WRONG

        result = run_flow("P_EQ", backend, provider)
        self.assertEqual(result.outcome, Outcome.PROVED)
        self.assertEqual([step.query.scope for step in result.transitions if step.action == "checked"],
                         [Scope.CONSUMER, Scope.REPLAY, Scope.PROVIDER, Scope.PROVIDER,
                          Scope.BRIDGE, Scope.CONSUMER])
        self.assertEqual(requests[1].rejected[0].check.run, "run-3")
        self.assertEqual(requests[0].witness, WITNESS)
        self.assertEqual(backend.calls[1][1], WITNESS)
        accepted = backend.calls[-1][0].assumptions
        self.assertEqual(len(accepted), 1)
        self.assertEqual(accepted[0].candidate, RIGHT)
        self.assertEqual((accepted[0].proof_run, accepted[0].bridge_run), ("run-4", "run-5"))

    def test_sat_refutes_only_after_connected_replay_and_unknown_stays_pending(self):
        for replay, expected in ((Verdict.SAT, Outcome.REFUTED), (Verdict.PENDING, Outcome.PENDING)):
            with self.subTest(replay=replay):
                backend = SimulatedBackend((Verdict.CEX, WITNESS), (replay, None))
                result = run_flow("P_NO_BOTH", backend, lambda _: self.fail("Unexpected candidate request"))
                self.assertEqual(result.outcome, expected)
                self.assertEqual(len(backend.calls), 2)

    def test_proved_provider_requires_bridge_before_consumer_import(self):
        backend = SimulatedBackend(
            (Verdict.CEX, WITNESS), (Verdict.UNSAT, None),
            (Verdict.PROVED, None), (Verdict.CEX, None),
        )
        result = run_flow("P_EQ", backend, lambda _: RIGHT)
        self.assertEqual((result.outcome, result.reason), (Outcome.PENDING, "bridge_pending"))
        self.assertEqual(result.accepted, ())

    def test_m1_proves_local_helper_independently_before_retry(self):
        backend = SimulatedBackend((Verdict.PENDING, None), (Verdict.PROVED, None), (Verdict.PROVED, None))
        requests = []

        def helper(request):
            requests.append(request)
            return HELPER

        result = run_flow("P_EQ", backend, lambda _: self.fail("Unexpected contract"), helper_provider=helper)
        self.assertEqual(result.outcome, Outcome.PROVED)
        self.assertEqual(requests[0].query.scope, Scope.CONSUMER)
        self.assertTrue(backend.calls[1][0].helper)
        self.assertEqual(backend.calls[1][0].assumptions, ())
        self.assertEqual(backend.calls[2][0].assumptions[0].proof_run, "run-2")

    def test_m1_provider_helper_does_not_become_consumer_assumption(self):
        backend = SimulatedBackend(
            (Verdict.CEX, WITNESS), (Verdict.UNSAT, None), (Verdict.PENDING, None),
            (Verdict.PROVED, None), (Verdict.PROVED, None), (Verdict.PROVED, None),
            (Verdict.PROVED, None),
        )
        result = run_flow("P_EQ", backend, lambda _: RIGHT, helper_provider=lambda _: HELPER)
        self.assertEqual(result.outcome, Outcome.PROVED)
        self.assertEqual(backend.calls[3][0].scope, Scope.PROVIDER)
        self.assertEqual(backend.calls[3][0].assumptions, ())
        self.assertEqual(backend.calls[4][0].assumptions[0].candidate, HELPER)
        self.assertEqual(backend.calls[5][0].assumptions, ())
        self.assertEqual([support.candidate for support in backend.calls[-1][0].assumptions], [RIGHT])
        certificate = result.accepted[0]
        self.assertEqual(certificate.dependencies, backend.calls[4][0].assumptions)
        self.assertEqual(certificate.dependencies[0].proof_run, "run-4")

    def test_m1_keeps_two_independent_helpers_in_exact_provider_dependency_chain(self):
        second_helper = Candidate("second private invariant")
        backend = SimulatedBackend(
            (Verdict.CEX, WITNESS), (Verdict.UNSAT, None), (Verdict.PENDING, None),
            (Verdict.PROVED, None), (Verdict.PENDING, None), (Verdict.PROVED, None),
            (Verdict.PROVED, None), (Verdict.PROVED, None), (Verdict.PROVED, None),
        )
        requests = []

        def helper(request):
            requests.append(request)
            return (HELPER, second_helper)[len(requests) - 1]

        result = run_flow("P_EQ", backend, lambda _: RIGHT, Limits(helpers=2), helper_provider=helper)
        self.assertEqual(result.outcome, Outcome.PROVED)
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[1].unresolved.run, "run-5")
        self.assertEqual([support.candidate for support in requests[1].query.assumptions], [HELPER])
        self.assertEqual(requests[1].unresolved.dependencies, requests[1].query.assumptions)
        self.assertEqual(requests[1].prior_attempts[0].check.run, "run-4")
        self.assertEqual(backend.calls[3][0].assumptions, ())
        self.assertEqual(backend.calls[5][0].assumptions, ())
        imported, = result.accepted
        self.assertEqual([support.candidate for support in imported.dependencies], [HELPER, second_helper])
        self.assertEqual(backend.calls[6][0].assumptions, imported.dependencies)
        self.assertEqual(backend.calls[7][0].assumptions, ())
        self.assertEqual(backend.calls[8][0].assumptions, (imported,))

    def test_false_helper_does_not_refute_provider_contract_or_enter_retry(self):
        second_helper = Candidate("independently true")
        backend = SimulatedBackend(
            (Verdict.CEX, WITNESS), (Verdict.UNSAT, None), (Verdict.PENDING, None),
            (Verdict.CEX, None), (Verdict.PROVED, None), (Verdict.PROVED, None),
            (Verdict.PROVED, None), (Verdict.PROVED, None),
        )
        replies = iter((HELPER, second_helper))
        requests = []

        def helper(request):
            requests.append(request)
            return next(replies)

        result = run_flow("P_EQ", backend, lambda _: RIGHT, helper_provider=helper)
        self.assertEqual(result.outcome, Outcome.PROVED)
        self.assertEqual(requests[1].unresolved.run, "run-3")
        self.assertEqual(requests[1].prior_attempts[0].check.verdict, Verdict.CEX)
        self.assertEqual(requests[1].query.assumptions, ())
        self.assertEqual([dep.candidate for dep in result.accepted[0].dependencies], [second_helper])

    def test_duplicate_helper_spends_budget_without_reproof_or_import(self):
        backend = SimulatedBackend(
            (Verdict.PENDING, None), (Verdict.PROVED, None), (Verdict.PENDING, None),
        )
        replies = []

        def helper(request):
            replies.append(request)
            return HELPER

        result = run_flow("P_EQ", backend, lambda _: RIGHT, Limits(helpers=2), helper_provider=helper)
        self.assertEqual(result.outcome, Outcome.PENDING)
        self.assertEqual(len(replies), 2)
        self.assertEqual(len(backend.calls), 3)
        self.assertEqual(result.transitions[-1].action, "duplicate_helper")
        self.assertEqual(result.accepted, ())

    def test_changed_second_helper_context_cannot_extend_the_obligation(self):
        changed_helper = Candidate("mismatched helper")

        def received(query, context):
            return replace(context, reset="new reset") if query.candidate == changed_helper else context

        backend = SimulatedBackend(
            (Verdict.PENDING, None), (Verdict.PROVED, None), (Verdict.PENDING, None),
            (Verdict.PROVED, None), received=received,
        )
        replies = iter((HELPER, changed_helper))
        result = run_flow("P_EQ", backend, lambda _: RIGHT, helper_provider=lambda _: next(replies))
        self.assertEqual(result.outcome, Outcome.PENDING)
        self.assertEqual(result.accepted, ())
        self.assertEqual(len(backend.calls), 4)
        self.assertEqual(backend.calls[-1][0].assumptions, ())
        self.assertEqual(result.transitions[-1].check.verdict, Verdict.CONTEXT_MISMATCH)

    def test_diagnostic_keeps_original_proof_if_retry_or_check_budget_fails(self):
        for check_limit, results in (
            (1, ((Verdict.PROVED, None),)),
            (3, ((Verdict.PROVED, None), (Verdict.PROVED, None), (Verdict.PENDING, None))),
        ):
            with self.subTest(check_limit=check_limit):
                backend = SimulatedBackend(*results)
                result = run_flow(
                    "P_EQ", backend, lambda _: RIGHT, Limits(checks=check_limit, helpers=1),
                    helper_provider=lambda _: HELPER, diagnostic_helper_scope=Scope.CONSUMER,
                )
                self.assertEqual(result.outcome, Outcome.PROVED)
                self.assertEqual(result.accepted, ())

    def test_unproved_helper_does_not_get_imported(self):
        for helper_status in (Verdict.CEX, Verdict.PENDING):
            with self.subTest(helper_status=helper_status):
                backend = SimulatedBackend((Verdict.PENDING, None), (helper_status, None))
                result = run_flow("P_EQ", backend, lambda _: self.fail("Unexpected contract"),
                                  helper_provider=lambda _: HELPER)
                self.assertEqual(result.outcome, Outcome.PENDING)
                self.assertTrue(all(not query.assumptions for query, _ in backend.calls))

    def test_invalid_contract_is_rejected_without_treating_it_as_a_cex(self):
        backend = SimulatedBackend(
            (Verdict.CEX, WITNESS), (Verdict.UNSAT, None),
            (Verdict.INVALID, None), (Verdict.PENDING, None),
        )
        requests = []

        def provider(request):
            requests.append(request)
            return RIGHT if request.rejected else Candidate("unparseable")

        result = run_flow("P_EQ", backend, provider)
        self.assertEqual(result.outcome, Outcome.PENDING)
        self.assertEqual(result.reason, "provider_pending")
        self.assertEqual(requests[1].rejected[0].check.verdict, Verdict.INVALID)
        self.assertEqual(result.accepted, ())

    def test_wrong_helper_location_cannot_prove_retry(self):
        for field in ("model", "environment", "reset", "scope"):
            with self.subTest(field=field):
                def drift(query, context):
                    return replace(context, **{field: "changed"}) if query.helper else context

                backend = SimulatedBackend((Verdict.PENDING, None), drift=drift)
                result = run_flow("P_EQ", backend, lambda _: RIGHT, helper_provider=lambda _: HELPER)
                self.assertEqual(result.outcome, Outcome.PENDING)
                self.assertEqual(len(backend.calls), 1)

    def test_backend_cannot_return_proof_of_different_bridge_goal(self):
        def received(query, context):
            return replace(context, target="different") if query.scope is Scope.BRIDGE else context

        backend = SimulatedBackend(
            (Verdict.CEX, WITNESS), (Verdict.UNSAT, None),
            (Verdict.PROVED, None), (Verdict.PROVED, None), received=received,
        )
        result = run_flow("P_EQ", backend, lambda _: RIGHT)
        self.assertEqual((result.outcome, result.reason), (Outcome.PENDING, "bridge_pending"))
        self.assertEqual(result.transitions[-1].check.verdict, Verdict.CONTEXT_MISMATCH)
        self.assertEqual(result.accepted, ())

    def test_replay_cannot_change_baseline_environment_or_reset(self):
        for field in ("environment", "reset"):
            with self.subTest(field=field):
                def drift(query, context):
                    return replace(context, **{field: "changed"}) if query.scope is Scope.REPLAY else context

                backend = SimulatedBackend((Verdict.CEX, WITNESS), drift=drift)
                result = run_flow("P_EQ", backend, lambda _: self.fail("Unexpected candidate"))
                self.assertEqual((result.outcome, result.reason), (Outcome.PENDING, "replay_pending"))
                self.assertEqual(len(backend.calls), 1)

    def test_accepted_contract_cannot_be_reused_after_consumer_context_changes(self):
        def drift(query, context):
            if query.scope is Scope.CONSUMER and query.assumptions:
                return replace(context, model="changed")
            return context

        backend = SimulatedBackend(
            (Verdict.CEX, WITNESS), (Verdict.UNSAT, None),
            (Verdict.PROVED, None), (Verdict.PROVED, None), drift=drift,
        )
        result = run_flow("P_EQ", backend, lambda _: RIGHT)
        self.assertEqual(result.outcome, Outcome.PENDING)
        self.assertEqual(result.transitions[-1].check.verdict, Verdict.CONTEXT_MISMATCH)
        self.assertEqual(len(backend.calls), 4)

    def test_missing_witness_and_exhausted_budgets_remain_pending(self):
        backend = SimulatedBackend((Verdict.CEX, None))
        result = run_flow("P_EQ", backend, lambda _: self.fail("Unexpected contract"))
        self.assertEqual(result.reason, "missing_local_witness")
        backend = SimulatedBackend((Verdict.CEX, WITNESS))
        result = run_flow("P_EQ", backend, lambda _: self.fail("Unexpected contract"), Limits(checks=1))
        self.assertEqual(result.reason, "check_limit")
        backend = SimulatedBackend((Verdict.CEX, WITNESS), (Verdict.UNSAT, None), (Verdict.CEX, None))
        result = run_flow("P_EQ", backend, lambda _: WRONG, Limits(candidates=2))
        self.assertEqual(result.reason, "candidate_limit")
        self.assertTrue(any(step.action == "duplicate_contract" for step in result.transitions))
        self.assertEqual(result.outcome, Outcome.PENDING)
