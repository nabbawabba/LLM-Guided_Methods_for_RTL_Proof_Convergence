from dataclasses import replace
from pathlib import Path
import unittest

from civ.contract_flow import Candidate, Check, Outcome, Query, Scope, Support, Verdict, run_flow
from civ.facts import ProofContext
from civ.structural_transfer import BASE_ENVIRONMENT, MAPPING, RESET, expression, mint_transfer, sha
from examples.m1_native.run_m1 import NativeM1Backend, PROFILES
from test_contract_flow import RIGHT, WITNESS, SimulatedBackend


ROOT = Path(__file__).resolve().parent.parent
ENV = BASE_ENVIRONMENT + ":setup-sha256:" + "1" * 64


def verified_context(template, goal="P_EQ", source_name="shared_input.sv"):
    directory = ROOT / "examples" / template
    source = (directory / source_name).read_bytes()
    loader = (directory / "fixture.tcl").read_bytes()
    base = "sha256:" + sha(source)
    candidate = "FLOW_TARGET_" + sha(RIGHT.expression.encode())
    provider = ProofContext(base + ":provider_pair", ENV, RESET, MAPPING + ":provider_pair", candidate)
    consumer = ProofContext(
        base + ":local_cut", ENV, RESET, MAPPING + ":local_cut", "local_cut.check_targets." + goal,
    )
    return source, loader, provider, consumer


