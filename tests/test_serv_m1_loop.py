"""Offline tests for the M1 schedule of the SERV BC loop (`init --enable-m1`).

`M1Ops` is a TEST-ONLY stand-in (it extends test_serv_bc_loop.FakeOps) for the native consumer,
replay, C gate/provider and the consumer-local helper phases (SST, request, admission, H gate,
local proof). Its "retained evidence" lives in memory. It checks the loop's schedule, budgets,
bindings and stop reasons only; nothing here is native evidence, and no helper text is a candidate.
"""

import json
from pathlib import Path
import tempfile
import unittest

from civ import serv_bc_loop as bc
from civ.generation import digest
import test_serv_bc_loop as tl

CEX, PROVED, PENDING, SP = tl.CEX, tl.PROVED, tl.PENDING, tl.SP
DECLARED = {"model": "claude-opus-5-5", "effort": "high", "session_id": "test-session"}   # fixture strings
H_LAUNCHES = ("helper_sst", "helper_gate", "local_proof")
M1 = dict(bc.DEFAULT_M1)


class Interrupted(Exception):
    """TEST-ONLY: a step that stopped between two local proofs."""


class M1Ops(tl.FakeOps):
    """FakeOps plus TEST-ONLY helper phases. `ssts`, `hgates`, `hproofs` script the native answers."""

    def __init__(self, root, consumers, replays, ssts=("cti",), hgate=None, hproofs=None, interrupt=(), **kw):
        super().__init__(root, consumers, replays, **kw)
        self.ssts = list(ssts)
        self.hgate = hgate if hgate is not None else {"eligible": ["h1"], "baseline": "covered", "problems": []}
        self.hproofs = hproofs if hproofs is not None else {"h1": "proved_local"}
        self.interrupt = set(interrupt)   # candidate ids whose first local-proof launch is interrupted

    def consumer(self, job, ws, certified, local=None):
        self.calls.append(("consumer", list(certified), list(local or [])))
        contracts = [dict(c, provider_phase=str(Path(p).resolve()), provider_run_id=tl.run_id(p))
                     for p in certified for c in self.data[str(p)]["proved"]]
        record = {"contracts": contracts, "gate_required": True}
        if local:
            record["local_helpers"] = [{"proof_phase": str(Path(p).resolve())} for p in local]
        return self._phase("consumer", record, targets=self.consumers.pop(0)), {}

    def strictly_pending(self, row):
        return row["verdict"] == PENDING and row["trace"] is None

    def helper_sst(self, job, ws, consumer, target):
        self.calls.append(("helper_sst", str(consumer), target))
        return self._phase("sst", {"phase": "sst", "usable": True}, verdict=self.ssts.pop(0),
                           consumer=str(Path(consumer).resolve()), target=target), {}

    def revalidate_sst(self, job, ws, phase):
        data = self.data[str(phase)]
        return {"run_id": tl.run_id(phase), "verdict": data["verdict"], "consumer_phase": data["consumer"],
                "target": data["target"], "problems": ["fixture error"] if data["verdict"] == "error" else []}

    def helper_request(self, job, ws, sst):
        return json.dumps({"helper_request_for": str(Path(sst).name)}).encode()

    def helper_admission(self, job, ws, inputs):
        self.calls.append(("helper_admission", inputs["declared"]))
        if inputs["declared"] != DECLARED:
            raise ValueError("Provider evidence is not the declared trusted completed turn")
        if digest(Path(inputs["request"]).read_bytes()) != digest(self.helper_request(job, ws, inputs["sst_phase"])):
            raise ValueError("The helper request is not the one rebuilt from this SST")
        ids = json.loads(Path(inputs["response"]).read_text())["helpers"]
        if len(ids) > 2:
            raise ValueError("At most 2 local helpers in one batch")
        return {"admitted": [{"candidate_id": i} for i in ids]}

    def helper_gate(self, job, ws, sst, request, response, artifacts, declared):
        self.calls.append(("helper_gate", str(sst)))
        return self._phase("hgate", {"phase": "hgate", "usable": True}, sst=str(Path(sst).resolve()),
                           **self.hgate), {}

    def revalidate_helper_gate(self, job, ws, phase):
        data = self.data[str(phase)]
        return {"run_id": tl.run_id(phase), "sst_phase": data["sst"], "eligible": list(data["eligible"]),
                "baseline": data["baseline"], "problems": list(data["problems"])}

    def local_proof(self, job, ws, gate, candidate_id):
        if candidate_id in self.interrupt:   # TEST-ONLY: the step dies before this launch happens
            self.interrupt.discard(candidate_id)
            raise Interrupted(candidate_id)
        self.calls.append(("local_proof", candidate_id))
        return self._phase("hproof", {"phase": "hproof", "usable": True}, verdict=self.hproofs[candidate_id]), {}

    def revalidate_local_proof(self, job, ws, phase):
        verdict = self.data[str(phase)]["verdict"]
        return {"run_id": tl.run_id(phase), "verdict": verdict, "problems": ["x"] if verdict == "error" else []}

    def helper_calls(self):
        return [c for c in self.calls if c[0] in H_LAUNCHES]


