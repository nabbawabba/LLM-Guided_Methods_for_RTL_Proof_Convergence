#!/usr/bin/env python3
"""Offline tests of the Stage I global wrapper (no ssh, no Jasper, no model).

  python3 -B -m unittest discover -s <stage-i/tools-global> -p test_si.py -v
"""
import copy
import importlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("si", HERE / "si.py")
si = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(si)


class Capture(Exception):
    pass


class StageIGlobal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = si.load_json(si.ROSTER)
        cls.e, cls.cfg, cls.out, cls.portable, cls.Cell = si.bind("sw", cls.r, host="eda-4")
        cls.lc, cls.b2, cls.rp, cls.fb, cls.mg = (cls.portable.lc, cls.portable.b2, cls.portable.rp,
                                                  cls.portable.fb, cls.portable.mg)

    def cell(self):
        return self.Cell(si.build_args(self.portable, self.cfg, "sw", "plan-only", self.out), "sw", self.cfg, self.out)

    def patch(self, obj, name, value):
        old = getattr(obj, name)
        setattr(obj, name, value)
        self.addCleanup(setattr, obj, name, old)

    def test_roster_and_configs(self):
        self.assertEqual(si.roster_problems(self.r), [])
        for n in si.CASES:
            self.assertEqual(si.config_problems(self.r, n), [], n)
        self.assertEqual({self.r["cells"][c]["cell"] for c in si.CASES}, {f"ri-g-{c}-1" for c in si.CASES})
        r = copy.deepcopy(self.r)
        r["cells"]["add"]["server_area"] = r["cells"]["sw"]["server_area"]
        self.assertTrue(si.roster_problems(r))

    def test_clock_rebinding(self):
        self.assertEqual((self.fb.BUDGET, self.fb.MAX_FINAL, self.b2.RESERVE, self.mg.LEARNING_MARK),
                         (1800.0, 600, 500.0, 1300.0))
        self.assertEqual((self.mg.H_MAX, self.fb.SERVER_RESERVE, self.mg.FINAL_RESERVE), (300, 25.0, 25.0))
        est = self.fb.final_estimate
        self.assertEqual(est(1000.0), 600)
        self.assertEqual(est(500.0), 475)
        self.assertIsNone(est(54.0))
        self.assertEqual(self.mg.allowance(400.0, 1), 300)
        self.assertEqual(self.mg.allowance(200.0, 2), 80)

    def test_widths_and_pin_are_the_accepted_profile(self):
        self.assertEqual(si.cw.PIN, si.COMMIT)
        self.assertEqual(si.cw.WIDTH, 8)
        self.assertEqual(self.cfg["h_proof_jobs"], 8)
        c = self.cell()
        self.assertEqual(c.jobs, 8)                               # --h-proof-jobs 8 on root and child init
        self.assertEqual(c.record["combined_width"]["final_jobs"], 8)
        self.assertEqual(si.ps.accepted_problems(), [])
        self.assertEqual(self.cfg["host"], "eda-4")               # launch-time host
        self.assertEqual(c.a.host, "eda-4")

    def test_budget_and_learning_cutoff_in_a_cell(self):
        c = self.cell()
        self.assertEqual(c.a.budget, 1800.0)
        self.assertEqual(c.a.boundary, "rf_ram")
        seen = []

        def fake(cell, label, module, args, timeout, stage_dir=None):
            seen.append((label, [str(a) for a in args]))
            if label == "init":
                return {"out": "R", "h_proof_jobs": 8}
            if label == "p0":
                raise Capture((cell.deadline - cell.t0, cell.prefinal - cell.t0))
            return {}
        self.patch(self.b2.B2Cell, "stage", fake)
        c.ssh = lambda *a, **k: None
        with self.assertRaises(Capture) as cm:
            c.prefix_and_route()
        self.assertEqual(tuple(round(x, 6) for x in cm.exception.args[0]), (1800.0, 1300.0))
        start = dict(seen)["start"]
        self.assertEqual(start[start.index("--boundary") + 1], "rf_ram")
        self.assertEqual(start[start.index("--driving-property") + 1], "pc")
        init = dict(seen)["init"]
        self.assertEqual(init[init.index("--h-proof-jobs") + 1], "8")

    def test_loop_init_prev_and_first_query(self):
        seen = []

        def fake(cell, label, module, args, timeout, stage_dir=None):
            seen.append([str(a) for a in args])
            raise Capture(label)
        self.patch(self.b2.B2Cell, "stage", fake)
        c = self.cell()
        c.t0, c.fork, c.h_allow, c.pending_order = time.monotonic(), 0.0, 250, ["h_x"]
        with self.assertRaises(Capture):
            c.stage("loop-init-h_x", "civ.serv_bc_loop", ["init", "--enable-capture"], 10)
        self.assertIn("--enable-prev", seen[0])
        self.assertEqual(seen[0][seen[0].index("--goal-query-seconds") + 1], "250")
        with self.assertRaises(self.lc.CellStop):
            c.stage("loop-init-h_x", "civ.serv_bc_loop", ["init"], 10)

    def test_tool_routing(self):
        seen = []
        self.patch(self.rp.PairCell, "tool_call", lambda cell, label, args, t, tool="b2_final.py": seen.append(tool)
                   or (0, {}, 0.0, 0.0))
        c = self.cell()
        for tool in ("b2_final.py", "pair_final.py", "longc.py", "longh.py", "prem.py"):
            c.tool_call("x", [], 1, tool=tool)
        self.assertEqual(seen, ["bgci8.py", "bgci8.py", "lccw.py", "lccw.py", "pscw.py"])
        tools = self.portable.tools(self.out)
        for n, p in si.SERVER.items():
            self.assertEqual(Path(tools[n]).resolve(), p.resolve())

    def test_server_copies_differ_only_by_the_cap(self):
        acc = si.CW_DIR / "server" / "bgcw8.py"
        body = lambda t: t.split('"""', 2)[2].splitlines()  # noqa: E731
        a, b = body(acc.read_text()), body(si.SERVER["bgci8.py"].read_text())
        self.assertEqual([x for x in b if x not in a], ["    import sicap                                  # Stage I: final cap 600 (extend_solve + final_solve)",
                                                        "    sicap.apply()"])
        accp = (si.CW_DIR / "prospective-siblings" / "server" / "pscw.py").read_text()
        new = si.SERVER["pscw.py"].read_text()
        added = [x for x in new.split('"""', 2)[2].splitlines() if x not in accp.split('"""', 2)[2].splitlines()]
        self.assertTrue(all("sicap" in x or "final_cap" in x or "extend_solve" in x or "final_solve" in x
                            or "cap_want" in x or "Stage I" in x for x in added), added)
        self.assertEqual(len(added), 9)

    def test_sicap_on_fake_modules(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "extend_solve.py").write_text("MAX_SECONDS = 300\n")
            Path(d, "final_solve.py").write_text("import extend_solve as es\nMAX_SECONDS = es.MAX_SECONDS\n")
            for m in ("extend_solve", "final_solve", "sicap"):
                sys.modules.pop(m, None)
            sys.path[:0] = [d, str(HERE / "server")]
            try:
                import sicap
                self.assertEqual(sicap.apply(), 600)
                import extend_solve, final_solve
                self.assertEqual((extend_solve.MAX_SECONDS, final_solve.MAX_SECONDS), (600, 600))
                with self.assertRaises(SystemExit):              # a second binding is refused
                    sicap.apply()
            finally:
                sys.path[:2] = []
                for m in ("extend_solve", "final_solve", "sicap"):
                    sys.modules.pop(m, None)

    def test_gates(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "cells").mkdir()
            self.assertTrue(si.run_gate(out, "ri-g-sw-1"))
            (out / "preflight-20990101t000000.json").write_text(json.dumps({"outcome": "preflight_ok"}))
            self.assertEqual(si.run_gate(out, "ri-g-sw-1"), [])
            roots = out / "roots"
            (roots / "sw").mkdir(parents=True)
            si.claim(roots / "sw", {})
            self.assertTrue(si.dup_problems(self.r, "sw", "run", roots))
        with self.assertRaises(SystemExit):
            si.main(["run", "--root", "sw"])                      # --host is required at launch


if __name__ == "__main__":
    unittest.main()
