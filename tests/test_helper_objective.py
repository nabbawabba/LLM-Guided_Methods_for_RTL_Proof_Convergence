"""Offline tests for the opt-in helper objective (`strengthen`) of civ.serv_helper_request and serv_global.

No Jasper, no model. Pure tests use plain dict contexts. The retained-request tests rebuild a stored
real global request (CIV_HELPER_OBJECTIVE_FIXTURE, default <final project>/artifacts/flow-blocking/m2-bge-98:
bundle.json, request.json, response.json) and are skipped where it is absent. The serv_global tests reuse
test_serv_global's runner-shaped doubles.
"""

import contextlib
import copy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from civ import claude_provider, generation
from civ import serv_global as sg
from civ import serv_helper_request as req
from civ.generation import digest, json_bytes
import test_serv_global as tg

REPO = Path(__file__).resolve().parents[1]
FIXTURE = Path(os.environ.get("CIV_HELPER_OBJECTIVE_FIXTURE",
                              REPO.parents[1] / "artifacts" / "flow-blocking" / "m2-bge-98"))


def _fixture_usable():
    try:
        bundle = json.loads((FIXTURE / "bundle.json").read_bytes())
        return (FIXTURE / "request.json").is_file() and (FIXTURE / "response.json").is_file() and \
            Path(bundle["cti"]["export_file"]).is_file() and Path(bundle["job_dir"]).is_dir()
    except (OSError, ValueError, KeyError, TypeError):
        return False


EVIDENCE = _fixture_usable()


class Instructions(unittest.TestCase):
    def test_default_instructions_are_unchanged_and_the_variant_only_appends(self):
        for scope in req.SCOPES:
            self.assertEqual(req.instructions_for({"slice": {"scope": scope}}), req.INSTRUCTIONS[scope])
            block = {"slice": {"scope": scope}, "helper_objective": req.OBJECTIVE_CONTEXT["strengthen"]}
            self.assertEqual(req.instructions_for(block), req.INSTRUCTIONS[scope] + req.STRENGTHEN_INSTRUCTIONS)
        child = {"slice": {"scope": "global"}, "refinement": {}, "helper_objective": {"name": "strengthen"}}
        self.assertEqual(req.instructions_for(child), req.REFINEMENT_INSTRUCTIONS + req.STRENGTHEN_INSTRUCTIONS)
        for bad in ({"name": "default"}, {"name": "bigger"}, "strengthen", None):
            with self.subTest(bad=bad), self.assertRaises(req.Refused):
                req.instructions_for({"slice": {"scope": "global"}, "helper_objective": bad})

    def test_the_addendum_keeps_blocking_and_asks_for_sufficiency_generically(self):
        text = req.STRENGTHEN_INSTRUCTIONS
        self.assertTrue(text.startswith(" "))
        for phrase in ("must still exclude the step witness in context.trace",
                       "the witness gate described above is unchanged",
                       "would make the pending original target in context.target inductive",
                       "may relate datapath, register and program-counter state across modules",
                       "may be larger than a single control fact",
                       "within the stated character limit",
                       "Do not restate an already certified helper",
                       "which part of the witness's prefix-frame state the candidate rules out",
                       "why it is plausibly inductive"):
            self.assertIn(phrase, text)
        for case_specific in ("wrapper", "uut", "serv", "rvfi", "cnt", "decode", "bufreg", "ctrl", "h_"):
            self.assertNotIn(case_specific, text.lower())
        self.assertEqual(req.OBJECTIVE_CONTEXT["strengthen"]["instructions_addendum"], text.strip())
        self.assertEqual(req.HELPER_OBJECTIVES, ("default", "strengthen"))
        self.assertEqual(sg.HELPER_OBJECTIVES, req.HELPER_OBJECTIVES)
        self.assertEqual((req.MAX_CANDIDATES, req.MAX_EXPRESSION), (2, 4000))


