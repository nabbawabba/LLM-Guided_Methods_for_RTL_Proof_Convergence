from dataclasses import replace
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from civ.codex_provider import candidate_schema, read_request, render_prompt
from civ.contract_candidates import PORTS, ExchangeContracts, build_request, interface_predicate
from civ.contract_flow import (
    Candidate, Check, ContractRequest, Limits, Outcome, Query, Scope, Support, Verdict,
    Witness, run_flow,
)
from civ.exchange import Mailbox
from civ.generation import (
    CONTRACT_CANDIDATES, CONTRACT_EXPRESSION, CONTRACT_PORTS, HELPER_CANDIDATES,
    Candidate as Proposal, FixtureProvider, GenerationRequest, GenerationResult, digest,
    json_bytes, parse_candidate, validate_response,
)
from civ.structural_transfer import expression as native_interface

from test_contract_flow import RIGHT, SimulatedBackend
from test_contracts import VCD


CONTEXT_FIELDS = ("sources", "target", "environment", "clock", "reset", "trace")
PRIVATE_HELPER = {
    "id": "h_private", "expression": "tag && history", "signals": ["tag", "history"],
    "rationale": "Private consumer state relation.",
}


def contract(candidate_id, expression, signals):
    return {"id": candidate_id, "expression": expression, "signals": signals, "rationale": "Interface relation."}


def local_helper(backend, expression, run="run-h", goal="P_EQ"):
    """A receipt shaped like one the flow returns for a proved consumer-local helper."""
    helper = Query(Scope.CONSUMER, goal, Candidate(expression), helper=True)
    return Support(Candidate(expression), run, backend.expected_context(helper))


def imported_contract(backend, candidate=RIGHT, goal="P_EQ"):
    """A receipt shaped like one the flow accepts after provider and bridge discharge."""
    return Support(
        candidate, "run-c", backend.expected_context(Query(Scope.PROVIDER, goal, candidate)),
        bridge_run="run-b",
        bridge_context=backend.expected_context(Query(Scope.BRIDGE, goal, candidate)),
        consumer_context=backend.expected_context(Query(Scope.CONSUMER, goal)),
    )


def pinned_request(
    backend, *, accepted=(), dependencies=None, local_context=None, replay_context=None,
    goal="P_EQ",
):
    """Rebuild exactly the request the flow submits after an UNSAT connected replay."""
    dependencies = accepted if dependencies is None else dependencies
    consumer = Query(Scope.CONSUMER, goal, assumptions=dependencies)
    local = Check(
        Verdict.CEX, str(backend.local),
        local_context or backend.expected_context(consumer),
        backend.witness, dependencies=dependencies,
    )
    replay = Check(
        Verdict.UNSAT, "replay-run",
        replay_context or backend.expected_context(Query(Scope.REPLAY, goal), backend.witness),
    )
    return ContractRequest(goal, backend.witness, replay, accepted, (), local=local)


def admission(root):
    return json.loads(next(Path(root).glob("contract-generation-*/admission.json")).read_bytes())


class ScriptedGenerator:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.requests = []

    def generate(self, request):
        self.requests.append(request)
        response = {"candidates": [next(self.responses)]}
        return FixtureProvider(json.dumps(response).encode()).generate(request)


class UnvalidatedGenerator:
    """A provider whose own candidate validation is absent, to test the adapter gate."""

    def __init__(self, *candidates):
        self.candidates = candidates

    def generate(self, request):
        return GenerationResult(
            request, b'{"candidates": []}', "stub-backend", 0.0, "generated",
            candidates=self.candidates,
        )


class FixtureBackend(SimulatedBackend):
    def __init__(self, directory, *results):
        super().__init__(*results)
        self.output = directory
        self.transfer_template = "stateless-provider-pair"
        self.snapshots = {}
        for name in ("shared_input.sv", "fixture.tcl"):
            path = directory / name
            path.write_text(f"fixture mock: {name}\n")
            self.snapshots[path] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.local = directory / "local-run"
        self.local.mkdir()
        self.wave = self.local / "local.vcd"
        self.wave.write_text(VCD)
        self.witness = Witness(str(self.wave), 2, hashlib.sha256(self.wave.read_bytes()).hexdigest())
        self.intact = True

    def _next(self, query, witness=None):
        check = super()._next(query, witness)
        if check.verdict is Verdict.CEX and query.scope is Scope.CONSUMER:
            return replace(check, run=str(self.local), witness=self.witness)
        return check

    def inputs_intact(self):
        return self.intact

    def require_transfer_template(self):
        if not self.intact:
            raise ValueError("Changed projection template")

    def repin(self, name, text):
        path = self.output / name
        path.write_text(text)
        self.snapshots[path] = hashlib.sha256(path.read_bytes()).hexdigest()


