"""Offline tests for the opt-in prev_v1 contract shape `(<P>) |=> (<Q>)`.

Generic port names are used where the logic is generic; the SERV integration reuses the existing
native and bridge fixtures (hand-written events and run directories, not evidence about the tool).
Every prev_v1 text here is a test string: none is offered to a model, presented as a proposed contract,
or claimed true of any design.
"""

import contextlib
import io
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
    CAPTURE_SHAPE, HOLD_SHAPE, MAX_PREV_EXPRESSION, MAX_PREV_PART, PREV_SHAPE, contract_template,
    json_bytes, prev_v1_shape, validate_response,
)
import test_capture_contract_shape as cap
import test_serv_hierarchy_request as br
import test_hold_contract_shape as hold_tests
import test_serv_bc_loop as loop_tests
import test_serv_hierarchy as sh

PORTS = dict(hold_tests.PORTS)          # en(1,in) wide(4,in) q(2,out) r(1,out) odd(1,None)
D = h.DECODE
ALL = ["single_cycle", HOLD_SHAPE, CAPTURE_SHAPE, PREV_SHAPE]
TEXT = "(en == 1'b1 && (wide & 4'h3) != 4'h0) |=> (q != 2'b00 || r == 1'b1)"


class Matcher(unittest.TestCase):
    def test_two_parenthesized_sides_around_one_top_level_implication(self):
        self.assertEqual(prev_v1_shape(TEXT, PORTS),
                         ("en == 1'b1 && (wide & 4'h3) != 4'h0", "q != 2'b00 || r == 1'b1"))
        self.assertEqual(prev_v1_shape("( r )|=>( !en )", PORTS), ("r", "!en"))
        # Outputs and inputs may appear on either side.
        self.assertEqual(prev_v1_shape("(q == 2'b01) |=> (q == 2'b10 && wide != 4'h0)", PORTS)[1],
                         "q == 2'b10 && wide != 4'h0")

    def test_anything_else_is_not_the_template(self):
        for text in (
            "en == 1'b1 |=> (r == 1'b1)", "(en == 1'b1) |=> r == 1'b1",          # side not parenthesized
            "(en) && (r) |=> (q == 2'b00)", "(en) |=> (r) && (q == 2'b00)",          # extra top-level structure
            "(en) |=> (r) |=> (en)", "(en) |-> (r)", "(en) |=> ##1 (r)",
            "(en) |=> (q == $past(q))", "(en == 1'b1) |=> (q == $past(wide))",       # hold / capture forms
            "(en) |=> ($past(r))", "(en) |=> (r))", "((en) |=> (r)", "(en) |=> ()", "() |=> (r)",
            "q == 2'b00", "(en) |=> (r);", "(en) |=> (r[0])",
        ):
            with self.subTest(text=text):
                try:
                    found = prev_v1_shape(text, PORTS)
                except ValueError:
                    continue      # refused with a reason is also "not admitted"
                self.assertIsNone(found)

    def test_template_with_wrong_names_or_length_is_refused_with_a_reason(self):
        for text, reason in (("(en == 1'b1) |=> (clk == 1'b1)", "clk, which is not a declared interface port"),
                             ("(foo) |=> (r)", "foo, which is not"),
                             ("(1'b1) |=> (r)", "antecedent reads no declared interface port"),
                             ("(en) |=> (2'b00 == 2'b00)", "consequent reads no declared interface port")):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, reason):
                prev_v1_shape(text, PORTS)
        long_side = " || ".join(["wide == 4'h1"] * 20)
        self.assertGreater(len(long_side), MAX_PREV_PART)
        with self.assertRaisesRegex(ValueError, f"within {MAX_PREV_PART}"):
            prev_v1_shape(f"({long_side}) |=> (r)", PORTS)
        with self.assertRaisesRegex(ValueError, f"within {MAX_PREV_EXPRESSION}"):
            prev_v1_shape(f"({long_side} {' ' * MAX_PREV_EXPRESSION}) |=> (r)", PORTS)

    def test_disjoint_from_hold_and_capture_and_needs_its_own_opt_in(self):
        hold, capture = "(en == 1'b0) |=> (q == $past(q))", "(en == 1'b1) |=> (q == $past(wide))"
        self.assertEqual(contract_template(hold, PORTS, ALL)[0], HOLD_SHAPE)
        self.assertEqual(contract_template(capture, PORTS, ALL)[0], CAPTURE_SHAPE)
        self.assertEqual(contract_template(TEXT, PORTS, ALL)[0], PREV_SHAPE)
        for shapes in (["single_cycle"], ["single_cycle", CAPTURE_SHAPE]):
            self.assertEqual(contract_template(TEXT, PORTS, shapes), (None, None))
        self.assertIsNone(prev_v1_shape(hold, PORTS))
        self.assertIsNone(prev_v1_shape(capture, PORTS))


