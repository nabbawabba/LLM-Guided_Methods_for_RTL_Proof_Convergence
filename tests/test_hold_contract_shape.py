"""Offline tests for the opt-in hold_v1 contract shape.

Generic port names are used where the logic is generic. The SERV integration
reuses the existing native and bridge fixtures: hand-written events and run
directories, not evidence about the installed tool. Every hold text here is a
test string; none is offered to a model or presented as a proposed contract.
"""

import json
from pathlib import Path
import tempfile
import unittest

from civ import claude_provider, generation
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
from civ.generation import (
    CONTRACT_CANDIDATES, HELPER_CANDIDATES, HOLD_SHAPE, MAX_HOLD_EXPRESSION, MAX_VECTOR_EXPRESSION,
    GenerationRequest, hold_v1_shape, json_bytes, parse_candidate, validate_response,
)
import test_serv_hierarchy as sh
import test_serv_hierarchy_request as br

PORTS = {"en": (1, "input"), "wide": (4, "input"), "q": (2, "output"), "r": (1, "output"),
         "odd": (1, None)}
HOLD = "(en == 1'b0) |=> (q == $past(q) && r == $past(r))"
D = h.DECODE


def hold_text(enable, outputs, value="1'b0"):
    return f"({enable} == {value}) |=> (" + " && ".join(f"{p} == $past({p})" for p in outputs) + ")"


def vector_request(shapes=None, task=CONTRACT_CANDIDATES):
    context = {key: {} for key in ("sources", "target", "environment", "clock", "reset", "trace")}
    context["contract_dialect"] = generation.VECTOR_DIALECT
    context["contract_interface"] = {
        "namespace": generation.VECTOR_NAMESPACE, "elaborated_group_top": "blk_m",
        "cut_host_top": "host", "signals": [
            {"name": name, "width": width, "signedness": "unsigned",
             "kind": "other" if direction is None else f"cut_instance_{direction}",
             "cut_boundary_net": f"host.blk.{name}"} for name, (width, direction) in PORTS.items()]}
    if shapes is not None:
        context["contract_shapes"] = shapes
    return GenerationRequest.create(instructions="x", context=context, max_candidates=3, task=task)


def answer(*candidates):
    return json_bytes({"candidates": [
        {"id": f"c_{i}", "expression": text, "rationale": "test string", "signals": signals}
        for i, (text, signals) in enumerate(candidates)]})