class ContractCandidateTests(unittest.TestCase):
    def package(self, task=CONTRACT_CANDIDATES):
        return GenerationRequest.create(
            instructions="Candidate only.", max_candidates=1, task=task,
            context={key: {} for key in CONTEXT_FIELDS},
        )

    def test_wire_task_controls_schema_prompt_and_interface_validation(self):
        request = self.package()
        self.assertEqual(read_request(request.payload), request)
        schema = candidate_schema(request.max_candidates, request.task)
        fields = schema["properties"]["candidates"]["items"]["properties"]
        self.assertEqual(fields["id"]["pattern"], "^c_[A-Za-z0-9_]+$")
        self.assertEqual(fields["signals"]["items"]["enum"], ["left", "right"])
        self.assertIn(b"scalar left and right", render_prompt(request))
        self.assertIn(b"including $onehot0", render_prompt(self.package(HELPER_CANDIDATES)))
        valid = contract("c_equal", "left == right", ["left", "right"])
        ports = "must reference only the declared left/right ports"
        for candidate, expected, reason in (
            (valid, "generated", None),
            ({**valid, "id": "h_equal"}, "invalid_response", "must start with c_"),
            ({**valid, "expression": "left == q"}, "invalid_response", ports),
            ({**valid, "signals": ["left", "right", "q"]}, "invalid_response", ports),
            ({**valid, "signals": ["left"]}, "invalid_response", ports),
        ):
            with self.subTest(candidate=candidate):
                response = json.dumps({"candidates": [candidate]}).encode()
                result = FixtureProvider(response).generate(request)
                self.assertEqual(result.outcome, expected)
                if reason is not None:
                    self.assertIn(reason, result.error)
        self.assertEqual(read_request(self.package(HELPER_CANDIDATES).payload).task, HELPER_CANDIDATES)

    def test_contract_grammar_equals_the_native_interface_admission(self):
        """Response validation and the native cut admission must accept the same strings."""
        self.assertEqual(PORTS, set(CONTRACT_PORTS))
        self.assertEqual(PORTS, {"left", "right"})
        admitted = {
            "left": "rst || (left)",
            "!right": "rst || (!right)",
            "left == right": "rst || (left == right)",
            "!left != right": "rst || (!left != right)",
            "left && right": "rst || (left && right)",
            "left || !right": "rst || (left || !right)",
        }
        refused = (
            "", " ", "left ", " left", "tag", "left == tag", "left==right", "lefty", "LEFT",
            "!!left", "left  == right", "(left)", "left ^ right", "left == 1'b0",
            "left == right && left", "left == !right == left", "left == right\n",
            "left == right;", "rst || (left == right)",
        )
        for text in tuple(admitted) + refused:
            with self.subTest(expression=text):
                candidate = Candidate(text)
                accepted = text in admitted
                if accepted:
                    # The reviewed names set is the one the adapter actually passes.
                    self.assertEqual(native_interface(candidate, PORTS), admitted[text])
                    self.assertEqual(interface_predicate(candidate), admitted[text])
                else:
                    with self.assertRaisesRegex(ValueError, "one-cycle Boolean expression"):
                        native_interface(candidate, PORTS)
                    with self.assertRaisesRegex(ValueError, "one-cycle Boolean expression"):
                        interface_predicate(candidate)
                self.assertEqual(CONTRACT_EXPRESSION.fullmatch(text) is not None, accepted)

    def test_unsupported_task_is_rejected_as_a_validation_error(self):
        batch = json_bytes({"candidates": []})
        record = contract("c_equal", "left", ["left"])
        unsupported = "Unsupported candidate task"
        # Controls: the same record and budget are accepted under the supported task.
        self.assertEqual(parse_candidate(record, task=CONTRACT_CANDIDATES).id, "c_equal")
        self.assertEqual(candidate_schema(1, CONTRACT_CANDIDATES)["required"], ["candidates"])
        self.assertEqual(validate_response(self.package(), batch)["candidates"], ())
        with self.assertRaisesRegex(ValueError, unsupported):
            parse_candidate(record, task="interface_contracts")
        with self.assertRaisesRegex(ValueError, unsupported):
            candidate_schema(1, "interface_contracts")
        with self.assertRaisesRegex(ValueError, unsupported):
            GenerationRequest.create(
                instructions="x", context={key: {} for key in CONTEXT_FIELDS},
                task="interface_contracts",
            )
        for mislabeled, expected in (
            (GenerationRequest(self.package().payload, 1, "interface_contracts"), unsupported),
            (GenerationRequest(self.package().payload, 1, None), unsupported),
            (GenerationRequest(self.package().payload, 0, CONTRACT_CANDIDATES), "max_candidates"),
        ):
            with self.subTest(task=mislabeled.task, budget=mislabeled.max_candidates):
                with self.assertRaisesRegex(ValueError, expected):
                    validate_response(mislabeled, batch)
                result = FixtureProvider(batch).generate(mislabeled)
                self.assertEqual(result.outcome, "invalid_response")
                self.assertRegex(result.error, expected)

    def test_relabeled_helper_payload_cannot_pose_as_a_contract_request(self):
        helper = self.package(HELPER_CANDIDATES)
        relabeled = GenerationRequest(helper.payload, helper.max_candidates, CONTRACT_CANDIDATES)
        self.assertEqual(read_request(relabeled.payload).task, HELPER_CANDIDATES)
        # Only the task differs, so the mailbox rejection below cannot be a budget mismatch.
        self.assertEqual(read_request(relabeled.payload).max_candidates, relabeled.max_candidates)
        batch = json_bytes({"candidates": [PRIVATE_HELPER]})
        control = FixtureProvider(batch).generate(helper)
        self.assertEqual((control.outcome, control.candidates[0].id), ("generated", "h_private"))
        refused = FixtureProvider(batch).generate(relabeled)
        self.assertEqual(refused.outcome, "invalid_response")
        self.assertIn("must start with c_", refused.error)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "task differs"):
                Mailbox(Path(tmp)).create(relabeled, "test", 10)

    def test_mailbox_rejects_in_memory_task_mismatch(self):
        request = self.package()
        mislabeled = GenerationRequest(request.payload, request.max_candidates)
        with tempfile.TemporaryDirectory() as tmp:
            box = Mailbox(Path(tmp))
            with self.assertRaisesRegex(ValueError, "task differs"):
                box.create(mislabeled, "test", 10)

    def test_pinned_request_binds_accepted_support_and_the_local_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = FixtureBackend(Path(tmp))
            evidence = Path(tmp) / "evidence"
            evidence.mkdir()
            consumer = backend.expected_context(Query(Scope.CONSUMER, "P_EQ"))
            imported = imported_contract(backend)
            package = build_request(backend, pinned_request(backend, accepted=(imported,)), evidence)
            context = json.loads(package.payload)["context"]
            self.assertEqual((package.task, package.max_candidates), (CONTRACT_CANDIDATES, 1))
            self.assertEqual(context["accepted"][0]["candidate"]["expression"], "left == right")
            self.assertEqual(context["cut"]["interface_ports"], ["left", "right"])
            self.assertEqual(len(context["trace"]["samples"]), 2)
            self.assertEqual(context["source_sha256"].keys(), {"shared_input.sv", "fixture.tcl"})
            self.assertEqual(context["source_sha256"]["shared_input.sv"],
                             backend.snapshots[backend.output / "shared_input.sv"])
            self.assertEqual(context["trace"]["receipt"]["witness"]["sha256"], backend.witness.sha256)
            self.assertEqual(context["trace"]["vcd"], VCD)
            self.assertEqual(context["connected_replay"]["receipt"]["verdict"], "unsat")
            # Control for the rejection cases below: the unmodified request still builds.
            plain = json.loads(build_request(backend, pinned_request(backend), evidence).payload)
            self.assertEqual(plain["context"]["accepted"], [])

            unbound = replace(imported, consumer_context=None)
            undischarged = replace(imported, bridge_run=None, bridge_context=None)
            private = replace(imported, candidate=Candidate("tag && history"))
            replayed = backend.expected_context(Query(Scope.REPLAY, "P_EQ"), backend.witness)
            cases = (
                ("not an interface contract", pinned_request(backend, accepted=(private,))),
                ("not a discharged interface contract",
                 pinned_request(backend, accepted=(undischarged,))),
                ("not imported into this consumer context", pinned_request(backend, accepted=(unbound,))),
                ("not the exact prefix of the failing local check",
                 replace(pinned_request(backend), accepted=(imported,))),
                ("replay did not use the original environment and reset",
                 pinned_request(backend, replay_context=replace(replayed, environment="relaxed E"))),
                ("replay did not use the original environment and reset",
                 pinned_request(backend, replay_context=replace(replayed, reset="no reset"))),
                ("do not match the pinned fixture query",
                 pinned_request(backend, local_context=replace(consumer, model="changed cut model"))),
                ("Pinned fixture input changed", pinned_request(backend)),
            )
            for case, (reason, request) in enumerate(cases):
                with self.subTest(case=case, reason=reason):
                    if reason == "Pinned fixture input changed":
                        (backend.output / "shared_input.sv").write_text("edited after the snapshot\n")
                    with self.assertRaisesRegex(ValueError, reason):
                        build_request(backend, request, evidence)

    def test_active_consumer_helper_is_packaged_apart_from_accepted_contracts(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = FixtureBackend(Path(tmp))
            evidence = Path(tmp) / "evidence"
            evidence.mkdir()
            imported = imported_contract(backend)
            helper = local_helper(backend, "tag && history")
            package = build_request(backend, pinned_request(
                backend, accepted=(imported,), dependencies=(imported, helper),
            ), evidence)
            context = json.loads(package.payload)["context"]
            self.assertEqual([support["candidate"]["expression"] for support in context["accepted"]],
                             ["left == right"])
            active, = context["active_local_helpers"]
            self.assertEqual(active["expression"], "tag && history")
            self.assertEqual(active["proof_run"], "run-h")
            self.assertEqual(active["proof_context"]["target"], "tag && history")
            self.assertEqual((active["vocabulary"], active["exportable"]), ("consumer_local", False))
            self.assertIn("not an exportable guarantee", json.loads(package.payload)["instructions"])
            # The private helper is never described in the exported-contract shape.
            self.assertNotIn("tag && history",
                             [support["candidate"]["expression"] for support in context["accepted"]])

    def test_active_helper_receipts_must_bind_this_local_obligation(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = FixtureBackend(Path(tmp))
            evidence = Path(tmp) / "evidence"
            evidence.mkdir()
            consumer = backend.expected_context(Query(Scope.CONSUMER, "P_EQ"))
            proved = local_helper(backend, "tag && history")
            shape = "Active local support must be an independently proved private helper"
            binding = "Active local helper was not proved in this consumer proof context"
            foreign = Support(
                Candidate("tag && history"), "run-h",
                backend.expected_context(Query(Scope.PROVIDER, "P_EQ", Candidate("tag && history"),
                                               helper=True)),
            )
            cases = (
                ("unproved empty run", replace(proved, proof_run=""), shape),
                ("imported shape", replace(proved, consumer_context=consumer), shape),
                ("bridged shape", replace(proved, bridge_run="run-b"), shape),
                ("unresolved dependency", replace(proved, dependencies=(proved,)), shape),
                ("foreign scope", foreign, binding),
                ("mismatched target",
                 replace(proved, proof_context=replace(proved.proof_context, target="other")), binding),
                ("mismatched reset",
                 replace(proved, proof_context=replace(proved.proof_context, reset="other")), binding),
            )
            for label, support, reason in cases:
                with self.subTest(case=label):
                    with self.assertRaisesRegex(ValueError, reason):
                        build_request(backend, pinned_request(backend, dependencies=(support,)), evidence)

    def test_m1_consumer_helper_route_reaches_contract_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = FixtureBackend(
                Path(tmp), (Verdict.PENDING, None), (Verdict.PROVED, None), (Verdict.CEX, None),
                (Verdict.UNSAT, None), (Verdict.PROVED, None), (Verdict.PROVED, None),
                (Verdict.PROVED, None),
            )
            private = Candidate("tag && history")
            generator = ScriptedGenerator([contract("c_equal", "left == right", ["left", "right"])])
            result = run_flow(
                "P_EQ", backend, ExchangeContracts(backend, generator), Limits(helpers=1),
                helper_provider=lambda _: private,
            )
            self.assertEqual(result.outcome, Outcome.PROVED)
            context = json.loads(generator.requests[0].payload)["context"]
            self.assertEqual(context["accepted"], [])
            self.assertEqual([item["expression"] for item in context["active_local_helpers"]],
                             ["tag && history"])
            self.assertEqual(context["trace"]["receipt"]["dependencies"][0]["proof_run"], "run-2")
            scopes = [query.scope for query, _ in backend.calls]
            self.assertEqual(scopes, [Scope.CONSUMER, Scope.CONSUMER, Scope.CONSUMER, Scope.REPLAY,
                                      Scope.PROVIDER, Scope.BRIDGE, Scope.CONSUMER])
            # The private helper reaches neither the replay nor the provider obligation.
            self.assertEqual(backend.calls[3][0].assumptions, ())
            self.assertEqual(backend.calls[4][0].assumptions, ())
            imported, = result.accepted
            self.assertEqual((imported.candidate, imported.dependencies), (RIGHT, ()))
            self.assertEqual([support.candidate for support in backend.calls[6][0].assumptions], [RIGHT])

    def test_changed_or_missing_witness_refuses_before_any_generation(self):
        for action, reason in (("unlink", "local.vcd"), ("rewrite", "missing, changed, or oversized")):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as tmp:
                backend = FixtureBackend(Path(tmp))
                request = pinned_request(backend)
                if action == "unlink":
                    backend.wave.unlink()
                else:
                    backend.wave.write_text(VCD.replace("1d", "0d"))
                generator = ScriptedGenerator([])
                self.assertIsNone(ExchangeContracts(backend, generator)(request))
                self.assertEqual(generator.requests, [])
                record = admission(tmp)
                self.assertEqual(record["outcome"], "request_rejected")
                self.assertIn(reason, record["reason"])
                self.assertEqual(list(Path(tmp).glob("contract-generation-*/generation")), [])

    def test_adapter_regates_non_interface_candidates_returned_by_a_provider(self):
        for proposal, reason in (
            (Proposal("c_private", "tag && history", "r", ("tag", "history")),
             "names signals outside the cut interface"),
            (Proposal("c_parens", "(left)", "r", ("left",)), "one-cycle Boolean expression"),
            (Proposal("h_relabeled", "left == right", "r", ("left", "right")),
             "not an interface contract proposal"),
        ):
            with self.subTest(candidate=proposal.id), tempfile.TemporaryDirectory() as tmp:
                backend = FixtureBackend(Path(tmp))
                provider = ExchangeContracts(backend, UnvalidatedGenerator(proposal))
                self.assertIsNone(provider(pinned_request(backend)))
                record = admission(tmp)
                self.assertEqual(record["outcome"], "candidate_rejected")
                self.assertIn(reason, record["reason"])
                self.assertTrue(next(Path(tmp).glob("contract-generation-*/generation/response.raw")).is_file())

    def test_inputs_changed_during_generation_block_admission(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = FixtureBackend(Path(tmp))
            valid = contract("c_equal", "left == right", ["left", "right"])

            class Mutating:
                def generate(self, request):
                    backend.intact = False
                    return FixtureProvider(json_bytes({"candidates": [valid]})).generate(request)

            self.assertIsNone(ExchangeContracts(backend, Mutating())(pinned_request(backend)))
            record = admission(tmp)
            self.assertEqual(record["outcome"], "candidate_rejected")
            self.assertIn("Pinned proof inputs changed", record["reason"])

    def test_mailbox_transport_preserves_the_task_and_both_context_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = FixtureBackend(Path(tmp))
            evidence = Path(tmp) / "evidence"
            evidence.mkdir()
            workspace = Path(tmp) / "workspace"
            workspace.mkdir()
            package = build_request(backend, pinned_request(backend), evidence)
            context = json.loads(package.payload)["context"]
            box = Mailbox(workspace)
            job, record = box.create(package, "contract-owner", 10)
            self.assertEqual(record["proof_context_sha256"], context["context_sha256"])
            self.assertEqual(record["context_sha256"], digest(json_bytes(context)))
            self.assertNotEqual(record["context_sha256"], record["proof_context_sha256"])
            fetched = box.request(job, box.pending(job))
            self.assertEqual(fetched, package)
            self.assertEqual(fetched.task, CONTRACT_CANDIDATES)
            backend.repin("shared_input.sv", "fixture mock: revised RTL\n")
            revised = json.loads(build_request(backend, pinned_request(backend), evidence).payload)
            self.assertNotEqual(revised["context"]["context_sha256"], context["context_sha256"])

    def test_exchange_refines_after_provider_cex_and_never_imports_rejected_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = FixtureBackend(
                Path(tmp), (Verdict.CEX, None), (Verdict.UNSAT, None),
                (Verdict.CEX, None), (Verdict.PROVED, None),
                (Verdict.PROVED, None), (Verdict.PROVED, None),
            )
            generator = ScriptedGenerator([
                contract("c_wrong", "!right", ["right"]),
                contract("c_equal", "left == right", ["left", "right"]),
            ])
            result = run_flow("P_EQ", backend, ExchangeContracts(backend, generator), Limits(helpers=0))
            self.assertEqual(result.outcome, Outcome.PROVED)
            self.assertEqual(len(generator.requests), 2)
            first, second = [json.loads(req.payload)["context"] for req in generator.requests]
            self.assertEqual(first["trace"]["vcd"], VCD)
            self.assertEqual(first["trace"]["kind"], "initialized_local_cex")
            self.assertEqual(first["connected_replay"]["receipt"]["verdict"], "unsat")
            self.assertIn("check_targets.bad_eq", first["connected_replay"]["cover"])
            self.assertEqual(second["rejected"][0]["query"]["candidate"]["expression"], "!right")
            self.assertEqual(second["rejected"][0]["check"]["verdict"], "cex")
            self.assertEqual(result.accepted[0].candidate, RIGHT)
            self.assertEqual(len(list(Path(tmp).glob("contract-generation-*/generation/request.json"))), 2)

    def test_rejected_candidates_accumulate_as_feedback_and_are_never_assumed(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = FixtureBackend(
                Path(tmp), (Verdict.CEX, None), (Verdict.UNSAT, None),
                (Verdict.CEX, None), (Verdict.INVALID, None), (Verdict.PROVED, None),
                (Verdict.PROVED, None), (Verdict.PROVED, None),
            )
            generator = ScriptedGenerator([
                contract("c_wrong", "!right", ["right"]),
                contract("c_opposite", "left != right", ["left", "right"]),
                contract("c_equal", "left == right", ["left", "right"]),
            ])
            result = run_flow(
                "P_EQ", backend, ExchangeContracts(backend, generator), Limits(candidates=3, helpers=0),
            )
            self.assertEqual(result.outcome, Outcome.PROVED)
            feedback = [
                [step["query"]["candidate"]["expression"] for step in json.loads(req.payload)["context"]["rejected"]]
                for req in generator.requests
            ]
            self.assertEqual(feedback, [[], ["!right"], ["!right", "left != right"]])
            verdicts = [
                step["check"]["verdict"]
                for step in json.loads(generator.requests[2].payload)["context"]["rejected"]
            ]
            self.assertEqual(verdicts, ["cex", "invalid"])
            assumed = {
                support.candidate.expression for query, _ in backend.calls
                for support in query.assumptions
            }
            self.assertEqual(assumed, {"left == right"})
            self.assertEqual([support.candidate for support in result.accepted], [RIGHT])
            self.assertEqual(
                [step.action for step in result.transitions].count("contract_rejected"), 2,
            )
            # Every proposal was admitted as a candidate only; refutation happened in the
            # provider check, and no refuted expression became an assumption.
            self.assertEqual(sorted(
                json.loads(path.read_bytes())["outcome"]
                for path in Path(tmp).glob("contract-generation-*/admission.json")
            ), ["candidate_only"] * 3)

    def test_stale_witness_and_non_unsat_replay_never_generate(self):
        for replay in (Verdict.SAT, Verdict.UNSAT):
            with self.subTest(replay=replay), tempfile.TemporaryDirectory() as tmp:
                backend = FixtureBackend(Path(tmp), (Verdict.CEX, None), (replay, None))
                generator = ScriptedGenerator([])
                if replay is Verdict.UNSAT:
                    backend.wave.write_text("changed")
                result = run_flow("P_EQ", backend, ExchangeContracts(backend, generator))
                self.assertEqual(generator.requests, [])
                self.assertEqual(result.accepted, ())
                expected = Outcome.REFUTED if replay is Verdict.SAT else Outcome.PENDING
                self.assertEqual(result.outcome, expected)
                evidence = list(Path(tmp).glob("contract-generation-*"))
                if replay is Verdict.SAT:
                    # A covered replay refutes the target, so no contract is ever requested.
                    self.assertEqual(evidence, [])
                else:
                    self.assertEqual(len(evidence), 1)
                    self.assertIn("missing, changed, or oversized", admission(tmp)["reason"])
                    self.assertEqual(result.transitions[-1].action, "no_contract")
