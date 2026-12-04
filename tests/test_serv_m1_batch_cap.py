"""Offline tests for the opt-in M1 helper-batch cap (`init --enable-m1 --residual-depth k --h-batch-cap N`).

Loop level: `CapOps` extends the residual test ops (TEST-ONLY in-memory phases) with the native
`helper_sst(..., depth=, batch=)` keywords and scripted CTI frames, so a repeated CTI can be faked. Native level:
the namespace and residual-input rules. Nothing here is native evidence and no helper text is a candidate.
"""

import json
from pathlib import Path
import re
import unittest

from civ import serv_bc_loop as bc
from civ import serv_hierarchy_native as native
from civ import unattended as un
import test_serv_bc_loop as tl
import test_serv_m1_loop as ml
import test_serv_m1_residual as rs

CEX, PROVED, PENDING, SP = tl.CEX, tl.PROVED, tl.PENDING, tl.SP


class CapOps(rs.ResidualOps):
    """ResidualOps with the extended-batch keyword and scripted CTI frames (TEST-ONLY).

    `frames` lists one frame value per SST launch, in launch order; by default every SST gets its own value."""

    def __init__(self, *a, frames=None, **kw):
        super().__init__(*a, **kw)
        self.frames = list(frames) if frames is not None else None
        self.n_sst = 0

    def helper_sst(self, job, ws, consumer, target, depth=None, batch=None):
        self.calls.append(("helper_sst", str(consumer), target, depth, batch))
        residual = ({"residual": dict({"depth": depth}, **({"batch": batch} if batch is not None else {}))}
                    if depth is not None else {})
        value = self.frames.pop(0) if self.frames is not None else f"cti-{self.n_sst}"
        self.n_sst += 1
        return self._phase("sst", {"phase": "sst", "usable": True}, verdict=self.ssts.pop(0),
                           consumer=str(Path(consumer).resolve()), target=target, frames=[{"x": value}],
                           **residual), {}

    def revalidate_sst(self, job, ws, phase):
        out = super().revalidate_sst(job, ws, phase)
        out.update(names=["x"], frames=list(self.data[str(phase)]["frames"]))
        return out

    def ssts_called(self):
        return [c for c in self.calls if c[0] == "helper_sst"]


def gate(*ids):
    return {"eligible": list(ids), "baseline": "covered", "problems": []}


class Cap(ml.M1Case):
    def cloop(self, ops, cap=4, depth=3, **m1):
        return self.m1loop(ops, dict(m1, residual_depth=depth, h_batch_cap=cap))

    def run_batches(self, loop, ops, ids):
        """Answer one helper batch per id (each its own gate), returning the final action."""
        action = loop.step()
        for cid in ids:
            ops.hgate = gate(cid)
            action = self.answer_h(loop, action, cid)
            if action.get("kind") != "helper":
                break
        return action


