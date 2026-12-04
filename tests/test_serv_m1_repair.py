"""Offline tests for the opt-in M1 refutation repair (`init --enable-m1 --repair-refuted`).

Loop level: `RepairOps` extends test_serv_m1_residual.ResidualOps (TEST-ONLY in-memory phases) with the native
`repair_of` keyword and refuted proofs that carry (or lack) their `lh_trace`. Native level: the production
`refutation_feedback` / `helper_bundle(repair_of=)` on test_serv_m1_native's hand-written runner records, with the
real request-layer `feedback` / `referenced_bases`. Nothing here is native evidence; helper texts are fixtures.
"""

import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from civ import serv_bc_loop as bc
from civ import serv_helper_request as real_request
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
from civ import unattended as un
from civ.generation import digest
import test_serv_bc_loop as tl
import test_serv_global as tg
import test_serv_m1_loop as ml
import test_serv_m1_native as mn
import test_serv_m1_residual as rr

PENDING, PROVED, CEX, SP = tl.PENDING, tl.PROVED, tl.CEX, tl.SP
TRACE = {"event": "lh_trace", "property": "x", "trace_id": "1", "waveform": "lh-cex.vcd"}


class RepairOps(rr.ResidualOps):
    """TEST-ONLY: proofs scripted per candidate; refuted ones carry a trace unless listed in `untraced`."""

    def __init__(self, *a, untraced=(), **kw):
        super().__init__(*a, **kw)
        self.untraced, self.requests, self.gates = set(untraced), [], []

    def helper_request(self, job, ws, sst, repair_of=None):
        self.requests.append(list(repair_of) if repair_of else None)
        return json.dumps({"helper_request_for": Path(sst).name,
                           "repair_of": [Path(p).name for p in repair_of or []]}).encode()

    def helper_admission(self, job, ws, inputs):
        self.calls.append(("helper_admission", inputs["declared"]))
        expected = self.helper_request(job, ws, inputs["sst_phase"], inputs.get("repair_of"))
        self.requests.pop()                                   # the re-derivation is not a new request
        if digest(Path(inputs["request"]).read_bytes()) != digest(expected):
            raise ValueError("The helper request is not the one rebuilt from this SST")
        return {"admitted": [{"candidate_id": i} for i in json.loads(Path(inputs["response"]).read_text())["helpers"]]}

    def helper_gate(self, job, ws, sst, request, response, artifacts, declared, repair_of=None):
        self.gates.append(list(repair_of) if repair_of else None)
        return super().helper_gate(job, ws, sst, request, response, artifacts, declared)

    def local_proof(self, job, ws, gate, candidate_id):
        path, record = super().local_proof(job, ws, gate, candidate_id)
        self.data[str(path)]["candidate"] = candidate_id
        return path, record

    def revalidate_local_proof(self, job, ws, phase):
        out = super().revalidate_local_proof(job, ws, phase)
        if out["verdict"] == "local_refuted" and self.data[str(phase)].get("candidate") not in self.untraced:
            out["trace"] = dict(TRACE)
        return out


class Repair(ml.M1Case):
    def rloop(self, ops, **m1):
        return self.m1loop(ops, dict(m1, repair_refuted=True))

    def two(self, eligible=("h1", "h2")):
        return {"eligible": list(eligible), "baseline": "covered", "problems": []}


