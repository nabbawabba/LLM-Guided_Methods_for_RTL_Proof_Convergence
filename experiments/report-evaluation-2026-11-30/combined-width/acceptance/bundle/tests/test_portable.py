"""Offline tests of the portable entry and server helpers (no ssh, Jasper, model or civ import).

  python3 -I -B -m unittest discover -s <bundle>/tests -p test_portable.py -v
"""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
BUNDLE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BUNDLE), str(BUNDLE / "frozen" / "mechanism-iteration-2026-11-30" / "matched-global")]
import portable as pt  # noqa: E402
import portcfg  # noqa: E402
import test_mg_cell as tm  # noqa: E402  (the frozen route harness)

lc, b2 = pt.lc, pt.b2
CFG = {"fp": "/srv/eda share/fp", "host": "eda-x", "worktree": "worktrees/clean run", "commit": "a" * 40,
       "peer": "/nonexistent/peer dir", "server_area": "artifacts/portable test/a1", "claude": "/usr/local/bin/claude",
       "h_proof_jobs": 2}
LEGACY = ("/home/cc", "/opt/homebrew", "flow-integration125", "caa0b0d", "2def058", "aaf5eb6", "57128e7",
          "worktrees/fresh-companion", "worktrees/matched-global", "worktrees/q-native-budget",
          "artifacts/mechanism-iteration", "artifacts/serv-", "artifacts/matched-serv")


class Config(unittest.TestCase):
    def test_rules(self):
        self.assertEqual(portcfg.validate(dict(CFG), portcfg.CLIENT_KEYS)["fp"], "/srv/eda share/fp")   # spaces ok
        for bad in ({"fp": "srv/fp"}, {"fp": "/srv/../fp"}, {"fp": "/srv/fp/"}, {"worktree": "/abs"},
                    {"worktree": "a/../b"}, {"server_area": "worktrees/clean run/out"}, {"commit": "a" * 7},
                    {"h_proof_jobs": 2.0}, {"h_proof_jobs": True}, {"h_proof_jobs": 4}, {"host": "-oProxy=x"},
                    {"server_area": "a\nb"}, {"peer": "rel/peer"}, {"extra": 1}):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                portcfg.validate(dict(CFG, **bad), portcfg.CLIENT_KEYS)
        self.assertEqual(set(portcfg.server_view(CFG)), set(portcfg.SERVER_KEYS))
        self.assertNotIn("claude", json.loads(portcfg.server_bytes(CFG)))
        with self.assertRaises(SystemExit):
            portcfg.guard_ws(CFG, ["run", "--ws", "/elsewhere"])
        portcfg.guard_ws(CFG, ["run", "--ws", CFG["fp"]])


