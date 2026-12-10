#!/usr/bin/env python3
"""Stage-3 offline tests (zero model, zero Jasper, no ssh).

  python3 -B all8-rerun-2026-12-07/stage-3/tools/test_c4.py

The Stage AG controller rule itself is covered by the mirrored stage-ag/tools/test_ag.py (26 tests, adapted to the
all-8 init flags); run it too: python3 -B stage-3/m/boundary-rfram-2026-12-01/stage-ag/tools/test_ag.py
"""
import importlib.util
import json
from pathlib import Path, PurePosixPath
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import c4guard  # noqa: E402
import c4_check  # noqa: E402
import c4_launch  # noqa: E402
import c4_con  # noqa: E402
import c4_g  # noqa: E402
import mirror3  # noqa: E402

FP = c4guard.FP
ag_g = c4_g.ag_g
AGT = c4_g.L / "stage-ag" / "tools"


class Stop(Exception):
    def __init__(self, outcome, **details):
        super().__init__(outcome)
        self.outcome, self.details = outcome, details


class FakeLC:
    CellStop = Stop
    MODEL, EFFORT, MAX_H = "claude-opus-5-5", "high", 2


class FakeMG:
    CHILD_DEPTH = 3

    class MGCell:
        pass


class FakeB2:
    GUARD = {"retry": 75.0, "child_setup": 20.0, "child_model_min": 60.0, "child_after_model": 120.0, "proof": 60.0}


class Leaf:
    """The stage below AGMixin: records args; returns a flow for init and a call record at `width` otherwise."""

    def __init__(self, width=8, consumer=8, sst=None):
        self.record = {"stages": {}, "portable": {"init": {}, "direct": {}}}
        self.width, self.consumer, self.args = width, consumer, {}
        self.sst = sst or {"verdict": "cti", "target": "rd", "trace": {"length": 3}, "operand_frames": [[1]]}
        self.target, self.t = "rd", 0.0

    def now(self):
        return self.t

    def save(self):
        pass

    def stage(self, label, module, args, timeout, stage_dir=None):
        self.args[label] = [str(a) for a in args]
        if label.endswith("-init"):
            return {"out": "x", "h_proof_jobs": 8, "consumer_jobs": self.consumer}
        self.record["stages"][label] = {"call": {"engine_jobs": self.width, "clean": True}}
        return dict(self.sst)


class Cell(ag_g.AGMixin, Leaf):
    AG = {"lc": FakeLC, "b2": FakeB2, "mg": FakeMG, "fb": None, "rp": None}

    def __init__(self, **k):
        Leaf.__init__(self, **k)
        self.ag_init()
        self.jobs, self.h_jobs = 8, 8


class AGWidthTest(unittest.TestCase):
    """The stage-3 edits to the mirrored ag_g.py (m-edits/...ag_g.py.diff)."""

    def test_init_flags_and_flow(self):
        c = Cell()
        c.stage("ag3-init", "civ.serv_global", ["init", "--parent", "/S/c/child", "--h-batch-cap", 4, "--batch", 3],
                600)
        self.assertEqual(c.args["ag3-init"][-6:], ["--sst-depth", "3", "--h-proof-jobs", "8", "--consumer-jobs", "8"])
        self.assertEqual(c.record["portable"]["init"]["ag3-init"]["consumer_jobs"], 8)

    def test_init_refuses_flow_without_consumer_width(self):
        for bad in (None, 2):
            c = Cell(consumer=bad)
            with self.assertRaises(Stop) as cm:
                c.stage("ag3-init", "civ.serv_global", ["init"], 600)
            self.assertEqual(cm.exception.outcome, "width_binding")

    def test_init_refuses_preset_flag(self):
        c = Cell()
        with self.assertRaises(Stop):
            c.stage("ag3-init", "civ.serv_global", ["init", "--consumer-jobs", "8"], 600)

    def test_later_steps_at_two_stop_the_cell(self):
        for label in ("ag3-sst", "ag3-gate", "ag4-retry", "child-retry"):
            c = Cell(width=2)
            with self.assertRaises(Stop) as cm:
                c.stage(label, "civ.serv_global", ["x"], 600)
            self.assertEqual(cm.exception.outcome, "width_binding", label)

    def test_later_steps_at_eight_pass_and_are_recorded(self):
        c = Cell()
        for label in ("ag3-sst", "ag3-gate", "ag3-retry", "child-retry"):
            c.stage(label, "civ.serv_global", ["x"], 600)
        self.assertEqual(c.record["ag"]["widths"], {"ag3-sst": 8, "ag3-gate": 8, "ag3-retry": 8, "child-retry": 8})
        self.assertIn("ag3-sst", c.record["ag"]["sst"])              # the repeated-CTI identity is still recorded

    def test_root_steps_untouched_by_ag(self):
        c = Cell(width=2)                                            # stage-1's A8Cell checks the root steps
        c.stage("sst", "civ.serv_global", ["x"], 600)
        self.assertIn("sst", c.record["ag"]["sst"])
        self.assertNotIn("widths", c.record["ag"])

    def test_server_edits(self):
        tail = (AGT / "server" / "agaudit_tail.py").read_text()
        self.assertIn("jobs = g.c_jobs(record)", tail)
        self.assertIn("g.label(job, \"retry\"), jobs=jobs)", tail)
        bg = (AGT / "server" / "bgcl8g.py").read_text()
        main = bg[bg.index('if __name__ == "__main__":'):]
        self.assertLess(main.index("ucase.apply()"), main.index("a8w.patch_longh(lcpc.longc.longh)"))
        self.assertLess(main.index("a8w.patch_longh"), main.index("a8o.bind(lcpc.longc.fr)"))
        self.assertLess(main.index("a8o.bind(lcpc.longc.fr)"), main.index("install(LEVELS)"))
        compile(bg, "bgcl8g", "exec")
        compile(tail, "tail", "exec")


