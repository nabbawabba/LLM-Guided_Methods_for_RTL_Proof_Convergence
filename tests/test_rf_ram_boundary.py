"""Offline tests for the whole-`rf_ram` boundary (rfram-boundary101) and default byte identity.

No Jasper, no model. Native events are hand-written fixtures in runner shape (test_serv_hierarchy);
they are not tool evidence. The pinned-source check reads the prepared RTL only when a local copy
is present (CIV_SERV_RTL, as in test_serv_hierarchy), and is skipped with the reason otherwise.
`DefaultByteIdentity` compares the ALU and decode scripts and records with digests rendered by
the parent commit 0aaff7a from the same fixtures.
"""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
import test_serv_hierarchy as sh
import test_serv_qh_goal as qh

R = h.RF_RAM
JOB = Path("/nonexistent/job")
RAM_PREFIX = "wrapper.uut.rf_ram."

MODULE_TEXT = """
module serv_rf_ram
  #(parameter width=0,
    parameter csr_regs=4,
    parameter depth=32*(32+csr_regs)/width)
   (input wire i_clk,
    input wire [$clog2(depth)-1:0] i_waddr,
    input wire [width-1:0]         i_wdata,
    input wire                     i_wen,
    input wire [$clog2(depth)-1:0] i_raddr,
    input wire                     i_ren,
    output wire [width-1:0]        o_rdata);
   reg [width-1:0]                 memory [0:depth-1];
   reg [width-1:0]                 rdata ;
   reg regzero;
endmodule
"""
TOP_TEXT = """
   serv_rf_ram_if #(.width (RF_WIDTH)) rf_ram_if (.i_clk (clk), .o_waddr (waddr), .i_rdata (rdata));
   serv_rf_ram
     #(.width (RF_WIDTH),
       .csr_regs (CSR_REGS))
   rf_ram
     (.i_clk    (clk),
      .i_waddr (waddr),
      .i_wdata (wdata),
      .i_wen   (wen),
      .i_raddr (raddr),
      .i_ren    (ren),
      .o_rdata (rdata));
"""

# Digests rendered by 0aaff7a (`git show 0aaff7a:src/...`) from exactly these fixtures. The
# provider init path is replaced by a placeholder so the digest does not depend on the checkout.
GOLDEN = {
    "alu": {
        "consumer_context": "3b27ef9b1b135356cc009f048266e6fa88af31907e388927d086105f6357301e",
        "consumer_contract": "a9328e52eb4734318ad43f039d2b70653ae1212fb112a6fc4114e3514b71f769",
        "consumer_goal": "2fa010f7f333050341d199410a4e41235588433008d76ef432fd258fbf6a244b",
        "consumer_local": "7dd8dc9469fcb78a7caa2d0814dd94cc9f842e177b70ee9ddcddbcf1c982ac3d",
        "consumer_plain": "264faec051415929c6d8470f3922e81477c8da2039f94fdc5a1021eefefd287c",
        "interface": "6d0208744c0fc30cb9b67c95b941111c564528694d3a3effedf8787cddc05757",
        "provider_contract": "d97baf3b4d7764fc4d908aeb152c6529c89d509443e48177e36bbe388379c81e",
        "provider_plain": "69fbcbc83a30c8cb06fd7a3cbdb7c36ae0c04be085610a53fb03ae2213232170",
        "replay_paths": "991607e05f05f14206b1516fb3babef1ed60054102cf96e81a549570c6cec245",
        "source_check": "6baece87ccb14dbe1849f61b08a7a313fc94c1674e762708a4aa44453e5921a6",
        "sst_rd": "e8e4f496b296e3d8b20d397b8b902cd5ffce3889973b539058fe826b6b3bc41b",
        "state_bits": "5a99a15604db3db3bcbceff6bb3a445369a14e10f20cd1c77c5c95dd73b9605b",
    },
    "decode": {
        "consumer_context": "7644699c73868092d419e47529f22a44ce70de0a93370d0589e61ce89c30ceca",
        "consumer_contract": "d83380550e2b1c20b980ebcd8b1f2df84e6c70334a480cf61e993f22c9a0e8bb",
        "consumer_goal": "38992e509dab67322fce5b9cfc005896ab27365426f11a0dc65899fffbc38045",
        "consumer_local": "1233d1c38b8daed7b9c62f5a2eecd7802e24118a4469698138b839903fe39bfa",
        "consumer_plain": "77a04ec3c0a05ba4bdec988008c0b091e52bebe4d447af6b8186881e0d15ed36",
        "interface": "439908abc5bf53782f6e109766f0cf663f82750c3be7f00639a2395c28a178ec",
        "provider_contract": "3402624b56fcd7d650332b0e9ead0e5deb8639df2207ebf1e0c34cfe71d8659f",
        "provider_plain": "841816c6bf3447a15e300993ab8e8d89a4882c053b3307c2458a6c727df4a3db",
        "replay_paths": "9315bb69b228083696562380d54e52713b6cf7ac1972ec567aa4baf55fdcebe3",
        "source_check": "439f15d04380d2a6bedf337248eb5f3adf816bc321551231ae8c1cd326dd595a",
        "sst_rd": "de8adb01094153c143e6dbaebdd45db1d8f614502ac10b42e6c7a6201bcd1f38",
        "state_bits": "fcb2d7a2e76d0c2758396d0ecc9fd0f587a6e19941f7793a757670ce51280970",
    },
}
GOLDEN_EXPRESSIONS = {"alu": "!o_rd || o_cmp", "decode": "!o_rd_alu_en || !o_rd_mem_en"}


