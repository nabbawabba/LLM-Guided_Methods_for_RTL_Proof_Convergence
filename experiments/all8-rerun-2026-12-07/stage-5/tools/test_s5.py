"""Offline tests for s5_replay.py (no ssh, no Jasper, no model). Run: python3 -m unittest test_s5 (in tools/)."""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path

import s5_replay as s5

HDR_LINES = [
    'source "/x/load.tcl"\n',
    "set expected_targets {a b}\n", "set expected_assumptions {c}\n",
    "if {[lsort $original_targets] ne [lsort $expected_targets]} {\n", '    error "t"\n', "}\n",
    "if {[lsort $original_assumptions] ne [lsort $expected_assumptions]} {\n", '    error "a"\n', "}\n",
    "civ::emit [dict create event serv_context]\n",
    "if {[llength [stopat -list -silent]] || [llength [stopat -env -list -silent]]} {\n", '    error "cut"\n', "}\n",
    "civ::emit [dict create event h_rosters phase connected asserts x assumes y]\n",
    "assume -name civ_gh_cert_1 {a}\n", "prove\n",
]


def header():
    return HDR_LINES[1:14]


class Records(unittest.TestCase):
    def test_counts_and_exclusions(self):
        want = {"bge-31": 7, "bge-32": 1, "bge-33": 6, "bge-34": 1, "bge-35": 6, "bge-22": 1, "bge-23": 4,
                "bge-24": 3}
        for u, n in want.items():
            h = s5.unit_helpers(u)
            self.assertEqual(len(h["own"]), n, u)
            for x in h["own"]:
                self.assertEqual(x["kind"], "direct_global")
                self.assertEqual(s5.shs(x["expression"]), x["sha256"])
        for u in ("bge-32", "bge-34", "bge-22"):
            ex = s5.unit_helpers(u)["excluded"]
            self.assertEqual(len(ex), 1, u)
            self.assertTrue(ex[0]["kind"].startswith("conditional"))
        self.assertEqual(s5.unit_helpers("bge-35")["own"][5]["candidate_id"], "h_pc_word_aligned")

    def test_runs(self):
        runs = s5.all_runs(c_set={"skip": True})
        ids = [r["id"] for r in runs]
        self.assertEqual(len(ids), 28)
        self.assertEqual(sum(1 for i in ids if i.startswith("E-")), 7)
        self.assertEqual(sum(1 for i in ids if i.startswith("A-")), 8)
        self.assertEqual(sum(1 for i in ids if i.startswith("B-")), 7)
        self.assertEqual(sum(1 for i in ids if i.startswith("D-")), 6)
        by = {r["id"]: r for r in runs}
        for u in ("31", "32", "33", "34"):
            own, al = by["A-%s-own" % u]["helpers"], by["A-%s-align" % u]["helpers"]
            self.assertEqual(al[:-1], own)
            self.assertEqual((al[-1]["unit"], al[-1]["candidate_id"]), s5.ALIGN)
        allsix = [h["candidate_id"] for h in by["B-35-all"]["helpers"]]
        for k in range(1, 7):
            got = [h["candidate_id"] for h in by["B-35-wo%d" % k]["helpers"]]
            self.assertEqual(got, allsix[:k - 1] + allsix[k:])
        self.assertTrue(all(r["final_limit"] == 300 for r in runs))

    def test_c_run_and_rehearsal(self):
        runs = s5.all_runs(c_set={"skip": False, "helpers": ["h_ibus_cyc_implies_idle", "h_pc_word_aligned"]})
        c = [r for r in runs if r["id"] == "C-35-nec"][0]
        self.assertEqual([h["candidate_id"] for h in c["helpers"]], ["h_ibus_cyc_implies_idle", "h_pc_word_aligned"])
        reh = s5.all_runs(rehearsal=True)
        self.assertEqual([r["id"] for r in reh], ["X-35-all-60s", "X-32-own-60s"])
        self.assertTrue(all(r["final_limit"] == 60 for r in reh))


