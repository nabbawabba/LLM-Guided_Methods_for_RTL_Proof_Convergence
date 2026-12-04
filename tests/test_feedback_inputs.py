"""Offline tests for the opt-in feedback-inputs variant of the divergence report (Stage X amendment): the native
answer's parse (both boundary scopes), the phase and its revalidation, probe tables that never pin a feedback input,
the replay check, the request context and text, and the loop setting. Every status comes from a test oracle, never
from Jasper."""

import contextlib
import io
import json
from pathlib import Path
import re
import shutil
import unittest
from unittest import mock

from civ import serv_bc_loop as bc
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
from civ import serv_hierarchy_request as bridge
import test_divergence_relevance as tdr
import test_divergence_report as td
import test_serv_bc_loop as lt
import test_serv_hierarchy as sh

IF, RAM, D = h.BOUNDARIES["rf_ram_if"], h.BOUNDARIES["rf_ram"], h.DECODE
CPU = "wrapper.uut.cpu"


def if_rows():
    """Per-input answers shaped like the measured rf_ram_if probe (stage-x/rehearsal/feedback-inputs)."""
    p = IF.instance + "."
    rows = []
    for port in IF.inputs:
        if port.name == IF.clock:
            continue
        if port.name == "i_rst":
            rows.append({"port": port.name, "equiv": f"{p}i_rst wrapper.uut.i_rst wrapper.reset reset",
                         "fanin": "reset", "fanin_t": "clock wrapper.reset reset wrapper.uut.i_rst"})
        elif port.name == "i_rdata":
            rows.append({"port": port.name, "equiv": f"{p}i_rdata wrapper.uut.rdata wrapper.uut.rf_ram.o_rdata",
                         "fanin": "wrapper.uut.rf_ram.rdata wrapper.uut.rf_ram.regzero",
                         "fanin_t": "{wrapper.uut.rf_ram.memory[3]} clock reset wrapper.uut.rf_ram.i_raddr "
                                    f"{p}o_waddr {p}o_wdata {p}o_wen {p}o_raddr {p}o_ren {p}i_rreg0 {CPU}.o_rreg0 "
                                    f"{p}rcnt"})
        else:
            src = f"{CPU}.o_{port.name[2:]}"
            rows.append({"port": port.name, "equiv": f"{p}{port.name} {src}", "fanin": src, "fanin_t": src})
    return rows


def run_events(boundary, rows, inputs="check clock dbus_ack", stopats=None):
    stopats = " ".join(f"{CPU}.o_{p.name[2:]}" for p in IF.inputs if p.name.startswith("i_") and p.name not in (
        "i_clk", "i_rst", "i_rdata")) if stopats is None else stopats
    return ([{"event": "h_feedback_scope", "inputs": inputs, "stopats": stopats}]
            + [dict(r, event="h_feedback") for r in rows])


class Parse(unittest.TestCase):
    def parse(self, boundary, events):
        with mock.patch.object(native, "check_behind_cut_context"), \
                mock.patch.object(native.h, "check_provider_context"):
            return native.feedback_from_result(boundary, {"events": events})

    def test_rf_ram_if_feeds_back_the_ram_data_only(self):
        found = self.parse(IF, run_events(IF, if_rows()))
        self.assertEqual(found["feedback_inputs"], [{"input": "i_rdata", "driven_by": ["wrapper.uut.rf_ram"],
                                                     "cut_outputs_in_fanin": ["o_waddr", "o_wdata", "o_wen",
                                                                              "o_raddr", "o_ren"]}])
        self.assertEqual(found["driven_independent_inputs"], ["i_rst"])
        self.assertEqual(len(found["free_inputs"]), len(IF.inputs) - 3)

    def test_rf_ram_alone_has_none(self):
        rows = [{"port": p.name, "equiv": p.name, "fanin": p.name, "fanin_t": p.name}
                for p in RAM.inputs if p.name != RAM.clock]
        found = self.parse(RAM, run_events(RAM, rows, inputs=" ".join(p.name for p in RAM.inputs), stopats=""))
        self.assertEqual((found["feedback_inputs"], found["driven_independent_inputs"]), ([], []))

    def test_refusals(self):
        rows = if_rows()
        for name, events in (("order", run_events(IF, rows[::-1])),
                             ("missing", run_events(IF, rows[:-1])),
                             ("roster", run_events(IF, rows)[1:]),
                             ("self", run_events(IF, [dict(r, equiv="x") if r["port"] == "i_rdata" else r
                                                      for r in rows])),
                             ("empty", run_events(IF, rows, inputs="", stopats=""))):
            with self.subTest(case=name), self.assertRaises(native.Refused):
                self.parse(IF, events)

    def test_script_has_one_row_per_retained_input(self):
        with mock.patch.object(native, "behind_cut_preamble", return_value=["PRE"]), \
                mock.patch.object(native, "module_preamble", return_value=["PRE"]):
            behind = native.feedback_script("job", IF).decode()
            alone = native.feedback_script("job", RAM).decode()
        self.assertEqual(behind.count("event h_feedback port"), len(IF.inputs) - 1)
        self.assertIn(f"get_fanin -transitive {{{IF.instance}.i_rdata}}", behind)
        self.assertNotIn("civ_h_bits after", behind)
        self.assertIn("get_fanin -transitive {i_raddr}", alone)
        self.assertIn("civ_h_bits after", alone)
        self.assertNotIn("prove", behind + alone)


