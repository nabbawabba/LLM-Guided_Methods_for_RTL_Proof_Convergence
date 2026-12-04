"""Offline tests for the opt-in consumer-side context of C requests (`--consumer-context`).

No Jasper, no model. Fan-out discovery is tested on synthetic parent text and on the bridge's
synthetic job (test_serv_hierarchy_request's fixture, extended with one reader module and its
scope in the waveform). The retained-request tests rebuild the stored real requests of the forced
SW decode trial (CIV_CONSUMER_CONTEXT_FIXTURE, default <final project>/artifacts/flow-blocking/
m2-sw-forced4-119: loop/loop.json, job/ and the consumer runs it names) and are skipped where it is
absent. The loop tests reuse test_serv_bc_loop's FakeOps and reviewed-runtime stand-ins.
"""

import contextlib
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

from civ import claude_provider, generation
from civ import serv_bc_loop as bc
from civ import serv_hierarchy as h
from civ import serv_hierarchy_request as bridge
from civ.generation import digest, json_bytes
import test_serv_bc_loop as tl
import test_serv_hierarchy_request as tr

REPO = Path(__file__).resolve().parents[1]
FIXTURE = Path(os.environ.get("CIV_CONSUMER_CONTEXT_FIXTURE",
                              REPO.parents[1] / "artifacts" / "flow-blocking" / "m2-sw-forced4-119"))


def _fixture_usable():
    try:
        loop = json.loads((FIXTURE / "loop" / "loop.json").read_bytes())
        consumers = [json.loads((Path(r["consumer"]) / "record.json").read_bytes())
                     for r in loop["rounds"] if r.get("request")]
        return bool(consumers) and all(Path(c["call"]["run_dir"]).is_dir() for c in consumers) \
            and (FIXTURE / "job" / "prepared" / "serv_top.v").is_file()
    except (OSError, ValueError, KeyError, TypeError):
        return False


EVIDENCE = _fixture_usable()


def module(name, *ports):
    return f"module {name} (\n" + ",\n".join(f"  {p}" for p in ports) + ");\nendmodule\n"