class TestSchedule(Cap):
    def test_productive_batches_continue_up_to_the_cap(self):
        ops = CapOps(self.root, [tl.both(PENDING)] * 5, [], ssts=["cti"] * 4,
                     hproofs={f"h{i}": "proved_local" for i in range(1, 5)})
        loop = self.cloop(ops)
        done = self.run_batches(loop, ops, ["h1", "h2", "h3", "h4"])
        self.assertEqual(done["outcome"], "unresolved_h_batches_exhausted")
        self.assertEqual(done["h_batches_used"], 4)
        rounds = loop.data["rounds"]
        self.assertEqual([r["helper"].get("residual") for r in rounds[:4]],
                         [None, {"depth": 3}, {"depth": 3, "batch": 3}, {"depth": 3, "batch": 4}])
        self.assertEqual([(c[3], c[4]) for c in ops.ssts_called()], [(None, None), (3, None), (3, 3), (3, 4)])
        # each later batch is driven from the retry consumer that assumes every helper proved so far
        proofs = [rounds[i]["helper"]["proofs"][f"h{i + 1}"] for i in range(4)]
        self.assertEqual([r.get("local", []) for r in rounds[:5]], [[], proofs[:1], proofs[:2], proofs[:3], proofs])
        self.assertEqual(loop.round_bound(), 2 + 4 + 1)

    def test_an_unproductive_batch_does_not_end_learning(self):
        ops = CapOps(self.root, [tl.both(PENDING)] * 3, [], ssts=["cti", "cti", "cti"],
                     hproofs={"h1": "local_refuted", "h2": "proved_local", "h3": "proved_local"})
        loop = self.cloop(ops, cap=3)
        first = loop.step()
        ops.hgate = gate("h1")
        second = self.answer_h(loop, first, "h1")                              # refuted: unproductive
        self.assertEqual((second["kind"], second["round"]), ("helper", 2))
        rounds = loop.data["rounds"]
        self.assertEqual(rounds[0]["helper"]["outcome"], "no_proved_helper")
        self.assertTrue(rounds[1]["reused_context"])                           # same consumer, new SST
        self.assertEqual(rounds[1]["consumer"], rounds[0]["consumer"])
        self.assertEqual(rounds[1]["helper"]["residual"], {"depth": 3, "batch": 2})
        ops.hgate = gate("h2")
        third = self.answer_h(loop, second, "h2")
        self.assertEqual((third["kind"], third["round"]), ("helper", 3))
        ops.hgate = gate("h3")
        done = self.answer_h(loop, third, "h3")
        self.assertEqual(done["outcome"], "unresolved_h_batches_exhausted")
        self.assertEqual([(c[3], c[4]) for c in ops.ssts_called()], [(None, None), (3, 2), (3, 3)])

    def test_unproductive_at_the_cap_keeps_the_stock_label(self):
        ops = CapOps(self.root, [tl.both(PENDING)] * 2, [], ssts=["cti", "no_cti"],
                     hproofs={"h1": "local_refuted"})
        loop = self.cloop(ops, cap=2)
        ops.hgate = gate("h1")
        done = self.answer_h(loop, loop.step(), "h1")
        self.assertEqual(done["outcome"], "unresolved_h_no_usable_cti")
        self.assertEqual(done["h_batches_used"], 2)

    def test_a_repeated_cti_ends_learning(self):
        ops = CapOps(self.root, [tl.both(PENDING)] * 2, [], ssts=["cti", "cti", "cti"],
                     frames=["a", "b", "b"], hproofs={"h1": "local_refuted", "h2": "local_refuted"})
        loop = self.cloop(ops)
        ops.hgate = gate("h1")
        second = self.answer_h(loop, loop.step(), "h1")
        ops.hgate = gate("h2")
        done = self.answer_h(loop, second, "h2")                               # batch 3's SST equals batch 2's
        self.assertEqual(done["outcome"], "unresolved_h_repeated_cti")
        rounds = loop.data["rounds"]
        self.assertEqual(rounds[2]["helper"]["outcome"], bc.REPEATED_CTI)
        self.assertNotIn("request", rounds[2]["helper"])                       # no model turn for it
        self.assertEqual(len(ops.ssts_called()), 3)
        self.assertEqual(loop.step()["outcome"], "unresolved_h_repeated_cti")  # stable, no rerun
        self.assertEqual(len(ops.ssts_called()), 3)

    def test_a_different_cti_after_an_equal_value_two_batches_back_is_not_repeated(self):
        ops = CapOps(self.root, [tl.both(PENDING)] * 2, [], ssts=["cti", "cti", "cti"],
                     frames=["a", "b", "a"], hproofs={"h1": "local_refuted", "h2": "local_refuted",
                                                      "h3": "local_refuted"})
        loop = self.cloop(ops, cap=3)
        ops.hgate = gate("h1")
        second = self.answer_h(loop, loop.step(), "h1")
        ops.hgate = gate("h2")
        third = self.answer_h(loop, second, "h2")
        self.assertEqual((third["kind"], third["round"]), ("helper", 3))       # compared with the preceding only

    def test_the_original_settled_mid_way_stops(self):
        ops = CapOps(self.root, [tl.both(PENDING), tl.both(PENDING), tl.both(PROVED)], [], ssts=["cti"] * 2,
                     hproofs={"h1": "proved_local", "h2": "proved_local"})
        loop = self.cloop(ops)
        done = self.run_batches(loop, ops, ["h1", "h2", "h3"])
        self.assertEqual(done["outcome"], "proved_under_certified_contracts_and_local_helpers")
        self.assertEqual(len(ops.ssts_called()), 2)

    def test_the_pinned_driver_proved_while_the_other_is_open_stops_as_stock(self):
        class Pinned(CapOps):
            def check_job(self, job):
                return dict(super().check_job(job), **{bc.h.DRIVING_PROPERTY: "rd"})

        ops = Pinned(self.root, [tl.both(PENDING), {"rd": PROVED, "pc": PENDING}], [], ssts=["cti"])
        loop = self.cloop(ops)
        ops.hgate = gate("h1")
        done = self.answer_h(loop, loop.step(), "h1")
        self.assertEqual(done["outcome"], "unresolved_no_usable_cex")          # the open pc never drives
        self.assertEqual(len(ops.ssts_called()), 1)

    def test_c_first_when_possible(self):
        ops = CapOps(self.root, [{"rd": PENDING, "pc": CEX}] * 3, [SP] * 3, ssts=["cti"],
                     proves=[["c1"]], gate={"c1": "blocked"})
        loop = self.cloop(ops, h_after_c_rounds=0)
        second = self.answer_h(loop, loop.step(), "h1")
        self.assertEqual((second["kind"], second["round"]), ("contract", 2))
        self.assertEqual(len(ops.ssts_called()), 1)