class GenerationAdmission(unittest.TestCase):
    SIGNALS = ["en", "q", "r", "wide"]

    def test_opt_in_signals_and_side_grammar(self):
        answer = hold_tests.answer((TEXT, self.SIGNALS))
        for shapes in (None, ["single_cycle", HOLD_SHAPE, CAPTURE_SHAPE]):
            with self.subTest(shapes=shapes), self.assertRaises(ValueError):
                validate_response(cap.request(shapes), answer)
        for shapes in (["single_cycle", PREV_SHAPE], ALL):
            (candidate,) = validate_response(cap.request(shapes), answer)["candidates"]
            self.assertEqual((candidate.expression, sorted(candidate.signals)), (TEXT, self.SIGNALS))
        opted = cap.request(ALL)
        for text, signals, reason in (
            (TEXT, ["en", "q", "r"], "both prev_v1 sides read"),
            (TEXT, self.SIGNALS + ["odd"], "both prev_v1 sides read"),
            ("(wide == 3'h1) |=> (r)", ["r", "wide"], "declared interface width"),
            ("(wide >> 9 == 4'h0) |=> (r)", ["r", "wide"], "Shift amount"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, reason):
                validate_response(opted, hold_tests.answer((text, signals)))
        # Hold and capture keep their own admission inside the same request.
        (held,) = validate_response(opted, hold_tests.answer((hold_tests.HOLD, ["en", "q", "r"])))["candidates"]
        self.assertEqual(held.expression, hold_tests.HOLD)
        self.assertEqual(generation.contract_shapes(opted), tuple(ALL))


def witness(frames):
    signals = (blk.Signal("t.en", 1), blk.Signal("t.d", 4, 2), blk.Signal("t.q", 2))
    return blk.Witness("initialized_cex", signals, tuple(frames), ("",) * len(frames), "t.bad == 1'b1")


class GateLowering(unittest.TestCase):
    PORTS = {"en": (1, "input"), "d": (4, "input"), "q": (2, "output")}
    BIND = {"en": "t.en", "d": "t.d", "q": "t.q"}
    TEXT = "(en == 1'b1 && q == 2'b01) |=> (q != 2'b11 || (d >> 1) == 4'h0)"

    def candidate(self, text=TEXT):
        return blk.Candidate.prev_v1("p1", text, self.PORTS, self.BIND)

    def test_each_in_window_frame_reads_the_antecedent_one_frame_before(self):
        w = witness([{"t.en": "1", "t.q": "01"}, {"t.q": "11"}, {"t.en": "0"}])
        frames = blk.sequence(w, [self.candidate()]).split(" ##1 ")
        term = "((!$past(t.en == 1'b1 && t.q == 2'b01)) || (t.q != 2'b11 || (t.d >> 1) == 4'h0))"
        self.assertNotIn("$past", frames[0])                       # nothing required at the window's first frame
        self.assertEqual(frames[1].count(term), 1)
        self.assertEqual(frames[2].count(term), 1)
        self.assertIn("(t.bad == 1'b1)", frames[2])
        single = witness([{"t.en": "1", "t.q": "00"}])
        self.assertEqual(blk.sequence(single, [self.candidate()]), blk.sequence(single, []))

    def test_identity_shape_and_unchanged_identities_of_other_shapes(self):
        prev = self.candidate()
        self.assertEqual(prev.identity()["prev"], ["t.en == 1'b1 && t.q == 2'b01", "t.q != 2'b11 || (t.d >> 1) == 4'h0"])
        self.assertEqual(prev.shape, PREV_SHAPE)
        hold = blk.Candidate.hold_v1("h1", "(en == 1'b0) |=> (q == $past(q))", self.PORTS, self.BIND)
        self.assertEqual(set(hold.identity()), {"role", "text", "hold"})
        self.assertEqual(set(blk.Candidate("x1", "contract", "t.q == 2'b00").identity()), {"role", "text", "hold"})

    def test_malformed_or_unbound_lowerings_are_refused(self):
        for text in ("(en == 1'b0) |=> (q == $past(q))", "q == 2'b00"):
            with self.subTest(text=text), self.assertRaisesRegex(blk.Refused, "not the prev_v1"):
                self.candidate(text)
        with self.assertRaises(blk.Refused):
            blk.Candidate.prev_v1("p1", self.TEXT, self.PORTS, {"en": "t.en", "q": "t.q"})
        with self.assertRaises(blk.Refused):
            blk.Candidate("p2", "helper", "x", prev=("t.en", "t.q == 2'b00"))
        with self.assertRaises(blk.Refused):
            blk.Candidate("p3", "contract", "x", prev=("t.en",))


class ResetSemantics(unittest.TestCase):
    """prev_v1 has no reset or first-sample guard anywhere: the free provider proves it from every state
    with every input free (a reset input, when a boundary has one, is just another free input), so the
    unguarded relation also holds on reset cycles of the connected design and is assumed there as is."""

    def test_reset_anchored_frames_carry_the_same_unguarded_term(self):
        signals = (blk.Signal("t.en", 1), blk.Signal("t.d", 4, 2), blk.Signal("t.q", 2))
        w = blk.Witness("initialized_cex", signals, ({"t.en": "1", "t.q": "01"}, {"t.q": "11"}, {"t.q": "00"}),
                        ("reset", "reset", "!reset"), "t.bad == 1'b1")
        candidate = blk.Candidate.prev_v1("p1", GateLowering.TEXT, GateLowering.PORTS, GateLowering.BIND)
        frames = blk.sequence(w, [candidate]).split(" ##1 ")
        term = "((!$past(t.en == 1'b1 && t.q == 2'b01)) || (t.q != 2'b11 || (t.d >> 1) == 4'h0))"
        self.assertTrue(frames[0].startswith("(reset") and "$past" not in frames[0])
        self.assertTrue(frames[1].startswith("(reset") and frames[1].count(term) == 1)
        self.assertTrue(frames[2].startswith("(!reset") and frames[2].count(term) == 1)

    def test_rendered_assertion_and_assumption_are_the_bare_template(self):
        for side in ("provider", "consumer"):
            with self.subTest(side=side):
                bound = h.bind(SERV, D, side, PREV_SHAPE)
                self.assertNotIn("disable", bound)
                self.assertNotIn("reset", bound)
                self.assertEqual(bound.count("|=>"), 1)


SERV = "(i_wb_en == 1'b1 && o_rd_op == 1'b0) |=> (o_rd_op == 1'b0 || (i_wb_rdt & 30'h4) == 30'h4)"
SERV_SIGNALS = ["i_wb_en", "i_wb_rdt", "o_rd_op"]


class NativeAdmission(unittest.TestCase):
    def test_marked_text_is_admitted_bound_verbatim_and_lowered(self):
        self.assertEqual(h.check_contract(SERV, D, PREV_SHAPE), tuple(SERV_SIGNALS))
        self.assertEqual(h.bind(SERV, D, "provider", PREV_SHAPE), SERV)
        consumer = h.bind(SERV, D, "consumer", PREV_SHAPE)
        self.assertEqual(consumer, SERV.replace("i_wb", D.instance + ".i_wb").replace("o_", D.instance + ".o_"))
        (candidate,), _, _ = native.gate_candidates({"contracts": [
            {"name": "a", "expression": SERV, "shape": PREV_SHAPE}]}, D)
        self.assertEqual(candidate.prev[0], f"{D.instance}.i_wb_en == 1'b1 && {D.instance}.o_rd_op == 1'b0")

    def test_unmarked_misplaced_or_illegal_text_never_renders(self):
        for text, shape, error in (
            (SERV, None, h.TemporalUnsupported), (SERV, HOLD_SHAPE, h.Refused),
            (SERV, CAPTURE_SHAPE, h.TemporalUnsupported), ("!o_mdu_op", PREV_SHAPE, h.TemporalUnsupported),
            ("(clk == 1'b1) |=> (o_rd_op == 1'b0)", PREV_SHAPE, h.Refused),
            ("(i_wb_en) |=> (o_rd_op == i_wb_rdt[2])", PREV_SHAPE, h.TemporalUnsupported),
            ("(i_wb_en) |=> (o_rd_op + 1'b1)", PREV_SHAPE, h.Refused),
        ):
            with self.subTest(text=text[:40], shape=shape), self.assertRaises(error):
                h.check_contract(text, D, shape)

    def test_provider_rendering_and_transfer_note(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "contracts.json"
            old = [{"name": "a", "expression": "!o_mdu_op"}]
            path.write_text(json.dumps({"contracts": old}))
            old_script = native.provider_script(sh.NativeRendering.JOB, D, native.load_contracts(path, D)[0])
            path.write_text(json.dumps({"contracts": old + [{"name": "b", "expression": SERV, "shape": PREV_SHAPE}]}))
            supported, _ = native.load_contracts(path, D)
            script = native.provider_script(sh.NativeRendering.JOB, D, supported).decode()
            added = [line for line in script.split("\n") if line not in old_script.decode().split("\n")]
            self.assertEqual(added, [f"assert -name civ_hp_b {{{SERV}}}", "civ::prove civ_hp_b provider_contract"])
        checks = {"module": True, "clock_alias": True, "connected_parameters": sh.LOCAL_PARAMETERS}
        contract = dict(sh.ConsumerTransfer.CONTRACT, shape=PREV_SHAPE)
        self.assertIn("a prev_v1 C relates the instance's own port values", native.transfer_check(checks, [contract], D)["support"])
        self.assertNotIn("prev_v1", native.transfer_check(checks, [sh.ConsumerTransfer.CONTRACT], D)["support"])


class EndToEnd(cap.EndToEnd):
    """Bridge request -> response -> native contracts file -> provider proof -> certified import."""

    test_request_context_states_the_template_generically_and_hold_only_is_unchanged = None
    test_capture_converts_only_under_its_opt_in_and_transfers_verbatim = None
    test_false_capture_is_refuted_by_its_provider_and_never_imported = None

    def test_request_adds_only_the_prev_template_to_the_capture_request(self):
        base = json.loads(self.bridge.build(shapes=[HOLD_SHAPE, CAPTURE_SHAPE]).payload)
        both = json.loads(self.bridge.build(shapes=[HOLD_SHAPE, CAPTURE_SHAPE, PREV_SHAPE]).payload)
        self.assertEqual(both["context"]["contract_shapes"], ALL)
        grammar = both["context"]["contract_grammar"]
        self.assertEqual(set(grammar["shapes"]), {HOLD_SHAPE, CAPTURE_SHAPE, PREV_SHAPE})
        self.assertEqual(grammar["shapes"][PREV_SHAPE]["template"], "(<P>) |=> (<Q>)")
        self.assertNotIn("i_wb", json.dumps(grammar["shapes"][PREV_SHAPE]))
        # Everything else is the capture request byte for byte (after removing the prev additions).
        grammar["shapes"].pop(PREV_SHAPE)
        grammar["max_characters"].pop(PREV_SHAPE)
        both["context"]["contract_shapes"].remove(PREV_SHAPE)
        grammar["shape"] = grammar["shape"].replace(", " + PREV_SHAPE, "")
        for doc in (base, both):
            doc["context"].pop("context_sha256")
        self.assertEqual(both, base)
        only = json.loads(self.bridge.build(shapes=[PREV_SHAPE]).payload)["context"]
        self.assertEqual(only["contract_shapes"], ["single_cycle", PREV_SHAPE])

    def test_cli_shape_option_writes_the_same_request(self):
        output = self.bridge.root / "cli-prev.json"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(br.bridge.main(["request", "--job", str(self.bridge.job), "--consumer",
                                             str(self.bridge.consumer_dir), "--replay", str(self.bridge.replay_dir),
                                             "--shape", PREV_SHAPE, "--output", str(output)]), 0)
        direct = br.bridge.build_request(self.bridge.job, self.bridge.consumer_dir, self.bridge.replay_dir,
                                         shapes=[PREV_SHAPE])
        self.assertEqual(output.read_bytes(), direct.payload)
        self.assertIn(PREV_SHAPE, json.loads(direct.payload)["context"]["contract_shapes"])

    def test_prev_converts_only_under_its_opt_in_proves_and_imports_verbatim(self):
        self.assertEqual(self.convert([], SERV, SERV_SIGNALS)[0], "inadmissible")
        self.assertEqual(self.convert([HOLD_SHAPE, CAPTURE_SHAPE], SERV, SERV_SIGNALS)[0], "inadmissible")
        status, out = self.convert([HOLD_SHAPE, CAPTURE_SHAPE, PREV_SHAPE], SERV, SERV_SIGNALS)
        self.assertEqual(status, "contracts")
        (entry,) = out["contracts"]
        self.assertEqual((entry["expression"], entry["shape"]), (SERV, PREV_SHAPE))
        phase_dir, record = self.e2e.provider(json_bytes(out))
        self.assertTrue(record["usable"], record["problems"])
        self.assertEqual(record["certified"][0]["shape"], PREV_SHAPE)
        (contract,) = native.load_certified(self.ws.job, [phase_dir], D, self.ws.workspace)
        self.assertEqual(contract["consumer_expression"], h.bind(SERV, D, "consumer", PREV_SHAPE))
        self.assertIn(f"{{{contract['consumer_expression']}}}", native.consumer_script(self.ws.job, D, [contract]).decode())

    def test_false_prev_is_refuted_by_its_provider_and_never_imported(self):
        _, out = self.convert([HOLD_SHAPE, CAPTURE_SHAPE, PREV_SHAPE], SERV, SERV_SIGNALS)
        phase_dir, record = self.e2e.provider(json_bytes(out), status="cex")
        self.assertEqual(record["contracts"][0]["verdict"], "local_cex")
        with self.assertRaises(ValueError):
            native.load_certified(self.ws.job, [phase_dir], D, self.ws.workspace)


class ProviderPrompt(unittest.TestCase):
    def test_prev_uses_the_generic_template_prompt_and_its_length(self):
        for shapes in (ALL, ["single_cycle", PREV_SHAPE]):
            with self.subTest(shapes=shapes):
                self.assertIn(claude_provider.VECTOR_TEMPLATE_CONTRACT_PROMPT,
                              claude_provider.render_prompt(cap.request(shapes)))
        schema = claude_provider.candidate_schema(3, generation.CONTRACT_CANDIDATES,
                                                  generation.contract_dialect(cap.request(["single_cycle", PREV_SHAPE])),
                                                  ("single_cycle", PREV_SHAPE))
        self.assertEqual(schema["properties"]["candidates"]["items"]["properties"]["expression"]["maxLength"],
                         MAX_PREV_EXPRESSION)



class LoopOptIn(unittest.TestCase):
    def test_policy_sets_and_explicit_cli_opt_in(self):
        for shapes in ([], ["hold_v1"], ["hold_v1", "capture_v1"], ["hold_v1", "capture_v1", "prev_v1"]):
            serv_bc_loop.check_policy(dict(serv_bc_loop.DEFAULT_POLICY, shapes=shapes))
        for shapes in (["prev_v1"], ["hold_v1", "prev_v1"], ["capture_v1", "prev_v1"],
                       ["hold_v1", "prev_v1", "capture_v1"], ["hold_v1", "capture_v1", "prev_v1", "x"]):
            with self.subTest(shapes=shapes), self.assertRaises(ValueError):
                serv_bc_loop.check_policy(dict(serv_bc_loop.DEFAULT_POLICY, shapes=shapes))
        self.assertEqual(serv_bc_loop.DEFAULT_POLICY["shapes"], ["hold_v1"])
        with tempfile.TemporaryDirectory() as root:
            for flag, expected in (([], ["hold_v1"]), (["--enable-capture"], ["hold_v1", "capture_v1"]),
                                   (["--enable-prev"], ["hold_v1", "capture_v1", "prev_v1"]),
                                   (["--enable-capture", "--enable-prev"], ["hold_v1", "capture_v1", "prev_v1"])):
                ops = loop_tests.FakeOps(Path(root) / f"r{'-'.join(flag)}", [loop_tests.both(loop_tests.CEX)],
                                         [loop_tests.SP] * 2)
                directory = Path(root) / f"loop{'-'.join(flag)}"
                with mock.patch("builtins.print"):
                    serv_bc_loop.main(["init", "--loop", str(directory), "--job", str(ops.job), *flag], ops=ops)
                loop = serv_bc_loop.Loop(directory, ops)
                self.assertEqual(loop.load()["policy"]["shapes"], expected)
                loop.step()
                (request_call,) = [c for c in ops.calls if c[0] == "request"]
                self.assertEqual(request_call[4], tuple(expected))   # what NativeOps hands build_request

    def test_a_saved_loop_keeps_its_own_policy(self):
        """Loops initialized before this option (default or capture) still load unchanged."""
        with tempfile.TemporaryDirectory() as root:
            for flag in ([], ["--enable-capture"]):
                ops = loop_tests.FakeOps(Path(root) / f"r{len(flag)}", [loop_tests.both(loop_tests.CEX)],
                                         [loop_tests.SP] * 2)
                directory = Path(root) / f"loop{len(flag)}"
                with mock.patch("builtins.print"):
                    serv_bc_loop.main(["init", "--loop", str(directory), "--job", str(ops.job), *flag], ops=ops)
                before = (directory / serv_bc_loop.FILE).read_bytes()
                serv_bc_loop.Loop(directory, ops).load()
                self.assertEqual((directory / serv_bc_loop.FILE).read_bytes(), before)
                self.assertNotIn(b"prev_v1", before)

if __name__ == "__main__":
    unittest.main()