class Fanout(unittest.TestCase):
    """Structural discovery on synthetic text: instantiation forms, directions, scopes, comments."""

    TEXTS = {
        "serv_decode.v": tr.module_text(h.DECODE),
        "serv_state.v": module("serv_state", "input wire i_clk", "input wire i_dbus_en",
                               "input wire [0:0] i_alu_rd_sel1", "output reg o_jump"),
        "serv_csr.v": module("serv_csr", "input wire i_mem_op", "input  i_e_op"),
        "serv_ctrl.v": module("serv_ctrl", "output wire o_drive", "input wire i_other"),
        "serv_aligner.v": module("serv_aligner", "input wire i_x"),
        "serv_top.v": tr.top_text(h.DECODE).replace("endmodule", """
  // serv_ctrl commented (.i_other (rd_op));
  serv_state #(.W (W), .X ((1)))
  state (.i_clk (clk), .i_dbus_en (dbus_en), .i_alu_rd_sel1 (alu_rd_sel[1]), .o_jump (jump));
  generate if (WITH_CSR) begin : gen_csr
    serv_csr csr (.i_mem_op (!mtval_pc), .i_e_op ( e_op ));
  end endgenerate
  serv_ctrl ctrl (.o_drive (utype), .i_other (4'h0));
  generate if (ALIGN) begin : gen_align
    serv_aligner align (.i_x (rd_op));
  end endgenerate
endmodule"""),
    }

    def test_readers_are_found_structurally_in_source_order(self):
        fanout = bridge.consumer_fanout(h.DECODE, self.TEXTS)
        self.assertEqual((fanout["parent_file"], fanout["parent_module"], fanout["parent_scope"]),
                         ("serv_top.v", "serv_top", "wrapper.uut.cpu"))
        readers = {r["instance"]: r for r in fanout["readers"]}
        self.assertEqual(list(readers), ["state", "csr", "align"])
        self.assertEqual([(x["cut_output"], x["reader_port"], x["reader_direction"], x["connection"])
                          for x in readers["state"]["reads"]],
                         [("o_dbus_en", "i_dbus_en", "input", "dbus_en"),
                          ("o_alu_rd_sel", "i_alu_rd_sel1", "input", "alu_rd_sel[1]")])
        self.assertEqual(readers["state"]["elaborated_path"], "wrapper.uut.cpu.state")
        self.assertEqual(readers["csr"]["elaborated_path"], "wrapper.uut.cpu.gen_csr.csr")
        self.assertEqual([x["cut_output"] for x in readers["csr"]["reads"]], ["o_mtval_pc", "o_e_op"])
        # Not in the hierarchy table: listed, but no path (so no source or values later).
        self.assertIsNone(readers["align"]["elaborated_path"])
        self.assertIn("no unique path", readers["align"]["note"])
        # The output connection of ctrl and the commented instantiation read nothing.
        unread = {u["cut_output"] for u in fanout["unread_cut_outputs"]}
        self.assertIn("o_ctrl_utype", unread)
        self.assertNotIn("o_rd_op", unread)   # read by align
        self.assertEqual(len(unread), len(h.DECODE.outputs) - 5)

    def test_ambiguous_modules_and_unknown_directions(self):
        texts = dict(self.TEXTS, **{"copy.v": self.TEXTS["serv_csr.v"]})
        fanout = bridge.consumer_fanout(h.DECODE, texts)
        self.assertNotIn("csr", [r["instance"] for r in fanout["readers"]])
        self.assertEqual(bridge.port_direction(self.TEXTS["serv_state.v"], "serv_state", "i_alu_rd_sel1"), "input")
        self.assertEqual(bridge.port_direction(self.TEXTS["serv_state.v"], "serv_state", "o_jump"), "output")
        self.assertIsNone(bridge.port_direction(self.TEXTS["serv_state.v"], "serv_state", "cnt_lsb"))
        self.assertIsNone(bridge.port_direction(self.TEXTS["serv_state.v"], "serv_other", "i_clk"))

    def test_elaborated_path_needs_one_direct_child(self):
        self.assertEqual(bridge.elaborated_path("wrapper.uut", "rf_ram_if"), "wrapper.uut.rf_ram_if")
        self.assertEqual(bridge.elaborated_path("wrapper.uut.cpu", "debug"), "wrapper.uut.cpu.gen_debug.debug")
        self.assertIsNone(bridge.elaborated_path("wrapper.uut", "state"))   # nested in cpu, not a child
        self.assertIsNone(bridge.elaborated_path("wrapper.uut.cpu", "missing"))