def trace(ops, loop_dir, steps):
    """Everything an observer of the loop sees: native calls, step outputs and the final rounds."""
    data = json.loads((Path(loop_dir) / bc.FILE).read_text())
    rounds = [{k: v for k, v in r.items()} for r in data["rounds"]]
    calls = [c[:4] if c[0] == "helper_sst" else c for c in ops.calls]       # the cap ops log one extra field
    clean = [{k: v for k, v in s.items() if k not in ("m1", "wall_seconds_since_init", "model_pause_seconds")}
             for s in steps]
    return calls, clean, rounds


class TestCapTwoIsStock(Cap):
    """N = 2 under the cap rule reproduces the stock (residual) sequence wherever the first batch is productive."""

    SCENARIOS = {
        "residual_then_exhausted": ([tl.both(PENDING)] * 3, ["cti", "cti"], ["h1", "h2"],
                                    {"h1": "proved_local", "h2": "proved_local"}),
        "residual_then_proved": ([tl.both(PENDING), tl.both(PENDING), tl.both(PROVED)], ["cti", "cti"], ["h1", "h2"],
                                 {"h1": "proved_local", "h2": "proved_local"}),
        "residual_unproductive": ([tl.both(PENDING)] * 2, ["cti", "cti"], ["h1", "h2"],
                                  {"h1": "proved_local", "h2": "local_refuted"}),
        "residual_no_cti": ([tl.both(PENDING)] * 2, ["cti", "no_cti"], ["h1"], {"h1": "proved_local"}),
        "retry_proves": ([tl.both(PENDING), tl.both(PROVED)], ["cti"], ["h1"], {"h1": "proved_local"}),
    }

    def play(self, name, cap):
        consumers, ssts, ids, proofs = self.SCENARIOS[name]
        root = self.root / f"{name}-{cap}"
        root.mkdir()
        saved, self.root, self.n = self.root, root, 0
        try:
            ops = CapOps(root, list(consumers), [], ssts=list(ssts), hproofs=dict(proofs))
            m1 = dict(residual_depth=3, **({"h_batch_cap": cap} if cap else {}))
            loop = self.m1loop(ops, m1)
            steps = [loop.step()]
            for cid in ids:
                if steps[-1].get("kind") != "helper":
                    break
                ops.hgate = gate(cid)
                steps.append(self.answer_h(loop, steps[-1], cid))
            return trace(ops, root / "loop", steps)
        finally:
            self.root = saved

    @staticmethod
    def normal(x, name, cap):
        """Phase names, digests and the scenario root are random or path-bound: replace each by its ordinal."""
        text = json.dumps(x, sort_keys=True).replace(f"{name}-{cap}", "ROOT")
        seen = {}
        return re.sub(r"(?:consumer|replay|blocking|provider|sst|hgate|hproof)-[0-9a-f]{12}|[0-9a-f]{64}",
                      lambda m: seen.setdefault(m.group(0), f"<{len(seen)}>"), text)

    def test_same_sequences(self):
        for name in self.SCENARIOS:
            with self.subTest(name=name):
                stock, capped = self.play(name, None), self.play(name, 2)
                self.assertEqual(self.normal(capped, name, 2), self.normal(stock, name, None))

    def test_the_one_designed_difference_unproductive_first_batch(self):
        consumers, ssts, proofs = [tl.both(PENDING)] * 2, ["cti", "cti"], {"h1": "local_refuted"}
        outs = {}
        for cap in (None, 2):
            root = self.root / f"diff-{cap}"
            root.mkdir()
            saved, self.root = self.root, root
            try:
                ops = CapOps(root, list(consumers), [], ssts=list(ssts), hproofs=dict(proofs))
                loop = self.m1loop(ops, dict(residual_depth=3, **({"h_batch_cap": cap} if cap else {})))
                ops.hgate = gate("h1")
                outs[cap] = self.answer_h(loop, loop.step(), "h1")
            finally:
                self.root = saved
        self.assertEqual(outs[None]["outcome"], "unresolved_h_no_proved_helper")   # stock: learning ends
        self.assertEqual((outs[2]["kind"], outs[2]["round"]), ("helper", 2))      # cap rule: one more batch


