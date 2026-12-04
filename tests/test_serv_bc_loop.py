"""Offline tests for the SERV BC loop sequencer.

`FakeOps` is a TEST-ONLY stand-in for the native phases, the request bridge and the
runtime's SERV blocking gate, gate-bound provider and progress APIs. Its "retained
evidence" lives in memory, so a mutated record or index file cannot change it.
`TestNativeOps` checks the production adapter's argument contracts against explicit
stand-in runtime modules (reviewed and old shapes). `TestReviewedRuntime` runs the
production `NativeOps` on the copied reviewed runtime: real `bridge.convert`,
`gate_inputs`/`admitted_attribution`, `blocking`, `revalidate_blocking`, `gate_subset`
and `feedback`, with only `runner.run` patched and the runtime's own runner-shaped
consumer/replay/request fixtures. Nothing here is native evidence.
"""

import copy
import json
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import uuid

from civ import serv_bc_loop as bc
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
from civ import serv_hierarchy_request as bridge
from civ.generation import digest, json_bytes
import test_serv_hierarchy as sh  # the runtime fixtures (module import: its tests are not re-run here)

CEX, PROVED, PENDING = "abstract_cex_unresolved", "proved", "pending"
SP = "spurious_for_this_projection"
LAUNCHES = ("consumer", "replay", "request", "blocking", "provider")


def run_id(phase):
    return f"run-{Path(phase).name}"


class FakeOps:
    def __init__(self, root, consumers, replays, proves=(), gate=None, eligible=None, baseline="covered"):
        self.job = Path(root) / "job"
        (self.job / "phases").mkdir(parents=True)
        self.consumers, self.replays, self.proves = list(consumers), list(replays), list(proves)
        self.verdicts, self.eligible, self.baseline = gate or {}, eligible, baseline
        self.calls, self.data = [], {}

    def _phase(self, kind, record=None, **data):
        path = self.job / "phases" / f"{kind}-{uuid.uuid4().hex[:12]}"
        path.mkdir()
        (path / "record.json").write_text(json.dumps(
            {"call": {"run_id": run_id(path), "elapsed_seconds_including_queue": 2.0}, **(record or {})}))
        self.data[str(path)] = data
        return path

    def check_job(self, job):
        return {"case_id": "serv_insn_add", "boundary": "decode"}

    def consumer(self, job, ws, certified):
        self.calls.append(("consumer", list(certified)))
        contracts = [dict(c, provider_phase=str(Path(p).resolve()), provider_run_id=run_id(p))
                     for p in certified for c in self.data[str(p)]["proved"]]
        return self._phase("consumer", {"contracts": contracts, "gate_required": True},
                           targets=self.consumers.pop(0)), {}

    def revalidate_consumer(self, job, phase, ws):
        targets = self.data[str(phase)]["targets"]
        return {"run_id": run_id(phase), "cut_valid": True, "usable": True, "problems": [], "targets": {
            t: {"verdict": v, "trace": {"waveform": "civ-trace-0.vcd"} if v == CEX else None}
            for t, v in targets.items()}}

    def replay(self, job, ws, consumer, choice):
        self.calls.append(("replay", choice))
        return self._phase("replay", verdict=self.replays.pop(0), target=choice), {}

    def revalidate_replay(self, job, phase, ws):
        return {"run_id": run_id(phase), "verdict": self.data[str(phase)]["verdict"]}

    def request(self, job, consumer, replay, feedback, max_candidates, shapes):
        self.calls.append(("request", str(replay), list(feedback), max_candidates, shapes))
        return json.dumps({"replay": str(replay), "n": len(self.calls)}).encode()

    def convert(self, request_path, response_path, origin, sha, artifacts=None):
        raw = Path(response_path).read_bytes()
        answer = json.loads(raw)
        record = {"contracts": answer["contracts"], "not_imported": [],
                  "provenance": {"request_sha256": sha, "response_sha256": digest(raw)}}
        return answer.get("status", "contracts" if answer["contracts"] else "no_candidate"), record

    def blocking(self, job, ws, consumer, replay, contracts_path):
        self.calls.append(("blocking", str(consumer), str(replay)))
        data = Path(contracts_path).read_bytes()
        admitted = json.loads(data)
        candidates = {c["name"]: {"verdict": self.verdicts.get(c["name"], "inconclusive"), "status": "fake",
                                  "expression": c["expression"], "shape": c.get("shape"), "candidate_id": None}
                      for c in admitted["contracts"]}
        eligible = self.eligible if self.eligible is not None else [
            n for n, row in candidates.items() if row["verdict"] == "blocked"]
        path = self._phase("blocking", {"phase": "blocking", "usable": True, "eligible": eligible})
        imported = json.loads((Path(consumer) / "record.json").read_text())["contracts"]
        self.data[str(path)] = {"admitted": admitted, "evidence": {
            "run_id": run_id(path), "target": self.data[str(replay)]["target"],
            "consumer_run_id": run_id(consumer), "replay_run_id": run_id(replay),
            "context_ok": True, "problems": [], "baseline": self.baseline, "candidates": candidates,
            "joint": None, "unsupported": [], "eligible": eligible, "not_eligible": [],
            "source": {"contracts_sha256": digest(data),
                       "request_sha256": admitted["provenance"]["request_sha256"],
                       "response_sha256": admitted["provenance"]["response_sha256"],
                       "certified": [c["provider_run_id"] for c in imported]}}}
        return path, {}

    def revalidate_blocking(self, job, phase, ws):
        return copy.deepcopy(self.data[str(phase)]["evidence"])

    def provider(self, job, ws, gate_dir):
        gate = self.data[str(gate_dir)]
        subset = [c for c in gate["admitted"]["contracts"] if c["name"] in gate["evidence"]["eligible"]]
        self.calls.append(("provider", [c["name"] for c in subset], str(gate_dir)))
        by_name = {c["name"]: c for c in subset}
        proved = [{k: v for k, v in by_name.get(n, {"name": n, "expression": "x"}).items()
                   if k in ("name", "expression", "shape")} for n in self.proves.pop(0)]
        binding = {"blocking_phase": str(Path(gate_dir).resolve()), "blocking_run_id": gate["evidence"]["run_id"]}
        return self._phase("provider", {"certified": proved}, proved=proved, gate=binding), {}

    def diagnostic_provider(self, proved):
        """An old `--contracts` provider: proved C, but no gate binding."""
        return self._phase("provider", {"certified": proved}, proved=proved, gate=None)

    def provider_proof(self, job, phase, ws):
        data = self.data[str(phase)]
        if data["gate"] is None:
            raise ValueError(f"{phase} is not bound to a blocking gate")
        return {"run_id": run_id(phase), "proved": data["proved"], "gate": data["gate"]}

    def certified(self, job, phases, ws):
        self.calls.append(("certified", list(phases)))
        out = []
        for phase in phases:
            proof = self.provider_proof(job, phase, ws)
            if not proof["proved"]:
                raise ValueError("no proved contract to import")
            out += proof["proved"]
        return out

    def progress(self, job, blocking, retry, ws):
        self.calls.append(("progress", str(blocking), str(retry)))
        gate = self.data[str(blocking)]["evidence"]
        contracts = json.loads((Path(retry) / "record.json").read_text())["contracts"]
        by = [c["name"] for c in contracts if c["name"] in gate["eligible"]]
        return {"old_witness_excluded": bool(by), "by": by, "target": gate["target"],
                "gate_run_id": gate["run_id"], "retry_run_id": run_id(retry),
                "retry_targets": self.data[str(retry)]["targets"], "transfer_closed": True}

    def count(self, op):
        return sum(1 for c in self.calls if c[0] == op)

    def launches(self):
        return [c for c in self.calls if c[0] in LAUNCHES]


