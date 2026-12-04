"""Offline tests for opt-in seed contracts (`serv_bc_loop init --seed-contracts`).

No Jasper, no model. Loop tests reuse test_serv_bc_loop's FakeOps (TEST-ONLY stand-ins). Native tests use
test_serv_hierarchy's runner-shaped workspace: real provider_script / provider_record / provider_evidence /
load_certified / revalidate_consumer on hand-written runs. Nothing here is native evidence.
"""

import json
from pathlib import Path
import unittest
from unittest import mock

from civ import serv_bc_loop as bc
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
from civ.generation import digest, json_bytes
import test_serv_bc_loop as tl
import test_serv_hierarchy as sh

D = h.DECODE


def seed_file(root, rows, boundary="decode", name="seed.json", **over):
    data = {"schema": bc.SEED_SCHEMA, "source_cell": "rx-bc-sw-rcasf-n10-1", "source_case": "serv_insn_sw",
            "source_boundary": boundary,
            "contracts": [dict({"name": f"seed_{sid}", "source_id": sid, "source_round": r, "expression": e,
                                "text_sha256": digest(e.encode())}, **({"shape": s} if s else {}))
                          for sid, r, e, s in rows]}
    data.update(over)
    path = Path(root) / name
    path.write_bytes(json_bytes(data))
    return path


ROWS = [(f"c{i}_{i:012x}", i, f"o_mdu_op == 1'b{i % 2}", None) for i in range(1, 8)]   # 7 seeds -> 3 batches


