"""Offline tests: parameter-valued declared port ranges in the SERV request layer (parameter-ranges91).

`PinnedSource` reads the pinned serv_alu.v / serv_decode.v (CIV_SERV_RTL, as test_serv_hierarchy;
skipped with the reason when absent). Every other module header and VCD below is a synthetic
FIXTURE with generic names, not SERV evidence. No Jasper, model or network.
"""

import unittest

from civ import serv_hierarchy as h
from civ import serv_hierarchy_request as bridge
import test_serv_hierarchy as sh
import test_serv_hierarchy_request as thr

ALU_SOURCE = sh.RTL / "serv_alu.v"
DECODE_SOURCE = sh.RTL / "serv_decode.v"


@unittest.skipUnless(ALU_SOURCE.is_file() and DECODE_SOURCE.is_file(), f"pinned SERV RTL absent under {sh.RTL}")
class PinnedSource(unittest.TestCase):
    def test_the_pinned_alu_data_ports_resolve_through_the_verified_table_parameter(self):
        ranges = bridge.declared_ranges(ALU_SOURCE.read_text(), h.ALU)
        for name in ("i_rs1", "i_op_b", "i_buf", "o_rd"):
            self.assertEqual(ranges[name], ("[B:0]", 0, 0))              # original text, B=0 from the table
            self.assertEqual(bridge.range_bindings(ranges[name][0], h.ALU), {"B": 0})
        self.assertEqual((ranges["i_bool_op"], ranges["i_rd_sel"]), (("[1:0]", 1, 0), ("[2:0]", 2, 0)))
        self.assertEqual(ranges["i_en"], ("", 0, 0))
        self.assertEqual(dict(h.ALU.parameters)["B"], "0")               # never the module default B = W-1

    def test_the_decoder_literal_ranges_are_unchanged(self):
        ranges = bridge.declared_ranges(DECODE_SOURCE.read_text(), h.DECODE)
        self.assertEqual(ranges["i_wb_rdt"], ("[31:2]", 31, 2))
        self.assertEqual(ranges["o_ext_funct3"], ("[2:0]", 2, 0))
        self.assertEqual(ranges["i_wb_en"], ("", 0, 0))
        self.assertFalse([n for n, r in ranges.items() if bridge.range_bindings(r[0], h.DECODE)])


def boundary(parameters=(("B", "0"),), port=None):
    """FIXTURE: a generic block `top_u.blk` with one retained data input and one output."""
    port = port or h.Port("i_d", 1, "input", "d_net")
    ports = (h.Port("clk", 1, "input", "clk"), port, h.Port("q", 1, "output", "q_net"))
    return h.Boundary(key="blk", instance="top_u.blk", module="blk_m", source_file="blk.v",
                      parameters=tuple(parameters), clock="clk", ports=ports, state=(), note="")


def header(range_text, width_name="i_d"):
    return (f"module blk_m #(parameter B = W-1)\n (input wire clk,\n  input wire {range_text} {width_name},\n"
            "  output wire q);\nendmodule\n")


class Resolution(unittest.TestCase):
    def test_literals_table_parameters_and_the_source_check_bound_form_resolve(self):
        # rfram-contract (2026-12-01): `p - k`, `p + k` and `$clog2(p)` over integer table values now
        # resolve, as h._eval_bounds evaluates them for the source check; everything else stays unknown.
        b = boundary((("B", "0"), ("W", "1"), ("F", "1'b0"), ("S", "W-1"), ("D", "576")))
        cases = {"0": 0, " 7 ": 7, "B": 0, "W": 1, "F": 0, "S": None, "W-1": 0, "N": None, "B+0": 0,
                 "2'd1": None, "": None, "$clog2(D)-1": 9, "$clog2(D)": 10, "D - W": 575, "W-2": None,
                 "S-1": None, "N-1": None, "$clog2(N)": None, "W*2": None, "W-1-1": None, "(W-1)": None,
                 "$clog2(0)": None, "$size(W)": None}
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(bridge.range_bound(text, b), expected)

    def test_unknown_or_expression_bounds_stay_unknown_and_mismatches_refuse(self):
        for name, params, text in (("unknown parameter", (), "[B:0]"), ("expression", (("W", "1"),), "[W*1:0]"),
                                   ("non-literal value", (("B", "W-1"),), "[B:0]")):
            with self.subTest(case=name):
                b = boundary(params)
                ranges = bridge.declared_ranges(header(text), b)
                self.assertEqual(ranges["i_d"], (text, None, None))
                self.assertEqual(bridge.range_bindings(text, b), {})
        with self.assertRaisesRegex(bridge.Refused, r"\[B:0\] of i_d is not 1 bits"):
            bridge.declared_ranges(header("[B:0]"), boundary((("B", "3"),)))   # resolved span 4 != table width
        ascending = bridge.declared_ranges(header("[0:B]"), boundary((("B", "3"),), h.Port("i_d", 4, "input", "d_net")))
        self.assertEqual(ascending["i_d"], ("[0:B]", 0, 3))                    # recorded, never reordered


class Projection(unittest.TestCase):
    """FIXTURE VCDs (test_serv_hierarchy_request.make_vcd): the resolved range reads real retained data."""

    def project(self, b, range_text, decls, frames):
        ranges = dict(bridge.declared_ranges(header(range_text), b))
        text = thr.make_vcd(decls, frames)
        plans = bridge.projection_plans(text, b, ranges)
        samples = h.vcd_samples(text, {p["vcd_path"] for p in plans.values() if p["vcd_path"]}, len(frames))
        values, unresolved = bridge.project_inputs(samples, plans)
        return plans["i_d"], [v["i_d"] for v in values], unresolved

    def test_a_resolved_one_bit_port_reads_its_instance_port_scalar_or_zero_zero(self):
        for vcd_range in (None, "[0:0]"):
            with self.subTest(vcd=vcd_range):
                plan, values, unresolved = self.project(boundary(), "[B:0]",
                                                        [(("top_u", "blk"), "i_d", 1, vcd_range, "a")],
                                                        [{"a": "1"}, {"a": "0"}])
                self.assertEqual((plan["source"], plan["vcd_path"], plan["port_range"]),
                                 ("instance_port", "testbench.top_u.blk.i_d", "[B:0]"))
                self.assertEqual((values, unresolved), (["1", "0"], []))

    def test_a_resolved_port_falls_back_to_its_verified_parent_alias(self):
        plan, values, _ = self.project(boundary(), "[B:0]", [(("top_u",), "d_net", 1, None, "k")],
                                       [{"k": "0"}, {"k": "1"}])
        self.assertEqual((plan["source"], plan["vcd_path"]), ("parent_connection", "testbench.top_u.d_net"))
        self.assertEqual(values, ["0", "1"])

    def test_without_the_table_parameter_the_value_stays_null_with_its_reason(self):
        plan, values, unresolved = self.project(boundary(()), "[B:0]",
                                                [(("top_u", "blk"), "i_d", 1, None, "a")], [{"a": "1"}])
        self.assertIsNone(plan["source"])
        self.assertEqual(values, [None])
        self.assertIn("is not a literal descending range", unresolved[0]["reason"])

    def test_an_ascending_resolved_range_is_not_projected(self):
        b = boundary((("B", "3"),), h.Port("i_d", 4, "input", "d_net"))
        plan, values, _ = self.project(b, "[0:B]", [(("top_u",), "d_net", 4, "[3:0]", "k")], [{"k": "1010"}])
        self.assertIsNone(plan["source"])
        self.assertEqual(values, [None])


if __name__ == "__main__":
    unittest.main()