class TestConfiguration(Cap):
    def test_bounds_and_cli(self):
        ops = CapOps(self.root, [], [])
        for good in (2, 4, 6):
            loop = bc.Loop(self.root / f"ok-{good}", ops)
            self.assertEqual(loop.init(ops.job, m1=dict(ml.M1, residual_depth=3, h_batch_cap=good))["m1"]
                             ["h_batch_cap"], good)
        for bad in ({"h_batch_cap": 1}, {"h_batch_cap": 7}, {"h_batch_cap": True}, {"h_batch_cap": "4"},
                    {"h_batch_cap": 4, "residual_depth": None}, {"h_batch_cap": 4, "repair_refuted": True}):
            m1 = dict(dict(ml.M1, residual_depth=3), **bad)
            if m1.get("residual_depth") is None:
                m1.pop("residual_depth")
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bc.Loop(self.root / f"bad-{len(list((self.root).iterdir()))}", ops).init(ops.job, m1=m1)
        cli = self.root / "cli"
        bc.main(["init", "--loop", str(cli), "--job", str(ops.job), "--enable-m1", "--residual-depth", "3",
                 "--h-batch-cap", "4"], ops)
        self.assertEqual(json.loads((cli / bc.FILE).read_text())["m1"],
                         dict(bc.DEFAULT_M1, residual_depth=3, h_batch_cap=4))
        plain = self.root / "plain"
        bc.main(["init", "--loop", str(plain), "--job", str(ops.job), "--enable-m1", "--residual-depth", "3"], ops)
        self.assertEqual(json.loads((plain / bc.FILE).read_text())["m1"], dict(bc.DEFAULT_M1, residual_depth=3))
        with self.assertRaises(SystemExit):
            bc.main(["init", "--loop", str(self.root / "y"), "--job", str(ops.job), "--h-batch-cap", "4"], ops)

    def test_native_ops_passes_batch_only_when_given(self):
        seen = []

        class Native:
            def helper_sst(self, job, ws, consumer, target, depth=None, batch=None):
                seen.append((depth, batch))
                return "d", {}

        class ResidualOnly:
            def helper_sst(self, job, ws, consumer, target, depth=None):
                seen.append((depth, "old"))
                return "d", {}

        bc.NativeOps(Native(), object()).helper_sst("J", "W", "C", "rd", depth=3)
        bc.NativeOps(Native(), object()).helper_sst("J", "W", "C", "rd", depth=3, batch=3)
        bc.NativeOps(ResidualOnly(), object()).helper_sst("J", "W", "C", "rd", depth=3)
        with self.assertRaises(bc.RuntimeUnavailable):
            bc.NativeOps(ResidualOnly(), object()).helper_sst("J", "W", "C", "rd", depth=3, batch=3)
        self.assertEqual(seen, [(3, None), (3, 3), (3, "old")])

    def test_unattended_turn_caps(self):
        bound = {"arm": un.M1}
        info = {"policy": {"max_c_rounds": 2}, "m1": dict(bc.DEFAULT_M1, residual_depth=3)}
        self.assertEqual(un.turn_caps(bound, info), {"contract": 2, "helper": 2})     # stock residual unchanged
        info["m1"] = dict(bc.DEFAULT_M1, residual_depth=3, h_batch_cap=4)
        self.assertEqual(un.turn_caps(bound, info), {"contract": 2, "helper": 4})
        self.assertEqual((un.M1_MAX_TURNS, un.M1_RESIDUAL_MAX_TURNS), (5, 6))        # global ceilings unchanged


class TestNative(unittest.TestCase):
    def test_namespaces(self):
        self.assertEqual(native.local_prefix(None), "civ_lh_")
        self.assertEqual(native.local_prefix({"depth": 3}), "civ_lh2_")
        self.assertEqual(native.local_prefix({"depth": 3, "batch": 2}), "civ_lh2_")
        self.assertEqual(native.local_prefix({"depth": 3, "batch": 4}), "civ_lh4_")

    def test_residual_inputs(self):
        self.assertIsNone(native.residual_depth(None))
        self.assertEqual(native.residual_depth({"depth": 3}), 3)
        self.assertEqual(native.residual_depth({"depth": 3, "batch": 5}), 3)
        for bad in ({"depth": 3, "batch": 1}, {"depth": 3, "batch": 7}, {"depth": 3, "batch": True},
                    {"depth": 3, "other": 1}, {"batch": 3}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                native.residual_depth(bad)
        self.assertEqual([native.residual_mode(x) for x in (None, {"depth": 3}, {"depth": 3, "batch": 3})],
                         [False, True, "extended"])

    def test_helper_sst_needs_a_depth_for_a_batch(self):
        with self.assertRaises(ValueError):
            native.helper_sst("/nonexistent-job", "/ws", "/c", "rd", batch=3)


if __name__ == "__main__":
    unittest.main()
