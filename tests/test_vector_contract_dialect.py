"""The explicitly selected vector contract dialect, front to back.

Nothing here runs a model or a prover: the CLI is a local fake and the native
proof admission belongs to the owning flow. The tests cover the shared grammar,
the Claude adapter's schema and prompt, and one whole request → prompt → schema →
fake invocation → validated typed ``c_`` candidate path.
"""

import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import textwrap
import unittest
from unittest.mock import patch

from civ import claude_provider
from civ.generation import (
    CONTRACT_CANDIDATES, CONTRACT_PORTS, HELPER_CANDIDATES, MAX_VECTOR_EXPRESSION,
    MAX_VECTOR_SIGNALS, VECTOR_DIALECT, CommandProvider, FixtureProvider, GenerationRequest,
    contract_dialect, digest, json_bytes, parse_candidate, vector_interface, vector_tokens,
)

from test_claude_provider import CAPTURE, MODEL, SESSION_ID, answered, emit, emitted


ABSENT = object()
# Shaped exactly like the native producer's contract_interface object.
INTERFACE = {
    "namespace": "provider_group_interface_names",
    "elaborated_group_top": "m2_provider_group",
    "cut_host_top": "m2_cut_host",
    "signals": [
        {"name": "binary_count", "width": 24, "signedness": "unsigned",
         "kind": "provider_group_output_vector", "cut_boundary_net": "dut.binary_count",
         "cut_instance": "dut.b"},
        {"name": "gray_count", "width": 24, "signedness": "unsigned",
         "kind": "provider_group_output_vector", "cut_boundary_net": "dut.gray_count",
         "cut_instance": "dut.c"},
        {"name": "rst", "width": 1, "signedness": "unsigned",
         "kind": "free_primary_input", "cut_boundary_net": "rst"},
        {"name": "step", "width": 1, "signedness": "unsigned",
         "kind": "free_primary_input", "cut_boundary_net": "step"},
    ],
    "rule": "Name every contract signal exactly as this object lists it.",
    "property_namespace": {"original_target": "<embedded>::m2_connected.P",
                           "note": "A property identifier is not a signal."},
    "validation": "The tool elaborates the returned text unchanged.",
}
GRAMMAR = {
    "shape": "one single-cycle Boolean expression",
    "operators": ["==", "!=", "&&", "||", "!", "~", "^", "&", "|", ">>", "<<", "(", ")"],
    "literals": ["24'h<hex>", "24'b<bits>", "1'b0", "1'b1", "a bare shift amount from 1 to 23"],
    "sampling": "every posedge clk sample under the original reset expression",
}
NAMES = ["binary_count", "gray_count", "rst", "step"]
# A safe, non-template vector contract: the reviewed templates are different text.
SAFE = "gray_count != (binary_count << 1) || !step"
SAFE_SIGNALS = ["binary_count", "gray_count", "step"]
# A guarded, conjunctive candidate: legitimate candidate structure, not a wrapper
# the tool inserts. Also not one of the reviewed native templates.
GUARDED = "rst || (step && binary_count != gray_count)"
GUARDED_SIGNALS = ["binary_count", "gray_count", "rst", "step"]
SCALAR = {"id": "c_equal", "expression": "left == right", "rationale": "ports",
          "signals": ["left", "right"]}
# The historical scalar contract wording, pinned byte for byte.
HISTORICAL_CONTRACT_PROMPT = (
    b"Propose an unproved interface contract candidate with a c_ identifier. "
    b"The only signals are scalar left and right. An atom is a signal or that "
    b"signal prefixed by !. An expression is one atom or two atoms separated "
    b"by exactly one spaced operator: ==, !=, &&, or ||. "
    b"List exactly the referenced ports in signals. No private state, clock, "
    b"reset or temporal syntax.\n"
    b"The proof flow admits an accepted expression as the reset-guarded interface "
    b"constraint rst || (expression), so write only the unguarded expression and do "
    b"not add the reset term, parentheses or any further conjunct yourself. "
    b"This narrower vocabulary is the exportable cut interface: it is not the helper "
    b"grammar, and private consumer state must not appear in it.\n\n"
)


