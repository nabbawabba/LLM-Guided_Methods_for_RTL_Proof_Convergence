#!/usr/bin/env python3
"""Stage AQ local tool tests (zero model, zero Jasper, no ssh).

  python3 -B stage-aq/tools/test_aq.py
"""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest

HERE = Path(__file__).resolve().parent
STAGE = HERE.parent
L = STAGE.parent
sys.dont_write_bytecode = True


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


aq_g = load("aq_g_t", HERE / "aq_g.py")
sys.path.insert(0, str(HERE / "server"))
import aqcap  # noqa: E402


class Stop(Exception):
    def __init__(self, outcome, **details):
        super().__init__(outcome)
        self.outcome, self.details = outcome, details


def fake_portable(max_h=2, jalr="pc"):
    lc = types.SimpleNamespace(MAX_H=max_h, CellStop=Stop)
    rp = types.SimpleNamespace(TARGET_MAP={"add": "rd", "bge": "pc", "jalr": jalr, "sw": "pc"})
    tm = {"prem.py": "pscwu.py", "b2_final.py": "bgcl8u.py"}

    class PSCell:
        pass
    su_g = types.SimpleNamespace(prem_tool_map=lambda cls: tm)
    return types.SimpleNamespace(lc=lc, rp=rp), PSCell, su_g, tm


class Pins(unittest.TestCase):
    def test_pins_and_pin(self):
        self.assertEqual(aq_g.pin_problems(), [])
        pin = json.loads((HERE / "pin.json").read_text())
        self.assertEqual(set(pin), {"commit", "worktree"})
        self.assertTrue(pin["worktree"].startswith("worktrees/rfram-stageaq-") and pin["commit"].startswith(
            pin["worktree"].rsplit("-", 1)[1]))

    def test_roots_and_ids(self):
        self.assertEqual(aq_g.ROOTS, ("bge-11", "jalr-8", "bge-12", "jalr-9", "bge-13", "sw-8", "add-8"))
        self.assertEqual({aq_g.case_of(r) for r in aq_g.ROOTS}, set(aq_g.CASES))
        for r in aq_g.ROOTS:                                    # no earlier stage used these draws
            others = [p for p in L.glob(f"stage-*/tools-global/roots/{r}") if STAGE not in p.parents]
            self.assertEqual(others, [], r)


class Binding(unittest.TestCase):
    def setUp(self):
        aq_g.STATE.clear()

    def test_bind_portable_sets_cap_tool_and_driver_for_jalr_only(self):
        p, PS, su, tm = fake_portable()
        aq_g.bind_portable(p, PS, su, "bge-11")
        self.assertEqual((p.lc.MAX_H, tm["prem.py"], p.rp.TARGET_MAP["jalr"]), (4, "pscwq.py", "pc"))
        aq_g.STATE.clear()
        p, PS, su, tm = fake_portable()
        aq_g.bind_portable(p, PS, su, "jalr-8")
        self.assertEqual((p.lc.MAX_H, tm["prem.py"], p.rp.TARGET_MAP["jalr"]), (4, "pscwq.py", "rd"))

    def test_bind_portable_refuses_unexpected_starting_values(self):
        for kw in ({"max_h": 4}, {"jalr": "rd"}):
            aq_g.STATE.clear()
            p, PS, su, tm = fake_portable(**kw)
            with self.assertRaises(SystemExit):
                aq_g.bind_portable(p, PS, su, "jalr-8")

    def test_the_cell_appends_the_flag_to_every_init_and_checks_the_request_before_a_model_call(self):
        p, PS, su, tm = fake_portable()
        aq_g.bind_portable(p, PS, su, "bge-11")
        calls = []

        class Base:
            def __init__(self, args, case, cfg, out):
                self.target = p.rp.TARGET_MAP[case]
                self.record = {"stage_l": {"sha256": {}}}

            def save(self):
                pass

            def stage(self, label, module, args, timeout, stage_dir=None):
                calls.append((label, list(args)))
                return {"anomaly_listing": "every_anomaly"} if "--anomaly-listing" in args else {}

            def model_turn(self, *a):
                calls.append(("model",) + a[:1])
                return "ok"
        Cell = aq_g.wrap(Base, p)
        c = Cell(None, "bge", {}, None)
        c.stage("init", "civ.serv_global", ["init", "--job", "j"], 1)
        c.stage("ag3-init", "civ.serv_global", ["init", "--parent", "p"], 1)
        c.stage("p0", "civ.serv_global", ["p0", "--out", "o"], 1)
        self.assertEqual([a[-2:] for l, a in calls], [["--anomaly-listing", "every_anomaly"]] * 2 + [["--out", "o"]])
        with self.assertRaises(Stop):
            c.stage("x-init", "civ.serv_global", ["init", "--anomaly-listing", "every_anomaly"], 1)
        with tempfile.TemporaryDirectory() as d:
            good, bad = Path(d) / "g.json", Path(d) / "b.json"
            good.write_text(json.dumps({"max_candidates": 4, "context": {"anomaly_listing": {}}}))
            bad.write_text(json.dumps({"max_candidates": 2, "context": {}}))
            self.assertEqual(c.model_turn("h", good, "generate_helper", ["pc"], 1, True), "ok")
            n = len(calls)
            with self.assertRaises(Stop):
                c.model_turn("h2", bad, "generate_helper", ["pc"], 2, True)
            self.assertEqual(len(calls), n)                     # no model call after a refused request