class Matcher(unittest.TestCase):
    def test_exact_template_whitespace_free_text_kept(self):
        self.assertEqual(hold_v1_shape(HOLD, PORTS), ("en", 0, ("q", "r")))
        self.assertEqual(hold_v1_shape("( en==1'b1 )|=>( q==$past( q ) )", PORTS), ("en", 1, ("q",)))

    def test_anything_else_is_not_the_template(self):
        for text in (
            "q == 2'b00", "(en == 1'b0) |-> (q == $past(q))", "(en == 1'b0) |=> ##1 (q == $past(q))",
            "(en == 1'b0) |=> (q == $stable(q))", "(en == 1'b0) |=> $stable(q)",
            "(en == 1'b0) |=> (q == $past(q) && r)", "(en == 1'b0) |=> (q == $past(q) || r == $past(r))",
            "(en == 1'b0) |=> (q == $past(q, 2))", "(en == 2'b0) |=> (q == $past(q))",
            "(en == 1'b0 && r == 1'b1) |=> (q == $past(q))", "(en == 1'b0) |=> (q[0] == $past(q[0]))",
            "en == 1'b0 |=> (q == $past(q))", "(en == 1'b0) |=> ()", "(en == 1'b0) |=> (q == $past(q) &&)",
            "(en == 1'b0) |=> (q == $past(q))\n", "(en == 1'b0) |=> (q == $past(q))] ; exec x",
            "(en == 1'b0) |=> (q == $past(q))} {", "(en != 1'b0) |=> (q == $past(q))",
            "(en == 1'bx) |=> (q == $past(q))", "((en == 1'b0)) |=> (q == $past(q))",
            "(en == 1'b0) |=> ($past(q) == q)", "(en == 1'b0) |=> (q == $pastx(q))",
        ):
            with self.subTest(text=text):
                self.assertIsNone(hold_v1_shape(text, PORTS))

    def test_template_with_wrong_ports_is_refused_with_a_reason(self):
        for text, reason in (
            ("(r == 1'b0) |=> (q == $past(q))", "one-bit interface input"),
            ("(wide == 1'b0) |=> (q == $past(q))", "one-bit interface input"),
            ("(odd == 1'b0) |=> (q == $past(q))", "one-bit interface input"),
            ("(gone == 1'b0) |=> (q == $past(q))", "one-bit interface input"),
            ("(en == 1'b0) |=> (wide == $past(wide))", "not a declared interface output"),
            ("(en == 1'b0) |=> (en == $past(en))", "not a declared interface output"),
            ("(en == 1'b0) |=> (q == $past(r))", "both must name one port"),
            ("(en == 1'b0) |=> (q == $past(q) && q == $past(q))", "twice"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, reason):
                hold_v1_shape(text, PORTS)

    def test_bounded_length_fits_a_whole_serv_decode_hold(self):
        outputs = [p.name for p in D.outputs]
        text = hold_text("i_wb_en", outputs)
        self.assertEqual(len(outputs), 44)
        self.assertLess(len(text), MAX_HOLD_EXPRESSION)
        self.assertGreater(len(text), MAX_VECTOR_EXPRESSION)
        ports = {p.name: (p.width, p.direction) for p in D.ports if p.name != D.clock}
        self.assertEqual(hold_v1_shape(text, ports), ("i_wb_en", 0, tuple(outputs)))
        long_ports = {"en": (1, "input"), **{f"o{'x' * 60}{i}": (1, "output") for i in range(60)}}
        with self.assertRaisesRegex(ValueError, f"within {MAX_HOLD_EXPRESSION}"):
            hold_v1_shape(hold_text("en", [n for n in long_ports if n != "en"]), long_ports)


class GenerationGate(unittest.TestCase):
    def test_hold_needs_the_explicit_opt_in(self):
        with self.assertRaisesRegex(ValueError, "single-cycle grammar"):
            validate_response(vector_request(), answer((HOLD, ["en", "q", "r"])))
        opted = vector_request(["single_cycle", HOLD_SHAPE])
        (candidate,) = validate_response(opted, answer((HOLD, ["en", "q", "r"])))["candidates"]
        self.assertEqual(candidate.expression, HOLD)
        # A false polarity is syntactically fine; only the provider proof can reject it.
        flipped = HOLD.replace("1'b0", "1'b1")
        self.assertEqual(validate_response(opted, answer((flipped, ["en", "q", "r"])))
                         ["candidates"][0].expression, flipped)

    def test_opt_in_widens_nothing_else(self):
        opted = vector_request(["single_cycle", HOLD_SHAPE])
        self.assertEqual(len(validate_response(opted, answer(("q == 2'b01", ["q"])))["candidates"]), 1)
        long_single = " || ".join(["q == 2'b01"] * 30)
        self.assertGreater(len(long_single), MAX_VECTOR_EXPRESSION)
        for text, signals, reason in (
            (long_single, ["q"], f"within {MAX_VECTOR_EXPRESSION}"),
            ("(en == 1'b0) |-> (q == $past(q))", ["en", "q"], "single-cycle grammar"),
            ("$past(q) == q", ["q"], "single-cycle grammar"),
            (HOLD, ["en", "q"], "exactly the hold_v1 enable"),
            (HOLD, ["en", "q", "r", "wide"], "exactly the hold_v1 enable"),
            ("(en == 1'b0) |=> (wide == $past(wide))", ["en", "wide"], "not a declared interface output"),
        ):
            with self.subTest(text=text[:40]), self.assertRaisesRegex(ValueError, reason):
                validate_response(opted, answer((text, signals)))
        self.assertEqual(len(validate_response(opted, answer(*[(HOLD, ["en", "q", "r"])] * 3))
                             ["candidates"]), 3)
        with self.assertRaisesRegex(ValueError, "at most 3"):
            validate_response(opted, answer(*[(HOLD, ["en", "q", "r"])] * 4))

    def test_shape_declarations_are_checked(self):
        for shapes in ([HOLD_SHAPE], ["single_cycle", "ltl"], ["single_cycle", HOLD_SHAPE, HOLD_SHAPE],
                       "hold_v1", []):
            with self.subTest(shapes=shapes), self.assertRaisesRegex(ValueError, "contract_shapes"):
                generation.contract_shapes(vector_request(shapes))
        self.assertEqual(generation.contract_shapes(vector_request()), ("single_cycle",))
        scalar = GenerationRequest.create(instructions="x", max_candidates=1, task=CONTRACT_CANDIDATES,
                                          context={**{k: {} for k in ("sources", "target", "environment",
                                                                      "clock", "reset", "trace")},
                                                   "contract_shapes": ["single_cycle", HOLD_SHAPE]})
        with self.assertRaisesRegex(ValueError, "vector contract dialect"):
            generation.contract_shapes(scalar)

    def test_malformed_shape_and_signal_entries_are_value_errors(self):
        for shapes in (["single_cycle", ["hold_v1"]], ["single_cycle", {"hold_v1": 1}], [None]):
            with self.subTest(shapes=shapes), self.assertRaisesRegex(ValueError, "contract_shapes"):
                generation.contract_shapes(vector_request(shapes))
        opted = vector_request(["single_cycle", HOLD_SHAPE])
        for signals in (["en", ["q"], "r"], ["en", {"q": 1}, "r"], ["en", None, "r"], "en q r"):
            with self.subTest(signals=signals), \
                    self.assertRaisesRegex(ValueError, "exactly the hold_v1 enable"):
                validate_response(opted, answer((HOLD, signals)))

    def test_helper_and_scalar_grammars_never_admit_hold(self):
        record = {"id": "h_x", "expression": HOLD, "rationale": "r", "signals": ["en", "q", "r"]}
        interface = generation.contract_dialect(vector_request())
        with self.assertRaisesRegex(ValueError, "single-cycle grammar"):
            parse_candidate(record, task=HELPER_CANDIDATES, dialect=interface, shapes=("single_cycle", HOLD_SHAPE))
        with self.assertRaisesRegex(ValueError, "single-cycle grammar"):
            parse_candidate(dict(record, id="c_x"), task=CONTRACT_CANDIDATES, shapes=("single_cycle", HOLD_SHAPE))


class ProviderPrompt(unittest.TestCase):
    def test_old_prompt_and_schema_bytes_are_unchanged_without_opt_in(self):
        request = vector_request()
        prompt = claude_provider.render_prompt(request)
        self.assertIn(claude_provider.VECTOR_CONTRACT_PROMPT, prompt)
        self.assertNotIn(b"hold_v1", prompt.split(b"Evidence JSON follows.")[0])
        schema = claude_provider.candidate_schema(3, CONTRACT_CANDIDATES, generation.contract_dialect(request))
        self.assertEqual(schema["properties"]["candidates"]["items"]["properties"]["expression"],
                         {"type": "string"})

    def test_opted_in_prompt_states_the_exception_and_the_schema_its_limit(self):
        request = vector_request(["single_cycle", HOLD_SHAPE])
        prompt = claude_provider.render_prompt(request)
        self.assertIn(claude_provider.VECTOR_HOLD_CONTRACT_PROMPT, prompt)
        self.assertNotIn(claude_provider.VECTOR_CONTRACT_PROMPT, prompt)
        text = claude_provider.VECTOR_HOLD_CONTRACT_PROMPT
        self.assertIn(b"only temporal syntax allowed, and only inside that template", text)
        self.assertNotIn(b"Return one single-cycle Boolean expression", text)
        for leak in (b"i_wb", b"decode", b"en ==", b"1'b0"):
            self.assertNotIn(leak, text)
        schema = claude_provider.candidate_schema(
            3, CONTRACT_CANDIDATES, generation.contract_dialect(request), generation.contract_shapes(request))
        self.assertEqual(schema["properties"]["candidates"]["items"]["properties"]["expression"],
                         {"type": "string", "maxLength": MAX_HOLD_EXPRESSION})
        self.assertNotIn("maxLength", json.dumps(claude_provider.candidate_schema(3, HELPER_CANDIDATES)))


class NativeAdmission(unittest.TestCase):
    TEXT = hold_text("i_wb_en", ["o_rd_op", "o_alu_rd_sel"])

    def test_unmarked_temporal_stays_unsupported(self):
        with self.assertRaises(h.TemporalUnsupported):
            h.check_expression(self.TEXT, D)
        with self.assertRaises(h.TemporalUnsupported):
            h.bind(self.TEXT, D, "consumer")
        self.assertEqual(h.check_contract("!o_mdu_op", D), h.check_expression("!o_mdu_op", D))

    def test_marked_shape_is_admitted_and_bound_verbatim(self):
        self.assertEqual(h.check_contract(self.TEXT, D, HOLD_SHAPE), ("i_wb_en", "o_alu_rd_sel", "o_rd_op"))
        self.assertEqual(h.bind(self.TEXT, D, "provider", HOLD_SHAPE), self.TEXT)
        prefix = D.instance + "."
        self.assertEqual(h.bind(self.TEXT, D, "consumer", HOLD_SHAPE),
                         hold_text(prefix + "i_wb_en", [prefix + "o_rd_op", prefix + "o_alu_rd_sel"]))
        for text, shape, error in (
            (self.TEXT, "ltl", h.TemporalUnsupported), ("!o_mdu_op", HOLD_SHAPE, h.TemporalUnsupported),
            ("(i_wb_en == 1'b0) |-> (o_rd_op == $past(o_rd_op))", HOLD_SHAPE, h.TemporalUnsupported),
            (hold_text("i_wb_en", ["i_wb_rdt"]), HOLD_SHAPE, h.Refused),
            (hold_text("clk", ["o_rd_op"]), HOLD_SHAPE, h.Refused),
            (hold_text("o_rd_op", ["o_dbus_en"]), HOLD_SHAPE, h.Refused),
        ):
            with self.subTest(text=text[:30], shape=shape), self.assertRaises(error):
                h.check_contract(text, D, shape)

    def test_contract_file_marks_are_honoured_and_old_entries_render_as_before(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "contracts.json"
            old = [{"name": "a", "expression": "!o_mdu_op"}]
            path.write_text(json.dumps({"contracts": old}))
            old_supported, _ = native.load_contracts(path, D)
            old_script = native.provider_script(sh.NativeRendering.JOB, D, old_supported)
            entries = old + [
                {"name": "b", "expression": self.TEXT, "shape": HOLD_SHAPE},
                {"name": "c", "expression": self.TEXT},
            ]
            path.write_text(json.dumps({"contracts": entries}))
            supported, unsupported = native.load_contracts(path, D)
            self.assertEqual([(c["name"], c.get("shape")) for c in supported], [("a", None), ("b", HOLD_SHAPE)])
            self.assertEqual([(c["name"], c["verdict"]) for c in unsupported], [("c", native.UNSUPPORTED)])
            self.assertNotIn("shape", supported[0])
            script = native.provider_script(sh.NativeRendering.JOB, D, supported).decode()
            added = [line for line in script.split("\n") if line not in old_script.decode().split("\n")]
            self.assertEqual(added, [f"assert -name civ_hp_b {{{self.TEXT}}}", "civ::prove civ_hp_b provider_contract"])
            self.assertEqual(native.provider_script(sh.NativeRendering.JOB, D, old_supported), old_script)
            path.write_text(json.dumps({"contracts": [{"name": "d", "expression": "!o_mdu_op", "shape": "ltl"}]}))
            self.assertEqual(native.load_contracts(path, D)[1][0]["verdict"], native.UNSUPPORTED)


class EndToEnd(unittest.TestCase):
    """Bridge response -> native contracts file -> provider proof -> certified import."""

    def setUp(self):
        self.bridge = br.BridgeTest("test_request_is_a_typed_vector_contract_request")
        self.bridge.setUp()
        self.addCleanup(self.bridge.doCleanups)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = sh.Workspace(self.tmp.name)
        self.text = hold_text("i_wb_en", ["o_rd_op", "o_alu_rd_sel"])

    def convert(self, shapes, text, signals=("i_wb_en", "o_rd_op", "o_alu_rd_sel")):
        request = self.bridge.build(shapes=shapes)
        path = self.bridge.root / f"request-{len(shapes)}.json"
        path.write_bytes(request.payload)
        response = self.bridge.respond([self.bridge.candidate(text, list(signals))])
        return request, br.bridge.convert(path, response, "claude-cli:claude-opus-5-5",
                                          generation.digest(request.payload))

    def test_default_request_is_unchanged_and_opt_in_is_explicit(self):
        default = self.bridge.build()
        self.assertEqual(default.payload, self.bridge.build(shapes=()).payload)
        self.assertNotIn(b"contract_shapes", default.payload)
        self.assertNotIn(b"hold_v1", default.payload)
        context = json.loads(self.bridge.build(shapes=[HOLD_SHAPE]).payload)["context"]
        self.assertEqual(context["contract_shapes"], ["single_cycle", HOLD_SHAPE])
        template = context["contract_grammar"]["shapes"][HOLD_SHAPE]
        self.assertEqual(template["max_characters"], MAX_HOLD_EXPRESSION)
        self.assertNotIn("i_wb", json.dumps(template))
        for bad in (["ltl"], [["hold_v1"]], [HOLD_SHAPE, HOLD_SHAPE]):
            with self.subTest(shapes=bad), self.assertRaises(br.bridge.Refused):
                self.bridge.build(shapes=bad)
        # Opt-in metadata is coherent: no blanket call ban, lengths scoped per shape.
        grammar = context["contract_grammar"]
        self.assertNotIn("calls and system functions", grammar["refused"])
        self.assertIn("calls and system functions, except the fixed $past(<P>) of the hold_v1 "
                      "template", grammar["refused"])
        self.assertNotIn("implication, sequence or temporal operators", grammar["refused"])
        self.assertEqual(grammar["max_characters"],
                         {"single_cycle": MAX_VECTOR_EXPRESSION, HOLD_SHAPE: MAX_HOLD_EXPRESSION})
        plain = json.loads(default.payload)["context"]["contract_grammar"]
        self.assertEqual(plain["max_characters"], MAX_VECTOR_EXPRESSION)
        self.assertIn("calls and system functions", plain["refused"])
        _, (status, out) = self.convert([], self.text)
        self.assertEqual((status, out["contracts"]), ("inadmissible", []))

    def provider(self, contracts_bytes, status="proven"):
        source = Path(self.tmp.name) / f"c-{self.ws.count}.json"
        source.write_bytes(contracts_bytes)
        supported, _ = native.load_contracts(source, D)
        events = sh.provider_context_events() + [
            sh.policy("smoke", 10), sh.result_event("<embedded>::civ_hs_pulse", "provider_smoke", "covered"),
            sh.result_event("<embedded>::civ_hs_level", "provider_smoke", "covered"), sh.policy("contract", 30)]
        extra = {"trace_length": "2", "trace_id": "1"} if status == "cex" else {}
        events += [sh.result_event(f"civ_hp_{c['name']}", "provider_contract", status, **extra) for c in supported]
        phase_dir, call = self.ws.run("provider", native.provider_script(self.ws.job, D, supported), events,
                                      extra={native.CONTRACTS_FILE: contracts_bytes})
        return phase_dir, native.provider_record(self.ws.job, phase_dir, self.ws.workspace, call)

    def test_exact_formula_transfers_from_response_to_consumer(self):
        _, (status, out) = self.convert([HOLD_SHAPE], self.text)
        self.assertEqual(status, "contracts")
        (entry,) = out["contracts"]
        self.assertEqual((entry["expression"], entry["shape"]), (self.text, HOLD_SHAPE))
        phase_dir, record = self.provider(json_bytes(out))
        self.assertTrue(record["usable"], record["problems"])
        self.assertEqual(record["certified"][0]["shape"], HOLD_SHAPE)
        self.assertIn(f"{{{self.text}}}", (phase_dir / "script.tcl").read_text())
        (contract,) = native.load_certified(self.ws.job, [phase_dir], D, self.ws.workspace)
        self.assertEqual((contract["expression"], contract["shape"]), (self.text, HOLD_SHAPE))
        self.assertEqual(contract["consumer_expression"], h.bind(self.text, D, "consumer", HOLD_SHAPE))
        script = native.consumer_script(self.ws.job, D, [contract]).decode()
        self.assertIn(f"assume -name {contract['assume']} {{{contract['consumer_expression']}}}", script)
        transfer = native.transfer_check({"module": True, "clock_alias": True,
                                          "connected_parameters": sh.LOCAL_PARAMETERS}, [contract], D)
        self.assertTrue(transfer["closed"])
        self.assertIn("hold_v1", transfer["support"])
        old = native.transfer_check({"module": True, "clock_alias": True,
                                     "connected_parameters": sh.LOCAL_PARAMETERS},
                                    [sh.ConsumerTransfer.CONTRACT], D)
        self.assertNotIn("hold_v1", old["support"])
        # The retained consumer run re-derives with the imported hold_v1 assume.
        consumer = sh.ConsumerTransfer("test_closed_transfer_attributes_proof")
        consumer.setUp()
        self.addCleanup(consumer.tearDown)
        result = consumer.evidence([contract], module="serv_decode:(PRE_REGISTER=1'b1,MDU=1'b0)")
        self.assertTrue(result["transfer"]["closed"], result["transfer"])
        self.assertEqual(result["targets"]["rd"]["verdict"], "proved")
        self.assertIn("single-cycle or hold_v1", result["note"])

    def test_dropped_or_forged_shape_metadata_never_imports(self):
        _, (_, out) = self.convert([HOLD_SHAPE], self.text)
        phase_dir, _ = self.provider(json_bytes(out))
        unmarked = json.loads(json_bytes(out))
        unmarked["contracts"][0].pop("shape")
        (phase_dir / native.CONTRACTS_FILE).write_bytes(json_bytes(unmarked))
        with self.assertRaises(ValueError):   # now unsupported, so the retained script no longer re-renders
            native.load_certified(self.ws.job, [phase_dir], D, self.ws.workspace)
        phase_dir, _ = self.provider(json_bytes(out))
        sh.edit_json(phase_dir / "record.json", lambda r: r["certified"][0].pop("shape"))
        with self.assertRaises(ValueError):
            native.load_certified(self.ws.job, [phase_dir], D, self.ws.workspace)

    def test_false_polarity_reaches_the_provider_and_is_refuted_there(self):
        flipped = self.text.replace("1'b0", "1'b1")
        _, (status, out) = self.convert([HOLD_SHAPE], flipped)
        self.assertEqual((status, out["contracts"][0]["expression"]), ("contracts", flipped))
        phase_dir, record = self.provider(json_bytes(out), status="cex")
        self.assertEqual(record["contracts"][0]["verdict"], "local_cex")
        with self.assertRaises(ValueError):
            native.load_certified(self.ws.job, [phase_dir], D, self.ws.workspace)


if __name__ == "__main__":
    unittest.main()