class StructuralTransferTests(unittest.TestCase):
    def inputs(self, directory="m1_native"):
        source, loader, provider, consumer = verified_context(directory)
        return {
            "template": "sequential-provider-pair" if directory == "m1_native" else "stateless-provider-pair",
            "source": source, "loader": loader, "consumer": consumer,
            "query": Query(Scope.PROVIDER, "P_EQ", RIGHT),
            "proof": Check(Verdict.PROVED, "provider-run", provider),
        }

    def test_only_the_exact_reviewed_source_and_loader_are_accepted(self):
        for directory in ("m1_native", "contracts"):
            self.assertIsNotNone(mint_transfer(**self.inputs(directory)))
        args = self.inputs()
        source = args["source"]
        for before, after in (
            (b"original_providers(clk", b"original_providers(~clk"),
            (b"original_providers(clk, rst", b"original_providers(clk, !rst"),
            (b"shared, left, right);", b"shared, right, left);"),
            (b"q <= 2'd0;", b"q <= 2'd2;"),
            (b"logic [1:0] q;", b"logic [1:0] q = 2'd2;"),
            (b"provider left_provider", b"assume property (@(posedge clk) shared); provider left_provider"),
            (b"module provider_pair(", b"module provider_pair #(parameter W = 1)("),
        ):
            with self.subTest(before=before, after=after):
                changed = source.replace(before, after, 1)
                self.assertNotEqual(changed, source)
                self.assertIsNone(mint_transfer(**{**args, "source": changed}))
        self.assertIsNone(mint_transfer(**{**args, "loader": args["loader"] + b"\n"}))
        self.assertIsNone(mint_transfer(**{**args, "template": "stateless-provider-pair"}))

    def test_gray_provider_requires_full_counter_state_and_keeps_alias_private(self):
        profile = PROFILES["gray-counter"]
        source, loader, provider, consumer = verified_context("m1_native", source_name=profile.source)
        args = {
            "template": profile.transfer_template,
            "source": source, "loader": loader, "consumer": consumer,
            "query": Query(Scope.PROVIDER, "P_EQ", RIGHT),
            "proof": Check(Verdict.PROVED, "provider-run", provider),
        }
        certificate = mint_transfer(**args)
        self.assertIsNotNone(certificate)
        state = dict(certificate.projection)["provider_state"]
        for name in ("binary_count[23:0]", "gray_count[23:0]", "bad"):
            self.assertIn(name, state)
        changed = source.replace(b"gray_count <= '0;", b"gray_count <= '1;", 1)
        self.assertNotEqual(changed, source)
        self.assertIsNone(mint_transfer(**{**args, "source": changed}))

        backend = object.__new__(NativeM1Backend)
        backend.profile = profile
        candidate = Candidate(profile.private_alias)
        self.assertIn("gray_matches_binary", expression(candidate, backend.helper_names("provider_pair")))
        with self.assertRaises(ValueError):
            expression(candidate, backend.helper_names("local_cut"))
        private_contract = replace(args["query"], candidate=candidate)
        self.assertIsNone(mint_transfer(**{**args, "query": private_contract}))

    def test_mismatched_guard_environment_or_context_stays_pending(self):
        args = self.inputs()
        for field, value in (
            ("environment", ENV + ":assume"),
            ("scope", "altered-cut"),
            ("reset", "another-prefix"),
            ("target", "different-checker"),
            ("model", "another-source"),
        ):
            with self.subTest(field=field):
                affected = replace(args["consumer"], **{field: value})
                self.assertIsNone(mint_transfer(**{**args, "consumer": affected}))
        pending = replace(args["proof"], verdict=Verdict.PENDING)
        self.assertIsNone(mint_transfer(**{**args, "proof": pending}))

    def test_wrong_private_helper_context_or_self_dependency_is_rejected(self):
        args = self.inputs()
        helper = Candidate("!q_high")
        provider = args["proof"].context
        valid = Support(helper, "h-run", replace(provider, target="FLOW_TARGET_" + sha(b"!q_high")))
        for invalid in (
            replace(valid, proof_context=replace(valid.proof_context, model="another-provider")),
            replace(valid, proof_context=replace(valid.proof_context, target="another-property")),
            replace(valid, proof_run=args["proof"].run),
            replace(valid, dependencies=(valid,)),
        ):
            with self.subTest(invalid=invalid):
                query = replace(args["query"], assumptions=(invalid,))
                proof = replace(args["proof"], dependencies=(invalid,))
                self.assertIsNone(mint_transfer(**{**args, "query": query, "proof": proof}))

    def test_structural_import_preserves_exact_private_dependency_without_bridge(self):
        args = self.inputs()
        original, provider, source, loader = (
            args["consumer"], args["proof"].context, args["source"], args["loader"]
        )
        helper = Candidate("!q_high")

        class Backend(SimulatedBackend):
            def expected_context(self, query, witness=None):
                if query.scope is Scope.REPLAY:
                    return replace(original, target="replay")
                if query.scope is Scope.PROVIDER and query.helper:
                    return replace(provider, target="FLOW_TARGET_" + sha(b"!q_high"))
                return provider if query.scope is Scope.PROVIDER else original

        for corrupt in (False, True):
            backend = Backend(
                (Verdict.CEX, WITNESS), (Verdict.UNSAT, None), (Verdict.PENDING, None),
                (Verdict.PROVED, None), (Verdict.PROVED, None), (Verdict.PROVED, None),
            )

            def transfer(query, proof, consumer):
                certificate = mint_transfer(
                    template=args["template"], source=source, loader=loader,
                    query=query, proof=proof, consumer=consumer,
                )
                self.assertIsNotNone(certificate)
                return replace(certificate, private_helpers=()) if corrupt else certificate

            result = run_flow(
                "P_EQ", backend, lambda _: RIGHT, helper_provider=lambda _: helper,
                transfer_contract=transfer,
            )
            if corrupt:
                self.assertEqual((result.outcome, result.reason), (Outcome.PENDING, "transfer_pending"))
                self.assertEqual(result.accepted, ())
                continue
            self.assertEqual(result.outcome, Outcome.PROVED)
            support, = result.accepted
            self.assertEqual(support.transfer.private_helpers[0].run, "run-4")
            self.assertIsNone(support.bridge_run)
            self.assertEqual(backend.calls[-1][0].assumptions, (support,))
            self.assertNotIn(Scope.BRIDGE, [query.scope for query, _ in backend.calls])