def vector_context(*, interface=INTERFACE, dialect=VECTOR_DIALECT):
    context = {
        "sources": {"design.sv": "module m2_provider_group; endmodule"},
        "target": {"original_target": "<embedded>::m2_connected.P",
                   "original_property": "@(posedge clk) !bad"},
        "environment": {"free_primary_inputs": ["rst", "step"], "added_assumptions": "none"},
        "clock": "posedge clk",
        "reset": "positive synchronous rst; Jasper reset -expression rst",
        "trace": {"kind": "initialized_cut_counterexample", "trace_length": 3},
        "contract_grammar": GRAMMAR,
    }
    if dialect is not ABSENT:
        context["contract_dialect"] = dialect
    if interface is not ABSENT:
        context["contract_interface"] = interface
    return context


def vector_request(*, max_candidates=1, task=CONTRACT_CANDIDATES, object_task=None, **kwargs):
    request = GenerationRequest.create(
        instructions="Propose at most one unproved interface contract.",
        context=vector_context(**kwargs), max_candidates=max_candidates, task=task,
    )
    if object_task is not None:
        return GenerationRequest(request.payload, max_candidates, object_task)
    return request


def scalar_request(max_candidates=1):
    """The historical contract request: no dialect discriminator at all."""
    return GenerationRequest.create(
        instructions="Propose one interface contract.",
        context={"sources": {}, "target": {}, "environment": {}, "clock": "posedge clk",
                 "reset": "rst", "trace": {}},
        max_candidates=max_candidates, task=CONTRACT_CANDIDATES,
    )


def candidate(expression, signals, candidate_id="c_vector"):
    return {"id": candidate_id, "expression": expression, "rationale": "Interface relation.",
            "signals": list(signals)}


def batch(*candidates):
    return json_bytes({"candidates": list(candidates)})


def run_adapter(body, request, *, timeout=3, model=MODEL, session=SESSION_ID):
    """Run the real adapter over a local fake CLI; no model is contacted."""
    with TemporaryDirectory() as work:
        root = Path(work)
        fake = root / "fake-claude"
        fake.write_text("#!/usr/bin/env python3\n" + textwrap.dedent(body), encoding="utf-8")
        fake.chmod(0o700)
        artifacts = root / "evidence"
        argv = [
            sys.executable, "-m", "civ.claude_provider", "--claude", str(fake),
            "--model", model, "--effort", "high", "--artifact-dir", str(artifacts),
            "--timeout", str(timeout), "--session-id", session,
        ]
        module_root = str(Path(__file__).resolve().parent.parent / "src")
        with patch.dict(os.environ, {"PYTHONPATH": module_root}):
            result = CommandProvider(
                argv, backend_id="test-claude-adapter", timeout=timeout + 3,
            ).generate(request)
        evidence = {}
        if artifacts.is_dir():
            evidence = {path.name: path.read_bytes() for path in artifacts.iterdir()}
        captured = root / "argv.json"
        cli_argv = json.loads(captured.read_bytes()) if captured.exists() else None
        prompt = root / "prompt.txt"
        return result, evidence, cli_argv, prompt.read_text() if prompt.exists() else None


