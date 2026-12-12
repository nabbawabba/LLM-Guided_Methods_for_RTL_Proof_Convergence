"""Offline tests for the opt-in seed helpers of the global helper flow (`serv_global init --seed-helpers FILE`).

Fixtures are test_serv_global / test_serv_global_rounds (fake runner, request double plus the real request layer's
`feedback`, guard pin, SST export); nothing here is native evidence. Covered: the seed file is validated and pinned
in flow.json; the seeds are assumed, in order, in P0, SST, gate, each direct proof and the retry, and every roster
check expects them; they are never in a bundle, a request, a prior attempt or a certificate; a later batch assumes
seeds plus the parent's certified helpers and must state the same seed file; a seeded retry still needs a
certified helper; a default run is unchanged (the existing suites).
"""

import json
from pathlib import Path
import unittest

from civ import serv_global as sg
from civ import serv_hierarchy as h
import test_serv_global as tg
import test_serv_global_rounds as tr

SEEDS = (f"{tg.OPCODE} != 5'b00001", f"{tg.OPCODE} != 5'b00010")
SEED_ASSUMES = [f"<embedded>::civ_gh_seed_{i}" for i in range(1, len(SEEDS) + 1)]


def assumes(n_certs=0, seeded=True):
    return [*h.ASSUMPTIONS, *(SEED_ASSUMES if seeded else []),
            *[f"<embedded>::civ_gh_cert_{i}" for i in range(1, n_certs + 1)]]


class Seeded(tr.Rounds):
    def seed_file(self, name="seeds.json", exprs=SEEDS, **extra):
        path = self.tmp / name
        path.write_text(json.dumps(dict({"helpers": [{"expression": e, "source": f"case/h_{i}"}
                                                     for i, e in enumerate(exprs)],
                                         "recertification": {"run_dir": "test"}}, **extra)))
        return path

    def begin(self, seeds=None):
        self.out = self.root_out
        self.seeds = seeds or self.seed_file()
        sg.init(self.job, self.root, self.out, self.api, seed_helpers=self.seeds)
        self.runs.queue.append((tg.connected(tr.rosters(assumes()), tg.record(tg.RD, sg.P_KIND, "proven"),
                                             tg.record(tg.PC, sg.P_KIND, "time_limit")), {}))
        return sg.p0(self.out, self.api)

    def seeded_sst(self, n_certs=0):
        events = [tr.rosters(assumes(n_certs)),
                  tg.record(tg.PC, "sst", "undetermined", raw_reason=tr.SST_RAW, sst="1", trace_id="1"),
                  {"event": "trace", "trace_id": "1", "tag": "SST", "waveform": "cti.vcd"},
                  {"event": "sst_trace_info", "trace_id": "1", "length": "2"}, *tg.SIGNALS]
        self.runs.queue.append((tg.connected(*events), {"cti-signals.vcd": tg.VCD, "cti.vcd": tg.VCD}))
        return sg.sst(self.out, self.api)

    def seeded_gate(self, n_certs=0, candidates=(("h_a", tg.H1), ("h_b", tg.H2))):
        turn = self.model_turn(candidates=candidates)
        binding = {"request": str(turn / "request.json"), "response": str(turn / "response.json"),
                   "artifacts": str(turn / "artifacts"), "declared": tg.DECLARED}
        prepared = sg.admitted_gate(self.out, self.job, sg.flow_record(self.out), self.api, binding)
        widths = [{"event": "cti_width", "path": s.path, "width": str(s.width)} for s in prepared["witness"].signals]
        covers = [tg.sh.result_event(f"<embedded>::{tg.blk.COVER_PREFIX}{sg.PREFIX}_{k}", sg.GATE_KIND, v)
                  for k, v in {"BASE": "covered", "H1": "unreachable", "H2": "covered"}.items()]
        self.runs.queue.append((tg.connected(tr.rosters(assumes(n_certs)), *tg.init_events(), *widths, *covers), {}))
        return sg.gate(self.out, binding["request"], binding["response"], binding["artifacts"], tg.DECLARED, self.api)

    def seeded_proof(self, cid="h_a", k=1, status="proven", seeded=True):
        roster = {"event": "cti_rosters", "asserts": " ".join([*h.TARGETS.values(), f"<embedded>::civ_gh_{k}"]),
                  "assumes": " ".join(assumes(0, seeded))}
        self.runs.queue.append((tg.connected(roster, tg.record(f"civ_gh_{k}", sg.PROOF_KIND, status)), {}))
        return sg.h_proof(self.out, cid, self.api)

    def seeded_retry(self, n_certs, rd="proven", pc="time_limit"):
        self.runs.queue.append((tg.connected(tr.rosters(assumes(n_certs)), tg.record(tg.RD, sg.P_KIND, rd),
                                             tg.record(tg.PC, sg.P_KIND, pc)), {}))
        return sg.retry(self.out, api=self.api)

    def seeded_root(self):
        self.begin()
        self.seeded_sst()
        self.seeded_gate()
        self.seeded_proof()
        return self.seeded_retry(1)


