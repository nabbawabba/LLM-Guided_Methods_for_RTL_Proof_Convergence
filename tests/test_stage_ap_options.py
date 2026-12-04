"""Offline tests for the two opt-in Stage AP options; no Jasper and no model call.

R1 (civ.serv_cti.sst_lines(..., state_flops=True)): adds every non-array flop Jasper lists under the DUT instance to
the SST export. R2 (bundle key anomaly_listing): asks for one candidate per anomaly with a cap of 4.
Both are off by default, and off they must leave the SST lines and the request bytes unchanged.

The retained-evidence tests rebuild stored helper rounds (request-bundle.json -> request.json, and the rendered
prompt -> model/prompt.txt) from <final project>/artifacts/boundary-rfram-20261201 and are skipped where it is absent.
"""

import copy
import json
import os
from pathlib import Path
import unittest

from civ import claude_provider, generation
from civ import serv_cti as cti
from civ import serv_helper_request as req
from civ.generation import json_bytes

REPO = Path(__file__).resolve().parents[1]
STORE = Path(os.environ.get("CIV_STAGE_AP_STORE", REPO.parents[1] / "artifacts" / "boundary-rfram-20261201"))
ROUND_FILES = {1: ("root", "request.json", "model"), 2: ("child", "child-request.json", "child-model"),
               3: ("batch3", "batch3-request.json", "batch3-model"), 4: ("batch4", "batch4-request.json", "batch4-model")}
# (stage, case-draw, cell, round): the 13 class (a) rounds of Stage AO and the six Stage AP part 2 rounds.
ROUNDS = [("stage-ae", "bge-5", "ae-g-bge-5", 2), ("stage-ae", "sb-5", "ae-g-sb-5", 1), ("stage-ae", "sb-5", "ae-g-sb-5", 2),
          ("stage-ag", "bge-6", "ag-g-bge-6", 2), ("stage-ag", "bge-7", "ag-g-bge-7", 3),
          ("stage-aj", "bge-8", "ag-g-bge-8", 2), ("stage-aj", "bge-9", "ag-g-bge-9", 2),
          ("stage-ak", "jalr-6", "ak-g-jalr-6", 1), ("stage-ak", "jalr-6", "ak-g-jalr-6", 3),
          ("stage-ak", "jalr-6", "ak-g-jalr-6", 4), ("stage-ak", "jalr-7", "ak-g-jalr-7", 1),
          ("stage-ak", "jalr-7", "ak-g-jalr-7", 3), ("stage-ak", "jalr-7", "ak-g-jalr-7", 4),
          ("stage-ae", "add-5", "ae-g-add-5", 1), ("stage-ae", "xori-5", "ae-g-xori-5", 1),
          ("stage-ae", "andi-5", "ae-g-andi-5", 1), ("stage-ae", "slt-5", "ae-g-slt-5", 1),
          ("stage-ae", "srai-5", "ae-g-srai-5", 1), ("stage-ae", "jalr-5", "ae-g-jalr-5", 1)]
FORBIDDEN = ("pc", "program", "counter", "align", "low", "bit", "word", "wrapper", "uut", "rvfi", "insn", "branch",
             "jump", "trap", "interrupt", "fetch", "decode", "shift", "serv", "opcode", "register", "h_")


def round_paths(stage, case, cell, rnd):
    d = STORE / stage / "global" / case / cell
    level, request, model = ROUND_FILES[rnd]
    return d / level / "request-bundle.json", d / request, d / model / "prompt.txt"


def usable(stage, case, cell, rnd):
    try:
        bundle, request, prompt = round_paths(stage, case, cell, rnd)
        b = json.loads(bundle.read_bytes())
        return request.is_file() and prompt.is_file() and Path(b["cti"]["export_file"]).is_file()
    except (OSError, ValueError, KeyError):
        return False


AVAILABLE = [r for r in ROUNDS if usable(*r)]


