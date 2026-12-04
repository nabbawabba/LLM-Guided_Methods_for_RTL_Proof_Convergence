"""Offline tests: the optional job-level local (M1) helper objective (`start --local-helper-objective strengthen`).

The objective is the request layer's existing `helper_objective` (its STRENGTHEN_INSTRUCTIONS wording, unchanged).
It is written once to job.json and carried by every consumer-local H bundle of the job, so the request, its
admission rebuild, the H gate, the local proof and any lifting all re-derive the same bytes. Default jobs and
bundles are unchanged. Fixture records only: no Jasper and no model.
"""

import contextlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from civ import serv_bc_loop as bc
from civ import serv_helper_request as req
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
import test_driving_property as tdp
import test_serv_bc_loop as tl
import test_serv_helper_request as tsr

KEY = h.LOCAL_HELPER_OBJECTIVE


class Start(tdp.Start):
    """Reuses the fake preparation of test_driving_property.Start (its own tests are not re-run here)."""

    def start(self, objective, name, pin=None):
        def prepare(cill_exp, case_id, out):
            Path(out).mkdir(parents=True)
            (Path(out) / "case.json").write_text("{}")
        with mock.patch.object(native.runpy, "run_path", return_value={"prepare": prepare}), \
                mock.patch.object(native, "load_case", return_value=SimpleNamespace(case_id="serv_insn_add")), \
                mock.patch.object(native, "source_check", return_value={"ok": True}), \
                mock.patch.object(native.guards, "loader_defines", return_value=()):
            return native.start("cill", "serv_insn_add", self.root / name, "alu", pin, objective)

    test_default_job_record_is_unchanged_and_the_pin_is_persisted = None
    test_a_bad_pin_refuses_before_anything_is_created = None
    test_cli = None

    def test_objective_is_persisted_only_when_given(self):
        default = self.start(None, "a")
        self.assertNotIn(KEY, default)
        record = self.start("strengthen", "b", pin="pc")
        self.assertEqual((record[KEY], record[h.DRIVING_PROPERTY]), ("strengthen", "pc"))
        self.assertEqual(native.local_objective(native.job_record(self.root / "b")), "strengthen")
        self.assertIsNone(native.local_objective(native.job_record(self.root / "a")))

    def test_unknown_objective_refuses_before_anything_is_created(self):
        for bad in ("default", "Strengthen", "local"):
            with self.assertRaises(native.Refused):
                self.start(bad, f"bad-{bad}")
            self.assertFalse((self.root / f"bad-{bad}").exists())

    def test_cli_passes_the_objective(self):
        seen = {}

        def fake(cill, case, job, boundary, pin, objective):
            seen.update(pin=pin, objective=objective)
            return {}
        base = ["start", "--serv-cill-exp", "x", "--case", "serv_insn_add", "--job", str(self.root / "j"),
                "--workspace-root", str(self.root)]
        with mock.patch.object(native, "start", fake), contextlib.redirect_stdout(io.StringIO()):
            native.main(base + ["--local-helper-objective", "strengthen", "--driving-property", "pc"])
            self.assertEqual(seen, {"pin": "pc", "objective": "strengthen"})
            native.main(base)
            self.assertEqual(seen, {"pin": None, "objective": None})
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                native.main(base + ["--local-helper-objective", "default"])


class Bundle(unittest.TestCase):
    """native.helper_bundle with its native re-derivations faked; only the objective field is under test."""

    def bundle(self, objective):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        consumer = root / "consumer-000000000000"
        consumer.mkdir()
        (consumer / "record.json").write_text("{}")
        record = {"prepared_case_sha256": "p" * 64, **({KEY: objective} if objective else {})}
        sst = {"verdict": "cti", "consumer_phase": str(consumer), "target": "rd", "run_id": "S",
               "script_sha256": "s", "trace": {"trace_id": "1", "length": 2},
               "export": {"file": "x.vcd", "sha256": "e", "bytes": 1}, "names": ["clock"]}
        evidence = {"run_id": "C", "script_sha256": "c", "targets": {"rd": {"verdict": "pending", "native": {}},
                                                                     "pc": {"verdict": "pending", "native": {}}}}
        with mock.patch.object(native, "_cti", return_value=SimpleNamespace(SST_PREFIX_FRAMES=1)), \
                mock.patch.object(native, "boundary_of", return_value="B"), \
                mock.patch.object(native, "revalidate_sst", return_value=sst), \
                mock.patch.object(native, "m1_consumer", return_value=({}, evidence, [])), \
                mock.patch.object(native, "phase_label", return_value="L"), \
                mock.patch.object(native, "consumer_context", return_value=[]), \
                mock.patch.object(native, "job_record", return_value=record):
            return native.helper_bundle(root / "job", root, root / "sst")

    def test_default_bundle_is_unchanged(self):
        self.assertNotIn("helper_objective", self.bundle(None))

    def test_job_objective_reaches_the_bundle(self):
        with_objective, without = self.bundle("strengthen"), self.bundle(None)
        self.assertEqual(with_objective.pop("helper_objective"), "strengthen")
        self.assertEqual(with_objective["prior_attempts"], [])
        self.assertEqual(set(with_objective), set(without))


@unittest.skipUnless(tsr.EVIDENCE, f"retained local evidence absent under {tsr.FLOW}")
class Request(unittest.TestCase):
    """The real consumer-scope request of the request layer's own fixture, with and without the objective."""

    setUpClass = classmethod(tsr.Bundles.setUpClass.__func__)
    tearDownClass = classmethod(tsr.Bundles.tearDownClass.__func__)
    bundle, contracts = tsr.Bundles.bundle, tsr.Bundles.contracts

    def test_existing_wording_only_and_default_bytes_unchanged(self):
        default = self.bundle()
        strengthened = dict(default, helper_objective="strengthen")
        a, b = json.loads(req.rebuild(default).payload), json.loads(req.rebuild(strengthened).payload)
        self.assertEqual(a["instructions"], req.INSTRUCTIONS["consumer"])          # the default request
        self.assertEqual(b["instructions"], req.INSTRUCTIONS["consumer"] + req.STRENGTHEN_INSTRUCTIONS)
        self.assertEqual(b["context"]["helper_objective"], req.OBJECTIVE_CONTEXT["strengthen"])
        self.assertEqual(b["context"]["bindings"]["helper_objective"], "strengthen")
        self.assertEqual(b["max_candidates"], a["max_candidates"])
        for key in ("sources", "trace", "vocabulary", "certified_contracts", "target", "prior_attempts"):
            self.assertEqual(a["context"][key], b["context"][key])
        self.assertNotIn("helper_objective", a["context"])


class ObjectiveOps(tl.FakeOps):
    def __init__(self, root, consumers, replays, objective=None, **kw):
        super().__init__(root, consumers, replays, **kw)
        self.objective = objective

    def check_job(self, job):
        return dict(super().check_job(job), **({KEY: self.objective} if self.objective else {}))


class Loop(tl.LoopCase):
    def test_loop_records_and_rechecks_the_job_objective(self):
        ops = ObjectiveOps(self.root, [tl.both(tl.CEX)], [tl.SP, tl.SP], objective="strengthen")
        self.loop(ops)
        self.assertEqual(self.index()[KEY], "strengthen")
        ops.objective = None
        with self.assertRaises(bc.LoopRefused):
            bc.Loop(self.root / "loop", ops).step()

    def test_default_loop_state_is_unchanged(self):
        self.loop(ObjectiveOps(self.root, [tl.both(tl.CEX)], [tl.SP, tl.SP]))
        self.assertNotIn(KEY, self.index())


if __name__ == "__main__":
    unittest.main()