def assume_lines(path):
    return [l for l in Path(path).read_text().splitlines() if l.startswith("assume ")]


SEED_LINES = [f"assume -name civ_gh_seed_{i} {{{e}}}" for i, e in enumerate(SEEDS, 1)]


class Root(Seeded):
    def test_the_seed_file_is_pinned_and_assumed_in_every_native_stage(self):
        p0 = self.begin()
        record = sg.flow_record(self.out)
        self.assertEqual([x["expression"] for x in record["seed_helpers"]["helpers"]], list(SEEDS))
        self.assertEqual(record["seed_helpers"]["sha256"], sg.digest(self.seeds.read_bytes()))
        self.assertEqual(p0["problems"], [])
        self.assertEqual(assume_lines(self.out / "p0" / "script.tcl"), SEED_LINES)
        sst = self.seeded_sst()
        self.assertEqual((sst["verdict"], sst["problems"]), ("cti", []))
        self.assertEqual(assume_lines(self.out / "sst" / "script.tcl"), SEED_LINES)
        gate = self.seeded_gate()
        self.assertEqual(gate["problems"], [])
        self.assertEqual(assume_lines(self.out / "gate" / "script.tcl"), SEED_LINES)
        proof = self.seeded_proof()
        self.assertEqual((proof["verdict"], proof["problems"]), ("proved_global", []))
        self.assertEqual(assume_lines(self.out / "h-proof-h_a" / "script.tcl"), SEED_LINES)
        retry = self.seeded_retry(1)
        self.assertEqual(retry["problems"], [])
        self.assertEqual(assume_lines(self.out / "retry" / "script.tcl"),
                         SEED_LINES + [f"assume -name civ_gh_cert_1 {{{tg.H1}}}"])
        self.assertEqual([c["binding"]["candidate_id"] for c in retry["certificates"]], ["h_a"])
        self.assertEqual(retry["targets"]["rd"]["outcome"], "proved_under_certified_h")

    def test_seeds_are_never_in_the_bundle_or_the_request(self):
        self.begin()
        self.seeded_sst()
        bundle = sg.bundle(self.out, self.api)
        text = json.dumps(bundle)
        self.assertNotIn("seed", text)
        self.assertTrue(all(e not in text for e in SEEDS))
        self.assertEqual(bundle["prior_attempts"], [])
        self.assertTrue(all(e not in self.api.rebuild(bundle).payload.decode() for e in SEEDS))

    def test_a_missing_seed_in_any_roster_is_a_problem(self):
        self.out = self.root_out
        sg.init(self.job, self.root, self.out, self.api, seed_helpers=self.seed_file())
        self.runs.queue.append((tg.connected(tr.rosters(assumes(seeded=False)), tg.record(tg.RD, sg.P_KIND, "proven"),
                                             tg.record(tg.PC, sg.P_KIND, "time_limit")), {}))
        self.assertTrue(sg.p0(self.out, self.api)["problems"])

    def test_a_direct_proof_without_the_seed_roster_is_an_error(self):
        self.begin()
        self.seeded_sst()
        self.seeded_gate()
        proof = self.seeded_proof(seeded=False)
        self.assertEqual(proof["verdict"], "error")

    def test_the_identity_names_the_seeds(self):
        self.seeded_root()
        identity = sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)["identity"]
        self.assertEqual(identity["seed_helpers"]["expressions"], list(SEEDS))

    def test_a_seeded_retry_still_needs_a_certified_helper(self):
        self.begin()
        self.seeded_sst()
        self.seeded_gate()
        self.seeded_proof(status="time_limit")
        with self.assertRaisesRegex(sg.GlobalRefused, "No certified helper"):
            sg.retry(self.out, api=self.api)

    def test_bad_seed_files_refuse_before_any_write(self):
        for exprs, why in (([], "1..64 helpers"), ([SEEDS[0], SEEDS[0]], "twice"), (["a {b}"], "without braces"),
                           (["a; b"], "without braces"), ([""], "non-empty")):
            with self.subTest(exprs=exprs):
                with self.assertRaisesRegex(sg.GlobalRefused, why):
                    sg.init(self.job, self.root, self.root_out, self.api, seed_helpers=self.seed_file(exprs=exprs))
                self.assertFalse(self.root_out.exists())