class OldGateOps(FakeOps):
    """Fakes everything except the gate, which goes through production NativeOps on an old runtime."""

    def blocking(self, job, ws, consumer, replay, contracts_path):
        old = SimpleNamespace(__name__="old_serv_hierarchy_native")
        return bc.NativeOps(old, SimpleNamespace()).blocking(job, ws, consumer, replay, contracts_path)


def both(verdict):
    return {"rd": verdict, "pc": verdict}


class LoopCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.n = 0

    def tearDown(self):
        self.tmp.cleanup()

    def loop(self, ops, **policy):
        loop = bc.Loop(self.root / "loop", ops)
        if not (self.root / "loop" / bc.FILE).exists():
            loop.init(ops.job, **policy)
        return loop

    def response(self, *pairs, status=None):
        self.n += 1
        path = self.root / f"response-{self.n}.json"
        body = {"contracts": [{"name": n, "expression": e} for n, e in pairs]}
        path.write_text(json.dumps(dict(body, **({"status": status} if status else {}))))
        return path

    def answer(self, loop, action, *pairs, status=None):
        return loop.step(self.response(*pairs, status=status), action["request_sha256"],
                         "test-fixture:not-model-output")

    def index(self):
        return json.loads((self.root / "loop" / bc.FILE).read_text())

    def rewrite(self, data):
        (self.root / "loop" / bc.FILE).write_text(json.dumps(data))