@unittest.skipUnless(EVIDENCE, f"no consumer-context fixture at {FIXTURE}")
class RealFanout(unittest.TestCase):
    """The pinned SERV sources of the fixture job, for the three recorded boundaries."""

    @classmethod
    def setUpClass(cls):
        prepared = FIXTURE / "job" / "prepared"
        cls.texts = {p.name: p.read_text() for p in prepared.iterdir() if p.suffix in (".v", ".sv")}

    def readers(self, boundary):
        return bridge.consumer_fanout(boundary, self.texts)

    def test_decode_fanout(self):
        fanout = self.readers(h.DECODE)
        self.assertEqual([(r["instance"], r["module"], r["elaborated_path"]) for r in fanout["readers"]], [
            ("state", "serv_state", "wrapper.uut.cpu.state"), ("immdec", "serv_immdec", "wrapper.uut.cpu.immdec"),
            ("bufreg", "serv_bufreg", "wrapper.uut.cpu.bufreg"),
            ("bufreg2", "serv_bufreg2", "wrapper.uut.cpu.bufreg2"), ("ctrl", "serv_ctrl", "wrapper.uut.cpu.ctrl"),
            ("alu", "serv_alu", "wrapper.uut.cpu.alu"), ("rf_if", "serv_rf_if", "wrapper.uut.cpu.rf_if"),
            ("mem_if", "serv_mem_if", "wrapper.uut.cpu.mem_if"),
            ("csr", "serv_csr", "wrapper.uut.cpu.gen_csr.csr"),
            ("debug", "serv_debug", "wrapper.uut.cpu.gen_debug.debug")])
        state = {x["cut_output"]: x["reader_port"] for x in fanout["readers"][0]["reads"]}
        self.assertEqual((state["o_dbus_en"], state["o_two_stage_op"], state["o_alu_rd_sel"]),
                         ("i_dbus_en", "i_two_stage_op", "i_alu_rd_sel1"))
        self.assertEqual(fanout["unread_cut_outputs"][0]["cut_output"], "o_ext_funct3")
        self.assertEqual(len(fanout["unread_cut_outputs"]), 1)
        self.assertEqual(fanout["cut_outputs_leaving_parent_as_port"], ["o_ext_funct3", "o_mem_cmd"])
        # The boundary table's hand-written reader notes agree wherever they name instances.
        found = {}
        for reader in fanout["readers"]:
            for x in reader["reads"]:
                found.setdefault(x["cut_output"], set()).add(reader["instance"])
        for port in h.DECODE.outputs:
            named = {r for r in port.readers if bridge.IDENT.fullmatch(r)}
            with self.subTest(port=port.name):
                self.assertEqual(found.get(port.name, set()), named)

    def test_alu_and_rf_ram_fanout(self):
        alu = self.readers(h.ALU)
        self.assertEqual([(r["instance"], r["elaborated_path"], [(x["cut_output"], x["reader_port"]) for x in r["reads"]])
                          for r in alu["readers"]],
                         [("state", "wrapper.uut.cpu.state", [("o_cmp", "i_alu_cmp")]),
                          ("rf_if", "wrapper.uut.cpu.rf_if", [("o_rd", "i_alu_rd")])])
        rf = self.readers(h.RF_RAM)
        self.assertEqual((rf["parent_file"], rf["parent_module"], rf["parent_scope"]),
                         ("serv_rf_top.v", "serv_rf_top", "wrapper.uut"))
        self.assertEqual([(r["instance"], r["module"], r["elaborated_path"],
                           [(x["cut_output"], x["reader_port"]) for x in r["reads"]]) for r in rf["readers"]],
                         [("rf_ram_if", "serv_rf_ram_if", "wrapper.uut.rf_ram_if", [("o_rdata", "i_rdata")])])
        self.assertEqual((alu["unread_cut_outputs"], rf["unread_cut_outputs"]), ([], []))


