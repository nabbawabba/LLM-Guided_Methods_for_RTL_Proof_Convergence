"""Offline tests for the opt-in M1 residual-depth batch (`init --enable-m1 --residual-depth k`).

Loop level: `ResidualOps` extends test_serv_m1_loop.M1Ops (TEST-ONLY in-memory phases) with the native
`helper_sst(..., depth=)` keyword and the SST record's `residual` field. Native level: the production
`helper_sst` on the hand-written runner records of test_serv_m1_native. Nothing here is native evidence and
no helper text is a candidate.
"""

import json
from pathlib import Path
import unittest

from civ import serv_bc_loop as bc
from civ import serv_helper_request as hreq
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
from civ import unattended as un
import test_serv_bc_loop as tl
import test_serv_global as tg
import test_serv_m1_loop as ml
import test_serv_m1_native as mn
import test_unattended_m1 as um

CEX, PROVED, PENDING, SP = tl.CEX, tl.PROVED, tl.PENDING, tl.SP


class ResidualOps(ml.M1Ops):
    """M1Ops with the residual SST keyword (TEST-ONLY)."""

    def helper_sst(self, job, ws, consumer, target, depth=None):
        self.calls.append(("helper_sst", str(consumer), target, depth))
        extra = {"residual": {"depth": depth}} if depth is not None else {}
        return self._phase("sst", {"phase": "sst", "usable": True}, verdict=self.ssts.pop(0),
                           consumer=str(Path(consumer).resolve()), target=target, **extra), {}

    def revalidate_sst(self, job, ws, phase):
        out = super().revalidate_sst(job, ws, phase)
        if "residual" in self.data[str(phase)]:
            out["residual"] = dict(self.data[str(phase)]["residual"])
        return out

    def ssts_called(self):
        return [c for c in self.calls if c[0] == "helper_sst"]


class Residual(ml.M1Case):
    def rloop(self, ops, depth=3, **m1):
        return self.m1loop(ops, dict(m1, residual_depth=depth))


