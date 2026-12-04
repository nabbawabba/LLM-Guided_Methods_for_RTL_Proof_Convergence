"""Offline tests: contract requests on the whole-`rf_ram` boundary (rfram-contract, 2026-12-01).

The request layer now resolves the RAM's parameter-valued port ranges (`[width-1:0]`,
`[$clog2(depth)-1:0]`) from the boundary table, so a request declares their indices and the
witness carries the retained vector inputs. No Jasper, model or network. The module/top text
and every VCD and phase record below are synthetic FIXTURES (the module header is the pinned
serv_rf_ram.v header; nothing here is native evidence).

`DefaultRequestIdentity` pins the ALU/decode request-side bytes to digests rendered by the
parent commit 55e0633 from the same fixtures.
"""

import dataclasses
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from civ import generation
from civ import serv_hierarchy as h
from civ import serv_hierarchy_request as bridge
from civ.generation import digest, json_bytes
import test_rf_ram_boundary as rb
import test_serv_hierarchy as sh
import test_serv_hierarchy_request as thr

R = h.RF_RAM
CONSUMER_RUN, REPLAY_RUN = "20261201T000000Z-consumer-000000000000", "20261201T000100Z-replay-000000000000"
# Digests rendered by 55e0633 (`request_fingerprints`, `declaration_fingerprint`); see the class below.
GOLDEN_REQUESTS = {
    "default": "2e5d370180e8ecdbd59305efc0ca6031a24c38e487faf44bf016422b6bed5c86",
    "gate": "c4bf56a13109b7eb61e15844c745b18cce04369ee85fc754e0e9b766b50e71aa",
    "hold": "e5b81b77791dce869bd489d2df3d61a311a3f4c162424ec095145bacc6c655e0",
    "capture": "ed963e2a568573f0a7096dc6ce47d74db7d28d26e7ce09753c3f44ad11c8cae5",
    "prev": "d5ad2586780c2663b10d660b60433c7ec1757a41aae106a6ccc36b35f6e3721d",
    "all_gate": "d961e02e7afa1379378ca31e09c2a97eacf404b647524f5e7d67e07926e09e76",
    "consumer_context": "72646ad5ddf16aeabcae793eac7ce22144687209dad2f568f117277b1b71a2fc",
}
GOLDEN_DECLARATIONS = {
    "alu": "5a0f62541dee9c7278b0131c32f742d58f055795e342e23f649d0c33ca989436",
    "decode": "c7ca7aff7d4523e4cd05024a61a3ad417897342664052f0ec08fb9985a2951e3",
}


def ram_vcd(frames):
    """FIXTURE: the RAM's own retained input ports, as an exported consumer waveform declares them."""
    decls = [(("wrapper", "uut", "rf_ram"), name, width, f"[{width - 1}:0]" if width > 1 else None, code)
             for name, width, code in (("i_waddr", 10, "a"), ("i_wdata", 2, "b"), ("i_wen", 1, "c"),
                                       ("i_raddr", 10, "d"), ("i_ren", 1, "e"))]
    return thr.make_vcd(decls, frames)