class SyntheticRequest(unittest.TestCase):
    """The bridge's synthetic job plus one reader module (serv_state) and its scope in the waveform."""

    VCD = tr.VCD.replace("$upscope $end\n$upscope $end\n$upscope $end\n$upscope $end\n", """$upscope $end
$scope module state $end
$var wire 1 $ i_dbus_en $end
$var reg 4 % gen_cnt.cnt_lsb [3:0] $end
$var wire 1 & o_jump $end
$var wire 1 ' twice $end
$var wire 1 ( twice $end
$upscope $end
$upscope $end
$upscope $end
$upscope $end
""", 1).replace("#0\n0!\n", "#0\n0!\n1$\nbx %\n0&\n").replace("#10\n0!\n", "#10\n0!\n0$\nb0011 %\n1&\n")

    def setUp(self):
        fx = tr.BridgeTest("test_request_is_a_typed_vector_contract_request")
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        self.fx = fx
        prepared = fx.job / "prepared"
        files = {"serv_state.v": Fanout.TEXTS["serv_state.v"],
                 "serv_top.v": tr.top_text(h.DECODE).replace("endmodule", """
  serv_state state (.i_clk (clk), .i_dbus_en (dbus_en), .i_alu_rd_sel1 (alu_rd_sel[1]), .o_jump (jump));
endmodule""")}
        for name, text in files.items():
            (prepared / name).write_text(text)
        pins = json.loads((prepared / "prepared.json").read_text())
        pins["sha256"].update({n: digest(t.encode()) for n, t in files.items()})
        (prepared / "prepared.json").write_text(json.dumps(pins))
        run_dir = Path(fx.consumer["call"]["run_dir"])
        (run_dir / "civ-trace-0.vcd").write_text(self.VCD)
        raw = self.VCD.encode()
        fx.replay["waveform"].update(sha256=digest(raw), bytes=len(raw))
        fx.write_records()

    def build(self, **kwargs):
        return self.fx.build(gate=True, **kwargs)

    def test_default_unchanged_and_option_adds_labelled_sections(self):
        default, opted = self.build(), self.build(consumer_context=True)
        self.assertNotIn(b"consumer_context", default.payload)
        self.assertNotIn(b"consumer_side", default.payload)
        a, b = json.loads(default.payload), json.loads(opted.payload)
        self.assertEqual(b["instructions"], a["instructions"] + bridge.CONSUMER_INSTRUCTION)
        self.assertTrue(a["instructions"].endswith(bridge.GATE_INSTRUCTION))
        self.assertIs(b["context"]["consumer_context"], True)
        same = {k: v for k, v in b["context"].items() if k not in ("consumer_context", "consumer_side",
                                                                    "context_sha256")}
        self.assertEqual(same, {k: v for k, v in a["context"].items() if k != "context_sha256"})
        self.assertEqual(b["context"]["context_sha256"], digest(json_bytes(
            {k: v for k, v in b["context"].items() if k != "context_sha256"})))
        self.assertEqual(generation.contract_dialect(opted).names, generation.contract_dialect(default).names)
        self.assertEqual(generation.contract_shapes(opted), generation.contract_shapes(default))
        self.assertIn(b"context.consumer_side", claude_provider.render_prompt(opted))
        side = b["context"]["consumer_side"]
        self.assertEqual([r["instance"] for r in side["fanout"]["readers"]], ["state"])
        self.assertEqual([(s["file"], s["truncated"]) for s in side["sources"]], [("serv_state.v", False)])
        rows = {r["signal"]: r for r in side["witness_signals"]["rows"]}
        self.assertEqual(list(rows), ["wrapper.uut.cpu.state.i_dbus_en", "wrapper.uut.cpu.state.gen_cnt.cnt_lsb",
                                      "wrapper.uut.cpu.state.o_jump"])
        self.assertEqual(rows["wrapper.uut.cpu.state.i_dbus_en"]["values"], ["1", "0"])
        self.assertEqual(rows["wrapper.uut.cpu.state.i_dbus_en"]["declared"], "input port")
        self.assertEqual(rows["wrapper.uut.cpu.state.gen_cnt.cnt_lsb"]["values"], [None, "0011"])
        self.assertEqual(rows["wrapper.uut.cpu.state.gen_cnt.cnt_lsb"]["declared"], "not a port of the module")
        self.assertEqual(rows["wrapper.uut.cpu.state.o_jump"]["declared"], "output port")
        self.assertEqual(side["witness_signals"]["scope_notes"][0]["left_out"], ["twice"])
        self.assertEqual(side["witness_signals"]["waveform_sha256"], digest(self.VCD.encode()))
        self.assertEqual(side["truncation"], [])
        # The CLI writes the same bytes.
        output = self.fx.root / "cli.json"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bridge.main(["request", "--job", str(self.fx.job), "--consumer", str(self.fx.consumer_dir),
                                          "--replay", str(self.fx.replay_dir), "--signal", "i_wb_rdt",
                                          "--signal", "i_wb_en", "--signal", "o_rd_op", "--signal", "o_alu_rd_sel",
                                          "--blocking-gate", "--consumer-context", "--output", str(output)]), 0)
        self.assertEqual(output.read_bytes(), opted.payload)

    def test_admission_is_unchanged_consumer_names_stay_refused(self):
        request = self.build(consumer_context=True)
        path = self.fx.root / "request.json"
        path.write_bytes(request.payload)
        response = self.fx.respond([self.fx.candidate("wrapper.uut.cpu.state.i_dbus_en == 1'b0", ["o_rd_op"])])
        status, record = bridge.convert(path, response, "test-fixture:not-model-output", digest(request.payload))
        self.assertNotEqual(status, "contracts")
        self.assertEqual(record["contracts"], [])

    def test_bad_option_value_and_source_drift_refuse(self):
        with self.assertRaisesRegex(bridge.Refused, "true or false"):
            self.build(consumer_context="yes")
        (self.fx.job / "prepared" / "serv_state.v").write_text("module serv_state; endmodule\n")
        with self.assertRaisesRegex(bridge.Refused, "drift"):
            self.build(consumer_context=True)


