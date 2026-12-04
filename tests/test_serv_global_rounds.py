"""Offline tests for the optional second global batch (decision 81): one child of one completed root run.

Fixtures are test_serv_global's (fake runner, request double, guard pin, SST export); nothing here is
native evidence. The request double ignores the `refinement` object; the real request layer's
handling (global-rounds81) is integrated separately.
"""

import json
import unittest

from civ import blocking as blk
from civ import serv_cti as cti, serv_global as sg
from civ import serv_helper_request as shr
from civ import serv_hierarchy as h
from civ.generation import json_bytes
import test_serv_global as tg

ROOT_ASSUMES = [*h.ASSUMPTIONS, "<embedded>::civ_gh_cert_1"]
SST_RAW = "return_value determined_or_skipped num_sst_traces 1"


class FeedbackApi(tg.RequestApiDouble):
    """test_serv_global's request double plus the REAL request layer's `feedback` (verdicts and wording)."""

    feedback = staticmethod(shr.feedback)


def rosters(assumes, asserts=tuple(h.TARGETS.values())):
    return {"event": "cti_rosters", "asserts": " ".join(asserts), "assumes": " ".join(assumes)}


class Rounds(tg.Base):
    def setUp(self):
        super().setUp()
        self.root_out = self.out
        self.api = FeedbackApi()

    def make_root(self, rd="proven", pc="time_limit"):
        """A completed root: gate, one directly proved H (h_a = H1), the both-P retry with its certificate."""
        self.out = self.root_out
        self.through_gate()
        self.proof()
        events = [rosters(ROOT_ASSUMES), tg.record(tg.RD, sg.P_KIND, rd), tg.record(tg.PC, sg.P_KIND, pc)]
        events += [{"event": "h_trace", "property": p, "trace_id": "1", "waveform": "civ-trace-0.vcd"}
                   for p, s in ((tg.RD, rd), (tg.PC, pc)) if s == "cex"]
        self.runs.queue.append((tg.connected(*events), {}))
        return sg.retry(self.out, api=self.api)

    def child(self, name="child"):
        self.out = self.tmp / name
        return sg.init(self.job, self.root, self.out, self.api, parent=self.root_out)

    def child_sst(self, assumes=ROOT_ASSUMES):
        events = [rosters(assumes), tg.record(tg.PC, "sst", "undetermined", raw_reason=SST_RAW, sst="1", trace_id="1"),
                  {"event": "trace", "trace_id": "1", "tag": "SST", "waveform": "cti.vcd"},
                  {"event": "sst_trace_info", "trace_id": "1", "length": "2"}, *tg.SIGNALS]
        self.runs.queue.append((tg.connected(*events), {"cti-signals.vcd": tg.VCD, "cti.vcd": tg.VCD}))
        return sg.sst(self.out, self.api)

    def child_gate(self, assumes=ROOT_ASSUMES):
        turn = self.model_turn(candidates=(("h_a", tg.H2), ("h_b", tg.H1)))
        binding = {"request": str(turn / "request.json"), "response": str(turn / "response.json"),
                   "artifacts": str(turn / "artifacts"), "declared": tg.DECLARED}
        prepared = sg.admitted_gate(self.out, self.job, sg.flow_record(self.out), self.api, binding)
        widths = [{"event": "cti_width", "path": s.path, "width": str(s.width)} for s in prepared["witness"].signals]
        covers = [tg.sh.result_event(f"<embedded>::{blk.COVER_PREFIX}{sg.PREFIX}_{k}", sg.GATE_KIND, v)
                  for k, v in {"BASE": "covered", "H1": "unreachable", "H2": "covered"}.items()]
        self.runs.queue.append((tg.connected(rosters(assumes), *tg.init_events(), *widths, *covers), {}))
        return sg.gate(self.out, binding["request"], binding["response"], binding["artifacts"], tg.DECLARED, self.api)

    def child_retry(self, certificates=(), rd="proven", pc="time_limit"):
        assumes = [*ROOT_ASSUMES, "<embedded>::civ_gh_cert_2"]
        self.runs.queue.append((tg.connected(rosters(assumes), tg.record(tg.RD, sg.P_KIND, rd),
                                             tg.record(tg.PC, sg.P_KIND, pc)), {}))
        return sg.retry(self.out, list(certificates), self.api)

    def through_child(self):
        self.make_root()
        upstream = tg.tree(self.root_out)
        self.child()
        self.child_sst()
        self.child_gate()
        self.proof()                                     # child h_a, proved alone under the original init/5E
        return upstream


