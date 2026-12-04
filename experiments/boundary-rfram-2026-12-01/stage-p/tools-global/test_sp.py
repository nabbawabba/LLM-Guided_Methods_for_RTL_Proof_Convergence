#!/usr/bin/env python3
"""Offline tests of the Stage P global wrapper sp.py (no ssh, no Jasper, no model). Stage M test_sl.py with the
draw-numbered roots and two Stage P tests (prem.py fix re-derivation; bound_premises on the saved rm-g-sw-1 decision).

  python3 -B -m unittest discover -s <stage-p/tools-global> -p test_sp.py -v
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
_spec = importlib.util.spec_from_file_location("sl", HERE / "sp.py")
sl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sl)


class Capture(Exception):
    pass


class StageLGlobal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = sl.load_json(sl.ROSTER)
        cls.e, cls.cfg, cls.out, cls.portable, cls.Cell = sl.bind("sw-1", cls.r, host="eda-4")
        cls.lc, cls.b2, cls.rp, cls.fb, cls.mg = (cls.portable.lc, cls.portable.b2, cls.portable.rp,
                                                  cls.portable.fb, cls.portable.mg)

    def cell(self):
        return self.Cell(sl.build_args(self.portable, self.cfg, "sw", "plan-only", self.out), "sw", self.cfg, self.out)

    def patch(self, obj, name, value):
        old = getattr(obj, name)
        setattr(obj, name, value)
        self.addCleanup(setattr, obj, name, old)

    def test_roster_and_configs(self):
        self.assertEqual(sl.roster_problems(self.r), [])
        for n in sl.ROOT_NAMES:
            self.assertEqual(sl.config_problems(self.r, n), [], n)
        self.assertEqual(len(sl.ROOT_NAMES), 18)
        self.assertEqual({self.r["cells"][n]["cell"] for n in sl.ROOT_NAMES},
                         {f"rp-g-{c}-{d}" for c in sl.CASES for d in (1, 2, 3)})
        r = copy.deepcopy(self.r)
        r["cells"]["add-1"]["server_area"] = r["cells"]["sw-1"]["server_area"]
        self.assertTrue(sl.roster_problems(r))

    def test_clock_rebinding(self):
        self.assertEqual((self.fb.BUDGET, self.fb.MAX_FINAL, self.b2.RESERVE, self.mg.LEARNING_MARK),
                         (1800.0, 1800, 500.0, 1300.0))
        self.assertEqual((self.mg.H_MAX, self.fb.SERVER_RESERVE, self.mg.FINAL_RESERVE), (300, 25.0, 25.0))
        est = self.fb.final_estimate
        self.assertEqual(est(1000.0), 975)
        self.assertEqual(est(1500.0), 1475)
        self.assertEqual(est(500.0), 475)
        self.assertIsNone(est(54.0))
        self.assertEqual(self.mg.allowance(400.0, 1), 300)
        self.assertEqual(self.mg.allowance(200.0, 2), 80)

    def test_widths_and_pin_are_the_accepted_profile(self):
        self.assertEqual(sl.cw.PIN, sl.COMMIT)
        self.assertEqual(sl.cw.WIDTH, 8)
        self.assertEqual(self.cfg["h_proof_jobs"], 8)
        c = self.cell()
        self.assertEqual(c.jobs, 8)                               # --h-proof-jobs 8 on root and child init
        self.assertEqual(c.record["combined_width"]["final_jobs"], 8)
        self.assertEqual(sl.ps.accepted_problems(), [])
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
        self.assertEqual(seen, ["bgcl8.py", "bgcl8.py", "lccw.py", "lccw.py", "pscw.py"])
        tools = self.portable.tools(self.out)
        for n, p in sl.SERVER.items():
            self.assertEqual(Path(tools[n]).resolve(), p.resolve())

    def test_server_copies_differ_from_stage_i_only_as_declared(self):
        si_dir = sl.HERE.parents[1] / "stage-i" / "tools-global" / "server"
        body = lambda t: [x for x in t.split('"""', 2)[2].splitlines()]  # noqa: E731
        a, b = body((si_dir / "bgci8.py").read_text()), body(sl.SERVER["bgcl8.py"].read_text())
        added = [x for x in b if x not in a]
        self.assertTrue(added and all("detstamp" in x or "finish" in x or x.strip() in ("try:", "finally:")
                                      or "raise SystemExit(main())" in x for x in added), added)
        self.assertEqual([x for x in a if x not in b], ["    raise SystemExit(main())"])
        pa, pb = body((si_dir / "pscw.py").read_text()), body(sl.SERVER["pscw.py"].read_text())
        changed = [x for x in pb if x not in pa]
        self.assertTrue(all("detstamp" in x or "finish" in x or "1800" in x or x.strip() in ("try:", "finally:")
                            or "return prem.main(argv)" in x for x in changed), changed)
        ca, cb = (si_dir / "sicap.py").read_text(), sl.SERVER["sicap.py"].read_text()
        self.assertEqual([x for x in cb.split('"""', 2)[2].splitlines() if x not in ca.split('"""', 2)[2].splitlines()],
                         ["FROZEN_CAP, STAGE_I_CAP = 300, 1800       # Stage L: 1800 (name kept from the Stage I copy)"])

    def test_detstamp_and_readcell_determination(self):
        sys.path.insert(0, str(HERE / "server"))
        import detstamp
        spec = importlib.util.spec_from_file_location("readcell", HERE / "readcell.py")
        rc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rc)
        with tempfile.TemporaryDirectory() as d:
            ws, cell = Path(d) / "ws", Path(d) / "area" / "rm-g-sw-1"
            (cell / "final-shared" / "solve").mkdir(parents=True)
            script = cell / "final-shared" / "solve" / "script.tcl"
            script.write_text("x")
            self.assertIsNone(detstamp.start(["audit", "--ws", str(ws)], "final")())      # audit: no sidecar
            finish = detstamp.start(["run", "--ws", str(ws), "--server-cell", str(cell), "--branch", "shared"], "final")
            run = ws / "artifacts" / "runs" / "20991231T000000Z-x-final"
            (run / "jgproject").mkdir(parents=True)
            (run / "manifest.json").write_text(json.dumps({"script": str(script)}))
            log = run / "jgproject" / "jg.log"
            log.write_text('INFO (IPF036): Starting proof on task: "<embedded>", 2 properties\n')
            time.sleep(1.2)
            with log.open("a") as f:
                f.write('INFO (IPF057): 2.0.Hp: The property "testbench.checker_inst.o_rd_wdata_match" was proven '
                        'in 6.02 s.\n')
            time.sleep(1.2)
            finish()
            rows = [json.loads(x) for x in (cell.parent / "stamps" / "rm-g-sw-1-final-shared.jsonl").read_text().splitlines()]
            self.assertFalse(any(p.name == "stamps" for p in cell.iterdir()))                # nothing inside the cell
            det, meta = rc.determination(rows, 400.0)
            self.assertEqual(det["rd"]["verdict"], "proven")
            self.assertEqual(det["rd"]["engine"], "Hp")
            self.assertGreater(det["rd"]["case_clock_determined"], 400.0)
            self.assertLess(det["rd"]["case_clock_determined"], 410.0)
        sys.path.remove(str(HERE / "server"))

    def test_sicap_on_fake_modules(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "extend_solve.py").write_text("MAX_SECONDS = 300\n")
            Path(d, "final_solve.py").write_text("import extend_solve as es\nMAX_SECONDS = es.MAX_SECONDS\n")
            for m in ("extend_solve", "final_solve", "sicap"):
                sys.modules.pop(m, None)
            sys.path[:0] = [d, str(HERE / "server")]
            try:
                import sicap
                self.assertEqual(sicap.apply(), 1800)
                import extend_solve, final_solve
                self.assertEqual((extend_solve.MAX_SECONDS, final_solve.MAX_SECONDS), (1800, 1800))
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
            self.assertTrue(sl.run_gate(out, "rm-g-sw-1"))
            (out / "preflight-20990101t000000.json").write_text(json.dumps({"outcome": "preflight_ok"}))
            self.assertEqual(sl.run_gate(out, "rm-g-sw-1"), [])
            roots = out / "roots"
            (roots / "sw-1").mkdir(parents=True)
            sl.claim(roots / "sw-1", {})
            self.assertTrue(sl.dup_problems(self.r, "sw-1", "run", roots))
            self.assertEqual(sl.dup_problems(self.r, "sw-2", "run", roots), [])      # another draw is its own root
        with self.assertRaises(SystemExit):
            sl.main(["run", "--root", "sw-1"])                      # --host is required at launch