@unittest.skipUnless(EVIDENCE, f"no consumer-context fixture at {FIXTURE}")
class RealRequest(unittest.TestCase):
    """Rebuilds of the stored C requests of the forced SW decode trial (read-only)."""

    @classmethod
    def setUpClass(cls):
        cls.loop = json.loads((FIXTURE / "loop" / "loop.json").read_bytes())
        cls.rounds = [r for r in cls.loop["rounds"] if r.get("request")]

    def build(self, entry, **kwargs):
        q, p = entry["request"], self.loop["policy"]
        return bridge.build_request(self.loop["job"], entry["consumer"], q["replay"], (), q["feedback"],
                                    p["max_candidates"], tuple(p["shapes"]), gate=True, **kwargs)

    def test_default_rebuild_is_byte_identical(self):
        for entry in self.rounds:
            with self.subTest(request=entry["request"]["path"]):
                payload = self.build(entry).payload
                self.assertEqual(digest(payload), entry["request"]["sha256"])
                self.assertEqual(payload, Path(entry["request"]["path"]).read_bytes())

    def test_last_round_with_consumer_context(self):
        entry = self.rounds[-1]
        default, opted = self.build(entry), self.build(entry, consumer_context=True)
        self.assertEqual(opted.payload, self.build(entry, consumer_context=True).payload)   # deterministic
        self.assertLessEqual(len(opted.payload), bridge.REQUEST_BYTES)
        a, b = json.loads(default.payload)["context"], json.loads(opted.payload)["context"]
        self.assertIs(b["consumer_context"], True)
        self.assertEqual({k: v for k, v in b.items() if k not in ("consumer_context", "consumer_side", "context_sha256")},
                         {k: v for k, v in a.items() if k != "context_sha256"})
        side = b["consumer_side"]
        self.assertEqual([s["file"] for s in side["sources"]],
                         ["serv_state.v", "serv_immdec.v", "serv_bufreg.v", "serv_bufreg2.v", "serv_ctrl.v",
                          "serv_alu.v", "serv_rf_if.v", "serv_mem_if.v", "serv_csr.v", "serv_debug.v"])
        rows = {r["signal"]: r for r in side["witness_signals"]["rows"]}
        length = a["trace"]["length"]
        self.assertTrue(all(len(r["values"]) == length for r in rows.values()))
        for name in ("o_rf_wreq", "o_rf_rreq", "i_rf_ready", "trap_pending", "init_done", "gen_cnt_w_eq_1.cnt_lsb",
                     "i_dbus_en", "i_two_stage_op"):
            self.assertIn(f"wrapper.uut.cpu.state.{name}", rows)
        self.assertFalse(any(s.startswith("wrapper.uut.cpu.decode.") for s in rows))
        self.assertEqual(side["truncation"], [])

    def test_bounds_truncate_deterministically_with_notes(self):
        entry = self.rounds[-1]
        default = len(self.build(entry).payload)
        cases = (
            ("CONSUMER_SIGNALS", 10, lambda s: (len(s["witness_signals"]["rows"]) == 10, "signal_rows")),
            ("CONSUMER_SIGNAL_BYTES", 5000, lambda s: (sum(bridge.size(r) for r in s["witness_signals"]["rows"])
                                                       <= 5000, "signal_rows")),
            ("CONSUMER_FILE_CHARS", 1000, lambda s: (all(len(x["text"]) <= 1000 and x["truncated"]
                                                         for x in s["sources"]), "file_characters")),
            ("CONSUMER_SOURCE_CHARS", 20000, lambda s: ([x["file"] for x in s["sources"]] == [
                "serv_state.v", "serv_immdec.v", "serv_bufreg.v"], "source_characters")),
            ("REQUEST_BYTES", default + 60000, lambda s: (True, "request_bytes")),
        )
        for name, value, check in cases:
            with self.subTest(limit=name), mock.patch.object(bridge, name, value):
                first = self.build(entry, consumer_context=True)
                self.assertEqual(first.payload, self.build(entry, consumer_context=True).payload)
                self.assertLessEqual(len(first.payload), bridge.REQUEST_BYTES)
                side = json.loads(first.payload)["context"]["consumer_side"]
                ok, limit = check(side)
                self.assertTrue(ok)
                self.assertIn(limit, [t["limit"] for t in side["truncation"]])
        with mock.patch.object(bridge, "REQUEST_BYTES", default - 1), \
                self.assertRaisesRegex(bridge.Refused, "even without consumer-side"):
            self.build(entry, consumer_context=True)