class SetE(unittest.TestCase):
    def test_e_runs(self):
        runs = s5.all_runs(c_set={"skip": False, "helpers": ["h_decode_and_pc_tracking", "h_pc_word_aligned"]})
        ids = [r["id"] for r in runs]
        e = [r for r in runs if r["group"] == "E"]
        self.assertEqual([r["id"] for r in e], ["E-31", "E-32", "E-33", "E-34", "E-22", "E-23", "E-24"])
        self.assertLess(ids.index("C-35-nec"), ids.index("E-31"))  # E rows come after every existing row
        b35 = {h["candidate_id"]: h for h in s5.unit_helpers("bge-35")["own"]}
        for r in e:
            own = s5.unit_helpers(r["unit"])["own"]
            self.assertEqual(r["helpers"], own + [b35["h_decode_and_pc_tracking"], b35["h_pc_word_aligned"]])
            self.assertEqual(r["final_limit"], 300)
            self.assertEqual(r["duplicates"], [])

    def test_e_duplicate_kept_once(self):
        real = s5.unit_helpers
        def fake(u, root=None):
            h = real(u, root)
            if u == "bge-31":
                x = dict(real("bge-35")["own"][5], unit="bge-31", candidate_id="h_mine_aligned")
                h = dict(h, own=h["own"] + [x])
            return h
        s5.unit_helpers = fake
        try:
            with self.assertRaises(SystemExit):  # A-31-align would hold the alignment text twice: refused
                s5.all_runs(c_set={"skip": True})
            orig = s5.A_UNITS
            s5.A_UNITS = ["bge-32", "bge-33", "bge-34"]
            try:
                runs = s5.all_runs(c_set={"skip": True})
            finally:
                s5.A_UNITS = orig
        finally:
            s5.unit_helpers = real
        e31 = [r for r in runs if r["id"] == "E-31"][0]
        self.assertEqual(len(e31["helpers"]), 9)  # 8 own + decode_and_pc_tracking; alignment kept once
        self.assertIn("kept once", e31["set"])
        self.assertEqual(len(e31["duplicates"]), 1)

    def test_expand_and_to_stage(self):
        ids = [r["id"] for r in s5.all_runs(c_set={"skip": True})]
        self.assertEqual(s5.expand(["E"], ids), ["E-31", "E-32", "E-33", "E-34", "E-22", "E-23", "E-24"])
        self.assertEqual(s5.expand(["E-31", "E"], ids)[:2], ["E-31", "E-32"])
        with self.assertRaises(SystemExit):
            s5.expand(["F"], ids)
        runs = s5.all_runs(c_set={"skip": True})
        staged = [i for i in ids if not i.startswith("E-")]
        new, kept = s5.to_stage(runs, staged)
        self.assertEqual([r["id"] for r in new], s5.expand(["E"], ids))
        self.assertEqual(len(kept), 21)
        new, kept = s5.to_stage(runs, staged, ["E-22"])
        self.assertEqual([r["id"] for r in new], ["E-22"])

    def test_srv_stage_versions_tool_and_keeps_staged_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            orig = (s5.SA, s5.TEMPLATE_SRV, s5.TEMPLATE_SHA)
            try:
                s5.SA = tmp
                Path(tmp, "tpl.tcl").write_text("t")
                s5.TEMPLATE_SRV, s5.TEMPLATE_SHA = tmp + "/tpl.tcl", s5.shs("t")
                os.makedirs(tmp + "/tools")
                os.makedirs(tmp + "/calls")
                os.makedirs(tmp + "/runs/A-31-own")
                Path(tmp, "tools/s5_replay.py").write_text("old")
                Path(tmp, "runs/A-31-own/plan.json").write_text("old plan")
                Path(tmp, "calls/s5-A-31-own.call.started").write_text("x")
                b = {"base": tmp, "cross": {}, "prepared": {},
                     "files": [(tmp + "/tools/s5_replay.py", "new"), (tmp + "/runs/E-31/plan.json", "e plan"),
                               (tmp + "/runs/A-31-own/plan.json", "new plan")]}
                out = s5.srv_stage(b)
                self.assertEqual(Path(tmp, "tools/s5_replay.py").read_text(), "old")
                self.assertTrue(Path(out["tool_versioned"]).read_text() == "new")
                self.assertEqual(Path(tmp, "runs/E-31/plan.json").read_text(), "e plan")
                self.assertEqual(Path(tmp, "runs/A-31-own/plan.json").read_text(), "old plan")
                self.assertTrue(any("A-31-own" in p for p in out["problems"]))
            finally:
                s5.SA, s5.TEMPLATE_SRV, s5.TEMPLATE_SHA = orig

    def test_existing_table_rows_unchanged(self):
        res = Path(__file__).resolve().parent.parent / "checks" / "s5-results.json"
        if not res.exists():
            self.skipTest("no stored results")
        by = json.loads(res.read_text())["audits"]
        order = [r["id"] for r in s5.all_runs()]
        order += [i for i in by if i not in order]
        old = (res.parent / "s5-table.md").read_text().split("\n\nTimes")[0].splitlines()
        self.assertEqual(s5.table_rows(by, order), old)


