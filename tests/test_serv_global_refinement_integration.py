"""Cross-layer offline test: runtime serv_global root -> child bundle -> the ACTUAL serv_helper_request.

Real: the retained prepared job (read only), its RVFI guard pin (guards.macro_pin, NOT mocked here),
the retained probe-16 full-design SST export (as both root and child export bytes), the runtime
`serv_global` stages and the request layer's rebuild / read_request / admit / feedback.
SYNTHETIC, TEST-ONLY: every native event record (test_serv_global.Runs replaces runner.run; P0, SST,
gate covers, proofs and retries are fixture records, not tool output), run ids and the helper strings
(built from the export's own vocabulary, never candidates). All generated files live in a temporary
directory; the retained job and export are checked unchanged. Nothing here is native evidence.

Fixture paths: CIV_FLOW_EVIDENCE (as test_serv_helper_request); the reference check uses
CIV_HELPER_REFERENCE_SRC (as test_serv_helper_refinement).
"""

import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from civ import runner, serv_global as sg
from civ import serv_helper_request as req
from civ.generation import digest, json_bytes
import test_serv_global as tg
import test_serv_global_rounds as tr
import test_serv_helper_refinement as trf
import test_serv_helper_request as th

JOB = th.LOCAL_JOB
FIXTURES = th.EVIDENCE and (JOB / "prepared" / "case.json").is_file()


def snapshot(*roots):
    """(size, mtime) of every retained fixture file: they must never be written."""
    return {str(p): (p.stat().st_size, p.stat().st_mtime_ns)
            for root in roots for p in ([root] if root.is_file() else sorted(root.rglob("*"))) if p.is_file()}


