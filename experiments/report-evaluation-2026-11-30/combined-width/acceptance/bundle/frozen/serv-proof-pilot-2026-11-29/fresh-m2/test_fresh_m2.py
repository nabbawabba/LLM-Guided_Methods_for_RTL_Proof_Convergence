"""Offline tests of the fresh M2 wrapper (no ssh, Jasper, model or civ import).

  python3 -B -m unittest discover -s serv-proof-pilot-2026-11-29/fresh-m2 -p test_fresh_m2.py -v
"""

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fresh_m2 as fm  # noqa: E402
import final_m2 as f2  # noqa: E402

fb, lc = fm.fb, fm.lc
P0 = {"targets": {"rd": {"outcome": "pending"}, "pc": {"outcome": "pending"}}, "problems": []}
GATE = {"rows": {"h1": {"eligible": True}, "h2": {"eligible": True}}}


class Pure(unittest.TestCase):
    def test_merge_keeps_gate_order_and_cap(self):
        self.assertEqual(f2.merge(["h2", "h1"], {"h1": 1}, {"h2": 1}, 2), ["h2", "h1"])
        self.assertEqual(f2.merge(["h1", "h2"], {}, {}, 2), [])
        self.assertEqual(f2.merge(["a", "b", "c"], {"a": 1, "c": 1}, {"b": 1}, 2), ["a", "b"])

    def test_server_arguments_fail_closed(self):
        base = ["run", "--ws", "/w", "--case", "add", "--server-cell", "/w/c", "--remaining", "300"]
        for extra in (["--expect", "h1", "--modular", "h2"], ["--expect-none", "--modular", "h1"], []):
            with self.assertRaises(SystemExit):
                f2.main(base + extra)

    def test_cell_ids_and_arm(self):
        with self.assertRaises(SystemExit):
            fm.build_args("eda-1", "add", "fresh-bh-add")
        a = fm.build_args("eda-1", "jalr", "fresh-m2-jalr", cells="/tmp/x")
        self.assertEqual((a.arm, a.budget, a.model_timeout, a.max_c_rounds, a.max_modular_goals, a.enable_capture,
                          a.server_area), ("M2", 900.0, 300.0, 2, 2, True, fb.AREA))

    def test_tool_set_and_restore(self):
        self.assertEqual(sorted(fm.TOOLS), ["extend_solve.py", "final_m2.py", "final_solve.py", "fixed_retry.py"])
        with tempfile.TemporaryDirectory() as tmp:
            c = fm.FreshM2Cell(fm.build_args("eda-x", "add", "fresh-m2-add", cells=tmp))
            c.local.mkdir(parents=True)
            seen = {}

            def ssh(label, shell, **k):
                seen["shell"] = shell
                return mock.Mock(returncode=1, stdout=b""), 0, 0
            c.ssh = ssh
            with self.assertRaises(lc.CellStop):
                c.check_tools()
            self.assertIn("tools/fresh-m2", seen["shell"])
            self.assertIn("final_m2.py", seen["shell"])
            self.assertNotIn("final_m2.py", fb.TOOLS)              # fresh_bh's tool set is restored


