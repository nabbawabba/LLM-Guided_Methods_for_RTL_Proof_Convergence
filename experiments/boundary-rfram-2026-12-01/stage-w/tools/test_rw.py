"""Stage W offline tests (no SSH, no Jasper, no model).

1. The batch cap under the learning window: the REAL serv_bc_loop of the Stage W client (62f5e4b), driven through
   the REAL wall-cutoff guard (matched-serv-2026-11-29/m1/guarded_unattended.py) installed on a fake coordinator
   whose clock advances per native phase and per model turn; native phases and answers are the repo's TEST-ONLY fakes
   (tests/test_serv_m1_batch_cap.CapOps). Faked batch outcomes: productive, unproductive, repeated CTI, window
   passed, original settled mid-way, and N = 2 against the stock residual rule.
2. rw_local: ids, run refusals, and the plan patch on a fake launcher.

    cd boundary-rfram-2026-12-01/stage-w/tools && python3 -B -m unittest test_rw -v
"""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
STAGE = HERE.parent
CLIENT = STAGE / "client"
GUARD_DIR = STAGE.parents[1] / "matched-serv-2026-11-29" / "m1"
sys.dont_write_bytecode = True
sys.path[:0] = [str(CLIENT / "src"), str(CLIENT / "tests"), str(GUARD_DIR), str(HERE)]

from civ import serv_bc_loop as bc  # noqa: E402
import guarded_unattended as g  # noqa: E402
import test_serv_bc_loop as tl  # noqa: E402
import test_serv_m1_batch_cap as cap  # noqa: E402

PENDING, PROVED = tl.PENDING, tl.PROVED
DECLARED = cap.ml.DECLARED
# Fake costs, seconds of case clock: one controller step (native phases) and one model turn.
STEP_SECONDS, TURN_SECONDS = 60.0, 120.0


class Stop(Exception):
    def __init__(self, reason, **details):
        super().__init__(reason)
        self.reason, self.details = reason, details


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def coordinator(loop, ops, clock, answers):
    """A minimal stand-in for civ.unattended.Segment: step = one loop.step (cost STEP_SECONDS), turn = one fake
    model answer (cost TURN_SECONDS). The guard is installed on this class, exactly as on the real coordinator."""
    class Segment:
        def __init__(self):
            self.bound = {"model_timeout": 300.0}

        def step(self, turn=None):
            clock.t += STEP_SECONDS
            if turn is None:
                return loop.step()
            return loop.step(*turn)

        def turn(self, status):
            self.launch(Path(f"helper-{status['round']}"), None, status["round"], status["request_sha256"],
                        status["target"], "new", status["kind"])
            return self.answer

        def launch(self, directory, raw, r, sha, driver, mode, kind="contract"):
            clock.t += TURN_SECONDS
            cid = answers.pop(0)
            ops.hgate = cap.gate(cid)
            path, artifacts = answers_dir(loop, cid)
            self.answer = (path, sha, "test-fixture:not-model-output", artifacts, DECLARED)

    return types_module(Segment)


def types_module(segment):
    import types
    return types.SimpleNamespace(Segment=segment, Stop=Stop)


def answers_dir(loop, cid):
    root = Path(loop.dir).parent
    n = len(list(root.glob("helpers-*.json"))) + 1
    path = root / f"helpers-{n}.json"
    path.write_text(json.dumps({"helpers": [cid]}))
    artifacts = root / f"artifacts-{n}"
    artifacts.mkdir()
    return path, artifacts


def drive(module, guard):
    """The coordinator's own loop shape: step until finished; a helper request is answered by one turn."""
    seg = module.Segment()
    try:
        out = seg.step()
        while out.get("status") != "finished":
            if out.get("status") == "awaiting_response":
                out = seg.step(seg.turn(out))
            else:
                out = seg.step()
        return {"stopped": None, "outcome": out["outcome"]}
    except Stop as stop:
        return {"stopped": stop.reason, "hook": stop.details.get("hook")}


