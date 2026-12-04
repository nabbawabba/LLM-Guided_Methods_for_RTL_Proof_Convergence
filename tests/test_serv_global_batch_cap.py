"""Offline tests for the opt-in global batch cap (`init --parent P --h-batch-cap N --batch n`).

Fixtures are test_serv_global / test_serv_global_rounds (fake runner, request double plus the real request layer's
`feedback`, guard pin, SST export); nothing here is native evidence. Covered: a chain root -> stock child -> batch 3
-> batch 4 under the union of every certified helper; the P0 basis of a root that certified nothing; an unproductive
capped batch is not a basis (its sibling re-uses the same parent); refusals (no parent, bad cap or index, index not
after the parent's, cap mismatch, overlong chain, cycle, certificate origin outside the chain, a root that certified
a helper without a retry); the default path (no flags) writes exactly the stock records.
"""

import json
import unittest

from civ import serv_global as sg
from civ import serv_helper_request as shr
from civ import serv_hierarchy as h
from civ.generation import json_bytes
import test_serv_global as tg
import test_serv_global_rounds as tr

H3 = f"{tg.OPCODE}[1] == 1'b0"
H4 = f"{tg.OPCODE}[2] == 1'b0"
H5 = f"{tg.OPCODE}[3] == 1'b0"


def assumes(n):
    return [*h.ASSUMPTIONS, *[f"<embedded>::civ_gh_cert_{i}" for i in range(1, n + 1)]]


class Cap(tr.Rounds):
    def batch(self, parent, name, n, cap=4):
        self.out = self.tmp / name
        return sg.init(self.job, self.root, self.out, self.api, parent=parent, h_batch_cap=cap, batch=n)

    def through(self, k_assumed, candidates, proof="proven"):
        """SST, gate (first candidate blocked) and the first candidate's direct proof of the current run."""
        self.child_sst(assumes=assumes(k_assumed))
        turn = self.model_turn(candidates=candidates)
        binding = {"request": str(turn / "request.json"), "response": str(turn / "response.json"),
                   "artifacts": str(turn / "artifacts"), "declared": tg.DECLARED}
        prepared = sg.admitted_gate(self.out, self.job, sg.flow_record(self.out), self.api, binding)
        widths = [{"event": "cti_width", "path": s.path, "width": str(s.width)} for s in prepared["witness"].signals]
        covers = [tg.sh.result_event(f"<embedded>::{tg.blk.COVER_PREFIX}{sg.PREFIX}_{k}", sg.GATE_KIND, v)
                  for k, v in {"BASE": "covered", "H1": "unreachable", "H2": "covered"}.items()]
        self.runs.queue.append((tg.connected(tr.rosters(assumes(k_assumed)), *tg.init_events(), *widths, *covers), {}))
        sg.gate(self.out, binding["request"], binding["response"], binding["artifacts"], tg.DECLARED, self.api)
        return self.proof(status=proof)

    def retry_here(self, k_total, rd="proven", pc="time_limit"):
        self.runs.queue.append((tg.connected(tr.rosters(assumes(k_total)), tg.record(tg.RD, sg.P_KIND, rd),
                                             tg.record(tg.PC, sg.P_KIND, pc)), {}))
        return sg.retry(self.out, api=self.api)

    def chain_to_batch3(self):
        """root (h_a = H1) -> stock child (h_a = H2) with its retry -> capped batch 3 (h_a = H3) with its retry."""
        self.make_root()
        self.child()
        child = self.out
        self.through(1, (("h_a", tg.H2), ("h_b", tg.H1)))
        self.retry_here(2)
        self.batch(child, "batch3", 3)
        self.through(2, (("h_a", H3), ("h_b", tg.H1)))
        report = self.retry_here(3)
        return child, report