class TestSchedule(Repair):
    def test_all_refuted_no_c_takes_one_repair_on_the_same_cti(self):
        ops = RepairOps(self.root, [tl.both(PENDING), tl.both(PROVED)], [], ssts=["cti"], hgate=self.two(),
                        hproofs={"h1": "local_refuted", "h2": "local_refuted", "h3": "proved_local"})
        loop = self.rloop(ops)
        second = self.answer_h(loop, loop.step(), "h1", "h2")
        self.assertEqual((second["kind"], second["round"], second["target"]), ("helper", 2, "rd"))
        rounds = loop.data["rounds"]
        self.assertEqual(rounds[0]["helper"]["outcome"], "no_proved_helper")
        repair = rounds[1]["helper"]
        self.assertEqual(repair["sst"], rounds[0]["helper"]["sst"])           # the same paid CTI, no new SST
        self.assertEqual(repair["repair"], {"of_round": 1, "proofs": [rounds[0]["helper"]["proofs"][c]
                                                                      for c in ("h1", "h2")]})
        self.assertTrue(rounds[1]["reused_context"])
        self.assertEqual(len(ops.ssts_called()), 1)
        self.assertNotEqual(second["request_sha256"], digest(Path(rounds[0]["helper"]["request"]["path"]).read_bytes()))
        ops.hgate = {"eligible": ["h3"], "baseline": "covered", "problems": []}
        done = self.answer_h(loop, second, "h3")
        self.assertEqual(done["outcome"], "proved_under_certified_contracts_and_local_helpers")
        rounds = loop.data["rounds"]
        self.assertEqual(ops.gates, [None, rounds[1]["helper"]["repair"]["proofs"]])
        self.assertEqual(rounds[2]["local"], [rounds[1]["helper"]["proofs"]["h3"]])
        self.assertEqual(loop.round_bound(), 2 + 1 + 1 + 1)
        self.assertEqual(done["h_batches_used"], 2)

    def test_pending_untraced_or_productive_batches_never_repair(self):
        cases = {"pending": dict(hproofs={"h1": "local_refuted", "h2": "local_pending"}),
                 "untraced": dict(hproofs={"h1": "local_refuted", "h2": "local_refuted"}, untraced={"h2"})}
        for name, kw in cases.items():
            with self.subTest(name=name):
                root = Path(tempfile.mkdtemp(dir=self.root))
                ops = RepairOps(root, [tl.both(PENDING)], [], ssts=["cti"], hgate=self.two(), **kw)
                loop = bc.Loop(root / "loop", ops)
                loop.init(ops.job, m1=dict(ml.M1, repair_refuted=True))
                done = self.answer_h(loop, loop.step(), "h1", "h2")
                self.assertEqual(done["outcome"], "unresolved_h_no_proved_helper")
                self.assertEqual((set(ops.requests), ops.gates), ({None}, [None]))
        ops = RepairOps(self.root, [tl.both(PENDING), tl.both(PROVED)], [], ssts=["cti"], hgate=self.two(),
                        hproofs={"h1": "local_refuted", "h2": "proved_local"})
        loop = bc.Loop(self.root / "mixed", ops)
        loop.init(ops.job, m1=dict(ml.M1, repair_refuted=True))
        done = self.answer_h(loop, loop.step(), "h1", "h2")
        self.assertEqual(done["outcome"], "proved_under_certified_contracts_and_local_helpers")   # existing path
        self.assertEqual((set(ops.requests), ops.gates), ({None}, [None]))

    def test_c_first_and_used_at_most_once(self):
        ops = RepairOps(self.root, [{"rd": PENDING, "pc": CEX}] * 2, [SP] * 2, ssts=["cti"], hgate=self.two(),
                        hproofs={"h1": "local_refuted", "h2": "local_refuted"}, proves=[["c1"]], gate={"c1": "blocked"})
        loop = self.rloop(ops, h_after_c_rounds=0)
        action = self.answer_h(loop, loop.step(), "h1", "h2")
        self.assertEqual((action["kind"], action["round"]), ("contract", 1))   # C possible: no repair
        self.assertEqual((set(ops.requests), ops.gates), ({None}, [None]))
        root = Path(tempfile.mkdtemp(dir=self.root))
        ops = RepairOps(root, [tl.both(PENDING)], [], ssts=["cti"], hgate=self.two(),
                        hproofs={"h1": "local_refuted", "h2": "local_refuted"})
        loop = bc.Loop(root / "loop", ops)
        loop.init(ops.job, m1=dict(ml.M1, repair_refuted=True))
        second = self.answer_h(loop, loop.step(), "h1", "h2")
        done = self.answer_h(loop, second, "h1", "h2")                         # the repair batch refuted again
        self.assertEqual(done["outcome"], "unresolved_h_no_proved_helper")
        self.assertEqual(len(ops.gates), 2)
        self.assertEqual(loop.step()["outcome"], "unresolved_h_no_proved_helper")
        self.assertEqual((len(ops.gates), len(ops.ssts_called())), (2, 1))   # no third batch, no rerun

    def test_status_and_resume_never_relaunch_a_paid_step(self):
        ops = RepairOps(self.root, [tl.both(PENDING), tl.both(PENDING)], [], ssts=["cti"], hgate=self.two(),
                        hproofs={"h1": "local_refuted", "h2": "local_refuted"})
        loop = self.rloop(ops)
        waiting = self.answer_h(loop, loop.step(), "h1", "h2")
        before, calls, requests = self.index(), list(ops.calls), len(ops.requests)
        status = bc.Loop(self.root / "loop", ops).status()
        self.assertEqual((status["status"], status["round"], status["request_sha256"]),
                         ("awaiting_response", 2, waiting["request_sha256"]))
        self.assertEqual(self.index(), before)
        again = bc.Loop(self.root / "loop", ops).step()                         # a fresh process resumes
        self.assertEqual(again["request_sha256"], waiting["request_sha256"])
        self.assertEqual([c for c in ops.calls if c[0] in ml.H_LAUNCHES], [c for c in calls if c[0] in ml.H_LAUNCHES])
        self.assertEqual(len(ops.ssts_called()), 1)

    def test_default_loop_never_repairs_and_configuration_bounds(self):
        ops = RepairOps(self.root, [tl.both(PENDING)], [], ssts=["cti"], hgate=self.two(),
                        hproofs={"h1": "local_refuted", "h2": "local_refuted"})
        loop = self.m1loop(ops)
        self.assertNotIn(bc.REPAIR_KEY, loop.data["m1"])
        done = self.answer_h(loop, loop.step(), "h1", "h2")
        self.assertEqual(done["outcome"], "unresolved_h_no_proved_helper")
        self.assertEqual(loop.round_bound(), 2 + 1 + 1)
        for bad in (False, "yes", 1):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bc.Loop(self.root / f"bad-{bad}", ops).init(ops.job, m1=dict(ml.M1, repair_refuted=bad))
        cli = self.root / "cli"
        bc.main(["init", "--loop", str(cli), "--job", str(ops.job), "--enable-m1", "--repair-refuted"], ops)
        self.assertEqual(json.loads((cli / bc.FILE).read_text())["m1"], dict(bc.DEFAULT_M1, repair_refuted=True))
        with self.assertRaises(SystemExit):
            bc.main(["init", "--loop", str(self.root / "x"), "--job", str(ops.job), "--repair-refuted"], ops)


