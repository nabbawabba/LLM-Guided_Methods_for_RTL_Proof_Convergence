"""Offline tests for the Stage V opt-ins: the rf_ram_if boundary, the hist_v1 contract shape and the
behind-the-cut provider scope.

Every contract text here is a test string. None is offered to a model or claimed true of a design
(the native evidence for the four Stage R laws is the Stage V rehearsal, not this file).
"""

import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from civ import blocking as blk
from civ import generation, serv_bc_loop
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
from civ import serv_hierarchy_request as bridge
from civ.generation import (
    CAPTURE_SHAPE, HIST_SHAPE, HOLD_SHAPE, MAX_HIST_DEPTH, MAX_HIST_EXPRESSION, PREV_SHAPE, contract_template,
    hist_v1_shape, validate_response,
)
import test_hold_contract_shape as hold_tests
import test_serv_bc_loop as loop_tests

PORTS = dict(hold_tests.PORTS)          # en(1,in) wide(4,in) q(2,out) r(1,out) odd(1,None)
ALL = ["single_cycle", HOLD_SHAPE, CAPTURE_SHAPE, PREV_SHAPE, HIST_SHAPE]
TEXT = "en || !r || ($past(wide, 2) != 4'h0 && !$past(en, 1)) || $past(q == 2'b01, 3)"
B = h.BOUNDARIES["rf_ram_if"]
READY = "i_rst || !o_ready || i_wreq || ($past(i_rreq, 2) && !$past(i_rst, 1) && !$past(i_rst, 2))"
SERIAL = ("i_rst || $past(i_rst, 1) || $past(i_rreq, 2) || ($past(i_rreg1, 1) != 6'h00) "
          "|| ($past(i_rreg1, 2) != 6'h00) || !o_rdata1")
PREPARED = os.environ.get("CIV_RFRAM_PREPARED")   # optional: a prepared SERV job directory


