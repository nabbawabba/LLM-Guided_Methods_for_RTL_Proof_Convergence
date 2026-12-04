"""Offline tests for the global refinement child request (global-refinement-api81.md). No Jasper, no model.

Pure tests use test_serv_helper_request's synthetic VCD header. The evidence tests reuse its retained
probe-16 export and local prepared job (skipped, with the reason, where absent); the parent retry,
run ids, hashes and assumed-helper expressions are TEST-ONLY fixture strings, never certificates or
candidates. `Reference` compares root requests with an earlier accepted copy of this module, loaded as
a separate package (CIV_HELPER_REFERENCE_SRC, default the sibling round-budget75 tree; skipped if absent).
"""

import copy
import importlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import unittest

from civ import claude_provider
from civ import serv_helper_request as req
from civ.generation import digest, json_bytes
import test_serv_helper_request as th

# Its own variable: the full suite's CIV_REFERENCE_SRC names the e9 replay tree, which has no
# serv_helper_request.py and would make this class skip silently.
REFERENCE = Path(os.environ.get("CIV_HELPER_REFERENCE_SRC", th.REPO.parent / "round-budget75" / "src"))
PARENT = "/ws/artifacts/global/root-run"
BINDINGS = {"p0_run_id": "run-parent-retry-7", "p0_script_sha256": "2" * 64}


def refinement(*expressions):
    expressions = expressions or ("wrapper.uut.cpu.decode.opcode != 5'h0",)
    return {"batch": 2, "parent_global_run_dir": PARENT, "parent_retry_run_id": BINDINGS["p0_run_id"],
            "parent_retry_script_sha256": BINDINGS["p0_script_sha256"],
            "assumed_helpers": [{"candidate_id": f"h_{chr(97 + i)}", "expression": e,
                                 "helper_key": f"{i + 3}" * 64, "global_run_dir": PARENT}
                                for i, e in enumerate(expressions)]}


