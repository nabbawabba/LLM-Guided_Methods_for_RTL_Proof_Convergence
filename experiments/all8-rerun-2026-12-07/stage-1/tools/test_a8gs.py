#!/usr/bin/env python3
"""Offline tests of a8_gs.py (no ssh, no Jasper, no model), bound to the rehearsal root slt-92 (a8_gsr.py's roster):
child-init gets --drive-past-p0-proved only after the P0 switch and must come back with the flag and the switched
target; a cell that did not switch runs the a8_gd child-init unchanged; supersede and roster are safe."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import a8_gsr  # noqa: E402

a8_gs, a8_g, sp = a8_gsr.a8_gs, a8_gsr.a8_g, a8_gsr.sp
a8_gsr.bind("slt-92")
sp.si_class = a8_gs.a8s_class                 # the evaluation class itself (no rehearsal layer) for these tests
TMP = HERE.parent / "test-tmp"


def cell():
    r = sp.load_json(sp.ROSTER)
    e, cfg, out, portable, Cell = sp.bind("slt-92", r, host=None)
    c = Cell(sp.build_args(portable, cfg, e["case"], "plan-only", out), e["case"], cfg, out)
    c.save = lambda: None
    c.ssh_calls = []
    c.ssh = lambda label, cmd, **kw: c.ssh_calls.append((label, cmd))
    return c, portable


def a8cell_of(c):
    return next(k for k in type(c).__mro__ if k.__name__ == "A8Cell")


class ChildInit(unittest.TestCase):
    def run_child_init(self, c, flow):
        seen = {}

        def fake(self, label, module, args, timeout, stage_dir=None):
            seen["label"], seen["args"] = label, [str(a) for a in args]
            return flow
        with mock.patch.object(a8cell_of(c), "stage", fake):
            out = c.stage("child-init", "civ.serv_global", ["init", "--job", "J", "--out", "C", "--parent", "R"], 10)
        return seen, out

    def test_mro_and_binding(self):
        c, _ = cell()
        names = [k.__name__ for k in type(c).__mro__[:4]]
        self.assertEqual(names, ["A8SCell", "A8DCell", "A8Cell", "SICell"])
        self.assertEqual((a8_g.COMMIT, a8_g.WORKTREE), (a8_gs.COMMIT, a8_gs.WORKTREE))
        self.assertEqual(c.record["all8"]["commit"], a8_gs.COMMIT)

    def test_switched_child_gets_the_flag_and_must_drive_pc(self):
        c, portable = cell()
        c.decide("p0", {"rd": "proved", "pc": "pending"})
        self.assertEqual(c.target, "pc")
        seen, _ = self.run_child_init(c, {a8_gs.KEY: True, "parent": {"target": "pc", a8_gs.KEY: ["rd"]}})
        self.assertEqual(seen["args"][-1], a8_gs.FLAG)
        row = c.record["all8"]["driving_rule"]["child"]
        self.assertEqual((row["used"], row["flow_key"], row["parent_target"], row["skipped"]), (True, True, "pc", ["rd"]))
        for bad in ({"parent": {"target": "pc"}}, {a8_gs.KEY: True, "parent": {"target": "rd"}}):
            c2, _ = cell()
            c2.decide("p0", {"rd": "proved", "pc": "pending"})
            with self.assertRaises(portable.lc.CellStop) as cm:
                self.run_child_init(c2, bad)
            self.assertEqual(cm.exception.outcome, "driving_binding")

    def test_unswitched_child_is_the_a8_gd_child(self):
        c, portable = cell()
        c.decide("p0", {"rd": "pending", "pc": "pending"})
        self.assertEqual(c.target, "rd")
        seen, _ = self.run_child_init(c, {"parent": {"target": "rd"}})
        self.assertNotIn(a8_gs.FLAG, seen["args"])
        self.assertEqual(seen["args"], ["init", "--job", "J", "--out", "C", "--parent", "R"])
        c2, _ = cell()
        c2.decide("p0", {"rd": "pending", "pc": "pending"})
        with self.assertRaises(portable.lc.CellStop):
            self.run_child_init(c2, {a8_gs.KEY: True, "parent": {"target": "rd"}})

    def test_caller_flag_refused_and_other_labels_untouched(self):
        c, portable = cell()
        c.decide("p0", {"rd": "proved", "pc": "pending"})
        with self.assertRaises(portable.lc.CellStop):
            with mock.patch.object(a8cell_of(c), "stage", lambda *a, **k: {}):
                c.stage("child-init", "m", ["init", a8_gs.FLAG], 10)
        seen = {}
        with mock.patch.object(a8cell_of(c), "stage",
                               lambda self, label, module, args, timeout, stage_dir=None: seen.update(args=args) or {}):
            c.stage("child-sst", "civ.serv_global", ["sst", "--out", "C"], 10)
        self.assertEqual(seen["args"], ["sst", "--out", "C"])


class RosterAndSupersede(unittest.TestCase):
    def setUp(self):
        TMP.mkdir(exist_ok=True)
        self.gt = Path(tempfile.mkdtemp(dir=TMP))
        (self.gt / "roots" / "add-21").mkdir(parents=True)
        shutil.copyfile(a8_g.STAGE1 / "tools-global" / "roots" / "add-21" / "config.json",
                        self.gt / "roots" / "add-21" / "config.json")
        old = dict(json.loads((self.gt / "roots" / "add-21" / "config.json").read_text()),
                   server_area=a8_g.AREA_PREFIX + "slt-26")
        for r in ("slt-26", "slt-27"):
            (self.gt / "roots" / r).mkdir()
            (self.gt / "roots" / r / "config.json").write_text(json.dumps(dict(old, server_area=a8_g.AREA_PREFIX + r)))
        self.patches = [mock.patch.multiple(a8_gs, GT=self.gt, ROSTER_S=self.gt / "roster-bh-slt.json",
                                            REGISTRATION=self.gt / "registration-slt-28.json",
                                            SUPERSEDED=self.gt / "superseded-20261208",
                                            TEMPLATE=self.gt / "roots" / "add-21" / "config.json")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.gt, ignore_errors=True)

    def test_roster_binds_new_roots_and_reports_old_ones(self):
        out = a8_gs.write_roster()
        self.assertEqual(out["configs_written"], ["slt-28"])
        self.assertTrue(all("supersede first" in k for k in out["configs_kept"]))
        cfg = json.loads((self.gt / "roots" / "slt-28" / "config.json").read_text())
        self.assertEqual((cfg["commit"], cfg["worktree"]), (a8_gs.COMMIT, a8_gs.WORKTREE))
        self.assertEqual(json.loads((self.gt / "registration-slt-28.json").read_text())["repeats"], "slt-25")
        self.assertEqual(a8_gs.write_roster()["configs_written"], [])              # idempotent, never overwrites

    def test_supersede_moves_a_never_run_root_and_refuses_a_run_one(self):
        ok = mock.Mock(returncode=0, stdout="moved\n", stderr="")
        with mock.patch.object(a8_gs.subprocess, "run", return_value=ok) as run:
            note = a8_gs.supersede("slt-26")
        self.assertIn("mv ", run.call_args[0][0][-1])
        self.assertFalse((self.gt / "roots" / "slt-26").exists())
        self.assertTrue((self.gt / "superseded-20261208" / "slt-26" / "config.json").exists())
        self.assertEqual(note["server"], "moved")
        (self.gt / "roots" / "slt-27" / "DISPATCHED.json").write_text("{}")
        with mock.patch.object(a8_gs.subprocess, "run", return_value=ok) as run:
            with self.assertRaises(SystemExit):
                a8_gs.supersede("slt-27")
        run.assert_not_called()
        with self.assertRaises(SystemExit):
            a8_gs.supersede("slt-25")


class DispatchRouting(unittest.TestCase):
    def test_slt_26_27_28_use_a8_gs_everything_else_unchanged(self):
        import a8_dispatch as ad
        for u in ("slt-26", "slt-27", "slt-28"):
            self.assertTrue(ad.bh(u))
            self.assertTrue(ad.commands(u, "eda-1", None)["global"][2].endswith("a8_gs.py"))
        self.assertTrue(ad.commands("slt-25", "eda-1", None)["global"][2].endswith("a8_gb.py"))
        self.assertTrue(ad.commands("sb-27", "eda-1", None)["global"][2].endswith("a8_gb.py"))
        self.assertTrue(ad.commands("slt-24", "eda-1", "eda-2")["global"][2].endswith("a8_gd.py"))
        self.assertTrue(ad.commands("add-24", "eda-1", "eda-2")["global"][2].endswith("a8_g.py"))
        self.assertEqual(len(ad.ALL_BH), 28)


if __name__ == "__main__":
    unittest.main()