class Tables(unittest.TestCase):
    def test_feedback_inputs_are_never_pinned_and_default_is_unchanged(self):
        witness = td.if_witness()
        stock = native.divergence_tables(witness, IF, native.BEHIND_CUT)
        self.assertEqual(native.divergence_tables(witness, IF, native.BEHIND_CUT, unpinned_inputs=()), stock)
        on = native.divergence_tables(witness, IF, native.BEHIND_CUT, ["o_ready", "o_rdata0", "o_rdata1"],
                                      unpinned_inputs=("i_rdata",))
        pin = re.compile(rf"{re.escape(IF.instance)}\.i_rdata(\[[0-9]+\])? ==")
        self.assertTrue(any(pin.search(t) for t in stock["full"] + stock["inputs"]))
        self.assertFalse(any(pin.search(t) for t in on["full"] + on["inputs"]))
        lines = "\n".join(native.divergence_lines(on))
        self.assertIsNone(pin.search(lines))
        self.assertIn(f"{IF.instance}.i_rreg0 ==", on["inputs"][0])
        self.assertIn("reset", on["inputs"][0])                       # the reset anchor stays


class NativeFeedback(tdr.NativeRelevance):
    """The feedback phase, then a divergence call with i_wb_rdt unpinned, on the decode fixtures (module scope)."""

    def setUp(self):
        super().setUp()
        self.rows = [{"port": "i_wb_rdt", "equiv": "i_wb_rdt", "fanin": "u_mem.q", "fanin_t": "u_mem.q o_rd_op"},
                     {"port": "i_wb_en", "equiv": "i_wb_en", "fanin": "i_wb_en", "fanin_t": "i_wb_en"}]

    def fake_run(self, path, label, timeout, jobs, workspace_root, queue_timeout):
        if not label.endswith("-feedback"):     # relevance and divergence calls as in the relevance tests
            return super().fake_run(path, label, timeout, jobs, workspace_root, queue_timeout)
        self.labels.append(label)
        self.assertEqual(Path(path).read_bytes(), native.feedback_script(self.ws.job, D))
        events = sh.provider_context_events() + run_events(D, self.rows, inputs="clk i_wb_en", stopats="")
        return self.write_run(f"run-feedback-{len(self.labels)}", path, label, timeout, jobs, workspace_root, events)

    def diverge_run(self, path, label, timeout, jobs, workspace_root, queue_timeout):
        fb = sorted(Path(self.ws.job).glob("phases/feedback-*"))
        with mock.patch.object(native, "divergence_inputs", self.with_feedback(fb[0] if fb else None)):
            return super().diverge_run(path, label, timeout, jobs, workspace_root, queue_timeout)

    @staticmethod
    def with_feedback(phase, real=native.divergence_inputs):
        """The oracle's bundle, rendered as the call under test renders it (with the job's feedback phase)."""
        def inputs(job, ws, consumer, replay, relevance_phase=None, **kw):
            return real(job, ws, consumer, replay, relevance_phase,
                        **({"feedback_phase": phase} if phase is not None else {}))
        return inputs

    def test_feedback_then_unpinned_report_and_revalidation(self):
        stock = native.divergence_inputs(self.ws.job, self.ws.workspace, self.fx.consumer_dir, self.fx.replay_dir)
        directory, record = native.divergence(self.ws.job, self.ws.workspace, self.fx.consumer_dir,
                                              self.fx.replay_dir, feedback=True)
        self.assertTrue(record["usable"], record["problems"])
        self.assertEqual([x.rsplit("-", 1)[-1] for x in self.labels], ["feedback", "diverge"])
        fb = record["report"]["feedback_inputs"]
        self.assertTrue(fb["available"])
        self.assertEqual(fb["feedback_inputs"], [{"input": "i_wb_rdt", "driven_by": ["u_mem"],
                                                  "cut_outputs_in_fanin": ["o_rd_op"]}])
        script = (directory / "script.tcl").read_text()
        self.assertNotIn("i_wb_rdt ==", script.split("set civ_dv_full")[1])
        self.assertNotIn("i_wb_rdt[", script.split("set civ_dv_full")[1])
        self.assertIn("i_wb_en == 1'b1", script)
        self.assertIn("i_wb_rdt ==", stock["script"].decode().split("set civ_dv_full")[1])
        self.assertTrue(record["feedback_phase"].split("/")[-1].startswith("feedback-"))
        found = native.revalidate_divergence(self.ws.job, directory, self.ws.workspace)
        self.assertEqual((found["usable"], found["report"]), (True, record["report"]))
        # the replay check covers the new policy: a probe out of order makes it unusable
        shutil.rmtree(self.runs_dir)
        self.mutate = td.swap_last_probes
        directory, record = native.divergence(self.ws.job, self.ws.workspace, self.fx.consumer_dir,
                                              self.fx.replay_dir, feedback=True)
        self.assertFalse(record["usable"])
        self.assertEqual([x.rsplit("-", 1)[-1] for x in self.labels], ["feedback", "diverge", "diverge"])  # reused

    def test_stored_claim_and_phase_tamper_refused(self):
        directory, _ = native.divergence(self.ws.job, self.ws.workspace, self.fx.consumer_dir, self.fx.replay_dir,
                                         feedback=True)
        phase = sorted(Path(self.ws.job).glob("phases/feedback-*"))[0]
        sh.edit_json(phase / "record.json", lambda r: r["feedback"]["feedback_inputs"].clear())
        native.clear_revalidation_cache()
        with self.assertRaisesRegex(native.Refused, "differ"):
            native.revalidate_feedback(self.ws.job, phase, self.ws.workspace)

    def test_unusable_feedback_pins_every_input_as_before(self):
        self.rows = self.rows[:1]
        stock = native.divergence_inputs(self.ws.job, self.ws.workspace, self.fx.consumer_dir, self.fx.replay_dir)
        directory, record = native.divergence(self.ws.job, self.ws.workspace, self.fx.consumer_dir,
                                              self.fx.replay_dir, feedback=True)
        self.assertTrue(record["usable"], record["problems"])
        self.assertFalse(record["report"]["feedback_inputs"]["available"])
        self.assertEqual((directory / "script.tcl").read_bytes(), stock["script"])

    def test_default_call_makes_no_feedback_phase(self):
        directory, record = native.divergence(self.ws.job, self.ws.workspace, self.fx.consumer_dir,
                                              self.fx.replay_dir)
        self.assertNotIn("feedback_inputs", record["report"])
        self.assertNotIn("feedback_phase", record)
        self.assertEqual(list(Path(self.ws.job).glob("phases/feedback-*")), [])