def good_record():
    stages = {k: {"call": {"engine_jobs": 8}} for k in ("p0", "sst", "gate", "retry", "child-sst", "child-gate",
                                                        "child-retry", "ag3-sst", "ag3-gate", "ag3-retry", "ag4-sst",
                                                        "final-shared", "h-proof-h_a")}
    stages.update({"init": {}, "start": {}})
    return {"stages": stages, "all8": {"job": {"engine_jobs": 8}, "init": {"init": {"consumer_jobs": 8,
                                                                                     "h_proof_jobs": 8},
                                                                            "child-init": {"consumer_jobs": 8,
                                                                                           "h_proof_jobs": 8}}},
            "portable": {"init": {"ag3-init": {"consumer_jobs": 8, "h_proof_jobs": 8},
                                  "ag4-init": {"consumer_jobs": 8, "h_proof_jobs": 8}}},
            "ag": {"widths": {"ag3-sst": 8, "child-retry": 8},
                   "batches": [{"batch": 1, "run": "root"}, {"batch": 2, "run": "child"},
                               {"batch": 3, "run": "batch3", "steps": ["ag3-init", "ag3-sst"]},
                               {"batch": 4, "run": "batch4", "steps": ["ag4-init", "ag4-sst"]}]}}


class EntryTest(unittest.TestCase):
    def test_stage1_v_entries_mapped(self):
        self.assertEqual(c4_g.FINAL_MAP_A8, {"b2_final.py": "bgcl8g.py", "pair_final.py": "bgcl8g.py",
                                             "longc.py": "lccw8v.py", "longh.py": "lccw8v.py"})
        self.assertEqual(c4_g.PREM_ENTRY_A8, "pscw8v.py")
        for n in ("a8o.py", "lccw8v.py", "pscw8v.py", "a8w.py"):
            self.assertTrue(Path(c4_g.SERVER_A8[n]).is_file(), n)

    def test_primary_audit_prefix_compiled(self):
        """stage-1's AUDIT_WIDTH_PREFIX (read by a8_class.primary_audit) is compiled into c4_g, byte-equal."""
        src = c4_g.stage1_functions()
        self.assertIn("AUDIT_WIDTH_PREFIX", src)
        self.assertIn("def primary_audit(self):", src["a8_class"])
        self.assertIn("AUDIT_WIDTH_PREFIX", src["a8_class"])
        self.assertIn("'p0', 'sst', 'gate', 'retry'", c4_g.AUDIT_WIDTH_PREFIX)   # noqa (compiled constant)


class ReportRuleTest(unittest.TestCase):
    def test_infrastructure_reads_audit_c4(self):
        import tempfile
        sp_ = c4_g.bind("a8q")
        with tempfile.TemporaryDirectory(dir=c4guard.TMP) as t:
            d = Path(t)
            (d / "cell.json").write_text(json.dumps({"audit_ok": True, "branches": {}}))
            self.assertEqual(sp_.cw.infrastructure(d), ["stage-3 width audit (audit-c4.json) missing or failed"])
            (d / "audit-c4.json").write_text(json.dumps({"ok": False}))
            self.assertEqual(len(sp_.cw.infrastructure(d)), 1)
            (d / "audit-c4.json").write_text(json.dumps({"ok": True}))
            self.assertEqual(sp_.cw.infrastructure(d), [])
            (d / "attribution.json").write_text(json.dumps({"ok": True}))   # the old file alone does not count
            (d / "audit-c4.json").unlink()
            self.assertEqual(len(sp_.cw.infrastructure(d)), 1)