class ChildBatch(Rounds):
    def test_a_child_assumes_exactly_the_root_helpers_and_proves_new_ones_independently(self):
        upstream = self.through_child()
        record = sg.flow_record(self.out)
        root_retry = (self.root_out / "retry" / "script.tcl").read_text().splitlines()
        assumes = [l for l in root_retry if l.startswith("assume ")]
        self.assertEqual(assumes, [f"assume -name civ_gh_cert_1 {{{tg.H1}}}"])
        # SST: connected context, exactly the root retry's assume lines, the roster, then the SST query.
        sst = (self.out / "sst" / "script.tcl").read_text().splitlines()
        context = sg.connected_context(self.job)
        self.assertEqual(sst[:len(context) + 2], context + assumes + [cti.ROSTER])
        self.assertEqual([l for l in sst if l.startswith(("assume ", "assert ", "stopat "))], assumes)
        # Gate: the empty-init effective context with the same assumes and its own covered baseline.
        gate = (self.out / "gate" / "script.tcl").read_text().splitlines()
        effective = sg.effective_context(self.job)
        self.assertEqual(gate[:len(effective) + 2], effective + assumes + [cti.ROSTER])
        self.assertTrue(sg.gate_state(self.out, self.job, record, self.api)["rows"]["h_a"]["eligible"])
        # New H proof: no prior H, no P, no peer: original init and 5E only.
        proof = (self.out / "h-proof-h_a" / "script.tcl").read_text()
        self.assertNotIn("assume ", proof)
        self.assertIn(f"assert -name civ_gh_1 {{{tg.H2}}}", proof)
        # Bundle: the refinement object, the parent retry as predecessor.
        bundle = sg.bundle(self.out, self.api)
        parent = record["parent"]
        self.assertEqual(bundle["refinement"], {
            "batch": 2, "parent_global_run_dir": str(self.root_out), "parent_retry_run_id": parent["retry_run_id"],
            "parent_retry_script_sha256": parent["retry_script_sha256"],
            "assumed_helpers": [{"candidate_id": "h_a", "expression": tg.H1, "helper_key": parent["certificates"][0]["helper_key"],
                                 "global_run_dir": str(self.root_out)}]})
        self.assertEqual((bundle["bindings"]["p0_run_id"], bundle["bindings"]["p0_script_sha256"]),
                         (parent["retry_run_id"], parent["retry_script_sha256"]))
        self.assertEqual(parent["retry_run_id"], json.loads((self.root_out / "retry" / "call.json").read_text())["run_id"])
        # Prior attempts: the re-derived parent H, certified, yet its retry left PC strictly pending.
        (row,) = bundle["prior_attempts"]
        self.assertEqual((row["id"], row["expression"], row["verdict"], row["stage"]),
                         ("h_a", tg.H1, "proved_retry_open", "parent_retry"))
        self.assertEqual(row["meaning"], shr.VERDICTS["proved_retry_open"])             # the request layer's table
        self.assertEqual(row["evidence"], {
            "run_id": parent["retry_run_id"], "retry_script_sha256": parent["retry_script_sha256"],
            "helper_key": parent["certificates"][0]["helper_key"], "certificate_kind": "direct_global",
            "global_run_dir": str(self.root_out), "pending_targets": ["pc"]})
        self.assertIn("['pc'] strictly pending", row["reason"])
        self.assertNotIn("local", row["verdict"] + row["meaning"] + row["reason"])     # global wording only
        # Child identity names its batch; its key differs from the root's own H.
        child = sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)
        self.assertEqual(child["identity"]["refinement"]["assumed_helper_keys"], [parent["certificates"][0]["helper_key"]])
        self.assertNotIn("refinement", sg.revalidate_helper(self.job, self.root, self.root_out, "h_a", self.api)["identity"])
        self.assertFalse((self.out / "p0").exists())
        self.assertEqual(tg.tree(self.root_out), upstream)                               # the root is never written

    def test_the_child_retry_assumes_the_union_of_root_and_new_certificates(self):
        self.through_child()
        report = self.child_retry()
        root_key = sg.flow_record(self.out)["parent"]["certificates"][0]["helper_key"]
        self.assertEqual([(x["assume"], x["expression"]) for x in report["helpers"]],
                         [("civ_gh_cert_1", tg.H1), ("civ_gh_cert_2", tg.H2)])
        self.assertEqual([c["binding"]["global_run_dir"] for c in report["certificates"]],
                         [str(self.root_out), str(self.out)])
        self.assertEqual(report["certificates"][0]["helper_key"], root_key)
        self.assertEqual({t: r["outcome"] for t, r in report["targets"].items()},
                         {"rd": "proved_under_certified_h", "pc": "pending"})

    def test_duplicates_and_an_unproductive_child_stop_with_the_parent_retry_intact(self):
        self.through_child()
        root_cert = sg.flow_record(self.out)["parent"]["certificates"][0]
        own = sg.certificate("direct_global", self.out, "h_a",
                             sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)["helper_key"])
        launches = len(self.runs.launches)
        with self.assertRaisesRegex(sg.GlobalRefused, "appears twice"):
            sg.retry(self.out, [own, own], self.api)
        # R1: an explicit certificate from any other run (the root's, or a third run's) is refused.
        for foreign in (root_cert, sg.certificate("direct_global", self.tmp / "elsewhere", "h_a", "1" * 64)):
            with self.subTest(origin=foreign["binding"]["global_run_dir"]):
                with self.assertRaisesRegex(sg.GlobalRefused, "only this batch's own certificates"):
                    sg.retry(self.out, [foreign], self.api)
        self.assertEqual(len(self.runs.launches), launches)
        self.assertFalse((self.out / "retry").exists())
        self.out = self.tmp / "g-unproductive"
        self.root_out = self.tmp / "g-unproductive-root"
        self.make_root()
        self.child("child-unproductive")
        self.child_sst()
        self.child_gate()
        self.proof(status="cex")                                                         # refuted: no certificate
        upstream = tg.tree(self.root_out)
        with self.assertRaisesRegex(sg.GlobalRefused, "the parent retry stands"):
            sg.retry(self.out, api=self.api)
        self.assertEqual(tg.tree(self.root_out), upstream)


