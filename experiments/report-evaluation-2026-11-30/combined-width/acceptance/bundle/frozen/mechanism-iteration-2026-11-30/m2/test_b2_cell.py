"""Offline route tests of the B2 cell and its server-tool guards (no ssh, Jasper, model or civ import).

  python3 -B -m unittest discover -s mechanism-iteration-2026-11-30/m2 -p test_b2_cell.py -v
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
sys.path[:0] = [str(HERE), str(HERE / "tools")]
import b2_cell as b2  # noqa: E402
import b2_final  # noqa: E402
import longc  # noqa: E402

lc, fb = b2.lc, b2.fb
PEND = {"targets": {"rd": {"outcome": "pending"}, "pc": {"outcome": "pending"}}, "problems": []}
GATE = {"rows": {"h1": {"eligible": True}, "h2": {"eligible": True}}}
CGATE = {"rows": {"c1": {"eligible": True}, "c2": {"eligible": True}}}
RETRY_OPEN = {"run_id": "RT", "targets": {"rd": {"outcome": "pending"}, "pc": {"outcome": "pending"}}}


class Guards(unittest.TestCase):
    def test_tool_guards(self):
        base = ["run", "--ws", "/w", "--case", "bge", "--server-cell", "/w/c", "--driving", "pc", "--remaining", "300"]
        for extra in (["--branch", "bh", "--expect", "h1", "--expect-child", "c1", "--child-modular", "c1"],
                      ["--branch", "m2", "--expect", "h1", "--expect-child", "c1", "--child-long", "c1"],
                      ["--branch", "m2", "--expect", "h1", "--child-modular", "c1"],
                      ["--branch", "shared", "--expect-none", "--expect-child", "c1"]):
            with self.assertRaises(SystemExit):
                b2_final.main(base + extra)
        self.assertEqual(b2_final.fsv.AREA, longc.AREA)
        self.assertEqual(longc.out_dir("/c", "child", "x"), Path("/c/long-child-x"))
        self.assertEqual(longc.out_dir("/c", "root", "x"), Path("/c/long-x"))

    def test_ids_and_tools(self):
        with self.assertRaises(SystemExit):
            b2.build_args("eda-2", "bge", "pair-bge")
        a = b2.build_args("eda-2", "bge", "b2-bge", cells="/tmp/x")
        self.assertEqual((a.arm, a.budget, a.model_timeout, a.server_area), ("M2", 900.0, 300.0, b2.AREA))
        self.assertIn("b2_final.py", b2.TOOLS)
        self.assertIn("shim.py", b2.TOOLS)
        self.assertEqual(b2.build_args("eda-2", "xori", "b2-xori-rfram", boundary="rf_ram").boundary, "rf_ram")
        with self.assertRaises(SystemExit):
            b2.build_args("eda-2", "xori", "b2-xori", boundary="rf_ram")


class Route(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.calls, self.civ, self.tools, self.modular = [], {}, {}, None
        self.responses = [{"candidates": [{"id": "h1"}, {"id": "h2"}]}, {"candidates": [{"id": "c1"}, {"id": "c2"}]}]

    def tearDown(self):
        self.tmp.cleanup()

    def cell(self, case="bge"):
        c = b2.B2Cell(b2.build_args("eda-x", case, f"b2-{case}", cells=self.tmp.name), b2.rp.TARGET_MAP[case])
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

        def model_turn(label, request, purpose, targets, iteration, new):
            test.calls.append(("model", label, c.session, c.a.model_timeout))
            path = c.local / f"{label}-response.json"
            path.write_text(json.dumps(test.responses.pop(0)))
            return path, c.local / f"{label}-model"

        def natural_modular(eligible, job, root):
            test.calls.append(("natural_modular", str(root), c.session, dict(c.record["helpers"])))
            return test.modular(c) if test.modular else {}

        c.remote, c.model_turn, c.natural_modular = remote, model_turn, natural_modular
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

    def test_child_pending_runs_paired_child_branches(self):
        c = self.cell()
        self.civ = dict(self.first_batch(), **{
            "retry": RETRY_OPEN, "child-sst": {"verdict": "cti", "target": "pc"}, "child-gate": CGATE,
            "child-h-proof-c1": {"verdict": "proved_global"}, "child-h-proof-c2": {"verdict": "pending_global"}})

        def modular(cell):
            cell.record["modular_entry"] = ["c2"]
            cell.record["modular"] = {"c2": {"certified": True}}
            return {}
        self.modular = modular
        self.tools = {"bh-long-child-c2": {"status": "completed", "verdict": "proved_long", "run_id": "RL"},
                      "final-bh": self.final(["h1", "h2", "c1", "c2"]), "final-m2": self.final(["h1", "h2", "c1", "c2"])}
        self.assertIsNone(self.run_route(c))
        self.assertIn("--parent", self.cmd("child-init"))
        self.assertIn("shim.py --driving pc civ.serv_global sst", self.cmd("child-sst"))
        m = [x for x in self.calls if x[0] == "model"]
        self.assertEqual([x[1] for x in m], ["h", "h2"])
        self.assertNotEqual(m[0][2], m[1][2])                       # a new private session for the child batch
        self.assertEqual(c.record["b2"]["opportunity"], {"batch": 2, "pending": ["c2"]})
        self.assertIn("longc.py run", self.cmd("bh-long-child-c2"))
        self.assertIn("--run child", self.cmd("bh-long-child-c2"))
        bh, m2 = self.cmd("final-bh"), self.cmd("final-m2")
        self.assertIn("--expect h1 --expect h2 --expect-child c1 --expect-child c2 --child-long c2", bh)
        self.assertIn("--expect h1 --expect h2 --expect-child c1 --expect-child c2 --child-modular c2", m2)
        nm = next(x for x in self.calls if x[0] == "natural_modular")
        self.assertTrue(nm[1].endswith("/child"))
        self.assertEqual(nm[2], m[1][2])                             # C turns resume the child session
        self.assertEqual(set(nm[3]), {"c1", "c2"})
        self.assertEqual(set(c.record["helpers"]), {"h1", "h2"})     # the root helper record is restored
        self.assertEqual(c.record["pair"]["classification"], "paired_conditional")

    def test_first_batch_pending_pairs_on_root_without_child(self):
        c = self.cell()
        self.civ = self.first_batch(("proved_global", "pending_global"))
        self.tools = {"bh-long-root-h2": {"status": "completed", "verdict": "pending_long"},
                      "final-bh": self.final(["h1"]), "final-m2": self.final(["h1"])}
        self.run_route(c)
        self.assertNotIn("retry", self.labels())
        self.assertNotIn("child-init", self.labels())
        self.assertEqual(c.record["b2"]["opportunity"], {"batch": 1, "pending": ["h2"]})
        self.assertIn("--run root", self.cmd("bh-long-root-h2"))
        self.assertIn("--expect h1", self.cmd("final-m2"))

    def test_retry_closing_the_target_runs_one_shared_final(self):
        c = self.cell()
        self.civ = dict(self.first_batch(), retry={"run_id": "RT", "targets": {
            "rd": {"outcome": "pending"}, "pc": {"outcome": "proved_under_certified_h"}}})
        self.tools = {"final-shared": self.final(["h1", "h2"])}
        self.run_route(c)
        self.assertNotIn("child-init", self.labels())
        self.assertEqual(sorted(c.record["branches"]), ["shared"])
        self.assertIn("no_child:retry_proved_under_certified_h", c.record["pair"]["reason"])
        self.assertTrue(any(o["stage"] == "retry" for o in c.record["observations"]))

    def test_child_without_pending_is_a_shared_union_final(self):
        c = self.cell()
        self.civ = dict(self.first_batch(), **{
            "retry": RETRY_OPEN, "child-sst": {"verdict": "cti", "target": "pc"}, "child-gate": CGATE,
            "child-h-proof-c1": {"verdict": "proved_global"}, "child-h-proof-c2": {"verdict": "refuted_global"}})
        self.tools = {"final-shared": self.final(["h1", "h2", "c1"])}
        self.run_route(c)
        self.assertIn("--expect h1 --expect h2 --expect-child c1", self.cmd("final-shared"))
        self.assertEqual(c.record["pair"]["reason"], "no_naturally_pending_h:child_certified")
        self.assertEqual(c.record["b2"]["opportunity"], None)

    def test_child_witness_on_the_wrong_target_stops(self):
        c = self.cell()
        self.civ = dict(self.first_batch(), retry=RETRY_OPEN, **{"child-sst": {"verdict": "cti", "target": "rd"}})
        self.assertEqual(self.run_route(c), "witness_target_mismatch")
        self.assertFalse(any(l.startswith("final") for l in self.labels()))

    def test_child_skipped_without_time_and_plain_when_nothing_certified(self):
        c = self.cell()
        self.civ = dict(self.first_batch(), retry=RETRY_OPEN)
        self.tools = {"final-shared": self.final(["h1", "h2"])}
        with mock.patch.object(b2.B2Cell, "prefinal_left", return_value=150.0):
            self.run_route(c)
        self.assertEqual(c.record["b2"]["child"]["outcome"], "skipped_time")
        self.assertNotIn("--expect-child", self.cmd("final-shared"))
        self.calls = []
        c2 = self.cell()
        self.civ = self.first_batch(("refuted_global", "refuted_global"))
        self.tools = {"final-shared": self.final([])}
        self.run_route(c2)
        self.assertIn("--expect-none", self.cmd("final-shared"))
        self.assertNotIn("retry", self.labels())


if __name__ == "__main__":
    unittest.main()