class Script(unittest.TestCase):
    def test_template_checks(self):
        text = "".join(HDR_LINES)
        with self.assertRaises(SystemExit):
            s5.template_header(text)  # sha differs from the stored template
        orig = s5.TEMPLATE_SHA
        try:
            s5.TEMPLATE_SHA = s5.shs(text)
            self.assertEqual(s5.template_header(text), header())
            bad = text.replace("h_rosters", "x_rosters")
            s5.TEMPLATE_SHA = s5.shs(bad)
            with self.assertRaises(SystemExit):
                s5.template_header(bad)
        finally:
            s5.TEMPLATE_SHA = orig

    def test_script_shape(self):
        run = [r for r in s5.all_runs(c_set={"skip": True}) if r["id"] == "A-31-align"][0]
        t = s5.script_text(run, header())
        lines = t.splitlines()
        self.assertIn('source "%s"' % run["load_tcl"], lines)
        self.assertEqual(len(re.findall(r"^assert -name s5_h\d+ \{", t, re.M)), 8)
        self.assertEqual(len(re.findall(r"^if \{\$s5_st\d+ eq \{proven\}\} \{assume -name s5_a\d+ \{", t, re.M)), 8)
        self.assertEqual(re.findall(r"^set_prove_time_limit (\d+)s$", t, re.M), ["60"] * 8 + ["300"])
        self.assertNotIn("assume -name civ_", t)
        # every helper is proved before any helper is assumed (each alone, as the stored direct proofs)
        self.assertLess(max(i for i, l in enumerate(lines) if l.startswith("civ::prove s5_h")),
                        min(i for i, l in enumerate(lines) if "assume -name s5_a" in l))
        for i, h in enumerate(run["helpers"], 1):
            self.assertIn("assert -name s5_h%d {%s}" % (i, h["expression"]), lines)
        self.assertEqual(t.count("prove -property $original_targets -on_determined civ_cf_determined"), 1)

    def test_bad_expression_refused(self):
        with self.assertRaises(SystemExit):
            s5.check_expr("a } ; exec rm", "x")
        s5.check_expr("wrapper.uut.i_rst || ((wrapper.uut.cpu.gen_debug.debug.pc & 3) == 0)", "x")

    def test_call_script(self):
        self.assertIn("width_readback=True", s5.CALL_SH)
        self.assertIn("set -C", s5.CALL_SH)
        self.assertIn("\"$QT\"", s5.CALL_SH)
        self.assertNotIn("pgrep", s5.CALL_SH)