class M1Case(tl.LoopCase):
    def m1loop(self, ops, m1=None, **policy):
        loop = bc.Loop(self.root / "loop", ops)
        loop.init(ops.job, m1=dict(M1, **(m1 or {})), **policy)
        return loop

    def helper_response(self, *ids):
        self.n += 1
        path = self.root / f"helpers-{self.n}.json"
        path.write_text(json.dumps({"helpers": list(ids)}))
        artifacts = self.root / f"artifacts-{self.n}"
        artifacts.mkdir()
        return path, artifacts

    def answer_h(self, loop, action, *ids, declared=DECLARED):
        self.assertEqual(action["kind"], "helper", action)
        path, artifacts = self.helper_response(*ids)
        return loop.step(path, action["request_sha256"], "test-fixture:not-model-output", artifacts, declared)


class TestSchedule(M1Case):
    def test_threshold_one_c_then_h_then_retry_then_c(self):
        ops = M1Ops(self.root, [{"rd": CEX, "pc": PENDING}] * 3 + [tl.both(PROVED)], [SP] * 3,
                    proves=[["c1"], ["c2"]], gate={"c1": "blocked", "c2": "blocked"})
        loop = self.m1loop(ops)
        first = loop.step()
        self.assertEqual((first["kind"], first["round"]), ("contract", 1))   # c_used 0 < t: C first
        second = self.answer(loop, first, ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual((second["kind"], second["round"], second["target"]), ("helper", 2, "pc"))
        third = self.answer_h(loop, second, "h1")
        self.assertEqual((third["kind"], third["round"]), ("contract", 3))   # retry, spurious CEX, C left
        r1, r2 = loop.data["rounds"][0], loop.data["rounds"][1]
        proof = r2["helper"]["proofs"]["h1"]
        self.assertEqual(r2["helper"]["outcome"], bc.H_PRODUCTIVE)
        self.assertNotIn("request", r2)
        consumers = [c for c in ops.calls if c[0] == "consumer"]
        self.assertEqual(consumers[2], ("consumer", [r1["provider"]], [proof]))   # retry: C plus local H
        done = self.answer(loop, third, ("c2", "o_rd_op == 1'b1"))
        self.assertEqual(done["outcome"], "proved_under_certified_contracts_and_local_helpers")
        self.assertEqual(consumers[2][2], [c for c in ops.calls if c[0] == "consumer"][3][2])   # H kept
        self.assertEqual((done["c_rounds_used"], done["h_batches_used"]), (2, 1))
        self.assertEqual(ops.count("request"), 2)
        kinds = [c["kind"] for c in done["native_calls"]]
        self.assertEqual(kinds.count("sst") + kinds.count("hgate") + kinds.count("hproof"), 3)

    def test_a_four_round_budget_interleaves_one_h_batch_and_never_reserves_an_extra_c(self):
        ops = M1Ops(self.root, [{"rd": CEX, "pc": PENDING}] * 5, [SP] * 5, proves=[["c1"], ["c2"], ["c3"]],
                    gate={"c1": "blocked", "c2": "blocked", "c3": "blocked", "c4": "not_blocked"})
        loop = self.m1loop(ops, {"h_after_c_rounds": 2}, max_c_rounds=4)
        action = self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))
        action = self.answer(loop, action, ("c2", "o_rd_op == 1'b1"))
        self.assertEqual((action["kind"], action["round"]), ("helper", 3))   # c_used 2 >= threshold
        action = self.answer_h(loop, action, "h1")
        self.assertEqual((action["kind"], action["round"]), ("contract", 4))  # C3 under C1, C2 and H
        action = self.answer(loop, action, ("c3", "o_alu_rd_sel == 3'b001"))
        self.assertEqual((action["kind"], action["round"]), ("contract", 5))
        done = self.answer(loop, action, ("c4", "o_rd_op == 1'b0"))           # blocks nothing
        self.assertEqual((done["outcome"], done["round"]), ("unresolved_c_rounds_exhausted", 6))
        self.assertEqual((done["c_rounds_used"], done["h_batches_used"]), (4, 1))
        rounds = loop.data["rounds"]
        self.assertEqual(len(rounds), loop.round_bound())                      # 4 C + 1 H + 1
        self.assertEqual([k for k, r in enumerate(rounds) if "request" in r], [0, 1, 3, 4])
        self.assertEqual([k for k, r in enumerate(rounds) if "helper" in r], [2])
        self.assertTrue(rounds[5]["reused_context"])
        self.assertEqual(rounds[5]["local"], [rounds[2]["helper"]["proofs"]["h1"]])
        self.assertEqual([bool(r.get("progress")) for r in rounds[:5]], [True, True, False, True, False])
        self.assertEqual((ops.count("request"), ops.count("consumer"), ops.count("helper_sst")), (4, 5, 1))

    def test_m1_threshold_follows_the_configured_c_budget(self):
        ops = M1Ops(self.root, [], [])
        self.assertEqual(self.m1loop(ops, {"h_after_c_rounds": 4}, max_c_rounds=4).data["m1"]["h_after_c_rounds"], 4)
        with self.assertRaises(ValueError):
            bc.Loop(self.root / "over", ops).init(ops.job, m1=dict(M1, h_after_c_rounds=5), max_c_rounds=4)
        with self.assertRaisesRegex(ValueError, "at most 4 C rounds"):   # the BC ceiling of 10 is not M1's
            bc.Loop(self.root / "five", ops).init(ops.job, m1=dict(M1), max_c_rounds=5)

    def test_threshold_two_spends_c_first_then_one_h_then_stops(self):
        ops = M1Ops(self.root, [{"rd": CEX, "pc": PENDING}] * 4, [SP] * 4, proves=[["c1"], ["c2"]],
                    gate={"c1": "blocked", "c2": "blocked"})
        loop = self.m1loop(ops, {"h_after_c_rounds": 2})
        a = loop.step()
        b = self.answer(loop, a, ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual(b["kind"], "contract")                              # c_used 1 < 2, C possible
        c = self.answer(loop, b, ("c2", "o_rd_op == 1'b1"))
        self.assertEqual((c["kind"], c["round"]), ("helper", 3))             # C budget spent
        done = self.answer_h(loop, c, "h1")
        self.assertEqual(done["outcome"], "unresolved_c_rounds_exhausted")
        self.assertEqual((done["round"], done["c_rounds_used"], done["h_batches_used"]), (4, 2, 1))
        self.assertEqual(ops.count("request"), 2)                            # total C never reset
        self.assertEqual(len(loop.data["rounds"]), loop.round_bound())

    def test_threshold_zero_tries_h_before_any_c(self):
        ops = M1Ops(self.root, [{"rd": CEX, "pc": PENDING}], [SP], ssts=["no_cti"])
        loop = self.m1loop(ops, {"h_after_c_rounds": 0})
        action = loop.step()
        self.assertEqual((action["kind"], action["round"]), ("contract", 1))  # H spent, same round C
        self.assertEqual(loop.data["rounds"][0]["helper"]["outcome"], "no_usable_cti")
        self.assertEqual(ops.count("helper_sst"), 1)

    def test_no_c_possible_takes_h_immediately(self):
        ops = M1Ops(self.root, [tl.both(PENDING), tl.both(PROVED)], [])
        loop = self.m1loop(ops)
        action = loop.step()
        self.assertEqual((action["kind"], action["target"]), ("helper", "rd"))
        done = self.answer_h(loop, action, "h1")
        self.assertEqual(done["outcome"], "proved_under_certified_contracts_and_local_helpers")
        self.assertEqual(ops.count("request"), 0)

    def test_pure_cex_trajectory_keeps_bc_behaviour(self):
        ops = M1Ops(self.root, [tl.both(CEX)] * 3, [SP] * 6, proves=[["c1"], ["c2"]],
                    gate={"c1": "blocked", "c2": "blocked"})
        loop = self.m1loop(ops)
        done = self.answer(loop, self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0")),
                           ("c2", "o_rd_op == 1'b1"))
        self.assertEqual(done["outcome"], "unresolved_c_rounds_exhausted")
        self.assertEqual(ops.helper_calls(), [])                             # nothing strictly pending
        self.assertEqual(ops.count("request"), 2)

    def test_genuine_violation_still_ends_before_any_decision(self):
        ops = M1Ops(self.root, [{"rd": CEX, "pc": PENDING}], ["original_violation_witness"])
        done = self.m1loop(ops, {"h_after_c_rounds": 0}).step()
        self.assertEqual(done["outcome"], "original_violation_witness")
        self.assertEqual(ops.helper_calls(), [])


class TestUnproductiveAndErrors(M1Case):
    def first_c(self, ops, loop):
        return self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))

    def test_unproductive_h_spends_the_batch_and_continues_with_remaining_c(self):
        cases = {"no_usable_cti": {"ssts": ["no_cti"]},
                 "no_admitted_helper": {},
                 "no_blocking_helper": {"hgate": {"eligible": [], "baseline": "covered", "problems": []}},
                 "no_proved_helper": {"hproofs": {"h1": "local_refuted"}},
                 "no_proved_helper ": {"hproofs": {"h1": "local_pending"}}}
        for reason, kw in cases.items():
            with self.subTest(reason=reason):
                root = Path(tempfile.mkdtemp(dir=self.root))
                ops = M1Ops(root, [{"rd": CEX, "pc": PENDING}] * 2, [SP] * 2, proves=[["c1"]],
                            gate={"c1": "blocked"}, **kw)
                loop = bc.Loop(root / "loop", ops)
                loop.init(ops.job, m1=dict(M1))
                action = self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))
                if action["kind"] == "helper":
                    action = self.answer_h(loop, action, *([] if reason == "no_admitted_helper" else ["h1"]))
                self.assertEqual((action["kind"], action["round"]), ("contract", 2), action)
                r2 = loop.data["rounds"][1]
                self.assertEqual(r2["helper"]["outcome"], reason.strip())
                self.assertIn("request", r2)                                 # same round, remaining C
                self.assertNotEqual(action.get("outcome"), "original_violation_witness")
                consumers = [c for c in ops.calls if c[0] == "consumer"]
                self.assertTrue(all(c[2] == [] for c in consumers))          # no local H was imported

    def test_unproductive_h_without_c_finishes_with_explicit_reason(self):
        ops = M1Ops(self.root, [tl.both(PENDING)], [], ssts=["no_cti"])
        done = self.m1loop(ops).step()
        self.assertEqual(done["outcome"], "unresolved_h_no_usable_cti")
        self.assertIn("Never an original-target bug", done["note"])
        self.assertEqual(ops.count("request"), 0)

    def test_native_errors_fail_closed_and_never_continue_or_rerun(self):
        cases = {"sst": {"ssts": ["error"]},
                 "hgate": {"hgate": {"eligible": ["h1"], "baseline": "covered", "problems": ["init readback"]}},
                 "hgate ": {"hgate": {"eligible": [], "baseline": "uncovered", "problems": []}},
                 "hproof": {"hproofs": {"h1": "error"}}}
        for stage, kw in cases.items():
            with self.subTest(stage=stage):
                root = Path(tempfile.mkdtemp(dir=self.root))
                ops = M1Ops(root, [{"rd": CEX, "pc": PENDING}] * 2, [SP] * 2, proves=[["c1"]],
                            gate={"c1": "blocked"}, **kw)
                loop = bc.Loop(root / "loop", ops)
                loop.init(ops.job, m1=dict(M1))
                action = self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))
                if action.get("kind") == "helper":
                    action = self.answer_h(loop, action, "h1")
                self.assertEqual((action["outcome"], action["stage"]), ("unresolved_helper_native_error", stage.strip()))
                self.assertNotIn("request", loop.data["rounds"][1])          # remaining C is not used
                launched = ops.helper_calls()
                self.assertEqual(loop.step()["outcome"], "unresolved_helper_native_error")
                self.assertEqual(ops.helper_calls(), launched)               # no blind rerun

    def test_helper_response_needs_the_declared_provider_turn(self):
        ops = M1Ops(self.root, [tl.both(PENDING)], [])
        loop = self.m1loop(ops)
        action = loop.step()
        path, artifacts = self.helper_response("h1")
        with self.assertRaisesRegex(ValueError, "declared provider turn"):
            loop.step(path, action["request_sha256"], "origin", artifacts)
        with self.assertRaisesRegex(ValueError, "artifact directory"):
            loop.step(path, action["request_sha256"], "origin", None, DECLARED)
        with self.assertRaisesRegex(ValueError, "declared trusted completed turn"):
            loop.step(path, action["request_sha256"], "origin", artifacts, dict(DECLARED, effort="medium"))
        self.assertNotIn("response", self.index()["rounds"][0]["helper"])   # nothing recorded
        self.assertEqual(ops.count("helper_gate"), 0)
        with self.assertRaisesRegex(ValueError, "answer the current request"):
            loop.step(path, "0" * 64, "origin", artifacts, DECLARED)
        tl_ops = M1Ops(Path(tempfile.mkdtemp(dir=self.root)), [tl.both(CEX)], [SP] * 2)
        c_loop = bc.Loop(tl_ops.job.parent / "loop", tl_ops)
        c_loop.init(tl_ops.job, m1=dict(M1))
        c_action = c_loop.step()
        with self.assertRaisesRegex(ValueError, "only with a helper response"):
            c_loop.step(self.response(("c1", "x")), c_action["request_sha256"], "o", None, DECLARED)

    def test_more_helpers_than_the_batch_allows_are_refused(self):
        ops = M1Ops(self.root, [tl.both(PENDING)], [])
        loop = self.m1loop(ops, {"max_helpers": 1})
        action = loop.step()
        with self.assertRaisesRegex(ValueError, "At most 1 helpers"):
            self.answer_h(loop, action, "h1", "h2")
        self.assertEqual(ops.count("helper_gate"), 0)


