"""Offline tests of the fresh-companion cell and wrappers (no ssh, Jasper, model or civ import).

  python3 -B -m unittest discover -s mechanism-iteration-2026-11-30/fresh-companion -p test_cf_cell.py -v
"""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "matched-global")]
import cf_cell as cf  # noqa: E402
import test_mg_cell as tm  # noqa: E402  (the matched-global route harness; its module patches are process-local)

mg, b2, lc, qb = cf.mg, cf.b2, cf.lc, cf.qb
SB = HERE.parent / "transfer-cases" / "global" / "cells" / "txg-sb"


def sb_fork():
    """The real SB child fork (read only): decision t, P, A and the M2 first-step dispatch time."""
    cell = json.loads((SB / "cell.json").read_text())
    hc = cell["h_continuation"]
    step = next(s for s in cell["m2_guard_stops"] if s.get("before", "").endswith("-step1"))
    return hc["decision_t"], hc["prefinal_left"], hc["allowance"], step["t"]


class Grant(unittest.TestCase):
    @unittest.skipUnless((SB / "cell.json").is_file(), "saved SB cell absent")
    def test_real_sb_example_dispatches_both_routes_under_one_grant(self):
        before = (SB / "cell.json").read_bytes()
        fork, p, a, m2_step = sb_fork()
        self.assertEqual(a, mg.allowance(p, 1))                         # 76
        end = cf.grant_end(fork, a, 0)
        self.assertLessEqual(end, fork + p)                             # never past the 650 mark
        self.assertGreaterEqual(end - fork, a)                          # BH at the fork: dispatched
        self.assertGreaterEqual(end - m2_step, a)                       # M2 after its measured setup: dispatched
        old_window_left = p - (m2_step - fork)                          # the old rule demanded A + 20 here
        self.assertLess(old_window_left, a + mg.H_OVERHEAD)
        self.assertEqual((SB / "cell.json").read_bytes(), before)       # the old case is never mutated

    def test_symmetric_boundaries(self):
        for p, n, a in ((96.0, 1, 76), (95.99, 1, 75), (400.0, 1, 300), (80.0, 1, None), (81.0, 1, 61),
                        (162.0, 2, 61), (161.0, 2, None), (700.0, 2, 300)):
            with self.subTest(p=p, n=n):
                self.assertEqual(mg.allowance(p, n), a)
                if a:
                    self.assertLessEqual(cf.grant_end(0.0, a, n - 1), p)  # every grant ends by the mark
        a = 76                                    # exact slack 0: setup up to 20 s is debited once, on both routes
        end = cf.grant_end(0.0, a, 0)
        for setup, ok in ((0.0, True), (2.0, True), (20.0, True), (20.01, False), (25.0, False)):
            with self.subTest(setup=setup):
                self.assertEqual(end - setup >= a, ok)
        self.assertEqual(cf.grant_end(10.0, 300, 0), 330.0)            # capped A
        self.assertEqual(cf.grant_end(10.0, 100, 1), 250.0)            # second H after the first full grant