def fake_run(tmp, plan, n_helpers, statuses, rd="proven", pc="proven", jobs=8, roster_extra=None,
             drop_helper_event=False, readback_end=True):
    base = Path(tmp)
    rid, tag = plan["id"], plan["tag"]
    (base / "runs" / rid).mkdir(parents=True)
    (base / "calls").mkdir()
    rdir = base / "rundir"
    rdir.mkdir()
    (base / "runs" / rid / "plan.json").write_text(json.dumps(plan))
    (base / "calls" / (tag + ".call.started")).write_text("2026-12-09T00:00:00Z host=h pid=1 load=1 gate=0")
    (base / "calls" / (tag + ".call.json")).write_text(json.dumps({"runner_rc": 0, "worktree_head_end": s5.COMMIT,
                                                                   "worktree_clean_end": "yes"}))
    (base / "calls" / (tag + ".runner.out")).write_text(json.dumps({"outcome": "completed", "returncode": 0,
                                                                    "run_dir": str(rdir)}) + "\n")
    (rdir / "manifest.json").write_text(json.dumps({"script": plan["script"], "script_sha256": plan["script_sha256"],
                                                    "engine_jobs": jobs, "queue_seconds": 0.5,
                                                    "width_readback": "width-readback.txt"}))
    (rdir / "launch.tcl").write_text("set ::civ::engine_jobs %d\n" % jobs)
    rb = "at=start requested=%d max_jobs=%d max_local_jobs=%d\n" % (jobs, jobs, jobs)
    if readback_end:
        rb += "at=end requested=%d max_jobs=%d max_local_jobs=%d\n" % (jobs, jobs, jobs)
    (rdir / "width-readback.txt").write_text(rb)
    (rdir / "console.log").write_text("    proofgrid_max_jobs                 = %d\n" % jobs)
    (rdir / "sources.json").write_text(json.dumps({"/w/support/civ.tcl": plan["civ_tcl_sha256"]}))
    ev = [{"event": "cf_mark", "mark": "script_start", "epoch_ms": "1000000"}]
    t = 1010000
    ids = [h["candidate_id"] for h in plan["helpers"]]
    for i in range(1, n_helpers + 1):
        ev.append({"event": "cf_mark", "mark": "helper_start", "index": str(i), "id": ids[i - 1], "epoch_ms": str(t)})
        t += 3000
        if not (drop_helper_event and i == n_helpers):
            ev.append({"event": "cf_mark", "mark": "helper_end", "index": str(i), "id": ids[i - 1],
                       "status": statuses[i - 1], "epoch_ms": str(t)})
    assumes = ["<embedded>::testbench._assume_%d" % k for k in range(5)]
    assumes += ["<embedded>::s5_a%d" % i for i in range(1, n_helpers + 1) if statuses[i - 1] == "proven"]
    assumes += roster_extra or []
    asserts = ["<embedded>::testbench.checker_inst.o_rd_wdata_match",
               "<embedded>::testbench.checker_inst.o_pc_wdata_match"] + \
              ["<embedded>::s5_h%d" % i for i in range(1, n_helpers + 1)]
    ev.append({"event": "cti_rosters", "asserts": " ".join(asserts), "assumes": " ".join(assumes)})
    ev.append({"event": "proof_policy", "purpose": "s5_final", "prove_time_limit": "%ds" % plan["final_limit_s"]})
    ev.append({"event": "cf_mark", "mark": "prove_start", "epoch_ms": str(t)})
    for prop, st in (("o_rd_wdata_match", rd), ("o_pc_wdata_match", pc)):
        if st == "proven":
            ev.append({"event": "cf_determined", "property": "<embedded>::testbench.checker_inst." + prop,
                       "status": "proven", "epoch_ms": str(t + 20000)})
    for prop, st in (("o_rd_wdata_match", rd), ("o_pc_wdata_match", pc)):
        ev.append({"event": "property", "property": "<embedded>::testbench.checker_inst." + prop, "status": st,
                   "time": "19.5"})
    (rdir / "events.jsonl").write_text("\n".join(json.dumps(e) for e in ev) + "\n")
    return str(base)


