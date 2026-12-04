#!/usr/bin/env python3
"""Stage AJ unit tests (zero Jasper, zero model, no ssh).  python3 -B -m unittest stage-aj/tools/test_aj.py"""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
STAGE = HERE.parent
L = STAGE.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import aj_con  # noqa: E402
import aj_g  # noqa: E402

SW7 = L / "stage-ag" / "m2c" / "cells" / "ag-m2c-sw-7" / "m2c.json"


def load_dispatcher():
    spec = importlib.util.spec_from_file_location("dispatch_aj", STAGE / "dispatch-aj.py")
    m = importlib.util.module_from_spec(spec)
    cwd = Path.cwd()
    try:
        spec.loader.exec_module(m)                     # it chdirs to L at import
    finally:
        import os
        os.chdir(cwd)
    return m


class HelpersPassedTest(unittest.TestCase):
    def test_stored_fork_cell_sw7(self):
        """Stage AG sw-7 (stock fork): the direct helper was passed, the fork step's conditional_bh helper was not."""
        rec = json.loads(SW7.read_text())
        hp = aj_con.helpers_passed(rec)
        self.assertEqual([(r["candidate_id"], r["imported_as"]) for r in hp["passed"]],
                         [("h_rvfi_valid_after_wrap", "civ_ih_1")])
        self.assertIn("direct 60 s global proof", hp["passed"][0]["certified_by"])
        self.assertEqual([(r["candidate_id"], r["kind"]) for r in hp["not_passed"]],
                         [("h_pc_serial_update_tracks_debug_pc", "conditional_bh")])
        self.assertIn("stock fork step", hp["not_passed"][0]["reason"])
        self.assertTrue(hp["final_launched"])
        self.assertFalse(hp["contract_only"])

    def test_contract_only_passes_nothing(self):
        rec = {"final": {"launched": True, "contract_only": True},
               "imports": {"contract_only": True, "verified": [], "spec": {"certificates": []}, "not_imported": []}}
        hp = aj_con.helpers_passed(rec)
        self.assertEqual((hp["passed"], hp["not_passed"], hp["contract_only"]), ([], [], True))

    def test_not_launched_lists_certificates_as_not_passed(self):
        cert = {"assume": "civ_gh_cert_1", "candidate_id": "h_a", "kind": "direct_global", "direct_run_id": "r1"}
        rec = {"final": {"launched": False, "reason": "no_open_target"}, "imports": {"spec": {"certificates": [cert]}}}
        hp = aj_con.helpers_passed(rec)
        self.assertEqual(hp["passed"], [])
        self.assertEqual(hp["not_passed"][0]["candidate_id"], "h_a")

    def test_unknown_kind_reason(self):
        rec = {"final": {"launched": True}, "imports": {"verified": [], "spec": {"certificates": []},
                                                        "not_imported": [{"assume": "x", "candidate_id": "h", "kind": "other"}]}}
        self.assertIn("not a direct_global", aj_con.helpers_passed(rec)["not_passed"][0]["reason"])

    def test_record_only_no_behaviour_change(self):
        """aj_con adds no assumption: the imports spec is still rp_con.spec_from_request (direct_global only)."""
        src = Path(aj_con.__file__).read_text()
        self.assertNotIn("spec_from_request =", src)
        self.assertNotIn("verify_remote =", src)
        self.assertNotIn("conditional_run_id\"]", src)


class CellsTest(unittest.TestCase):
    def test_cell_lists_agree(self):
        d = load_dispatcher()
        self.assertEqual(set(d.CELLS.values()), set(aj_con.CELLS))
        self.assertEqual(set(aj_g.CELLS), set(aj_con.CELLS))
        self.assertEqual(set(aj_g.ROOTS), set(d.ORDER))
        self.assertEqual(set(aj_con.CELLS), {("bge", 8), ("bge", 9), ("bge", 10), ("jalr", 6), ("jalr", 7)})

    def test_no_stage_ag_collision(self):
        ag = json.loads((L / "stage-ag" / "tools-global" / "roster.json").read_text())["cells"]
        self.assertFalse(set(ag) & set(aj_g.ROOTS))

    def test_aj_con_refuses_other_pairs(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = aj_con.main(["final-check", "--case", "bge", "--draw", "6"])
        self.assertEqual(rc, 2)
        self.assertIn("not a Stage AJ cell", out.getvalue())

    def test_pins_are_the_stage_ag_bytes(self):
        self.assertEqual(aj_g.pin_problems(), [])
        self.assertEqual(aj_con.pin_problems(), [])


class DispatcherTest(unittest.TestCase):
    def setUp(self):
        self.d = load_dispatcher()

    def test_no_argument_launches_nothing(self):
        called = []
        self.d.spawn = lambda *a, **k: called.append(a)
        self.d.run = lambda *a, **k: called.append(a) or 0
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = self.d.main([])
        self.assertEqual((rc, called), (0, []))
        self.assertIn("--all", out.getvalue())

    def test_dry_launches_nothing(self):
        called = []
        self.d.spawn = lambda *a, **k: called.append(a)
        self.d.run = lambda *a, **k: called.append(a) or 0
        self.d.gate = lambda: 0
        self.d.load = lambda h: 1.0
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = self.d.main(["--all", "--dry"])
        self.assertEqual((rc, called), (0, []))
        self.assertIn("would launch", out.getvalue())
        self.assertIn("aj_g.py run --root bge-8", out.getvalue())

    def test_rule_constants(self):
        self.assertEqual((self.d.GATE_MAX, self.d.LOAD_MAX, self.d.MAX_CELLS, self.d.PER_HOST), (6, 24.0, 2, 4))

    def test_choose_respects_per_host_and_load(self):
        self.d.load = lambda h: {"eda-2": 5.0, "eda-3": 30.0, "eda-4": 10.0}[h]
        A, B, _ = self.d.choose({})
        self.assertEqual((A, B), ("eda-2", "eda-4"))
        A, B, _ = self.d.choose({"bge-8": {"A": "eda-2", "B": "eda-4"}})
        self.assertEqual((A, B), ("eda-4", "eda-2"))    # roles swap: one global and one learner per host, 3 <= 4
        self.assertEqual(self.d.sessions({"bge-8": {"A": "eda-2", "B": "eda-4"}, "jalr-6": {"A": "eda-4", "B": "eda-2"}}),
                         {"eda-2": 3, "eda-3": 0, "eda-4": 3})
        A, B, _ = self.d.choose({"bge-8": {"A": "eda-2", "B": "eda-4"}, "jalr-6": {"A": "eda-4", "B": "eda-2"}})
        self.assertEqual((A, B), (None, None))          # eda-3 over load; both others used in both roles


if __name__ == "__main__":
    unittest.main()
