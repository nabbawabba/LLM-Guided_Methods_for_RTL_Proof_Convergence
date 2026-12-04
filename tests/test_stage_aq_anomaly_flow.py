"""Offline tests for the opt-in anomaly listing in the global helper flow (`serv_global init --anomaly-listing`).

Fixtures are test_serv_global / test_serv_global_rounds / test_serv_global_batch_cap (fake runner, request double
plus the real request layer's `feedback`, guard pin, SST export); nothing here is native evidence. The request
double below builds its candidate cap the way the real request layer does (serv_helper_request.candidate_cap: 4
when the bundle carries anomaly_listing, else 2). Covered: the flag is pinned in flow.json and carried by every
bundle; a run so pinned admits, gates, proves and retries four helpers; a stock child and a capped batch assume up
to four helpers per earlier batch; a later batch must state its parent's setting; a default run is unchanged and
still refuses a third admitted helper; the constants equal the request layer's.
"""

import json
from pathlib import Path
import unittest

from civ import generation
from civ import serv_global as sg
from civ import serv_helper_request as shr
from civ import serv_hierarchy as h
import test_serv_global as tg
import test_serv_global_rounds as tr

EXPR = [f"{tg.OPCODE}[{i}] == 1'b0" for i in range(4)] + [f"{tg.OPCODE} != 5'b0000{i}" for i in range(1, 3)]
FOUR = tuple((f"h_{c}", EXPR[i]) for i, c in enumerate("abcd"))
FLAG = "every_anomaly"


def assumes(n):
    return [*h.ASSUMPTIONS, *[f"<embedded>::civ_gh_cert_{i}" for i in range(1, n + 1)]]


class AnomalyApi(tr.FeedbackApi):
    """The request double with the real layer's cap rule: 4 when the bundle carries anomaly_listing, else 2."""

    def rebuild(self, bundle):
        base = super().rebuild(bundle)
        context = json.loads(base.payload)["context"]
        cap = shr.MAX_CANDIDATES
        if "anomaly_listing" in bundle:
            context["anomaly_listing"] = shr.anomaly_block()
            cap = shr.ANOMALY_CANDIDATES
        context.pop("context_sha256")
        context["context_sha256"] = generation.digest(generation.json_bytes(context))
        return generation.GenerationRequest.create(instructions="test double", context=context, max_candidates=cap,
                                                   task=generation.HELPER_CANDIDATES)

    def read_request(self, path):
        data = Path(path).read_bytes()
        context = json.loads(data)["context"]
        return generation.GenerationRequest(data, shr.candidate_cap(context), generation.HELPER_CANDIDATES), context


class Anomaly(tr.Rounds):
    def setUp(self):
        super().setUp()
        self.api = AnomalyApi()

    def begin(self, flag=FLAG):
        self.out = self.root_out
        sg.init(self.job, self.root, self.out, self.api, **({"anomaly_listing": flag} if flag else {}))
        self.runs.queue.append((tg.connected(tg.record(tg.RD, sg.P_KIND, "proven"),
                                             tg.record(tg.PC, sg.P_KIND, "time_limit")), {}))
        sg.p0(self.out, self.api)

    def gate_n(self, candidates, k_assumed=0, statuses=None):
        turn = self.model_turn(candidates=candidates)
        binding = {"request": str(turn / "request.json"), "response": str(turn / "response.json"),
                   "artifacts": str(turn / "artifacts"), "declared": tg.DECLARED}
        prepared = sg.admitted_gate(self.out, self.job, sg.flow_record(self.out), self.api, binding)
        widths = [{"event": "cti_width", "path": s.path, "width": str(s.width)} for s in prepared["witness"].signals]
        statuses = statuses or dict({"BASE": "covered"}, **{f"H{i}": "unreachable" for i in range(1, len(candidates) + 1)})
        covers = [tg.sh.result_event(f"<embedded>::{tg.blk.COVER_PREFIX}{sg.PREFIX}_{k}", sg.GATE_KIND, v)
                  for k, v in statuses.items()]
        roster = [tr.rosters(assumes(k_assumed))] if k_assumed else []
        self.runs.queue.append((tg.connected(*roster, *tg.init_events(), *widths, *covers), {}))
        return sg.gate(self.out, binding["request"], binding["response"], binding["artifacts"], tg.DECLARED, self.api)

    def proof_k(self, cid, k, status="proven"):
        roster = {"event": "cti_rosters", "asserts": " ".join([*h.TARGETS.values(), f"<embedded>::civ_gh_{k}"]),
                  "assumes": " ".join(h.ASSUMPTIONS)}
        self.runs.queue.append((tg.connected(roster, tg.record(f"civ_gh_{k}", sg.PROOF_KIND, status)), {}))
        return sg.h_proof(self.out, cid, self.api)

    def retry_n(self, k_total, rd="proven", pc="time_limit"):
        self.runs.queue.append((tg.connected(tr.rosters(assumes(k_total)), tg.record(tg.RD, sg.P_KIND, rd),
                                             tg.record(tg.PC, sg.P_KIND, pc)), {}))
        return sg.retry(self.out, api=self.api)

    def root_with_four(self):
        self.begin()
        self.sst()
        gate = self.gate_n(FOUR)
        for k, (cid, _) in enumerate(FOUR, 1):
            self.proof_k(cid, k)
        return gate, self.retry_n(4)