class TestSchedule(Residual):
    def test_productive_batch_pending_retry_no_c_takes_one_residual_batch(self):
        ops = ResidualOps(self.root, [tl.both(PENDING), tl.both(PENDING), tl.both(PROVED)], [],
                          ssts=["cti", "cti"], hproofs={"h1": "proved_local", "h2": "proved_local"})
        loop = self.rloop(ops)
        first = loop.step()
        self.assertEqual((first["kind"], first["round"], first["target"]), ("helper", 1, "rd"))
        second = self.answer_h(loop, first, "h1")
        self.assertEqual((second["kind"], second["round"], second["target"]), ("helper", 2, "rd"))
        rounds = loop.data["rounds"]
        self.assertNotIn("residual", rounds[0]["helper"])                     # the ordinary batch is unchanged
        self.assertEqual(rounds[1]["helper"]["residual"], {"depth": 3})
        self.assertEqual(rounds[1]["local"], [rounds[0]["helper"]["proofs"]["h1"]])   # driven from the retry
        self.assertEqual([c[3] for c in ops.ssts_called()], [None, 3])
        ops.hgate = {"eligible": ["h2"], "baseline": "covered", "problems": []}
        done = self.answer_h(loop, second, "h2")
        self.assertEqual(done["outcome"], "proved_under_certified_contracts_and_local_helpers")
        rounds = loop.data["rounds"]                                         # step() reloads the index
        consumers = [c for c in ops.calls if c[0] == "consumer"]
        self.assertEqual(consumers[2][2], [rounds[0]["helper"]["proofs"]["h1"], rounds[1]["helper"]["proofs"]["h2"]])
        self.assertEqual(done["h_batches_used"], 2)
        self.assertEqual(loop.round_bound(), 2 + 1 + 1 + 1)

    def test_the_residual_batch_is_used_at_most_once(self):
        ops = ResidualOps(self.root, [tl.both(PENDING)] * 3, [], ssts=["cti", "cti"],
                          hproofs={"h1": "proved_local", "h2": "proved_local"})
        loop = self.rloop(ops)
        second = self.answer_h(loop, loop.step(), "h1")
        ops.hgate = {"eligible": ["h2"], "baseline": "covered", "problems": []}
        done = self.answer_h(loop, second, "h2")
        self.assertEqual(done["outcome"], "unresolved_h_batches_exhausted")
        self.assertEqual(len(ops.ssts_called()), 2)
        self.assertEqual(loop.step()["outcome"], "unresolved_h_batches_exhausted")
        self.assertEqual(len(ops.ssts_called()), 2)                            # no third batch, no rerun

    def test_an_unproductive_first_batch_never_triggers_it(self):
        ops = ResidualOps(self.root, [tl.both(PENDING)], [], ssts=["no_cti"])
        done = self.rloop(ops).step()
        self.assertEqual(done["outcome"], "unresolved_h_no_usable_cti")
        self.assertEqual(len(ops.ssts_called()), 1)

    def test_c_first_when_a_c_step_is_possible(self):
        ops = ResidualOps(self.root, [{"rd": PENDING, "pc": CEX}] * 3, [SP] * 3, ssts=["cti"],
                          proves=[["c1"]], gate={"c1": "blocked"})
        loop = self.rloop(ops, h_after_c_rounds=0)
        first = loop.step()
        self.assertEqual((first["kind"], first["round"]), ("helper", 1))
        second = self.answer_h(loop, first, "h1")
        self.assertEqual((second["kind"], second["round"]), ("contract", 2))   # C possible: no residual yet
        self.assertEqual(len(ops.ssts_called()), 1)

    def test_only_the_same_driving_target(self):
        ops = ResidualOps(self.root, [tl.both(PENDING), {"rd": PROVED, "pc": PENDING}], [], ssts=["cti"])
        loop = self.rloop(ops)
        done = self.answer_h(loop, loop.step(), "h1")                         # batch on rd; retry proves rd
        self.assertEqual(done["outcome"], "unresolved_h_batches_exhausted")   # pc pending is another goal
        self.assertEqual(len(ops.ssts_called()), 1)

    def test_status_is_read_only_while_the_residual_request_waits(self):
        ops = ResidualOps(self.root, [tl.both(PENDING), tl.both(PENDING)], [], ssts=["cti", "cti"])
        loop = self.rloop(ops)
        waiting = self.answer_h(loop, loop.step(), "h1")
        before, calls = self.index(), list(ops.calls)
        status = bc.Loop(self.root / "loop", ops).status()
        self.assertEqual((status["status"], status["kind"], status["round"]), ("awaiting_response", "helper", 2))
        self.assertEqual(self.index(), before)
        self.assertEqual([c for c in ops.calls if c[0] in ml.H_LAUNCHES], [c for c in calls if c[0] in ml.H_LAUNCHES])
        self.assertEqual(loop.step()["request_sha256"], waiting["request_sha256"])

    def test_a_stored_depth_or_record_drift_refuses(self):
        ops = ResidualOps(self.root, [tl.both(PENDING), tl.both(PENDING)], [], ssts=["cti", "cti"])
        loop = self.rloop(ops)
        self.answer_h(loop, loop.step(), "h1")
        data = self.index()
        data["rounds"][1]["helper"]["residual"] = {"depth": 4}
        self.rewrite(data)
        with self.assertRaisesRegex(ValueError, "another target or depth|not this round's SST"):
            bc.Loop(self.root / "loop", ops).step()


class PinnedResidualOps(ResidualOps):
    """ResidualOps with the job's driving pin (as test_driving_property.PinnedM1Ops)."""

    def __init__(self, *a, pin=None, **kw):
        super().__init__(*a, **kw)
        self.pin = pin

    def check_job(self, job):
        record = super().check_job(job)
        return dict(record, **({h.DRIVING_PROPERTY: self.pin} if self.pin else {}))


class TestDrivingProperty(Residual):
    def test_the_residual_batch_follows_a_pc_pin(self):
        ops = PinnedResidualOps(self.root, [tl.both(PENDING), tl.both(PENDING)], [], ssts=["cti", "cti"], pin="pc")
        loop = self.rloop(ops)
        first = loop.step()
        self.assertEqual(first["target"], "pc")                               # rd is pending but not pinned
        second = self.answer_h(loop, first, "h1")
        self.assertEqual((second["kind"], second["target"]), ("helper", "pc"))
        self.assertEqual([(c[2], c[3]) for c in ops.ssts_called()], [("pc", None), ("pc", 3)])

    def test_a_rd_pin_with_only_pc_pending_takes_no_residual_batch(self):
        ops = PinnedResidualOps(self.root, [tl.both(PENDING), {"rd": PROVED, "pc": PENDING}], [], ssts=["cti"],
                                pin="rd")
        loop = self.rloop(ops)
        done = self.answer_h(loop, loop.step(), "h1")
        self.assertEqual(done["outcome"], "unresolved_no_usable_cex")         # the pinned rd closed; pc never drives
        self.assertEqual(len(ops.ssts_called()), 1)