class CheckTest(unittest.TestCase):
    FLOWS = ["/x/cell/root/flow.json", "/x/cell/child/flow.json", "/x/cell/batch3/flow.json",
             "/x/cell/batch4/flow.json"]

    def test_good(self):
        p, s = c4_check.record_problems(good_record(), self.FLOWS, {"final": {"launched": True,
                                                                               "command": "lfs_l.py --jobs 8 --x"}})
        self.assertEqual(p, [])
        self.assertEqual(s["by_width"], {"8": 13})

    def test_any_two_fails(self):
        for label in ("p0", "ag3-retry", "final-shared", "h-proof-h_a"):
            r = good_record()
            r["stages"][label]["call"]["engine_jobs"] = 2
            p, _ = c4_check.record_problems(r, self.FLOWS)
            self.assertTrue(any(label in x for x in p), label)

    def test_final_without_call_fails(self):
        r = good_record()
        r["stages"]["final-shared"] = {"call": None, "rc": 2}
        p, _ = c4_check.record_problems(r, self.FLOWS)
        self.assertTrue(any("final-shared: no native call" in x for x in p), p)

    def test_cell_audit_failure_fails(self):
        r = dict(good_record(), audit_ok=False, audit_failures=["retry_rederived"])
        p, _ = c4_check.record_problems(r, self.FLOWS)
        self.assertTrue(any("retry_rederived" in x for x in p), p)

    def test_records_and_flows(self):
        r = good_record()
        r["all8"]["job"] = {}
        r["portable"]["init"]["ag4-init"]["consumer_jobs"] = None
        r["ag"]["widths"]["ag3-sst"] = 2
        p, _ = c4_check.record_problems(r, self.FLOWS[:3])
        self.assertTrue(any("all8.job" in x for x in p))
        self.assertTrue(any("ag4-init" in x for x in p))
        self.assertTrue(any("ag.widths ag3-sst" in x for x in p))
        self.assertTrue(any("batch4: flow.json not among" in x for x in p))
        p, _ = c4_check.record_problems(good_record(), self.FLOWS, {"final": {"launched": True, "command": "--jobs 2 x"}})
        self.assertTrue(any("--jobs 8" in x for x in p))
        p, _ = c4_check.record_problems({"stages": {}})
        self.assertIn("no stage with a recorded native call", p)

    def test_width_stop(self):
        r = dict(good_record(), stop={"outcome": "width_binding", "label": "ag3-sst"})
        self.assertTrue(any("cell stopped" in x for x in c4_check.record_problems(r, self.FLOWS)[0]))

    def test_ids_and_paths(self):
        self.assertEqual(c4_check.ids("jalr-31")["learner"], "a8k-c-jalr-31")
        self.assertEqual(c4_check.ids("bge-35")["m2c"], "a8q-m2c-bge-35")
        self.assertEqual(set(c4_check.UNITS), set(c4_launch.ORDER))


class GuardTest(unittest.TestCase):
    def test_server_paths(self):
        ok = [f"cd {FP}/worktrees/all8-rerun-20261207 && x {FP}/artifacts/all8-rerun-20261207/stage-3/global/add-31",
              f"ls {FP}/artifacts/runs/20261207T000000Z-x-0123456789ab/manifest.json",
              f"cat {FP}/artifacts/all8-rerun-20261207/stage-3"]
        for c in ok:
            self.assertEqual(c4guard.server_path_problems(c), [], c)
        bad = [f"x {FP}/artifacts/all8-rerun-20261207/stage-1/global/add-21",
               f"x {FP}/artifacts/boundary-rfram-20261201/stage-ag/global/bge-6",
               f"x {FP}/artifacts/all8-rerun-20261207/stage-30/x", f"x {FP}/artifacts",
               f"x '{FP}/artifacts/all8-rerun-20261207/stage-2/con'"]
        for c in bad:
            self.assertTrue(c4guard.server_path_problems(c), c)

    def test_local_writes(self):
        self.assertTrue(c4guard.allowed_write(c4guard.STAGE3 / "logs" / "x"))
        self.assertFalse(c4guard.allowed_write(c4guard.STAGE3.parent / "stage-1" / "x"))
        self.assertFalse(c4guard.allowed_write(c4guard.STAGE3.parent / "ACTIVE.md"))

    def test_copy_checks_destination_only(self):
        outside = str(c4guard.STAGE3.parent / "stage-1" / "x")
        inside = str(c4guard.STAGE3 / "rehearsal" / "y")
        for ev in ("shutil.copytree", "shutil.copyfile", "os.symlink", "os.link"):
            c4guard._hook(ev, (outside, inside))                      # read-only source outside: allowed
            with self.assertRaises(PermissionError):
                c4guard._hook(ev, (inside, outside))                  # destination outside: refused
        for ev in ("os.rename", "shutil.move"):                       # these remove the source too
            with self.assertRaises(PermissionError):
                c4guard._hook(ev, (outside, inside))


