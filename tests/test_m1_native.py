from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock

from civ.contract_flow import Check, HelperRequest, Outcome, Query, Scope, Verdict, run_flow
from civ.facts import ProofContext
from examples.m1_native.run_m1 import NativeM1Backend, PROFILES
from test_contract_flow import HELPER, RIGHT, WITNESS, SimulatedBackend


class DiagnosticRoutingTests(unittest.TestCase):
    def test_diagnostic_keeps_actual_native_result_and_scope(self):
        backend = SimulatedBackend(
            (Verdict.CEX, WITNESS), (Verdict.UNSAT, None), (Verdict.PROVED, None),
            (Verdict.PROVED, None), (Verdict.PROVED, None), (Verdict.PROVED, None),
            (Verdict.PROVED, None),
        )
        requests = []

        def choose_helper(request):
            requests.append(request)
            return HELPER

        result = run_flow(
            "P_EQ", backend, lambda _: RIGHT, helper_provider=choose_helper,
            diagnostic_helper_scope=Scope.PROVIDER,
        )
        self.assertEqual(result.outcome, Outcome.PROVED)
        self.assertEqual(len(requests), 1)
        self.assertIs(requests[0].unresolved.verdict, Verdict.PROVED)
        self.assertIs(requests[0].query.scope, Scope.PROVIDER)
        diagnostic = [step for step in result.transitions if step.action == "helper_diagnostic"]
        self.assertEqual([row.check.run for row in diagnostic], ["run-3"])
        support = result.accepted[0]
        self.assertEqual(support.proof_run, "run-5")
        self.assertEqual(support.bridge_run, "run-6")
        self.assertEqual(support.dependencies[0].proof_run, "run-4")
        self.assertEqual(backend.calls[-1][0].assumptions, (support,))
        self.assertEqual(backend.calls[1][0].assumptions, ())

    def test_normal_route_skips_helper_after_completed_provider_proof(self):
        backend = SimulatedBackend(
            (Verdict.CEX, WITNESS), (Verdict.UNSAT, None), (Verdict.PROVED, None),
            (Verdict.PROVED, None), (Verdict.PROVED, None),
        )
        result = run_flow(
            "P_EQ", backend, lambda _: RIGHT,
            helper_provider=lambda _: self.fail("No helper needed after a native proof"),
        )
        self.assertEqual(result.outcome, Outcome.PROVED)
        self.assertFalse(result.accepted[0].dependencies)

    def test_failed_diagnostic_retry_does_not_create_helper_dependency(self):
        backend = SimulatedBackend(
            (Verdict.CEX, WITNESS), (Verdict.UNSAT, None), (Verdict.PROVED, None),
            (Verdict.PROVED, None), (Verdict.PENDING, None),
            (Verdict.PROVED, None), (Verdict.PROVED, None),
        )
        result = run_flow(
            "P_EQ", backend, lambda _: RIGHT, helper_provider=lambda _: HELPER,
            diagnostic_helper_scope=Scope.PROVIDER,
        )
        self.assertEqual(result.outcome, Outcome.PROVED)
        self.assertEqual(result.accepted[0].proof_run, "run-3")
        self.assertFalse(result.accepted[0].dependencies)


    @unittest.skipUnless(shutil.which("tclsh"), "requires Tcl to exercise generated commands")
    def test_no_trace_metadata_does_not_query_an_empty_native_id(self):
        context = ProofContext("model", "E", "reset", "provider", "FLOW_TARGET")
        query = Query(Scope.PROVIDER, "P_EQ", RIGHT)
        request = HelperRequest(query, Check(Verdict.PENDING, "last-initialized", context))
        with tempfile.TemporaryDirectory() as temporary:
            backend = object.__new__(NativeM1Backend)
            backend.profile = PROFILES["gray-counter"]
            backend.output = Path(temporary)
            backend.expected_context = Mock(return_value=context)
            backend.query_commands = Mock(return_value=[])

            def simulate_native(top, commands, checked, actual):
                self.assertEqual((top, checked, actual), ("provider_pair", query, context))
                stub = [
                    "namespace eval civ {}",
                    "proc civ::limits {} {}",
                    "proc civ::record {target kind reason} {puts {recorded zero-trace result}}",
                    "proc prove {args} {return {num_sst_traces 0}}",
                    "proc get_property_info {args} {return [list {}]}",
                    "proc get_trace_info {id} {error {unexpected trace lookup}}",
                ]
                path = backend.output / "zero-trace.tcl"
                path.write_text("\n".join(stub + commands))
                result = subprocess.run(["tclsh", str(path)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), "recorded zero-trace result")
                return {"outcome": "completed", "returncode": 0, "events": [],
                        "run_dir": temporary, "run_id": "mock-zero-trace"}

            backend.launch = Mock(side_effect=simulate_native)
            self.assertIsNone(backend.induction_request(request))
            self.assertEqual(backend.launch.call_count, 1)
