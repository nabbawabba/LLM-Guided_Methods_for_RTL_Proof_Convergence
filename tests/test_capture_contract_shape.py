"""Offline tests for the opt-in capture_v1 contract shape.

Generic port names are used where the logic is generic. The SERV integration
reuses the existing native and bridge fixtures: hand-written events and run
directories, not evidence about the installed tool. Every capture text here is a
test string; none is offered to a model or presented as a proposed contract, and
none is claimed true of any design.
"""

import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from civ import blocking as blk
from civ import claude_provider, generation, serv_bc_loop
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
from civ.generation import (
    CAPTURE_SHAPE, CONTRACT_CANDIDATES, HOLD_SHAPE, MAX_CAPTURE_ARGUMENT, MAX_CAPTURE_EXPRESSION,
    capture_v1_shape, contract_template, hold_v1_shape, json_bytes, rebind_names, validate_response,
)
import test_hold_contract_shape as hold_tests
import test_serv_bc_loop as loop_tests
import test_serv_hierarchy as sh
import test_serv_hierarchy_request as br

PORTS = dict(hold_tests.PORTS)          # en(1,in) wide(4,in) q(2,out) r(1,out) odd(1,None)
D = h.DECODE
ALL = ["single_cycle", HOLD_SHAPE, CAPTURE_SHAPE]
NESTED = ("(en == 1'b1) |=> (q == $past((wide & 4'h3) == 4'h1 && (en || (wide != 4'h0))) "
          "&& r == $past(en && wide == 4'h2))")


def request(shapes):
    return hold_tests.vector_request(shapes)