class Chain(Cap):
    def test_batches_three_and_four_assume_every_helper_certified_so_far(self):
        child, report3 = self.chain_to_batch3()
        b3 = self.out
        record = sg.flow_record(b3)
        self.assertEqual((record["h_batch_cap"], record["batch"]), (4, 3))
        self.assertEqual(record["parent"]["global_run_dir"], str(child))
        # SST and gate of batch 3 assume exactly the root and child helpers, in certificate order.
        sst = [l for l in (b3 / "sst" / "script.tcl").read_text().splitlines() if l.startswith("assume ")]
        self.assertEqual(sst, [f"assume -name civ_gh_cert_1 {{{tg.H1}}}", f"assume -name civ_gh_cert_2 {{{tg.H2}}}"])
        gate = [l for l in (b3 / "gate" / "script.tcl").read_text().splitlines() if l.startswith("assume ")]
        self.assertEqual(gate, sst)
        # The request bundle keeps the stock child form (refinement batch 2) with both earlier helpers.
        bundle = sg.bundle(b3, self.api)
        self.assertEqual(bundle["refinement"]["batch"], shr.REFINEMENT_BATCH)
        self.assertEqual([x["expression"] for x in bundle["refinement"]["assumed_helpers"]], [tg.H1, tg.H2])
        self.assertEqual(bundle["refinement"]["parent_global_run_dir"], str(child))
        self.assertEqual([r["expression"] for r in bundle["prior_attempts"]], [tg.H1, tg.H2])
        shr.check_refinement(bundle["refinement"], "global", bundle["bindings"])
        # Its retry is the union root + child + batch 3; the identity carries the true batch index.
        self.assertEqual([x["expression"] for x in report3["helpers"]], [tg.H1, tg.H2, H3])
        self.assertEqual(sg.revalidate_helper(self.job, self.root, b3, "h_a", self.api)["identity"]["refinement"]["batch"], 3)
        self.assertEqual(sg.revalidate_helper(self.job, self.root, child, "h_a", self.api)["identity"]["refinement"]["batch"], 2)
        # Batch 4 from batch 3: three earlier helpers.
        self.batch(b3, "batch4", 4)
        self.through(3, (("h_a", H4), ("h_b", tg.H1)))
        report4 = self.retry_here(4)
        self.assertEqual([x["expression"] for x in report4["helpers"]], [tg.H1, tg.H2, H3, H4])
        self.assertEqual([c["binding"]["global_run_dir"] for c in report4["certificates"]],
                         [str(self.root_out), str(child), str(b3), str(self.out)])
        sg.checked(self.out, self.api)                                                  # the whole chain re-derives
        # A fifth batch exceeds the cap of 4.
        b4 = self.out
        with self.assertRaisesRegex(sg.GlobalRefused, "2..4"):
            self.batch(b4, "batch5", 5)
        with self.assertRaisesRegex(sg.GlobalRefused, "must follow its parent.s batch 4"):
            self.batch(b4, "batch5b", 4, cap=4)
        with self.assertRaisesRegex(sg.GlobalRefused, "longer than 3 batches"):
            self.batch(b4, "batch5c", 3, cap=3)

    def test_an_unproductive_capped_batch_is_not_a_basis_its_sibling_reuses_the_parent(self):
        self.make_root()
        self.child()
        child = self.out
        self.through(1, (("h_a", tg.H2), ("h_b", tg.H1)))
        self.retry_here(2)
        self.batch(child, "batch3", 3)
        self.through(2, (("h_a", H3), ("h_b", tg.H1)), proof="cex")                     # refuted: nothing certified
        with self.assertRaisesRegex(sg.GlobalRefused, "the parent retry stands"):
            sg.retry(self.out, api=self.api)
        b3 = self.out
        with self.assertRaisesRegex(sg.GlobalRefused, "not a basis"):
            self.batch(b3, "batch4-from-3", 4)
        self.batch(child, "batch4", 4)                                                   # same assumptions as batch 3
        self.child_sst(assumes=assumes(2))
        self.assertEqual((self.out / "sst" / "script.tcl").read_bytes(), (b3 / "sst" / "script.tcl").read_bytes())
        with self.assertRaisesRegex(sg.GlobalRefused, "must follow"):
            self.batch(child, "batch2-again", 2)                                         # index 2 after batch 2
        self.assertFalse((self.tmp / "batch2-again").exists())