class Route(unittest.TestCase):
    setUp, tearDown = tm.Route.setUp, tm.Route.tearDown
    final, run_route, cmd, labels = tm.Route.final, tm.Route.run_route, tm.Route.cmd, tm.Route.labels

    def cell(self, case="xori"):
        c = cf.CFCell(cf.build_args("eda-x", case, f"fc-{case}-1", cells=self.tmp.name), case)
        c.local.mkdir(parents=True, exist_ok=True)
        test = self

        def remote(label, command, timeout):
            test.calls.append((label, command))
            t = time.monotonic()
            for key, out in list(test.tools.items()) + list(test.civ.items()):
                if label == key:
                    if isinstance(out, lc.CellStop):
                        raise out
                    return 0, (out(c) if callable(out) else out), "", t, t + 0.01
            return 0, None, "", t, t + 0.01

        def base_turn(self_, label, request, purpose, targets, iteration, new):
            test.calls.append(("model", label, self_.session, new, targets))
            path = self_.local / f"{label}-response.json"
            path.write_text(json.dumps(test.responses.pop(0)))
            return path, self_.local / f"{label}-model"

        def natural_modular(eligible, job, root):
            test.calls.append(("natural_modular", str(root), c.target, c.h_allow))
            return test.modular(c) if test.modular else {}

        p = mock.patch.object(lc.Cell, "model_turn", base_turn)
        p.start()
        self.addCleanup(p.stop)
        c.remote, c.natural_modular = remote, natural_modular
        c.ssh = lambda label, shell, **k: (test.calls.append((label, shell)) or (mock.Mock(returncode=0, stdout=b""), 0, 0))
        c.fetch = c.stage_up = lambda *a, **k: None
        c.stage_call = lambda d: {"run_id": "R-" + Path(str(d)).parent.name}
        return c

    def batch(self, target, proofs=("proved_global", "proved_global")):
        return {"sst": {"verdict": "cti", "target": target}, "gate": tm.GATE,
                "h-proof-h1": {"verdict": proofs[0]}, "h-proof-h2": {"verdict": proofs[1]}}

    def test_unpinned_start_and_kept_lead(self):
        c = self.cell()
        self.civ = dict(self.batch("rd"), p0=tm.PEND, retry=tm.RETRY_OPEN,
                        **{"child-sst": {"verdict": "cti", "target": "rd"}, "child-gate": tm.CGATE,
                           "child-h-proof-c1": {"verdict": "proved_global"}, "child-h-proof-c2": {"verdict": "proved_global"}})
        self.tools = {"final-shared": self.final(["h1", "h2", "c1", "c2"])}
        self.run_route(c)
        self.assertNotIn("--driving-property", self.cmd("start"))
        self.assertIsNone(c.switch)
        self.assertEqual([d["decision"] for d in c.record["companion"]["decisions"]], ["keep", "keep"])
        self.assertNotIn("target-switch", self.labels())
        self.assertIn("--driving rd", self.cmd("final-shared"))

    def test_retry_proves_lead_then_one_child_on_the_companion(self):
        c = self.cell()
        retry = {"run_id": "RT", "targets": {"rd": {"outcome": "proved_under_certified_h"}, "pc": {"outcome": "pending"}}}
        self.civ = dict(self.batch("rd"), p0=tm.PEND, retry=retry,
                        **{"child-sst": {"verdict": "cti", "target": "pc"}, "child-gate": tm.CGATE,
                           "child-h-proof-c1": {"verdict": "proved_global"}, "child-h-proof-c2": {"verdict": "proved_global"}})
        self.tools = {"final-shared": self.final(["h1", "h2", "c1", "c2"])}
        self.assertIsNone(self.run_route(c))
        self.assertEqual(c.switch["at"], "retry")
        self.assertEqual((c.switch["from"], c.switch["to"], c.target), ("rd", "pc", "pc"))
        self.assertIn("target-switch", self.labels())
        self.assertIn('"to": "pc"', self.cmd("target-switch"))
        turns = [x for x in self.calls if x[0] == "model"]
        self.assertEqual([(x[1], x[4]) for x in turns], [("h", ["rd"]), ("h2", ["pc"])])   # one extra-free child turn
        self.assertEqual(turns[0][2], turns[1][2])
        self.assertIn("--driving pc", self.cmd("final-shared"))

    def test_child_guard_does_not_fit_no_switch(self):
        c = self.cell()
        retry = {"run_id": "RT", "targets": {"rd": {"outcome": "proved_under_certified_h"}, "pc": {"outcome": "pending"}}}
        self.civ = dict(self.batch("rd"), p0=tm.PEND, retry=retry)
        self.tools = {"final-shared": self.final(["h1", "h2"])}
        with mock.patch.object(b2.B2Cell, "prefinal_left", return_value=150.0):
            self.run_route(c)
        self.assertIsNone(c.switch)
        self.assertTrue(c.record["companion"]["decisions"][-1]["decision"].startswith("skip"))
        self.assertNotIn("child-init", self.labels())

    def test_lead_proved_at_p0_locks_the_companion_first(self):
        c = self.cell()
        p0 = {"targets": {"rd": {"outcome": "proved"}, "pc": {"outcome": "pending"}}, "problems": []}
        self.civ = dict(self.batch("pc"), p0=p0, retry={"run_id": "RT", "targets": {
            "rd": {"outcome": "proved_under_certified_h"}, "pc": {"outcome": "proved_under_certified_h"}}})
        self.tools = {"final-shared": self.final(["h1", "h2"])}
        self.assertIsNone(self.run_route(c))
        self.assertEqual((c.switch["at"], c.target), ("p0", "pc"))
        self.assertEqual([x[4] for x in self.calls if x[0] == "model"], [["pc"]])
        self.assertEqual(c.record["pair"]["target"], "pc")
        self.assertEqual(sum(1 for d in c.record["companion"]["decisions"] if d["decision"].startswith("switch")), 1)

    def test_fork_grants_and_m2_first_query(self):
        c = self.cell()
        self.civ = dict(self.batch("rd", ("proved_global", "pending_global")), p0=tm.PEND)
        self.tools = {"bh-long-root-h2": {"status": "completed", "verdict": "proved_long"},
                      "final-bh": self.final(["h1", "h2"]), "final-m2": self.final(["h1"])}
        with mock.patch.object(b2.B2Cell, "prefinal_left", return_value=96.0):
            self.run_route(c)
        self.assertEqual(c.h_allow, 76)
        self.assertIn("--seconds 76", self.cmd("bh-long-root-h2"))
        bh = [g for g in c.record["grants"] if g["route"] == "bh"]
        self.assertTrue(bh and bh[0]["first_query_dispatched"])
        self.assertIn(("natural_modular", str(c.r / "root"), "rd", 76), self.calls)

    def test_m2_loop_stage_under_the_grant(self):
        seen = []
        fork = 553.83
        with mock.patch.object(b2.B2Cell, "stage", lambda s, label, module, args, *a, **k:
                               seen.append((label, list(args))) or {"status": "finished"}), \
                mock.patch.object(b2.B2Cell, "prefinal_left", return_value=94.2):
            for setup, dispatched in ((2.5, True), (19.9, True), (20.1, False), (25.0, False)):
                with self.subTest(setup=setup):
                    c = self.cell()
                    c.h_allow, c.pending_order, c.fork = 76, ["h2"], fork
                    c.t0 = time.monotonic() - (fork + setup)          # the branch clock after `setup` s of setup
                    c.stage("loop-init-h2", "civ.serv_bc_loop", ["init"], 1)
                    self.assertEqual(seen[-1][1][-2:], ["--goal-query-seconds", "76"])
                    out = c.stage("loop-h2-step1", "civ.serv_bc_loop", ["step"], 1)
                    self.assertEqual(out["status"] != "guard_stop", dispatched)
                    self.assertEqual(c.record["grants"][-1]["first_query_dispatched"], dispatched)

    def test_old_modes_unchanged(self):
        q = qb.QBCell(qb.build_args("eda-x", "xori", "qb-xori-1", cells=self.tmp.name), "xori")
        self.assertFalse(hasattr(q, "switch"))
        self.assertTrue(str(q.tools).endswith("native-budget/tools"))
        seen = []
        with mock.patch.object(b2.B2Cell, "stage", lambda s, label, module, args, *a, **k: seen.append(list(args))):
            q.stage("start", "civ.serv_hierarchy_native", ["start"], 1)
        self.assertEqual(seen[-1][-2:], ["--driving-property", "rd"])      # the old modes keep their native pin