class R2Wording(unittest.TestCase):
    def test_default_instructions_unchanged(self):
        for scope in req.SCOPES:
            self.assertEqual(req.instructions_for({"slice": {"scope": scope}}), req.INSTRUCTIONS[scope])
        self.assertEqual(req.candidate_cap({}), req.MAX_CANDIDATES)
        self.assertEqual(req.objective_block("strengthen"), req.OBJECTIVE_CONTEXT["strengthen"])

    def test_variant_states_cap_four_and_appends_last(self):
        child = {"slice": {"scope": "global"}, "refinement": {}, "helper_objective": {"name": "strengthen"},
                 "anomaly_listing": req.anomaly_block()}
        text = req.instructions_for(child)
        stock = req.REFINEMENT_INSTRUCTIONS + req.STRENGTHEN_INSTRUCTIONS
        self.assertEqual(text, stock.replace("Propose at most 2 ", "Propose at most 4 ") + req.ANOMALY_INSTRUCTIONS)
        self.assertEqual(req.candidate_cap(child), 4)
        self.assertNotIn("at most 2", text)

    def test_wording_is_generic(self):
        low = req.ANOMALY_INSTRUCTIONS.lower()
        for word in FORBIDDEN:
            self.assertNotIn(word, low)
        self.assertIn("not only the one that explains", req.ANOMALY_INSTRUCTIONS)
        self.assertIn("one candidate per distinct anomaly, up to 4 candidates", req.ANOMALY_INSTRUCTIONS)
        with self.assertRaises(req.Refused):
            req.anomaly("yes")


class R1Lines(unittest.TestCase):
    def test_default_lines_unchanged_and_opt_in_inserts_before_save(self):
        names = ["clock"] + cti.operands("rd")
        stock = cti.sst_lines("p", names)
        self.assertEqual(stock, cti.sst_lines("p", names, state_flops=False))
        self.assertEqual(cti.sst_lines("p", names, depth=3), cti.sst_lines("p", names, depth=3, state_flops=False))
        r1 = cti.sst_lines("p", names, state_flops=True)
        at = stock.index("        visualize -save -vcd cti-signals.vcd -force")
        self.assertEqual(r1, stock[:at] + cti.state_flop_lines() + stock[at:])
        self.assertIn("get_design_info -instance wrapper.uut -list flop -silent", "\n".join(r1))
        self.assertEqual(sum("sst_signals trace_id" in line for line in r1), 1)


@unittest.skipUnless(len(AVAILABLE) >= 3, f"fewer than three stored rounds under {STORE}")
class RetainedRounds(unittest.TestCase):
    def test_default_rebuild_equals_stored_request_and_prompt_bytes(self):
        for r in AVAILABLE:
            with self.subTest(round=r):
                bundle, request, prompt = round_paths(*r)
                rebuilt = req.rebuild(json.loads(bundle.read_bytes()))
                self.assertEqual(rebuilt.payload, request.read_bytes())
                self.assertEqual(rebuilt.max_candidates, 2)
                self.assertEqual(claude_provider.render_prompt(rebuilt), prompt.read_bytes())

    def test_variant_request_reads_back_and_admits_up_to_four(self):
        import tempfile
        bundle, _, _ = round_paths(*AVAILABLE[0])
        b = json.loads(bundle.read_bytes())
        b["anomaly_listing"] = "every_anomaly"
        rebuilt = req.rebuild(b)
        self.assertEqual(rebuilt.max_candidates, 4)
        record = json.loads(rebuilt.payload)
        self.assertEqual(record["context"]["rules"]["max_candidates"], 4)
        stock = json.loads(req.rebuild(json.loads(bundle.read_bytes())).payload)
        self.assertEqual(record["context"]["trace"], stock["context"]["trace"])
        self.assertEqual(record["context"]["vocabulary"], stock["context"]["vocabulary"])
        allowed = record["context"]["vocabulary"]["allowed"][0]["path"]
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "request.json").write_bytes(rebuilt.payload)
            cands = [{"id": f"h_x{i}", "expression": f"{allowed} == {allowed}", "rationale": "r",
                      "signals": [allowed]} for i in range(5)]
            for n, ok in ((4, True), (5, False)):
                (Path(d) / f"r{n}.json").write_bytes(json_bytes({"candidates": cands[:n]}))
                out = req.admit(Path(d) / "request.json", Path(d) / f"r{n}.json")
                self.assertEqual(out.get("outcome") == "admitted", ok, out.get("error"))
        bad = copy.deepcopy(b)
        bad["anomaly_listing"] = "all"
        with self.assertRaises(req.Refused):
            req.rebuild(bad)


if __name__ == "__main__":
    unittest.main()