class Request(td.Request):
    def fb_report(self, rows):
        return self.report(feedback_inputs={"available": True, "feedback_inputs": rows, "free_inputs": [],
                                            "driven_independent_inputs": [], "method": "m", "run_id": "r"})

    def test_context_and_text(self):
        rows = [{"input": "i_rdata", "driven_by": ["wrapper.uut.rf_ram"], "cut_outputs_in_fanin": ["o_raddr"]}]
        with tempfile_dir() as root:
            job = self.job(root)
            plain = bridge.divergence_context(job, self.seen(job), self.phase(job, self.report()), "all")
            on = bridge.divergence_context(job, self.seen(job), self.phase(job, self.fb_report(rows),
                                                                           name="diverge-0123456789ac"), "all")
            self.assertEqual(on["feedback_inputs"], rows)
            self.assertEqual(set(on) - set(plain), {"feedback_inputs"})
            self.assertEqual(bridge.divergence_text(on), bridge.divergence_text(plain) + bridge.FEEDBACK_TEXT)
            empty = bridge.divergence_context(job, self.seen(job), self.phase(job, self.fb_report([]),
                                                                              name="diverge-0123456789ad"), "all")
            self.assertNotIn("feedback_inputs", empty)
            self.assertEqual(bridge.divergence_text(empty), bridge.divergence_text(plain))
            with self.assertRaises(bridge.Refused):
                bridge.divergence_context(job, self.seen(job), self.phase(
                    job, self.fb_report([dict(rows[0], input="o_ready")]), name="diverge-0123456789ae"), "all")

    def test_text_is_neutral(self):
        text = bridge.FEEDBACK_TEXT
        for word in ("ready", "rdata", "rreq", "x0", "zero", "mask", "o_", "i_", "rf_ram", "serial", "$past",
                     "hist_v1", "register", "address", "law", "instruction", "value of"):
            self.assertNotIn(word, text.lower())