class TestLoop(LoopCase):
    def test_old_runtime_gate_fails_closed(self):
        ops = OldGateOps(self.root, [both(CEX)], [SP] * 2)
        loop = self.loop(ops)
        stopped = self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual((stopped["status"], stopped["stage"]), ("stopped", "awaiting_reviewed_runtime"))
        self.assertIn("blocking is absent", stopped["reason"])
        self.assertEqual(ops.count("provider"), 0)
        self.assertEqual(loop.step()["stage"], "awaiting_reviewed_runtime")

    def test_proved_c_with_p_still_cex_records_progress_and_next_request(self):
        ops = FakeOps(self.root, [both(CEX), both(CEX)], [SP] * 4, proves=[["c1"]], gate={"c1": "blocked"})
        loop = self.loop(ops)
        first = loop.step()
        self.assertEqual((first["status"], first["round"], first["driver"]), ("awaiting_response", 1, "rd"))
        second = self.answer(loop, first, ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual((second["status"], second["round"]), ("awaiting_response", 2))
        r1 = loop.data["rounds"][0]
        self.assertIn(("provider", ["c1"], r1["blocking"]), ops.calls)  # runtime subset through gate_dir
        self.assertEqual([c for c in ops.calls if c[0] == "consumer"][1][1], [r1["provider"]])
        self.assertEqual([c for c in ops.calls if c[0] == "request"][1][2],
                         [r1["consumer"], r1["blocking"], r1["provider"]])
        self.assertEqual(r1["outcome"], "certified")
        # Progress for round 1 is persisted and reported although the retry P is still a CEX.
        self.assertEqual(r1["progress"]["by"], ["c1"])
        self.assertEqual(r1["progress"]["retry_targets"], both(CEX))
        self.assertEqual(self.index()["rounds"][0]["progress"], r1["progress"])
        self.assertEqual(second["rounds"][0]["progress"]["old_witness_excluded"], True)
        self.assertIn(("progress", r1["blocking"], loop.data["rounds"][1]["consumer"]), ops.calls)

    def test_genuine_replay_violation_ends_with_its_meaning(self):
        ops = FakeOps(self.root, [both(CEX)], ["original_violation_witness"])
        done = self.loop(ops).step()
        self.assertEqual((done["outcome"], done["target"]), ("original_violation_witness", "rd"))
        self.assertEqual(ops.count("request"), 0)

    def test_nonblocking_reuses_context_and_feeds_gate_back(self):
        ops = FakeOps(self.root, [both(CEX)], [SP] * 2, gate={"c1": "not_blocked"})
        loop = self.loop(ops)
        second = self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual((second["status"], second["round"]), ("awaiting_response", 2))
        self.assertEqual((ops.count("consumer"), ops.count("replay"), ops.count("provider")), (1, 2, 0))
        self.assertTrue(loop.data["rounds"][1]["reused_context"])
        self.assertIn(loop.data["rounds"][0]["blocking"], [c for c in ops.calls if c[0] == "request"][1][2])
        self.assertEqual(loop.data["rounds"][0]["outcome"], "no_blocked_candidate")
        self.assertNotIn("progress", loop.data["rounds"][0])

    def test_unknown_inconclusive_or_uncovered_baseline_never_eligible(self):
        cases = [({"c1": "inconclusive_context", "c2": "maybe"}, ["c1", "c2"], "covered"),
                 ({"c1": "blocked"}, ["c1"], "unknown")]
        for gate, eligible, baseline in cases:
            with self.subTest(baseline=baseline):
                root = Path(tempfile.mkdtemp(dir=self.root))
                ops = FakeOps(root, [both(CEX)], [SP] * 2, gate=gate, eligible=eligible, baseline=baseline)
                loop = bc.Loop(root / "loop", ops)
                loop.init(ops.job)
                self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"), ("c2", "o_rd_op == 1'b1"))
                self.assertEqual(ops.count("provider"), 0)
                self.assertEqual(loop.data["rounds"][0]["gate"]["eligible"], [])

    def test_gate_verdicts_come_from_revalidation_not_stored_json(self):
        ops = FakeOps(self.root, [both(CEX)], [SP] * 2, gate={"c1": "not_blocked"})
        loop = self.loop(ops)
        second = self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))
        blocking = Path(loop.data["rounds"][0]["blocking"])
        record = json.loads((blocking / "record.json").read_text())
        (blocking / "record.json").write_text(json.dumps(dict(record, eligible=["c1"])))
        self.assertEqual(loop.step()["request_sha256"], second["request_sha256"])
        self.assertEqual(ops.count("provider"), 0)  # the record's claim is never read as a verdict
        data = self.index()
        data["rounds"][0]["gate"]["eligible"] = ["c1"]
        data["rounds"][0]["gate"]["verdicts"]["c1"] = "blocked"
        self.rewrite(data)
        with self.assertRaisesRegex(ValueError, "re-derivation"):
            loop.step()
        self.assertEqual(ops.count("provider"), 0)

    def test_gate_must_be_this_rounds_query(self):
        for mutate in ("contracts", "driver", "blocking_elsewhere"):
            with self.subTest(mutate=mutate):
                root = Path(tempfile.mkdtemp(dir=self.root))
                ops = FakeOps(root, [both(CEX)], [SP] * 2, gate={"c1": "not_blocked"})
                loop = bc.Loop(root / "loop", ops)
                loop.init(ops.job)
                self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))
                data = json.loads((root / "loop" / bc.FILE).read_text())
                r1 = data["rounds"][0]
                if mutate == "contracts":
                    path = Path(r1["response"]["contracts"])
                    admitted = json.loads(path.read_text())
                    admitted["contracts"][0]["expression"] = "o_mdu_op == 1'b1"
                    path.write_text(json.dumps(admitted))
                elif mutate == "driver":
                    r1["request"]["driver"] = "pc"
                    r1["request"]["replay"] = r1["replays"]["pc"]
                else:
                    r1["blocking"] = str(root / "elsewhere" / Path(r1["blocking"]).name)
                (root / "loop" / bc.FILE).write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    loop.step()

    def test_old_diagnostic_provider_cannot_join(self):
        ops = FakeOps(self.root, [both(CEX), both(CEX)], [SP] * 4, proves=[["c1"]], gate={"c1": "blocked"})
        loop = self.loop(ops)
        self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))
        diagnostic = ops.diagnostic_provider([{"name": "c1", "expression": "o_mdu_op == 1'b0"}])
        data = self.index()
        data["rounds"][0]["provider"] = str(diagnostic)
        self.rewrite(data)
        launched = ops.launches()
        with self.assertRaisesRegex(ValueError, "not bound to a blocking gate"):
            loop.step()
        self.assertEqual(ops.launches(), launched)

    def test_retry_must_import_the_c_its_gate_depended_on(self):
        ops = FakeOps(self.root, [both(CEX), both(CEX)], [SP] * 4, proves=[["c1"]], gate={"c1": "blocked"})
        loop = self.loop(ops)
        self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))
        retry = Path(loop.data["rounds"][1]["consumer"])
        record = json.loads((retry / "record.json").read_text())
        (retry / "record.json").write_text(json.dumps(dict(record, contracts=[])))
        with self.assertRaisesRegex(ValueError, "certified providers"):
            loop.step()

    def test_provider_failure_keeps_context_and_feeds_back(self):
        ops = FakeOps(self.root, [both(CEX)], [SP] * 2, proves=[[]], gate={"c1": "blocked"})
        loop = self.loop(ops)
        second = self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual(second["round"], 2)
        self.assertEqual(loop.data["rounds"][0]["outcome"], "none_proved")
        self.assertEqual(ops.count("consumer"), 1)
        self.assertIn(loop.data["rounds"][0]["provider"], [c for c in ops.calls if c[0] == "request"][1][2])

    def test_same_job_certified_accumulate_without_reproof_and_round_bound(self):
        ops = FakeOps(self.root, [both(CEX)] * 3, [SP] * 6, proves=[["c1"], ["c2"]],
                      gate={"c1": "blocked", "c2": "blocked"})
        loop = self.loop(ops)
        r2 = self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))
        done = self.answer(loop, r2, ("c2", "o_rd_op == 1'b1"))
        self.assertEqual(done["outcome"], "unresolved_c_rounds_exhausted")
        p1, p2 = loop.data["rounds"][0]["provider"], loop.data["rounds"][1]["provider"]
        self.assertEqual([c for c in ops.calls if c[0] == "consumer"][2][1], [p1, p2])
        self.assertEqual(ops.count("provider"), 2)  # earlier C reused through load_certified, never reproved
        self.assertIn(("certified", [p1, p2]), ops.calls)
        g2 = ops.data[loop.data["rounds"][1]["blocking"]]["evidence"]
        self.assertEqual(g2["source"]["certified"], [run_id(p1)])  # round-2 gate ran under C1
        self.assertEqual([r["progress"]["by"] for r in done["rounds"][:2]], [["c1"], ["c2"]])

    def test_a_four_round_budget_runs_four_c_rounds_with_progress_then_finishes(self):
        names = ["c1", "c2", "c3", "c4"]
        ops = FakeOps(self.root, [both(CEX)] * 5, [SP] * 10, proves=[[n] for n in names],
                      gate={n: "blocked" for n in names})
        loop = self.loop(ops, max_c_rounds=4)
        action = loop.step()
        for n, name in enumerate(names):
            self.assertEqual((action["status"], action["round"]), ("awaiting_response", n + 1))
            action = self.answer(loop, action, (name, f"o_rd_op != 1'b{n % 2}"))
        self.assertEqual((action["outcome"], action["round"]), ("unresolved_c_rounds_exhausted", 5))
        self.assertEqual((ops.count("request"), ops.count("provider"), ops.count("consumer")), (4, 4, 5))
        self.assertEqual(len(loop.data["rounds"]), loop.round_bound())
        self.assertEqual([r["progress"]["by"] for r in action["rounds"][:4]], [[n] for n in names])
        providers = [r["provider"] for r in loop.data["rounds"][:4]]
        self.assertEqual([c for c in ops.calls if c[0] == "consumer"][4][1], providers)   # never reproved or reset

    def test_all_targets_proved(self):
        ops = FakeOps(self.root, [both(CEX), both(PROVED)], [SP] * 2, proves=[["c1"]], gate={"c1": "blocked"})
        loop = self.loop(ops)
        done = self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual(done["outcome"], "proved_under_certified_contracts")
        self.assertTrue(done["rounds"][0]["progress"]["old_witness_excluded"])

    def test_driver_choice(self):
        ops = FakeOps(self.root, [{"rd": PROVED, "pc": CEX}], [SP])
        self.assertEqual(self.loop(ops).step()["driver"], "pc")
        self.assertEqual(ops.count("replay"), 1)

    def test_response_stops_and_no_usable_cex(self):
        ops = FakeOps(self.root, [{"rd": PENDING, "pc": CEX}], ["unknown"])
        self.assertEqual(self.loop(ops).step()["outcome"], "unresolved_no_usable_cex")
        for status, outcome in ((None, "unresolved_model_no_candidate"),
                                ("none_admitted", "unresolved_no_admitted_candidate")):
            with self.subTest(status=status):
                root = Path(tempfile.mkdtemp(dir=self.root))
                ops2 = FakeOps(root, [both(CEX)], [SP] * 2)
                loop2 = bc.Loop(root / "loop", ops2)
                loop2.init(ops2.job)
                done = self.answer(loop2, loop2.step(), status=status)
                self.assertEqual(done["outcome"], outcome)
                self.assertEqual(ops2.count("blocking"), 0)

    def test_postproof_rejects_proved_name_outside_eligible(self):
        ops = FakeOps(self.root, [both(CEX)], [SP] * 2, proves=[["c1", "intruder"]], gate={"c1": "blocked"})
        loop = self.loop(ops)
        with self.assertRaisesRegex(ValueError, "intruder"):
            self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))