class RamJob:
    """FIXTURE: one prepared rf_ram job with a consumer phase, its spurious RD replay and waveform."""

    def __init__(self, root, frames, outputs):
        self.root = Path(root).resolve()
        job = self.job = self.root / "job"
        prepared = job / "prepared"
        prepared.mkdir(parents=True)
        files = {"serv_rf_ram.v": rb.MODULE_TEXT, "serv_rf_top.v": rb.TOP_TEXT, "serv_top.v": "// top fixture\n",
                 "serv.init": "reset 1'b1\n", "rvfi_insn_check.sv": "// checker fixture\n",
                 "insn_add.v": "// spec fixture\n"}
        for name, text in files.items():
            (prepared / name).write_text(text)
        (prepared / "prepared.json").write_text(json.dumps(
            {"case_id": "serv_insn_add", "sha256": {n: digest(t.encode()) for n, t in files.items()}}))
        (prepared / "case.json").write_text('{"case_id": "serv_insn_add"}\n')
        (prepared / "hierarchy-case.json").write_text(json.dumps({"case": {"case_id": "serv_insn_add",
                                                                           "insn": "add"}}))
        (job / "job.json").write_text(json.dumps({
            "adapter": "serv_hierarchy", "case_id": "serv_insn_add", "boundary": "rf_ram",
            "instance": R.instance, "module": R.module,
            "prepared_case_sha256": digest((prepared / "case.json").read_bytes()),
            "source_check": h.verify_source(R, rb.MODULE_TEXT, rb.TOP_TEXT)}))
        run_dir = self.root / "workspace" / "artifacts" / "runs" / CONSUMER_RUN
        run_dir.mkdir(parents=True)
        raw = ram_vcd(frames).encode()
        (run_dir / "civ-trace-0.vcd").write_bytes(raw)
        trace = {"property": h.TARGETS["rd"], "trace_id": "1", "waveform": "civ-trace-0.vcd"}
        self.consumer_dir = job / "phases" / "consumer-aaaaaaaaaaaa"
        self.replay_dir = job / "phases" / "replay-bbbbbbbbbbbb"
        consumer = {
            "phase": "consumer", "boundary": "rf_ram", "case_id": "serv_insn_add", "contracts": [],
            "call": {"run_id": CONSUMER_RUN, "run_dir": str(run_dir)}, "cut_valid": True,
            "checks": {"init_relation": {"relation": "equal_all_free"},
                       "connected_parameters": {"csr_regs": "4", "depth": "576", "width": "2"}},
            "targets": {"rd": {"property": h.TARGETS["rd"], "verdict": "abstract_cex_unresolved",
                               "native": {"trace_length": str(len(frames)), "trace_id": "1"}, "trace": trace},
                        "pc": {"property": h.TARGETS["pc"], "verdict": "pending", "native": None, "trace": None}},
        }
        replay = {
            "phase": "replay", "call": {"run_id": REPLAY_RUN}, "consumer_phase": str(self.consumer_dir),
            "consumer_run_id": CONSUMER_RUN, "target": "rd", "trace": trace,
            "waveform": {"file": str(run_dir / "civ-trace-0.vcd"), "sha256": digest(raw), "bytes": len(raw)},
            "frames": [{"frame": i, "reset": "1" if i == 0 else "0", "o_rdata": value}
                       for i, value in enumerate(outputs)],
            "unresolved_terms": [], "violation": h.VIOLATIONS["rd"], "sequence_sha256": "0" * 64,
            "verdict": "spurious_for_this_projection", "problems": [],
        }
        for directory, record in ((self.consumer_dir, consumer), (self.replay_dir, replay)):
            directory.mkdir(parents=True)
            (directory / "record.json").write_text(json.dumps(record))

    def build(self, **kwargs):
        return bridge.build_request(self.job, self.consumer_dir, self.replay_dir, **kwargs)


FRAMES = [{"a": "0000000000", "b": "00", "c": "0", "d": "0000000000", "e": "0"},
          {"a": "0000100001", "b": "11", "c": "1", "d": "0000000011", "e": "1"},
          {"d": "1000010000", "e": "1"}]
OUTPUTS = ["00", "00", "11"]


class Ranges(unittest.TestCase):
    def test_the_ram_header_resolves_through_the_table_parameters(self):
        ranges = bridge.declared_ranges(rb.MODULE_TEXT, R)
        self.assertEqual(ranges["i_raddr"], ("[$clog2(depth)-1:0]", 9, 0))
        self.assertEqual(ranges["i_waddr"], ("[$clog2(depth)-1:0]", 9, 0))
        self.assertEqual(ranges["i_wdata"], ("[width-1:0]", 1, 0))
        self.assertEqual(ranges["o_rdata"], ("[width-1:0]", 1, 0))
        self.assertEqual((ranges["i_wen"], ranges["i_ren"], ranges["i_clk"]), (("", 0, 0),) * 3)
        self.assertEqual(bridge.range_bindings("[$clog2(depth)-1:0]", R), {"depth": 576})
        self.assertEqual(bridge.range_bindings("[width-1:0]", R), {"width": 2})

    @unittest.skipUnless((sh.RTL / "serv_rf_ram.v").is_file(), f"pinned SERV RTL absent under {sh.RTL}")
    def test_the_pinned_ram_header_resolves_the_same(self):
        self.assertEqual(bridge.declared_ranges((sh.RTL / "serv_rf_ram.v").read_text(), R),
                         bridge.declared_ranges(rb.MODULE_TEXT, R))

    def test_a_wrong_table_value_is_refused_not_resized(self):
        wrong = dataclasses.replace(R, parameters=(("width", "4"), ("csr_regs", "4"), ("depth", "288")))
        with self.assertRaisesRegex(bridge.Refused, r"of i_waddr is not 10 bits"):
            bridge.declared_ranges(rb.MODULE_TEXT, wrong)

    def test_without_the_table_parameters_the_ranges_stay_unknown(self):
        bare = dataclasses.replace(R, parameters=())
        ranges = bridge.declared_ranges(rb.MODULE_TEXT, bare)
        self.assertEqual(ranges["i_raddr"], ("[$clog2(depth)-1:0]", None, None))
        self.assertEqual(bridge.range_bindings("[width-1:0]", bare), {})