class Wrapper(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(HERE / "tools"))
        fake = mock.MagicMock()
        fake.longh.read_pin = lambda cell, driving: {"target": json.loads((Path(cell) / "role-target.json")
                                                                          .read_text())["target"]} \
            if json.loads((Path(cell) / "role-target.json").read_text())["target"] == driving \
            else (_ for _ in ()).throw(ValueError("pin"))

        class Refused(Exception):
            def __init__(self, where, reason):
                super().__init__(f"{where}: {reason}")
        fake.fr.Refused = Refused
        self.Refused = Refused
        with mock.patch.dict(sys.modules, {"longc": fake}):
            sys.modules.pop("lcgc", None)
            import lcgc
        self.lcgc = lcgc
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cell = Path(self.tmp.name)
        (self.cell / "role-target.json").write_text(json.dumps({"target": "rd"}))

    def switch(self, at):
        (self.cell / "target-switch.json").write_text(json.dumps({"at": at, "from": "rd", "to": "pc", "t": 1.0}))

    def test_resolution(self):
        self.assertEqual(self.lcgc.drivings(self.cell, "rd"), ("rd", "rd"))
        self.assertEqual(self.lcgc.read_pin(self.cell, "rd")["target"], "rd")
        self.switch("retry")
        self.assertEqual(self.lcgc.drivings(self.cell, "pc"), ("rd", "pc"))
        self.assertEqual(self.lcgc.read_pin(self.cell, "pc")["switch"]["to"], "pc")
        for driving in ("rd",):
            with self.assertRaises(self.Refused):
                self.lcgc.drivings(self.cell, driving)
            with self.assertRaises(self.Refused):
                self.lcgc.read_pin(self.cell, driving)
        self.switch("p0")
        self.assertEqual(self.lcgc.drivings(self.cell, "pc"), ("pc", "pc"))
        (self.cell / "target-switch.json").write_text(json.dumps({"at": "later", "from": "rd", "to": "pc", "t": 1}))
        with self.assertRaises(self.Refused):
            self.lcgc.drivings(self.cell, "pc")


if __name__ == "__main__":
    unittest.main()