class InterfaceMetadataTests(unittest.TestCase):
    def test_declared_interface_is_validated_and_fingerprinted(self):
        interface = vector_interface(INTERFACE)
        self.assertEqual(interface.dialect, VECTOR_DIALECT)
        self.assertEqual(list(interface.names), NAMES)
        self.assertEqual(interface.widths, (1, 24))
        self.assertEqual(interface.max_shift, 23)
        self.assertEqual(interface.elaborated_group_top, "m2_provider_group")
        self.assertEqual(interface.cut_host_top, "m2_cut_host")
        self.assertEqual(interface.fingerprint, digest(json_bytes(INTERFACE)))

    def test_interface_size_limit_is_sixty_four(self):
        self.assertEqual(MAX_VECTOR_SIGNALS, 64)
        scalar = INTERFACE["signals"][2]
        for count in (46, 64):
            with self.subTest(count=count):
                interface = vector_interface(dict(INTERFACE, signals=[
                    dict(scalar, name=f"port_{index}") for index in range(count)]))
                self.assertEqual(len(interface.names), count)
        with self.assertRaisesRegex(ValueError, "1 to 64 signals"):
            vector_interface(dict(INTERFACE, signals=[
                dict(scalar, name=f"port_{index}") for index in range(65)]))

    def test_malformed_interface_metadata_is_refused(self):
        def changed(**fields):
            return dict(INTERFACE, **fields)

        def signals(*entries):
            return changed(signals=list(entries))

        vector = INTERFACE["signals"][0]
        scalar = INTERFACE["signals"][2]
        cases = {
            "not_an_object": ("needs", []),
            "missing_top": ("nonempty cut_host_top", changed(cut_host_top="")),
            "absent_top": ("needs", {key: value for key, value in INTERFACE.items()
                                     if key != "elaborated_group_top"}),
            "wrong_namespace": ("namespace", changed(namespace="free_names")),
            "no_signals": ("1 to", signals()),
            "too_many_signals": ("1 to", changed(signals=[
                dict(scalar, name=f"free_{index}") for index in range(MAX_VECTOR_SIGNALS + 1)
            ])),
            "duplicate_names": ("unique", signals(vector, dict(vector))),
            "hierarchical_name": ("plain interface name",
                                  signals(dict(vector, name="dut.binary_count"))),
            "property_name": ("plain interface name",
                              signals(dict(vector, name="<embedded>::m2_connected.P"))),
            "zero_width": ("positive integer", signals(dict(vector, width=0))),
            "text_width": ("positive integer", signals(dict(vector, width="24"))),
            "boolean_width": ("positive integer", signals(dict(vector, width=True))),
            "huge_width": ("positive integer", signals(dict(vector, width=4096))),
            "signed": ("unsupported interface metadata",
                       signals(dict(vector, signedness="signed"))),
            "missing_field": ("needs exactly", signals(
                {key: value for key, value in vector.items() if key != "cut_boundary_net"})),
            "extra_field": ("needs exactly", signals(dict(vector, provenance="guessed"))),
            "empty_kind": ("nonempty text", signals(dict(vector, kind=" "))),
            "empty_instance": ("nonempty text", signals(dict(vector, cut_instance=""))),
            "signal_not_an_object": ("needs exactly", signals("binary_count")),
        }
        for name, (expected, interface) in cases.items():
            with self.subTest(case=name):
                with self.assertRaisesRegex(ValueError, expected):
                    vector_interface(interface)


class DialectSelectionTests(unittest.TestCase):
    def test_declared_dialect_binds_the_request_interface(self):
        interface = contract_dialect(vector_request())
        self.assertIsNotNone(interface)
        self.assertEqual(interface.fingerprint, digest(json_bytes(INTERFACE)))

    def test_absent_discriminator_keeps_the_historical_grammar(self):
        self.assertIsNone(contract_dialect(scalar_request()))
        helper = GenerationRequest.create(
            instructions="Propose a helper.",
            context={"sources": {}, "target": {}, "environment": {}, "clock": "clk",
                     "reset": "rst", "trace": {}},
            max_candidates=2, task=HELPER_CANDIDATES,
        )
        self.assertIsNone(contract_dialect(helper))
        # An unreadable payload never selects a dialect, so the strict grammar applies.
        self.assertIsNone(contract_dialect(GenerationRequest(b"not json", 1, CONTRACT_CANDIDATES)))

    def test_unknown_or_malformed_dialect_is_refused_without_fallback(self):
        cases = {
            "newer_dialect": ("Unsupported contract dialect", {"dialect": "vector_interface_v2"}),
            "null_dialect": ("Unsupported contract dialect", {"dialect": None}),
            "numeric_dialect": ("Unsupported contract dialect", {"dialect": 1}),
            "no_interface": ("must declare contract_interface", {"interface": ABSENT}),
            "bad_interface": ("needs", {"interface": {"namespace": "provider_group_interface_names"}}),
        }
        for name, (expected, kwargs) in cases.items():
            with self.subTest(case=name):
                request = vector_request(**kwargs)
                with self.assertRaisesRegex(ValueError, expected):
                    contract_dialect(request)
                # The same refusal reaches a caller through ordinary validation.
                result = FixtureProvider(batch()).generate(request)
                self.assertEqual(result.outcome, "invalid_response")
                self.assertRegex(result.error, expected)

    def test_task_relabeling_around_the_payload_is_refused(self):
        with self.assertRaisesRegex(ValueError, "Only a contract request may declare"):
            contract_dialect(vector_request(object_task=HELPER_CANDIDATES))
        helper_payload = GenerationRequest.create(
            instructions="Propose a helper.", context=vector_context(),
            max_candidates=1, task=HELPER_CANDIDATES,
        ).payload
        relabeled = GenerationRequest(helper_payload, 1, CONTRACT_CANDIDATES)
        with self.assertRaisesRegex(ValueError, "task differs from its payload task"):
            contract_dialect(relabeled)
        # A helper request may not borrow the contract dialect either.
        with self.assertRaisesRegex(ValueError, "Only a contract request may declare"):
            contract_dialect(GenerationRequest(helper_payload, 1, HELPER_CANDIDATES))