class TestConfiguration(Residual):
    def test_bounds_cli_and_default_unchanged(self):
        ops = ResidualOps(self.root, [], [])
        for good in (2, 3, 6):
            loop = bc.Loop(self.root / f"ok-{good}", ops)
            self.assertEqual(loop.init(ops.job, m1=dict(ml.M1, residual_depth=good))["m1"]["residual_depth"], good)
        for bad in (1, 7, True, "3", None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bc.Loop(self.root / f"bad-{bad}", ops).init(ops.job, m1=dict(ml.M1, residual_depth=bad))
        cli = self.root / "cli"
        bc.main(["init", "--loop", str(cli), "--job", str(ops.job), "--enable-m1", "--residual-depth", "3"], ops)
        self.assertEqual(json.loads((cli / bc.FILE).read_text())["m1"], dict(bc.DEFAULT_M1, residual_depth=3))
        plain = self.root / "plain"
        bc.main(["init", "--loop", str(plain), "--job", str(ops.job), "--enable-m1"], ops)
        self.assertEqual(json.loads((plain / bc.FILE).read_text())["m1"], bc.DEFAULT_M1)   # no new key by default
        with self.assertRaises(SystemExit):
            bc.main(["init", "--loop", str(self.root / "x"), "--job", str(ops.job), "--residual-depth", "3"], ops)
        self.assertEqual(bc.Loop(plain, ops).load()["m1"], bc.DEFAULT_M1)

    def test_native_ops_passes_depth_only_when_given(self):
        seen = []

        class Native:
            def helper_sst(self, job, ws, consumer, target, depth=None):
                seen.append(depth)
                return "d", {}

        class OldNative:
            def helper_sst(self, job, ws, consumer, target):
                seen.append("old")
                return "d", {}

        bc.NativeOps(Native(), object()).helper_sst("J", "W", "C", "rd")
        bc.NativeOps(Native(), object()).helper_sst("J", "W", "C", "rd", depth=3)
        bc.NativeOps(OldNative(), object()).helper_sst("J", "W", "C", "rd")    # the default path needs no keyword
        with self.assertRaises(bc.RuntimeUnavailable):
            bc.NativeOps(OldNative(), object()).helper_sst("J", "W", "C", "rd", depth=3)
        self.assertEqual(seen, [None, 3, "old"])

    def test_unattended_counts_one_more_helper_turn_only_for_a_residual_loop(self):
        bound = {"arm": un.M1}
        info = {"policy": {"max_c_rounds": 2}, "m1": dict(bc.DEFAULT_M1)}
        self.assertEqual(un.turn_caps(bound, info), {"contract": 2, "helper": 1})
        info["m1"] = dict(bc.DEFAULT_M1, residual_depth=3)
        self.assertEqual(un.turn_caps(bound, info), {"contract": 2, "helper": 2})
        self.assertEqual(un.M1_MAX_TURNS, 5)                                   # unchanged global ceiling


class TestRequestBlock(unittest.TestCase):
    HELPERS = [{"id": "h_a", "expression": "x == 1'b0", "proof_run_id": "p", "gate_run_id": "g"}]

    def test_block_is_facts_only_and_bounded(self):
        block = hreq.residual_block(self.HELPERS, "retry")
        self.assertEqual(set(block), {"assumed_local_helpers", "trace_constraints", "retries_with_assumed_helpers",
                                      "gate_and_proof"})
        self.assertIn("certified contracts only", block["gate_and_proof"])
        self.assertEqual(hreq.residual_helpers(self.HELPERS, "consumer"), self.HELPERS)
        for bad, scope in ((self.HELPERS, "global"), ([], "consumer"), (self.HELPERS * (hreq.MAX_ASSUMED_LOCAL + 1), "consumer"),
                           ([dict(self.HELPERS[0], extra="1")], "consumer")):
            with self.subTest(bad=bad, scope=scope), self.assertRaises(ValueError):
                hreq.residual_helpers(bad, scope)


class TestNativeResidualSst(mn.M1Native):
    def productive_retry(self):
        c0, sst_dir, turn, gate_dir, proof_dir = self.chain()
        retry = self.consumer({"rd": "proven", "pc": "time_limit"}, [proof_dir], local=["civ_lh_h_a"])
        return c0, retry, proof_dir

    def test_residual_sst_assumes_the_local_helpers_at_the_given_depth(self):
        c0, retry, _ = self.productive_retry()
        launches = len(self.runs.launches)
        with self.assertRaisesRegex(ValueError, "only from a retry consumer"):
            native.helper_sst(self.job, self.root, c0, "pc", depth=3)
        with self.assertRaisesRegex(ValueError, "One local-helper batch only"):
            native.helper_sst(self.job, self.root, retry, "pc")              # the default path is unchanged
        with self.assertRaisesRegex(ValueError, "SST depth"):
            native.helper_sst(self.job, self.root, retry, "pc", depth=7)
        self.assertEqual(len(self.runs.launches), launches)                    # every refusal before any call
        events = mn.context_events(local=["civ_lh_h_a"]) + [tg.record(
            h.TARGETS["pc"], "sst", "undetermined", raw_reason="return_value determined_or_skipped num_sst_traces 1",
            sst="1", trace_id="1"), {"event": "trace", "trace_id": "1", "tag": "SST", "waveform": "cti.vcd"},
            {"event": "sst_trace_info", "trace_id": "1", "length": "3"}, *tg.SIGNALS]
        self.runs.queue.append((events, {"cti-signals.vcd": mn.VCD, "cti.vcd": mn.VCD}))
        sst_dir, record = native.helper_sst(self.job, self.root, retry, "pc", depth=3)
        script = (sst_dir / "script.tcl").read_text()
        self.assertIn(f"assume -name civ_lh_h_a {{{mn.H1}}}", script)
        self.assertIn("-sst 3 ", script)
        self.assertNotIn("-sst 2 ", script)
        self.assertEqual(json.loads((sst_dir / native.SST_INPUT).read_text())["residual"], {"depth": 3})
        self.assertEqual((record.get("residual"), record.get("local")), ({"depth": 3}, ["civ_lh_h_a"]))
        self.assertEqual(native.local_prefix(None), "civ_lh_")
        self.assertEqual(native.local_prefix({"depth": 3}), "civ_lh2_")

    def test_default_sst_script_is_byte_identical(self):
        self.assertEqual(native.sst_script(self.job, mn.D, [], "pc"),
                         native.sst_script(self.job, mn.D, [], "pc", (), None))


class ResidualTurn(um.M1Base):
    """The explicit `civ.unattended run --residual-turn`: 6 turns only for a 4-C loop with --residual-depth."""
    RESIDUAL = dict(um.M1_POLICY, residual_depth=3)

    def reprepare(self, script, **kwargs):
        um.M1Refusals.prepare_again(self, script, **kwargs)

    def bound(self, case):
        return json.loads((self.case_dir(case) / "case.json").read_text())["bound"]

    def test_default_cases_keep_their_bound_and_ceiling(self):
        self.prepare([("helper", 1)], max_c_rounds=4, m1=self.RESIDUAL)
        with self.assertRaisesRegex(un.Refused, "max_turns must be 1..5 "):
            self.run_case("no-flag", max_turns=6)                             # no setting: unchanged ceiling
        self.run_case("default", max_turns=5)
        self.assertNotIn(un.RESIDUAL_TURN, self.bound("default"))             # persisted default bytes unchanged
        self.assertEqual(un.M1_MAX_TURNS, 5)

    def test_six_turns_only_for_a_four_c_residual_loop(self):
        self.prepare([("helper", 1)], max_c_rounds=4, m1=self.RESIDUAL)
        self.run_case("six", max_turns=6, residual_turn=True)
        self.assertTrue(self.bound("six")[un.RESIDUAL_TURN])
        with self.assertRaisesRegex(un.Refused, "max_turns must be 1..6 "):
            self.run_case("seven", max_turns=7, residual_turn=True)
        self.reprepare([("helper", 1)], max_c_rounds=4)                       # one-batch 4-C loop
        with self.assertRaisesRegex(un.Refused, "needs an M1 loop initialized with --residual-depth"):
            self.run_case("one-batch", max_turns=6, residual_turn=True)
        with self.assertRaisesRegex(un.Refused, "max_turns must be 1..5 "):
            self.run_case("one-batch-default", max_turns=6)
        self.reprepare([("helper", 1)], max_c_rounds=2, m1=self.RESIDUAL)     # 2 C + 2 H = 4 turns
        with self.assertRaisesRegex(un.Refused, "per-kind bounds"):
            self.run_case("two-c", max_turns=6, residual_turn=True)

    def test_bc_never_and_an_existing_case_cannot_gain_the_turn(self):
        self.prepare([("helper", 1)], max_c_rounds=4, m1=self.RESIDUAL)
        with self.assertRaisesRegex(un.Refused, "M1 only"):
            self.run_case("bc", arm=un.ARM, max_turns=4, residual_turn=True)
        self.run_case("bound-five", max_turns=5)
        with self.assertRaisesRegex(un.Refused, "bound to other"):
            self.run_case("bound-five", max_turns=5, residual_turn=True)


if __name__ == "__main__":
    unittest.main()