class SeedOps(tl.FakeOps):
    """FakeOps plus the seed provider: `seed_proves` names the seeds each batch proves."""

    def __init__(self, *args, seed_proves=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.seed_proves = seed_proves

    def seed_provider(self, job, ws, seed_path):
        batch = json.loads(Path(seed_path).read_bytes())
        self.calls.append(("seed_provider", [c["name"] for c in batch["contracts"]]))
        proved = [c for c in batch["contracts"] if self.seed_proves is None or c["name"] in self.seed_proves]
        return self._phase("provider", {"certified": proved}, proved=proved, gate=None, seed=batch["seed"],
                           names=[c["name"] for c in batch["contracts"]]), {}

    def seed_proof(self, job, phase, ws):
        data = self.data[str(phase)]
        if data.get("seed") is None:
            raise ValueError(f"{phase} is not a seed provider phase")
        proved = {c["name"] for c in data["proved"]}
        return {"run_id": tl.run_id(phase), "proved": data["proved"], "seed": data["seed"],
                "verdicts": {n: "proved" if n in proved else "pending" for n in data["names"]}}

    def consumer(self, job, ws, certified, seed_phases=None):
        self.calls.append(("consumer", list(certified), list(seed_phases or [])))
        contracts = [dict(c, provider_phase=str(Path(p).resolve()), provider_run_id=tl.run_id(p))
                     for p in certified for c in self.data[str(p)]["proved"]]
        return self._phase("consumer", {"contracts": contracts, "gate_required": True},
                           targets=self.consumers.pop(0)), {}

    def certified(self, job, phases, ws, seed_phases=None):
        self.calls.append(("certified", list(phases), list(seed_phases or [])))
        out = []
        for phase in phases:
            data = self.data[str(phase)]
            if data.get("seed") is not None:
                if str(phase) not in (seed_phases or []):
                    raise ValueError("a seed phase imported without being named")
            elif data["gate"] is None:
                raise ValueError("not bound to a blocking gate")
            out += data["proved"]
        return out


class LoopSeeds(tl.LoopCase):
    def test_default_loop_has_no_seed_and_passes_no_keyword(self):
        ops = tl.FakeOps(self.root, [tl.both(tl.PROVED)], [])   # FakeOps refuses any seed keyword
        loop = self.loop(ops)
        self.assertEqual(loop.step()["outcome"], "proved_under_certified_contracts")
        self.assertNotIn("seed", self.index())
        self.assertFalse((self.root / "loop" / "seed").exists())

    def test_seeds_are_proved_before_round_one_and_assumed_by_every_consumer(self):
        ops = SeedOps(self.root, [{"rd": tl.CEX, "pc": tl.PROVED}, tl.both(tl.PROVED)], [tl.SP], proves=[["c1"]],
                      gate={"c1": "blocked"}, seed_proves={f"seed_{ROWS[i][0]}" for i in (0, 1, 4, 6)})
        loop = self.loop(ops, max_c_rounds=1, seed_contracts=seed_file(self.root, ROWS))
        idx = self.index()["seed"]
        self.assertEqual((idx["contracts"], len(idx["batches"]), idx["providers"]), (7, 3, []))
        self.assertEqual(loop.status()["action"], "seed_provider")
        first = loop.step()
        self.assertEqual((first["status"], first["round"]), ("awaiting_response", 1))
        kinds = [c[0] for c in ops.calls if c[0] in ("seed_provider", "consumer")]
        self.assertEqual(kinds, ["seed_provider"] * 3 + ["consumer"])
        self.assertEqual([len(c[1]) for c in ops.calls if c[0] == "seed_provider"], [3, 3, 1])
        seed = self.index()["seed"]
        # batch 1 proves two, batch 2 one, batch 3 one: all three phases are certified, in order, before any round
        consumer = next(c for c in ops.calls if c[0] == "consumer")
        self.assertEqual(consumer[1], seed["providers"])
        self.assertEqual(consumer[2], seed["providers"])
        self.assertEqual([r["name"] for r in seed["summary"]["admitted"]],
                         [f"seed_{ROWS[i][0]}" for i in (0, 1, 4, 6)])
        self.assertEqual([(r["name"], r["verdict"]) for r in seed["summary"]["dropped"]],
                         [(f"seed_{ROWS[i][0]}", "pending") for i in (2, 3, 5)])
        # the ordinary round is unchanged: one request, candidate limit and round limit as configured
        self.assertEqual([c[3] for c in ops.calls if c[0] == "request"], [3])
        done = self.answer(loop, first, ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual(done["outcome"], "proved_under_certified_contracts", done)
        retry = [c for c in ops.calls if c[0] == "consumer"][-1]
        self.assertEqual(retry[1][:3], seed["providers"])
        self.assertEqual(len(retry[1]), 4)
        self.assertEqual(len(self.index()["rounds"]), 2)   # seeds use no round
        self.assertEqual([c["kind"] for c in done["native_calls"]][:3], ["seed_provider"] * 3)
        self.assertEqual(done["seed"]["summary"], seed["summary"])

    def test_no_seed_proved_runs_the_default_consumer_call(self):
        ops = SeedOps(self.root, [tl.both(tl.PROVED)], [], seed_proves=set())
        loop = self.loop(ops, seed_contracts=seed_file(self.root, ROWS[:2]))
        self.assertEqual(loop.step()["outcome"], "proved_under_certified_contracts")
        self.assertEqual([c for c in ops.calls if c[0] == "consumer"], [("consumer", [], [])])
        self.assertEqual(len(self.index()["seed"]["summary"]["dropped"]), 2)

    def test_bad_seed_files_refuse_before_anything_is_created(self):
        ops = SeedOps(self.root, [], [])
        bad = [dict(over={"schema": "other"}), dict(boundary="rf_ram_if"),
               dict(rows=[("x", 1, "o_mdu_op", "hist_v1")]),
               dict(rows=[ROWS[0], ROWS[0]])]
        for i, case in enumerate(bad):
            path = seed_file(self.root, case.get("rows", ROWS[:1]), case.get("boundary", "decode"), f"bad-{i}.json",
                             **case.get("over", {}))
            with self.subTest(i=i), self.assertRaises(bc.LoopRefused):
                bc.Loop(self.root / f"loop-{i}", ops).init(ops.job, seed_contracts=path)
            self.assertFalse((self.root / f"loop-{i}").exists())
        wrong = seed_file(self.root, ROWS[:1], name="wrong.json")
        data = json.loads(wrong.read_bytes())
        data["contracts"][0]["text_sha256"] = "0" * 64
        wrong.write_bytes(json_bytes(data))
        with self.assertRaises(bc.LoopRefused):
            bc.Loop(self.root / "loop-w", ops).init(ops.job, seed_contracts=wrong)

    def test_tampered_seed_copy_or_batch_refuses(self):
        ops = SeedOps(self.root, [tl.both(tl.PROVED)], [])
        loop = self.loop(ops, seed_contracts=seed_file(self.root, ROWS[:2]))
        copy = self.root / "loop" / "seed" / "batch-1.json"
        copy.write_bytes(copy.read_bytes().replace(b"1'b1", b"1'b0"))
        with self.assertRaisesRegex(bc.LoopRefused, "seed batches"):
            loop.step()

    def test_seed_phase_must_be_bound_to_its_batch(self):
        ops = SeedOps(self.root, [tl.both(tl.PROVED)], [])
        loop = self.loop(ops, seed_contracts=seed_file(self.root, ROWS[:2]))
        original = ops.seed_proof
        ops.seed_proof = lambda job, phase, ws: dict(original(job, phase, ws),
                                                     seed=dict(original(job, phase, ws)["seed"], source_cell="x"))
        with self.assertRaisesRegex(bc.LoopRefused, "not bound to seed batch"):
            loop.step()

    def test_goal_loop_refuses_seeds_and_cli_flag(self):
        ops = SeedOps(self.root, [], [])
        path = seed_file(self.root, ROWS[:1])
        with self.assertRaises(bc.LoopRefused):
            bc.Loop(self.root / "loop-g", ops).init(ops.job, {"global_run_dir": "g", "candidate_id": "c",
                                                               "helper_key": "k"}, seed_contracts=path)
        with mock.patch.object(bc, "NativeOps", return_value=ops):
            with mock.patch("sys.stdout"):
                bc.main(["init", "--loop", str(self.root / "loop"), "--job", str(ops.job),
                         "--seed-contracts", str(path)])
        self.assertEqual(self.index()["seed"]["contracts"], 1)

    def test_native_ops_keywords_only_when_seeded(self):
        calls = []

        def consumer(job, ws, certified, require_gate=False, goal_binding=None, local_proofs=(),
                     prove_seconds=None, seed_phases=()):
            calls.append((list(certified), require_gate, list(seed_phases), list(local_proofs)))
            return "dir", {}

        def load_certified(job, phases, boundary, ws, require_gate=False, seed_phases=()):
            calls.append(("load", list(phases), require_gate, list(seed_phases)))
            return []

        native_ns = mock.Mock(consumer=consumer, load_certified=load_certified, __name__="n")
        ops = bc.NativeOps(native_ns, mock.Mock())
        ops.consumer("j", "w", ["a"])
        ops.consumer("j", "w", ["s", "a"], seed_phases=["s"])
        ops.consumer("j", "w", ["s", "a"], local=["l"], seed_phases=["s"])
        ops.certified("j", ["a"], "w")
        ops.certified("j", ["s"], "w", seed_phases=["s"])
        self.assertEqual(calls, [(["a"], True, [], []), (["s", "a"], True, ["s"], []), (["s", "a"], True, ["s"], ["l"]),
                                 ("load", ["a"], True, []), ("load", ["s"], True, ["s"])])

        def old_consumer(job, ws, certified, require_gate=False):
            return "dir", {}
        old = bc.NativeOps(mock.Mock(consumer=old_consumer, __name__="old"), mock.Mock())
        old.consumer("j", "w", ["a"])
        with self.assertRaises(bc.RuntimeUnavailable):
            old.consumer("j", "w", ["s"], seed_phases=["s"])


class NativeSeeds(unittest.TestCase):
    """Real native provider records / imports on hand-written runner-shaped runs."""

    def setUp(self):
        self.fx = sh.BlockingGate("test_gate_fails_closed")
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.ws = self.fx.ws

    def batch(self, rows, **seed_over):
        contracts = [{"name": f"seed_{sid}", "expression": e} for sid, _, e, _ in rows]
        seed = dict({"source_cell": "src-cell", "seed_sha256": "a" * 64,
                     "entries": [{"name": f"seed_{sid}", "source_id": sid, "source_round": r,
                                  "text_sha256": digest(e.encode())} for sid, r, e, _ in rows]}, **seed_over)
        return json_bytes({"contracts": contracts, "seed": seed})

    def run_seed(self, data, statuses=None):
        """native.provider(seed_path=...) with only the runner replaced by a runner-shaped run."""
        supported, _ = native.parse_contracts(json.loads(data), D)
        events = sh.provider_context_events() + [
            sh.policy("smoke", 10), sh.result_event("<embedded>::civ_hs_pulse", "provider_smoke", "covered"),
            sh.result_event("<embedded>::civ_hs_level", "provider_smoke", "covered"), sh.policy("contract", 30)]
        events += [sh.result_event(f"civ_hp_{c['name']}", "provider_contract", (statuses or {}).get(c["name"], "proven"))
                   for c in supported]
        path = Path(self.fx.tmp.name) / f"batch-{self.ws.count}.json"
        path.write_bytes(data)

        def run_phase(job, phase, script, purpose, workspace, extra=None, budget=None):
            self.assertEqual(script, native.provider_script(job, D, supported))   # the unchanged provider script
            directory, call = self.ws.run(phase, script, events, extra)
            return directory, None, call
        with mock.patch.object(native, "run_phase", run_phase):
            return native.provider(self.ws.job, self.ws.workspace, seed_path=path)

    def test_seed_phase_imports_only_when_named_and_carries_its_origin(self):
        rows = [("c1_aaaaaaaaaaaa", 1, "!o_mdu_op", None), ("c2_bbbbbbbbbbbb", 2, "!o_rd_op", None)]
        phase, record = self.run_seed(self.batch(rows), {"seed_c2_bbbbbbbbbbbb": "cex"})
        self.assertTrue(record["usable"], record["problems"])
        self.assertEqual([c["name"] for c in record["certified"]], ["seed_c1_aaaaaaaaaaaa"])
        self.assertEqual(record["seed"]["source_cell"], "src-cell")
        with self.assertRaisesRegex(ValueError, "not bound to a blocking gate"):
            native.load_certified(self.ws.job, [phase], D, self.ws.workspace, require_gate=True)
        with self.assertRaisesRegex(ValueError, "only together with require_gate"):
            native.load_certified(self.ws.job, [phase], D, self.ws.workspace, seed_phases=[phase])
        with self.assertRaisesRegex(ValueError, "not among"):
            native.load_certified(self.ws.job, [], D, self.ws.workspace, require_gate=True, seed_phases=[phase])
        (c,) = native.load_certified(self.ws.job, [phase], D, self.ws.workspace, require_gate=True,
                                     seed_phases=[phase])
        self.assertEqual((c["origin"], c["seed_source_id"], c["seed_source_cell"], c["seed_text_sha256"]),
                         ("seed", "c1_aaaaaaaaaaaa", "src-cell", digest(b"!o_mdu_op")))
        self.assertNotIn("gate_phase", c)
        # A consumer record that names the seed phase re-derives; without the name it is refused.
        consumer = self.fx.consumer([c], {"rd": "cex", "pc": "proven"}, gate_required=True)
        rec = json.loads((consumer / "record.json").read_text())
        rec["seed_phases"] = [str(Path(phase).resolve())]
        (consumer / "record.json").write_text(json.dumps(rec))
        self.assertTrue(native.revalidate_consumer(self.ws.job, consumer, self.ws.workspace)["cut_valid"])
        del rec["seed_phases"]
        (consumer / "record.json").write_text(json.dumps(rec))
        with self.assertRaises(ValueError):
            native.revalidate_consumer(self.ws.job, consumer, self.ws.workspace)

    def test_gate_bound_or_tampered_phases_are_not_seeds(self):
        gate_dir, _, _ = self.fx.gate(self.fx.expected_statuses())
        data, _ = native.gate_subset(self.ws.job, gate_dir, self.ws.workspace)
        gated, _ = self.fx.provider_run(data)
        with self.assertRaisesRegex(ValueError, "exactly"):
            native.load_certified(self.ws.job, [gated], D, self.ws.workspace, require_gate=True, seed_phases=[gated])
        rows = [("c1_aaaaaaaaaaaa", 1, "!o_mdu_op", None)]
        phase, _ = self.run_seed(self.batch(rows))
        record = json.loads((phase / "record.json").read_text())
        record["seed"]["source_cell"] = "forged"
        (phase / "record.json").write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError, "seed binding"):
            native.load_certified(self.ws.job, [phase], D, self.ws.workspace, require_gate=True, seed_phases=[phase])

    def test_bad_batches_refuse_before_any_run(self):
        rows = [("c1_aaaaaaaaaaaa", 1, "!o_mdu_op", None)]
        bad = [self.batch(rows, source_cell=""),
               json_bytes(dict(json.loads(self.batch(rows)), gate={})),
               json_bytes({"contracts": [{"name": "c1", "expression": "!o_mdu_op"}],
                           "seed": json.loads(self.batch(rows))["seed"]})]
        for data in bad:
            with self.subTest(data=data[:60]), self.assertRaises(ValueError):
                native.check_seed(json.loads(data), D)
        with self.assertRaisesRegex(ValueError, "alone"):
            native.provider(self.ws.job, self.ws.workspace, contracts_path="x", seed_path="y")


if __name__ == "__main__":
    unittest.main()