class Form(unittest.TestCase):
    def test_a_valid_child_form_passes_and_every_malformed_one_is_refused(self):
        self.assertEqual(req.check_refinement(refinement(), "global", BINDINGS), refinement())
        one = lambda edit: (lambda r: (edit(r), r)[1])(refinement("a == 1'b0", "b == 1'b0"))
        helper = lambda key, value: one(lambda r: r["assumed_helpers"][0].update({key: value}))
        cases = {
            "missing key": one(lambda r: r.pop("batch")), "extra key": one(lambda r: r.update(depth=1)),
            "grandchild": one(lambda r: r.update(batch=3)), "root batch": one(lambda r: r.update(batch=1)),
            "bool batch": one(lambda r: r.update(batch=True)), "text batch": one(lambda r: r.update(batch="2")),
            "relative dir": one(lambda r: r.update(parent_global_run_dir="ws/root")),
            "unnormalized dir": one(lambda r: r.update(parent_global_run_dir="/ws//root")),
            "dotdot dir": one(lambda r: r.update(parent_global_run_dir="/ws/../root")),
            "trailing slash": one(lambda r: r.update(parent_global_run_dir="/ws/root/")),
            "run id": one(lambda r: r.update(parent_retry_run_id="run 7")),
            "upper hash": one(lambda r: r.update(parent_retry_script_sha256="A" * 64)),
            "short hash": one(lambda r: r.update(parent_retry_script_sha256="2" * 63)),
            "no helpers": one(lambda r: r.update(assumed_helpers=[])),
            "too many helpers": one(lambda r: r["assumed_helpers"].extend(
                dict(r["assumed_helpers"][0], candidate_id=f"h_c{i}", helper_key=f"{i:064x}", expression=f"c{i}")
                for i in range(req.MAX_ASSUMED_GLOBAL - 1))),
            "helper extra key": helper("certificate", "proved"),
            "candidate id": helper("candidate_id", "q_h_a"),
            "empty expression": helper("expression", " "),
            "long expression": helper("expression", "a" * (req.MAX_EXPRESSION + 1)),
            "helper key": helper("helper_key", "z" * 64),
            "helper dir": helper("global_run_dir", "relative/dir"),
            "duplicate key": one(lambda r: r["assumed_helpers"][1].update(helper_key="3" * 64)),
            "duplicate identity": one(lambda r: r["assumed_helpers"][1].update(candidate_id="h_a")),
            "duplicate expression": one(lambda r: r["assumed_helpers"][1].update(expression="a == 1'b0")),
        }
        for name, bad in cases.items():
            with self.subTest(name=name), self.assertRaises(req.Refused):
                req.check_refinement(bad, "global", BINDINGS)
        for name, bindings in (("other retry", dict(BINDINGS, p0_run_id="run-root-p0")),
                               ("other script", dict(BINDINGS, p0_script_sha256="0" * 64)), ("none", {})):
            with self.subTest(name=name), self.assertRaisesRegex(req.Refused, "parent retry"):
                req.check_refinement(refinement(), "global", bindings)
        with self.assertRaisesRegex(req.Refused, "Only a global"):
            req.check_refinement(refinement(), "consumer", BINDINGS)
        with self.assertRaises(req.Refused):
            req.check_refinement(None, "global", BINDINGS)

    def test_assumed_helpers_use_only_this_childs_global_vocabulary(self):
        vocab = req.vocabulary(th.SYNTHETIC_VCD, th.D, "global")
        req.check_refinement_names(refinement("wrapper.uut.cpu.decode.opcode != 5'h0", "wrapper.uut.cpu.pc[3]"),
                                   vocab)
        for expression, message in (("wrapper.uut.cpu.decode.funct3 == 3'b0", "unknown signal"),
                                    ("checker_inst.spec_valid", "unknown signal"),
                                    ("wrapper.uut.cpu.twice", "unknown signal"),
                                    ("wrapper.uut.cpu.pc[4] == 1'b0", "outside a declared range"),
                                    ("wrapper.uut.cpu.pc[wrapper.uut.cpu.pc]", "not readable"),
                                    ("4'hA", "unknown signal")):
            with self.subTest(expression=expression), self.assertRaisesRegex(req.Refused, message):
                req.check_refinement_names(refinement(expression), vocab)

    def test_prior_feedback_uses_global_wording_and_the_root_table_is_unchanged(self):
        self.assertEqual(len(req.VERDICTS), 8)
        self.assertEqual(set(req.CHILD_VERDICTS) - set(req.VERDICTS), {"global_refuted", "global_pending"})
        self.assertFalse([v for v in req.CHILD_VERDICTS if v.startswith("local_")])
        for verdict, evidence in (("global_refuted", {"run_id": "r"}), ("global_pending", None)):
            with self.subTest(verdict=verdict), self.assertRaises(req.Refused):
                req.feedback("h_a", "x", verdict, stage="proof", reason="r", evidence=evidence)
        record = req.feedback("h_a", "x", "global_refuted", stage="proof", reason="r",
                              evidence={"run_id": "r", "trace": "cex.vcd"})
        self.assertEqual(record["meaning"], req.GLOBAL_VERDICTS["global_refuted"])
        self.assertIn("original design", record["meaning"])
        self.assertNotIn("local", record["meaning"])

    def test_child_instructions_state_the_exact_assumption_distinction(self):
        for scope in req.SCOPES:
            self.assertEqual(req.instructions_for({"slice": {"scope": scope}}), req.INSTRUCTIONS[scope])
        child = req.instructions_for({"slice": {"scope": "global"}, "refinement": {}})
        self.assertEqual(child, req.REFINEMENT_INSTRUCTIONS)
        self.assertTrue(child.startswith(req.INSTRUCTIONS["global"] + " "))
        added = child[len(req.INSTRUCTIONS["global"]):]
        self.assertIn("assumed in addition to the original assumptions", added)
        self.assertIn("proved alone with the original assumptions only, never with those earlier helpers", added)
        with self.assertRaisesRegex(req.Refused, "Only a global"):
            req.instructions_for({"slice": {"scope": "consumer"}, "refinement": {}})