class StagePPremFix(unittest.TestCase):
    """The fork-step defect of Stage M rm-g-sw-1 and its one-line fix, on the saved decision (no ssh)."""
    SAVED = HERE.parents[1] / "stage-m" / "tools-global" / "roots" / "sw" / "client" / "cells" / "rm-g-sw-1"

    def bound(self, source):
        import ast
        tree = ast.parse(source)
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "bound_premises")

        class Refused(Exception):
            def __init__(self, where, reason):
                super().__init__(where, reason)
        derived = {k: v for k, v in json.loads((self.SAVED / "calls" / "051-premises.out").read_text()).items()
                   if k in ("admissible", "candidates", "excluded", "s_certified", "status")}
        ns = {"json": json, "Path": Path, "PREMISES": "premises.json", "fr": type("fr", (), {"Refused": Refused}),
              "derive_premises": lambda a, cands: dict(derived) if [c for c in cands] == ["h_pc_plus4_serial"]
              else {"wrong": cands}}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "prem.py", "exec"), ns)
        return ns["bound_premises"], derived

    def test_fix_is_exactly_one_line_of_the_accepted_copy(self):
        self.assertEqual(sl.prem_fix_problems(), [])
        a, b = sl.PREM_ACCEPTED.read_text().splitlines(), sl.SERVER["prem.py"].read_text().splitlines()
        self.assertEqual(len(a), len(b))
        self.assertEqual([i for i, (x, y) in enumerate(zip(a, b)) if x != y], [111])

    def test_saved_decision_keyerror_then_fixed(self):
        with tempfile.TemporaryDirectory() as d:
            for name, src in (("accepted", sl.PREM_ACCEPTED), ("fixed", sl.SERVER["prem.py"])):
                fn, derived = self.bound(src.read_text())
                # premises.json exactly as prem.py select writes it: {"derived": ..., "args": ...}
                Path(d, "premises.json").write_text(json.dumps({"derived": derived, "args": {"run": "child"}},
                                                               indent=1, sort_keys=True) + "\n")
                a = type("A", (), {"server_cell": d})
                if name == "accepted":
                    with self.assertRaises(KeyError) as cm:
                        fn(a)
                    self.assertEqual(cm.exception.args, ("candidates",))
                else:
                    self.assertEqual(fn(a)["admissible"], derived["admissible"])
                    self.assertEqual([p["assume"] for p in fn(a)["admissible"]], ["civ_sp_1", "civ_sp_2", "civ_sp_3"])


class StagePRepeat(unittest.TestCase):
    def test_roster_d4_adds_only_xori_4(self):
        spec = importlib.util.spec_from_file_location("sp_d4", HERE / "sp_d4.py")
        d4 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(d4)
        self.assertEqual(d4.roster_d4_problems(), [])
        self.assertEqual(d4.main(["verify", "--root", "xori-3"]), 2)
        self.assertNotIn("xori-4", sl.ROOT_NAMES)                        # sp.py itself unchanged


if __name__ == "__main__":
    unittest.main()