class Audit(unittest.TestCase):
    def plan(self, rid="B-35-all"):
        run = [r for r in s5.all_runs(c_set={"skip": True}) if r["id"] == rid][0]
        _, p = s5.plan_doc(run, header(), "t", "c", "civsha", "/base")
        return p

    def test_valid_and_times(self):
        p = self.plan()
        with tempfile.TemporaryDirectory() as tmp:
            b = fake_run(tmp, p, 6, ["proven"] * 6)
            a = s5.audit(b, p["id"], p["tag"])
            self.assertTrue(a["valid"], a["notes"])
            self.assertEqual(a["result"]["RD"]["session_s"], 48.0)
            self.assertEqual(a["result"]["RD"]["final_s"], 20.0)
            self.assertEqual(a["queue_s"], 0.5)
            self.assertEqual(len(a["helpers_proved"]), 6)

    def test_pending_helper_and_unproved_final(self):
        p = self.plan()
        with tempfile.TemporaryDirectory() as tmp:
            b = fake_run(tmp, p, 6, ["proven"] * 5 + ["undetermined"], rd="undetermined", pc="undetermined")
            a = s5.audit(b, p["id"], p["tag"])
            self.assertTrue(a["valid"], a["notes"])
            self.assertEqual(a["helpers_not"], [("h_pc_word_aligned", "undetermined")])
            self.assertEqual(s5.fmt_s(a["result"]["PC"], 300), "not proved in 300 s")

    def test_invalid_cases(self):
        p = self.plan()
        for kw, frag in ((dict(jobs=2), "engine_jobs"), (dict(drop_helper_event=True), "helper events"),
                         (dict(roster_extra=["<embedded>::civ_gh_cert_1"]), "assume roster"),
                         (dict(readback_end=False), "readback at=end")):
            with tempfile.TemporaryDirectory() as tmp:
                b = fake_run(tmp, p, 6, ["proven"] * 6, **kw)
                a = s5.audit(b, p["id"], p["tag"])
                self.assertFalse(a["valid"], kw)
                self.assertTrue(any(frag in x for x in a["notes"]), (kw, a["notes"]))


class Derive(unittest.TestCase):
    def mk(self, nec):
        by = {"B-35-all": {"valid": True, "set": "all six", "result": {"RD": {"proved": True}, "PC": {"proved": True}}}}
        names = ["h1", "h2", "h3", "h4", "h5", "h6"]
        for k in range(1, 7):
            ok = names[k - 1] not in nec
            by["B-35-wo%d" % k] = {"valid": True, "set": "all but %s" % names[k - 1],
                                   "result": {"RD": {"proved": ok}, "PC": {"proved": ok}}}
        return by

    def test_derive(self):
        self.assertEqual(s5.derive_c(self.mk(["h3", "h6"]))["helpers"], ["h3", "h6"])
        self.assertTrue(s5.derive_c(self.mk([]))["skip"])
        self.assertTrue(s5.derive_c(self.mk(["h1", "h2", "h3", "h4", "h5", "h6"]))["skip"])
        by = self.mk(["h6"])
        by["B-35-wo2"]["valid"] = False
        self.assertFalse(s5.derive_c(by)["ready"])


class Launch(unittest.TestCase):
    def test_decision_and_host(self):
        want = [("A-31-own", "s5-A-31-own"), ("A-31-align", "s5-A-31-align")]
        self.assertEqual(s5.launch_decision(want, {}, 3, 8, 9), "A-31-own")
        self.assertIsNone(s5.launch_decision(want, {}, 9, 8, 9))
        running = {"s5-A-31-own": {"ended": False, "host": "eda-1.x"}}
        self.assertIsNone(s5.launch_decision(want, running, 3, 1, 9))
        both = {"s5-A-31-own": {"ended": True}, "s5-A-31-align": {"ended": True}}
        self.assertEqual(s5.launch_decision(want, both, 3, 8, 9), "done")
        polled = {"eda-1": {"host": "eda-1.x", "load1": 2.0}, "eda-2": {"host": "eda-2.x", "load1": 30.0},
                  "eda-3": {"host": "eda-3.x", "load1": 5.0}}
        self.assertEqual(s5.choose_host(polled, running, ["eda-1", "eda-2", "eda-3"], 1, 24), "eda-3")
        self.assertEqual(s5.choose_host(polled, {}, ["eda-1", "eda-2", "eda-3"], 1, 24), "eda-1")

    def test_state_alive_by_cmdline(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(tmp + "/calls")
            host = os.uname()[1]
            Path(tmp, "calls", "s5-X.call.started").write_text("t host=%s pid=%d load=1 gate=0" % (host, os.getpid()))
            orig = s5.FP
            try:
                s5.FP = tmp
                os.makedirs(tmp + "/.jasper-run-slots")
                if os.path.exists("/proc/loadavg"):
                    st = s5.srv_state(tmp)
                    self.assertFalse(st["tags"]["s5-X"]["alive"])  # our pid is alive but is not s5call.sh
            finally:
                s5.FP = orig
            self.assertEqual(s5.parse_started("t host=h pid=12 load=1 gate=3")["pid"], "12")


if __name__ == "__main__":
    unittest.main()
