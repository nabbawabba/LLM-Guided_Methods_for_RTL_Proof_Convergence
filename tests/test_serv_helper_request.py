"""Offline tests for civ.serv_helper_request (scope global / consumer). No Jasper, no model.

Pure tests use synthetic VCD headers and candidate strings (admission fixtures only, never
sent anywhere). The evidence tests use retained local evidence when present
(CIV_FLOW_EVIDENCE, default <final project>/flow-blocking-2026-11-23): the probe-16 SST
export, plan and result, the frozen v22 server request (which carries the six real C) and a
local serv_hierarchy job of the same prepared case (aa5afc02...). They are skipped, with the
reason printed, where that evidence is absent.
"""

import json
import os
from pathlib import Path
import tempfile
import unittest

from civ import claude_provider, generation, model_evidence
from civ import serv_helper_request as req
from civ import serv_hierarchy as h
from civ.generation import Candidate, digest, json_bytes
from optional_paths import beside

REPO = Path(__file__).resolve().parents[1]
FLOW = Path(os.environ.get("CIV_FLOW_EVIDENCE") or beside(REPO, 3, "flow-blocking-2026-11-23"))
VCD = FLOW / "evidence" / "serv-pc-sst16-signals.vcd"
RESULT = FLOW / "logs" / "serv-pc-sst-native16.json"
PLAN = FLOW / "logs" / "serv-pc-sst-plan16.json"
FIXTURE22 = FLOW / "evidence" / "serv-local-helper-22-request" / "request.json"
LOCAL_JOB = FLOW / "evidence" / "serv-final-analysis" / "artifacts" / "flow-blocking" / "native-02" / "serv-add"
EVIDENCE = all(p.exists() for p in (VCD, RESULT, PLAN, FIXTURE22, LOCAL_JOB / "job.json"))
D = h.DECODE

SYNTHETIC_VCD = "\n".join([
    "$scope module testbench $end", "$scope module wrapper $end", "$scope module uut $end",
    "$scope module cpu $end", "$scope module decode $end",
    "$var wire 1 ! o_e_op $end", "$var wire 30 \" i_wb_rdt [31:2] $end", "$var wire 5 # opcode [4:0] $end",
    "$upscope $end",
    "$var wire 1 $ twice $end", "$var wire 1 % twice $end", "$var reg 2 & mem[0] [1:0] $end",
    "$var wire 1 ' :X_0 $end", "$var wire 4 ( pc [3:0] $end",
    "$upscope $end", "$upscope $end", "$upscope $end",
    "$scope module checker_inst $end", "$var wire 1 ) spec_valid $end", "$upscope $end",
    "$var wire 1 * clock $end", "$upscope $end", "$enddefinitions $end", ""])


def cand(expression, *signals, cid="h_a"):
    return Candidate(cid, expression, "admission fixture", tuple(signals))


