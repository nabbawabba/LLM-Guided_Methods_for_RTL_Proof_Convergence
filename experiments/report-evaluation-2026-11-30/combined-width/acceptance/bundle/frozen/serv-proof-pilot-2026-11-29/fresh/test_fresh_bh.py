"""Offline tests of the fresh BH driver and final-solve selection (no ssh, Jasper, model or civ import).

  cd serv-proof-pilot-2026-11-29 && python3 -B -m unittest fresh/test_fresh_bh.py -v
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
import fresh_bh as fb  # noqa: E402
import final_solve as fs  # noqa: E402

lc, fc = fb.lc, fb.fc
P0_PENDING = {"targets": {"rd": {"outcome": "pending"}, "pc": {"outcome": "pending"}}, "problems": []}


class Pure(unittest.TestCase):
    def test_final_estimate(self):
        self.assertEqual(fb.final_estimate(500.0), 300)
        self.assertEqual(fb.final_estimate(200.0), 170)
        self.assertEqual(fb.final_estimate(31.0), 1)
        self.assertIsNone(fb.final_estimate(30.5))
        self.assertIsNone(fb.final_estimate(None))
        self.assertEqual(fb.FINAL_RESERVE, 345.0)

    def test_select_is_eligible_natural_60s_proved_in_gate_order(self):
        ok = {"verdict": "proved_global", "policy": {"prove_seconds": 60}}
        rows = {"a": {"eligible": True}, "b": {"eligible": True}, "c": {"eligible": False}}
        self.assertEqual(fs.select(rows, ["b", "a", "c"], {"a": ok, "b": ok, "c": ok}, 2), ["b", "a"])
        self.assertEqual(fs.select(rows, ["a", "b"], {"a": dict(ok, route="trigger_control_short_h_budget"),
                                                      "b": dict(ok, policy={"prove_seconds": 30})}, 2), [])
        self.assertEqual(fs.select(rows, ["a", "b"], {"a": {"verdict": "pending_global"}, "b": None}, 2), [])
        self.assertEqual(fs.select({}, [], {}, 2), [])

    def test_six_cases_and_pilot_area(self):
        self.assertEqual(sorted(fs.CASES), ["add", "bge", "jalr", "srai", "sw", "xori"])
        self.assertEqual(set(fs.fr.CASES) >= set(fs.CASES), True)
        self.assertEqual(fb.AREA, fs.AREA)

    def test_cell_ids(self):
        with self.assertRaises(SystemExit):
            fb.build_args("eda-1", "add", "ext-bh-add")
        with self.assertRaises(SystemExit):
            fb.main(["--host", "eda-1", "--case", "add", "--cell", "fresh-bh-add", "--sst-depth", "4"])
        with self.assertRaises(SystemExit):
            fb.main(["--host", "eda-1", "--case", "add", "--cell", "fresh-sst4-bh-add"])
        a = fb.build_args("eda-1", "xori", "fresh-bh-xori", cells="/tmp/x")
        self.assertEqual((a.arm, a.budget, a.model_timeout, a.server_area, a.helper_objective),
                         ("BH", 900.0, 300.0, fb.AREA, "strengthen"))


class Route(unittest.TestCase):
    """prefix_and_route with scripted stages; every ssh/model/tool call is replaced."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.calls, self.payloads, self.final_payload = [], {}, None
        self.response = {"candidates": [{"id": "h1"}, {"id": "h2"}]}

    def tearDown(self):
        self.tmp.cleanup()

    def cell(self, depth=2, case="add"):
        c = fb.FreshCell(fb.build_args("eda-x", case, "fresh-sst4-bh-add" if depth == 4 else "fresh-bh-add",
                                       cells=self.tmp.name), depth)
        c.local.mkdir(parents=True, exist_ok=True)         # several scripted cells may share an id here
        test = self

        def stage(label, module, args, timeout, stage_dir=None):
            test.calls.append((label, [str(a) for a in args]))
            hook = test.payloads.get(label)
            out = hook(c) if callable(hook) else hook
            if isinstance(out, lc.CellStop):
                raise out
            c.record["stages"][label] = {"rc": 0, "end_t": c.now(), "within_budget": True}
            return out

        def model_turn(label, request, purpose, targets, iteration, new):
            test.calls.append(("model", c.a.model_timeout))
            if isinstance(test.response, lc.CellStop):
                raise test.response
            path = c.local / "h-response.json"
            path.write_text(json.dumps(test.response))
            return path, c.local / "h-model"

        def tool_call(label, args, timeout):
            test.calls.append((label, [str(a) for a in args]))
            t = time.monotonic()
            return 0, test.final_payload, t, t + 1

        c.stage, c.model_turn, c.tool_call = stage, model_turn, tool_call
        c.fetch = c.stage_up = lambda *a, **k: None
        c.stage_call = lambda d: {"run_id": "RF"}
        return c

    def server(self, ids=(), rd="pending", pc="pending"):
        self.final_payload = {"status": "completed", "launched": True, "prove_limit_seconds": 300,
                              "original": {"certificates": [{"candidate_id": i} for i in ids]}, "native": {"run_id": "RF"},
                              "targets": {"rd": {"outcome": rd, "time": "1.0"}, "pc": {"outcome": pc, "time": "2.0"}}}

    def labels(self):
        return [c[0] for c in self.calls]

    def final_args(self):
        return next(a for l, a in self.calls if l == "final")

    def run_route(self, c):
        try:
            c.prefix_and_route()
        except lc.CellStop as stop:
            return stop.outcome
        return None

    def test_no_cti_runs_the_plain_final(self):
        c = self.cell()
        self.payloads = {"p0": P0_PENDING, "sst": {"verdict": "no_cti"}}
        self.server(rd="proved")
        self.assertIsNone(self.run_route(c))
        self.assertEqual(c.record["helper_phase"]["outcome"], "no_usable_cti")
        self.assertIn("--expect-none", self.final_args())
        self.assertNotIn("retry", self.labels())
        self.assertEqual(c.record["final"]["status"], "completed")
        self.assertEqual(c.record["targets"]["rd"]["stage"], "final")

    def test_empty_batch_skips_the_gate(self):
        c = self.cell()
        self.payloads = {"p0": P0_PENDING, "sst": {"verdict": "cti"}}
        self.response = {"candidates": []}
        self.server()
        self.run_route(c)
        self.assertEqual(c.record["helper_phase"]["outcome"], "empty_batch")
        self.assertNotIn("gate", self.labels())
        self.assertIn("--expect-none", self.final_args())

    def test_gate_no_admitted_is_plain_but_other_refusals_stop(self):
        c = self.cell()
        self.payloads = {"p0": P0_PENDING, "sst": {"verdict": "cti"},
                         "gate": lc.CellStop("stage_refused:gate", stderr="GlobalRefused: No admitted helper: nothing")}
        self.server()
        self.run_route(c)
        self.assertEqual(c.record["helper_phase"]["outcome"], "no_admitted_helper")
        self.calls = []
        c2 = self.cell()
        self.payloads["gate"] = lc.CellStop("stage_refused:gate", stderr="provenance differs")
        self.assertEqual(self.run_route(c2), "stage_refused:gate")
        self.assertNotIn("final", self.labels())

    def test_certified_subset_and_credit(self):
        c = self.cell()
        self.payloads = {"p0": P0_PENDING, "sst": {"verdict": "cti"},
                         "gate": {"rows": {"h1": {"eligible": True}, "h2": {"eligible": True}}},
                         "h-proof-h1": {"verdict": "proved_global"}, "h-proof-h2": {"verdict": "pending_global"}}
        self.server(ids=["h1"], rd="proved_under_certified_h", pc="proved_under_certified_h")
        self.run_route(c)
        self.assertEqual(c.record["helper_phase"]["outcome"], "certified")
        self.assertEqual(self.final_args()[-2:], ["--expect", "h1"])
        self.assertEqual(c.record["final"]["condition"], "certified")
        self.assertEqual({o["stage"] for o in c.record["observations"]}, {"p0", "final"})
        self.assertLessEqual(self.calls[[l for l, _ in self.calls].index("model")][1], 300)

    def test_prefinal_mark_stops_further_h_proofs_and_keeps_proved(self):
        c = self.cell()

        def first(cell):
            cell.prefinal = time.monotonic() - 1               # the pre-final mark passes during this proof
            return {"verdict": "proved_global"}
        self.payloads = {"p0": P0_PENDING, "sst": {"verdict": "cti"},
                         "gate": {"rows": {"h1": {"eligible": True}, "h2": {"eligible": True}}}, "h-proof-h1": first}
        self.server(ids=["h1"])
        self.run_route(c)
        self.assertNotIn("h-proof-h2", self.labels())
        self.assertEqual(c.record["helper_phase"]["outcome"], "pre_final_budget_exhausted")
        self.assertEqual(c.record["helper_phase"]["proved"], ["h1"])
        self.assertEqual(self.final_args()[-2:], ["--expect", "h1"])

    def test_model_failure_is_recorded_and_plain(self):
        c = self.cell()
        self.payloads = {"p0": P0_PENDING, "sst": {"verdict": "cti"}}
        self.response = lc.CellStop("model_turn_failed", turn="h", rc="local_hard_timeout")
        self.server()
        self.run_route(c)
        self.assertEqual(c.record["helper_phase"]["outcome"], "model_turn_failed")
        self.assertEqual(c.a.model_timeout, 300.0)            # the cap is restored
        self.assertIn("--expect-none", self.final_args())

    def test_p0_terminal_outcomes_launch_no_final(self):
        for p0, want in (({"targets": {"rd": {"outcome": "proved"}, "pc": {"outcome": "proved"}}, "problems": []},
                          "natural_completion_p0"),
                         ({"targets": {"rd": {"outcome": "original_violation"}, "pc": {"outcome": "pending"}},
                           "problems": []}, "original_violation_in_p0"),
                         (dict(P0_PENDING, problems=["x"]), "p0_problems")):
            self.calls = []
            self.payloads = {"p0": p0}
            self.assertEqual(self.run_route(self.cell()), want)
            self.assertNotIn("final", self.labels())

    def test_transport_stop_launches_no_final(self):
        c = self.cell()
        self.payloads = {"p0": P0_PENDING, "sst": lc.CellStop("transport_uncertain", step="sst")}
        self.assertEqual(self.run_route(c), "transport_uncertain")
        self.assertNotIn("final", self.labels())

    def test_sst_depth_flag_only_for_depth_four(self):
        for depth, want in ((2, False), (4, True)):
            self.calls = []
            self.payloads = {"p0": P0_PENDING, "sst": {"verdict": "no_cti"}}
            self.server()
            self.run_route(self.cell(depth))
            init = next(a for l, a in self.calls if l == "init")
            self.assertEqual("--sst-depth" in init, want)
            self.assertIn("strengthen", init)

    def test_foreign_certificates_and_late_final_get_no_credit(self):
        c = self.cell()
        self.payloads = {"p0": P0_PENDING, "sst": {"verdict": "no_cti"}}
        self.server(ids=["hx"], rd="proved")
        self.run_route(c)
        self.assertEqual(c.record["final"]["status"], "refused")
        self.assertFalse(any(o["stage"] == "final" for o in c.record["observations"]))
        self.calls = []
        c2 = self.cell()
        self.server(rd="proved")
        c2.tool_call = lambda label, args, timeout: (0, self.final_payload, time.monotonic(), c2.deadline + 5)
        self.run_route(c2)
        late = [o for o in c2.record["observations"] if o["stage"] == "final"]
        self.assertTrue(late and not any(o["within_budget"] for o in late))
        self.assertFalse((c2.record["targets"].get("rd") or {}).get("credited"))

    def test_insufficient_time_launches_nothing(self):
        c = self.cell()
        self.payloads = {"p0": P0_PENDING, "sst": {"verdict": "no_cti"}}
        with mock.patch.object(fb.FreshCell, "remaining", return_value=20.0):
            self.run_route(c)
        self.assertEqual(c.record["final"]["status"], "insufficient_time")
        self.assertNotIn("final", self.labels())


class Preflight(unittest.TestCase):
    def test_tool_hash_mismatch_and_depth_support(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = fb.FreshCell(fb.build_args("eda-x", "add", "fresh-sst4-bh-add", cells=tmp), 4)
            c.local.mkdir(parents=True)
            proc = mock.Mock(returncode=0, stdout=b"0000  final_solve.py\n")
            c.ssh = lambda *a, **k: (proc, 0, 0)
            with self.assertRaises(lc.CellStop) as e:
                c.check_tools()
            self.assertEqual(e.exception.outcome, "preflight_tool_mismatch")
            proc.stdout = json.dumps({"depths": [2, 3, 4, 5, 6], "default": 2, "init_param": True,
                                      "cli_flag": True}).encode()
            c.check_depth()
            proc.stdout = json.dumps({"depths": [2], "default": 2, "init_param": False, "cli_flag": False}).encode()
            with self.assertRaises(lc.CellStop) as e:
                c.check_depth()
            self.assertEqual(e.exception.outcome, "preflight_sst_depth_unsupported")


if __name__ == "__main__":
    unittest.main()
