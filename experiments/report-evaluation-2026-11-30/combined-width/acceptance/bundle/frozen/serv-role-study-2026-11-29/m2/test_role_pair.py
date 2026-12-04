"""Offline tests of the paired BH/M2 role-study driver and its server-tool guards (no ssh, Jasper, model, civ).

  python3 -B -m unittest discover -s serv-role-study-2026-11-29/m2 -p test_role_pair.py -v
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
import role_pair as rp  # noqa: E402
import shim  # noqa: E402
import pair_final  # noqa: E402
import longh  # noqa: E402

lc, fb, fc = rp.lc, rp.fb, rp.fc
PEND = {"targets": {"rd": {"outcome": "pending"}, "pc": {"outcome": "pending"}}, "problems": []}
GATE = {"rows": {"h1": {"eligible": True}, "h2": {"eligible": True}}}


class Guards(unittest.TestCase):
    def test_shim_prefix_and_usage(self):
        self.assertIn("DRIVING_ORDER = ('pc',)", shim.prefix("pc"))
        with self.assertRaises(ValueError):
            shim.prefix("x")
        self.assertEqual(shim.main(["--driving", "pc"]), 2)
        self.assertEqual(shim.main(["--driving", "xx", "civ.serv_global"]), 2)

    def test_server_argument_guards(self):
        base = ["run", "--ws", "/w", "--case", "bge", "--server-cell", "/w/c", "--driving", "pc", "--remaining", "300"]
        for extra in (["--branch", "bh", "--expect", "h1", "--modular", "h1"],
                      ["--branch", "m2", "--expect", "h1", "--long", "h1"],
                      ["--branch", "shared", "--expect", "h1", "--long", "h1"],
                      ["--branch", "bh", "--expect", "h1", "--long", "h2"],
                      ["--branch", "bh"]):
            with self.assertRaises(SystemExit):
                pair_final.main(base + extra)
        with self.assertRaises(SystemExit):
            longh.main(["run", "--ws", "/w", "--case", "bge", "--server-cell", "/w/c", "--driving", "pc", "--candidate", "h"])
        self.assertEqual(pair_final.fsv.AREA, longh.AREA)

    def test_ids_map_and_tools(self):
        self.assertEqual(rp.TARGET_MAP, {"add": "rd", "xori": "rd", "srai": "rd", "bge": "pc", "jalr": "pc", "sw": "pc"})
        with self.assertRaises(SystemExit):
            rp.build_args("eda-1", "bge", "pair-jalr")
        with self.assertRaises(SystemExit):
            rp.build_args("eda-1", "bge", "fresh-m2-bge")
        a = rp.build_args("eda-1", "bge", "pair-bge", cells="/tmp/x")
        self.assertEqual((a.arm, a.budget, a.model_timeout, a.max_c_rounds, a.max_modular_goals, a.server_area),
                         ("M2", 900.0, 300.0, 2, 2, rp.AREA))
        self.assertEqual(sorted(rp.TOOLS), ["extend_solve.py", "final_m2.py", "final_solve.py", "fixed_retry.py",
                                            "longh.py", "pair_final.py", "shim.py"])


class Route(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.calls, self.civ, self.tools = [], {}, {}
        self.response = {"candidates": [{"id": "h1"}, {"id": "h2"}]}
        self.modular = None

    def tearDown(self):
        self.tmp.cleanup()

    def cell(self, case="bge"):
        c = rp.PairCell(rp.build_args("eda-x", case, f"pair-{case}", cells=self.tmp.name), rp.TARGET_MAP[case])
        c.local.mkdir(parents=True, exist_ok=True)
        test = self

        def remote(label, command, timeout):                 # below civ() and tool_call(): the shim command lines
            test.calls.append((label, command))
            t = time.monotonic()
            for key, out in list(test.tools.items()) + list(test.civ.items()):
                if label == key:
                    if isinstance(out, lc.CellStop):
                        raise out
                    payload = out(c) if callable(out) else out
                    return 0, payload, "", t, t + 0.01
            return 0, None, "", t, t + 0.01

        def model_turn(label, request, purpose, targets, iteration, new):
            test.calls.append(("model", targets))
            path = c.local / "h-response.json"
            path.write_text(json.dumps(test.response))
            return path, c.local / "h-model"

        def natural_modular(eligible, job, root):
            test.calls.append(("natural_modular", round(c.now(), 1), c.deadline == c.prefinal))
            return test.modular(c) if test.modular else {}

        c.remote, c.model_turn, c.natural_modular = remote, model_turn, natural_modular
        c.ssh = lambda label, shell, **k: (test.calls.append((label, shell)) or (mock.Mock(returncode=0, stdout=b""), 0, 0))
        c.fetch = c.stage_up = lambda *a, **k: None
        c.stage_call = lambda d: {"run_id": "R-" + Path(str(d)).parent.name}
        return c

    def final(self, ids, rd="pending", pc="pending"):
        return {"status": "completed", "launched": True, "native": {"run_id": "RF"}, "witness_target": "pc",
                "original": {"certificates": [{"candidate_id": i} for i in ids]},
                "targets": {"rd": {"outcome": rd, "time": "1"}, "pc": {"outcome": pc, "time": "2"}}}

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

    def test_paired_bge_pc(self):
        c = self.cell("bge")
        self.civ = {"p0": PEND, "sst": {"verdict": "cti", "target": "pc"}, "gate": GATE,
                    "h-proof-h1": {"verdict": "proved_global"}, "h-proof-h2": {"verdict": "pending_global"}}

        def modular(cell):
            cell.record["modular_entry"] = ["h2"]
            cell.record["modular"] = {"h2": {"certified": True, "outcome": "h_certified_by_decomposition"}}
            return {}
        self.modular = modular
        self.tools = {"bh-long-h2": {"status": "completed", "verdict": "proved_long", "run_id": "RL", "native": {}},
                      "final-bh": self.final(["h1", "h2"], pc="proved_under_certified_h"),
                      "final-m2": self.final(["h1", "h2"])}
        self.assertIsNone(self.run_route(c))
        self.assertIn("shim.py --driving pc civ.serv_global sst", self.cmd("sst"))
        self.assertIn("role-target.json", self.cmd("pin"))
        self.assertIn(("model", ["pc"]), self.calls)
        pair = c.record["pair"]
        self.assertEqual((pair["classification"], pair["witness_target"], pair["common"], pair["naturally_pending"]),
                         ("paired_conditional", "pc", ["h1"], ["h2"]))
        long_cmd, bh, m2 = self.cmd("bh-long-h2"), self.cmd("final-bh"), self.cmd("final-m2")
        self.assertIn("longh.py run", long_cmd)
        self.assertIn("--expect h1 --expect h2 --long h2", bh)
        self.assertIn("--branch bh", bh)
        self.assertNotIn("--modular", bh)
        self.assertIn("--expect h1 --expect h2 --modular h2", m2)
        self.assertNotIn("--long", m2)
        nm = next(x for x in self.calls if x[0] == "natural_modular")
        self.assertTrue(nm[2])                                    # learning under the (virtual) pre-final mark
        self.assertAlmostEqual(nm[1], pair["fork_t"], delta=1.0)  # the M2 branch starts at virtual F, not real time
        b = c.record["branches"]
        self.assertEqual(b["bh"]["virtual_start_t"], b["m2"]["virtual_start_t"])
        self.assertEqual(b["bh"]["final"]["status"], "completed")
        self.assertEqual(b["m2"]["final"]["status"], "completed")
        self.assertEqual(c.record["observations"][0]["stage"], "p0")   # branch observations stay in their branch
        self.assertEqual({o["stage"] for o in b["bh"]["observations"]}, {"final-bh"})

    def test_witness_on_another_target_stops(self):
        c = self.cell("bge")
        self.civ = {"p0": PEND, "sst": {"verdict": "cti", "target": "rd"}}
        self.assertEqual(self.run_route(c), "witness_target_mismatch")
        self.assertFalse(any(l.startswith("final") for l in self.labels()))

    def test_no_pending_h_runs_one_shared_final(self):
        c = self.cell("add")
        self.civ = {"p0": PEND, "sst": {"verdict": "cti", "target": "rd"}, "gate": GATE,
                    "h-proof-h1": {"verdict": "proved_global"}, "h-proof-h2": {"verdict": "refuted_global"}}
        self.tools = {"final-shared": self.final(["h1"])}
        self.run_route(c)
        self.assertEqual(c.record["pair"]["classification"], "identical_downstream")
        self.assertEqual(c.record["pair"]["reason"], "no_naturally_pending_h")
        self.assertEqual(sorted(c.record["branches"]), ["shared"])
        self.assertIn("--branch shared --expect h1", self.cmd("final-shared"))
        self.assertNotIn("natural_modular", self.labels())

    def test_no_cti_and_target_closed_are_explicit(self):
        c = self.cell("jalr")
        self.civ = {"p0": PEND, "sst": {"verdict": "no_cti", "target": "pc"}}
        self.tools = {"final-shared": self.final([])}
        self.run_route(c)
        self.assertEqual(c.record["pair"]["reason"], "no_eligible_h:no_usable_cti")
        self.assertIn("--expect-none", self.cmd("final-shared"))
        self.calls = []
        c2 = self.cell("sw")
        self.civ = {"p0": {"targets": {"rd": {"outcome": "pending"}, "pc": {"outcome": "proved"}}, "problems": []}}
        self.run_route(c2)
        self.assertEqual(c2.record["pair"]["reason"], "target_not_pending:proved")
        self.assertNotIn("sst", self.labels())

    def test_finalize_audits_outside_the_budget_and_credits_per_branch(self):
        c = self.cell("bge")
        self.civ = {"p0": PEND, "sst": {"verdict": "cti", "target": "pc"}, "gate": GATE,
                    "h-proof-h1": {"verdict": "proved_global"}, "h-proof-h2": {"verdict": "pending_global"}}
        self.tools = {"bh-long-h2": {"status": "completed", "verdict": "pending_long", "run_id": "RL", "native": {}},
                      "final-bh": self.final(["h1"], pc="proved_under_certified_h"), "final-m2": self.final(["h1"])}
        self.run_route(c)
        self.tools.update({"bh-long-audit-h2": {"status": "audit_ok", "verdict": "pending_long"},
                           "final-bh-audit": {"status": "audit_ok", "native": {"run_id": "RF"},
                                              "targets": {"rd": {"outcome": "pending"},
                                                          "pc": {"outcome": "proved_under_certified_h"}}},
                           "final-m2-audit": {"status": "audit_ok", "native": {"run_id": "RF"},
                                              "targets": {"rd": {"outcome": "pending"}, "pc": {"outcome": "pending"}}}})
        c.primary_audit = lambda: {"audit_ok": True, "failures": [], "runs": {},
                                   "stages": {"p0": {"targets": {"rd": {"outcome": "pending"},
                                                                 "pc": {"outcome": "pending"}}}}}
        before = list(c.record["overruns"])
        c.finalize()
        self.assertEqual(c.record["overruns"], before)
        b = c.record["branches"]
        self.assertTrue(b["bh"]["targets"]["pc"]["credited"])
        self.assertEqual(b["bh"]["credited"]["pc"]["stage"], "final-bh")
        self.assertFalse(b["m2"]["targets"]["pc"]["credited"])
        self.assertEqual(c.record["pair"]["arms"]["bh"]["branch"], "bh")
        self.assertEqual(b["bh"]["long"]["h2"]["audit_status"], "audit_ok")
        self.assertEqual(c.record["outcome"], "pair_paired_conditional")

    def test_transport_in_an_audit_is_a_failed_audit(self):
        c = self.cell("add")
        self.civ = {"p0": PEND, "sst": {"verdict": "no_cti", "target": "rd"}}
        self.tools = {"final-shared": self.final([], rd="proved")}
        self.run_route(c)
        self.tools["final-shared-audit"] = lc.CellStop("transport_uncertain", step="x")
        c.primary_audit = lambda: {"audit_ok": True, "failures": [], "runs": {}, "stages": {}}
        c.finalize()
        self.assertFalse(c.record["branches"]["shared"]["final"]["audit_ok"])
        self.assertFalse(c.record["branches"]["shared"]["targets"]["rd"]["credited"])


if __name__ == "__main__":
    unittest.main()
