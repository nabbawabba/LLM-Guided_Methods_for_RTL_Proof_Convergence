"""Regression for formal-m1-srai (2026-11-29): M1 local-helper order across processes.

Two proved local helpers whose gate order is not ascending candidate-id order. The step that proves
them also runs the retry consumer in the same process (dict insertion order), then a fresh process
reloads the key-sorted loop.json. Frozen caa0b0d refuses that status ("Round 2 consumer was run under
another certified or local-helper set"); with serv_bc_loop-local-order.patch it re-derives the same
finish. TEST-ONLY fixtures (test_serv_m1_loop.M1Ops); nothing here is native evidence.

Copy into the patched tree's tests/ and run:  PYTHONPATH=src:tests python3 -B -m unittest test_serv_m1_local_order -v
"""

import json
import unittest

from civ import serv_bc_loop as bc
import test_serv_bc_loop as tl
from test_serv_m1_loop import M1Case, M1Ops

IDS = ["h_ibus_cyc_idle_counter", "h_cnt_lsb_onehot0"]    # the srai gate order (not sorted); fixture names


class LocalOrderAcrossProcesses(M1Case):
    def run_batch(self):
        ops = M1Ops(self.root, [tl.both(tl.PENDING), tl.both(tl.PENDING)], [],
                    hgate={"eligible": list(IDS), "baseline": "covered", "problems": []},
                    hproofs={i: "proved_local" for i in IDS})
        loop = self.m1loop(ops)
        done = self.answer_h(loop, loop.step(), *IDS)     # gate, both proofs and the retry consumer: one process
        return ops, done

    def test_unsorted_gate_order_survives_a_fresh_process(self):
        ops, done = self.run_batch()
        self.assertEqual(done["outcome"], "unresolved_h_batches_exhausted")
        proofs = self.index()["rounds"][0]["helper"]["proofs"]
        self.assertEqual(list(proofs), sorted(IDS))            # the persisted dict really is key-sorted
        launched = [proofs[i] for i in IDS]
        self.assertEqual([c for c in ops.calls if c[0] == "consumer"][1][2], launched)
        self.assertEqual(self.index()["rounds"][1]["local"], launched)
        status = bc.Loop(self.root / "loop", ops).status()     # what a new SSH status process does
        self.assertEqual((status["status"], status["outcome"]), ("finished", "unresolved_h_batches_exhausted"))
        self.assertEqual(ops.count("consumer"), 2)             # status launched nothing

    def test_sorted_gate_order_is_unchanged(self):
        ops = M1Ops(self.root, [tl.both(tl.PENDING), tl.both(tl.PENDING)], [],
                    hgate={"eligible": sorted(IDS), "baseline": "covered", "problems": []},
                    hproofs={i: "proved_local" for i in IDS})
        loop = self.m1loop(ops)
        self.answer_h(loop, loop.step(), *sorted(IDS))
        proofs = self.index()["rounds"][0]["helper"]["proofs"]
        self.assertEqual(self.index()["rounds"][1]["local"], [proofs[i] for i in sorted(IDS)])
        self.assertEqual(bc.Loop(self.root / "loop", ops).status()["status"], "finished")

    def test_index_tampering_still_refuses(self):
        ops, _ = self.run_batch()
        data = self.index()
        data["rounds"][0]["helper"]["gate_summary"]["eligible"] = [IDS[0]]
        (self.root / "loop" / bc.FILE).write_text(json.dumps(data, indent=2, sort_keys=True))
        with self.assertRaises(bc.LoopRefused):
            bc.Loop(self.root / "loop", ops).status()


if __name__ == "__main__":
    unittest.main()