class LaunchTest(unittest.TestCase):
    def test_order_and_ids(self):
        o = c4_launch.ORDER
        self.assertEqual(len(o), 13)
        self.assertEqual(len(set(o)), 13)
        self.assertEqual(o[:5], ["add-31", "xori-31", "sw-31", "bge-31", "jalr-31"])
        self.assertEqual(c4_launch.ids("jalr-32"), {"global": "a8k-g-jalr-32", "learner": "a8k-c-jalr-32",
                                                     "m2c": "a8k-m2c-jalr-32"})
        self.assertEqual(sorted(o), sorted(n for v in c4_g.UNITS.values() for n in v))
        self.assertEqual(sorted(c4_launch.split(u) for u in o), sorted(c4_con.UNITS))

    def test_commands(self):
        cmd = c4_launch.commands("jalr-31", "eda-2", "eda-3")
        self.assertEqual(cmd["global"][2:], [c4_launch.G, "run", "--root", "jalr-31", "--host", "eda-2"])
        self.assertEqual(cmd["learner"][3:], ["learn", "--case", "jalr", "--draw", "31", "--host", "eda-3"])
        self.assertEqual(cmd["m2c"][3:], ["m2c", "--case", "jalr", "--draw", "31", "--host", "eda-3"])

    def test_choose(self):
        loads = {"eda-1": 30.0, "eda-2": 5.0, "eda-3": 10.0, "eda-4": 20.0}
        self.assertEqual(c4_launch.choose({}, loads), ("eda-2", "eda-3"))
        live = {"a": {"A": "eda-2", "B": "eda-3"}, "b": {"A": "eda-2", "B": "eda-4"}, "c": {"A": "eda-3", "B": "eda-2"}}
        # eda-2: 1 + 1 + 2 = 4 (full); eda-3: 2 + 1 = 3; eda-4: 2
        A, B = c4_launch.choose(live, loads)
        self.assertEqual(A, "eda-3")
        self.assertEqual(B, "eda-4")
        self.assertEqual(c4_launch.choose({}, {h: 99.0 for h in loads}), (None, None))

    def test_plan_check_and_help(self):
        out = c4_launch.plan_check()
        self.assertTrue(out["ok"], out["missing_tools"])
        self.assertEqual([r["unit"] for r in out["units"]], c4_launch.ORDER)


class ConTest(unittest.TestCase):
    def test_reps(self):
        f = c4_con.reps_for("a8q")
        self.assertEqual(f([('rp-c-', 'ag-c-', 2), ('draw=1):', 'draw=6):', 1)]),
                         [('rp-c-', 'a8q-c-', 2), ('draw=1):', 'draw=31):', 1)])
        self.assertEqual(f([('f"rp-c-{case}-1"', 'f"ag-c-{case}-6"', 1)]), [('f"rp-c-{case}-1"', 'f"a8q-c-{case}-31"', 1)])
        g = c4_con.reps_for("a8k")
        self.assertEqual(g([('f"rp-m2c-', 'f"ag-m2c-', 2)]), [('f"rp-m2c-', 'f"a8k-m2c-', 2)])
        self.assertEqual(c4_con.ids("jalr", 32)["global"], "a8k-g-jalr-32")


class PinTest(unittest.TestCase):
    def test_pins_and_mirror(self):
        self.assertEqual(c4_g.pin_problems(), [])
        self.assertEqual(c4_con.pin_problems(), [])
        self.assertEqual(mirror3.check(), [])

    def test_stage1_functions(self):
        f = c4_g.stage1_functions()
        self.assertTrue(f["a8_class"].startswith("def a8_class(portable, PSCell):"))
        self.assertIn('"--consumer-jobs", str(WIDTH)', f["a8_class"])
        self.assertTrue(f["preflight8"].startswith("def preflight8("))

    def test_kinds(self):
        self.assertEqual(c4_g.kind_of("jalr-31"), "a8k")
        self.assertEqual(c4_g.kind_of("bge-35"), "a8q")
        self.assertIsNone(c4_g.kind_of("bge-6"))
        self.assertIsNone(c4_g.kind_of("add-33"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