class TestBindingsAndState(M1Case):
    def test_retry_must_assume_exactly_the_proved_local_helpers(self):
        ops = M1Ops(self.root, [tl.both(PENDING), tl.both(PENDING)], [])
        loop = self.m1loop(ops)
        self.answer_h(loop, loop.step(), "h1")
        retry = Path(loop.data["rounds"][1]["consumer"])
        record = json.loads((retry / "record.json").read_text())
        (retry / "record.json").write_text(json.dumps(dict(record, local_helpers=[])))
        with self.assertRaisesRegex(ValueError, "local helpers"):
            loop.step()

    def test_a_later_unproved_local_record_drops_the_retry_binding(self):
        ops = M1Ops(self.root, [tl.both(PENDING), tl.both(PENDING)], [])
        loop = self.m1loop(ops)
        done = self.answer_h(loop, loop.step(), "h1")
        self.assertEqual(done["outcome"], "unresolved_h_batches_exhausted")
        proof = loop.data["rounds"][0]["helper"]["proofs"]["h1"]
        ops.data[proof]["verdict"] = "local_refuted"                         # the re-derivation changes
        before = self.index()
        with self.assertRaisesRegex(ValueError, "Stored outcome differs from its re-derivation"):
            loop.step()
        with self.assertRaisesRegex(ValueError, "Stored outcome differs from its re-derivation"):
            bc.Loop(self.root / "loop", ops).status()                          # read-only status refuses too
        self.assertEqual(self.index(), before)                                 # the accepted history is kept
        self.assertEqual(before["rounds"][0]["helper"]["outcome"], bc.H_PRODUCTIVE)

    def test_status_is_read_only_through_every_h_stage(self):
        ops = M1Ops(self.root, [tl.both(PENDING), tl.both(PENDING)], [])
        loop = self.m1loop(ops)
        self.assertEqual(bc.Loop(self.root / "loop", ops).status()["action"], "consumer")
        action = loop.step()
        before, launched = self.index(), list(ops.calls)
        status = bc.Loop(self.root / "loop", ops).status()
        self.assertEqual((status["status"], status["kind"]), ("awaiting_response", "helper"))
        self.assertEqual(self.index(), before)
        self.assertEqual([c for c in ops.calls if c[0] in tl.LAUNCHES + H_LAUNCHES],
                         [c for c in launched if c[0] in tl.LAUNCHES + H_LAUNCHES])
        self.assertEqual(loop.step()["request_sha256"], action["request_sha256"])   # idempotent wait

    def test_m1_never_inside_q_eq_h_and_configuration_bounds(self):
        ops = M1Ops(self.root, [], [])
        goal = {"global_run_dir": "/g", "candidate_id": "h_a", "helper_key": "k"}
        with self.assertRaisesRegex(ValueError, "No M1 local helpers inside a Q=H/M2 loop"):
            bc.Loop(self.root / "qh", ops).init(ops.job, goal, m1=dict(M1))
        self.assertFalse((self.root / "qh").exists())                        # refused before mkdir
        for bad in ({"max_h_batches": 2}, {"max_helpers": 3}, {"h_after_c_rounds": 3}, {"label": "tuned"},
                    {"h_after_c_rounds": True}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bc.Loop(self.root / f"bad-{len(list(self.root.iterdir()))}", ops).init(ops.job, m1=dict(M1, **bad))
        with self.assertRaises(ValueError):
            bc.Loop(self.root / "extra", ops).init(ops.job, m1=dict(M1, extra=1))
        loop = self.m1loop(ops)
        data = self.index()
        data["goal_binding"] = goal
        self.rewrite(data)
        with self.assertRaisesRegex(ValueError, "Q=H/M2"):
            loop.load()
        with self.assertRaisesRegex(ValueError, "Q=H consumer"):
            bc.NativeOps(object(), object()).consumer("J", "W", [], goal=goal, local=["P"])

    def test_round_bound_includes_exactly_one_h_round(self):
        ops = M1Ops(self.root, [], [])
        loop = self.m1loop(ops)
        self.assertEqual(loop.round_bound(), 2 + 1 + 1)
        data = self.index()
        data["rounds"] = [{}] * 5
        self.rewrite(data)
        with self.assertRaisesRegex(ValueError, "More rounds"):
            loop.step()

    def test_default_loop_state_and_report_are_unchanged(self):
        ops = M1Ops(self.root, [{"rd": PENDING, "pc": CEX}], ["unknown"])
        loop = bc.Loop(self.root / "loop", ops)
        data = loop.init(ops.job)
        self.assertEqual(set(data), {"schema", "loop", "job", "policy", "case_id", "boundary", "created_utc",
                                     "rounds", "log"})
        done = loop.step()
        self.assertEqual(done["outcome"], "unresolved_no_usable_cex")        # pending alone never triggers H
        self.assertEqual(ops.helper_calls(), [])
        for key in ("m1", "c_rounds_used", "h_batches_used"):
            self.assertNotIn(key, done)
        self.assertEqual(set(done["rounds"][0]), {"consumer", "replays", "certified", "blocking", "gate",
                                                  "provider", "outcome", "progress", "reused_context"})
        self.assertEqual([c for c in ops.calls if c[0] == "consumer"][0], ("consumer", [], []))


class TestReuseAndResume(M1Case):
    """Retained H across a reused context, the C cap, exact subsets and resume."""

    def test_retained_h_then_unproductive_c_reuses_the_context_and_respects_the_cap(self):
        ops = M1Ops(self.root, [{"rd": CEX, "pc": PENDING}] * 3, [SP] * 3, proves=[["c1"]],
                    gate={"c1": "blocked", "c2": "not_blocked"})
        loop = self.m1loop(ops)
        b = self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))       # C1 certified
        c = self.answer_h(loop, b, "h1")                                      # H productive
        self.assertEqual((c["kind"], c["round"]), ("contract", 3))            # C2 under C1 + H
        done = self.answer(loop, c, ("c2", "o_rd_op == 1'b1"))                # C2 blocks nothing
        self.assertEqual(done["outcome"], "unresolved_c_rounds_exhausted")    # total C 2: no C3
        rounds = loop.data["rounds"]
        self.assertEqual(len(rounds), loop.round_bound())
        self.assertTrue(rounds[3]["reused_context"])
        self.assertEqual(rounds[3]["consumer"], rounds[2]["consumer"])
        self.assertEqual(rounds[3]["local"], rounds[2]["local"])
        self.assertEqual(rounds[3]["local"], [rounds[1]["helper"]["proofs"]["h1"]])
        self.assertEqual((ops.count("consumer"), ops.count("request")), (3, 2))   # no extra native consumer
        self.assertNotIn("request", rounds[3])

    def test_threshold_zero_h_first_then_unproductive_c1_reuse_c2_and_the_cap(self):
        ops = M1Ops(self.root, [{"rd": CEX, "pc": PENDING}] * 2, [SP] * 2,
                    gate={"c1": "not_blocked", "c2": "not_blocked"})
        loop = self.m1loop(ops, {"h_after_c_rounds": 0})
        first = loop.step()
        self.assertEqual((first["kind"], first["round"]), ("helper", 1))
        c1 = self.answer_h(loop, first, "h1")
        self.assertEqual((c1["kind"], c1["round"]), ("contract", 2))
        c2 = self.answer(loop, c1, ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual((c2["kind"], c2["round"]), ("contract", 3))          # reused context, C left
        done = self.answer(loop, c2, ("c2", "o_rd_op == 1'b1"))
        self.assertEqual((done["outcome"], done["round"]), ("unresolved_c_rounds_exhausted", 4))
        rounds = loop.data["rounds"]
        proof = rounds[0]["helper"]["proofs"]["h1"]
        for k in (2, 3):
            self.assertTrue(rounds[k]["reused_context"])
            self.assertEqual(rounds[k]["local"], [proof])
        self.assertEqual((ops.count("consumer"), ops.count("request"), ops.count("helper_sst")), (2, 2, 1))
        self.assertEqual(len(rounds), loop.round_bound())

    def test_a_consumer_with_an_unclaimed_local_helper_is_refused(self):
        for m1 in (None, dict(M1)):
            with self.subTest(m1=m1):
                root = Path(tempfile.mkdtemp(dir=self.root))
                ops = M1Ops(root, [tl.both(CEX)], [SP] * 2)
                loop = bc.Loop(root / "loop", ops)
                loop.init(ops.job, **({"m1": m1} if m1 else {}))
                loop.step()
                consumer = Path(loop.data["rounds"][0]["consumer"])
                record = json.loads((consumer / "record.json").read_text())
                record["local_helpers"] = [{"proof_phase": str(ops.job / "phases" / "hproof-0123456789ab")}]
                (consumer / "record.json").write_text(json.dumps(record))
                with self.assertRaisesRegex(ValueError, "does not assume exactly this round's local helpers"):
                    loop.step()

    def test_mixed_two_helpers_retain_exactly_the_proved_subset(self):
        ops = M1Ops(self.root, [tl.both(PENDING), tl.both(PROVED)], [],
                    hgate={"eligible": ["h1", "h2"], "baseline": "covered", "problems": []},
                    hproofs={"h1": "local_refuted", "h2": "proved_local"})
        loop = self.m1loop(ops)
        done = self.answer_h(loop, loop.step(), "h1", "h2")
        self.assertEqual(done["outcome"], "proved_under_certified_contracts_and_local_helpers")
        proofs = loop.data["rounds"][0]["helper"]["proofs"]
        self.assertEqual([c for c in ops.calls if c[0] == "local_proof"], [("local_proof", "h1"), ("local_proof", "h2")])
        self.assertEqual([c for c in ops.calls if c[0] == "consumer"][1][2], [proofs["h2"]])   # refuted h1 dropped
        self.assertEqual(loop.data["rounds"][1]["local"], [proofs["h2"]])

    def test_a_fresh_loop_resumes_after_one_of_two_proofs_without_duplicate_calls(self):
        ops = M1Ops(self.root, [tl.both(PENDING), tl.both(PROVED)], [],
                    hgate={"eligible": ["h1", "h2"], "baseline": "covered", "problems": []},
                    hproofs={"h1": "proved_local", "h2": "proved_local"}, interrupt={"h2"})
        self.m1loop(ops)
        action = bc.Loop(self.root / "loop", ops).step()
        with self.assertRaises(Interrupted):
            self.answer_h(bc.Loop(self.root / "loop", ops), action, "h1", "h2")
        self.assertEqual(list(self.index()["rounds"][0]["helper"]["proofs"]), ["h1"])
        status = bc.Loop(self.root / "loop", ops).status()
        self.assertEqual((status["status"], status["action"]), ("next", "helper_proof_h2"))
        done = bc.Loop(self.root / "loop", ops).step()
        self.assertEqual(done["outcome"], "proved_under_certified_contracts_and_local_helpers")
        self.assertEqual([c[0] for c in ops.helper_calls()], ["helper_sst", "helper_gate", "local_proof", "local_proof"])
        self.assertEqual([c[1] for c in ops.calls if c[0] == "local_proof"], ["h1", "h2"])   # h1 never relaunched
        self.assertEqual(ops.count("consumer"), 2)
        proofs = self.index()["rounds"][0]["helper"]["proofs"]
        self.assertEqual(self.index()["rounds"][1]["local"], [proofs["h1"], proofs["h2"]])


class TestCli(M1Case):
    def test_enable_m1_flags(self):
        ops = M1Ops(self.root, [], [])
        loop_dir = self.root / "cli"
        self.assertEqual(bc.main(["init", "--loop", str(loop_dir), "--job", str(ops.job), "--enable-m1"], ops), 0)
        self.assertEqual(json.loads((loop_dir / bc.FILE).read_text())["m1"], bc.DEFAULT_M1)
        other = self.root / "cli2"
        bc.main(["init", "--loop", str(other), "--job", str(ops.job), "--enable-m1", "--h-after-c-rounds", "2",
                 "--max-helpers", "1", "--m1-label", "matched"], ops)
        self.assertEqual(json.loads((other / bc.FILE).read_text())["m1"],
                         {"h_after_c_rounds": 2, "max_helpers": 1, "max_h_batches": 1, "label": "matched"})
        with self.assertRaises(SystemExit):
            bc.main(["init", "--loop", str(self.root / "cli3"), "--job", str(ops.job), "--h-after-c-rounds", "1"], ops)
        self.assertFalse((self.root / "cli3").exists())
        plain = self.root / "cli4"
        bc.main(["init", "--loop", str(plain), "--job", str(ops.job)], ops)
        self.assertNotIn("m1", json.loads((plain / bc.FILE).read_text()))
        with self.assertRaises(SystemExit):
            bc.main(["step", "--loop", str(plain), "--declared-model", "m"], ops)


if __name__ == "__main__":
    unittest.main()