class TestPlumbing(unittest.TestCase):
    def test_native_ops_passes_repair_of_only_when_given(self):
        seen = []

        class Native:
            def helper_request(self, job, ws, sst, repair_of=None):
                seen.append(("request", repair_of))
                return b""

            def helper_gate(self, job, ws, sst, request, response, artifacts, declared, repair_of=None):
                seen.append(("gate", repair_of))
                return "d", {}

        class OldNative:
            def helper_request(self, job, ws, sst):
                seen.append(("old", None))
                return b""

        ops = bc.NativeOps(Native(), object())
        ops.helper_request("J", "W", "S")
        ops.helper_request("J", "W", "S", repair_of=["P"])
        ops.helper_gate("J", "W", "S", "r", "s", "a", {}, repair_of=["P"])
        bc.NativeOps(OldNative(), object()).helper_request("J", "W", "S")
        with self.assertRaises(bc.RuntimeUnavailable):
            bc.NativeOps(OldNative(), object()).helper_request("J", "W", "S", repair_of=["P"])
        self.assertEqual(seen, [("request", None), ("request", ["P"]), ("gate", ["P"]), ("old", None)])

    def test_unattended_counts_each_opt_in_extra_batch(self):
        bound, policy = {"arm": un.M1}, {"max_c_rounds": 2}
        for extra, helpers in (({}, 1), ({"repair_refuted": True}, 2),
                               ({"repair_refuted": True, "residual_depth": 3}, 3)):
            with self.subTest(extra=extra):
                info = {"policy": policy, "m1": dict(bc.DEFAULT_M1, **extra)}
                self.assertEqual(un.turn_caps(bound, info), {"contract": 2, "helper": helpers})