@unittest.skipUnless(FIXTURES, f"retained prepared job or probe-16 export absent under {th.FLOW}")
class RootToChild(tg.Base):
    """test_serv_global.Base's stage helpers on the real job and the real request layer (no guard mock)."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.tmp = Path(scratch.name).resolve()
        self.job, self.root = JOB.resolve(), self.tmp / "ws"
        self.root.mkdir()
        self.api, self.runs = req, tg.Runs()
        patch = mock.patch.object(runner, "run", self.runs)        # synthetic native records only
        patch.start()
        self.addCleanup(patch.stop)
        self.retained = snapshot(self.job, th.VCD)
        self.vcd = th.VCD.read_text()
        rows = [r["path"] for r in req.vocabulary(self.vcd, th.D, "global")["allowed"]
                if r["width"] == 1 and "gen_" not in r["path"]]
        s1, s2 = rows[0], rows[1]                                  # TEST-ONLY strings over real names
        self.root_h, self.child_h = (f"{s1} == 1'b0", f"{s1} != 1'b0"), (f"{s2} == 1'b0", f"{s2} != 1'b0")
        self.signals = (s1,), (s2,)
        self.root_out = self.out = self.tmp / "root"

    def tearDown(self):
        self.assertEqual(snapshot(self.job, th.VCD), self.retained)   # no write into retained evidence

    def files(self):
        return {"cti-signals.vcd": self.vcd, "cti.vcd": self.vcd}

    def make_root(self):
        """Root: P0 (rd proven, pc pending), SST, real request, gate, h_a proved, retry with pc still pending."""
        self.out = self.root_out
        self.start()
        self.sst(files=self.files())
        self.gate(turn=self.model_turn(candidates=(("h_a", self.root_h[0]), ("h_b", self.root_h[1])),
                                       signals=self.signals[0]))
        self.proof()
        self.runs.queue.append((tg.connected(tr.rosters(tr.ROOT_ASSUMES), tg.record(tg.RD, sg.P_KIND, "proven"),
                                             tg.record(tg.PC, sg.P_KIND, "time_limit")), {}))
        sg.retry(self.out, api=self.api)

    def make_child(self):
        self.make_root()
        self.out = self.tmp / "child"
        sg.init(self.job, self.root, self.out, self.api, parent=self.root_out)
        events = [tr.rosters(tr.ROOT_ASSUMES),
                  tg.record(tg.PC, "sst", "undetermined", raw_reason=tr.SST_RAW, sst="1", trace_id="1"),
                  {"event": "trace", "trace_id": "1", "tag": "SST", "waveform": "cti.vcd"},
                  {"event": "sst_trace_info", "trace_id": "1", "length": "2"}, *tg.SIGNALS]
        self.runs.queue.append((tg.connected(*events), self.files()))
        sg.sst(self.out, self.api)

    def read(self, request, name):
        path = self.tmp / name
        path.write_bytes(request.payload)
        return path, req.read_request(path)[1]

    def test_the_actual_request_layer_carries_the_runtime_child_exactly(self):
        self.make_child()
        bundle = sg.bundle(self.out, self.api)
        request = req.rebuild(bundle)
        path, context = self.read(request, "child-request.json")
        # Exact parent binding, from the root's own retained stages (not hand-copied).
        retry = self.root_out / "retry"
        run_id = json.loads((retry / "call.json").read_text())["run_id"]
        report = json.loads((retry / "classification.json").read_text())
        key = sg.revalidate_helper(self.job, self.root, self.root_out, "h_a", self.api)["helper_key"]
        self.assertEqual(report["certificates"][0]["helper_key"], key)
        expected = {"batch": 2, "parent_global_run_dir": str(self.root_out), "parent_retry_run_id": run_id,
                    "parent_retry_script_sha256": digest((retry / "script.tcl").read_bytes()),
                    "assumed_helpers": [{"candidate_id": "h_a", "expression": self.root_h[0], "helper_key": key,
                                         "global_run_dir": str(self.root_out)}]}
        self.assertEqual(context["refinement"]["metadata"], expected)
        self.assertEqual(sg.refinement_of(sg.flow_record(self.out)), expected)
        binding = sg.parent_basis(self.root_out, self.api)["binding"]
        self.assertEqual((binding["retry_run_id"], binding["retry_script_sha256"]),
                         (run_id, expected["parent_retry_script_sha256"]))
        # Predecessor and identity.
        self.assertEqual((context["bindings"]["p0_run_id"], context["bindings"]["p0_script_sha256"]),
                         (run_id, expected["parent_retry_script_sha256"]))
        self.assertEqual(context["bindings"]["refinement_sha256"], digest(json_bytes(expected)))
        self.assertEqual(context["target"]["predecessor_native"], report["targets"]["pc"]["native_events"][0])
        self.assertEqual({t: v["verdict"] for t, v in context["target"]["verdicts"].items()},
                         {"rd": "proved_under_certified_h", "pc": "pending"})
        self.assertEqual(context["environment"]["refinement_assumed_helper_keys"], [key])
        # Parent feedback: the runtime's records pass the real layer's verdict/meaning checks.
        (row,) = context["prior_attempts"]
        self.assertEqual((row["id"], row["expression"], row["verdict"], row["meaning"]),
                         ("h_a", self.root_h[0], "proved_retry_open", req.VERDICTS["proved_retry_open"]))
        self.assertEqual((row["evidence"]["run_id"], row["evidence"]["helper_key"]), (run_id, key))
        self.assertEqual(context["feedback_verdicts"], req.CHILD_VERDICTS)
        # Child wording; deterministic against the stored bundle; a real admission of this request.
        self.assertEqual(json.loads(request.payload)["instructions"], req.REFINEMENT_INSTRUCTIONS)
        self.assertIn("certified helpers in context.refinement", context["trace"]["meaning"])
        stored = json.loads((self.out / "request-bundle.json").read_bytes())
        self.assertEqual(req.rebuild(stored).payload, request.payload)
        response = self.tmp / "child-response.json"
        response.write_text(json.dumps({"candidates": [
            {"id": "h_c", "expression": self.child_h[0], "rationale": "TEST-ONLY", "signals": list(self.signals[1])},
            {"id": "h_d", "expression": "checker_inst.spec_valid", "rationale": "TEST-ONLY",
             "signals": ["checker_inst.spec_valid"]}]}))
        admission = req.admit(path, response)
        self.assertEqual((admission["scope"], admission["admitted_for_gate"]), ("global", ["h_c"]))
        # The root's own request is the unchanged one-batch request.
        _, root = self.read(req.rebuild(sg.bundle(self.root_out, self.api)), "root-request.json")
        self.assertNotIn("refinement", root)
        self.assertEqual((root["prior_attempts"], root["feedback_verdicts"]), ([], req.VERDICTS))
        self.assertNotIn("refinement_sha256", root["bindings"])

    def test_the_child_gate_uses_the_real_child_request_and_its_new_h_proof_assumes_no_prior_h(self):
        self.make_child()
        upstream = tg.tree(self.root_out)
        turn = self.model_turn(candidates=(("h_a", self.child_h[0]), ("h_b", self.child_h[1])),
                               signals=self.signals[1])                          # real child request bytes
        binding = {"request": str(turn / "request.json"), "response": str(turn / "response.json"),
                   "artifacts": str(turn / "artifacts"), "declared": tg.DECLARED}
        prepared = sg.admitted_gate(self.out, self.job, sg.flow_record(self.out), self.api, binding)
        self.assertEqual(prepared["context"]["refinement"]["metadata"]["assumed_helpers"][0]["expression"],
                         self.root_h[0])
        widths = [{"event": "cti_width", "path": s.path, "width": str(s.width)} for s in prepared["witness"].signals]
        covers = [tg.sh.result_event(f"<embedded>::{tg.blk.COVER_PREFIX}{sg.PREFIX}_{k}", sg.GATE_KIND, v)
                  for k, v in {"BASE": "covered", "H1": "unreachable", "H2": "covered"}.items()]
        self.runs.queue.append((tg.connected(tr.rosters(tr.ROOT_ASSUMES), *tg.init_events(), *widths, *covers), {}))
        sg.gate(self.out, binding["request"], binding["response"], binding["artifacts"], tg.DECLARED, self.api)
        assumed = f"assume -name civ_gh_cert_1 {{{self.root_h[0]}}}"
        gate = (self.out / "gate" / "script.tcl").read_text().splitlines()
        self.assertEqual([l for l in gate if l.startswith("assume ")], [assumed])  # gate assumes the parent H
        self.assertEqual(self.proof()["verdict"], "proved_global")
        proof = (self.out / "h-proof-h_a" / "script.tcl").read_text().splitlines()
        self.assertFalse([l for l in proof if l.startswith(("assume ", "stopat "))])  # original init and 5E only
        self.assertEqual([l for l in proof if l.startswith("assert ")], [f"assert -name civ_gh_1 {{{self.child_h[0]}}}"])
        child = sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)
        self.assertEqual(child["identity"]["refinement"]["assumed_helper_keys"],
                         [json.loads((self.root_out / "retry" / "classification.json").read_text())
                          ["certificates"][0]["helper_key"]])
        self.assertEqual(tg.tree(self.root_out), upstream)                         # the root is never written

    @unittest.skipUnless((trf.REFERENCE / "civ" / "serv_helper_request.py").is_file(),
                         f"CIV_HELPER_REFERENCE_SRC tree absent ({trf.REFERENCE})")
    def test_the_root_request_bytes_equal_the_earlier_accepted_layer(self):
        self.make_root()
        bundle = sg.bundle(self.root_out, self.api)
        self.assertEqual(req.rebuild(json.loads(json.dumps(bundle))).payload,
                         trf.reference().rebuild(json.loads(json.dumps(bundle))).payload)


if __name__ == "__main__":
    unittest.main()
