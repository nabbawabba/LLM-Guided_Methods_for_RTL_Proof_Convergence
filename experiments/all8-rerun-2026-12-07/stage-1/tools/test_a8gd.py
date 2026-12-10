#!/usr/bin/env python3
"""Offline tests of a8_gd.py (no ssh, no Jasper, no model): the start carries no pin, the P0 decision follows the
registered driving rule, the retry keeps the target, and a non-RD root is refused."""
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import a8_gd  # noqa: E402

a8_g, sp = a8_gd.a8_g, a8_gd.sp
a8_g.bind_a8()
sp.si_class = a8_gd.a8d_class


def cell(root="slt-22"):
    r = sp.load_json(sp.ROSTER)
    e, cfg, out, portable, Cell = sp.bind(root, r, host=None)
    c = Cell(sp.build_args(portable, cfg, e["case"], "plan-only", out), e["case"], cfg, out)
    c.save = lambda: None
    c.ssh_calls = []
    c.ssh = lambda label, cmd, **kw: c.ssh_calls.append((label, cmd))
    return c, portable


class DrivingRule(unittest.TestCase):
    def test_mro_and_pin(self):
        c, _ = cell()
        self.assertEqual(type(c).__mro__[1].__name__, "A8Cell")
        self.assertEqual(c.target, "rd")
        self.assertEqual(c.record["all8"]["driving_rule"]["pin"], "rd")

    def test_start_has_no_pin_and_width_8(self):
        c, portable = cell()
        seen = {}

        def fake(self, label, module, args, timeout, stage_dir=None):
            seen["args"] = [str(a) for a in args]
            return {"engine_jobs": 8}
        with mock.patch.object(portable.b2.B2Cell, "stage", fake):
            c.stage("start", "civ.serv_hierarchy_native", ["start", "--case", "serv_insn_slt"], 10)
        self.assertNotIn("--driving-property", seen["args"])
        self.assertEqual(seen["args"][-2:], ["--engine-jobs", "8"])
        self.assertIsNone(c.record["all8"]["driving_rule"]["job_pin"])

    def test_start_refuses_a_pinned_job(self):
        c, portable = cell()
        with mock.patch.object(portable.b2.B2Cell, "stage",
                               lambda *a, **k: {"engine_jobs": 8, "driving_property": "rd"}):
            with self.assertRaises(portable.lc.CellStop) as cm:
                c.stage("start", "m", ["start"], 10)
        self.assertEqual(cm.exception.outcome, "driving_binding")

    def test_start_refuses_width_2(self):
        c, portable = cell()
        with mock.patch.object(portable.b2.B2Cell, "stage", lambda *a, **k: {"engine_jobs": 2}):
            with self.assertRaises(portable.lc.CellStop) as cm:
                c.stage("start", "m", ["start"], 10)
        self.assertEqual(cm.exception.outcome, "width_binding")

    def test_p0_rd_proved_pc_pending_switches(self):
        c, _ = cell()
        c.decide("p0", {"rd": "proved", "pc": "pending"})
        self.assertEqual(c.target, "pc")
        row = c.record["all8"]["driving_rule"]
        self.assertEqual(row["drove"], "pc")
        self.assertIn("(rule)", row["why"])
        self.assertEqual(c.record["companion"]["switch"]["to"], "pc")
        self.assertEqual(c.ssh_calls[0][0], "target-switch")
        self.assertIn("target-switch.json", c.ssh_calls[0][1])
        self.assertIn("noclobber", c.ssh_calls[0][1])

    def test_p0_rd_pending_keeps(self):
        for pc in ("pending", "proved"):
            c, _ = cell()
            c.decide("p0", {"rd": "pending", "pc": pc})
            self.assertEqual(c.target, "rd")
            self.assertEqual(c.record["all8"]["driving_rule"]["why"], "rd pending in P0: rd drives (pin)")
            self.assertEqual(c.ssh_calls, [])

    def test_p0_both_proved_no_switch(self):
        c, _ = cell()
        c.decide("p0", {"rd": "proved", "pc": "proved"})
        self.assertEqual(c.target, "rd")
        self.assertIn("no learning", c.record["all8"]["driving_rule"]["why"])
        self.assertEqual(c.ssh_calls, [])

    def test_retry_never_switches(self):
        c, _ = cell()
        c.decide("p0", {"rd": "pending", "pc": "pending"})
        c.decide("retry", {"rd": "proved_under_certified_h", "pc": "pending"})
        self.assertEqual(c.target, "rd")
        self.assertEqual(c.ssh_calls, [])
        self.assertIn("keep", c.record["companion"]["decisions"][-1]["decision"])

    def test_non_rd_pin_refused(self):
        c, _ = cell()
        A8Cell = type(c).__mro__[1]

        def fake_init(self, *a):
            self.target, self.record = "pc", {"all8": {}, "companion": {}, "role_study": {"source": {}}}
        with mock.patch.object(A8Cell, "__init__", fake_init):
            with self.assertRaises(SystemExit) as cm:
                type(c)(None, None, None, None)
        self.assertIn("RD-pinned roots only", str(cm.exception))

    def test_cli_refuses_pc_roots(self):
        with mock.patch("builtins.print") as p:
            self.assertEqual(a8_gd.main(["check", "--root", "sw-21"]), 2)
        self.assertIn("refused", json.loads(p.call_args[0][0]))