class ChildFixture:
    """A child bundle built on test_serv_helper_request's real global bundle (mixin, no tests)."""

    contracts, bundle = th.Bundles.contracts, th.Bundles.bundle

    @classmethod
    def setUpClass(cls):
        th.Bundles.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def root(self):
        root = self.bundle("global")
        root["bindings"].update(BINDINGS)
        return root

    def expressions(self):
        rows = [r for r in req.context_for(self.root())["vocabulary"]["allowed"] if r["msb"] is not None][:2]
        return [f"{r['path']} != {r['width']}'d0" for r in rows]   # TEST-ONLY strings, not candidates

    def child(self, **changes):
        child = self.root()
        child["refinement"] = refinement(*self.expressions())
        child.update(changes)
        return child


@unittest.skipUnless(th.EVIDENCE, f"retained local evidence absent under {th.FLOW}")
class Child(ChildFixture, unittest.TestCase):
    def test_the_child_binds_the_metadata_and_changes_only_the_described_fields(self):
        root, child = req.context_for(self.root()), req.context_for(self.child())
        metadata = self.child()["refinement"]
        self.assertEqual(child["refinement"]["metadata"], metadata)
        self.assertEqual(child["bindings"]["refinement_sha256"], digest(json_bytes(metadata)))
        changed = {k for k in set(root) | set(child) if root.get(k) != child.get(k)}
        self.assertEqual(changed, {"bindings", "environment", "trace", "rules", "feedback_verdicts", "refinement",
                                   "context_sha256"})
        self.assertEqual({k: v for k, v in child["bindings"].items() if k != "refinement_sha256"}, root["bindings"])
        self.assertEqual({k: v for k, v in child["trace"].items() if k != "meaning"},
                         {k: v for k, v in root["trace"].items() if k != "meaning"})
        self.assertEqual({k: v for k, v in child["rules"].items() if k not in ("gate", "use")},
                         {k: v for k, v in root["rules"].items() if k not in ("gate", "use")})
        self.assertEqual({k: child["environment"][k] for k in root["environment"]}, root["environment"])
        self.assertEqual(child["environment"]["refinement_assumed_helper_keys"],
                         [r["helper_key"] for r in metadata["assumed_helpers"]])
        self.assertEqual(child["feedback_verdicts"], req.CHILD_VERDICTS)
        self.assertEqual(root["feedback_verdicts"], req.VERDICTS)
        self.assertNotIn("refinement", root)
        text = child["refinement"]
        self.assertIn("not an unassisted baseline", text["predecessor"])
        self.assertIn("in addition to the original assumptions", text["trace_and_gate_context"])
        self.assertIn("original assumptions only", text["new_helper_proof"])
        self.assertIn("authoritative", text["trust"])
        self.assertIn("certified helpers in context.refinement", child["trace"]["meaning"])

    def test_the_child_request_is_deterministic_read_back_and_bound_to_its_metadata(self):
        first, second = req.rebuild(self.child()), req.rebuild(self.child())
        self.assertEqual(first.payload, second.payload)
        path = Path(self.tmp.name) / "child-request.json"
        path.write_bytes(first.payload)
        request, context = req.read_request(path)
        self.assertEqual(json.loads(first.payload)["instructions"], req.REFINEMENT_INSTRUCTIONS)
        self.assertTrue(claude_provider.render_prompt(request).startswith(
            claude_provider.COMMON_PROMPT + claude_provider.HELPER_PROMPT + req.REFINEMENT_INSTRUCTIONS.encode()))
        other = self.child()
        other["refinement"]["assumed_helpers"][0]["helper_key"] = "e" * 64
        self.assertNotEqual(req.rebuild(other).payload, first.payload)        # every metadata byte is identity
        self.assertNotEqual(req.rebuild(self.root()).payload, first.payload)
        record = json.loads(first.payload)
        record["context"]["refinement"]["metadata"]["assumed_helpers"][0]["helper_key"] = "e" * 64
        record["context"]["context_sha256"] = digest(json_bytes(
            {k: v for k, v in record["context"].items() if k != "context_sha256"}))
        stale = Path(self.tmp.name) / "stale.json"
        stale.write_bytes(json_bytes(record))
        with self.assertRaisesRegex(req.Refused, "refinement_sha256"):
            req.read_request(stale)
        record = json.loads(first.payload)
        record["instructions"] = req.INSTRUCTIONS["global"]
        root_words = Path(self.tmp.name) / "root-words.json"
        root_words.write_bytes(json_bytes(record))
        with self.assertRaisesRegex(req.Refused, "instructions"):
            req.read_request(root_words)

    def test_child_bundle_refusals(self):
        bad = {
            "consumer scope": self.bundle("consumer"),
            "predecessor": self.child(),
            "unknown signal": self.child(),
            "local wording": self.child(prior_attempts=[req.feedback(
                "h_x", "x", "local_refuted", stage="proof", reason="r", evidence={"run_id": "r", "trace": "t"})]),
            "edited meaning": self.child(prior_attempts=[dict(req.feedback(
                "h_x", "x", "global_pending", stage="proof", reason="r", evidence={"run_id": "r"}), meaning="ok")]),
            "null refinement": self.child(refinement=None),
        }
        bad["consumer scope"]["refinement"] = refinement(*self.expressions())
        bad["predecessor"]["bindings"]["p0_run_id"] = "run-root-p0"
        bad["unknown signal"]["refinement"]["assumed_helpers"][0]["expression"] = "wrapper.uut.cpu.no_such == 1'b0"
        for name, bundle in bad.items():
            with self.subTest(name=name), self.assertRaises(req.Refused):
                req.context_for(bundle)
        prior = [req.feedback("h_x", "x", "global_refuted", stage="proof", reason="r",
                              evidence={"run_id": "r", "trace": "t"}),
                 req.feedback("h_y", "y", "not_blocked", stage="gate", reason="r", evidence={"run_id": "g"})]
        self.assertEqual(req.context_for(self.child(prior_attempts=copy.deepcopy(prior)))["prior_attempts"], prior)


