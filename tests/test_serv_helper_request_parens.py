"""Regression: helper admission refuses unbalanced parentheses per candidate (a peer candidate is unaffected).

A real SST4 draw had one helper with two surplus ')' characters. It was admitted for the gate, and the shared
gate script then failed to elaborate (Jasper ENL063), which also lost the well-formed peer. No Jasper, no model.
"""

import unittest

from civ import serv_helper_request as req
from civ import serv_hierarchy as h
from civ.generation import Candidate

D = h.DECODE
VCD = "\n".join([
    "$scope module testbench $end", "$scope module wrapper $end", "$scope module uut $end",
    "$scope module cpu $end", "$scope module decode $end", "$var wire 5 # opcode [4:0] $end", "$upscope $end",
    "$var wire 4 ( pc [3:0] $end", "$upscope $end", "$upscope $end", "$upscope $end",
    "$var wire 1 * clock $end", "$upscope $end", "$enddefinitions $end", ""])
OP, PC = "wrapper.uut.cpu.decode.opcode", "wrapper.uut.cpu.pc"


def cand(cid, expression, *signals):
    return Candidate(cid, expression, "regression fixture", tuple(signals))


class UnbalancedParentheses(unittest.TestCase):
    def test_reader_refuses_only_unbalanced_nesting(self):
        for text in ("(a && b))", "a && (b", ")a(", "((a)"):
            with self.assertRaises(req.Unsupported):
                req.references(text)
        self.assertEqual(req.references("!((a) && (b[1] || c.d))"), [("a", None), ("b", (1,)), ("c.d", None)])

    def test_bad_candidate_is_refused_and_its_peer_is_admitted(self):
        vocab = req.vocabulary(VCD, D, "global")
        good = cand("h_good", f"({OP} != 5'd0) || ({PC} == 4'd0)", OP, PC)
        bad = cand("h_bad", f"(({OP} != 5'd0)) || ({PC} == 4'd0)))", OP, PC)
        self.assertEqual(req.admit_candidate(good, vocab, D), ("admitted_for_gate", {"referenced": sorted([OP, PC])}))
        verdict, details = req.admit_candidate(bad, vocab, D)
        self.assertEqual(verdict, "inadmissible_grammar")
        self.assertTrue(details["reason"].startswith("unsupported_form: unbalanced parentheses"))


if __name__ == "__main__":
    unittest.main()