class Scopes(unittest.TestCase):
    def test_scope_is_explicit(self):
        for bad in (None, "", "Global", "local", "connected"):
            with self.assertRaises(req.Refused):
                req.vocabulary(SYNTHETIC_VCD, D, bad)

    def test_global_keeps_private_body_consumer_excludes_it(self):
        g, c = (req.vocabulary(SYNTHETIC_VCD, D, s) for s in req.SCOPES)
        allowed_g = {r["path"]: r for r in g["allowed"]}
        allowed_c = {r["path"]: r for r in c["allowed"]}
        private = "wrapper.uut.cpu.decode.opcode"
        self.assertIn(private, allowed_g)
        self.assertNotIn(private, allowed_c)
        self.assertIn({"path": private, "reason": "private_cut_body"}, c["excluded"])
        self.assertEqual(allowed_g[private]["role"], "connected_dut_signal")
        self.assertEqual(allowed_c["wrapper.uut.cpu.decode.o_e_op"]["role"], "cut_output_free_in_consumer")
        self.assertEqual(allowed_c["wrapper.uut.cpu.decode.i_wb_rdt"]["role"], "cut_input_retained")
        self.assertNotEqual(g["allowlist_sha256"], c["allowlist_sha256"])
        for vocab in (g, c):
            reasons = {(r["path"], r["reason"]) for r in vocab["excluded"]}
            self.assertIn(("wrapper.uut.cpu.twice", "declared_more_than_once"), reasons)
            self.assertIn(("wrapper.uut.cpu.mem", "array_unsupported"), reasons)
            self.assertIn(("wrapper.uut.cpu.:X_0", "tool_monitor"), reasons)
            self.assertIn(("checker_inst.spec_valid", "checker_or_spec_description_only"), reasons)
            self.assertIn(("clock", "harness_outside_dut_description_only"), reasons)
        self.assertFalse([r for r in g["excluded"] if r["reason"] == "cut_port_not_in_export"])

    def test_admission_follows_the_scope(self):
        g, c = (req.vocabulary(SYNTHETIC_VCD, D, s) for s in req.SCOPES)
        private = "wrapper.uut.cpu.decode.opcode"
        text = f"{private} != 5'h0"
        self.assertEqual(req.admit_candidate(cand(text, private), g, D)[0], "admitted_for_gate")
        self.assertEqual(req.admit_candidate(cand(text, private), c, D),
                         ("inadmissible_scope", {"names": {private: "private_cut_body"}}))
        unexported = "wrapper.uut.cpu.decode.funct3"
        self.assertEqual(req.admit_candidate(cand(f"{unexported} == 3'b0", unexported), g, D)[1]["names"],
                         {unexported: "unknown_needs_native_readback"})
        self.assertEqual(req.admit_candidate(cand(f"{unexported} == 3'b0", unexported), c, D)[1]["names"],
                         {unexported: "private_cut_body"})
        for vocab in (g, c):
            self.assertEqual(req.admit_candidate(cand("checker_inst.spec_valid", "checker_inst.spec_valid"),
                                                 vocab, D)[1]["names"],
                             {"checker_inst.spec_valid": "checker_or_spec_description_only"})
            self.assertEqual(req.admit_candidate(cand("wrapper.uut.cpu.pc[4] == 1'b0", "wrapper.uut.cpu.pc"),
                                                 vocab, D)[1]["reason"], "select_outside_declared_range")
            self.assertEqual(req.admit_candidate(cand("wrapper.uut.cpu.pc[3] == 1'b0", "wrapper.uut.cpu.pc[2]"),
                                                 vocab, D)[0], "signals_mismatch")

    def test_reader_skips_literals_and_refuses_unknown_forms(self):
        self.assertEqual(req.references("a[3] && b[7:4] != 4'b10_x1 || 32'sd5 < c.d"),
                         [("a", (3,)), ("b", (7, 4)), ("c.d", None)])
        for bad in ("a[b]", "a[3+:2]", "a[0].b", "4 'hA == a", "a'h1", "1.5 == a", "$x", "8'd1f == a"):
            with self.assertRaises(req.Unsupported):
                req.references(bad)

    def test_feedback_verdicts_distinct(self):
        self.assertEqual(len(req.VERDICTS), 8)
        with self.assertRaises(req.Refused):
            req.feedback("h_a", "x", "not_blocked", stage="gate", reason="r")
        with self.assertRaises(req.Refused):
            req.feedback("h_a", "x", "local_refuted", stage="proof", reason="r", evidence={"run_id": "x"})