class P0Basis(Cap):
    def unproductive_root(self):
        self.out = self.root_out
        self.through_gate()
        self.proof(status="cex")                                                         # refuted: root certified nothing

    def test_a_root_that_certified_nothing_is_a_p0_basis(self):
        self.unproductive_root()
        root_tree = tg.tree(self.root_out)
        self.batch(self.root_out, "batch2", 2)
        record = sg.flow_record(self.out)
        self.assertEqual(record["parent"]["basis"], "p0")
        self.assertEqual(record["parent"]["certificates"], [])
        self.child_sst(assumes=list(h.ASSUMPTIONS))
        self.assertEqual((self.out / "sst" / "script.tcl").read_bytes(), sg.sst_script(self.job, "pc"))
        bundle = sg.bundle(self.out, self.api)
        self.assertNotIn("refinement", bundle)                                           # root request form
        self.assertEqual(bundle["prior_attempts"], [])
        p0 = sg.p0_state(self.root_out, self.job)
        self.assertEqual((bundle["bindings"]["p0_run_id"], bundle["bindings"]["p0_script_sha256"]),
                         (p0["run_id"], p0["script_sha256"]))
        turn = self.model_turn(candidates=(("h_a", tg.H2), ("h_b", tg.H1)))
        binding = {"request": str(turn / "request.json"), "response": str(turn / "response.json"),
                   "artifacts": str(turn / "artifacts"), "declared": tg.DECLARED}
        prepared = sg.admitted_gate(self.out, self.job, record, self.api, binding)
        widths = [{"event": "cti_width", "path": s.path, "width": str(s.width)} for s in prepared["witness"].signals]
        covers = [tg.sh.result_event(f"<embedded>::{tg.blk.COVER_PREFIX}{sg.PREFIX}_{k}", sg.GATE_KIND, v)
                  for k, v in {"BASE": "covered", "H1": "unreachable", "H2": "covered"}.items()]
        self.runs.queue.append((tg.connected(*tg.init_events(), *widths, *covers), {}))
        sg.gate(self.out, binding["request"], binding["response"], binding["artifacts"], tg.DECLARED, self.api)
        self.proof()
        report = self.retry_here(1)
        self.assertEqual([x["expression"] for x in report["helpers"]], [tg.H2])
        identity = sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)["identity"]
        self.assertEqual(identity["refinement"], {"batch": 2, "parent_global_run_dir": str(self.root_out),
                                                  "parent_retry_run_id": None, "assumed_helper_keys": []})
        b2 = self.out
        self.batch(b2, "batch3", 3)                                                       # a chain from the P0 basis
        self.child_sst(assumes=assumes(1))
        self.assertEqual(sg.bundle(self.out, self.api)["refinement"]["assumed_helpers"][0]["expression"], tg.H2)
        self.assertEqual(tg.tree(self.root_out), root_tree)                               # the root is never written

    def test_a_root_that_certified_a_helper_without_a_retry_is_refused(self):
        self.out = self.root_out
        self.through_gate()
        self.proof()                                                                      # proved, but no retry ran
        with self.assertRaisesRegex(sg.GlobalRefused, "its retry, not its P0"):
            self.batch(self.root_out, "batch2", 2)
        self.assertFalse((self.tmp / "batch2").exists())