class Route(unittest.TestCase):
    setUp, tearDown = tm.Route.setUp, tm.Route.tearDown
    final, run_route, labels, cmd = tm.Route.final, tm.Route.run_route, tm.Route.labels, tm.Route.cmd

    def cell(self, jobs=2, call=None):
        cfg = dict(CFG, h_proof_jobs=jobs)
        out = pt.outputs(Path(self.tmp.name) / f"out {jobs}", cfg)
        c = pt.PortableCell(pt.build_args(cfg, "sw", f"sw-s{jobs}-1", out), "sw", cfg, out)
        c.local.mkdir(parents=True, exist_ok=True)
        test = self

        def remote(label, command, timeout):
            test.calls.append((label, command))
            t = time.monotonic()
            got = test.civ.get(label, test.tools.get(label))
            if isinstance(got, lc.CellStop):
                raise got
            return 0, (got(c) if callable(got) else got), "", t, t + 0.01

        def base_turn(self_, label, request, purpose, targets, iteration, new):
            test.calls.append(("model", label, self_.session, new, targets))
            path = self_.local / f"{label}-response.json"
            path.write_text(json.dumps(test.responses.pop(0)))
            return path, self_.local / f"{label}-model"

        p = mock.patch.object(lc.Cell, "model_turn", base_turn)
        p.start()
        self.addCleanup(p.stop)
        c.remote = remote
        c.natural_modular = lambda eligible, job, root: test.calls.append(("natural_modular", str(root), c.h_allow)) or {}
        c.ssh = lambda label, shell, **k: (test.calls.append((label, shell)) or (mock.Mock(returncode=0, stdout=b""), 0, 0))
        c.fetch = c.stage_up = lambda *a, **k: None
        c.stage_call = call or (lambda d: {"run_id": "R-" + Path(str(d)).name, "engine_jobs": c.h_jobs, "clean": True})
        return c

    def flow(self, jobs):
        return lambda c: dict({"out": "/r"}, **({"h_proof_jobs": jobs} if jobs != 2 else {}))

    def civ_for(self, jobs, proofs=("proved_global", "proved_global")):
        return {"init": self.flow(jobs), "child-init": self.flow(jobs), "p0": tm.PEND,
                "sst": {"verdict": "cti", "target": "pc"}, "gate": tm.GATE,
                "h-proof-h1": {"verdict": proofs[0]}, "h-proof-h2": {"verdict": proofs[1]}, "retry": tm.RETRY_OPEN,
                "child-sst": {"verdict": "cti", "target": "pc"}, "child-gate": tm.CGATE,
                "child-h-proof-c1": {"verdict": "proved_global"}, "child-h-proof-c2": {"verdict": "proved_global"}}

    def commands(self):
        return [x[1] for x in self.calls if isinstance(x[1], str) and x[0] != "model"]

    def assert_config_paths_only(self, c):
        for cmd in self.commands():
            for legacy in LEGACY:
                self.assertNotIn(legacy, cmd)
        for p in (c.wt, c.r, c.tools):
            self.assertTrue(str(p).startswith(CFG["fp"] + "/"), p)
        self.assertEqual((str(c.wt), str(c.tools)), (f"{CFG['fp']}/{CFG['worktree']}", f"{CFG['fp']}/{CFG['server_area']}/tools"))
        tmp = Path(self.tmp.name).resolve()
        self.assertTrue(c.local.resolve().is_relative_to(tmp))
        self.assertEqual((str(c.peer), c.a.claude), (CFG["peer"], CFG["claude"]))
        for name, path in c.tool_files.items():
            self.assertTrue(Path(path).resolve().is_relative_to(BUNDLE) or Path(path).resolve().is_relative_to(tmp), name)

    def test_shared_route_both_widths(self):
        seen = {}
        for jobs in (2, 8):
            with self.subTest(jobs=jobs):
                self.calls = []
                self.responses = [{"candidates": [{"id": "h1"}, {"id": "h2"}]}, {"candidates": [{"id": "c1"}, {"id": "c2"}]}]
                c = self.cell(jobs)
                self.civ, self.tools = self.civ_for(jobs), {"final-shared": self.final(["h1", "h2", "c1", "c2"])}
                self.assertIsNone(self.run_route(c))
                self.assertTrue(self.cmd("start").endswith("--driving-property pc"))
                widened = [x[0] for x in self.calls if isinstance(x[1], str) and "--h-proof-jobs 8" in x[1]]
                self.assertEqual(widened, ["init", "child-init"] if jobs == 8 else [])
                self.assertEqual({r["engine_jobs"] for r in c.record["portable"]["direct"].values()}, {jobs})
                fin = self.cmd("final-shared")
                self.assertIn(shlex.quote(f"{CFG['fp']}/{CFG['server_area']}/tools/bgpc.py"), fin)
                self.assertIn(f"--ws {shlex.quote(CFG['fp'])}", fin)
                self.assert_config_paths_only(c)
                seen[jobs] = [x[0] for x in self.calls if x[0] != "model"]
        self.assertEqual(seen[2], seen[8])

    def test_true_fork_route(self):
        for jobs in (2, 8):
            with self.subTest(jobs=jobs):
                self.calls, self.responses = [], [{"candidates": [{"id": "h1"}, {"id": "h2"}]}]
                c = self.cell(jobs)
                self.civ = self.civ_for(jobs, ("proved_global", "pending_global"))
                self.tools = {"bh-long-root-h2": {"status": "completed", "verdict": "proved_long"},
                              "final-bh": self.final(["h1", "h2"]), "final-m2": self.final(["h1"])}
                with mock.patch.object(b2.B2Cell, "prefinal_left", return_value=96.0):
                    self.run_route(c)
                self.assertEqual(c.record["pair"]["classification"], "paired_conditional")
                self.assertEqual(c.h_allow, 76)
                long = self.cmd("bh-long-root-h2")
                self.assertIn("lcpc.py", long)
                self.assertIn("--seconds 76", long)
                self.assertIn(("natural_modular", f"{CFG['fp']}/{CFG['server_area']}/sw-s{jobs}-1/root", 76), self.calls)
                self.assertIn("bgpc.py", self.cmd("final-bh"))
                self.assertIn("bgpc.py", self.cmd("final-m2"))
                self.assertEqual(c.record["branches"]["m2"]["final"]["expected"], ["h1"])      # no BH discovery in M2
                self.assertEqual(c.record["branches"]["bh"]["final"]["expected"], ["h1", "h2"])
                self.assert_config_paths_only(c)

    def test_refused_and_fail_closed_routes_stay_on_config_paths(self):
        self.calls, self.responses = [], [{"candidates": [{"id": "h1"}, {"id": "h2"}]}]
        c = self.cell(2)
        self.civ = dict(self.civ_for(2), gate=lc.CellStop("stage_refused:gate", stderr="refused"))
        self.tools = {"final-shared": self.final([])}
        self.run_route(c)
        self.assertIn("final-shared", self.labels())
        self.assert_config_paths_only(c)
        for jobs, call in ((8, lambda d: {"run_id": "R", "engine_jobs": 2, "clean": True}),
                           (2, lambda d: {"run_id": "R", "engine_jobs": 8, "clean": True})):
            with self.subTest(jobs=jobs):
                self.calls, self.responses = [], [{"candidates": [{"id": "h1"}, {"id": "h2"}]}]
                c = self.cell(jobs, call)
                self.civ, self.tools = self.civ_for(jobs), {}
                self.assertEqual(self.run_route(c), "width_binding")
                self.assert_config_paths_only(c)
        self.calls = []
        c = self.cell(8)
        self.civ = dict(self.civ_for(8), init=self.flow(2))                   # the server ignored the flag
        self.assertEqual(self.run_route(c), "width_binding")


