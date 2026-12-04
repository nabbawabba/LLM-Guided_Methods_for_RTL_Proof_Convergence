"""Offline tests: the connected replay consumes the complete exported witness.

Hand-written runner-shaped records and waveforms (the runtime fixtures), not
evidence about the installed tool. Lengths above the former default of 64 frames are
exercised directly and through `serv_hierarchy_native.replay_plan`, the gate witness
and the request bridge.
"""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
from civ.generation import digest
import test_serv_hierarchy as sh
import test_serv_hierarchy_request as br

D = h.DECODE
RD_SEL = "wrapper.uut.cpu.decode.o_alu_rd_sel"
LONG = (65, 73, 130, 257)


def samples(n):
    """n rising-edge samples: reset only at frame 0, o_alu_rd_sel = frame index mod 8."""
    return tuple({"testbench.reset": "1" if i == 0 else "0",
                  f"testbench.{RD_SEL}": format(i % 8, "03b"),
                  "testbench.wrapper.uut.cpu.decode.o_rd_op": str(i % 2)} for i in range(n))


def long_vcd(n):
    """A consumer-shaped waveform of n frames (decoder outputs at the instance, inputs as parent nets)."""
    head = sh.GATE_VCD[:sh.GATE_VCD.index("#0")]
    body = []
    for i in range(n):
        body += [f"#{10 * i}", "0!", f"{1 if i == 0 else 0}\"", f"{i % 2}#", f"b{i % 8:03b} $",
                 f"b{i:032b} %", f"{i % 2}&", f"#{10 * i + 5}", "1!"]
    return head + "\n".join(body) + "\n"


def frames_of(sequence):
    return sequence.split(" ##1 ")