class VectorGrammarTests(unittest.TestCase):
    def setUp(self):
        self.interface = vector_interface(INTERFACE)

    def test_safe_single_cycle_vector_expressions_are_admitted(self):
        for expression in (
            SAFE,
            "binary_count == gray_count",
            "!(step && gray_count == 24'h800000) || rst",
            "rst == 1'b1 || step == 1'b0",
            "(binary_count ^ gray_count) != 24'b000000000000000000000000",
            "~binary_count & gray_count | 24'h0",
            "gray_count >> 23 != 1'b0 && binary_count << 1 == gray_count",
        ):
            with self.subTest(expression=expression):
                tokens = vector_tokens(expression, self.interface)
                self.assertTrue(tokens)
                self.assertTrue({token for token in tokens if token in self.interface.names})

    def test_unsafe_or_undeclared_expressions_are_refused(self):
        cases = {
            "undeclared_signal": ("outside the declared contract interface",
                                  "shadow_count == binary_count"),
            # A leading instance component is itself an undeclared name, so that is
            # the diagnostic; a dot after a declared name is an unsupported token.
            "hierarchical_name": ("Signal dut is outside the declared contract interface",
                                  "dut.gray_count == binary_count"),
            "dotted_declared_name": ("Unsupported contract token", "gray_count.bit == 1'b1"),
            "bit_select": ("Unsupported contract token", "gray_count[3] == 1'b1"),
            "part_select": ("Unsupported contract token", "gray_count[3:0] == 1'b1"),
            "arithmetic": ("Unsupported contract token", "binary_count + 1 == gray_count"),
            "conditional": ("Unsupported contract token", "step ? rst : 1'b0"),
            "tcl_bracket": ("Unsupported contract token", "[exec ls] == binary_count"),
            "undeclared_width": ("does not use a declared interface width",
                                 "32'h0 == binary_count"),
            "overflowing_literal": ("does not fit its declared width",
                                    "binary_count == 24'hFFFFFFF"),
            "decimal_base": ("Unsupported contract literal base", "binary_count == 24'd5"),
            "bad_binary_digit": ("not a valid base-b constant", "rst == 1'b2"),
            "shift_too_large": ("Shift amount 24", "binary_count >> 24 == gray_count"),
            "shift_zero": ("Shift amount 0", "binary_count >> 0 == gray_count"),
            "call": ("shared single-cycle generation grammar", "binary_count == $onehot(step)"),
            "reserved": ("shared single-cycle generation grammar", "assert step"),
            "implication": ("shared single-cycle generation grammar", "step |-> rst"),
            "comment": ("shared single-cycle generation grammar", "rst // comment"),
            "assignment": ("shared single-cycle generation grammar", "rst = 1'b1"),
            "semicolon": ("shared single-cycle generation grammar", "rst;"),
            "unbalanced_open": ("Unbalanced parentheses", "(step && rst"),
            "unbalanced_close": ("Unbalanced parentheses", "step) && rst"),
            "empty": ("nonempty text", "   "),
            "too_long": ("characters", "rst || " * 40 + "rst"),
        }
        for name, (expected, expression) in cases.items():
            with self.subTest(case=name):
                with self.assertRaisesRegex(ValueError, expected):
                    vector_tokens(expression, self.interface)
        self.assertGreater(len("rst || " * 40 + "rst"), MAX_VECTOR_EXPRESSION)

    def test_candidate_signals_must_match_the_referenced_interface_names(self):
        request = vector_request()
        good = FixtureProvider(batch(candidate(SAFE, SAFE_SIGNALS))).generate(request)
        self.assertEqual(good.outcome, "generated")
        self.assertEqual(good.candidates[0].signals, tuple(SAFE_SIGNALS))
        for name, signals in {
            "missing_signal": ["gray_count"],
            "extra_signal": SAFE_SIGNALS + ["rst"],
            "undeclared_signal": ["binary_count", "gray_count", "shadow_count"],
            "private_hierarchy": ["binary_count", "dut.gray_count", "step"],
        }.items():
            with self.subTest(case=name):
                result = FixtureProvider(batch(candidate(SAFE, signals))).generate(request)
                self.assertEqual(result.outcome, "invalid_response")
                self.assertIn("exactly the declared interface signals", result.error)

    def test_guarded_and_conjunctive_candidates_stay_admissible(self):
        """Literal elaboration restricts the tool, not the candidate's own structure."""
        request = vector_request()
        for name, expression, signals in (
            ("guarded_conjunction", GUARDED, GUARDED_SIGNALS),
            ("disjunction_of_conditions", "rst || step || binary_count == gray_count",
             GUARDED_SIGNALS),
            ("negated_conjunction", "!(step && gray_count != binary_count)",
             ["binary_count", "gray_count", "step"]),
            ("nested_parentheses", "(rst || !step) && (binary_count == gray_count)",
             GUARDED_SIGNALS),
            ("three_conditions", "rst || (step && binary_count != gray_count && gray_count != 24'h0)",
             GUARDED_SIGNALS),
        ):
            with self.subTest(case=name):
                self.assertTrue(vector_tokens(expression, vector_interface(INTERFACE)))
                result = FixtureProvider(batch(candidate(expression, signals))).generate(request)
                self.assertEqual(result.outcome, "generated", result.error)
                self.assertEqual(result.candidates[0].expression, expression)
                self.assertEqual(result.candidates[0].signals, tuple(signals))

    def test_vector_prompt_separates_the_tool_wrapper_from_candidate_structure(self):
        prompt = claude_provider.VECTOR_CONTRACT_PROMPT.decode("utf-8")
        # What the tool does: nothing. Stated without restricting the candidate.
        for stated in (
            "The tool adds nothing to that text",
            "no automatic wrapper, no inserted guard and no normalization",
            "what you return is the whole constraint that will be checked",
            "rewrites nothing",
        ):
            with self.subTest(stated=stated):
                self.assertIn(stated, prompt)
        # What the candidate may do: any structure the declared grammar allows.
        for allowed in ("negation", "parentheses", "conjunction", "disjunction",
                        "several conditions over the declared signals"):
            with self.subTest(allowed=allowed):
                self.assertIn(allowed, prompt)
        # The earlier wording banned legitimate candidate structure; it must not return.
        for forbidden in ("add no reset term", "no further conjunct", "no guard and",
                          "unguarded", "literally and unwrapped"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, prompt)
        # The proof setup is still fixed, and no expression is suggested.
        self.assertIn("Keep the original property, clock, reset and environment unchanged", prompt)
        for seed in (GUARDED, SAFE, "gray_count ==", "binary_count ^", "24'h", "rst ||"):
            with self.subTest(seed=seed):
                self.assertNotIn(seed, prompt)

    def test_contract_prefix_and_envelope_rules_are_unchanged(self):
        request = vector_request()
        wrong_prefix = FixtureProvider(
            batch(candidate(SAFE, SAFE_SIGNALS, candidate_id="h_vector")),
        ).generate(request)
        self.assertEqual(wrong_prefix.outcome, "invalid_response")
        self.assertIn("must start with c_", wrong_prefix.error)
        duplicate_keys = FixtureProvider(
            b'{"candidates": [], "candidates": []}',
        ).generate(request)
        self.assertEqual(duplicate_keys.outcome, "invalid_response")
        self.assertIn("Duplicate JSON key", duplicate_keys.error)
        over_budget = FixtureProvider(batch(
            candidate(SAFE, SAFE_SIGNALS), candidate(SAFE, SAFE_SIGNALS, candidate_id="c_two"),
        )).generate(request)
        self.assertEqual(over_budget.outcome, "invalid_response")
        self.assertIn("at most 1 candidates", over_budget.error)
        empty = FixtureProvider(batch()).generate(request)
        self.assertEqual((empty.outcome, empty.candidates), ("generated", ()))


