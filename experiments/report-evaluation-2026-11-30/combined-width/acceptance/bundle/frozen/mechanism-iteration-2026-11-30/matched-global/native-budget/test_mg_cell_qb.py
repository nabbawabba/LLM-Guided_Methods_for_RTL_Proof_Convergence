"""Offline tests of the QB controller change (no ssh, Jasper or model)."""
import sys, time, unittest
from pathlib import Path
from unittest import mock
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mg_cell_qb as qb  # noqa: E402

b2 = qb.mg.b2


class T(unittest.TestCase):
    def cell(self):
        c = qb.QBCell(qb.build_args("eda-x", "sw", "qb-sw-1", cells="/tmp/qbtest"), "sw")
        c.h_allow, c.t0 = 300, time.monotonic()
        return c

    def test_args_and_pin(self):
        a = qb.build_args("eda-x", "sw", "qb-sw-1", cells="/tmp/qbtest")
        self.assertEqual((a.cell, a.worktree, a.commit, a.server_area), ("qb-sw-1", qb.WORKTREE, qb.COMMIT, qb.AREA))
        c = qb.QBCell(a, "sw")
        self.assertTrue(str(c.tools).endswith("matched-global/native-budget/tools"))
        self.assertEqual(sorted(set(qb.TOOLS) - set(qb.mg.b2.TOOLS)), ["bgfq.py", "lcgq.py"])
        self.assertTrue(str(c.peer).endswith("peer-aaf5eb6"))
        with self.assertRaises(SystemExit):
            qb.build_args("eda-x", "sw", "mg-sw")

    def test_loop_init_carries_A_and_step1_needs_its_window(self):
        c, seen = self.cell(), []
        with mock.patch.object(b2.B2Cell, "stage", lambda s, label, module, args, *a, **k: seen.append((label, args))
                               or {"status": "finished", "outcome": "unresolved_no_usable_cex"}), \
                mock.patch.object(b2.B2Cell, "prefinal_left", return_value=400.0):
            c.stage("loop-init-h", "civ.serv_bc_loop", ["init"], 1)
            self.assertEqual(seen[0][1][-2:], ["--goal-query-seconds", "300"])
            c.stage("loop-h-step1", "civ.serv_bc_loop", ["step"], 1)
            self.assertEqual(seen[-1][0], "loop-h-step1")
        with mock.patch.object(b2.B2Cell, "stage", lambda *a, **k: {}), \
                mock.patch.object(b2.B2Cell, "prefinal_left", return_value=400.0):
            c.stage("loop-init-h2", "civ.serv_bc_loop", ["init"], 1)
            c.loop_end = time.monotonic() + 100                     # window partly used: the first query cannot fit
            self.assertEqual(c.stage("loop-h2-step1", "civ.serv_bc_loop", ["step"], 1)["status"], "guard_stop")


if __name__ == "__main__":
    unittest.main()
