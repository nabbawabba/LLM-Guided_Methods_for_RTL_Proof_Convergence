"""Helper candidate ids: SERV admission applies the native id rule per candidate (no Jasper, no model).

The response parser and model schema admit any `h_[A-Za-z0-9_]+`; the native local proof, the Q=H
goal and global refinement require `serv_hierarchy.HELPER_ID` (h_ plus 1..40). Admission now refuses
only an out-of-rule candidate, keeps its id and expression verbatim, and lets its siblings proceed.

`RealResponse` reads the unchanged JALR d2 helper turn (request and normalized response) from
CIV_HELPER_ID_FIXTURE, default the server artifact directory; it is skipped, with the reason, where
absent. Its mixed-response test writes only a temporary response next to that real request.
"""

import json
import os
from pathlib import Path
import tempfile
import unittest

from civ import serv_helper_request as req
from civ import serv_hierarchy as h
from civ.generation import digest
import test_serv_helper_request as tsr

REPO = Path(__file__).resolve().parents[1]
FIXTURE = Path(os.environ.get(
    "CIV_HELPER_ID_FIXTURE",
    REPO.parents[1] / "artifacts" / "mechanism-iteration-20261130" / "jalr-feedback-confirm" / "jfc-m1r-jalr-d2"
    / "loop" / "unattended" / "turns" / "helper-1-22abf7bc3f06480f" / "provider"))
REQUEST, RESPONSE = FIXTURE / "request.json", FIXTURE / "normalized-response.json"
REQUEST_SHA256 = "22abf7bc3f06480f44e9adf5f0d46486cd92a8908271651a816213fa3efa1449"
RESPONSE_SHA256 = "86a66956076796dc6100ddd6a4c860b762d49f5d39a583ae65fb9c12e10e412b"
LONG = "h_decode_opcode_matches_rvfi_insn_when_counting"     # 47 characters, as returned
SHORT = "h_decode_matches_rvfi_insn_on_retire"                # 36 characters, as returned
PRIVATE = "wrapper.uut.cpu.decode.opcode"


class Boundary(unittest.TestCase):
    def verdict(self, cid):
        vocab = req.vocabulary(tsr.SYNTHETIC_VCD, h.DECODE, "global")
        return req.admit_candidate(tsr.cand(f"{PRIVATE} != 5'h0", PRIVATE, cid=cid), vocab, h.DECODE)

    def test_ids_up_to_the_native_rule_are_admitted_longer_ones_refused_alone(self):
        for cid, ok in (("h_a", True), ("h_" + "a" * 40, True), ("h_" + "a" * 41, False),
                        (SHORT, True), (LONG, False)):
            with self.subTest(length=len(cid)):
                verdict, details = self.verdict(cid)
                self.assertEqual(verdict == "admitted_for_gate", ok)
                self.assertEqual(bool(h.HELPER_ID.fullmatch(cid)), ok)
                if not ok:
                    self.assertEqual(verdict, "inadmissible_grammar")
                    self.assertIn(f"({len(cid)} characters)", details["reason"])
                    self.assertIn(h.HELPER_ID.pattern, details["reason"])


@unittest.skipUnless(REQUEST.is_file() and RESPONSE.is_file(), f"JALR d2 helper turn absent under {FIXTURE}")
class RealResponse(unittest.TestCase):
    def test_fixture_is_the_unchanged_d2_turn(self):
        self.assertEqual(digest(REQUEST.read_bytes()), REQUEST_SHA256)
        self.assertEqual(digest(RESPONSE.read_bytes()), RESPONSE_SHA256)

    def test_the_actual_response_admits_the_valid_sibling_and_keeps_the_long_id(self):
        admission = req.admit(REQUEST, RESPONSE)
        raw = json.loads(RESPONSE.read_bytes())["candidates"]
        self.assertEqual([c["id"] for c in admission["candidates"]], [c["id"] for c in raw])
        self.assertEqual([c["expression"] for c in admission["candidates"]], [c["expression"] for c in raw])
        rows = {c["id"]: c for c in admission["candidates"]}
        self.assertEqual(rows[SHORT]["verdict"], "admitted_for_gate")
        self.assertEqual(rows[LONG]["verdict"], "inadmissible_grammar")
        self.assertIn("(47 characters)", rows[LONG]["reason"])
        self.assertEqual(admission["admitted_for_gate"], [SHORT])
        self.assertEqual(admission["outcome"], "admitted")
        self.assertTrue(all(h.HELPER_ID.fullmatch(i) for i in admission["admitted_for_gate"]))
        self.assertEqual(req.candidate(admission, SHORT)["expression"], rows[SHORT]["expression"])
        with self.assertRaises(req.Refused):
            req.candidate(admission, LONG)

    def test_mixed_boundary_response_against_the_real_request(self):
        base = json.loads(RESPONSE.read_bytes())["candidates"]
        for ids, admitted in ((["h_" + "a" * 40, LONG], ["h_" + "a" * 40]),
                              (["h_" + "b" * 41, SHORT], [SHORT]),
                              ([LONG, "h_" + "c" * 41], [])):
            with self.subTest(ids=ids), tempfile.TemporaryDirectory() as tmp:
                response = Path(tmp) / "response.json"
                response.write_text(json.dumps({"candidates": [dict(c, id=i) for c, i in zip(base, ids)]}))
                admission = req.admit(REQUEST, response)
                self.assertEqual([c["id"] for c in admission["candidates"]], ids)
                self.assertEqual(admission["admitted_for_gate"], admitted)
                self.assertEqual(admission["outcome"], "admitted")


if __name__ == "__main__":
    unittest.main()