class RootRun(Anomaly):
    def test_the_flag_is_pinned_and_every_bundle_and_request_carries_it(self):
        self.begin()
        self.assertEqual(sg.flow_record(self.out)["anomaly_listing"], FLAG)
        self.sst()
        bundle = sg.bundle(self.out, self.api)
        self.assertEqual(bundle["anomaly_listing"], FLAG)
        request = self.api.rebuild(bundle)
        self.assertEqual(request.max_candidates, 4)
        self.assertEqual(json.loads(request.payload)["context"]["anomaly_listing"]["max_candidates"], 4)

    def test_four_helpers_are_admitted_gated_proved_and_retried(self):
        gate, retry = self.root_with_four()
        self.assertEqual(sorted(gate["rows"]), [c for c, _ in FOUR])
        self.assertTrue(all(r["eligible"] for r in gate["rows"].values()))
        self.assertEqual(sorted(gate["verdicts"]), sorted(f"{sg.blk.COVER_PREFIX}{sg.PREFIX}_{k}"
                                                         for k in ("BASE", "H1", "H2", "H3", "H4")))
        script = (self.out / "gate" / "script.tcl").read_text().splitlines()
        self.assertEqual(len([l for l in script if l.startswith("cover ")]), 5)
        for k, (cid, expr) in enumerate(FOUR, 1):
            proof = (self.out / f"h-proof-{cid}" / "script.tcl").read_text()
            self.assertIn(f"assert -name civ_gh_{k} {{{expr}}}", proof)
            self.assertNotIn("assume ", proof)                       # each proved alone, original init and 5E only
        self.assertEqual([c["binding"]["candidate_id"] for c in retry["certificates"]], [c for c, _ in FOUR])
        lines = (self.out / "retry" / "script.tcl").read_text().splitlines()
        self.assertEqual([l for l in lines if l.startswith("assume ")],
                         [f"assume -name civ_gh_cert_{k} {{{e}}}" for k, (_, e) in enumerate(FOUR, 1)])

    def test_a_fifth_admitted_helper_refuses_before_any_launch(self):
        self.begin()
        self.sst()
        launches = len(self.runs.launches)
        five = FOUR + (("h_e", EXPR[4]),)
        turn = self.model_turn(candidates=five)
        binding = {"request": str(turn / "request.json"), "response": str(turn / "response.json"),
                   "artifacts": str(turn / "artifacts"), "declared": tg.DECLARED}
        with self.assertRaisesRegex(sg.GlobalRefused, "At most 4 helpers in one batch"):
            sg.admitted_gate(self.out, self.job, sg.flow_record(self.out), self.api, binding)
        self.assertEqual(len(self.runs.launches), launches)

    def test_an_unknown_value_refuses_before_any_write(self):
        with self.assertRaisesRegex(sg.GlobalRefused, "anomaly_listing must be one of"):
            sg.init(self.job, self.root, self.root_out, self.api, anomaly_listing="every")
        self.assertFalse(self.root_out.exists())