def reference():
    """An earlier accepted copy of this module as package `civ_ref81` (a separate package name)."""
    init = REFERENCE / "civ" / "__init__.py"
    if "civ_ref81" not in sys.modules:
        spec = importlib.util.spec_from_file_location("civ_ref81", init,
                                                      submodule_search_locations=[str(REFERENCE / "civ")])
        module = importlib.util.module_from_spec(spec)
        sys.modules["civ_ref81"] = module
        spec.loader.exec_module(module)
    return importlib.import_module("civ_ref81.serv_helper_request")


@unittest.skipUnless(th.EVIDENCE and (REFERENCE / "civ" / "serv_helper_request.py").is_file(),
                     f"retained evidence or reference tree absent ({th.FLOW}, {REFERENCE})")
class Reference(ChildFixture, unittest.TestCase):
    """Root global and consumer requests are byte-identical to the earlier accepted layer."""

    def test_root_and_consumer_request_bytes_are_unchanged(self):
        ref = reference()
        for bundle in (self.root(), self.bundle("consumer")):
            with self.subTest(scope=bundle["scope"]):
                self.assertEqual(req.rebuild(copy.deepcopy(bundle)).payload, ref.rebuild(copy.deepcopy(bundle)).payload)
        self.assertEqual(req.INSTRUCTIONS, ref.INSTRUCTIONS)
        self.assertEqual(req.VERDICTS, ref.VERDICTS)


if __name__ == "__main__":
    unittest.main()