class LaterBatches(Seeded):
    def test_a_child_assumes_seeds_then_parent_helpers_and_states_the_same_seeds(self):
        self.seeded_root()
        self.out = self.tmp / "child-none"
        with self.assertRaisesRegex(sg.GlobalRefused, "parent's seed helpers"):
            sg.init(self.job, self.root, self.out, self.api, parent=self.root_out)
        self.out = self.tmp / "child-other"
        with self.assertRaisesRegex(sg.GlobalRefused, "parent's seed helpers"):
            sg.init(self.job, self.root, self.out, self.api, parent=self.root_out,
                    seed_helpers=self.seed_file("other.json", exprs=SEEDS[:1]))
        self.assertFalse(self.out.exists())
        self.out = self.tmp / "child"
        sg.init(self.job, self.root, self.out, self.api, parent=self.root_out, seed_helpers=self.seeds)
        record = sg.flow_record(self.out)
        self.assertEqual(len(record["parent"]["certificates"]), 1)
        sst = self.child_sst(assumes=assumes(1))
        self.assertEqual((sst["verdict"], sst["problems"]), ("cti", []))
        self.assertEqual(assume_lines(self.out / "sst" / "script.tcl"),
                         SEED_LINES + [f"assume -name civ_gh_cert_1 {{{tg.H1}}}"])
        bundle = sg.bundle(self.out, self.api)
        self.assertEqual([x["expression"] for x in bundle["refinement"]["assumed_helpers"]], [tg.H1])
        self.assertEqual(len(bundle["prior_attempts"]), 1)
        self.assertTrue(all(e not in json.dumps(bundle) for e in SEEDS))
        gate = self.child_gate(assumes=assumes(1))
        self.assertEqual(gate["problems"], [])
        proof = self.seeded_proof("h_a", 1)
        self.assertEqual(proof["verdict"], "proved_global")
        self.assertEqual(assume_lines(self.out / "h-proof-h_a" / "script.tcl"), SEED_LINES)
        report = self.seeded_retry(2)
        self.assertEqual(report["problems"], [])
        self.assertEqual(len(report["certificates"]), 2)
        self.assertEqual(len(assume_lines(self.out / "retry" / "script.tcl")), len(SEEDS) + 2)
        # a capped batch 3 from that child re-derives the child retry under seeds + two certificates
        self.out = self.tmp / "batch3"
        sg.init(self.job, self.root, self.out, self.api, parent=self.tmp / "child", h_batch_cap=4, batch=3,
                seed_helpers=self.seeds)
        self.assertEqual(len(sg.flow_record(self.out)["parent"]["certificates"]), 2)

    def test_a_p0_basis_batch_assumes_the_seeds_only(self):
        self.begin()
        self.seeded_sst()
        self.seeded_gate()
        self.seeded_proof(status="time_limit")           # nothing certified: the next batch has the P0 basis
        self.out = self.tmp / "batch2"
        sg.init(self.job, self.root, self.out, self.api, parent=self.root_out, h_batch_cap=4, batch=2,
                seed_helpers=self.seeds)
        self.assertEqual(sg.flow_record(self.out)["parent"]["basis"], "p0")
        sst = self.child_sst(assumes=assumes(0))
        self.assertEqual(sst["problems"], [])
        self.assertEqual(assume_lines(self.out / "sst" / "script.tcl"), SEED_LINES)
        self.assertEqual(sg.bundle(self.out, self.api)["prior_attempts"], [])


class Cli(Seeded):
    def test_the_cli_passes_the_seed_file_only_when_given(self):
        calls = []
        real = sg.init
        try:
            sg.init = lambda *a, **k: calls.append(k) or {}
            sg.main(["init", "--job", "j", "--workspace-root", "w", "--out", "o"])
            sg.main(["init", "--job", "j", "--workspace-root", "w", "--out", "o", "--seed-helpers", "s.json"])
        finally:
            sg.init = real
        self.assertNotIn("seed_helpers", calls[0])
        self.assertEqual(calls[1]["seed_helpers"], "s.json")


if __name__ == "__main__":
    unittest.main()