class ChildRefusals(Rounds):
    def test_no_p0_no_grandchild_and_no_child_without_a_strict_pending_certified_parent(self):
        self.make_root()
        self.child()
        with self.assertRaisesRegex(sg.GlobalRefused, "runs no P0"):
            sg.p0(self.out, self.api)
        with self.assertRaisesRegex(sg.GlobalRefused, "itself a child"):
            sg.init(self.job, self.root, self.tmp / "grandchild", self.api, parent=self.out)
        self.assertFalse((self.tmp / "grandchild").exists())
        for name, (rd, pc, message) in {"violation": ("cex", "time_limit", "violation"),
                                        "proved": ("proven", "proven", "strictly pending")}.items():
            with self.subTest(name=name):
                self.root_out = self.tmp / f"root-{name}"
                self.make_root(rd=rd, pc=pc)
                with self.assertRaisesRegex(sg.GlobalRefused, message):
                    self.child(f"child-{name}")
                self.assertFalse((self.tmp / f"child-{name}").exists())

    def test_a_self_or_two_node_parent_cycle_refuses_bounded_before_any_launch(self):
        self.make_root()
        self.child()
        launches = len(self.runs.launches)
        child_flow, root_flow = self.out / "flow.json", self.root_out / "flow.json"
        original = child_flow.read_bytes()
        record = json.loads(original)
        child_flow.write_bytes(json_bytes(dict(record, parent=dict(record["parent"], global_run_dir=str(self.out)))))
        with self.assertRaisesRegex(sg.GlobalRefused, "grandchild or a cycle"):        # self-cycle: no recursion
            self.child_sst()
        self.runs.queue.clear()
        child_flow.write_bytes(original)
        root_flow.write_bytes(json_bytes(dict(sg.flow_record(self.root_out), parent={"global_run_dir": str(self.out)})))
        for out in (self.out, self.root_out):                                           # two-node cycle, either end
            with self.subTest(out=out.name), self.assertRaisesRegex(sg.GlobalRefused, "grandchild or a cycle"):
                sg.sst(out, self.api)
        self.assertEqual(len(self.runs.launches), launches)
        self.assertFalse((self.out / "sst").exists())

    def test_a_parent_certificate_from_a_child_run_or_too_many_refuse_bounded_before_any_launch(self):
        self.make_root()
        self.child()
        path = self.root_out / "retry" / "classification.json"
        original = path.read_bytes()
        saved = json.loads(original)
        cert = saved["certificates"][0]
        # The root retry's certificate now names the child run, whose checked() leads back to this root.
        back = dict(cert, binding=dict(cert["binding"], global_run_dir=str(self.out)))
        path.write_text(json.dumps(dict(saved, certificates=[back])))
        launches = len(self.runs.launches)
        with self.assertRaisesRegex(sg.GlobalRefused, "comes from a child batch"):      # not a RecursionError
            self.child_sst()
        self.runs.queue.clear()
        with self.assertRaisesRegex(sg.GlobalRefused, "comes from a child batch"):
            sg.init(self.job, self.root, self.tmp / "child-back", self.api, parent=self.root_out)
        self.assertFalse((self.tmp / "child-back").exists())
        extra = [dict(cert, helper_key=k, binding=dict(cert["binding"], helper_key=k)) for k in ("1" * 64, "2" * 64)]
        path.write_text(json.dumps(dict(saved, certificates=[cert, *extra])))
        with self.assertRaisesRegex(sg.GlobalRefused, f"1..{sg.MAX_HELPERS} parent helpers"):
            sg.init(self.job, self.root, self.tmp / "child-three", self.api, parent=self.root_out)
        self.assertFalse((self.tmp / "child-three").exists())
        self.assertEqual(len(self.runs.launches), launches)
        self.assertFalse((self.out / "sst").exists())
        path.write_bytes(original)

    def test_a_child_bundle_needs_the_request_layer_feedback_call(self):
        self.make_root()
        self.child()
        self.child_sst()
        self.api = tg.RequestApiDouble()                                                # no feedback(): refused
        with self.assertRaisesRegex(sg.GlobalRefused, "lacks feedback"):
            sg.bundle(self.out, self.api)
        self.assertFalse((self.out / "request-bundle.json").exists())

    def test_a_child_directory_must_be_separate_and_the_job_and_workspace_the_parent_s(self):
        self.make_root()
        with self.assertRaisesRegex(sg.GlobalRefused, "separate directory"):
            sg.init(self.job, self.root, self.root_out / "inner", self.api, parent=self.root_out)
        with self.assertRaisesRegex(sg.GlobalRefused, "job and workspace"):
            sg.init(self.job, self.tmp, self.tmp / "other-ws", self.api, parent=self.root_out)

    def test_parent_retry_certificate_and_source_drift_refuse_the_child(self):
        def script():
            path = self.root_out / "retry" / "script.tcl"
            path.write_bytes(path.read_bytes() + b"\n")

        def certificate():
            path = self.root_out / "retry" / "classification.json"
            saved = json.loads(path.read_text())
            cert = saved["certificates"][0]
            saved["certificates"] = [dict(cert, helper_key="0" * 64, binding=dict(cert["binding"], helper_key="0" * 64))]
            path.write_text(json.dumps(saved))

        def roster():
            stage = self.root_out / "retry"
            run_dir = tg.Path(json.loads((stage / "call.json").read_text())["run_dir"])
            result = json.loads((run_dir / "result.json").read_text())
            result["events"] = [dict(e, assumes=" ".join(h.ASSUMPTIONS)) if e.get("event") == "cti_rosters" else e
                                for e in result["events"]]
            (run_dir / "result.json").write_text(json.dumps(result))
            tg.sh.Workspace.write_events(run_dir, result["events"])

        def source():
            record = sg.flow_record(self.root_out)
            (self.root_out / "flow.json").write_bytes(json_bytes(dict(record, code=dict(record["code"], x="0"))))

        for name, tamper in (("script", script), ("certificate", certificate), ("roster", roster), ("source", source)):
            with self.subTest(name=name):
                self.root_out = self.tmp / f"root-{name}"
                self.make_root()
                self.child(f"child-{name}")                                            # bound while consistent
                tamper()
                launches = len(self.runs.launches)
                with self.assertRaises(ValueError):
                    self.child_sst()                                                    # re-derived before launch
                self.runs.queue.clear()
                self.assertEqual(len(self.runs.launches), launches)
                self.assertFalse((self.out / "sst").exists())
                with self.assertRaises(ValueError):
                    self.child(f"child-{name}-fresh")

    def test_a_child_sst_or_gate_without_the_exact_assumed_roster_is_an_error(self):
        self.make_root()
        self.child()
        self.assertEqual(self.child_sst(assumes=list(h.ASSUMPTIONS))["verdict"], "error")


class DefaultUnchanged(Rounds):
    def test_a_root_run_renders_and_records_exactly_the_one_batch_bytes(self):
        self.make_root()
        record = sg.flow_record(self.root_out)
        self.assertNotIn("parent", record)
        self.assertEqual(sg.sst_script(self.job, "pc"), sg.sst_script(self.job, "pc", ()))
        self.assertEqual(sg.gate_context(self.job), sg.effective_context(self.job))
        self.assertNotIn("assume ", sg.sst_script(self.job, "pc").decode())
        root_bundle = sg.bundle(self.root_out, self.api)
        self.assertNotIn("refinement", root_bundle)
        self.assertEqual(root_bundle["prior_attempts"], [])                              # root bytes unchanged
        self.assertEqual(sg.bundle(self.root_out, tg.RequestApiDouble()), root_bundle)   # no feedback() needed
        self.assertNotIn("refinement", sg.revalidate_helper(self.job, self.root, self.root_out, "h_a", self.api)["identity"])
        self.assertEqual((self.root_out / "sst" / "script.tcl").read_bytes(), sg.sst_script(self.job, "pc"))


if __name__ == "__main__":
    unittest.main()