class Refusals(Cap):
    def test_flags_need_a_parent_a_cap_and_an_index_in_range(self):
        self.make_root()
        for kw, message in (({"h_batch_cap": 4, "batch": 2}, "need --parent"),):
            with self.assertRaisesRegex(sg.GlobalRefused, message):
                sg.init(self.job, self.root, self.tmp / "x", self.api, **kw)
        for cap, n, message in ((7, 2, "h_batch_cap"), (1, 2, "h_batch_cap"), (True, 2, "h_batch_cap"),
                                (4, 1, "2..4"), (4, 5, "2..4"), (4, None, "2..4"), (None, 3, "h_batch_cap")):
            with self.subTest(cap=cap, n=n), self.assertRaisesRegex(sg.GlobalRefused, message):
                sg.init(self.job, self.root, self.tmp / "x", self.api, parent=self.root_out, h_batch_cap=cap, batch=n)
        self.assertFalse((self.tmp / "x").exists())

    def test_cap_mismatch_cycle_and_foreign_certificates_refuse_before_any_launch(self):
        child, _ = self.chain_to_batch3()
        b3 = self.out
        launches = len(self.runs.launches)
        with self.assertRaisesRegex(sg.GlobalRefused, "another batch cap"):
            self.batch(b3, "b4-cap5", 4, cap=5)
        # a cycle written into the stock child's binding is stopped by the raw, bounded walk
        flow = child / "flow.json"
        original = flow.read_bytes()
        rec = json.loads(original)
        flow.write_bytes(json_bytes(dict(rec, parent=dict(rec["parent"], global_run_dir=str(b3)))))
        with self.assertRaisesRegex(sg.GlobalRefused, "cycle"):
            self.batch(b3, "b4-cycle", 4)
        flow.write_bytes(original)
        # a certificate from a run outside the chain
        path = b3 / "retry" / "classification.json"
        saved_bytes = path.read_bytes()
        saved = json.loads(saved_bytes)
        cert = saved["certificates"][0]
        saved["certificates"][0] = dict(cert, binding=dict(cert["binding"], global_run_dir=str(self.tmp / "elsewhere")))
        path.write_text(json.dumps(saved))
        with self.assertRaisesRegex(sg.GlobalRefused, "outside this batch chain"):
            self.batch(b3, "b4-foreign", 4)
        path.write_bytes(saved_bytes)
        self.assertEqual(len(self.runs.launches), launches)
        for name in ("b4-cap5", "b4-cycle", "b4-foreign"):
            self.assertFalse((self.tmp / name).exists())


class DefaultUnchanged(Cap):
    def test_without_the_flags_a_child_and_its_records_are_the_stock_ones(self):
        self.make_root()
        self.child()
        record = sg.flow_record(self.out)
        self.assertNotIn("h_batch_cap", record)
        self.assertNotIn("batch", record)
        self.assertNotIn("basis", record["parent"])
        self.assertIsNone(sg.chain_of(record))
        self.assertEqual(sg.batch_of(record), 2)
        self.through(1, (("h_a", tg.H2), ("h_b", tg.H1)))
        self.retry_here(2)
        identity = sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)["identity"]
        parent = record["parent"]
        self.assertEqual(identity["refinement"], {"batch": 2, "parent_global_run_dir": parent["global_run_dir"],
                                                  "parent_retry_run_id": parent["retry_run_id"],
                                                  "assumed_helper_keys": [parent["certificates"][0]["helper_key"]]})
        with self.assertRaisesRegex(sg.GlobalRefused, "itself a child"):              # stock: no grandchild
            sg.init(self.job, self.root, self.tmp / "grandchild", self.api, parent=self.out)

    def test_the_cli_passes_no_cap_keywords_by_default(self):
        calls = []
        with tg.mock.patch.object(sg, "init", side_effect=lambda *a, **k: calls.append((a, k)) or {}), \
                tg.mock.patch("builtins.print"):
            sg.main(["init", "--job", "j", "--workspace-root", "w", "--out", "o"], api=self.api)
            sg.main(["init", "--job", "j", "--workspace-root", "w", "--out", "o", "--parent", "p",
                     "--h-batch-cap", "4", "--batch", "3"], api=self.api)
        self.assertEqual(calls[0][1], {})
        self.assertEqual(calls[1][1], {"h_batch_cap": 4, "batch": 3})


if __name__ == "__main__":
    unittest.main()
