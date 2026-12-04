"""Offline tests for the opt-in SST depth (`serv_global init --sst-depth k`). No Jasper, no model.

Pure tests cover the SST query, the SST verdict, the witness and the request layer's form checks. The
serv_global tests reuse test_serv_global's runner-shaped doubles with a TEST-ONLY four-frame export. The
retained-request tests rebuild the stored m2-bge-98 global request (test_helper_objective.FIXTURE); the
deeper-trace case extends its export with TEST-ONLY extra clock cycles that only exercise the plumbing
(they are not a native SST trace) and is skipped where the fixture is absent.
"""

import contextlib
import copy
import io
import json
from pathlib import Path
import re
import tempfile
import unittest

from civ import blocking as blk
from civ import helper_flow, serv_cti as cti, serv_global as sg
from civ import serv_helper_request as req
from civ.generation import digest, json_bytes
import test_helper_objective as tho
import test_serv_global as tg

EXTRA = "#20\n1!\n#25\n0!\n#30\n1!\n#35\n0!\n#40\n"
VCD4 = tg.VCD[:-len("#20\n")] + EXTRA               # TEST-ONLY: the fixture export with two more frames


def sst_events(length, trace="1"):
    events = [tg.record(tg.PC, "sst", "undetermined", raw_reason="return_value determined_or_skipped num_sst_traces 1",
                        sst="1", trace_id=trace)]
    return events + [{"event": "trace", "trace_id": trace, "tag": "SST", "waveform": "cti.vcd"},
                     {"event": "sst_trace_info", "trace_id": trace, "length": str(length)}, *tg.SIGNALS]


class Query(unittest.TestCase):
    def test_the_default_query_is_the_shared_one_and_a_depth_changes_only_its_argument(self):
        self.assertIs(cti.sst_query(), helper_flow.SST_QUERY)
        self.assertEqual(cti.sst_lines("p", ["clock"]), cti.sst_lines("p", ["clock"], depth=2))
        deeper = cti.sst_query(4)
        self.assertIn("prove -property $target -force -sst 4 -time_limit", deeper)
        self.assertEqual(deeper.replace("-sst 4 ", "-sst 2 "), helper_flow.SST_QUERY)
        self.assertEqual(cti.SST_DEPTHS, (2, 3, 4, 5, 6))
        self.assertEqual((req.DEFAULT_SST_DEPTH, req.SST_DEPTHS), (cti.SST_DEPTH, cti.SST_DEPTHS))
        self.assertEqual([cti.prefix_frames_of(k) for k in cti.SST_DEPTHS], [1, 2, 3, 4, 5])
        for bad in (1, 7, "3", True, 3.0, None):
            with self.subTest(bad=bad), self.assertRaises(cti.Refused):
                cti.sst_query(bad)

    def test_the_verdict_declares_k_minus_one_prefix_frames_and_needs_k_frames(self):
        verdict, _, trace = cti.sst_verdict(sst_events(2), tg.PC)
        self.assertEqual((verdict, trace["declared_prefix_frames"]), ("cti", 1))
        verdict, _, trace = cti.sst_verdict(sst_events(4), tg.PC, 4)
        self.assertEqual((verdict, trace["length"], trace["declared_prefix_frames"]), ("cti", 4, 3))
        verdict, reason, trace = cti.sst_verdict(sst_events(3), tg.PC, 4)
        self.assertEqual((verdict, trace), ("error", None))
        self.assertIn("shorter than the declared depth 4", reason)

    def test_the_gate_constrains_helpers_and_the_hypothesis_on_the_declared_prefix_only(self):
        columns = {"check": ["0", "0", "0", "1"]}
        decl = cti.export_declarations("$scope module testbench $end\n$var wire 1 ! check $end\n$upscope $end\n"
                                       "$enddefinitions $end\n", ["check"])
        witness = cti.cti_witness("pc", columns, {}, {}, decl, prefix_frames=3)
        self.assertEqual(witness.prefix_frames, 3)
        frames = blk.sequence(witness, [blk.Candidate("H1", "helper", tg.H1)]).split(" ##1 ")
        self.assertEqual(len(frames), 4)
        for index, frame in enumerate(frames):
            self.assertEqual(f"({tg.H1})" in frame, index < 3)
            self.assertEqual(f"({witness.hypothesis})" in frame, index < 3)
            self.assertEqual(f"({witness.endpoint})" in frame.replace(f"({witness.hypothesis})", ""), index == 3)
        self.assertEqual(cti.cti_witness("pc", columns, {}, {}, decl).prefix_frames, 1)