@unittest.skipUnless(EVIDENCE, f"retained local evidence absent under {FLOW}")
class Bundles(unittest.TestCase):
    """The frozen v22 server request's real inputs, rebuilt through the production layer."""

    @classmethod
    def setUpClass(cls):
        cls.plan = json.loads(PLAN.read_bytes())
        cls.ident = cls.plan["identity"]
        cls.call = json.loads(RESULT.read_bytes())["call"]
        cls.old = json.loads(FIXTURE22.read_bytes())["context"]
        cls.job_dir = LOCAL_JOB.resolve()
        cls.tmp = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def contracts(self):
        """The six real C as load_certified records (shape key only when set), from the frozen request."""
        return [{k: v for k, v in c.items() if not (k == "shape" and v is None)}
                for c in self.old["certified_contracts"]]

    def bundle(self, scope="consumer"):
        ident, old = json.loads(json.dumps(self.ident)), json.loads(json.dumps(self.old["target"]))
        old = {"target": old}
        cti = {"run_id": self.call["run_id"], "label": self.call["label"], "script_sha256": ident["script_sha256"],
               "trace_id": "1", "length": 2, "prefix_frames": 1, "export_file": str(VCD),
               "export_sha256": digest(VCD.read_bytes()), "export_bytes": VCD.stat().st_size,
               "selected_names": list(ident["second_export_signals"])}
        target = {"choice": "pc", "verdicts": old["target"]["consumer_verdicts"],
                  "predecessor_native": ident["predecessor_native"]}
        common = {"job": str(self.job_dir), "prepared_case_sha256": ident["prepared_case_sha256"],
                  "sst_run_id": cti["run_id"], "sst_script_sha256": cti["script_sha256"]}
        if scope == "consumer":
            bindings = dict(common, **{k: ident[k] for k in ("consumer_phase", "consumer_record_sha256",
                                                              "consumer_run_id", "consumer_script_sha256",
                                                              "contracts_sha256", "provider_records_sha256")},
                            sst_context_prefix_sha256=ident["context_prefix_sha256"])
            return {"scope": scope, "job_dir": str(self.job_dir), "target": target, "cti": cti,
                    "bindings": bindings, "contracts": self.contracts()}
        # TEST-ONLY P0 placeholders: the request layer carries them; the runtime revalidates them.
        bindings = dict(common, p0_run_id="test-p0-run", p0_script_sha256="0" * 64,
                        connected_context_sha256="1" * 64)
        return {"scope": scope, "job_dir": str(self.job_dir), "target": target, "cti": cti, "bindings": bindings}

    def test_six_real_c_reconstruct_their_recorded_digest(self):
        self.assertEqual(digest(json_bytes(self.contracts())), self.ident["contracts_sha256"])

    def test_consumer_rebuild_is_deterministic_fits_and_is_read(self):
        first, second = req.rebuild(self.bundle()), req.rebuild(self.bundle())
        self.assertEqual(first.payload, second.payload)
        self.assertLess(len(first.payload), model_evidence.MAX_RECORD_BYTES)
        path = Path(self.tmp.name) / "request.json"
        path.write_bytes(first.payload)
        problems = []
        value, sha256, size = model_evidence.read_record(path, problems)
        self.assertEqual((problems, sha256, size), ([], digest(first.payload), len(first.payload)))
        request, context = req.read_request(path)
        self.assertEqual((context["slice"]["scope"], context["vocabulary"]["scope"]), ("consumer", "consumer"))
        prompt = claude_provider.render_prompt(request)
        self.assertTrue(prompt.startswith(claude_provider.COMMON_PROMPT + claude_provider.HELPER_PROMPT
                                          + req.INSTRUCTIONS["consumer"].encode()))

    def test_consumer_context_keeps_the_frozen_evidence(self):
        new, old = req.context_for(self.bundle()), self.old
        self.assertEqual(new["certified_contracts"], old["certified_contracts"])
        self.assertEqual(new["source_sha256"], old["source_sha256"])
        self.assertEqual(new["pinned_not_inlined_sha256"], old["pinned_not_inlined_sha256"])
        self.assertEqual(set(new["sources"]) | set(new["omitted_support_headers"]), set(old["sources"]))
        for name, text in new["sources"].items():
            self.assertEqual(text, old["sources"][name])
        for name, meta in new["omitted_support_headers"].items():
            self.assertEqual((meta["sha256"], meta["bytes"]),
                             (digest(old["sources"][name].encode()), len(old["sources"][name].encode())))
        self.assertEqual([{k: v for k, v in r.items() if k != "scope_path"} for r in new["vocabulary"]["allowed"]],
                         [{k: v for k, v in r.items() if k != "scope"} for r in old["vocabulary"]["allowed"]])
        self.assertEqual([r["scope_path"] for r in new["vocabulary"]["allowed"]],
                         [r["scope"] for r in old["vocabulary"]["allowed"]])
        self.assertEqual(new["trace"]["frames"], old["trace"]["frames"])
        self.assertEqual((new["target"]["property"], new["target"]["violation"]),
                         (old["target"]["property"], old["target"]["violation"]))
        self.assertEqual(new["target"]["verdicts"]["pc"]["verdict"], "pending")
        self.assertEqual(new["target"]["verdicts"]["rd"]["verdict"], "abstract_cex_unresolved")

    def test_global_scope_is_its_own_request(self):
        context = req.context_for(self.bundle("global"))
        self.assertNotIn("certified_contracts", context)
        self.assertNotIn("consumer", context)
        self.assertIn("design", context)
        self.assertEqual(context["vocabulary"]["scope"], "global")
        self.assertNotIn("certified_contracts", context["environment"])
        self.assertNotEqual(req.build(context).payload, req.rebuild(self.bundle()).payload)
        self.assertEqual(json.loads(req.build(context).payload)["instructions"], req.INSTRUCTIONS["global"])

    def test_bundle_inconsistencies_refuse(self):
        def changed(edit, scope="consumer"):
            bundle = self.bundle(scope)
            edit(bundle)
            return bundle
        cases = {
            "scope": lambda b: b.update(scope="local"),
            "unknown key": lambda b: b.update(extra=1),
            "job": lambda b: b["bindings"].update(job="/elsewhere"),
            "prepared case": lambda b: b["bindings"].update(prepared_case_sha256="0" * 64),
            "sst run": lambda b: b["bindings"].update(sst_run_id="other"),
            "missing binding": lambda b: b["bindings"].pop("consumer_run_id"),
            "contracts digest": lambda b: b["contracts"].pop(),
            "export bytes": lambda b: b["cti"].update(export_sha256="0" * 64),
            "prefix": lambda b: b["cti"].update(prefix_frames=0),
            "choice": lambda b: b["target"].update(choice="q_h_a"),
            "predecessor": lambda b: b["target"]["predecessor_native"].update(property="other"),
            "prior": lambda b: b.update(prior_attempts=[{"verdict": "success"}]),
        }
        for name, edit in cases.items():
            with self.subTest(name=name):
                with self.assertRaises((req.Refused, h.Refused, ValueError)):
                    req.context_for(changed(edit))
        with self.assertRaises(req.Refused):
            req.context_for(changed(lambda b: b.update(contracts=[{"name": "c"}]), "global"))

    def test_admission_and_identity_material(self):
        path = Path(self.tmp.name) / "global-request.json"
        path.write_bytes(req.rebuild(self.bundle("global")).payload)
        port = f"{D.instance}.o_e_op"
        response = Path(self.tmp.name) / "response.json"
        response.write_text(json.dumps({"candidates": [
            {"id": "h_a", "expression": f"{port} == 1'b0", "rationale": "admission fixture", "signals": [port]},
            {"id": "h_b", "expression": "checker_inst.spec_valid", "rationale": "admission fixture",
             "signals": ["checker_inst.spec_valid"]}]}))
        admission = req.admit(path, response)
        self.assertEqual((admission["scope"], admission["admitted_for_gate"]), ("global", ["h_a"]))
        material = req.candidate(admission, "h_a")
        self.assertEqual(material, {"candidate_id": "h_a", "expression": f"{port} == 1'b0",
                                    "expression_sha256": digest(f"{port} == 1'b0".encode()),
                                    "signals": [port], "referenced": [port]})
        with self.assertRaises(req.Refused):
            req.candidate(admission, "h_b")
        record = json.loads(path.read_bytes())
        record["context"]["slice"]["scope"] = "consumer"
        tampered = Path(self.tmp.name) / "tampered.json"
        tampered.write_bytes(json_bytes(record))
        with self.assertRaises(req.Refused):
            req.read_request(tampered)


if __name__ == "__main__":
    unittest.main()
