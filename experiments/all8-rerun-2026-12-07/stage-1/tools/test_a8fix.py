#!/usr/bin/env python3
"""Offline tests of the December 7 width fixes (no ssh, no Jasper, no model):
  1. a8_g.AUDIT_WIDTH_PREFIX binds connected_checks' jobs to the run's declared consumer width, consumer stages only;
  2. server/a8o.bind binds fixed_retry.Diagnostic.original_stage the same way and restores the module afterwards;
  3. the core check stays strict: a manifest at 2 fails against a declared 8 (and 8 against 8 has no binding problem);
  4. the report's validity rule reads audit-all8.json in place of attribution.json."""
import json
from pathlib import Path
import shutil
import sys
import types
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "server"))
sys.dont_write_bytecode = True
import a8_g  # noqa: E402
import a8o  # noqa: E402

TMP = HERE.parent / "test-tmp"


def fake_sg(width):
    calls = []
    m = types.ModuleType("civ.serv_global")
    m.connected_checks = lambda result, manifest, script_path, run_label, seconds=None, jobs=None: \
        calls.append((str(script_path), jobs)) or ([], "v")
    m.run_c_jobs = lambda out: width
    return m, calls


class Prefix(unittest.TestCase):
    def run_prefix(self, width):
        sg, calls = fake_sg(width)
        civ = types.ModuleType("civ")
        civ.serv_global = sg
        saved = {k: sys.modules.get(k) for k in ("civ", "civ.serv_global")}
        sys.modules["civ"], sys.modules["civ.serv_global"] = civ, sg
        try:
            exec(a8_g.AUDIT_WIDTH_PREFIX, {})
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
        return sg, calls

    def test_consumer_stage_bound(self):
        sg, calls = self.run_prefix(8)
        sg.connected_checks({}, {}, "/x/root/retry/script.tcl", "l")
        sg.connected_checks({}, {}, "/x/root/p0/script.tcl", "l")
        sg.connected_checks({}, {}, "/x/child/retry/script.tcl", "l")
        self.assertEqual([j for _, j in calls], [8, 8, 8])

    def test_other_stage_and_explicit_untouched(self):
        sg, calls = self.run_prefix(8)
        sg.connected_checks({}, {}, "/x/root/h-proof-a/script.tcl", "l")
        sg.connected_checks({}, {}, "/x/root/retry/script.tcl", "l", None, 4)
        self.assertEqual([j for _, j in calls], [None, 4])

    def test_legacy_root_unchanged(self):
        sg, calls = self.run_prefix(None)
        sg.connected_checks({}, {}, "/x/root/retry/script.tcl", "l")
        self.assertEqual(calls[0][1], None)


class OriginalStage(unittest.TestCase):
    def make_fr(self, width):
        sg, calls = fake_sg(width)
        fr = types.ModuleType("fixed_retry")
        fr.sg = sg

        class Diagnostic:
            root = Path("/x/root")

            def original_stage(self, stage, helpers):
                return fr.sg.connected_checks({}, {}, f"/x/root/{stage}/script.tcl", stage)
        fr.Diagnostic = Diagnostic
        return fr, sg, calls

    def test_bound_and_restored(self):
        fr, sg, calls = self.make_fr(8)
        base = sg.connected_checks
        a8o.bind(fr)
        a8o.bind(fr)                                     # idempotent
        fr.Diagnostic().original_stage("p0", ())
        fr.Diagnostic().original_stage("retry", ())
        self.assertEqual([j for _, j in calls], [8, 8])
        self.assertIs(sg.connected_checks, base)

    def test_legacy_stock(self):
        fr, sg, calls = self.make_fr(None)
        a8o.bind(fr)
        fr.Diagnostic().original_stage("p0", ())
        self.assertEqual(calls[0][1], None)


class CoreStrict(unittest.TestCase):
    """The real core run_problems (peer clone b5c2476): the bound width is enforced, not relaxed."""

    def setUp(self):
        sys.path.insert(0, str(a8_g.PEER / "src"))
        from civ import serv_cti
        self.cti = serv_cti
        TMP.mkdir(exist_ok=True)
        self.d = TMP / "core-strict"
        shutil.rmtree(self.d, ignore_errors=True)
        self.d.mkdir()
        (self.d / "script.tcl").write_text("x\n")
        (self.d / "events.jsonl").write_text("")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def problems(self, manifest_jobs, jobs):
        script = self.d / "script.tcl"
        manifest = {"run_id": "r", "label": "l", "script": str(script), "script_sha256": self.cti.sha(script),
                    "engine_jobs": manifest_jobs, "watchdog_seconds": self.cti.BUDGET["watchdog_seconds"]}
        return self.cti.run_problems({"run_dir": str(self.d), "run_id": "r", "events": []}, manifest, script, "l", jobs)

    def test_manifest_2_fails_against_8(self):
        self.assertIn("run manifest is not bound to this script, label and the fixed budget", self.problems(2, 8))

    def test_manifest_8_passes_binding_against_8(self):
        self.assertNotIn("run manifest is not bound to this script, label and the fixed budget", self.problems(8, 8))

    def test_manifest_8_fails_unbound(self):
        self.assertIn("run manifest is not bound to this script, label and the fixed budget", self.problems(8, None))


class Report(unittest.TestCase):
    def test_audit_all8_replaces_attribution(self):
        a8_g.bind_a8()
        infra = a8_g.sp.cw.infrastructure
        TMP.mkdir(exist_ok=True)
        d = TMP / "report-cell"
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir()
        try:
            (d / "cell.json").write_text(json.dumps({"audit_ok": True, "branches": {}}))
            self.assertEqual(infra(d), ["all-8 width audit missing or failed"])
            (d / "audit-all8.json").write_text(json.dumps({"ok": False}))
            self.assertEqual(infra(d), ["all-8 width audit missing or failed"])
            (d / "audit-all8.json").write_text(json.dumps({"ok": True}))
            self.assertEqual(infra(d), [])
            (d / "cell.json").write_text(json.dumps({"audit_ok": False, "branches": {}}))
            self.assertEqual(infra(d), ["primary audit not ok"])
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