@contextlib.contextmanager
def tempfile_dir():
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        yield root


class FeedbackOps(td.DivergenceOps):
    def divergence(self, job, ws, consumer, replay, relevance=False, feedback=False):
        self.calls.append(("divergence", str(consumer), str(replay), relevance, feedback))
        report = self.reports.pop(0)
        if report is not None and feedback:
            report = dict(report, feedback_inputs={"available": True, "feedback_inputs": [{"input": "i_rdata"}]})
        return self._phase("diverge", {"phase": "diverge"}, report=report, consumer=str(consumer),
                           replay=str(replay)), {}


class LoopSetting(lt.LoopCase):
    def test_setting_cli_ops_and_summary(self):
        ops = FeedbackOps(self.root, [lt.both(lt.CEX)], [lt.SP] * 2, verdicts=[td.BLAME])
        loop = self.loop(ops, divergence={"admission": "all", "feedback": True})
        loop.step()
        self.assertEqual([c[-1] for c in ops.calls if c[0] == "divergence"], [True])
        self.assertEqual(loop.data["rounds"][0]["divergence_summary"]["feedback_inputs"], ["i_rdata"])
        for bad in ({"admission": "all", "feedback": False}, {"admission": "all", "feedback": 1}):
            with self.subTest(bad=bad), self.assertRaises(bc.LoopRefused):
                bc.check_divergence(bad)
        bc.check_divergence({"admission": "relevant_output_required", "relevance": True, "feedback": True})
        with contextlib.redirect_stdout(io.StringIO()), mock.patch("sys.stderr"):
            bc.main(["init", "--loop", str(self.root / "l1"), "--job", str(ops.job), "--divergence-report",
                     "--divergence-relevance", "--relevance-admission", "--divergence-feedback-inputs"], ops=ops)
            bc.main(["init", "--loop", str(self.root / "l2"), "--job", str(ops.job), "--divergence-report",
                     "--divergence-relevance", "--relevance-admission"], ops=ops)
            with self.assertRaises((SystemExit, bc.LoopRefused)):
                bc.main(["init", "--loop", str(self.root / "l3"), "--job", str(ops.job),
                         "--divergence-feedback-inputs"], ops=ops)
        read = lambda name: json.loads((self.root / name / bc.FILE).read_text())
        self.assertEqual(read("l1")["divergence"],
                         {"admission": "relevant_output_required", "relevance": True, "feedback": True})
        self.assertEqual(read("l2")["divergence"], {"admission": "relevant_output_required", "relevance": True})

    def test_report_must_match_the_setting(self):
        ops = FeedbackOps(self.root, [lt.both(lt.CEX)], [lt.SP] * 2, verdicts=[td.BLAME])
        ops.divergence = lambda job, ws, c, r, **k: td.DivergenceOps.divergence(ops, job, ws, c, r)
        loop = self.loop(ops, divergence={"admission": "all", "feedback": True})
        with self.assertRaisesRegex(bc.LoopRefused, "without the feedback-inputs setting"):
            loop.step()

    def test_native_ops_keyword(self):
        seen = []

        def divergence(job, ws, consumer, replay, relevance=False, feedback=False):
            seen.append((relevance, feedback))
            return "d", {}
        ops = bc.NativeOps.__new__(bc.NativeOps)
        ops.native = mock.Mock(divergence=divergence)
        ops.divergence("j", "w", "c", "r")
        ops.divergence("j", "w", "c", "r", relevance=True, feedback=True)
        self.assertEqual(seen, [(False, False), (True, True)])

        def old(job, ws, consumer, replay, relevance=False):
            return "d", {}
        ops.native = mock.Mock(divergence=old)
        with self.assertRaises(bc.RuntimeUnavailable):
            ops.divergence("j", "w", "c", "r", feedback=True)

if __name__ == "__main__":
    unittest.main()