class RequestForm(unittest.TestCase):
    def test_instructions_append_the_depth_sentence_before_the_objective(self):
        block = {"slice": {"scope": "global"}, "sst_depth": req.sst_depth_block(4)}
        text = req.sst_depth_instructions(4)
        self.assertEqual(req.instructions_for(block), req.INSTRUCTIONS["global"] + text)
        both = dict(block, helper_objective=req.OBJECTIVE_CONTEXT["strengthen"])
        self.assertEqual(req.instructions_for(both), req.INSTRUCTIONS["global"] + text + req.STRENGTHEN_INSTRUCTIONS)
        child = dict(block, refinement={})
        self.assertEqual(req.instructions_for(child), req.REFINEMENT_INSTRUCTIONS + text)
        for phrase in ("SST depth 4 (context.sst_depth)", "3 prefix frames, frames 0 to 2",
                       "assumes each candidate on every one of these prefix frames",
                       "cannot hold on all of them together"):
            self.assertIn(phrase, text)
        for bad in (2, 7, "4", None):
            with self.subTest(bad=bad), self.assertRaises(req.Refused):
                req.instructions_for({"slice": {"scope": "global"}, "sst_depth": {"depth": bad}})


@unittest.skipUnless(tho.EVIDENCE, f"retained global request absent under {tho.FIXTURE}")
class RetainedRequest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = json.loads((tho.FIXTURE / "bundle.json").read_bytes())
        cls.stored = (tho.FIXTURE / "request.json").read_bytes()
        cls.tmp = tempfile.TemporaryDirectory()
        text = Path(cls.bundle["cti"]["export_file"]).read_text()
        clocks = re.findall(r"^\$var wire 1 (\S+) (?:clock|:jasper_formal_clock) \$end$", text, re.M)
        last = max(int(t) for t in re.findall(r"^#(\d+)$", text, re.M))
        if not clocks or not text.endswith(f"#{last}\n"):
            raise unittest.SkipTest("the retained export does not end on a bare final timestamp")
        extra = "".join(f"#{last + 10 * i}\n" + "".join(f"1{c}\n" for c in clocks)
                        + f"#{last + 10 * i + 5}\n" + "".join(f"0{c}\n" for c in clocks) for i in range(2))
        cls.export = Path(cls.tmp.name) / "cti-signals-4.vcd"   # TEST-ONLY extension, not a native trace
        cls.export.write_text(text[:-len(f"#{last}\n")] + extra + f"#{last + 20}\n")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def deeper(self, depth=4, **extra):
        bundle = copy.deepcopy(self.bundle)
        data = self.export.read_bytes()
        bundle["cti"].update(length=4, prefix_frames=3, export_file=str(self.export), export_sha256=digest(data),
                             export_bytes=len(data))
        return dict(bundle, sst_depth=depth, **extra)

    def write(self, name, data):
        path = Path(self.tmp.name) / name
        path.write_bytes(data)
        return path

    def test_the_default_rebuild_stays_byte_identical(self):
        self.assertEqual(req.rebuild(copy.deepcopy(self.bundle)).payload, self.stored)

    def test_a_pinned_depth_relaxes_the_prefix_check_and_is_recorded(self):
        request = req.rebuild(self.deeper())
        record = json.loads(request.payload)
        old = json.loads(self.stored)
        self.assertEqual(record["instructions"], old["instructions"] + req.sst_depth_instructions(4))
        self.assertEqual(record["max_candidates"], old["max_candidates"])
        context = record["context"]
        self.assertEqual(context["sst_depth"], req.sst_depth_block(4))
        self.assertEqual((context["bindings"]["sst_depth"], context["bindings"]["sst_trace_length"]), (4, 4))
        self.assertEqual(context["trace"]["frame_roles"], ["prefix", "prefix", "prefix", "endpoint"])
        self.assertEqual(context["trace"]["declared_prefix_frames"], 3)
        self.assertIn("3 prefix frames (assumed on each of them)", context["rules"]["gate"])
        self.assertEqual((context["helper_grammar"], context["response_rules"]),
                         (old["context"]["helper_grammar"], old["context"]["response_rules"]))
        _, read = req.read_request(self.write("deeper.json", request.payload))
        self.assertEqual(read["sst_depth"]["depth"], 4)
        both = json.loads(req.rebuild(self.deeper(helper_objective="strengthen")).payload)
        self.assertEqual(both["instructions"], old["instructions"] + req.sst_depth_instructions(4)
                         + req.STRENGTHEN_INSTRUCTIONS)

    def test_the_prefix_is_relaxed_only_for_a_pinned_non_default_depth(self):
        cases = {
            "unpinned three-frame prefix": lambda b: b.pop("sst_depth"),
            "explicit default depth": lambda b: b.update(sst_depth=2),
            "depth out of range": lambda b: b.update(sst_depth=7),
            "text depth": lambda b: b.update(sst_depth="4"),
            "prefix not depth minus one": lambda b: b["cti"].update(prefix_frames=2),
            "trace shorter than depth": lambda b: (b.update(sst_depth=5), b["cti"].update(prefix_frames=4)),
        }
        for name, edit in cases.items():
            with self.subTest(case=name):
                bundle = self.deeper()
                edit(bundle)
                with self.assertRaises(req.Refused):
                    req.rebuild(bundle)
        with self.assertRaises(req.Refused):
            req.rebuild(dict(copy.deepcopy(self.bundle), sst_depth=3))           # the stored 2-frame trace

    def test_tampered_depth_metadata_is_refused(self):
        record = json.loads(req.rebuild(self.deeper()).payload)
        edits = {
            "block": lambda r: r["context"]["sst_depth"].update(prefix_frames=1),
            "binding": lambda r: r["context"]["bindings"].pop("sst_depth"),
            "declared prefix": lambda r: r["context"]["trace"].update(declared_prefix_frames=1),
            "dropped block": lambda r: r["context"].pop("sst_depth"),
        }
        for name, edit in edits.items():
            with self.subTest(edit=name):
                tampered = copy.deepcopy(record)
                edit(tampered)
                if name == "dropped block":
                    tampered["instructions"] = json.loads(self.stored)["instructions"]
                context = tampered["context"]
                context["context_sha256"] = digest(json_bytes({k: v for k, v in context.items()
                                                               if k != "context_sha256"}))
                with self.assertRaises(req.Refused):
                    req.read_request(self.write(f"tampered-{name}.json", json_bytes(tampered)))


