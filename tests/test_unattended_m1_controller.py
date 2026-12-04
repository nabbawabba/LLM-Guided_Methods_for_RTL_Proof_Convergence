"""Offline chain: `unattended.run --arm M1` against the REAL `serv_bc_loop.main`.

Real: the coordinator, its server operations, the measured Claude provider and adapter, the turn
evidence reader, the accounting recorder, the controller's argparse/status/step/helper_response, the
bridge's `convert`. TEST-ONLY: SERV's `test_serv_m1_loop.M1Ops` native double (with
test_unattended's BridgeOps typed contract requests) and test_unattended's replaying Claude CLI and
in-process SSH (`FakeServer`, which dispatches to `serv_bc_loop.main`). The small `ChainOps` subclass
only types the helper request and reads the provider's normalized response; it checks the declared
turn against this case's bound model/effort/session. No native, prover or model call.

Skipped, with the reason printed, unless the combined tree carries the SERV M1 controller and its tests.
"""

import importlib.util
import json
from pathlib import Path
import unittest

from civ import generation
from civ import unattended as un
from civ.generation import digest
import test_unattended as tu

COMBINED = importlib.util.find_spec("test_serv_m1_loop") is not None
if COMBINED:
    from civ import serv_bc_loop as bc
    import test_serv_m1_loop as tm

HELPER = {"id": "h_a", "expression": "o_rd_op == 1'b0", "signals": ["o_rd_op"],
          "rationale": "test fixture, not model output"}
SECOND = {"id": "c_e_stable", "expression": "o_e_op == o_e_op", "signals": ["o_e_op"],
          "rationale": "test fixture, not model output"}
NAME2 = f"c1_{digest((SECOND['id'] + chr(10) + SECOND['expression']).encode())[:12]}"


def typed_helper_request(sst):
    """A deterministic helper-task request per SST phase (the controller re-derives and compares it)."""
    context = {k: {} for k in ("sources", "environment", "clock", "reset")}
    context.update(trace={"sst": Path(sst).name}, target={"choice": "pc"})
    return generation.GenerationRequest.create(instructions="x", context=context, max_candidates=2,
                                               task=generation.HELPER_CANDIDATES).payload


if COMBINED:
    class ChainOps(tu.BridgeOps, tm.M1Ops):
        """M1Ops with BridgeOps' typed contract requests and real convert; a typed helper request."""

        declared = None   # set by the test: the case's bound model/effort/session

        def helper_request(self, job, ws, sst):
            return typed_helper_request(sst)

        def helper_admission(self, job, ws, inputs):
            self.calls.append(("helper_admission", inputs["declared"]))
            if inputs["declared"] != self.declared():
                raise ValueError("Provider evidence is not the declared trusted completed turn")
            if digest(Path(inputs["request"]).read_bytes()) != digest(self.helper_request(job, ws, inputs["sst_phase"])):
                raise ValueError("The helper request is not the one rebuilt from this SST")
            ids = [c["id"] for c in json.loads(Path(inputs["response"]).read_text())["candidates"]]
            return {"admitted": [{"candidate_id": i} for i in ids]}


@unittest.skipUnless(COMBINED, "the SERV M1 controller tests (test_serv_m1_loop) are not in this tree")
class RealControllerChain(tu.Base):
    def setUp(self):
        super().setUp()
        self.answers = []
        self.hooks["request"] = lambda: (self.claude.parent / "candidate.json").write_text(
            json.dumps(self.answers.pop(0)))

    def ops_for(self, consumers, replays, **kw):
        ops = ChainOps(self.ws / "artifacts", consumers, replays, **kw)
        ops.declared = lambda: {"model": tu.MODEL_5_5, "effort": "high", "session_id": json.loads(
            (self.case_dir() / "case.json").read_text())["session_id"]}
        return ops

    def test_c_h_c_rounds_1_2_3_through_the_real_controller_cli(self):
        self.ops = self.ops_for([{"rd": tm.CEX, "pc": tm.PENDING}] * 3 + [tu.both(tm.PROVED)], [tm.SP] * 3,
                                proves=[[tu.NAME], [NAME2]], gate={tu.NAME: "blocked", NAME2: "blocked"},
                                hgate={"eligible": ["h_a"], "baseline": "covered", "problems": []},
                                hproofs={"h_a": "proved_local"})
        bc.Loop(self.loop, self.ops).init(self.ops.job, m1=dict(tm.M1))
        self.answers = [tu.CANDIDATE, HELPER, SECOND]
        summary = self.run_case(arm="M1", max_turns=3)
        self.assertEqual(summary["outcome"], "finished:proved_under_certified_contracts_and_local_helpers")
        names = sorted(p.name for p in (self.case_dir() / "turns").iterdir())
        self.assertEqual([n.rsplit("-", 1)[0] for n in names], ["helper-2", "round-1", "round-3"])
        data = json.loads((self.loop / bc.FILE).read_text())
        session = json.loads((self.case_dir() / "case.json").read_text())["session_id"]
        recorded = data["rounds"][1]["helper"]["response"]["declared"]
        self.assertEqual(recorded, {"model": tu.MODEL_5_5, "effort": "high", "session_id": session})
        # The controller re-derives the admission on every later status/step (revalidation, not a new
        # paid turn): each observation must be exactly the recorded declared turn.
        observed = [c[1] for c in self.ops.calls if c[0] == "helper_admission"]
        self.assertTrue(observed)
        self.assertTrue(all(o == recorded for o in observed), observed)
        self.assertEqual(sum(1 for e in data["log"] if e["kind"] == "response_submitted"), 3)
        self.assertEqual(summary["model"]["by_kind"]["contract"]["launched_this_segment"], 2)
        self.assertEqual(summary["model"]["by_kind"]["helper"]["launched_this_segment"], 1)
        self.assertEqual(len(self.model_calls()), 3)

    def test_the_real_cli_refuses_declared_flags_on_a_contract_response(self):
        self.ops = self.ops_for([tu.both(tm.CEX)], [tm.SP] * 2)
        bc.Loop(self.loop, self.ops).init(self.ops.job, m1=dict(tm.M1))
        action = bc.Loop(self.loop, self.ops).step()
        self.assertEqual(action["kind"], "contract")
        response = self.root / "response.json"
        response.write_text(json.dumps({"candidates": [tu.CANDIDATE]}))
        artifacts = self.root / "artifacts"
        artifacts.mkdir()
        args = ["step", "--loop", str(self.loop), "--workspace-root", str(self.ws), "--response", str(response),
                "--request-sha256", action["request_sha256"], "--response-origin", "claude-cli:x",
                "--artifacts", str(artifacts), "--declared-model", tu.MODEL_5_5, "--declared-effort", "high",
                "--declared-session", "s"]
        code, _, err = tu.in_process(lambda a: bc.main(a, ops=self.ops), args, None)
        self.assertNotEqual(code, 0, err)
        data = json.loads((self.loop / bc.FILE).read_text())
        self.assertFalse(any(e["kind"] == "response_submitted" for e in data["log"]))
        self.assertNotIn("response", data["rounds"][0])


if __name__ == "__main__":
    unittest.main()