class LaterBatches(Anomaly):
    def test_a_stock_child_assumes_four_root_helpers_and_states_the_same_setting(self):
        self.root_with_four()
        self.out = self.tmp / "nochild"
        with self.assertRaisesRegex(sg.GlobalRefused, "parent's anomaly listing"):
            sg.init(self.job, self.root, self.out, self.api, parent=self.root_out)
        self.assertFalse(self.out.exists())
        self.out = self.tmp / "child"
        sg.init(self.job, self.root, self.out, self.api, parent=self.root_out, anomaly_listing=FLAG)
        record = sg.flow_record(self.out)
        self.assertEqual((record["anomaly_listing"], len(record["parent"]["certificates"])), (FLAG, 4))
        self.child_sst(assumes=assumes(4))
        bundle = sg.bundle(self.out, self.api)
        self.assertEqual(bundle["anomaly_listing"], FLAG)
        self.assertEqual(len(bundle["refinement"]["assumed_helpers"]), 4)
        self.assertEqual(len(bundle["prior_attempts"]), 4)
        gate = self.gate_n(tuple((f"h_c{i}", EXPR[i]) for i in range(4)), k_assumed=4)
        self.assertEqual(len(gate["rows"]), 4)
        for k in range(1, 5):
            self.proof_k(f"h_c{k - 1}", k)
        report = self.retry_n(8)
        self.assertEqual(len(report["certificates"]), 8)            # root four first, then the child's four
        # a capped batch 3 from that child: 8 earlier helpers are within 4 * (3 - 1)
        self.out = self.tmp / "batch3"
        sg.init(self.job, self.root, self.out, self.api, parent=self.tmp / "child", h_batch_cap=4, batch=3,
                anomaly_listing=FLAG)
        self.assertEqual(len(sg.flow_record(self.out)["parent"]["certificates"]), 8)
        self.out = self.tmp / "batch3-default"
        with self.assertRaisesRegex(sg.GlobalRefused, "parent's anomaly listing"):
            sg.init(self.job, self.root, self.out, self.api, parent=self.tmp / "child", h_batch_cap=4, batch=3)

    def test_a_flagged_child_of_a_default_root_refuses(self):
        self.make_root()                                             # the stock root of test_serv_global_rounds
        self.out = self.tmp / "child"
        with self.assertRaisesRegex(sg.GlobalRefused, "parent's anomaly listing"):
            sg.init(self.job, self.root, self.out, self.api, parent=self.root_out, anomaly_listing=FLAG)
        self.assertFalse(self.out.exists())


class DefaultUnchanged(Anomaly):
    def test_a_default_run_writes_no_key_and_still_refuses_a_third_helper(self):
        self.begin(flag=None)
        record = sg.flow_record(self.out)
        self.assertNotIn("anomaly_listing", record)
        self.assertEqual(sg.max_helpers(record), sg.MAX_HELPERS)
        self.sst()
        bundle = sg.bundle(self.out, self.api)
        self.assertNotIn("anomaly_listing", bundle)
        self.assertEqual(self.api.rebuild(bundle).max_candidates, 2)
        turn = self.model_turn(candidates=FOUR[:3])
        binding = {"request": str(turn / "request.json"), "response": str(turn / "response.json"),
                   "artifacts": str(turn / "artifacts"), "declared": tg.DECLARED}
        with self.assertRaisesRegex(sg.GlobalRefused, "At most 2 helpers in one batch"):
            sg.admitted_gate(self.out, self.job, sg.flow_record(self.out), self.api, binding)

    def test_the_cli_passes_the_flag_only_when_given(self):
        calls = []
        with tg.mock.patch.object(sg, "init", side_effect=lambda *a, **k: calls.append((a, k)) or {}):
            sg.main(["init", "--job", "j", "--workspace-root", "w", "--out", "o"])
            sg.main(["init", "--job", "j", "--workspace-root", "w", "--out", "o", "--anomaly-listing", FLAG])
        self.assertNotIn("anomaly_listing", calls[0][1])
        self.assertEqual(calls[1][1]["anomaly_listing"], FLAG)

    def test_the_constants_are_the_request_layer_s(self):
        self.assertEqual(sg.ANOMALY_LISTINGS, (shr.ANOMALY_LISTING,))
        self.assertEqual(sg.ANOMALY_MAX_HELPERS, shr.ANOMALY_CANDIDATES)
        self.assertEqual(sg.MAX_HELPERS, shr.MAX_CANDIDATES)


if __name__ == "__main__":
    unittest.main()