class Dispatch(unittest.TestCase):
    """a8_dispatch.py routing and limits, with every outside call faked (no ssh, no launch, no Jasper)."""

    def setUp(self):
        import tempfile
        import a8_dispatch as ad
        self.ad = ad
        (HERE.parent / "test-tmp").mkdir(exist_ok=True)
        self.tmp = Path(tempfile.mkdtemp(dir=HERE.parent / "test-tmp"))
        self.launched = []

        class Clock:
            t = 0.0

            def time(self):
                Clock.t += 10
                return Clock.t

            def sleep(self, s):
                pass

            def strftime(self, *a):
                return "T"
        self.patches = [mock.patch.object(ad, "STATE", self.tmp / "state"), mock.patch.object(ad, "LOGS", self.tmp),
                        mock.patch.object(ad, "time", Clock()), mock.patch.object(ad, "BOUND", 400),
                        mock.patch.object(ad, "gate_count", lambda: 0), mock.patch.object(ad, "load", lambda h: 1.0),
                        mock.patch.object(ad, "preflight_ok", lambda u: True),
                        mock.patch.object(ad, "dispatched", lambda u: False),
                        mock.patch.object(ad, "after", lambda u: None),
                        mock.patch.object(ad, "log", lambda m: None),
                        mock.patch.object(ad, "start", self.fake_start)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        import shutil
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.tmp)

    def fake_start(self, unit, role, argv):
        self.launched.append((unit, role, argv))
        return __import__("os").getpid()                      # stays alive for the whole test

    def test_routing(self):
        ad = self.ad
        self.assertTrue(ad.commands("slt-22", "a", "b")["global"][2].endswith("a8_gd.py"))
        self.assertTrue(ad.commands("add-22", "a", "b")["global"][2].endswith("a8_g.py"))
        self.assertEqual(set(ad.commands("sw-25", "a", None)), {"global"})
        self.assertTrue(ad.commands("sw-25", "a", None)["global"][2].endswith("a8_gb.py"))
        self.assertFalse(ad.alive(-1))
        self.assertFalse(ad.alive(0))
        self.assertFalse(ad.alive(None))

    def test_bh_only_per_host_and_max(self):
        self.ad.main(["run", "--bh-only", "--max-units", "9", "--per-host", "3", "--hosts", "eda-1,eda-2,eda-3"])
        units = [u for u, r, _ in self.launched]
        self.assertEqual(len(units), 9)
        self.assertEqual({r for _, r, _ in self.launched}, {"global"})
        hosts = [argv[argv.index("--host") + 1] for _, _, argv in self.launched]
        self.assertEqual(max(hosts.count(h) for h in set(hosts)), 3)

    def test_foreign_units_count(self):
        st = self.tmp / "state"
        st.mkdir()
        me = __import__("os").getpid()
        for u, a in (("bge-21", "eda-1"), ("add-21", "eda-2")):
            (st / f"{u}.json").write_text(json.dumps({"pids": {"global": me, "learner": me, "m2c": me},
                                                      "A": a, "B": "eda-3"}))
        self.ad.main(["run", "--bh-only", "--max-units", "4", "--per-host", "1", "--hosts", "eda-1,eda-2,eda-3,eda-4"])
        hosts = [argv[argv.index("--host") + 1] for _, _, argv in self.launched]
        self.assertEqual(len(hosts), 2)                       # 2 foreign + 2 new = 4
        self.assertEqual(sorted(hosts), ["eda-3", "eda-4"])    # eda-1, eda-2 hold a foreign global

    def test_rq1_slt_units(self):
        with mock.patch.object(self.ad.subprocess, "run",
                               lambda *a, **k: mock.Mock(returncode=0, stdout="", stderr="")):
            self.ad.main(["run", "slt-22", "--max-units", "1", "--hosts", "eda-1,eda-2"])
        roles = {r: argv for u, r, argv in self.launched}
        self.assertEqual(set(roles), {"global", "learner", "m2c"})
        self.assertTrue(roles["global"][2].endswith("a8_gd.py"))
        self.assertNotEqual(roles["global"][-1], roles["learner"][-1])


class Liveness(unittest.TestCase):
    """A finished driver started by start() must read as dead without any other subprocess call (no zombie)."""

    def setUp(self):
        import tempfile
        import a8_dispatch as ad
        self.ad = ad
        (HERE.parent / "test-tmp").mkdir(exist_ok=True)
        self.tmp = Path(tempfile.mkdtemp(dir=HERE.parent / "test-tmp"))
        self.logs, ad.LOGS = ad.LOGS, self.tmp

    def tearDown(self):
        import shutil
        self.ad.LOGS = self.logs
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_finished_child_is_dead(self):
        import time
        pid = self.ad.start("unit-x", "t", [sys.executable, "-c", "pass"])
        time.sleep(1.0)                                  # the child has ended; nothing has reaped it yet
        deadline = time.time() + 3.0
        while self.ad.alive(pid) and time.time() < deadline:
            time.sleep(0.1)
        self.assertFalse(self.ad.alive(pid))
        self.assertEqual(self.ad.CHILDREN[pid].returncode, 0)

    def test_running_child_and_non_child(self):
        import os
        pid = self.ad.start("unit-y", "t", [sys.executable, "-c", "import time; time.sleep(3)"])
        self.assertTrue(self.ad.alive(pid))
        self.assertTrue(self.ad.alive(os.getppid()))     # not our child, alive
        self.assertFalse(self.ad.alive(0))
        self.ad.CHILDREN[pid].kill()
        self.ad.CHILDREN[pid].wait()
        self.assertFalse(self.ad.alive(pid))


if __name__ == "__main__":
    unittest.main()