class ReplayCover(unittest.TestCase):
    def test_every_frame_above_64_is_pinned_and_the_violation_stays_last(self):
        for n in LONG:
            with self.subTest(n=n):
                sequence, pinned, unresolved = h.replay_cover(samples(n), D, "pc")
                frames = frames_of(sequence)
                self.assertEqual((len(frames), len(pinned)), (n, n))
                self.assertEqual([p["frame"] for p in pinned], list(range(n)))
                self.assertTrue(frames[0].startswith("(reset && "))
                for k in (1, 63, 64, n // 2, n - 1):            # middle frames keep their own values
                    self.assertTrue(frames[k].startswith("(!reset && "))
                    self.assertIn(f"{RD_SEL} == 3'b{k % 8:03b}", frames[k])
                self.assertEqual(sequence.count(h.VIOLATIONS["pc"]), 1)
                self.assertTrue(frames[-1].endswith(f"({h.VIOLATIONS['pc']}))"))
                self.assertEqual(len(unresolved), n * (len(D.outputs) - 2))

    def test_short_witnesses_render_exactly_as_before(self):
        for n in (1, 2, 37, 64):
            with self.subTest(n=n):
                self.assertEqual(h.replay_cover(samples(n), D, "rd"),
                                 h.replay_cover(samples(n), D, "rd", max_frames=64))

    def test_explicit_guard_and_empty_input(self):
        self.assertEqual(len(frames_of(h.replay_cover(samples(73), D, "pc", max_frames=73)[0])), 73)
        with self.assertRaisesRegex(h.Refused, "above the explicit guard of 72"):
            h.replay_cover(samples(73), D, "pc", max_frames=72)
        for bad in (0, -1, True, 1.5, "64"):
            with self.subTest(bad=bad), self.assertRaisesRegex(h.Refused, "positive integer"):
                h.replay_cover(samples(2), D, "rd", max_frames=bad)
        for limit in (None, 5):
            with self.assertRaisesRegex(h.Refused, "at least one frame"):
                h.replay_cover((), D, "rd", max_frames=limit)
        with self.assertRaises(h.Refused):   # frame 0 must still be the reset frame
            h.replay_cover(samples(80)[1:], D, "pc")


class NativePropagation(unittest.TestCase):
    """replay_plan -> replay script -> gate witness, on a 73-frame PC counterexample."""

    N = 73

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = sh.Workspace(self.tmp.name)
        pin = patch.object(native.guards, "macro_pin", return_value={"guard": "test pin"})
        pin.start()
        self.addCleanup(pin.stop)
        self.vcd = long_vcd(self.N)

    def consumer(self):
        events = [sh.SERV_CONTEXT, *sh.cut_events(),
                  {"event": "h_query", "id": "module", "status": "ok", "raw": "serv_decode"},
                  {"event": "h_query", "id": "clk_equiv", "status": "ok", "raw": "clock wrapper.clock"},
                  {"event": "h_connected_parameter", "name": "MDU", "value": "1'b0"},
                  {"event": "h_connected_parameter", "name": "PRE_REGISTER", "value": "1'b1"},
                  *sh.init_events(D.instance + "."), {"event": "h_assumes", "assumes": " ".join(h.ASSUMPTIONS)},
                  sh.policy("consumer", 60),
                  sh.result_event(h.TARGETS["rd"], "abstract_consumer", "proven"),
                  sh.result_event(h.TARGETS["pc"], "abstract_consumer", "cex",
                                  trace_length=str(self.N), trace_id="2"),
                  {"event": "h_trace", "property": h.TARGETS["pc"], "trace_id": "2", "waveform": "civ-trace-1.vcd"}]
        phase_dir, call = self.ws.run("consumer", native.consumer_script(self.ws.job, D, []), events)
        (Path(call["run_dir"]) / "civ-trace-1.vcd").write_text(self.vcd)
        (phase_dir / "record.json").write_text(json.dumps({
            "phase": "consumer", "call": call, "boundary": "decode", "case_id": "serv_insn_add", "contracts": []}))
        return phase_dir

    def test_plan_script_and_gate_witness_keep_all_frames(self):
        consumer_dir = self.consumer()
        plan = native.replay_plan(self.ws.job, self.ws.workspace, consumer_dir, "pc")
        self.assertEqual(len(plan["frames"]), self.N)
        self.assertEqual(plan["waveform"]["sha256"], digest(self.vcd.encode()))
        frames = frames_of(plan["sequence"])
        self.assertEqual(len(frames), self.N)
        self.assertIn(f"{RD_SEL} == 3'b{(self.N - 1) % 8:03b}", frames[-1])
        self.assertTrue(frames[-1].endswith(f"({h.VIOLATIONS['pc']}))"))
        script = native.replay_script(self.ws.job, plan["sequence"]).decode()
        self.assertIn(f"cover -name {native.REPLAY_COVER} {{{plan['sequence']}}}", script)
        self.assertIn("set_prove_time_limit 60s", script)                 # the unchanged replay budget
        events = [sh.SERV_CONTEXT, sh.roster("replay"),
                  {"event": "h_replay_cover", "property": f"<embedded>::{native.REPLAY_COVER}"},
                  sh.policy("replay", 60), sh.result_event(f"<embedded>::{native.REPLAY_COVER}", "replay", "unreachable")]
        replay_dir, call = self.ws.run("replay", native.replay_script(self.ws.job, plan["sequence"]), events)
        (replay_dir / "record.json").write_text(json.dumps({
            "phase": "replay", "call": call, "target": "pc", "consumer_phase": str(consumer_dir.resolve())}))
        self.assertEqual(native.revalidate_replay(self.ws.job, replay_dir, self.ws.workspace)["verdict"],
                         "spurious_for_this_projection")
        witness, choice, replan, _ = native.gate_witness(self.ws.job, self.ws.workspace, consumer_dir, replay_dir)
        self.assertEqual((choice, len(witness.frames), witness.source["trace_length"]), ("pc", self.N, self.N))
        self.assertEqual((witness.anchors[0], witness.anchors[-1]), ("reset", "!reset"))
        self.assertEqual(witness.endpoint, h.VIOLATIONS["pc"])
        self.assertEqual(witness.frames[64][f"{D.instance}.o_alu_rd_sel"], format(64 % 8, "03b"))
        self.assertEqual(replan["sequence"], plan["sequence"])


class BridgePropagation(unittest.TestCase):
    def test_request_trace_carries_every_frame(self):
        n = 73
        fixture = br.BridgeTest("test_request_is_a_typed_vector_contract_request")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        text = br.VCD[:br.VCD.index("#0")] + "".join(
            f"#{10 * i}\n0!\nb{i:030b} \"\n{i % 2}#\n#{10 * i + 5}\n1!\n" for i in range(n))
        waveform = Path(fixture.replay["waveform"]["file"])
        waveform.write_text(text)
        fixture.consumer["targets"]["rd"]["native"]["trace_length"] = str(n)
        fixture.replay["frames"] = [{"frame": i, "reset": "1" if i == 0 else "0",
                                     **{p.name: ("0" * p.width if p.name != "o_ext_funct3" else None)
                                        for p in D.outputs}} for i in range(n)]
        fixture.replay["waveform"].update(sha256=digest(text.encode()), bytes=len(text.encode()))
        fixture.replay["unresolved_terms"] = [{"frame": i, "port": "o_ext_funct3", "value": None} for i in range(n)]
        fixture.write_records()
        trace = json.loads(fixture.build().payload)["context"]["trace"]
        self.assertEqual((trace["length"], len(trace["frames"])), (n, n))
        self.assertEqual(trace["frames"][-1]["frame"], n - 1)


if __name__ == "__main__":
    unittest.main()