class TestNativeRefutationFeedback(mn.M1Native):
    """The production repair evidence on hand-written runner records (request layer: real feedback/bases)."""

    def setUp(self):
        super().setUp()
        self.api.feedback = real_request.feedback
        self.api.referenced_bases = real_request.referenced_bases
        self.api.context_for = lambda bundle: {
            "trace": {"selected_names": list(bundle["cti"]["selected_names"]), "values": "raw MSB-first",
                      "description_only": "test"},
            "vocabulary": {"allowed": mn.VOCAB}}

    def refuted(self, gate_dir, candidate="h_a", trace=True):
        name = f"civ_lh_{candidate}"
        roster = {"event": "cti_rosters", "asserts": " ".join([*h.TARGETS.values(), f"<embedded>::{name}"]),
                  "assumes": " ".join(h.ASSUMPTIONS)}
        events = mn.context_events() + [roster, tg.record(name, native.LH_PROOF_KIND, "cex", trace_length="2")]
        if trace:
            events.append({"event": "lh_trace", "property": name, "trace_id": "1", "waveform": "lh-cex.vcd"})
        self.runs.queue.append((events, {"lh-cex.vcd": mn.VCD}))
        return native.local_proof(self.job, self.root, gate_dir, candidate)

    def test_refuted_proofs_become_local_refuted_feedback_with_their_values(self):
        c0, sst_dir, turn, gate_dir, _ = self.chain()
        proof_dir, record = self.refuted(gate_dir)
        self.assertEqual(record["verdict"], "local_refuted")
        plain = native.helper_bundle(self.job, self.root, sst_dir)
        bundle = native.helper_bundle(self.job, self.root, sst_dir, repair_of=[proof_dir])
        self.assertEqual(bundle["prior_attempts"][:len(plain["prior_attempts"])], plain["prior_attempts"])
        added = bundle["prior_attempts"][-1]
        self.assertEqual((added["id"], added["verdict"], added["expression"]), ("h_a", "local_refuted", mn.H1))
        ce = added["evidence"]["counterexample"]
        self.assertEqual((ce["kind"], ce["length"], ce["frame_roles"]),
                         ("initialized_counterexample", 2, ["initial_state", "failing"]))
        self.assertEqual(ce["source"]["run_id"], record["run_id"])
        self.assertIn(mn.INTERNAL, ce["frames"][0]["candidate_signals"])
        self.assertEqual({k: v for k, v in bundle.items() if k != "prior_attempts"},
                         {k: v for k, v in plain.items() if k != "prior_attempts"})   # CTI/scope/vocab unchanged

    def test_untraced_proved_or_other_sst_evidence_refuses(self):
        c0, sst_dir, turn, gate_dir, proved_dir = self.chain()
        untraced, _ = self.refuted(gate_dir, trace=False)
        for bad in (untraced, proved_dir):
            with self.subTest(bad=bad.name), self.assertRaisesRegex(ValueError, "initialized local refutation"):
                native.helper_bundle(self.job, self.root, sst_dir, repair_of=[bad])
        traced, _ = self.refuted(gate_dir)
        other_sst, _ = self.sst(c0)
        with self.assertRaisesRegex(ValueError, "another SST"):
            native.helper_bundle(self.job, self.root, other_sst, repair_of=[traced])


if __name__ == "__main__":
    unittest.main()