class Grammar(unittest.TestCase):
    def test_skeleton_arguments_depth_and_names(self):
        skeleton, pasts, depth, names = hist_v1_shape(TEXT, PORTS)
        self.assertEqual(pasts, (("wide", 2), ("en", 1), ("q == 2'b01", 3)))
        self.assertEqual(depth, 3)
        self.assertEqual(set(names), {"en", "r", "wide", "q"})
        self.assertNotIn("$past", skeleton)
        self.assertIn("( q == 2'b01 )", skeleton.replace("(q == 2'b01)", "( q == 2'b01 )"))
        self.assertEqual(hist_v1_shape("$past( r ,1 )", PORTS)[1], (("r", 1),))

    def test_not_the_template_returns_none(self):
        for text in ("en || r", "(en) |=> (r)", "(en == 1'b0) |=> (q == $past(q))",
                     "(en == 1'b1) |=> (r == $past(wide))", "$past(en, 1) ## r", "en ; $past(en, 1)",
                     "$past(en, 1) |-> r", 42, None):
            with self.subTest(text=text):
                self.assertIsNone(hist_v1_shape(text, PORTS))

    def test_template_breaking_a_rule_is_refused_with_a_reason(self):
        for text, reason in (
            ("$past(en, 0)", "depth must be 1..3"),
            (f"$past(en, {MAX_HIST_DEPTH + 1})", "depth must be 1..3"),
            ("$past(en, 12)", "depth must be 1..3"),
            ("$past(en)", "write each history term"),
            ("$past(en, r)", "write each history term"),
            ("$past(en, 1, 2)", "write each history term"),
            ("$past($past(en, 1), 1)", "may not contain \\$past"),
            ("$past(, 1)", "empty \\$past argument"),
            ("$past(en, 1", "unbalanced"),
            ("$past en", "must be followed by"),
            ("en, $past(r, 1)", "comma may appear only"),
            ("$past(rgnt, 2) || r", "rgnt, which is not a declared interface port"),
            ("$past(clk, 1)", "clk, which is not"),
            (" || ".join(["$past(en, 1)"] * 17), "at most 16"),
            ("$past(en, 1) || " + "r || " * 100 + "r", f"within {MAX_HIST_EXPRESSION}"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, reason):
                hist_v1_shape(text, PORTS)

    def test_disjoint_from_the_other_templates_and_needs_its_own_opt_in(self):
        self.assertEqual(contract_template(TEXT, PORTS, ALL)[0], HIST_SHAPE)
        self.assertEqual(contract_template(TEXT, PORTS, ALL[:-1]), (None, None))
        for text, shape in (("(en == 1'b0) |=> (q == $past(q))", HOLD_SHAPE),
                            ("(en == 1'b1) |=> (q == $past(wide))", CAPTURE_SHAPE),
                            ("(en) |=> (r)", PREV_SHAPE)):
            self.assertEqual(contract_template(text, PORTS, ALL)[0], shape)

    def test_response_admission_signals_and_opt_in(self):
        answer = hold_tests.answer((TEXT, ["en", "q", "r", "wide"]))
        for shapes in (None, ["single_cycle", HOLD_SHAPE, CAPTURE_SHAPE, PREV_SHAPE]):
            with self.subTest(shapes=shapes), self.assertRaises(ValueError):
                validate_response(hold_tests.vector_request(shapes), answer)
        (candidate,) = validate_response(hold_tests.vector_request(ALL), answer)["candidates"]
        self.assertEqual(candidate.expression, TEXT)
        for text, signals, reason in (
            (TEXT, ["en", "q", "r"], "hist_v1 text reads in signals"),
            ("$past(wide, 1) == 4'h1F || r", ["wide", "r"], "does not fit"),
            ("$past(wide, 2) == 5'h1 || r", ["wide", "r"], "declared interface width"),
            ("$past(wide + 4'h1, 2) != 4'h0", ["wide"], "Unsupported|outside"),
            ("$past(nosuch, 1) || r", ["nosuch", "r"], "not a declared interface port"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, reason):
                validate_response(hold_tests.vector_request(ALL), hold_tests.answer((text, signals)))

    def test_contract_shapes_lists_hist_only_when_asked(self):
        self.assertEqual(generation.contract_shapes(hold_tests.vector_request(ALL)), tuple(ALL))
        self.assertEqual(generation.contract_shapes(hold_tests.vector_request(None)), ("single_cycle",))


class NativeAdmission(unittest.TestCase):
    def test_check_contract_bind_and_refusals_on_rf_ram_if(self):
        self.assertEqual(h.check_contract(READY, B, HIST_SHAPE), ("i_rreq", "i_rst", "i_wreq", "o_ready"))
        bound = h.bind(READY, B, "consumer", HIST_SHAPE)
        self.assertEqual(bound.count("wrapper.uut.rf_ram_if."), 6)
        self.assertIn("$past(wrapper.uut.rf_ram_if.i_rreq, 2)", bound)
        self.assertEqual(h.bind(READY, B, "provider", HIST_SHAPE), READY)
        for text in ("$past(rgnt, 2) || o_ready", "$past(i_rreq, 4) || o_ready", "$past(i_clk, 1) || o_ready",
                     "$past(i_rreq, 2) || wrapper.uut.rf_ram_if.rgnt"):
            with self.subTest(text=text), self.assertRaises(h.Refused):
                h.check_contract(text, B, HIST_SHAPE)
        # Unmarked, the same text is temporal and never rendered.
        with self.assertRaises(h.TemporalUnsupported):
            h.check_contract(READY, B)
        with self.assertRaises(h.TemporalUnsupported):
            h.check_contract("$stable(o_ready)", B, HIST_SHAPE)
        # hist_v1 is not admitted on a text without $past.
        with self.assertRaises(h.TemporalUnsupported):
            h.check_contract("!i_wreq || o_ready", B, HIST_SHAPE)
        self.assertEqual(h.check_contract("!i_wreq || o_ready", B), ("i_wreq", "o_ready"))

    def test_parse_contracts_records_the_shape(self):
        supported, unsupported = native.parse_contracts(
            {"contracts": [{"name": "c_a", "expression": READY, "shape": HIST_SHAPE},
                           {"name": "c_b", "expression": READY}]}, B)
        self.assertEqual([(c["name"], c.get("shape")) for c in supported], [("c_a", HIST_SHAPE)])
        self.assertEqual([c["name"] for c in unsupported], ["c_b"])


class Gate(unittest.TestCase):
    PORTS = {p.name: (p.width, p.direction) for p in B.ports if p.name != B.clock}
    BIND = {p.name: f"{B.instance}.{p.name}" for p in B.ports}

    def witness(self, n=4):
        signals = (blk.Signal(f"{B.instance}.o_ready", 1), blk.Signal(f"{B.instance}.i_rreq", 1))
        frames = tuple({f"{B.instance}.o_ready": "1", f"{B.instance}.i_rreq": "0"} for _ in range(n))
        anchors = tuple("reset" if j == 0 else "!reset" for j in range(n))
        return blk.Witness("initialized_cex", signals, frames, anchors, "bad")

    def test_term_on_every_frame_verbatim_and_host_bound(self):
        candidate = blk.Candidate.hist_v1("C1", READY, self.PORTS, self.BIND)
        self.assertEqual(candidate.shape, HIST_SHAPE)
        self.assertEqual(candidate.hist[1], 2)
        bound = h.bind(READY, B, "consumer", HIST_SHAPE)
        witness = self.witness()
        for index in range(4):
            self.assertEqual(candidate.terms(index, witness), [f"({bound})"])
        text = blk.sequence(witness, (candidate,))
        self.assertEqual(text.count(f"({bound})"), 4)
        self.assertTrue(text.startswith("(reset && "))
        self.assertEqual(candidate.identity()["hist"], [bound, 2])

    def test_other_identities_unchanged_and_malformed_refused(self):
        prev = blk.Candidate.prev_v1("P", "(en) |=> (r)", PORTS, {n: f"x.{n}" for n in PORTS})
        self.assertNotIn("hist", prev.identity())
        for hist in (("x", 4), ("x",), ("{x}", 1)):
            with self.subTest(hist=hist), self.assertRaises(blk.Refused):
                blk.Candidate("C", "contract", "t", hist=hist)
        with self.assertRaises(blk.Refused):
            blk.Candidate("C", "helper", "t", hist=("x", 1))
        with self.assertRaises(blk.Refused):
            blk.Candidate.hist_v1("C", "o_ready", self.PORTS, self.BIND)
        with self.assertRaises(blk.Refused):
            blk.Candidate.hist_v1("C", READY, self.PORTS, {"o_ready": "x"})

    def test_gate_candidates_lower_hist(self):
        (candidate,), supported, _ = native.gate_candidates(
            {"contracts": [{"name": "c_r", "expression": READY, "shape": HIST_SHAPE}]}, B)
        self.assertEqual(candidate.shape, HIST_SHAPE)


class Boundary(unittest.TestCase):
    def test_table(self):
        self.assertEqual((len(B.ports), len(B.outputs), B.output_bits, B.state_bits), (21, 8, 27, 19))
        self.assertEqual(B.provider_scope, "behind_cut")
        self.assertEqual(B.behind_cut_cut, "wrapper.uut.cpu")
        self.assertIn(B.instance, h.HIERARCHY)
        for key in ("decode", "alu", "rf_ram"):
            other = h.BOUNDARIES[key]
            self.assertEqual((other.provider_scope, other.behind_cut_cut, other.width_terms,
                              other.unelaborated_state), ("module", "", (), ()))
        self.assertEqual(h.expected_state_bits(B)[:6], ("rgnt", "rcnt[0]", "rcnt[1]", "rcnt[2]", "rcnt[3]",
                                                         "rcnt[4]"))
        self.assertEqual(h.normalize_bit("rdata1[0]", B), "rdata1")

    def test_chained_width_bounds_only_extend(self):
        params = {"width": 2, "W": 1, "raw": 6}
        self.assertEqual(h._eval_bounds("width+W-1:0", params), (2, 0))
        self.assertEqual(h._eval_bounds("width-1-W:0", params), (0, 0))
        self.assertEqual(h._eval_bounds("raw-1:0", params), (5, 0))
        for expr in ("width*W:0", "width+(W):0", "x+W-1:0"):
            with self.subTest(expr=expr), self.assertRaises(h.Refused):
                h._eval_bounds(expr, params)

    @unittest.skipUnless(PREPARED, "CIV_RFRAM_PREPARED (a prepared SERV job directory) not set")
    def test_source_check_on_prepared_bytes(self):
        prepared = Path(PREPARED)
        check = h.verify_source(B, (prepared / B.source_file).read_text(), (prepared / B.parent_file).read_text())
        self.assertEqual(check, {"ports": 21, "outputs": 8, "output_bits": 27, "state_bits": 19,
                                 "instantiation_matches": True})
        text = (prepared / B.source_file).read_text().replace("begin : gen_wtrig_ratio_neq_2", "begin : other")
        with self.assertRaisesRegex(h.Refused, "wtrig0_r"):
            h.verify_source(B, text, (prepared / B.parent_file).read_text())

    def test_source_check_on_a_fixture(self):
        module = """module serv_rf_ram_if #(parameter width=8, parameter W = 1, parameter reset_strategy="MINI",
          parameter csr_regs=4, parameter B=W-1, parameter raw=$clog2(32+csr_regs), parameter l2w=$clog2(width),
          parameter aw=5+raw-l2w)
        (input wire i_clk, input wire i_rst, input wire i_wreq, input wire i_rreq, output wire o_ready,
         input wire [raw-1:0] i_wreg0, input wire [raw-1:0] i_wreg1, input wire i_wen0, input wire i_wen1,
         input wire [B:0] i_wdata0, input wire [B:0] i_wdata1, input wire [raw-1:0] i_rreg0,
         input wire [raw-1:0] i_rreg1, output wire [B:0] o_rdata0, output wire [B:0] o_rdata1,
         output wire [aw-1:0] o_waddr, output wire [width-1:0] o_wdata, output wire o_wen,
         output wire [aw-1:0] o_raddr, output wire o_ren, input wire [width-1:0] i_rdata);
           reg rgnt;
           reg [CMSB:0] rcnt;
           reg rtrig1;
           reg [width-1:0] wdata0_r;
           reg [width+W-1:0] wdata1_r;
           reg wen0_r;
           reg wen1_r;
           generate if (ratio == 2) begin : gen_wtrig_ratio_eq_2
           end else begin : gen_wtrig_ratio_neq_2
              reg wtrig0_r;
           end
           endgenerate
           reg [width-1:0] rdata0;
           reg [width-1-W:0] rdata1;
           reg rgate;
           reg rreq_r;
        endmodule"""
        top = """serv_rf_ram_if #(.width (RF_WIDTH)) rf_ram_if (.i_clk (clk), .i_rst (i_rst), .i_wreq (rf_wreq),
          .i_rreq (rf_rreq), .o_ready (rf_ready), .i_wreg0 (wreg0), .i_wreg1 (wreg1), .i_wen0 (wen0),
          .i_wen1 (wen1), .i_wdata0 (wdata0), .i_wdata1 (wdata1), .i_rreg0 (rreg0), .i_rreg1 (rreg1),
          .o_rdata0 (rdata0), .o_rdata1 (rdata1), .o_waddr (waddr), .o_wdata (wdata), .o_wen (wen),
          .o_raddr (raddr), .o_ren (ren), .i_rdata (rdata));"""
        self.assertEqual(h.verify_source(B, module, top)["state_bits"], 19)
        with self.assertRaisesRegex(h.Refused, "registers differ"):
            h.verify_source(B, module.replace("reg rreq_r;", "reg rreq_r;\n reg extra;"), top)
        with self.assertRaisesRegex(h.Refused, "parent nets differ"):
            h.verify_source(B, module, top.replace("(rf_ready)", "(other)"))


def behind_events(**override):
    cut = B.behind_cut_cut
    events = [
        {"event": "h_behind_cut", "cut": cut, "outputs": "o_a o_b", "stopats": f"{cut}.o_a testbench.{cut}.o_b",
         "env_stopats": "", "asserts": " ".join(h.TARGETS.values()), "assumes": " ".join(h.ASSUMPTIONS)},
        {"event": "h_query", "id": "module", "status": "ok", "raw": "serv_rf_ram_if:(width=2)"},
        {"event": "h_query", "id": "clk_equiv", "status": "ok", "raw": "testbench.clock wrapper.uut.clk"},
        *({"event": "h_local_parameter", "name": n, "value": v} for n, v in B.parameters),
        *({"event": "h_local_port", "port": p.name, "width": str(p.width), "port_type": p.direction}
          for p in B.ports),
    ]
    bits = [f"testbench.{B.instance}.{b}" for b in h.expected_state_bits(B)] + \
        ["testbench.wrapper.uut.rf_ram.memory[0][0]", "testbench.wrapper.uut.rf_ram.rdata[1]"]
    for kind in ("h_local_x", "h_local_init"):
        events += [{"event": kind, "phase": "before", "signal": s, "value": "X"} for s in bits]
    for key, value in override.items():
        events = value(events)
    return events


class BehindCut(unittest.TestCase):
    JOB = Path("/nonexistent/job")

    def test_script_cuts_the_cpu_keeps_the_testbench_and_asserts_bound_contracts(self):
        contracts = [{"name": "c_r", "expression": READY, "shape": HIST_SHAPE},
                     {"name": "c_w", "expression": "!i_wreq || o_ready"}]
        text = native.provider_script(self.JOB, B, contracts).decode()
        self.assertNotIn("elaborate -top serv_rf_ram_if", text)
        self.assertNotIn(native.runner.tcl_string(native.EMPTY_INIT), text)
        self.assertIn("set civ_cut {wrapper.uut.cpu}", text)
        self.assertIn("foreach civ_port $civ_cut_outputs { stopat ${civ_cut}.$civ_port }", text)
        self.assertIn("assert -name civ_hp_c_r {" + h.bind(READY, B, "consumer", HIST_SHAPE) + "}", text)
        self.assertIn("assert -name civ_hp_c_w {!wrapper.uut.rf_ram_if.i_wreq || wrapper.uut.rf_ram_if.o_ready}",
                      text)
        self.assertNotIn("assume", text.split("civ_cut_outputs")[1].replace("type assume", ""))
        self.assertLess(text.index("stopat ${civ_cut}"), text.index("assert -name civ_hp_c_r"))
        # A module-scope boundary still renders the unchanged isolated provider.
        decode = native.provider_script(self.JOB, h.DECODE, [{"name": "a", "expression": "!o_mdu_op"}]).decode()
        self.assertIn("elaborate -top serv_decode", decode)
        self.assertNotIn("civ_cut", decode)

    def test_context_check_accepts_the_exact_context(self):
        context = native.check_behind_cut_context(behind_events(), B)
        self.assertEqual((context["scope"], context["cut"], context["cut_outputs"], context["instance_state_bits"],
                          context["state_bits_behind_cut_all_x"]), ("behind_cut", "wrapper.uut.cpu", 2, 19, 21))
        self.assertEqual(context["parameters"]["width"], "2")

    def test_context_check_refuses(self):
        cases = {
            "missing stopat": lambda ev: [dict(e, stopats="wrapper.uut.cpu.o_a") if e["event"] == "h_behind_cut"
                                          else e for e in ev],
            "extra stopat": lambda ev: [dict(e, stopats=e["stopats"] + " wrapper.uut.rf_ram_if.o_ready")
                                        if e["event"] == "h_behind_cut" else e for e in ev],
            "env stopat": lambda ev: [dict(e, env_stopats="x") if e["event"] == "h_behind_cut" else e for e in ev],
            "extra assume": lambda ev: [dict(e, assumes=e["assumes"] + " <embedded>::civ_hc_x")
                                        if e["event"] == "h_behind_cut" else e for e in ev],
            "wrong module": lambda ev: [dict(e, raw="serv_rf_ram") if e.get("id") == "module" else e for e in ev],
            "wrong clock": lambda ev: [dict(e, raw="wrapper.uut.clk") if e.get("id") == "clk_equiv" else e
                                       for e in ev],
            "wrong parameter": lambda ev: [dict(e, value="4") if e.get("name") == "width" else e for e in ev],
            "initialised RAM bit": lambda ev: [dict(e, value="0") if e["event"] == "h_local_init"
                                               and e["signal"].endswith("memory[0][0]") else e for e in ev],
            "initialised instance bit": lambda ev: [dict(e, value="1") if e["event"] == "h_local_init"
                                                    and e["signal"].endswith(".rgnt") else e for e in ev],
            "missing state bit": lambda ev: [e for e in ev if not e.get("signal", "").endswith(".rreq_r")],
            "port width": lambda ev: [dict(e, width="2") if e.get("port") == "o_ready" else e for e in ev],
        }
        for name, change in cases.items():
            with self.subTest(case=name), self.assertRaises(native.Refused):
                native.check_behind_cut_context(behind_events(x=change), B)

    def test_transfer_support_text(self):
        checks = {"module": True, "clock_alias": True, "connected_parameters": dict(B.parameters)}
        contract = {"name": "c_r", "shape": HIST_SHAPE, "local_parameters": dict(B.parameters)}
        found = native.transfer_check(checks, [contract], B)
        self.assertTrue(found["closed"])
        self.assertIn("behind the cut", found["support"])
        self.assertIn("hist_v1", found["support"])
        rf_ram = h.BOUNDARIES["rf_ram"]
        stock = native.transfer_check({"module": True, "clock_alias": True,
                                       "connected_parameters": dict(rf_ram.parameters)},
                                      [{"name": "c", "local_parameters": dict(rf_ram.parameters)}], rf_ram)
        self.assertEqual(stock["support"], "provider run re-verified: module as top, all state bits X, "
                         "free inputs; a single-cycle C proved there holds on every connected cycle")


class RequestText(unittest.TestCase):
    def test_stock_text_unchanged_and_behind_cut_replacement(self):
        rf_ram = h.BOUNDARIES["rf_ram"]
        for capture in (False, True):
            stock = bridge.instructions(rf_ram, "rd", 3, True, capture)
            self.assertEqual(bridge.behind_cut_text(rf_ram, stock), stock)
            self.assertIn(bridge.STOCK_PROVER_SENTENCE, stock)
            changed = bridge.behind_cut_text(B, bridge.instructions(B, "rd", 3, True, capture))
            self.assertNotIn(bridge.STOCK_PROVER_SENTENCE, changed)
            self.assertIn("Each is first proved alone in the design behind the cut: this same testbench, initial "
                          "state and original assumptions, with every output of the instance wrapper.uut.cpu cut "
                          "free by stopat and nothing assumed about them", changed)
        with self.assertRaises(bridge.Refused):
            bridge.behind_cut_text(B, "no sentence")

    def test_hist_template_is_generic(self):
        text = repr(bridge.HIST_TEMPLATE)
        for word in ("ready", "rdata", "rreq", "x0", "o_", "i_", "rf_ram", "serial"):
            self.assertNotIn(word, text)
        self.assertEqual(bridge.HIST_TEMPLATE["max_depth"], 3)


class LoopOptIn(unittest.TestCase):
    def test_enable_hist_policy_and_request_shapes(self):
        serv_bc_loop.check_policy(dict(serv_bc_loop.DEFAULT_POLICY, shapes=serv_bc_loop.HIST_SHAPES))
        for shapes in (["hist_v1"], ["hold_v1", "hist_v1"], ["hold_v1", "capture_v1", "hist_v1"]):
            with self.subTest(shapes=shapes), self.assertRaises(ValueError):
                serv_bc_loop.check_policy(dict(serv_bc_loop.DEFAULT_POLICY, shapes=shapes))
        self.assertEqual(serv_bc_loop.DEFAULT_POLICY["shapes"], ["hold_v1"])
        expected = ["hold_v1", "capture_v1", "prev_v1", "hist_v1"]
        with tempfile.TemporaryDirectory() as root:
            for flag in (["--enable-hist"], ["--enable-capture", "--enable-hist"],
                         ["--enable-prev", "--enable-hist", "--max-c-rounds", "4"]):
                ops = loop_tests.FakeOps(Path(root) / f"r{'-'.join(flag)}", [loop_tests.both(loop_tests.CEX)],
                                         [loop_tests.SP] * 2)
                directory = Path(root) / f"loop{'-'.join(flag)}"
                with mock.patch("builtins.print"):
                    serv_bc_loop.main(["init", "--loop", str(directory), "--job", str(ops.job), *flag], ops=ops)
                loop = serv_bc_loop.Loop(directory, ops)
                self.assertEqual(loop.load()["policy"]["shapes"], expected)
                loop.step()
                (request_call,) = [c for c in ops.calls if c[0] == "request"]
                self.assertEqual(request_call[4], tuple(expected))


if __name__ == "__main__":
    unittest.main()