class Request(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.fx = RamJob(scratch.name, FRAMES, OUTPUTS)

    def test_ports_widths_and_retained_vector_inputs(self):
        request = self.fx.build(shapes=["hold_v1", "capture_v1", "prev_v1"], gate=True)
        context = json.loads(request.payload)["context"]
        interface = generation.contract_dialect(request)
        self.assertEqual(dict(interface.signals), {"i_waddr": 10, "i_wdata": 2, "i_wen": 1, "i_raddr": 10,
                                                    "i_ren": 1, "o_rdata": 2})
        self.assertEqual(interface.max_shift, 9)
        declared = {d["name"]: d for d in context["port_declarations"]}
        self.assertEqual({n: (d["declared_range"], d["msb_index"], d["lsb_index"]) for n, d in declared.items()},
                         {"i_clk": ("", 0, 0), "i_waddr": ("[$clog2(depth)-1:0]", 9, 0),
                          "i_wdata": ("[width-1:0]", 1, 0), "i_wen": ("", 0, 0),
                          "i_raddr": ("[$clog2(depth)-1:0]", 9, 0), "i_ren": ("", 0, 0),
                          "o_rdata": ("[width-1:0]", 1, 0)})
        self.assertEqual(declared["i_raddr"]["declared_range_parameters"], {"depth": 576})
        self.assertEqual(declared["o_rdata"]["declared_range_parameters"], {"width": 2})
        self.assertNotIn("declared_range_parameters", declared["i_ren"])
        frames = context["trace"]["frames"]
        self.assertEqual(frames[1]["retained_inputs"], {"i_waddr": "0000100001", "i_wdata": "11", "i_wen": "1",
                                                        "i_raddr": "0000000011", "i_ren": "1"})
        self.assertEqual(frames[2]["cut_outputs"], {"o_rdata": "11"})
        self.assertEqual(frames[2]["retained_inputs"]["i_raddr"], "1000010000")
        self.assertEqual(context["trace"]["input_projection"]["i_raddr"]["source"], "instance_port")
        self.assertEqual(context["trace"]["unresolved_inputs"], [])
        self.assertEqual(context["contract_shapes"], ["single_cycle", "hold_v1", "capture_v1", "prev_v1"])

    def test_vector_candidates_are_admitted_under_each_template(self):
        request = self.fx.build(shapes=["hold_v1", "capture_v1", "prev_v1"])
        path = self.fx.root / "request.json"
        path.write_bytes(request.payload)
        expressions = {
            "c_x0": ("((i_raddr >> 4) == 10'h000) |=> (o_rdata == 2'b00)", ["i_raddr", "o_rdata"], "prev_v1"),
            "c_hold": ("(i_ren == 1'b0) |=> (o_rdata == $past(o_rdata))", ["i_ren", "o_rdata"], "hold_v1"),
            "c_cap": ("(i_wen == 1'b1) |=> (o_rdata == $past(i_wdata & 2'b11))", ["i_wen", "i_wdata", "o_rdata"],
                      "capture_v1"),
        }
        response = self.fx.root / "response.json"
        response.write_bytes(json_bytes({"candidates": [
            {"id": cid, "expression": e, "rationale": "fixture", "signals": s}
            for cid, (e, s, _) in expressions.items()], "model_id": "fixture", "backend_id": "fixture"}))
        status, record = bridge.convert(path, response, "fixture:test", digest(request.payload))
        self.assertEqual((status, record["not_imported"]), ("contracts", []))
        self.assertEqual([(c["expression"], c["shape"]) for c in record["contracts"]],
                         [(e, shape) for e, _, shape in expressions.values()])
        self.assertEqual(h.bind(expressions["c_x0"][0], R, "consumer", "prev_v1"),
                         "((wrapper.uut.rf_ram.i_raddr >> 4) == 10'h000) |=> (wrapper.uut.rf_ram.o_rdata == 2'b00)")

    def test_ram_private_names_and_bad_widths_stay_refused(self):
        request = self.fx.build(shapes=["prev_v1"])
        path = self.fx.root / "request.json"
        path.write_bytes(request.payload)
        response = self.fx.root / "response.json"
        response.write_bytes(json_bytes({"candidates": [
            {"id": "c_bad", "expression": "(regzero == 1'b1) |=> (o_rdata == 2'b00)", "rationale": "fixture",
             "signals": ["o_rdata"]}], "model_id": "fixture", "backend_id": "fixture"}))
        status, record = bridge.convert(path, response, "fixture:test", digest(request.payload))
        self.assertEqual(status, "inadmissible")
        for bad in ("o_rdata == 3'b000", "(i_raddr >> 10) == 10'h0", "i_raddr[9:4] == 6'h0"):
            with self.assertRaises(ValueError, msg=bad):
                generation.vector_tokens(bad, generation.contract_dialect(request))


def strip_root(request, root):
    """Digest of the request with the fixture root replaced; the context digest and the two record
    digests are left out because the fixture records name the (temporary) root themselves."""
    context = dict(json.loads(request.payload)["context"])
    context.pop("context_sha256")
    context["bindings"] = {k: v for k, v in context["bindings"].items()
                           if k not in ("consumer_record_sha256", "replay_record_sha256")}
    record = dict(json.loads(request.payload), context=context)
    return hashlib.sha256(json.dumps(record, sort_keys=True).replace(str(root), "<ROOT>").encode()).hexdigest()


REQUEST_VARIANTS = {
    "default": {}, "gate": {"gate": True}, "hold": {"shapes": ["hold_v1"]},
    "capture": {"shapes": ["hold_v1", "capture_v1"]}, "prev": {"shapes": ["prev_v1"]},
    "all_gate": {"shapes": ["hold_v1", "capture_v1", "prev_v1"], "gate": True},
    "consumer_context": {"consumer_context": True},
}


def request_fingerprints():
    """{variant: digest} of the decode fixture request (test_serv_hierarchy_request.BridgeTest), root-free."""
    case = thr.BridgeTest("test_request_is_a_typed_vector_contract_request")
    case.setUp()
    try:
        return {name: strip_root(case.build(**kwargs), case.root) for name, kwargs in REQUEST_VARIANTS.items()}
    finally:
        case.doCleanups()


def declaration_fingerprint(boundary):
    """Digest of every port's resolved range and parameter bindings in the pinned source."""
    ranges = bridge.declared_ranges((sh.RTL / boundary.source_file).read_text(), boundary)
    rows = [[n, list(r), bridge.range_bindings(r[0], boundary) if r[1] is not None else {}]
            for n, r in sorted(ranges.items())]
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


class DefaultRequestIdentity(unittest.TestCase):
    """Decode requests and ALU/decode declared ranges are what 55e0633 rendered."""

    def test_decode_fixture_requests(self):
        self.assertEqual(request_fingerprints(), GOLDEN_REQUESTS)

    @unittest.skipUnless((sh.RTL / "serv_alu.v").is_file() and (sh.RTL / "serv_decode.v").is_file(),
                         f"pinned SERV RTL absent under {sh.RTL}")
    def test_pinned_alu_and_decode_declarations(self):
        self.assertEqual({b.key: declaration_fingerprint(b) for b in (h.ALU, h.DECODE)}, GOLDEN_DECLARATIONS)


if __name__ == "__main__":
    unittest.main()
