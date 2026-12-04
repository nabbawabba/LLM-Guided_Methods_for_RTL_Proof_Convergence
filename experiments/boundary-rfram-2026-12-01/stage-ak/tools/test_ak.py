#!/usr/bin/env python3
"""Stage AK unit tests (zero Jasper, zero model, no ssh).  python3 -B -m unittest stage-ak/tools/test_ak.py"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import types
import unittest

HERE = Path(__file__).resolve().parent
STAGE = HERE.parent
L = STAGE.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import ak_con  # noqa: E402
import ak_g  # noqa: E402

LABEL = "rd (Stage AK override; table default pc)"


def load_dispatcher():
    spec = importlib.util.spec_from_file_location("dispatch_ak", STAGE / "dispatch-ak.py")
    m = importlib.util.module_from_spec(spec)
    cwd = Path.cwd()
    try:
        spec.loader.exec_module(m)                     # it chdirs to L at import
    finally:
        os.chdir(cwd)
    return m


class PinsAndIdsTest(unittest.TestCase):
    def test_pins(self):
        self.assertEqual(ak_g.pin_problems(), [])
        self.assertEqual(ak_con.pin_problems(), [])

    def test_label_is_the_registered_text(self):
        self.assertEqual(ak_g.LABEL, LABEL)
        self.assertEqual(ak_con.LABEL, LABEL)

    def test_ids_cannot_be_confused_with_pc_driven_jalr(self):
        self.assertEqual(ak_g.ROOTS, ("jalr-6", "jalr-7"))
        self.assertEqual(ak_con.ids("jalr", 6), {"global": "ak-g-jalr-6", "learner": "ak-c-jalr-6",
                                                 "m2c": "ak-m2c-jalr-6"})
        for st, roster in (("stage-ag", "tools-global/roster.json"), ("stage-aj", "tools-global/roster.json")):
            cells = json.loads((L / st / roster).read_text())["cells"]
            self.assertFalse({v["cell"] for v in cells.values()} & {"ak-g-jalr-6", "ak-g-jalr-7"})
        self.assertNotIn("stage-aj", ak_g.AREA_PREFIX + ak_con.AREA)


class TableOverrideTest(unittest.TestCase):
    def setUp(self):
        ak_g.STATE.clear()

    def tearDown(self):
        ak_g.STATE.clear()

    def test_pc_to_rd_once_and_idempotent(self):
        rp = types.SimpleNamespace(TARGET_MAP={"add": "rd", "bge": "pc", "jalr": "pc"})
        ak_g.override_table(rp)
        self.assertEqual(rp.TARGET_MAP, {"add": "rd", "bge": "pc", "jalr": "rd"})
        ak_g.override_table(rp)                         # second load in the same process: unchanged, no refusal
        self.assertEqual(rp.TARGET_MAP["jalr"], "rd")

    def test_refuses_unexpected_starting_value(self):
        for v in ("rd", "xx", None):
            ak_g.STATE.clear()
            tm = {"jalr": v} if v else {}
            with self.assertRaises(SystemExit):
                ak_g.override_table(types.SimpleNamespace(TARGET_MAP=tm))

    def test_learner_driver_override_refuses_unexpected(self):
        ak_con.STATE.clear()
        with self.assertRaises(SystemExit):
            ak_con.override_driver(types.SimpleNamespace(DRIVER={"jalr": "rd"}))
        ak_con.STATE.clear()


class GlobalCheckTest(unittest.TestCase):
    """`ak_g.py check` in a subprocess (zero ssh): the constructed cell is AKCell with target rd."""

    def test_check_target_rd(self):
        marker = ak_g.GT / "roots" / "jalr-7" / "ag-wrapper.json"
        had = marker.exists()
        try:
            out = subprocess.run([sys.executable, "-B", str(HERE / "ak_g.py"), "check", "--root", "jalr-7"],
                                 capture_output=True, text=True, timeout=300)
        finally:
            if not had and marker.exists():
                marker.unlink()
        d = json.loads(out.stdout)
        self.assertEqual((d.get("cell"), d.get("target"), d.get("mro", [None])[0]), ("ak-g-jalr-7", "rd", "AKCell"))

    def test_refuses_other_roots(self):
        out = subprocess.run([sys.executable, "-B", str(HERE / "ak_g.py"), "check", "--root", "jalr-1"],
                             capture_output=True, text=True, timeout=300)
        self.assertIn("--root must be one of", out.stdout)


class LearnerBindTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ak_con.STATE.clear()
        sys.modules.pop("ag_con", None)
        cls.ag = ak_con.load_ag_con()
        cls.rp = cls.ag.rp_con

    def test_driver_reaches_launcher_and_start_line(self):
        self.assertEqual(self.rp.ri.DRIVER["jalr"], "rd")
        self.assertEqual(self.rp.fwl.CASES["jalr"], "rd")
        self.assertEqual(self.rp.ri.DRIVER["bge"], "pc")   # nothing else changed
        pc = self.rp.plan_check("jalr")
        self.assertTrue(pc["ok"], pc["problems"])
        self.assertEqual(pc["render"]["cell"], "ak-c-jalr-6")
        self.assertIn("--driving-property rd ", pc["render"]["start"])
        self.assertNotIn("--driving-property pc", pc["render"]["start"])

    def test_ids_retagged_to_ak(self):
        self.assertEqual(self.rp.cell_id("BC", "jalr", self.rp.ri.JOBS, 7), "ak-c-jalr-7")
        self.assertEqual(len(self.ag.RETAG_AK), 7)
        for call in self.ag.RETAG_AK:
            for _, new, _ in call["replacements"]:
                self.assertNotIn("ag-", new)
        srcs = {c["func"]: "".join(n for _, n, _ in c["replacements"]) for c in self.ag.RETAG_AK}
        self.assertIn("ak-g-", srcs["global_paths"])
        self.assertIn("ak-m2c-", srcs["Waiter.__init__"])
        self.assertIn("ak-m2c-", srcs["final_check"])
        self.assertIn("ak-m2c-", srcs["audit"])
        fc = self.rp.final_check("jalr", 6)
        self.assertEqual((fc["global"], fc["learner"]), ("ak-g-jalr-6", "ak-c-jalr-6"))

    def test_learner_record_class_and_areas(self):
        self.assertEqual(self.rp.LearnDriver.__name__, "LearnDriverAK")
        self.assertEqual(self.rp.AREA, "artifacts/boundary-rfram-20261201/stage-ak/con")
        self.assertEqual(self.rp.CON, STAGE / "con")

    def test_refuses_other_pairs(self):
        for argv in (["final-check", "--case", "jalr", "--draw", "1"], ["final-check", "--case", "bge", "--draw", "6"]):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = ak_con.main(argv)
            self.assertEqual(rc, 2)
            self.assertIn("not a Stage AK cell", out.getvalue())


class DispatcherTest(unittest.TestCase):
    def setUp(self):
        self.d = load_dispatcher()

    def test_cells_and_paths(self):
        self.assertEqual(self.d.ORDER, ["jalr-6", "jalr-7"])
        self.assertEqual((self.d.G, self.d.C), ("stage-ak/tools/ak_g.py", "stage-ak/tools/ak_con.py"))
        self.assertTrue(self.d.LOG.startswith("stage-ak/") and self.d.STATE.startswith("stage-ak/"))
        src = (STAGE / "dispatch-ak.py").read_text().split('"""', 2)[2]
        self.assertNotIn("stage-aj", src)
        self.assertNotIn("ag-c-", src)

    def test_no_argument_and_help_launch_nothing(self):
        called = []
        self.d.spawn = lambda *a, **k: called.append(a)
        self.d.run = lambda *a, **k: called.append(a) or 0
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = self.d.main([])
        self.assertEqual((rc, called), (0, []))
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            self.d.main(["--help"])
        self.assertEqual(called, [])

    def test_dry_launches_nothing(self):
        called = []
        self.d.spawn = lambda *a, **k: called.append(a)
        self.d.run = lambda *a, **k: called.append(a) or 0
        self.d.gate = lambda: 0
        self.d.load = lambda h: 1.0
        cwd = Path.cwd()
        os.chdir(L)
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = self.d.main(["--all", "--dry"])
        finally:
            os.chdir(cwd)
        self.assertEqual((rc, called), (0, []))
        self.assertIn("ak_g.py run --root jalr-6", out.getvalue())
        self.assertIn("ak_con.py learn --case jalr --draw 6", out.getvalue())

    def test_rule_constants(self):
        self.assertEqual((self.d.GATE_MAX, self.d.LOAD_MAX, self.d.MAX_CELLS, self.d.PER_HOST), (6, 24.0, 2, 4))

    def test_unknown_cell_refused(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.d.main(["jalr-1"])


class ReaderTest(unittest.TestCase):
    def test_layout_and_driver_label(self):
        spec = importlib.util.spec_from_file_location("ak_show", HERE / "ak_show.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        self.assertEqual(m.ae_show.LAYOUTS["stage-ak"][1:], ("ak-g", "ak-m2c", "ak-c"))
        self.assertEqual(m.driver_of({"driver": LABEL}, "stage-ak"), LABEL)
        self.assertEqual(m.driver_of({}, "stage-p"), "pc (table)")


if __name__ == "__main__":
    unittest.main()
