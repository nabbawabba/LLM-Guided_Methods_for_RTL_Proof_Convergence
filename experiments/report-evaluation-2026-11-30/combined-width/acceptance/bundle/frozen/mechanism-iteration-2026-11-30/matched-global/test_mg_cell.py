"""Offline route tests of the matched-global cell (no ssh, Jasper, model or civ import).

  python3 -B -m unittest discover -s mechanism-iteration-2026-11-30/matched-global -p test_mg_cell.py -v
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
sys.path.insert(0, str(HERE))
import mg_cell as mg  # noqa: E402

lc, b2 = mg.lc, mg.b2
PEND = {"targets": {"rd": {"outcome": "pending"}, "pc": {"outcome": "pending"}}, "problems": []}
GATE = {"rows": {"h1": {"eligible": True}, "h2": {"eligible": True}}}
CGATE = {"rows": {"c1": {"eligible": True}, "c2": {"eligible": True}}}
RETRY_OPEN = {"run_id": "RT", "targets": {"rd": {"outcome": "pending"}, "pc": {"outcome": "pending"}}}


class Route(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.calls, self.civ, self.tools, self.modular = [], {}, {}, None
        self.responses = [{"candidates": [{"id": "h1"}, {"id": "h2"}]}, {"candidates": [{"id": "c1"}, {"id": "c2"}]}]

    def tearDown(self):
        self.tmp.cleanup()

    def cell(self, case="jalr"):
        c = mg.MGCell(mg.build_args("eda-x", case, f"mg-{case}", cells=self.tmp.name), case)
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
            test.calls.append(("model", label, self_.session, new, self_.a.model_timeout))
            path = self_.local / f"{label}-response.json"
            path.write_text(json.dumps(test.responses.pop(0)))
            return path, self_.local / f"{label}-model"

        def natural_modular(eligible, job, root):
            test.calls.append(("natural_modular", str(root), c.session, c.h_allow))
            return test.modular(c) if test.modular else {}

        p = mock.patch.object(lc.Cell, "model_turn", base_turn)
        p.start()
        self.addCleanup(p.stop)
        c.remote, c.natural_modular = remote, natural_modular
        c.ssh = lambda label, shell, **k: (test.calls.append((label, shell)) or (mock.Mock(returncode=0, stdout=b""), 0, 0))
        c.fetch = c.stage_up = lambda *a, **k: None
        c.stage_call = lambda d: {"run_id": "R-" + Path(str(d)).parent.name}
        return c

    def final(self, ids):
        return {"status": "completed", "launched": True, "native": {"run_id": "RF"},
                "original": {"certificates": [{"candidate_id": i} for i in ids]},
                "targets": {"rd": {"outcome": "pending", "time": "1"}, "pc": {"outcome": "pending", "time": "2"}}}

    def run_route(self, c):
        try:
            c.prefix_and_route()
        except lc.CellStop as stop:
            return stop.outcome
        return None

    def cmd(self, label):
        return next(x[1] for x in self.calls if x[0] == label)

    def labels(self):
        return [x[0] for x in self.calls]

    def first_batch(self, proofs=("proved_global", "proved_global")):
        return {"p0": PEND, "sst": {"verdict": "cti", "target": "pc"}, "gate": GATE,
                "h-proof-h1": {"verdict": proofs[0]}, "h-proof-h2": {"verdict": proofs[1]}}

    def test_source_pin_native_driving_and_clock(self):
        c = self.cell()
        self.civ = dict(self.first_batch(), retry={"run_id": "RT", "targets": {
            "rd": {"outcome": "pending"}, "pc": {"outcome": "proved_under_certified_h"}}})
        self.tools = {"final-shared": self.final(["h1", "h2"])}
        self.run_route(c)
        start = self.cmd("start")
        self.assertIn("python3 -B -m civ.serv_hierarchy_native start", start)
        self.assertTrue(start.endswith("--driving-property pc"))
        self.assertFalse(any("shim" in str(x[1]) for x in self.calls if isinstance(x[1], str)))
        self.assertIn("--helper-objective strengthen", self.cmd("init"))
        self.assertAlmostEqual(c.prefinal - c.t0, 650.0, places=6)
        fin = self.cmd("final-shared")
        self.assertIn("bgf.py run", fin)
        self.assertIn("--reserve 25.0", fin)
        self.assertEqual((c.a.worktree, c.a.commit), (mg.WORKTREE, mg.COMMIT))

    def test_child_is_sst3_and_resumes_the_case_session(self):
        c = self.cell()
        self.civ = dict(self.first_batch(), **{
            "retry": RETRY_OPEN, "child-sst": {"verdict": "cti", "target": "pc"}, "child-gate": CGATE,
            "child-h-proof-c1": {"verdict": "proved_global"}, "child-h-proof-c2": {"verdict": "refuted_global"}})
        self.tools = {"final-shared": self.final(["h1", "h2", "c1"])}
        self.run_route(c)
        self.assertTrue(self.cmd("child-init").endswith("--sst-depth 3"))
        m = [x for x in self.calls if x[0] == "model"]
        self.assertEqual([x[1] for x in m], ["h", "h2"])
        self.assertEqual(m[0][2], m[1][2])                       # one case session
        self.assertEqual((m[0][3], m[1][3]), (True, False))      # created, then resumed
        self.assertEqual(c.child_session, c.case_session)

    def test_pending_h_gets_one_allowance_for_both_branches(self):
        c = self.cell()
        self.civ = self.first_batch(("proved_global", "pending_global"))
        self.tools = {"bh-long-root-h2": {"status": "completed", "verdict": "pending_long"},
                      "final-bh": self.final(["h1"]), "final-m2": self.final(["h1"])}
        with mock.patch.object(b2.B2Cell, "prefinal_left", return_value=400.0):
            self.run_route(c)
        self.assertEqual(c.record["h_continuation"]["allowance"], 300)
        self.assertIn("--seconds 300", self.cmd("bh-long-root-h2"))
        nm = next(x for x in self.calls if x[0] == "natural_modular")
        self.assertEqual(nm[3], 300)
        self.assertNotIn("retry", self.labels())                 # mixed batch: fork first, no common retry

    def test_no_window_beyond_60s_skips_both_identically(self):
        c = self.cell()
        self.civ = self.first_batch(("proved_global", "pending_global"))
        self.tools = {"final-shared": self.final(["h1"])}
        with mock.patch.object(b2.B2Cell, "prefinal_left", return_value=80.0):
            self.run_route(c)
        self.assertIsNone(c.record["h_continuation"]["allowance"])
        self.assertEqual(sorted(c.record["branches"]), ["shared"])
        self.assertFalse(any(l.startswith("bh-long") for l in self.labels()))
        self.assertNotIn("natural_modular", self.labels())
        self.assertIn("h_window_not_beyond_60s:root", c.record["pair"]["reason"])

    def test_two_pending_split_and_guarded_bh(self):
        self.assertEqual(mg.allowance(400.0, 2), 180)
        self.assertIsNone(mg.allowance(160.0, 2))
        c = self.cell()
        c.h_allow, c.t0 = 180, time.monotonic()
        c.record["branches"]["bh"] = {}
        self.tools = {"bh-long-root-h1": {"status": "completed", "verdict": "proved_long"}}
        with mock.patch.object(b2.B2Cell, "prefinal_left", side_effect=[400.0, 150.0]):
            chosen, extra = c.bh_long("root", ["h1", "h2"], [], ["h1", "h2"], [])
        self.assertEqual(chosen, ["h1"])
        self.assertEqual(c.record["branches"]["bh"]["long_runs"]["h2"]["status"], "guard_skipped")

    def test_m2_loop_window_guards(self):
        c = self.cell()
        c.h_allow, c.t0 = 100, time.monotonic()
        seen = []
        with mock.patch.object(b2.B2Cell, "stage", lambda self_, label, *a, **k: seen.append(label) or
                               {"status": "awaiting_response", "kind": "contract"}), \
                mock.patch.object(b2.B2Cell, "prefinal_left", return_value=500.0):
            c.stage("loop-init-h2", "civ.serv_bc_loop", ["init"], 1)
            out = c.stage("loop-h2-step1", "civ.serv_bc_loop", ["step"], 1)     # 120 s window: fits, C turn does not
            self.assertEqual(out["status"], "guard_stop_before_c_turn")
            out = c.stage("loop-h2-step2", "civ.serv_bc_loop", ["step", "--response", "x"], 1)
            self.assertEqual(out["status"], "guard_stop")
        self.assertEqual(seen, ["loop-init-h2", "loop-h2-step1"])
        with mock.patch.object(b2.B2Cell, "stage", lambda self_, label, *a, **k: seen.append(label) or {}), \
                mock.patch.object(b2.B2Cell, "prefinal_left", return_value=90.0):
            c.stage("loop-init-h3", "civ.serv_bc_loop", ["init"], 1)            # A + 20 does not fit: as BH
            self.assertEqual(c.stage("loop-h3-step1", "civ.serv_bc_loop", ["step"], 1)["status"], "guard_stop")
        self.assertEqual(len(c.record["m2_guard_stops"]), 4)

    def test_final_rule(self):
        self.assertEqual(mg.fb.final_estimate(400.0), 300)
        self.assertEqual(mg.fb.final_estimate(250.0), 225)
        self.assertEqual(mg.fb.final_estimate(55.0), 30)
        self.assertIsNone(mg.fb.final_estimate(54.9))


if __name__ == "__main__":
    unittest.main()
