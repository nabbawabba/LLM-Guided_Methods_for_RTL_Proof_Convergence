"""Offline tests: opt-in job engine width and the opt-in cut final (rfram-cutfinal, 2026-12-01).

No Jasper, no model. Events and run directories are hand-written FIXTURES in runner shape
(test_serv_hierarchy.Workspace); they are not tool evidence.
"""

import json
from pathlib import Path
import tempfile
import unittest

from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
import test_rf_ram_boundary as rb
import test_serv_hierarchy as sh

R = h.RF_RAM
JOB = Path("/nonexistent/job")
IMPORTED = [{"assume": "civ_hc_c1_0123456789ab",
             "consumer_expression": "((wrapper.uut.rf_ram.i_raddr >> 4) == 10'h000) |=> "
                                    "(wrapper.uut.rf_ram.o_rdata == 2'b00)"}]
LOCAL = [{"assume": "civ_lh_h_x", "expression": "wrapper.uut.cpu.i_rst || !wrapper.uut.cpu.new_irq"}]
IMPORTED_H = [{"assume": "civ_ih_1", "expression": "!(wrapper.uut.cpu.state.o_ibus_cyc && wrapper.uut.cpu.cnt_en)",
             "proof": {"run_id": "run-fixture-h1", "candidate_id": "h_fixture"}},
            {"assume": "civ_ih_2", "expression": "wrapper.uut.rf_ram_if.rgnt || !wrapper.uut.rf_ram.i_ren",
             "proof": {"run_id": "run-fixture-h2", "candidate_id": "h_fixture2"}}]