class TestStepAndRecords(LoopCase):
    def test_idempotent_wait_responses_and_read_only_status(self):
        ops = FakeOps(self.root, [both(CEX), both(CEX)], [SP] * 4, proves=[["c1"]], gate={"c1": "blocked"})
        loop = self.loop(ops)
        first = loop.step()
        launched = ops.launches()
        self.assertEqual(loop.step()["request_sha256"], first["request_sha256"])
        self.assertEqual(ops.launches(), launched)  # re-derived only, nothing relaunched
        with self.assertRaises(ValueError):
            loop.step(self.response(("c1", "x")), "0" * 64, "o")
        with self.assertRaises(ValueError):
            loop.step(self.response(("c1", "x")), first["request_sha256"], " ")
        self.answer(loop, first, ("c1", "o_mdu_op == 1'b0"))
        before, launched = self.index(), ops.launches()
        status = bc.Loop(self.root / "loop", ops).status()
        self.assertEqual((status["status"], status["round"]), ("awaiting_response", 2))
        self.assertEqual(self.index(), before)  # status writes nothing
        self.assertEqual(ops.launches(), launched)  # and launches nothing

    def test_admission_file_is_created_exclusively(self):
        ops = FakeOps(self.root, [both(CEX)], [SP] * 2)
        loop = self.loop(ops)
        first = loop.step()
        existing = self.root / "loop" / "contracts" / "round-1-admitted.json"
        existing.parent.mkdir()
        existing.write_bytes(b"{}\n")
        with self.assertRaises(FileExistsError):
            self.answer(loop, first, ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual(existing.read_bytes(), b"{}\n")
        self.assertEqual(ops.count("blocking"), 0)

    def test_timing_once_per_native_phase(self):
        ops = FakeOps(self.root, [both(CEX)], [SP] * 2, gate={"c1": "not_blocked"})
        loop = self.loop(ops)
        result = self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual([c["kind"] for c in result["native_calls"]], ["consumer", "replay", "replay", "blocking"])
        self.assertEqual(result["external_call_seconds"], 2.0 * 4)  # the reused round-2 context adds nothing
        self.assertEqual(len(result["model_pause_seconds"]), 1)
        self.assertGreaterEqual(result["wall_seconds_since_init"], 0.0)

    def test_policy_and_index_bounds(self):
        ops = FakeOps(self.root, [], [])
        for n, policy in enumerate(({"max_c_rounds": 11}, {"max_c_rounds": 0}, {"max_candidates": 4},
                                    {"shapes": ["other"]})):
            with self.assertRaises(ValueError):
                bc.Loop(self.root / f"x{n}", ops).init(ops.job, **policy)
        for rounds in (3, 4, 10):   # the raised ceilings (4, then 10 for BC); the default below stays 2
            self.assertEqual(bc.Loop(self.root / f"ok{rounds}", ops).init(ops.job, max_c_rounds=rounds)["policy"],
                             dict(bc.DEFAULT_POLICY, max_c_rounds=rounds))
        self.assertEqual(bc.DEFAULT_POLICY["max_c_rounds"], 2)
        with self.assertRaisesRegex(ValueError, "C rounds 1..10"):
            bc.check_policy(dict(bc.DEFAULT_POLICY, max_c_rounds=11))
        loop = self.loop(ops)
        data = self.index()
        data["rounds"] = [{}] * 4
        self.rewrite(data)
        with self.assertRaises(ValueError):
            loop.step()
        with self.assertRaises(ValueError):
            bc.Loop(Path("relative"), ops)

    def test_phase_outside_job_is_refused(self):
        ops = FakeOps(self.root, [both(CEX)], [SP] * 2)
        loop = self.loop(ops)
        loop.step()
        data = self.index()
        data["rounds"][0]["consumer"] = str(self.root / "elsewhere" / "consumer-0123456789ab")
        self.rewrite(data)
        with self.assertRaises(ValueError):
            loop.step()


def reviewed_runtime(calls, root):
    """Stand-ins with the published signatures (serv-blocking-api.md); they record their arguments."""
    def consumer(job, workspace, certified=(), require_gate=False):
        calls.append(("consumer", tuple(certified), require_gate))
        return "C", {}

    def provider(job, workspace, contracts_path=None, gate_dir=None):
        calls.append(("provider", contracts_path, gate_dir))
        return "P", {}

    def load_certified(job, phase_dirs, boundary, workspace, require_gate=False):
        calls.append(("load_certified", tuple(phase_dirs), boundary, require_gate))
        return []

    def blocking(job, workspace, consumer_dir, replay_dir, contracts_path):
        calls.append(("blocking", consumer_dir, replay_dir, contracts_path))
        return "B", {}

    def revalidate_blocking(job, phase_dir, workspace):
        calls.append(("revalidate_blocking", phase_dir))
        return {"run_id": "g"}

    def revalidate_progress(job, blocking_dir, retry_consumer_dir, workspace):
        calls.append(("revalidate_progress", blocking_dir, retry_consumer_dir))
        return {"old_witness_excluded": False}

    def provider_evidence(job, phase_dir, workspace, call):
        return {"run_id": call["run_id"], "proved": [{"name": "c1", "expression": "e"}]}

    def gate_binding(job, provider_dir, workspace, provider_ev):
        calls.append(("gate_binding", provider_dir))
        if Path(provider_dir).name == "diagnostic":
            raise ValueError(f"{provider_dir} is not bound to a blocking gate")
        return {"blocking_phase": "B", "blocking_run_id": "g"}

    def build_request(job_dir, consumer_dir, replay_dir, signals=(), feedback_dirs=(), max_candidates=3,
                      shapes=(), gate=False):
        calls.append(("build_request", tuple(feedback_dirs), max_candidates, tuple(shapes), gate))
        return SimpleNamespace(payload=b"{}")

    native = SimpleNamespace(__name__="reviewed_native", consumer=consumer, provider=provider,
                             load_certified=load_certified, boundary_of=lambda job: "decode", blocking=blocking,
                             revalidate_blocking=revalidate_blocking, revalidate_progress=revalidate_progress,
                             provider_evidence=provider_evidence, gate_binding=gate_binding)
    for name in ("gated", "diagnostic"):
        (root / name).mkdir()
        (root / name / "record.json").write_text(json.dumps(
            {"call": {"run_id": name}, "certified": [{"name": "c1", "expression": "e"}]}))
    return native, SimpleNamespace(__name__="reviewed_bridge", build_request=build_request)


class TestNativeOps(LoopCase):
    def test_reviewed_api_argument_contracts(self):
        calls = []
        ops = bc.NativeOps(*reviewed_runtime(calls, self.root))
        ops.consumer("J", "W", ["P1"])
        ops.certified("J", ["P1"], "W")
        ops.provider("J", "W", "B")
        ops.request("J", "C", "R", ["B"], 3, ("hold_v1",))
        ops.blocking("J", "W", "C", "R", "A.json")
        ops.revalidate_blocking("J", "B", "W")
        ops.progress("J", "B", "C2", "W")
        proof = ops.provider_proof("J", self.root / "gated", "W")
        self.assertEqual(calls[:7], [
            ("consumer", ("P1",), True), ("load_certified", ("P1",), "decode", True),
            ("provider", None, "B"),  # gate_dir only; never a loop-built contracts subset
            ("build_request", ("B",), 3, ("hold_v1",), True),
            ("blocking", "C", "R", "A.json"), ("revalidate_blocking", "B"), ("revalidate_progress", "B", "C2")])
        self.assertEqual((proof["run_id"], proof["gate"]["blocking_phase"]), ("gated", "B"))
        self.assertEqual(calls[7], ("gate_binding", self.root / "gated"))
        with self.assertRaisesRegex(ValueError, "not bound"):
            ops.provider_proof("J", self.root / "diagnostic", "W")

    def test_old_runtime_fails_closed_per_dependency(self):
        def consumer(job, workspace, certified=()):
            raise AssertionError("must not run")

        def provider(job, workspace, contracts_path=None):
            raise AssertionError("must not run")

        def load_certified(job, phase_dirs, boundary, workspace):
            raise AssertionError("must not run")

        def build_request(job_dir, consumer_dir, replay_dir, signals=(), feedback_dirs=(), max_candidates=3,
                          shapes=()):
            raise AssertionError("must not run")

        old = SimpleNamespace(__name__="old_native", consumer=consumer, provider=provider,
                              load_certified=load_certified, boundary_of=lambda job: "decode",
                              provider_evidence=lambda *a: {"run_id": "r", "proved": []})
        ops = bc.NativeOps(old, SimpleNamespace(__name__="old_bridge", build_request=build_request))
        (self.root / "p").mkdir()
        (self.root / "p" / "record.json").write_text(json.dumps({"call": {}, "certified": []}))
        for call in (lambda: ops.consumer("J", "W", []), lambda: ops.certified("J", [], "W"),
                     lambda: ops.provider("J", "W", "B"), lambda: ops.request("J", "C", "R", [], 3, ()),
                     lambda: ops.blocking("J", "W", "C", "R", "A"), lambda: ops.revalidate_blocking("J", "B", "W"),
                     lambda: ops.progress("J", "B", "C", "W"),
                     lambda: ops.provider_proof("J", self.root / "p", "W")):
            with self.assertRaises(bc.RuntimeUnavailable):
                call()


class ProviderReached(Exception):
    """Test sentinel: the loop handed a gate to the provider (no provider run is simulated)."""


class ReviewedRuntimeOps(bc.NativeOps):
    """Production NativeOps on the copied reviewed runtime. Only what the fixture job cannot run is
    replaced: the consumer/replay launches return the runtime's runner-shaped fixture phases, the request
    payload is the runtime fixture's bridge-shaped request bound to them (the fixture job has no RTL for
    `build_request`), and the provider stops after the real `gate_subset`."""

    def __init__(self, fixture):
        super().__init__(native, bridge)
        self.fx, self.feedback, self.subsets = fixture, [], []

    def consumer(self, job, ws, certified):
        if list(certified):
            raise AssertionError("the fixture covers round 1 and its reused context only")
        return self.fx.consumer_dir, None

    def replay(self, job, ws, consumer, choice):
        if (Path(consumer), choice) != (self.fx.consumer_dir, "rd"):
            raise AssertionError("unexpected replay")
        return self.fx.replay_dir, None

    def request(self, job, consumer, replay, feedback, max_candidates, shapes):
        # The real bridge feedback reader on the loop's dirs (the fixture job lacks prepared.json for load_job).
        loaded = {"dir": Path(job).resolve(), "record": {"case_id": "serv_insn_add"}, "boundary": h.DECODE}
        self.feedback.append(bridge.feedback(loaded, feedback))
        admitted = json.loads(self.fx.admit(Path(consumer), Path(replay)))
        return Path(admitted["provenance"]["request_file"]).read_bytes()

    def provider(self, job, ws, gate_dir):
        self.subsets.append(native.gate_subset(job, gate_dir, ws))
        raise ProviderReached


class TestReviewedRuntime(unittest.TestCase):
    def setUp(self):
        self.fx = sh.BlockingGate("test_gate_fails_closed")
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.ws, self.statuses, self.runs = self.fx.ws, {}, 0
        run = mock.patch.object(native.runner, "run", self.fake_run)
        run.start()
        self.addCleanup(run.stop)
        self.ops = ReviewedRuntimeOps(self.fx)
        self.loop = bc.Loop(Path(self.fx.tmp.name) / "loop", self.ops, str(self.ws.workspace))
        self.loop.init(self.ws.job)
        self.response = Path(self.fx.tmp.name) / "response.json"
        self.response.write_bytes(json_bytes({"candidates": [
            {"id": cid, "expression": text, "rationale": "test string", "signals": sig}
            for _, cid, text, sig in sh.CANDIDATES]}))

    def fake_run(self, path, label, timeout, jobs, workspace_root, queue_timeout):
        """Runner-shaped blocking run (MOCK statuses), laid out as the runtime's own fixtures are."""
        script = Path(path).read_bytes()
        covers = [n for n in re.findall(r"^cover -name (\S+) ", script.decode(), re.M) if n.startswith("CIV_BLK_G_")]
        events = [sh.SERV_CONTEXT, *sh.cut_events(), {"event": "h_assumes", "assumes": " ".join(h.ASSUMPTIONS)},
                  sh.policy("blocking", 60)]
        events += [sh.result_event(f"<embedded>::{n}", native.GATE_KIND, self.statuses.get(n, "covered"))
                   for n in covers]
        self.runs += 1
        run_id = f"run-gate-{self.runs}"
        run_dir = Path(workspace_root) / "artifacts" / "runs" / run_id
        run_dir.mkdir(parents=True)
        (run_dir / "manifest.json").write_text(json.dumps({
            "run_id": run_id, "label": label, "script": str(Path(path).resolve()),
            "script_sha256": digest(script), "engine_jobs": jobs, "watchdog_seconds": timeout}))
        result = {"run_id": run_id, "run_dir": str(run_dir), "outcome": "completed", "returncode": 0,
                  "error": None, "events": events, "sources_changed": False, "artifact_errors": [],
                  "retained_slot": None, "elapsed_seconds": 1.0}
        (run_dir / "result.json").write_text(json.dumps(result))
        sh.Workspace.write_events(run_dir, events)
        (run_dir / "helper-native.json").write_text(json.dumps({"version": "2024.12"}))
        return result

    def submit(self):
        first = self.loop.step()
        self.assertEqual((first["status"], first["driver"]), ("awaiting_response", "rd"))
        return first, self.loop.step(self.response, first["request_sha256"], "test-fixture:not-model-output")

    def test_loop_admission_is_accepted_by_the_real_gate_and_nonblocking_feeds_back(self):
        first, second = self.submit()
        self.assertEqual((second["status"], second["round"]), ("awaiting_response", 2), second)
        r1 = self.loop.data["rounds"][0]
        data = Path(r1["response"]["contracts"]).read_bytes()
        _, out = bridge.convert(Path(first["request_path"]), self.response, "test-fixture:not-model-output",
                                first["request_sha256"])
        self.assertEqual(data, json_bytes(out))  # the bridge CLI's canonical bytes
        self.assertEqual(self.runs, 1)
        self.assertEqual(r1["gate"]["eligible"], [])
        self.assertEqual(set(r1["gate"]["verdicts"].values()), {"not_blocked"})
        self.assertEqual(r1["outcome"], "no_blocked_candidate")
        blocking = [e for e in self.ops.feedback[1] if e["phase"] == "blocking"]
        self.assertEqual({c["expression"] for c in blocking[0]["candidates"]}, {t for _, _, t, _ in sh.CANDIDATES})
        self.assertEqual({c["verdict"] for c in blocking[0]["candidates"]}, {"not_blocked"})
        # Regression: the old indent-2 json.dump bytes are refused by the runtime's attribution check.
        pretty = json.dumps(json.loads(data), indent=2, sort_keys=True).encode()
        with self.assertRaisesRegex(ValueError, "re-derived admission"):
            native.gate_inputs(self.ws.job, self.ws.workspace, self.fx.consumer_dir, self.fx.replay_dir, pretty)

    def test_blocked_candidates_reach_the_runtime_subset_bound_to_this_request(self):
        self.statuses = {self.fx.cover("true"): "unreachable", self.fx.cover("hold"): "unreachable"}
        with self.assertRaises(ProviderReached):
            self.submit()
        r1 = self.loop.data["rounds"][0]
        self.assertEqual(r1["gate"]["eligible"], [sh.NAMES["true"], sh.NAMES["hold"]])
        subset, gate = self.ops.subsets[0]
        admitted = {c["name"]: c for c in json.loads(Path(r1["response"]["contracts"]).read_bytes())["contracts"]}
        self.assertEqual(json.loads(subset)["contracts"], [admitted[sh.NAMES["true"]], admitted[sh.NAMES["hold"]]])
        self.assertEqual((gate["blocking_phase"], gate["request_sha256"]),
                         (str(Path(r1["blocking"]).resolve()), r1["request"]["sha256"]))


if __name__ == "__main__":
    unittest.main()