class Helpers(unittest.TestCase):
    """The staged server directory: the historical tools flat, the helpers and portable.json (path with a space)."""

    def test_wrappers_rebind_only_from_portable_json(self):
        tmp = Path(tempfile.mkdtemp()) / "server tools"
        out = pt.outputs(Path(tempfile.mkdtemp()) / "out", CFG)
        tmp.mkdir()
        for name, path in pt.tools(out).items():
            shutil.copyfile(path, tmp / name)
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        run = lambda *a: subprocess.run([sys.executable, "-I", "-B", *a], capture_output=True, text=True, env=env, cwd=tmp.parent)  # noqa: E731
        for tool in ("lcpc.py", "bgpc.py"):
            self.assertEqual(run(str(tmp / tool), "--help").returncode, 0, tool)
        probe = ("import json, sys; sys.path.insert(0, sys.argv[1]); import bgpc, lcpc\n"
                 "print(json.dumps([lcpc.longc.AREA, lcpc.longc.longh.AREA, bgpc.bgfc.b2_final.fsv.AREA,"
                 " lcpc.lcgc.fr.COMMIT, lcpc.lcgc.fr.WORKTREE, sorted({m.__file__ for m in sys.modules.values()"
                 " if getattr(m, '__file__', None) and m.__name__ in ('lcgc', 'longc', 'longh', 'final_solve',"
                 " 'fixed_retry', 'b2_final', 'pair_final', 'bgfc')})]))")
        got = json.loads(run("-c", probe, str(tmp)).stdout)
        self.assertEqual(got[:5], [CFG["server_area"]] * 3 + [CFG["commit"], CFG["worktree"]])
        self.assertTrue(all(Path(f).resolve().parent == tmp.resolve() for f in got[5]), got[5])
        bad = run(str(tmp / "bgpc.py"), "run", "--ws", "/elsewhere")
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("configured workspace", bad.stderr)


if __name__ == "__main__":
    unittest.main()