class EngineWidth(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.ws = sh.Workspace(scratch.name)

    def test_default_budget_is_the_table_object(self):
        for phase in native.BUDGETS:
            self.assertIs(native.phase_budget(self.ws.job, phase), native.BUDGETS[phase])
        custom = native.consumer_budget(120)
        self.assertIs(native.phase_budget(self.ws.job, "consumer", custom), custom)

    def test_opt_in_width_replaces_only_engine_jobs(self):
        sh.edit_json(self.ws.job / "job.json", lambda d: d.update(engine_jobs=8))
        for phase, base in native.BUDGETS.items():
            got = native.phase_budget(self.ws.job, phase)
            self.assertEqual(got, dict(base, engine_jobs=8))
            self.assertEqual(base["engine_jobs"], 2)                  # the shared table is never mutated
        for bad in (3, "8", True, 16):
            with self.assertRaises(native.Refused):
                native.job_engine_jobs_of({"engine_jobs": bad})
        self.assertIsNone(native.job_engine_jobs_of({}))

    def test_retained_run_binds_the_job_width(self):
        script = b"# fixture\n"
        phase_dir, call = self.ws.run("provider", script, [])
        native.retained_run(self.ws.job, phase_dir, "provider", self.ws.workspace, call, script)
        sh.edit_json(self.ws.job / "job.json", lambda d: d.update(engine_jobs=8))
        with self.assertRaisesRegex(native.Refused, "not bound"):
            native.retained_run(self.ws.job, phase_dir, "provider", self.ws.workspace, call, script)
        sh.edit_json(Path(call["run_dir"]) / "manifest.json", lambda d: d.update(engine_jobs=8))
        native.retained_run(self.ws.job, phase_dir, "provider", self.ws.workspace, call, script)


IMPORTED_C = [{"assume": "civ_hc_c1_0123456789ab",
               "consumer_expression": "((wrapper.uut.rf_ram.i_raddr >> 4) == 10'h000) |=> (wrapper.uut.rf_ram.o_rdata == 2'b00)"}]


class Script(unittest.TestCase):
    def test_only_the_limit_and_the_stamped_prove_change(self):
        for boundary in (R, h.ALU, h.DECODE):
            for contracts, local in (((), ()), (IMPORTED if boundary is R else (), LOCAL)):
                base = native.consumer_script(JOB, boundary, contracts, None, local).decode().splitlines()
                cut = native.cut_final_script(JOB, boundary, contracts, local, 1234).decode().splitlines()
                removed = [l for l in base if l not in cut]
                self.assertEqual(removed, ["set_prove_time_limit 60s", native.CUT_FINAL_PROVE])
                added = [l for l in cut if l not in base]
                self.assertIn("set_prove_time_limit 1234s", added)
                self.assertIn("set civ_reason [prove -property $original_targets -on_determined civ_cf_determined]",
                              added)
                at = cut.index(native.CUT_FINAL_PROCS[0])
                self.assertEqual(cut[at:at + len(native.CUT_FINAL_PROCS)], native.CUT_FINAL_PROCS)
                self.assertEqual(cut[at + len(native.CUT_FINAL_PROCS):at + len(native.CUT_FINAL_PROCS) + 3],
                                 ["civ_cf_mark prove_start",
                                  "set civ_reason [prove -property $original_targets -on_determined civ_cf_determined]",
                                  "civ_cf_mark prove_end result $civ_reason"])
                expected = []                                    # the consumer, with exactly two lines replaced
                for line in base:
                    if line == "set_prove_time_limit 60s":
                        expected.append("set_prove_time_limit 1234s")
                    elif line == native.CUT_FINAL_PROVE:
                        expected += native.CUT_FINAL_PROCS + [
                            "civ_cf_mark prove_start",
                            "set civ_reason [prove -property $original_targets -on_determined civ_cf_determined]",
                            "civ_cf_mark prove_end result $civ_reason"]
                    else:
                        expected.append(line)
                self.assertEqual(cut, expected)
                self.assertEqual(sum("stopat " in l for l in cut), sum("stopat " in l for l in base))

    def test_imported_helpers_follow_the_contracts_and_nothing_else_changes(self):
        plain = native.cut_final_script(JOB, R, IMPORTED_C, [], 900).decode().splitlines()
        withh = native.cut_final_script(JOB, R, IMPORTED_C, [], 900, IMPORTED_H).decode().splitlines()
        roster = "civ::emit [dict create event h_assumes assumes [get_property_list -include {type assume}]]"
        at = plain.index(roster)
        block = []
        for x in IMPORTED_H:
            block += [f"assume -name {x['assume']} {{{x['expression']}}}",
                      f"civ::emit [dict create event h_imported_helper name {x['assume']}]"]
        self.assertEqual(withh, plain[:at] + block + plain[at:])
        self.assertLess(withh.index(f"assume -name {IMPORTED_C[0]['assume']} {{{IMPORTED_C[0]['consumer_expression']}}}"),
                        withh.index(block[0]))
        self.assertEqual(native.cut_final_script(JOB, R, IMPORTED_C, [], 900, ()),
                         native.cut_final_script(JOB, R, IMPORTED_C, [], 900))

    def test_imported_helpers_are_checked(self):
        ok = native.check_imported(IMPORTED_H, R)
        self.assertEqual(ok, IMPORTED_H)
        bad = [dict(IMPORTED_H[0], assume="civ_gh_cert_1"), dict(IMPORTED_H[0], proof={}),
               dict(IMPORTED_H[0], expression="wrapper.uut.rf_ram.regzero == 1'b0"),
               dict(IMPORTED_H[0], expression="wrapper.uut.rf_ram.memory[0] == 2'b00"),
               {"assume": "civ_ih_3", "expression": "1'b1"}]
        for row in bad:
            with self.assertRaises(native.Refused, msg=row):
                native.check_imported([row], R)
        with self.assertRaises(native.Refused):
            native.check_imported([IMPORTED_H[0], IMPORTED_H[0]], R)

    def test_budget_bounds(self):
        self.assertEqual(native.cut_final_budget(600, 8),
                         {"engine_jobs": 8, "limits": {"consumer": 600}, "watchdog_seconds": 720})
        for seconds, jobs in ((0, 8), (60.0, 8), (600, 3), (600, True), (90000, 8)):
            with self.assertRaises(native.Refused):
                native.cut_final_budget(seconds, jobs)


def ram_consumer_events(limit, rd="proven", pc="undetermined", callback_rd=True, epoch0=1_000_000):
    events = [sh.SERV_CONTEXT, *sh.cut_events(R),
              {"event": "h_query", "id": "module", "status": "ok", "raw": "serv_rf_ram:(width=2)"},
              {"event": "h_query", "id": "clk_equiv", "status": "ok", "raw": "clock wrapper.clock"},
              *({"event": "h_connected_parameter", "name": n, "value": v} for n, v in
                (("csr_regs", "4"), ("depth", "576"), ("width", "2"))),
              *rb.ram_init_events(),
              {"event": "h_assumes", "assumes": " ".join(h.ASSUMPTIONS)}, sh.policy("consumer", limit),
              {"event": "cf_mark", "mark": "prove_start", "epoch_ms": epoch0}]
    if callback_rd:
        events.append({"event": "cf_determined", "property": h.TARGETS["rd"], "status": rd,
                       "epoch_ms": epoch0 + 804_500, "engine": "M", "time": "100.8"})
    events += [{"event": "cf_mark", "mark": "prove_end", "epoch_ms": epoch0 + limit * 1000, "result": "time_limit"},
               sh.result_event(h.TARGETS["rd"], "abstract_consumer", rd, time="100.8", engine="M"),
               sh.result_event(h.TARGETS["pc"], "abstract_consumer", pc, raw_reason="time_limit")]
    return events


class Evidence(unittest.TestCase):
    LIMIT = 900

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.ws = sh.Workspace(scratch.name)
        sh.edit_json(self.ws.job / "job.json", lambda d: d.update(boundary="rf_ram"))
        self.out = Path(scratch.name) / "finals" / "cell-cut-900s"
        self.out.mkdir(parents=True)

    def run_fixture(self, events, jobs=8, limit=None, script=None):
        limit = limit or self.LIMIT
        script = script or native.cut_final_script(self.ws.job, R, [], [], limit)
        (self.out / "script.tcl").write_bytes(script)
        run_id = "run-cut-final-1"
        run_dir = self.ws.workspace / "artifacts" / "runs" / run_id
        run_dir.mkdir(parents=True)
        label = native.phase_label(self.ws.job, native.CUT_FINAL_KIND)
        (run_dir / "manifest.json").write_text(json.dumps({
            "run_id": run_id, "label": label, "script": str(self.out / "script.tcl"),
            "script_sha256": native.digest(script), "engine_jobs": jobs,
            "watchdog_seconds": limit + native.CUT_FINAL_WATCHDOG_MARGIN}))
        (run_dir / "result.json").write_text(json.dumps({
            "run_id": run_id, "run_dir": str(run_dir), "outcome": "completed", "returncode": 0, "error": None,
            "events": events, "sources_changed": False, "artifact_errors": [], "retained_slot": None,
            "elapsed_seconds": 1.0}))
        sh.Workspace.write_events(run_dir, events)
        (run_dir / "helper-native.json").write_text(json.dumps({"version": "2024.12"}))
        return run_dir, script, label

    def evidence(self, run_dir, script, label, limit=None, jobs=8):
        return native.cut_final_evidence(self.ws.job, self.ws.workspace, run_dir, script, label, [], [],
                                         limit or self.LIMIT, jobs)

    def test_proof_is_credited_with_its_determination_stamp(self):
        run_dir, script, label = self.run_fixture(ram_consumer_events(self.LIMIT))
        ev = self.evidence(run_dir, script, label)
        self.assertEqual(ev["problems"], [])
        self.assertTrue(ev["cut_valid"] and ev["usable"] and ev["run_clean"])
        self.assertEqual({k: v["verdict"] for k, v in ev["targets"].items()}, {"rd": "proved", "pc": "pending"})
        rd = ev["stamps"]["targets"]["rd"]
        self.assertEqual((rd["determined_time_source"], rd["determined_seconds_from_prove_start"]),
                         ("on_determined", 804.5))
        self.assertEqual(rd["engine_local_seconds"], "100.8")          # engine-local, kept apart
        self.assertIsNone(ev["stamps"]["targets"]["pc"]["determined_epoch_ms"])
        self.assertEqual(ev["budget"]["engine_jobs"], 8)

    def test_the_callback_name_is_matched_unescaped(self):
        events = ram_consumer_events(self.LIMIT)
        for e in events:
            if e.get("event") == "cf_determined":       # the native form of the callback's property name
                e["property"] = e["property"].replace("<embedded>", "&lt;embedded&gt;")
                e["arguments"] = f"determined {e['property']} 2"
        run_dir, script, label = self.run_fixture(events)
        rd = self.evidence(run_dir, script, label)["stamps"]["targets"]["rd"]
        self.assertEqual((rd["determined_time_source"], rd["determined_seconds_from_prove_start"]),
                         ("on_determined", 804.5))

    def test_without_callback_the_prove_end_is_an_upper_bound(self):
        run_dir, script, label = self.run_fixture(ram_consumer_events(self.LIMIT, callback_rd=False))
        rd = self.evidence(run_dir, script, label)["stamps"]["targets"]["rd"]
        self.assertEqual((rd["determined_time_source"], rd["determined_seconds_from_prove_start"]),
                         ("prove_end_upper_bound", float(self.LIMIT)))

    def test_binding_failures_refuse_and_policy_mismatch_is_not_credited(self):
        run_dir, script, label = self.run_fixture(ram_consumer_events(self.LIMIT), jobs=2)
        with self.assertRaisesRegex(native.Refused, "not bound"):
            self.evidence(run_dir, script, label)
        with self.assertRaisesRegex(native.Refused, "not bound"):
            self.evidence(run_dir, script, label, jobs=2, limit=self.LIMIT + 1)

    def test_wrong_native_limit_or_extra_assumption_is_never_proved(self):
        run_dir, script, label = self.run_fixture(ram_consumer_events(60))
        ev = self.evidence(run_dir, script, label)
        self.assertFalse(ev["usable"])
        self.assertEqual(ev["targets"]["rd"]["verdict"], "pending")
        events = ram_consumer_events(self.LIMIT)
        for e in events:
            if e.get("event") == "h_assumes":
                e["assumes"] += " <embedded>::civ_hc_extra"
        run_dir2 = run_dir.parent / "run-cut-final-2"
        run_dir2.mkdir()
        for name in ("manifest.json", "helper-native.json"):
            (run_dir2 / name).write_bytes((run_dir / name).read_bytes())
        sh.edit_json(run_dir2 / "manifest.json", lambda d: d.update(run_id="run-cut-final-2"))
        (run_dir2 / "result.json").write_text(json.dumps({
            "run_id": "run-cut-final-2", "run_dir": str(run_dir2), "outcome": "completed", "returncode": 0,
            "error": None, "events": events, "sources_changed": False, "artifact_errors": [],
            "retained_slot": None, "elapsed_seconds": 1.0}))
        sh.Workspace.write_events(run_dir2, events)
        ev2 = self.evidence(run_dir2, script, label)
        self.assertFalse(ev2["usable"])
        self.assertEqual(ev2["targets"]["rd"]["verdict"], "pending")

    def test_imported_roster_must_match_exactly(self):
        events = ram_consumer_events(self.LIMIT)
        for e in events:
            if e.get("event") == "h_assumes":
                e["assumes"] += " " + " ".join(f"<embedded>::{x['assume']}" for x in IMPORTED_H)
        script = native.cut_final_script(self.ws.job, R, [], [], self.LIMIT, IMPORTED_H)
        run_dir, script, label = self.run_fixture(events, script=script)
        ev = native.cut_final_evidence(self.ws.job, self.ws.workspace, run_dir, script, label, [], [], self.LIMIT, 8,
                                       IMPORTED_H)
        self.assertEqual((ev["problems"], ev["targets"]["rd"]["verdict"]), ([], "proved"))
        self.assertEqual(ev["imported_helpers"], IMPORTED_H)
        bare = native.cut_final_evidence(self.ws.job, self.ws.workspace, run_dir, script, label, [], [], self.LIMIT, 8)
        self.assertEqual(bare["targets"]["rd"]["verdict"], "pending")          # an unlisted assume is never credited
        self.assertNotIn("imported_helpers", bare)

    def test_cut_final_never_writes_inside_the_job(self):
        with self.assertRaisesRegex(native.Refused, "inside its job"):
            native.cut_final(self.ws.job, self.ws.workspace, [], [], 60, 8, self.ws.job / "final")


if __name__ == "__main__":
    unittest.main()