class Route(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.calls, self.payloads, self.modular = [], {}, None
        self.final = {"status": "completed", "launched": True, "native": {"run_id": "RF"},
                      "original": {"certificates": []},
                      "targets": {"rd": {"outcome": "pending"}, "pc": {"outcome": "pending"}}}

    def tearDown(self):
        self.tmp.cleanup()

    def cell(self):
        c = fm.FreshM2Cell(fm.build_args("eda-x", "add", "fresh-m2-add", cells=self.tmp.name))
        c.local.mkdir(parents=True, exist_ok=True)
        test = self

        def stage(label, module, args, timeout, stage_dir=None):
            test.calls.append((label, [str(a) for a in args]))
            out = test.payloads.get(label)
            if isinstance(out, lc.CellStop):
                raise out
            c.record["stages"][label] = {"rc": 0, "end_t": c.now(), "within_budget": True}
            return out

        def model_turn(label, request, purpose, targets, iteration, new):
            test.calls.append(("model", label))
            path = c.local / "h-response.json"
            path.write_text(json.dumps({"candidates": [{"id": "h1"}, {"id": "h2"}]}))
            return path, c.local / "h-model"

        def tool_call(label, args, timeout):
            test.calls.append((label, [str(a) for a in args]))
            t = time.monotonic()
            return 0, test.final, t, t + 1

        def natural_modular(eligible, job, root):
            test.calls.append(("natural_modular", c.deadline == c.prefinal))
            return test.modular(c, eligible) if test.modular else {}

        c.stage, c.model_turn, c.tool_call, c.natural_modular = stage, model_turn, tool_call, natural_modular
        c.fetch = c.stage_up = lambda *a, **k: None
        c.stage_call = lambda d: {"run_id": "RF"}
        return c

    def run_route(self, c):
        try:
            c.prefix_and_route()
        except lc.CellStop as stop:
            return stop.outcome
        return None

    def final_args(self):
        return next(a for l, a in self.calls if l == "final")

    def test_no_cti_is_plain_with_explicit_route(self):
        c = self.cell()
        self.payloads = {"p0": P0, "sst": {"verdict": "no_cti"}}
        self.run_route(c)
        self.assertEqual(c.record["modular_phase"]["outcome"], "no_natural_modular_entry")
        self.assertEqual(c.record["route"]["final_condition"], "plain")
        self.assertIn("--expect-none", self.final_args())

    def test_pending_h_certified_modularly_joins_the_direct_one(self):
        c = self.cell()
        self.payloads = {"p0": P0, "sst": {"verdict": "cti"}, "gate": GATE,
                         "h-proof-h1": {"verdict": "proved_global"}, "h-proof-h2": {"verdict": "pending_global"}}

        def modular(cell, eligible):
            cell.record["modular_entry"] = ["h2"]
            cell.record["modular"] = {"h2": {"certified": True, "outcome": "h_certified_by_decomposition"}}
            cell.after_step("loop-h2-step1", cell.prefinal + 10)       # past the mark, not past 900 s
            cell.record["stages"]["loop-h2-step1"] = {"rc": 0, "end_t": cell.now() + 600, "within_budget": False}
            return {"h2": "cert"}
        self.modular = modular
        self.final["original"]["certificates"] = [{"candidate_id": "h1"}, {"candidate_id": "h2"}]
        self.run_route(c)
        self.assertIn(("natural_modular", True), self.calls)          # learning ran under the pre-final mark
        self.assertEqual(c.deadline, c.t0 + 900.0)                     # and the real deadline came back
        self.assertEqual(self.final_args()[-6:], ["--expect", "h1", "--expect", "h2", "--modular", "h2"])
        self.assertEqual(c.record["route"]["final_set"], ["h1", "h2"])
        self.assertEqual(c.record["overruns"], [])                     # a pre-final overrun is not a 900 s one
        self.assertEqual(len(c.record["modular_phase"]["prefinal_overruns"]), 1)
        self.assertTrue(c.record["stages"]["loop-h2-step1"]["within_budget"])
        self.assertEqual(c.record["final"]["status"], "completed")

    def test_budget_stop_keeps_certified_and_goes_to_final(self):
        c = self.cell()
        self.payloads = {"p0": P0, "sst": {"verdict": "cti"}, "gate": GATE,
                         "h-proof-h1": {"verdict": "pending_global"}, "h-proof-h2": {"verdict": "pending_global"}}

        def modular(cell, eligible):
            cell.record["modular_entry"] = ["h1", "h2"]
            cell.record["modular"] = {"h1": {"certified": True}}
            raise lc.CellStop("budget_exhausted", before="loop:h2")
        self.modular = modular
        self.final["original"]["certificates"] = [{"candidate_id": "h1"}]
        self.run_route(c)
        self.assertEqual(c.record["modular_phase"]["outcome"], "pre_final_budget_exhausted")
        self.assertEqual(self.final_args()[-4:], ["--expect", "h1", "--modular", "h1"])

    def test_uncertified_loop_is_never_imported(self):
        c = self.cell()
        self.payloads = {"p0": P0, "sst": {"verdict": "cti"}, "gate": GATE,
                         "h-proof-h1": {"verdict": "pending_global"}, "h-proof-h2": {"verdict": "refuted_global"}}

        def modular(cell, eligible):
            cell.record["modular_entry"] = ["h1"]
            cell.record["modular"] = {"h1": {"outcome": "unresolved_c_rounds_exhausted"}}
            return {}
        self.modular = modular
        self.run_route(c)
        self.assertEqual(c.record["route"]["final_condition"], "plain")
        self.assertIn("--expect-none", self.final_args())
        self.assertNotIn("--modular", self.final_args())

    def test_transport_in_learning_stops_without_final_and_restores_deadline(self):
        c = self.cell()
        self.payloads = {"p0": P0, "sst": {"verdict": "cti"}, "gate": GATE,
                         "h-proof-h1": {"verdict": "pending_global"}, "h-proof-h2": {"verdict": "pending_global"}}

        def modular(cell, eligible):
            raise lc.CellStop("transport_uncertain", step="loop-h1-step1")
        self.modular = modular
        self.assertEqual(self.run_route(c), "transport_uncertain")
        self.assertEqual(c.deadline, c.t0 + 900.0)
        self.assertFalse(any(l == "final" for l, _ in self.calls))


if __name__ == "__main__":
    unittest.main()