class LegacyContractTests(unittest.TestCase):
    def test_scalar_contract_behaviour_is_byte_for_byte_unchanged(self):
        request = scalar_request()
        self.assertIsNone(contract_dialect(request))
        good = FixtureProvider(batch(SCALAR)).generate(request)
        self.assertEqual((good.outcome, good.candidates[0].id), ("generated", "c_equal"))
        refused = FixtureProvider(batch(candidate(SAFE, SAFE_SIGNALS))).generate(request)
        self.assertEqual(refused.outcome, "invalid_response")
        self.assertIn("must reference only the declared left/right ports", refused.error)
        self.assertEqual(
            claude_provider.candidate_schema(1, CONTRACT_CANDIDATES)["properties"]["candidates"]
            ["items"]["properties"]["signals"]["items"]["enum"],
            list(CONTRACT_PORTS),
        )
        self.assertIs(claude_provider.task_prompt(CONTRACT_CANDIDATES), claude_provider.CONTRACT_PROMPT)
        # The scalar lane keeps its reviewed wording byte for byte, including its own
        # reset-guard convention, which the vector correction must not disturb.
        self.assertEqual(claude_provider.CONTRACT_PROMPT, HISTORICAL_CONTRACT_PROMPT)
        self.assertIn(b"scalar left and right", claude_provider.CONTRACT_PROMPT)
        self.assertIn(b"rst || (expression)", claude_provider.CONTRACT_PROMPT)

    def test_helper_behaviour_is_untouched_by_the_dialect(self):
        interface = vector_interface(INTERFACE)
        for dialect in (None, interface):
            with self.subTest(dialect=dialect is not None):
                self.assertIs(
                    claude_provider.task_prompt(HELPER_CANDIDATES, dialect),
                    claude_provider.HELPER_PROMPT,
                )
        helper_schema = claude_provider.candidate_schema(2, HELPER_CANDIDATES, interface)
        signals = helper_schema["properties"]["candidates"]["items"]["properties"]["signals"]
        self.assertEqual(signals["items"], {"type": "string"})
        self.assertEqual(
            helper_schema["properties"]["candidates"]["items"]["properties"]["id"]["pattern"],
            "^h_[A-Za-z0-9_]+$",
        )
        helper = GenerationRequest.create(
            instructions="Propose a helper.",
            context={"sources": {}, "target": {}, "environment": {}, "clock": "clk",
                     "reset": "rst", "trace": {}},
            max_candidates=1, task=HELPER_CANDIDATES,
        )
        result = FixtureProvider(batch({
            "id": "h_wide", "expression": "binary_count[3:0] == 4'h0", "rationale": "private",
            "signals": ["binary_count[3]"],
        })).generate(helper)
        self.assertEqual(result.outcome, "generated")
        self.assertEqual(parse_candidate(SCALAR, task=CONTRACT_CANDIDATES).id, "c_equal")