class Aqcap(unittest.TestCase):
    def test_a_cell_without_the_flag_in_every_run_refuses_before_any_import(self):
        with tempfile.TemporaryDirectory() as d:
            for run, flag in (("root", "every_anomaly"), ("child", None)):
                (Path(d) / run).mkdir()
                (Path(d) / run / "flow.json").write_text(json.dumps({"anomaly_listing": flag} if flag else {}))
            with self.assertRaises(SystemExit):
                aqcap.apply(["run", "--server-cell", d])
            with self.assertRaises(SystemExit):
                aqcap.apply(["run", "--server-cell", str(Path(d) / "none")])

    def test_the_binding_on_the_peer_code(self):
        peer = STAGE / "client" / "src"
        code = ("import sys, json, tempfile, pathlib; sys.path[:0] = [sys.argv[1], sys.argv[2]]; import aqcap; "
                "d = pathlib.Path(tempfile.mkdtemp()); (d / 'root').mkdir(); "
                "(d / 'root' / 'flow.json').write_text(json.dumps({'anomaly_listing': 'every_anomaly'})); "
                "sg = aqcap.apply(['run', '--server-cell', str(d)]); "
                "print(sg.MAX_HELPERS, sg.max_helpers({}), sg.max_helpers({'anomaly_listing': 'every_anomaly'}))")
        r = subprocess.run([sys.executable, "-B", "-c", code, str(peer), str(HERE / "server")], capture_output=True,
                           text=True)
        self.assertEqual(r.stdout.split(), ["4", "4", "4"], r.stderr)
        self.assertIn('"aqcap": "bound"', r.stderr)


class Dispatcher(unittest.TestCase):
    def run_d(self, *args):
        return subprocess.run([sys.executable, "-B", str(STAGE / "dispatch-aq.py"), *args], capture_output=True,
                              text=True, env=dict(os.environ, PATH="/usr/bin:/bin"))

    def test_help_and_refusals_launch_nothing(self):
        r = self.run_d()
        self.assertIn("launch orchestration only", r.stdout)
        self.assertNotEqual(self.run_d("bge-99").returncode, 0)
        self.assertNotEqual(self.run_d("bge-11", "bge-11").returncode, 0)
        self.assertNotEqual(self.run_d("--all", "bge-11").returncode, 0)

    def test_constants_and_alive_check(self):
        d = load("dispatch_aq_t", STAGE / "dispatch-aq.py")
        os.chdir(L)
        self.assertEqual((d.GATE_MAX, d.LOAD_MAX, d.MAX_CELLS), (7, 24.0, 3))
        self.assertEqual(d.ORDER, list(aq_g.ROOTS))
        self.assertFalse(d.driver_alive(os.getpid(), "bge-11", {}))    # alive pid, other command line
        self.assertFalse(d.driver_alive(2 ** 22 + 12345, "bge-11", {}))


if __name__ == "__main__":
    unittest.main()