class Window(cap.Cap):
    def setUp(self):
        super().setUp()
        self.n = 0

    def run_cell(self, consumers, ssts, proofs, answers, budget, frames=None, cap_n=4, stock=False):
        ops = cap.CapOps(self.root, consumers, [], ssts=ssts, hproofs=proofs, frames=frames)
        m1 = {"residual_depth": 3} if stock else {"residual_depth": 3, "h_batch_cap": cap_n}
        loop = self.m1loop(ops, m1)
        clock = Clock()
        guard = g.Guard(budget, str(self.root / "guard.jsonl"), clock=clock)
        module = coordinator(loop, ops, clock, list(answers))
        g.install(module, guard)
        result = drive(module, guard)
        data = json.loads((self.root / "loop" / bc.FILE).read_text())
        batches = [r["helper"] for r in data["rounds"] if "helper" in r]
        return result, batches, clock.t - (guard.t0 or clock.t), ops

    def test_productive_batches_until_the_cap(self):
        res, batches, _, _ = self.run_cell([tl.both(PENDING)] * 5, ["cti"] * 4,
                                           {f"h{i}": "proved_local" for i in range(1, 5)},
                                           ["h1", "h2", "h3", "h4"], budget=1300)
        self.assertEqual(res, {"stopped": None, "outcome": "unresolved_h_batches_exhausted"})
        self.assertEqual([b["outcome"] for b in batches], [bc.H_PRODUCTIVE] * 4)

    def test_unproductive_batches_continue(self):
        res, batches, _, _ = self.run_cell([tl.both(PENDING)] * 3, ["cti"] * 4,
                                           {"h1": "local_refuted", "h2": "local_refuted", "h3": "proved_local",
                                            "h4": "local_refuted"}, ["h1", "h2", "h3", "h4"], budget=1300)
        self.assertEqual(res["outcome"], "unresolved_h_no_proved_helper")       # the 4th (last) batch's reason
        self.assertEqual([b["outcome"] for b in batches],
                         ["no_proved_helper", "no_proved_helper", bc.H_PRODUCTIVE, "no_proved_helper"])

    def test_repeated_cti_ends_learning(self):
        res, batches, _, ops = self.run_cell([tl.both(PENDING)] * 2, ["cti"] * 3,
                                             {"h1": "local_refuted", "h2": "local_refuted"}, ["h1", "h2"],
                                             budget=1300, frames=["a", "b", "b"])
        self.assertEqual(res["outcome"], "unresolved_h_repeated_cti")
        self.assertEqual(batches[-1]["outcome"], bc.REPEATED_CTI)
        self.assertEqual(len(ops.ssts_called()), 3)

    def test_window_passed_stops_dispatch(self):
        # 60 s per step, 120 s per turn: steps start at 0, 180, 360 (turns end at 180, 360, 540); the step that
        # would submit batch 3's answer starts at 540 > 500, so batch 3 is cut before its gate and no batch 4 starts
        res, batches, elapsed, _ = self.run_cell([tl.both(PENDING)] * 5, ["cti"] * 4,
                                                 {f"h{i}": "proved_local" for i in range(1, 5)},
                                                 ["h1", "h2", "h3", "h4"], budget=500)
        self.assertEqual(res["stopped"], "wall_cutoff")
        self.assertEqual(len(batches), 3)
        self.assertEqual([b.get("outcome") for b in batches], [bc.H_PRODUCTIVE, bc.H_PRODUCTIVE, None])
        rows = [json.loads(x) for x in (self.root / "guard.jsonl").read_text().splitlines()]
        starts = [r for r in rows if r["event"] == "step_start"]
        self.assertTrue(all(r["remaining"] > 0 for r in starts))                 # nothing dispatched after it
        self.assertEqual(rows[-1]["event"], "cutoff")

    def test_original_settled_mid_way(self):
        res, batches, _, _ = self.run_cell([tl.both(PENDING), tl.both(PENDING), tl.both(PROVED)], ["cti"] * 2,
                                           {"h1": "proved_local", "h2": "proved_local"}, ["h1", "h2", "h3"],
                                           budget=1300)
        self.assertEqual(res["outcome"], "proved_under_certified_contracts_and_local_helpers")
        self.assertEqual(len(batches), 2)

    def test_cap_two_equals_stock_when_the_first_batch_is_productive(self):
        def play(stock):
            root = self.root
            self.root = root / ("stock" if stock else "cap2")
            self.root.mkdir()
            try:
                return self.run_cell([tl.both(PENDING)] * 3, ["cti"] * 2,
                                     {"h1": "proved_local", "h2": "proved_local"}, ["h1", "h2"], budget=1300,
                                     cap_n=2, stock=stock)[:2]
            finally:
                self.root = root
        stock, capped = play(True), play(False)
        self.assertEqual(stock[0], capped[0])
        strip = lambda bs: [{k: v for k, v in b.items() if k not in ("sst", "gate", "proofs", "request", "response", "gate_summary")}
                            for b in bs]
        self.assertEqual(strip(stock[1]), strip(capped[1]))


class Launcher(unittest.TestCase):
    def setUp(self):
        import rw_local
        self.rw = rw_local
        rw_local.bind_stage_w()

    def test_ids(self):
        self.assertEqual(self.rw.cell_id("M1R", "sw", 8, 2), "rw-m1r-sw-2")
        self.assertEqual(sorted(self.rw.ALL_CELLS), sorted(f"rw-m1r-{c}-{d}" for c in ("add", "xori", "sw", "bge")
                                                          for d in (1, 2)))
        with self.assertRaises(SystemExit):
            self.rw.cell_id("M1R", "sw", 8, 4)

    def test_run_refusals(self):
        self.assertIn("refused", self.rw.run("srai", "eda-x", 1))
        self.assertIn("refused", self.rw.run("add", "eda-x", 3))                 # no attempted draw 1/2 here

    def test_plan_patch(self):
        rw = self.rw

        class LC:
            class Refused(Exception):
                pass
            MAX_TURNS = {"BC": 2, "M1": 3}

            @staticmethod
            def plan(args, claude):
                return {"init": "x --enable-capture --enable-m1 --residual-depth 3 --enable-prev",
                        "unattended_argv": ["py", "--max-turns", "6", "--execution-class", "e", "--arm", "M1"]}
        saved = rw.STOCK_PATCH
        rw.STOCK_PATCH = lambda lc, spec, driver: lc
        try:
            lc = rw.patch_launcher(LC, {"arm": "M1"}, "pc")
            out = lc.plan(None, "claude")
            self.assertTrue(out["init"].endswith(" --enable-prev --h-batch-cap 4"))
            self.assertEqual(out["unattended_argv"][-3:], ["--arm", "M1", "--residual-turn"])
        finally:
            rw.STOCK_PATCH = saved


if __name__ == "__main__":
    unittest.main()