@unittest.skipUnless(EVIDENCE, f"retained global request absent under {FIXTURE}")
class RetainedRequest(unittest.TestCase):
    """A stored real global request, rebuilt through the production layer."""

    @classmethod
    def setUpClass(cls):
        cls.bundle = json.loads((FIXTURE / "bundle.json").read_bytes())
        cls.stored = (FIXTURE / "request.json").read_bytes()
        cls.tmp = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def variant(self, name="strengthen"):
        return dict(copy.deepcopy(self.bundle), helper_objective=name)

    def write(self, name, data):
        path = Path(self.tmp.name) / name
        path.write_bytes(data)
        return path

    def test_the_default_rebuild_is_byte_identical_to_the_stored_request(self):
        self.assertNotIn("helper_objective", self.bundle)
        self.assertEqual(req.rebuild(copy.deepcopy(self.bundle)).payload, self.stored)
        self.assertNotIn("helper_objective", json.loads(self.stored)["context"])

    def test_the_variant_adds_the_instruction_text_and_metadata_only(self):
        old, new = json.loads(self.stored), json.loads(req.rebuild(self.variant()).payload)
        self.assertEqual(req.rebuild(self.variant()).payload, req.rebuild(self.variant()).payload)
        self.assertEqual(new["instructions"], old["instructions"] + req.STRENGTHEN_INSTRUCTIONS)
        self.assertEqual({k: v for k, v in new.items() if k not in ("instructions", "context")},
                         {k: v for k, v in old.items() if k not in ("instructions", "context")})
        self.assertEqual(new["max_candidates"], req.MAX_CANDIDATES)
        a, b = old["context"], new["context"]
        self.assertEqual(set(b) - set(a), {"helper_objective"})
        self.assertEqual(b["helper_objective"], req.OBJECTIVE_CONTEXT["strengthen"])
        self.assertEqual(b["bindings"], dict(a["bindings"], helper_objective="strengthen"))
        self.assertEqual(b["rules"], dict(a["rules"], shape=req.OBJECTIVE_SHAPES["strengthen"]))
        same = set(a) - {"bindings", "rules", "context_sha256"}
        self.assertEqual({k: b[k] for k in same}, {k: a[k] for k in same})
        self.assertEqual((b["helper_grammar"], b["response_rules"]), (a["helper_grammar"], a["response_rules"]))
        self.assertEqual(b["rules"]["gate"], a["rules"]["gate"])

    def test_the_variant_is_read_admitted_and_rendered_like_the_default(self):
        default = self.write("default.json", self.stored)
        variant = self.write("variant.json", req.rebuild(self.variant()).payload)
        request, context = req.read_request(variant)
        self.assertEqual((request.max_candidates, context["helper_objective"]["name"]),
                         (req.MAX_CANDIDATES, "strengthen"))
        prompt = claude_provider.render_prompt(request)
        self.assertIn(req.STRENGTHEN_INSTRUCTIONS.encode(), prompt)
        self.assertNotIn(req.STRENGTHEN_INSTRUCTIONS.encode(), claude_provider.render_prompt(
            req.read_request(default)[0]))
        response = FIXTURE / "response.json"
        first, second = req.admit(default, response), req.admit(variant, response)
        self.assertEqual((first["candidates"], first["admitted_for_gate"], first["outcome"]),
                         (second["candidates"], second["admitted_for_gate"], second["outcome"]))

    def test_bad_objectives_and_tampered_metadata_are_refused(self):
        for name in ("default", "Strengthen", "", None, 1):
            with self.subTest(name=name), self.assertRaises(req.Refused):
                req.rebuild(self.variant(name))
        record = json.loads(req.rebuild(self.variant()).payload)
        edits = {
            "block": lambda r: r["context"]["helper_objective"].update(gate="optional"),
            "binding": lambda r: r["context"]["bindings"].pop("helper_objective"),
            "shape": lambda r: r["context"]["rules"].update(shape="small single-cycle relations; no temporal syntax"),
            "instructions": lambda r: r.update(instructions=json.loads(self.stored)["instructions"]),
            "dropped block": lambda r: r["context"].pop("helper_objective"),
        }
        for name, edit in edits.items():
            with self.subTest(edit=name):
                tampered = copy.deepcopy(record)
                edit(tampered)
                context = tampered["context"]
                context["context_sha256"] = digest(json_bytes({k: v for k, v in context.items()
                                                               if k != "context_sha256"}))
                with self.assertRaises(req.Refused):
                    req.read_request(self.write(f"tampered-{name}.json", json_bytes(tampered)))


class GlobalFlow(tg.Base):
    def test_the_default_run_records_and_bundles_no_objective(self):
        self.start()
        self.sst()
        self.assertNotIn("helper_objective", sg.flow_record(self.out))
        self.assertNotIn("helper_objective", sg.bundle(self.out, self.api))

    def test_a_strengthen_run_pins_the_objective_and_its_bundle_carries_it(self):
        sg.init(self.job, self.root, self.out, self.api, helper_objective="strengthen")
        self.assertEqual(sg.flow_record(self.out)["helper_objective"], "strengthen")
        self.runs.queue.append((tg.connected(tg.record(tg.RD, sg.P_KIND, "proven"),
                                             tg.record(tg.PC, sg.P_KIND, "time_limit")), {}))
        sg.p0(self.out, self.api)
        self.sst()
        bundle = sg.bundle(self.out, self.api)
        self.assertEqual(bundle["helper_objective"], "strengthen")
        self.assertEqual(set(bundle) - {"helper_objective"},
                         {"scope", "job_dir", "target", "cti", "bindings", "prior_attempts"})
        job = {"dir": self.job, "record": tg.native.job_record(self.job)}
        self.assertEqual(req.check_bundle(json.loads(json.dumps(bundle)), job), ("global", [], []))
        self.assertEqual(self.gate()["rows"]["h_a"]["gate_verdict"], "blocked")

    def test_an_unknown_objective_is_refused_before_any_write(self):
        with self.assertRaises(sg.GlobalRefused):
            sg.init(self.job, self.root, self.out, self.api, helper_objective="bigger")
        self.assertFalse(self.out.exists())

    def test_the_cli_flag(self):
        with contextlib.redirect_stdout(io.StringIO()):
            code = sg.main(["init", "--job", str(self.job), "--workspace-root", str(self.root),
                            "--out", str(self.out), "--helper-objective", "strengthen"], api=self.api)
        self.assertEqual((code, sg.flow_record(self.out)["helper_objective"]), (0, "strengthen"))
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            sg.main(["init", "--job", str(self.job), "--workspace-root", str(self.root),
                     "--out", str(self.tmp / "other"), "--helper-objective", "bigger"], api=self.api)


if __name__ == "__main__":
    unittest.main()