class AdapterLaneTests(unittest.TestCase):
    def test_whole_vector_lane_reaches_a_typed_contract_candidate(self):
        request = vector_request()
        answer = {"candidates": [candidate(SAFE, SAFE_SIGNALS, candidate_id="c_shift_relation")]}
        result, evidence, argv, prompt = run_adapter(
            CAPTURE + emit(answered(answer)), request,
        )
        self.assertEqual(result.outcome, "generated")
        self.assertEqual(result.request.task, CONTRACT_CANDIDATES)
        self.assertEqual(result.candidates[0].id, "c_shift_relation")
        self.assertEqual(result.candidates[0].expression, SAFE)
        self.assertEqual(result.candidates[0].signals, tuple(SAFE_SIGNALS))
        self.assertEqual(result.model_id, MODEL)

        schema = json.loads(argv[argv.index("--json-schema") + 1])
        fields = schema["properties"]["candidates"]["items"]["properties"]
        self.assertEqual(fields["signals"]["items"]["enum"], NAMES)
        self.assertEqual(fields["id"]["pattern"], "^c_[A-Za-z0-9_]+$")
        self.assertEqual(schema["properties"]["candidates"]["maxItems"], 1)
        self.assertEqual(json.loads(evidence["schema.json"]), schema)

        task_text = prompt.split("Evidence JSON follows.")[0]
        self.assertIn("context.contract_interface", task_text)
        self.assertIn("context.contract_grammar", task_text)
        self.assertIn("no automatic wrapper", task_text)
        self.assertNotIn("scalar left and right", task_text)
        self.assertNotIn("rst || (expression)", task_text)
        self.assertNotIn("$onehot0", task_text)
        for seed in (SAFE, "gray_count ==", "binary_count ^", "24'h"):
            with self.subTest(seed=seed):
                self.assertNotIn(seed, task_text)
        evidence_json = json.loads(prompt.split("Evidence JSON follows.\n")[1])
        self.assertEqual(evidence_json["context"]["contract_interface"], INTERFACE)
        self.assertEqual(evidence_json["context"]["contract_dialect"], VECTOR_DIALECT)

        for name in ("invocation.json", "completion.json"):
            record = json.loads(evidence[name])
            with self.subTest(record=name):
                self.assertEqual(record["task"], CONTRACT_CANDIDATES)
                self.assertEqual(record["contract_dialect"], VECTOR_DIALECT)
                self.assertEqual(record["contract_interface_sha256"],
                                 digest(json_bytes(INTERFACE)))
        self.assertEqual(evidence["request.json"], request.payload)
        self.assertEqual(json.loads(evidence["last-message.json"]), answer)
        self.assertTrue(json.loads(evidence["completion.json"])["completed_turn"])

    def test_rejected_vector_candidate_keeps_its_evidence_and_cost(self):
        request = vector_request()
        answer = {"candidates": [candidate("shadow_count == binary_count",
                                           ["shadow_count", "binary_count"])]}
        record = answered(answer)
        result, evidence, _, _ = run_adapter(emit(record), request)
        self.assertEqual(result.outcome, "backend_error")
        self.assertEqual(result.candidates, ())
        self.assertEqual(evidence["stdout.json"], emitted(record))
        self.assertEqual(json.loads(evidence["last-message.json"]), answer)
        validation = json.loads(evidence["validation.json"])
        self.assertEqual(validation["outcome"], "rejected")
        self.assertEqual(validation["contract_dialect"], VECTOR_DIALECT)
        self.assertIn("outside the declared contract interface", validation["error"])
        completion = json.loads(evidence["completion.json"])
        self.assertTrue(completion["completed_turn"])
        self.assertEqual(completion["contract_dialect"], VECTOR_DIALECT)
        self.assertEqual(completion["usage"], {"input_tokens": 3678, "output_tokens": 54})
        self.assertEqual(completion["session_cumulative"]["cumulative_cost_usd"], 0.0629345)

    def test_malformed_dialect_never_launches_the_cli(self):
        for name, kwargs in {
            "unknown_dialect": {"dialect": "vector_interface_v2"},
            "missing_interface": {"interface": ABSENT},
            "bad_signal": {"interface": dict(INTERFACE, signals=[
                dict(INTERFACE["signals"][0], signedness="signed")])},
        }.items():
            with self.subTest(case=name):
                result, evidence, argv, prompt = run_adapter(
                    CAPTURE + emit(answered({"candidates": []})), vector_request(**kwargs),
                )
                self.assertEqual(result.outcome, "backend_error")
                self.assertIsNone(argv)
                self.assertIsNone(prompt)
                self.assertEqual(evidence, {})

    def test_scalar_contract_lane_still_runs_unchanged_through_the_adapter(self):
        request = scalar_request()
        answer = {"candidates": [SCALAR]}
        result, evidence, argv, prompt = run_adapter(
            CAPTURE + emit(answered(answer)), request,
        )
        self.assertEqual(result.outcome, "generated")
        self.assertEqual(result.candidates[0].expression, "left == right")
        schema = json.loads(argv[argv.index("--json-schema") + 1])
        self.assertEqual(
            schema["properties"]["candidates"]["items"]["properties"]["signals"]["items"]["enum"],
            list(CONTRACT_PORTS),
        )
        task_text = prompt.split("Evidence JSON follows.")[0]
        self.assertIn("scalar left and right", task_text)
        self.assertIn("rst || (expression)", task_text)
        self.assertNotIn("context.contract_interface", task_text)
        self.assertIsNone(json.loads(evidence["invocation.json"])["contract_dialect"])
        self.assertIsNone(json.loads(evidence["completion.json"])["contract_interface_sha256"])
