"""Offline tests for civ.serv_b0 (no Jasper): preparation and the runner are replaced by fixtures that write the
runner's real run-directory layout; classification, audit and the CLI are the production code."""

import contextlib
import hashlib
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

from civ import runner, serv_b0

SUITE = json.loads((serv_b0.SUITE / "manifest.json").read_text())
RD, PC = SUITE["original_targets"]


def fake_prepare(cill_exp, case_id, prepared):
    prepared = Path(prepared)
    prepared.mkdir()
    files = {"load.tcl": b"# load\n", "serv.init": b"reset 1'b1\n", "b0.tcl": b"# b0\n"}
    for name, data in files.items():
        (prepared / name).write_bytes(data)
    (prepared / "case.json").write_text(json.dumps({
        "schema_version": 1, "case_id": case_id, "scope": "unbounded_safety", "original_targets": [RD, PC],
        "b0_script": "b0.tcl", "inputs": {n: hashlib.sha256(d).hexdigest() for n, d in files.items()},
        "environment": ["load.tcl", "serv.init"],
        "settings": {"execution_mode": "serial", "engine_mode": "auto", "engine_jobs": 2, "prove_limit_seconds": 60,
                     "watchdog_seconds": 120, "queue_timeout_seconds": 300}}))


class FakeRunner:
    """Writes manifest/result/events/console/width-readback as civ.runner does; Jasper's behaviour is a parameter."""

    def __init__(self, root, rd_at=200_000, rd_status="proven", readback_jobs=None, exhausted=False, callback=True,
                 loaded=None):
        self.root, self.rd_at, self.rd_status = Path(root), rd_at, rd_status
        self.readback_jobs, self.exhausted, self.callback, self.loaded = readback_jobs, exhausted, callback, loaded

    def __call__(self, script, label, timeout, jobs, workspace_root, queue_timeout, width_readback):
        text = Path(script).read_text()
        t0 = int(re.search(r"set civ_b0_launch_ms (\d+)", text)[1])
        wall = int(re.search(r"set civ_b0_wall_ms (\d+)", text)[1])
        deadline = t0 + wall
        sourced = re.search(r'^source "(.+)"$', text, re.M)[1]           # what `file normalize` reports
        mark = lambda name, at, **kw: dict({"event": "b0_mark", "mark": name, "epoch_ms": str(at)}, **kw)
        width = self.readback_jobs if self.readback_jobs is not None else jobs
        events = [mark("script_start", t0 + 2000),
                  mark("anchor", t0 + 2001, anchor_kind=serv_b0.ANCHOR_KIND, anchor_ms=str(t0), deadline_ms=str(deadline)),
                  mark("loaded", t0 + 6000, load_tcl=self.loaded or sourced)]
        if self.exhausted:
            events.append(mark("budget_exhausted", t0 + 6001, limit_s="0"))
        else:
            policy = t0 + 6001
            limit = (deadline - policy) // 1000
            events += [
                {"event": "proof_policy", "purpose": "b0", "epoch_ms": str(policy), "requested_limit_seconds": str(limit),
                 "prove_time_limit": f"{limit}s", "engine_mode": "auto", "per_property_time_limit": "1s ^ scan",
                 "per_property_time_limit_factor": "4", "proofgrid_max_jobs": str(width),
                 "proofgrid_max_local_jobs": str(width)},
                mark("prove_start", policy + 1)]
            if self.callback:
                events.append({"event": "b0_determined", "property": RD, "epoch_ms": str(t0 + self.rd_at),
                               "status": self.rd_status})
            events += [
                mark("prove_end", deadline + 50, result="time_limit"),
                {"event": "property", "property": RD, "query_kind": "initialized", "raw_reason": "time_limit",
                 "status": self.rd_status, "validity_status": self.rd_status, "helper": "0", "sst": "0",
                 "target_bound": "0", "time": "190.0", "engine": "N"},
                {"event": "property", "property": PC, "query_kind": "initialized", "raw_reason": "time_limit",
                 "status": "undetermined", "validity_status": "undetermined", "helper": "0", "sst": "0",
                 "target_bound": "0", "time": "880.0"},
                mark("recorded", deadline + 60)]
        events.append(mark("script_end", deadline + 70))
        run_id = f"fake-{label}"
        run_dir = self.root / "artifacts" / "runs" / run_id
        run_dir.mkdir(parents=True)
        (run_dir / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
        (run_dir / "console.log").write_text("per_property_time_limit = 1s ^ scan\n")
        (run_dir / runner.WIDTH_READBACK_FILE).write_text(
            "".join(f"at={at} requested={jobs} max_jobs={width} max_local_jobs={width}\n" for at in ("start", "end")))
        manifest = {"run_id": run_id, "script": str(Path(script).resolve()), "engine_jobs": jobs,
                    "script_sha256": hashlib.sha256(Path(script).read_bytes()).hexdigest(),
                    "watchdog_seconds": timeout, "queue_seconds": 0.5, "width_readback": runner.WIDTH_READBACK_FILE}
        (run_dir / "manifest.json").write_text(json.dumps(manifest))
        result = {"run_id": run_id, "run_dir": str(run_dir), "outcome": "completed", "returncode": 0, "error": None,
                  "elapsed_seconds": wall / 1000, "drain_seconds": 0.2, "events": events, "sources_changed": False,
                  "artifact_errors": [], "retained_slot": None}
        (run_dir / "result.json").write_text(json.dumps(result))
        return result


class ServB0Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "cadencerc").write_text("# setup\n")
        (self.root / "cill").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def main(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = serv_b0.main(list(argv))
        return code, out.getvalue()

    def audit(self, out):
        code, text = self.main("audit", "--out", str(out))
        return code, json.loads(text)                                   # always one JSON object, never a traceback

    def run_case(self, name, jobs="2", fake=None, extra=()):
        out = self.root / name
        with mock.patch.object(serv_b0, "prepare_case", fake_prepare), \
                mock.patch.object(serv_b0.runner, "run", fake or FakeRunner(self.root)):
            code, _ = self.main("run", "--case", "serv_insn_add", "--workspace", str(self.root), "--cill-exp",
                                str(self.root / "cill"), "--out", str(out), "--jobs", jobs, "--seconds", "900", *extra)
        record = json.loads((out / serv_b0.RECORD).read_text()) if (out / serv_b0.RECORD).exists() else None
        return code, out, record

    def test_width_choices_are_explicit(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            serv_b0.parser().parse_args(["run", "--case", "c", "--workspace", "w", "--cill-exp", "x", "--out", "o",
                                         "--jobs", "3", "--seconds", "900"])

    def test_dry_run_anchors_the_clock_before_preparation(self):
        seen = {}

        def prepare(*args):
            seen["ms"] = int(__import__("time").time() * 1000)
            fake_prepare(*args)
        out = self.root / "dry"
        with mock.patch.object(serv_b0, "prepare_case", prepare), mock.patch.object(serv_b0.runner, "run") as call:
            code, _ = self.main("run", "--case", "serv_insn_add", "--workspace", str(self.root), "--cill-exp",
                                str(self.root / "cill"), "--out", str(out), "--jobs", "8", "--seconds", "900", "--dry-run")
        self.assertEqual(code, 0)
        call.assert_not_called()
        launch = json.loads((out / serv_b0.LAUNCH).read_text())
        self.assertLessEqual(launch["render"]["launch_epoch_ms"], seen["ms"])
        self.assertEqual((launch["jobs"], launch["render"]["wall_ms"]), (8, 900_000))
        script = (out / serv_b0.SCRIPT).read_text()
        self.assertEqual(script.encode(), serv_b0.render_script(**launch["render"]))
        self.assertIn("-on_determined civ_b0_determined", script)
        self.assertIn(f'civ_b0_mark loaded load_tcl [file normalize "{launch["render"]["load_tcl"]}"]', script)
        self.assertNotIn("set_prove_per_property", script)
        self.assertEqual(script.count("prove -property $original_targets"), 1)

    def test_callback_credit_inside_deadline_and_censored_target(self):
        code, out, record = self.run_case("w8", jobs="8")
        c = record["classification"]
        self.assertTrue(c["evidence_usable"], c["problems"])
        self.assertEqual(code, 0)
        self.assertEqual(c["targets"][RD]["label"], serv_b0.PROVEN)
        self.assertEqual(c["targets"][RD]["determined_time_source"], "on_determined")
        self.assertEqual(c["targets"][RD]["determined_seconds_from_anchor"], 200.0)
        self.assertEqual(c["targets"][PC]["label"], serv_b0.AT_DEADLINE)
        self.assertEqual(c["case_label"], serv_b0.AT_DEADLINE)
        self.assertTrue(c["fairness"]["width_readback_matches"])
        self.assertGreater(c["timing"]["script_end_after_deadline_seconds"], 0)   # teardown after the deadline ...
        self.assertEqual(c["proven_within_deadline"], [RD])                        # ... does not remove the credit
        self.assertEqual(record["status"], serv_b0.ADMISSIBLE)
        launch = json.loads((out / serv_b0.LAUNCH).read_text())
        self.assertEqual(launch["render"]["load_tcl"], str((out / "prepared" / "load.tcl").resolve()))
        code, report = self.audit(out)
        self.assertEqual(code, 0, report)
        self.assertEqual((report["status"], report["evidence_usable"], report["problems"], report["audit_problems"]),
                         (serv_b0.ADMISSIBLE, True, [], []))
        self.assertEqual(report["targets"], {RD: serv_b0.PROVEN, PC: serv_b0.AT_DEADLINE})

    def test_late_verdict_is_not_credited(self):
        _, _, record = self.run_case("late", fake=FakeRunner(self.root, rd_at=901_000))
        c = record["classification"]
        self.assertEqual(c["targets"][RD]["label"], "proven_after_deadline")
        self.assertEqual((c["case_label"], c["proven_within_deadline"]), (serv_b0.AT_DEADLINE, []))

    def test_missing_callback_uses_prove_end_upper_bound(self):
        _, _, record = self.run_case("nocb", fake=FakeRunner(self.root, callback=False))
        rd = record["classification"]["targets"][RD]
        self.assertEqual(rd["determined_time_source"], "prove_end_upper_bound")
        self.assertEqual(rd["label"], "proven_after_deadline")      # prove ended after the deadline: no credit

    def test_width_readback_mismatch_is_not_usable(self):
        code, _, record = self.run_case("wmis", jobs="8", fake=FakeRunner(self.root, readback_jobs=2))
        c = record["classification"]
        self.assertEqual(code, 1)
        self.assertFalse(c["evidence_usable"])
        self.assertFalse(c["fairness"]["width_readback_matches"])
        self.assertEqual({t["label"] for t in c["targets"].values()}, {serv_b0.INCONCLUSIVE})

    def test_budget_exhausted_before_prove(self):
        _, _, record = self.run_case("exh", fake=FakeRunner(self.root, exhausted=True))
        self.assertEqual(record["classification"]["case_label"], serv_b0.BEFORE_PROVE)

    def test_unclean_run_is_infrastructure(self):
        fake = FakeRunner(self.root)

        def broken(*args, **kwargs):
            result = fake(*args, **kwargs)
            result.update(outcome="watchdog_timeout")
            (Path(result["run_dir"]) / "result.json").write_text(json.dumps(result))
            return result
        code, out, record = self.run_case("bad", fake=broken)
        self.assertEqual(record["classification"]["case_label"], serv_b0.INFRASTRUCTURE)
        self.assertEqual((code, record["status"]), (3, serv_b0.INFRASTRUCTURE_STATUS))
        code, report = self.audit(out)                                  # consistent record of a failed run
        self.assertEqual((code, report["status"], report["classification_matches"], report["audit_problems"]),
                         (3, serv_b0.INFRASTRUCTURE_STATUS, True, []))
        self.assertFalse(report["evidence_usable"])

    def test_run_must_load_this_directorys_prepared_case(self):
        code, _, record = self.run_case("elsewhere", fake=FakeRunner(self.root, loaded="/elsewhere/prepared/load.tcl"))
        c = record["classification"]
        self.assertEqual((code, record["status"]), (1, serv_b0.INADMISSIBLE))
        self.assertIn("the run did not record loading this directory's prepared load.tcl", c["problems"])

    def test_audit_detects_tampering(self):
        _, out, record = self.run_case("tamper")
        events = Path(record["run"]["run_dir"]) / "events.jsonl"
        events.write_text(events.read_text().replace('"proven"', '"cex"'))
        code, report = self.audit(out)
        self.assertEqual((code, report["status"]), (4, serv_b0.AUDIT_FAILED))
        self.assertIn("retained run artifacts changed", report["audit_problems"])

    def test_audit_rechecks_the_prepared_case(self):
        _, out, _ = self.run_case("prep")
        (out / "prepared" / "load.tcl").write_bytes(b"# edited after the run\n")      # pinned input altered
        code, report = self.audit(out)
        self.assertEqual((code, report["status"]), (4, serv_b0.AUDIT_FAILED))
        self.assertTrue(any("prepared case does not verify" in p for p in report["audit_problems"]), report)
        case = out / "prepared" / "case.json"
        data = json.loads(case.read_text())
        data["original_targets"] = data["original_targets"][::-1]                  # re-pinned, different identity
        case.write_text(json.dumps(data))
        code, report = self.audit(out)
        self.assertIn("prepared case.json digest differs from launch.json", report["audit_problems"])
        case.unlink()                                                              # missing input: no traceback
        code, report = self.audit(out)
        self.assertEqual(code, 4)
        self.assertTrue(any("case.json unreadable" in p for p in report["audit_problems"]), report)

    def test_audit_of_missing_retained_run_or_record(self):
        _, out, record = self.run_case("gone")
        (Path(record["run"]["run_dir"]) / "result.json").unlink()
        code, report = self.audit(out)
        self.assertEqual((code, report["status"]), (4, serv_b0.AUDIT_FAILED))
        self.assertTrue(any(p.startswith("retained run unreadable") for p in report["audit_problems"]), report)
        (out / serv_b0.RECORD).unlink()
        code, report = self.audit(out)
        self.assertEqual(code, 4)
        self.assertTrue(report["audit_problems"][0].startswith("cannot read"))

    def test_refuses_existing_out_and_unknown_case(self):
        (self.root / "taken").mkdir()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.run_case("taken")[0], 2)
            with mock.patch.object(serv_b0, "prepare_case", fake_prepare):
                code, _ = self.main("run", "--case", "serv_insn_nope", "--workspace", str(self.root), "--cill-exp",
                                    str(self.root), "--out", str(self.root / "x"), "--jobs", "2", "--seconds", "900")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