class ContextOps(tl.FakeOps):
    def request(self, job, consumer, replay, feedback, max_candidates, shapes, consumer_context=False):
        self.calls.append(("request", str(replay), list(feedback), max_candidates, shapes, consumer_context))
        return json.dumps({"replay": str(replay), "n": len(self.calls), "cc": consumer_context}).encode()


class LoopOption(tl.LoopCase):
    def two_rounds(self, ops, **init):
        loop = self.loop(ops, **init)
        first = loop.step()
        second = self.answer(loop, first, ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual((second["status"], second["round"]), ("awaiting_response", 2))
        return loop, second

    def test_default_loop_passes_no_option_and_pins_nothing(self):
        ops = tl.FakeOps(self.root, [tl.both(tl.CEX)] * 2, [tl.SP] * 4, proves=[["c1"]], gate={"c1": "blocked"})
        loop, report = self.two_rounds(ops)   # FakeOps.request has no consumer_context keyword
        self.assertNotIn("consumer_context", self.index())
        self.assertNotIn("consumer_context", report)
        self.assertEqual(ops.count("request"), 2)

    def test_pinned_option_reaches_every_c_request(self):
        ops = ContextOps(self.root, [tl.both(tl.CEX)] * 2, [tl.SP] * 4, proves=[["c1"]], gate={"c1": "blocked"})
        loop, report = self.two_rounds(ops, consumer_context=True)
        self.assertIs(self.index()["consumer_context"], True)
        self.assertIs(report["consumer_context"], True)
        self.assertEqual([c[-1] for c in ops.calls if c[0] == "request"], [True, True])
        self.assertIs(loop.status()["consumer_context"], True)

    def test_tampered_or_bad_values_refuse(self):
        ops = ContextOps(self.root, [tl.both(tl.CEX)], [tl.SP] * 2)
        with self.assertRaises(ValueError):
            bc.Loop(self.root / "bad", ops).init(ops.job, consumer_context="yes")
        loop = self.loop(ops, consumer_context=True)
        for value in (False, "true", 1):
            data = self.index()
            data["consumer_context"] = value
            self.rewrite(data)
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "exactly true"):
                loop.status()

    def test_cli_flag(self):
        ops = ContextOps(self.root, [], [])
        with contextlib.redirect_stdout(io.StringIO()):
            bc.main(["init", "--loop", str(self.root / "loop"), "--job", str(ops.job), "--consumer-context"], ops=ops)
            bc.main(["init", "--loop", str(self.root / "plain"), "--job", str(ops.job)], ops=ops)
        self.assertIs(self.index()["consumer_context"], True)
        self.assertNotIn("consumer_context", json.loads((self.root / "plain" / bc.FILE).read_text()))

    def test_native_ops_needs_the_keyword_only_when_opted_in(self):
        calls = []
        native, old_bridge = tl.reviewed_runtime(calls, self.root)
        ops = bc.NativeOps(native, old_bridge)
        ops.request("J", "C", "R", ["B"], 3, ("hold_v1",))
        self.assertEqual(calls[-1], ("build_request", ("B",), 3, ("hold_v1",), True))
        with self.assertRaisesRegex(bc.RuntimeUnavailable, "consumer_context"):
            ops.request("J", "C", "R", ["B"], 3, ("hold_v1",), consumer_context=True)
        seen = []

        def build_request(job_dir, consumer_dir, replay_dir, signals=(), feedback_dirs=(), max_candidates=3,
                          shapes=(), gate=False, consumer_context=False):
            seen.append((gate, consumer_context))
            return SimpleNamespace(payload=b"{}")

        ops = bc.NativeOps(native, SimpleNamespace(__name__="bridge", build_request=build_request))
        ops.request("J", "C", "R", [], 3, ())
        ops.request("J", "C", "R", [], 3, (), consumer_context=True)
        self.assertEqual(seen, [(True, False), (True, True)])


if __name__ == "__main__":
    unittest.main()