class Matcher(unittest.TestCase):
    def test_outer_conjuncts_are_split_only_at_depth_zero_and_arguments_kept_exactly(self):
        self.assertEqual(capture_v1_shape(NESTED, PORTS), ("en", 1, (
            ("q", "(wide & 4'h3) == 4'h1 && (en || (wide != 4'h0))"), ("r", "en && wide == 4'h2"))))
        self.assertEqual(capture_v1_shape("( en==1'b0 )|=>( r==$past( wide==4'h1 ) )", PORTS),
                         ("en", 0, (("r", "wide==4'h1"),)))
        # The enable may itself be read by an argument.
        self.assertEqual(capture_v1_shape("(en == 1'b1) |=> (r == $past(en))", PORTS)[2], (("r", "en"),))

    def test_anything_else_is_not_the_template(self):
        for text in (
            "(en == 1'b1) |=> (q == $past(q) && r == $past(r))",          # pure hold form
            "(en == 1'b1) |=> (q == $past(wide)) && r == $past(en)",       # conjunct outside the parens
            "(en == 1'b1) |=> (q == $past(wide) ^ wide)",                  # current input mixed in
            "(en == 1'b1) |=> (q == ($past(wide)))", "(en == 1'b1) |=> ($past(wide) == q)",
            "(en == 1'b1) |=> (q == $past(wide[1:0]))", "(en == 1'b1) |=> (q == $past(wide, 2))",
            "(en == 1'b1) |=> (q == $past(wide + 4'h1))", "(en == 1'b1) |=> (q == $past(wide ? en : en))",
            "(en == 1'b1) |=> (q == $past($stable(wide)))", "(en == 1'b1) |-> (q == $past(wide))",
            "(en == 1'b1) |=> ##1 (q == $past(wide))", "(en == 1'b1) |=> (q == $past(wide))\n",
            "(en == 1'b1) |=> (q == $past(wide)) ;", "(en == 1'b1) |=> (q == $past(wide))) && (",
            "(en == 1'b1) |=> (q == $past((wide))", "(en == 1'b1) |=> (q == $past(wide) &&)",
            "(en == 1'bx) |=> (q == $past(wide))", "(en == 2'b1) |=> (q == $past(wide))",
            "(en == 1'b1 && r == 1'b1) |=> (q == $past(wide))", "en == 1'b1 |=> (q == $past(wide))",
            "(en != 1'b1) |=> (q == $past(wide))", "q == 2'b01", "(en == 1'b1) |=> ()",
        ):
            with self.subTest(text=text):
                self.assertIsNone(capture_v1_shape(text, PORTS))

    def test_template_with_wrong_ports_nesting_or_length_is_refused_with_a_reason(self):
        for text, reason in (
            ("(r == 1'b1) |=> (q == $past(wide))", "one-bit interface input"),
            ("(wide == 1'b1) |=> (q == $past(wide))", "one-bit interface input"),
            ("(clk == 1'b1) |=> (q == $past(wide))", "one-bit interface input"),
            ("(en == 1'b1) |=> (wide == $past(en))", "not a declared interface output"),
            ("(en == 1'b1) |=> (odd == $past(en))", "not a declared interface output"),
            ("(en == 1'b1) |=> (q == $past(wide) && q == $past(en))", "twice"),
            ("(en == 1'b1) |=> (q == $past())", "empty"),
            ("(en == 1'b1) |=> (q == $past($past(wide)))", "nests"),
            ("(en == 1'b1) |=> (q == $past(r))", "r, which is not a declared interface input"),
            ("(en == 1'b1) |=> (q == $past(wide) && r == $past(q))", "q, which is not"),
            ("(en == 1'b1) |=> (q == $past(f(wide)))", "f, which is not"),
            ("(en == 1'b1) |=> (q == $past(4'h1))", "reads no declared input"),
            ("(en == 1'b1) |=> (q == $past(q) && r == $past(en))", "q, which is not"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, reason):
                capture_v1_shape(text, PORTS)
        long_arg = " || ".join(["wide == 4'h1"] * 20)
        self.assertGreater(len(long_arg), MAX_CAPTURE_ARGUMENT)
        with self.assertRaisesRegex(ValueError, f"within {MAX_CAPTURE_ARGUMENT}"):
            capture_v1_shape(f"(en == 1'b1) |=> (r == $past({long_arg}))", PORTS)
        many = {"en": (1, "input"), "d": (4, "input"), **{f"o{'x' * 70}{i}": (1, "output") for i in range(60)}}
        text = "(en == 1'b1) |=> (" + " && ".join(f"{p} == $past(d)" for p in many if p.startswith("o")) + ")"
        self.assertGreater(len(text), MAX_CAPTURE_EXPRESSION)
        with self.assertRaisesRegex(ValueError, f"within {MAX_CAPTURE_EXPRESSION}"):
            capture_v1_shape(text, many)

    def test_hold_and_capture_are_disjoint_and_hold_only_dispatch_is_unchanged(self):
        hold, capture = "(en == 1'b0) |=> (q == $past(q))", "(en == 1'b1) |=> (q == $past(wide))"
        self.assertIsNone(capture_v1_shape(hold, PORTS))
        self.assertEqual(contract_template(hold, PORTS, ALL), (HOLD_SHAPE, ("en", 0, ("q",))))
        self.assertEqual(contract_template(capture, PORTS, ALL), (CAPTURE_SHAPE, ("en", 1, (("q", "wide"),))))
        self.assertEqual(contract_template(capture, PORTS, ["single_cycle", CAPTURE_SHAPE])[0], CAPTURE_SHAPE)
        # Without the capture opt-in the hold matcher decides exactly as before.
        with self.assertRaisesRegex(ValueError, "both must name one port"):
            hold_v1_shape(capture, PORTS)
        with self.assertRaisesRegex(ValueError, "both must name one port"):
            contract_template(capture, PORTS, ["single_cycle", HOLD_SHAPE])
        self.assertEqual(contract_template(NESTED, PORTS, ["single_cycle", HOLD_SHAPE]), (None, None))
        self.assertEqual(contract_template(capture, PORTS, ["single_cycle"]), (None, None))
        # A hold text in a capture-only request is not silently admitted as anything.
        self.assertEqual(contract_template(hold, PORTS, ["single_cycle", CAPTURE_SHAPE]), (None, None))

    def test_rebinding_touches_names_only(self):
        self.assertEqual(rebind_names("(wide >> 1) & 4'h3 == 4'h1 && en", {"wide": "a.b.wide", "en": "a.b.en"}),
                         "(a.b.wide >> 1) & 4'h3 == 4'h1 && a.b.en")
        with self.assertRaisesRegex(ValueError, "no binding"):
            rebind_names("wide && en", {"wide": "x"})


class GenerationAdmission(unittest.TestCase):
    TEXT = "(en == 1'b1) |=> (q == $past(wide & 4'h3) && r == $past(en && wide == 4'h2))"
    SIGNALS = ["en", "q", "r", "wide"]

    def test_capture_needs_its_own_opt_in(self):
        answer = hold_tests.answer((self.TEXT, self.SIGNALS))
        for shapes in (None, ["single_cycle", HOLD_SHAPE]):
            with self.subTest(shapes=shapes), self.assertRaisesRegex(ValueError, "single-cycle grammar"):
                validate_response(request(shapes), answer)
        for shapes in (["single_cycle", CAPTURE_SHAPE], ALL):
            (candidate,) = validate_response(request(shapes), answer)["candidates"]
            self.assertEqual((candidate.expression, sorted(candidate.signals)), (self.TEXT, self.SIGNALS))

    def test_signals_and_argument_grammar_are_exact(self):
        opted = request(ALL)
        for text, signals, reason in (
            (self.TEXT, ["en", "q", "r"], "capture_v1 enable, outputs and the inputs"),
            (self.TEXT, self.SIGNALS + ["odd"], "capture_v1 enable, outputs and the inputs"),
            ("(en == 1'b1) |=> (q == $past(wide & 3'h3))", ["en", "q", "wide"], "declared interface width"),
            ("(en == 1'b1) |=> (q == $past(wide >> 9))", ["en", "q", "wide"], "Shift amount"),
            ("(en == 1'b1) |=> (q == $past(wide[0]))", ["en", "q", "wide"], "single-cycle grammar"),
            ("(en == 1'b1) |=> (q == $past(r))", ["en", "q", "r"], "not a declared interface input"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, reason):
                validate_response(opted, hold_tests.answer((text, signals)))
        # Hold texts keep their own admission inside the same request.
        (hold,) = validate_response(opted, hold_tests.answer((hold_tests.HOLD, ["en", "q", "r"])))["candidates"]
        self.assertEqual(hold.expression, hold_tests.HOLD)

    def test_shape_lists(self):
        for shapes in ([CAPTURE_SHAPE], ["single_cycle", CAPTURE_SHAPE, CAPTURE_SHAPE], ["single_cycle", "capture"]):
            with self.subTest(shapes=shapes), self.assertRaisesRegex(ValueError, "contract_shapes"):
                generation.contract_shapes(request(shapes))
        self.assertEqual(generation.contract_shapes(request(ALL)), tuple(ALL))


def witness(frames):
    signals = (blk.Signal("t.en", 1), blk.Signal("t.d", 4, 2), blk.Signal("t.q", 2))
    return blk.Witness("initialized_cex", signals, tuple(frames), ("",) * len(frames), "t.bad == 1'b1")


class GateLowering(unittest.TestCase):
    PORTS = {"en": (1, "input"), "d": (4, "input"), "q": (2, "output")}
    BIND = {"en": "t.en", "d": "t.d", "q": "t.q"}
    TEXT = "(en == 1'b1) |=> (q == $past((d >> 1) & 4'h3))"

    def candidate(self, text=TEXT):
        return blk.Candidate.capture_v1("c1", text, self.PORTS, self.BIND)

    def test_each_in_window_pair_reads_enable_and_argument_one_frame_before_the_output(self):
        w = witness([{"t.en": "1", "t.d": "01x0"}, {"t.q": "11"}, {"t.en": "1"}])
        frames = blk.sequence(w, [self.candidate()]).split(" ##1 ")
        term = "(($past(t.en) != 1'b1) || (t.q == $past((t.d >> 1) & 4'h3)))"
        self.assertNotIn("$past", frames[0])                       # nothing before the window
        self.assertTrue(frames[1].endswith(term + ")") and frames[2].count(term) == 1)
        self.assertIn("(t.bad == 1'b1)", frames[2])                # endpoint stays at the last frame
        # Partial-X: known bits of the declared [5:2] vector pinned by index, unknown bit free.
        self.assertIn("t.d[5] == 1'b0 && t.d[4] == 1'b1 && t.d[2] == 1'b0", frames[0])
        self.assertNotIn("t.d[3]", frames[0])
        # One frame: no complete pair, so the candidate adds nothing beside the baseline.
        single = witness([{"t.en": "1", "t.q": "00"}])
        self.assertEqual(blk.sequence(single, [self.candidate()]), blk.sequence(single, []))

    def test_identity_and_record_carry_the_shape_and_hold_identities_are_unchanged(self):
        capture = self.candidate()
        self.assertEqual(capture.identity()["capture"], ["t.en", 1, [["t.q", "(t.d >> 1) & 4'h3"]]])
        hold = blk.Candidate.hold_v1("h1", "(en == 1'b0) |=> (q == $past(q))", self.PORTS, self.BIND)
        self.assertEqual(set(hold.identity()), {"role", "text", "hold"})
        plain = blk.Candidate("p1", "contract", "t.q == 2'b00")
        self.assertEqual(set(plain.identity()), {"role", "text", "hold"})
        w = witness([{"t.en": "1"}, {"t.q": "11"}])
        plan = blk.queries("G", [capture, hold])
        record = blk.gate_record(w, plan, {}, context_sha256="0" * 64)
        shapes = {c["name"]: c["shape"] for c in record["queries"]["CIV_BLK_G_JOINT"]["candidates"]}
        self.assertEqual(shapes, {"c1": CAPTURE_SHAPE, "h1": HOLD_SHAPE})

    def test_malformed_or_unbound_lowerings_are_refused(self):
        for text in ("(en == 1'b0) |=> (q == $past(q))", "q == 2'b00"):
            with self.subTest(text=text), self.assertRaisesRegex(blk.Refused, "not the capture_v1"):
                self.candidate(text)
        with self.assertRaises(blk.Refused):
            blk.Candidate.capture_v1("c1", self.TEXT, self.PORTS, {"en": "t.en", "q": "t.q"})
        with self.assertRaises(blk.Refused):
            blk.Candidate("c2", "contract", "x", capture=("t.en", 1, ()))
        with self.assertRaises(blk.Refused):
            blk.Candidate("c3", "contract", "x", capture=("t.en", 1, (("t.q", "t.d } {"),)))
        with self.assertRaises(blk.Refused):
            blk.Candidate("c4", "helper", "x", capture=("t.en", 1, (("t.q", "t.d"),)))


SERV = ("(i_wb_en == 1'b1) |=> (o_rd_op == $past((i_wb_rdt & 30'h4) == 30'h4) "
        "&& o_alu_rd_sel == $past((i_wb_rdt >> 10) & 30'h7))")
SERV_SIGNALS = ["i_wb_en", "i_wb_rdt", "o_alu_rd_sel", "o_rd_op"]


class NativeAdmission(unittest.TestCase):
    def test_marked_text_is_admitted_bound_verbatim_and_lowered(self):
        self.assertEqual(h.check_contract(SERV, D, CAPTURE_SHAPE), tuple(SERV_SIGNALS))
        self.assertEqual(h.bind(SERV, D, "provider", CAPTURE_SHAPE), SERV)
        consumer = h.bind(SERV, D, "consumer", CAPTURE_SHAPE)
        self.assertEqual(consumer, SERV.replace("i_wb", D.instance + ".i_wb").replace(
            "o_", D.instance + ".o_"))
        (candidate,), _, _ = native.gate_candidates({"contracts": [
            {"name": "a", "expression": SERV, "shape": CAPTURE_SHAPE}]}, D)
        self.assertEqual(candidate.capture[0], D.instance + ".i_wb_en")
        self.assertEqual(candidate.capture[2][1],
                         (D.instance + ".o_alu_rd_sel", f"({D.instance}.i_wb_rdt >> 10) & 30'h7"))

    def test_unmarked_misplaced_or_illegal_text_never_renders(self):
        for text, shape, error in (
            (SERV, None, h.TemporalUnsupported), (SERV, HOLD_SHAPE, h.Refused),
            ("!o_mdu_op", CAPTURE_SHAPE, h.TemporalUnsupported),
            (hold_tests.hold_text("i_wb_en", ["o_rd_op"]), CAPTURE_SHAPE, h.TemporalUnsupported),
            ("(clk == 1'b1) |=> (o_rd_op == $past(i_wb_en))", CAPTURE_SHAPE, h.Refused),
            ("(i_wb_en == 1'b1) |=> (o_rd_op == $past(o_dbus_en))", CAPTURE_SHAPE, h.Refused),
            ("(i_wb_en == 1'b1) |=> (o_rd_op == $past(i_wb_rdt + 30'h1))", CAPTURE_SHAPE, h.TemporalUnsupported),
            ("(i_wb_en == 1'b1) |=> (o_rd_op == $past(i_wb_rdt[2]))", CAPTURE_SHAPE, h.TemporalUnsupported),
        ):
            with self.subTest(text=text[:40], shape=shape), self.assertRaises(error):
                h.check_contract(text, D, shape)

    def test_contract_file_provider_rendering_and_transfer(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "contracts.json"
            old = [{"name": "a", "expression": "!o_mdu_op"}]
            path.write_text(json.dumps({"contracts": old}))
            old_script = native.provider_script(sh.NativeRendering.JOB, D, native.load_contracts(path, D)[0])
            path.write_text(json.dumps({"contracts": old + [
                {"name": "b", "expression": SERV, "shape": CAPTURE_SHAPE}, {"name": "c", "expression": SERV}]}))
            supported, unsupported = native.load_contracts(path, D)
            self.assertEqual([(c["name"], c.get("shape")) for c in supported], [("a", None), ("b", CAPTURE_SHAPE)])
            self.assertEqual([c["name"] for c in unsupported], ["c"])
            script = native.provider_script(sh.NativeRendering.JOB, D, supported).decode()
            added = [line for line in script.split("\n") if line not in old_script.decode().split("\n")]
            self.assertEqual(added, [f"assert -name civ_hp_b {{{SERV}}}", "civ::prove civ_hp_b provider_contract"])
        checks = {"module": True, "clock_alias": True, "connected_parameters": sh.LOCAL_PARAMETERS}
        contract = dict(sh.ConsumerTransfer.CONTRACT, shape=CAPTURE_SHAPE)
        self.assertIn("capture_v1 C relates only the instance's own input values",
                      native.transfer_check(checks, [contract], D)["support"])
        self.assertNotIn("capture_v1", native.transfer_check(checks, [sh.ConsumerTransfer.CONTRACT], D)["support"])


class EndToEnd(unittest.TestCase):
    """Bridge request -> response -> native contracts file -> provider proof -> certified import."""

    def setUp(self):
        self.bridge = br.BridgeTest("test_request_is_a_typed_vector_contract_request")
        self.bridge.setUp()
        self.addCleanup(self.bridge.doCleanups)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = sh.Workspace(self.tmp.name)
        self.e2e = hold_tests.EndToEnd("test_exact_formula_transfers_from_response_to_consumer")
        self.e2e.ws, self.e2e.tmp = self.ws, self.tmp

    def convert(self, shapes, text=SERV, signals=SERV_SIGNALS):
        request = self.bridge.build(shapes=shapes)
        path = self.bridge.root / f"request-{'-'.join(shapes) or 'none'}.json"
        path.write_bytes(request.payload)
        response = self.bridge.respond([self.bridge.candidate(text, list(signals))])
        return br.bridge.convert(path, response, "claude-cli:claude-opus-5-5", generation.digest(request.payload))

    def test_request_context_states_the_template_generically_and_hold_only_is_unchanged(self):
        hold_only = self.bridge.build(shapes=[HOLD_SHAPE])
        self.assertNotIn(b"capture", hold_only.payload)
        both = json.loads(self.bridge.build(shapes=[HOLD_SHAPE, CAPTURE_SHAPE]).payload)
        reverse = json.loads(self.bridge.build(shapes=[CAPTURE_SHAPE, HOLD_SHAPE]).payload)
        self.assertEqual(both["context"]["contract_shapes"], ALL)
        self.assertEqual(reverse["context"]["contract_shapes"], ALL)      # canonical order
        grammar = both["context"]["contract_grammar"]
        self.assertEqual(grammar["shapes"][HOLD_SHAPE],
                         json.loads(hold_only.payload)["context"]["contract_grammar"]["shapes"][HOLD_SHAPE])
        template = grammar["shapes"][CAPTURE_SHAPE]
        self.assertIn("declared index lsb+k", template["vectors"])
        self.assertEqual((template["max_characters"], template["max_characters_per_argument"]),
                         (MAX_CAPTURE_EXPRESSION, MAX_CAPTURE_ARGUMENT))
        self.assertNotIn("i_wb", json.dumps(template))
        self.assertIn("templates in context.contract_grammar.shapes", both["instructions"])
        only = json.loads(self.bridge.build(shapes=[CAPTURE_SHAPE]).payload)["context"]
        self.assertEqual(only["contract_shapes"], ["single_cycle", CAPTURE_SHAPE])
        self.assertEqual(set(only["contract_grammar"]["shapes"]), {CAPTURE_SHAPE})
        with self.assertRaises(br.bridge.Refused):
            self.bridge.build(shapes=[CAPTURE_SHAPE, CAPTURE_SHAPE])

    def test_capture_converts_only_under_its_opt_in_and_transfers_verbatim(self):
        self.assertEqual(self.convert([])[0], "inadmissible")
        status, out = self.convert([HOLD_SHAPE])
        self.assertEqual((status, out["contracts"]), ("inadmissible", []))   # never imported as hold
        status, out = self.convert([HOLD_SHAPE, CAPTURE_SHAPE])
        self.assertEqual(status, "contracts")
        (entry,) = out["contracts"]
        self.assertEqual((entry["expression"], entry["shape"]), (SERV, CAPTURE_SHAPE))
        phase_dir, record = self.e2e.provider(json_bytes(out))
        self.assertTrue(record["usable"], record["problems"])
        self.assertEqual(record["certified"][0]["shape"], CAPTURE_SHAPE)
        self.assertIn(f"{{{SERV}}}", (phase_dir / "script.tcl").read_text())
        (contract,) = native.load_certified(self.ws.job, [phase_dir], D, self.ws.workspace)
        self.assertEqual((contract["expression"], contract["shape"]), (SERV, CAPTURE_SHAPE))
        self.assertEqual(contract["consumer_expression"], h.bind(SERV, D, "consumer", CAPTURE_SHAPE))
        self.assertIn(f"{{{contract['consumer_expression']}}}",
                      native.consumer_script(self.ws.job, D, [contract]).decode())
        # Dropped shape metadata never imports.
        unmarked = json.loads(json_bytes(out))
        unmarked["contracts"][0].pop("shape")
        (phase_dir / native.CONTRACTS_FILE).write_bytes(json_bytes(unmarked))
        with self.assertRaises(ValueError):
            native.load_certified(self.ws.job, [phase_dir], D, self.ws.workspace)

    def test_false_capture_is_refuted_by_its_provider_and_never_imported(self):
        _, out = self.convert([HOLD_SHAPE, CAPTURE_SHAPE])
        phase_dir, record = self.e2e.provider(json_bytes(out), status="cex")
        self.assertEqual(record["contracts"][0]["verdict"], "local_cex")
        with self.assertRaises(ValueError):
            native.load_certified(self.ws.job, [phase_dir], D, self.ws.workspace)


class ProviderPrompt(unittest.TestCase):
    def test_variant_only_under_capture_and_generic(self):
        self.assertIn(claude_provider.VECTOR_HOLD_CONTRACT_PROMPT,
                      claude_provider.render_prompt(request(["single_cycle", HOLD_SHAPE])))
        self.assertIn(claude_provider.VECTOR_CONTRACT_PROMPT, claude_provider.render_prompt(request(None)))
        for shapes in (ALL, ["single_cycle", CAPTURE_SHAPE]):
            prompt = claude_provider.render_prompt(request(shapes))
            self.assertIn(claude_provider.VECTOR_TEMPLATE_CONTRACT_PROMPT, prompt)
            self.assertNotIn(claude_provider.VECTOR_HOLD_CONTRACT_PROMPT, prompt)
        text = claude_provider.VECTOR_TEMPLATE_CONTRACT_PROMPT
        for leak in (b"i_wb", b"decode", b"hold_v1", b"capture_v1", b"1'b"):
            self.assertNotIn(leak, text)
        schema = claude_provider.candidate_schema(3, CONTRACT_CANDIDATES, generation.contract_dialect(request(ALL)),
                                                  tuple(ALL))
        self.assertEqual(schema["properties"]["candidates"]["items"]["properties"]["expression"]["maxLength"],
                         MAX_CAPTURE_EXPRESSION)


class LoopOptIn(unittest.TestCase):
    def test_policy_sets_and_explicit_cli_opt_in(self):
        for shapes in ([], ["hold_v1"], ["hold_v1", "capture_v1"]):
            serv_bc_loop.check_policy(dict(serv_bc_loop.DEFAULT_POLICY, shapes=shapes))
        for shapes in (["capture_v1"], ["capture_v1", "hold_v1"], ["hold_v1", "capture_v1", "x"]):
            with self.subTest(shapes=shapes), self.assertRaises(ValueError):
                serv_bc_loop.check_policy(dict(serv_bc_loop.DEFAULT_POLICY, shapes=shapes))
        self.assertEqual(serv_bc_loop.DEFAULT_POLICY["shapes"], ["hold_v1"])
        with tempfile.TemporaryDirectory() as root:
            for flag, expected in (([], ["hold_v1"]), (["--enable-capture"], ["hold_v1", "capture_v1"])):
                ops = loop_tests.FakeOps(Path(root) / f"r{len(flag)}", [loop_tests.both(loop_tests.CEX)],
                                         [loop_tests.SP] * 2)
                directory = Path(root) / f"loop{len(flag)}"
                with mock.patch("builtins.print"):
                    serv_bc_loop.main(["init", "--loop", str(directory), "--job", str(ops.job), *flag], ops=ops)
                loop = serv_bc_loop.Loop(directory, ops)
                self.assertEqual(loop.load()["policy"]["shapes"], expected)
                loop.step()
                (request_call,) = [c for c in ops.calls if c[0] == "request"]
                self.assertEqual(request_call[4], tuple(expected))   # what NativeOps hands build_request


if __name__ == "__main__":
    unittest.main()