def fingerprint(data):
    if isinstance(data, bytes):
        data = data.replace(native.runner.tcl_string(native.EMPTY_INIT).encode(), b"<EMPTY_INIT>")
    elif isinstance(data, str):
        data = data.encode()
    else:
        data = json.dumps(data, sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()


def ram_init_events(prefix=RAM_PREFIX, drop=(), initialised=()):
    events = []
    for bit in h.expected_state_bits(R):
        if bit in drop:
            continue
        value = "1'b0" if bit in initialised else "X"
        events.append({"event": "h_connected_init", "signal": prefix + bit, "value": value})
        if bit not in initialised:
            events.append({"event": "h_connected_x", "signal": prefix + bit, "value": "X"})
    return events


def ram_provider_events(parameters=None, drop=()):
    events = [{"event": "h_local_parameter", "name": n, "value": v}
              for n, v in (parameters or (("csr_regs", "4"), ("depth", "576"), ("width", "2")))]
    events.append({"event": "h_local_context", "inputs": "i_clk i_waddr[9:0] i_wdata[1:0] i_wen i_raddr[9:0] i_ren",
                   "outputs": "o_rdata[1:0]", "flops": "", "constants": "", "asserts": "", "assumes": "",
                   "stopats": "", "env_stopats": "",
                   "free_inputs": "i_clk i_waddr i_wdata i_wen i_raddr i_ren"})
    events += [{"event": "h_local_port", "port": p.name, "width": str(p.width), "port_type": p.direction}
               for p in R.ports]
    for phase in ("before", "after"):
        for bit in h.expected_state_bits(R):
            if bit in drop:
                continue
            for name in ("h_local_x", "h_local_init"):
                events.append({"event": name, "phase": phase, "signal": bit, "value": "X"})
    return events


class Table(unittest.TestCase):
    def test_shape(self):
        self.assertIs(h.BOUNDARIES["rf_ram"], R)
        # rf_ram_if: the Stage V opt-in boundary (test_rf_ram_if_boundary); rf_ram itself is unchanged.
        self.assertEqual(sorted(h.BOUNDARIES), ["alu", "decode", "rf_ram", "rf_ram_if"])
        self.assertEqual((R.instance, R.module, R.source_file, R.parent_file, R.clock),
                         ("wrapper.uut.rf_ram", "serv_rf_ram", "serv_rf_ram.v", "serv_rf_top.v", "i_clk"))
        self.assertEqual(len(R.ports), 7)
        self.assertEqual([p.name for p in R.outputs], ["o_rdata"])
        self.assertEqual(R.output_bits, 2)
        self.assertEqual(sum(p.width for p in R.inputs if p.name != R.clock), 24)
        self.assertEqual((R.port("i_waddr").width, R.port("i_raddr").width, R.port("i_wdata").width), (10, 10, 2))
        self.assertEqual({p.name: p.parent_net for p in R.ports},
                         {"i_clk": "clk", "i_waddr": "waddr", "i_wdata": "wdata", "i_wen": "wen",
                          "i_raddr": "raddr", "i_ren": "ren", "o_rdata": "rdata"})
        self.assertEqual((R.memory_bits, R.state_bits), (1152, 1155))
        self.assertEqual(dict(R.top_parameters), {"width": "2", "csr_regs": "4"})
        self.assertEqual(R.readback_parameters, ("width",))

    def test_state_bit_names(self):
        bits = h.expected_state_bits(R)
        self.assertEqual(len(bits), 1155)
        self.assertEqual(len(set(bits)), 1155)
        self.assertEqual(bits[:3], ("rdata[0]", "rdata[1]", "regzero"))
        self.assertIn("memory[0][0]", bits)
        self.assertIn("memory[575][1]", bits)
        self.assertNotIn("memory[576][0]", bits)

    def test_existing_boundaries_keep_their_defaults(self):
        for boundary in (h.DECODE, h.ALU):
            self.assertEqual((boundary.parent_file, boundary.memories, boundary.top_parameters,
                              boundary.readback_parameters, boundary.memory_bits), ("serv_top.v", (), (), None, 0))


class Source(unittest.TestCase):
    def test_fixture_source_matches(self):
        self.assertEqual(h.verify_source(R, MODULE_TEXT, TOP_TEXT),
                         {"ports": 7, "outputs": 1, "output_bits": 2, "state_bits": 1155,
                          "instantiation_matches": True, "memory_bits": 1152})

    def test_clog2_and_memory_parsing(self):
        params = h.source_params(R)
        self.assertEqual(h._eval_range("$clog2(depth)-1:0", params), (10, 0))
        self.assertEqual(h._eval_bounds("0:depth-1", params), (0, 575))
        self.assertEqual(h.source_memories(MODULE_TEXT, R.module, params), (("memory", 2, 0, 575),))
        self.assertEqual(sorted(h.source_state(MODULE_TEXT, R.module, params)),
                         [("rdata", 2, True), ("regzero", 1, False)])
        for bad in ("$clog2(nope)-1:0", "$clog2(0):0", "$clog2(depth)*2:0", "1:2:3"):
            with self.assertRaises(h.Refused, msg=bad):
                h._eval_range(bad, params)

    def test_mismatches_refused(self):
        variants = (
            MODULE_TEXT.replace("[0:depth-1]", "[0:depth-2]"),           # memory depth
            MODULE_TEXT.replace("reg [width-1:0]                 memory [0:depth-1];", ""),   # memory gone
            MODULE_TEXT.replace("reg regzero;", "reg regzero, extra;"),   # unparsed reg declaration
            MODULE_TEXT.replace("reg regzero;", "reg regzero;\n   reg [1:0] m2 [0:3], m3 [0:3];"),
            MODULE_TEXT.replace("$clog2(depth)-1:0] i_raddr", "8:0] i_raddr"),
        )
        for text in variants:
            with self.assertRaises(h.Refused):
                h.verify_source(R, text, TOP_TEXT)
        for top in (TOP_TEXT.replace(".i_ren    (ren)", ".i_ren    (wen)"),
                    TOP_TEXT.replace("rf_ram\n     (", "rf_ram2\n     (")):
            with self.assertRaises(h.Refused):
                h.verify_source(R, MODULE_TEXT, top)

    @unittest.skipUnless((sh.RTL / "serv_rf_ram.v").is_file() and (sh.RTL / "serv_rf_top.v").is_file(),
                         f"pinned SERV RTL not available under {sh.RTL}")
    def test_pinned_source(self):
        check = h.verify_source(R, (sh.RTL / "serv_rf_ram.v").read_text(), (sh.RTL / "serv_rf_top.v").read_text())
        self.assertEqual(check, h.verify_source(R, MODULE_TEXT, TOP_TEXT))


class Cut(unittest.TestCase):
    def test_full_cut_and_coverage(self):
        summary = h.check_cut(sh.cut_events(R), R)
        self.assertEqual((summary["outputs_cut"], summary["output_bits_cut"]), (1, 2))
        self.assertEqual(summary["inputs_retained"], ["i_clk", "i_waddr", "i_wdata", "i_wen", "i_raddr", "i_ren"])
        self.assertEqual(summary["coverage_by_output"], {"o_rdata": "unindexed"})
        self.assertEqual(h.check_cut(sh.cut_events(R, stopped=["wrapper.uut.rdata[1:0]"]), R)["output_bits_cut"], 2)

    def test_partial_extra_or_input_cut_refused(self):
        for stopped in (["wrapper.uut.rf_ram.o_rdata[0]"], [],
                        ["wrapper.uut.rf_ram.o_rdata", "wrapper.uut.rf_ram.i_raddr"],
                        ["wrapper.uut.rf_ram.o_rdata", "wrapper.uut.rf_ram.rdata"]):
            with self.assertRaises(h.Refused, msg=stopped):
                h.check_cut(sh.cut_events(R, stopped=stopped), R)
        with self.assertRaises(h.Refused):
            h.check_cut(sh.cut_events(R, extra_free=("wrapper.uut.rf_ram.regzero",)), R)

    def test_connected_init_with_memory(self):
        self.assertEqual(h.init_relation(ram_init_events(), R)["relation"], "equal_all_free")
        self.assertEqual(h.init_relation(ram_init_events("testbench." + RAM_PREFIX), R)["state_bits"], 1155)
        self.assertEqual(h.init_relation(ram_init_events(initialised=("memory[0][0]",)), R)["relation"],
                         "local_superset")
        for drop in (("memory[575][1]",), ("regzero",)):
            with self.assertRaises(h.Refused):
                h.init_relation(ram_init_events(drop=drop), R)
        # A sibling instance with the same name prefix is not the RAM.
        stray = ram_init_events() + [{"event": "h_connected_init", "signal": "wrapper.uut.rf_ram_if.rcnt[0]",
                                      "value": "X"}]
        self.assertEqual(h.init_relation(stray, R)["relation"], "equal_all_free")


class Provider(unittest.TestCase):
    def test_wrapper_script(self):
        script = native.provider_script(JOB, R, []).decode()
        lines = script.splitlines()
        self.assertIn("elaborate -top serv_rf_ram -parameter width 2 -parameter csr_regs 4", lines)
        self.assertIn("clock i_clk", lines)
        self.assertIn("reset -init_state " + native.runner.tcl_string(native.EMPTY_INIT), lines)
        self.assertIn("set civ_c0 [cover -name civ_hs_pulse {i_wen ##1 !i_wen}]", lines)
        self.assertIn("set civ_c1 [cover -name civ_hs_level {|o_rdata}]", lines)
        self.assertIn("foreach civ_port {i_clk i_waddr i_wdata i_wen i_raddr i_ren o_rdata} {", lines)
        self.assertFalse([line for line in lines if line.startswith(("assume ", "assert ", "stopat "))])

    def test_context_all_x_with_memory(self):
        context = h.check_provider_context(ram_provider_events(), R)
        self.assertEqual((context["state_bits_all_x"], context["clock"], context["output_bits"]), (1155, "i_clk", 2))
        for events in (ram_provider_events(drop=("memory[17][0]",)),
                       ram_provider_events(parameters=(("width", "0"), ("csr_regs", "4"), ("depth", "576"))),
                       ram_provider_events(parameters=(("width", "2"), ("csr_regs", "4")))):
            with self.assertRaises(h.Refused):
                h.check_provider_context(events, R)

    def test_contract_vocabulary(self):
        self.assertEqual(h.check_expression("!i_ren || o_rdata == 2'b00", R), ("i_ren", "o_rdata"))
        for bad in ("memory[0] == 2'b00", "regzero", "i_clk"):
            with self.assertRaises(h.Refused):
                h.check_expression(bad, R)
        self.assertEqual(h.bind("o_rdata != 2'b11", R, "consumer"), "wrapper.uut.rf_ram.o_rdata != 2'b11")


class Consumer(unittest.TestCase):
    def test_script(self):
        script = native.consumer_script(JOB, R, []).decode()
        lines = script.splitlines()
        self.assertIn("set civ_inst {wrapper.uut.rf_ram}", lines)
        self.assertIn("set civ_outputs {o_rdata}", lines)
        self.assertIn("civ_h_query clk_equiv {get_signal_info -equiv ${civ_inst}.i_clk}", lines)
        self.assertIn("foreach civ_port $civ_outputs { stopat ${civ_inst}.$civ_port }", lines)
        self.assertIn("set civ_interface {" + " ".join(f"{R.instance}.{p}" for p in
                      ("i_waddr", "i_wdata", "i_wen", "i_raddr", "i_ren", "o_rdata")) + "}", lines)
        self.assertEqual(script.count("stopat ${civ_inst}"), 1)

    def test_module_readback(self):
        def identity(raw):
            return native.module_identity([{"event": "h_query", "id": "module", "status": "ok", "raw": raw}], R)
        self.assertEqual((identity("serv_rf_ram:(width=2)")["form"], identity("serv_rf_ram:(width=2)")["ok"]),
                         ("parameterized", True))
        self.assertTrue(identity("serv_rf_ram:(width=32'd2)")["ok"])
        self.assertTrue(identity("serv_rf_ram")["ok"])
        for raw in ("serv_rf_ram:(width=4)", "serv_rf_ram:(width=2,csr_regs=4)",
                    "serv_rf_ram:(width=2,csr_regs=4,depth=576)", "serv_rf_ram:(csr_regs=4)", "serv_rf_ram_if"):
            self.assertFalse(identity(raw)["ok"], raw)

    def test_evidence_from_retained_run(self):
        with tempfile.TemporaryDirectory() as root:
            ws = sh.Workspace(root)
            sh.edit_json(ws.job / "job.json", lambda d: d.update(boundary="rf_ram"))
            events = [sh.SERV_CONTEXT, *sh.cut_events(R),
                      {"event": "h_query", "id": "module", "status": "ok", "raw": "serv_rf_ram:(width=2)"},
                      {"event": "h_query", "id": "clk_equiv", "status": "ok", "raw": "clock wrapper.clock"},
                      *({"event": "h_connected_parameter", "name": n, "value": v} for n, v in
                        (("csr_regs", "4"), ("depth", "576"), ("width", "2"))),
                      *ram_init_events(),
                      {"event": "h_assumes", "assumes": " ".join(h.ASSUMPTIONS)}, sh.policy("consumer", 60),
                      sh.result_event(h.TARGETS["rd"], "abstract_consumer", "cex", trace_length="4", trace_id="1"),
                      sh.result_event(h.TARGETS["pc"], "abstract_consumer", "undetermined"),
                      {"event": "h_trace", "property": h.TARGETS["rd"], "trace_id": "1",
                       "waveform": "civ-trace-0.vcd", "interface": " ".join(native.interface_paths(R))}]
            phase_dir, call = ws.run("consumer", native.consumer_script(ws.job, R, []), events)
            evidence = native.consumer_evidence(ws.job, phase_dir, ws.workspace, call, [])
        self.assertEqual(evidence["problems"], [])
        self.assertTrue(evidence["cut_valid"] and evidence["usable"])
        self.assertTrue(evidence["checks"]["module"] and evidence["checks"]["clock_alias"])
        self.assertEqual(evidence["checks"]["init_relation"]["relation"], "equal_all_free")
        self.assertEqual(evidence["checks"]["connected_parameters"], {"csr_regs": "4", "depth": "576", "width": "2"})
        self.assertEqual({k: v["verdict"] for k, v in evidence["targets"].items()},
                         {"rd": "abstract_cex_unresolved", "pc": "pending"})

    def test_replay_pins_only_reset_and_the_cut_output(self):
        self.assertEqual(h.replay_paths(R), {"reset": ("testbench.reset",),
                                             "o_rdata": ("testbench.wrapper.uut.rf_ram.o_rdata",
                                                         "testbench.wrapper.uut.rdata")})
        samples = ({"testbench.reset": "1", "testbench.wrapper.uut.rf_ram.o_rdata": "xx"},
                   {"testbench.reset": "0", "testbench.wrapper.uut.rdata": "01"})
        sequence, pinned, unresolved = h.replay_cover(samples, R, "rd")
        self.assertEqual(sequence, f"(reset) ##1 (!reset && wrapper.uut.rf_ram.o_rdata == 2'b01 && ({h.VIOLATIONS['rd']}))")
        self.assertEqual(unresolved, [{"frame": 0, "port": "o_rdata", "value": "xx"}])
        self.assertEqual(pinned[1]["o_rdata"], "01")


class GoalScope(qh.GoalCase):
    """The Q=H scope rule refuses RAM-private names for the rf_ram boundary."""

    def setUp(self):
        super().setUp()
        sh.edit_json(self.ws.job / "job.json", lambda d: d.update(boundary="rf_ram"))

    def test_goal_scope(self):
        ports = [f"{R.instance}.{p.name}" for p in R.ports if p.name != R.clock]
        other = ["wrapper.uut.rf_ram_if.rcnt", "wrapper.uut.cpu.decode.opcode", "wrapper.uut.rdata"]
        self.assertEqual(h.goal_scope(ports + other, R), sorted(ports + other))
        for name in (f"{R.instance}.memory", f"{R.instance}.rdata", f"{R.instance}.regzero",
                     f"{R.instance}.i_clk", R.instance):
            with self.assertRaisesRegex(h.Refused, "unresolved_h_scope"):
                h.goal_scope([name], R)

    def test_helper_goal_refuses_ram_private_h(self):
        private = f"{R.instance}.regzero == 1'b0"
        with self.assertRaises(native.GoalIneligible) as caught:
            self.goal(qh.identity(self.ws, expression=private))
        self.assertEqual(caught.exception.outcome, "unresolved_h_scope")
        allowed = f"{R.instance}.o_rdata == 2'b00 || wrapper.uut.cpu.decode.opcode != 5'h0"
        goal = self.goal(qh.identity(self.ws, expression=allowed))[0]
        self.assertEqual(goal["expression"], allowed)


class DefaultByteIdentity(unittest.TestCase):
    """ALU and decode render exactly what 0aaff7a rendered from the same fixtures."""

    GOAL = {"property": "civ_q_fixture", "expression": "1'b1"}
    LOCAL = ({"assume": "civ_lh_fixture", "expression": "1'b1"},)

    def rendered(self, boundary):
        expression = GOLDEN_EXPRESSIONS[boundary.key]
        imported = [{"assume": "civ_hc_c0", "consumer_expression": h.bind(expression, boundary, "consumer")}]
        return {
            "consumer_plain": native.consumer_script(JOB, boundary, []),
            "consumer_goal": native.consumer_script(JOB, boundary, [], self.GOAL),
            "consumer_local": native.consumer_script(JOB, boundary, [], None, self.LOCAL),
            "consumer_contract": native.consumer_script(JOB, boundary, imported),
            "consumer_context": "\n".join(native.consumer_context(JOB, boundary, imported)),
            "provider_plain": native.provider_script(JOB, boundary, []),
            "provider_contract": native.provider_script(JOB, boundary, [{"name": "c0", "expression": expression}]),
            "sst_rd": native.sst_script(JOB, boundary, imported, "rd"),
            "state_bits": list(h.expected_state_bits(boundary)),
            "replay_paths": h.replay_paths(boundary),
            "interface": list(native.interface_paths(boundary)),
        }

    def test_scripts_and_tables(self):
        for boundary in (h.ALU, h.DECODE):
            for name, value in self.rendered(boundary).items():
                self.assertEqual(fingerprint(value), GOLDEN[boundary.key][name], (boundary.key, name))

    @unittest.skipUnless((sh.RTL / "serv_top.v").is_file(), f"pinned SERV RTL not available under {sh.RTL}")
    def test_source_check_records(self):
        top = (sh.RTL / "serv_top.v").read_text()
        for boundary in (h.ALU, h.DECODE):
            check = h.verify_source(boundary, (sh.RTL / boundary.source_file).read_text(), top)
            self.assertEqual(fingerprint(check), GOLDEN[boundary.key]["source_check"], boundary.key)
            self.assertNotIn("memory_bits", check)


if __name__ == "__main__":
    unittest.main()