class GlobalFlow(tg.Base):
    def deep_sst(self, length=4):
        self.runs.queue.append((tg.connected(*sst_events(length)), {"cti-signals.vcd": VCD4, "cti.vcd": VCD4}))
        return sg.sst(self.out, self.api)

    def deep_start(self, depth=4):
        sg.init(self.job, self.root, self.out, self.api, sst_depth=depth)
        self.runs.queue.append((tg.connected(tg.record(tg.RD, sg.P_KIND, "proven"),
                                             tg.record(tg.PC, sg.P_KIND, "time_limit")), {}))
        return sg.p0(self.out, self.api)

    def test_the_default_run_records_no_depth_and_runs_sst2(self):
        self.start()
        self.sst()
        self.assertNotIn("sst_depth", sg.flow_record(self.out))
        bundle = sg.bundle(self.out, self.api)
        self.assertNotIn("sst_depth", bundle)
        self.assertEqual(bundle["cti"]["prefix_frames"], 1)
        self.assertIn("-sst 2 ", (self.out / "sst" / "script.tcl").read_text())
        self.assertEqual(sg.sst_script(self.job, "pc"), sg.sst_script(self.job, "pc", (), 2))

    def test_a_pinned_depth_runs_sst_k_declares_k_minus_one_prefix_frames_and_gates_on_them(self):
        self.deep_start()
        self.assertEqual(sg.flow_record(self.out)["sst_depth"], 4)
        report = self.deep_sst()
        self.assertEqual((report["verdict"], report["trace"]["declared_prefix_frames"]), ("cti", 3))
        script = (self.out / "sst" / "script.tcl").read_text()
        self.assertIn("prove -property $target -force -sst 4 -time_limit", script)
        self.assertNotIn("-sst 2 ", script)
        bundle = sg.bundle(self.out, self.api)
        self.assertEqual((bundle["sst_depth"], bundle["cti"]["length"], bundle["cti"]["prefix_frames"]), (4, 4, 3))
        job = {"dir": self.job, "record": tg.native.job_record(self.job)}
        self.assertEqual(req.check_bundle(json.loads(json.dumps(bundle)), job), ("global", [], []))
        gate = self.gate()
        self.assertEqual(gate["rows"]["h_a"]["gate_verdict"], "blocked")
        lines = (self.out / "gate" / "script.tcl").read_text().splitlines()
        h1 = next(l for l in lines if l.startswith(f"cover -name {blk.COVER_PREFIX}GH_H1 "))
        frames = h1.split("{", 1)[1].rsplit("}", 1)[0].split(" ##1 ")
        self.assertEqual([f"({tg.H1})" in f for f in frames], [True, True, True, False])

    def test_a_trace_shorter_than_the_depth_gives_no_cti(self):
        self.deep_start()
        self.assertEqual(self.deep_sst(length=3)["verdict"], "error")
        with self.assertRaisesRegex(sg.GlobalRefused, "No usable CTI"):
            sg.bundle(self.out, self.api)

    def test_unsupported_depths_are_refused_before_any_write_and_the_cli_flag(self):
        for bad in (1, 7, "3"):
            with self.subTest(bad=bad), self.assertRaises(sg.GlobalRefused):
                sg.init(self.job, self.root, self.out, self.api, sst_depth=bad)
            self.assertFalse(self.out.exists())
        with contextlib.redirect_stdout(io.StringIO()):
            code = sg.main(["init", "--job", str(self.job), "--workspace-root", str(self.root),
                            "--out", str(self.out), "--sst-depth", "3"], api=self.api)
        self.assertEqual((code, sg.flow_record(self.out)["sst_depth"]), (0, 3))
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            sg.main(["init", "--job", str(self.job), "--workspace-root", str(self.root),
                     "--out", str(self.tmp / "other"), "--sst-depth", "9"], api=self.api)


if __name__ == "__main__":
    unittest.main()
