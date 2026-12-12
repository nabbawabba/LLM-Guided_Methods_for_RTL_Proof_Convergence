#!/usr/bin/env python3
"""Offline tests for make_tables.py (synthetic inputs only)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_tables as mt  # noqa: E402

D = mt.DASH


def rq4_text(bh_add_pc="1,258", drop_row=None):
    rows = []
    for ins in mt.INSTRUCTIONS:
        for p in ("RD", "PC"):
            if drop_row == (ins, p):
                continue
            v = bh_add_pc if (ins, p) == ("add", "PC") else "100"
            rows.append("| %s | %s | %s | **520** | %s | 1,030 |" % (ins.upper(), p, v, D))
    return "\n".join([
        "### Draw 99", "",
        "| Case | Prop. | BH alone | BH-S T = 450 | BH-S T = 600 | BH-S+ (C, T = 600) |",
        "|---|---|---|---|---|---|"] + rows + [
        "| **Proved (of 18)** | | 18 | 18 | 0 | 18 |",
        "| **Total time of the nine instructions (s)** | | 2,058 | 4,680 | 16,200 | 9,270 |",
        "", "- note line"])


class TestFormatting(unittest.TestCase):
    def test_fmt(self):
        self.assertEqual(mt.fmt_sec(None), D)
        self.assertEqual(mt.fmt_sec(1553.3), "1,553")
        self.assertEqual(mt.fmt_sec(68.572), "69")
        self.assertEqual(mt.fmt_sec(466.016), "466")


class TestRecords(unittest.TestCase):
    def test_bh(self):
        p2 = {"bh_alone": {"add": {"rd": 466.0, "pc": None, "technically_valid": True}}}
        self.assertEqual(mt.bh_times(p2, "add", "x"), {"rd": 466.0, "pc": None})
        with self.assertRaises(mt.RecordError):
            mt.bh_times({"bh_alone": {"add": {"rd": 1.0, "technically_valid": True}}}, "add", "x")
        with self.assertRaises(mt.RecordError):
            mt.bh_times({"bh_alone": {}}, "add", "x")

    def test_bh_over_limit_is_not_proved(self):
        p2 = {"bh_alone": {"add": {"rd": 1800.5, "pc": 1800.0, "technically_valid": True}}}
        self.assertEqual(mt.bh_times(p2, "add", "x"), {"rd": None, "pc": 1800.0})

    def test_m3_nested(self):
        a = {"ok": True, "recomputed": {"credit": {
            "rd": {"credited": True, "offset_seconds": 465.0},
            "pc": {"credited": False, "offset_seconds": None}}}}
        self.assertEqual(mt.m3_times(a, "x"), {"rd": 465.0, "pc": None})

    def test_m3_flat_and_null(self):
        a = {"ok": True, "recomputed": {"credit": {"rd": 12.5, "pc": None}}}
        self.assertEqual(mt.m3_times(a, "x"), {"rd": 12.5, "pc": None})

    def test_m3_malformed(self):
        with self.assertRaises(mt.RecordError):
            mt.m3_times({"ok": True, "recomputed": {}}, "x")
        with self.assertRaises(mt.RecordError):
            mt.m3_times({"ok": True, "recomputed": {"credit": {"rd": None}}}, "x")
        with self.assertRaises(mt.RecordError):
            mt.m3_times({"ok": False, "recomputed": {"credit": {"rd": None, "pc": None}}}, "x")
        with self.assertRaises(mt.RecordError):
            mt.m3_times({"ok": True, "recomputed": {"credit": {"rd": {"t": 1}, "pc": None}}}, "x")


class TestRQ4Parser(unittest.TestCase):
    def test_parse(self):
        t = mt.parse_rq4_table(rq4_text())
        self.assertEqual(t["header"][0], "BH alone")
        self.assertEqual(t["rows"][("add", "pc")][0], (1258, False))
        self.assertEqual(t["rows"][("add", "pc")][1], (520, True))
        self.assertEqual(t["rows"][("add", "pc")][2], (None, False))
        self.assertEqual(t["summary"]["Proved (of 18)"], [18, 18, 0, 18])
        rec = mt.recompute_rq4(t)
        self.assertEqual(rec[1], (18, 9 * 520))
        self.assertEqual(rec[2], (0, 9 * 1800))
        self.assertEqual(rec[3], (18, 9 * 1030))

    def test_missing_row_refused(self):
        with self.assertRaises(mt.RecordError):
            mt.parse_rq4_table(rq4_text(drop_row=("bge", "PC")))

    def test_bad_cell_refused(self):
        with self.assertRaises(mt.RecordError):
            mt.parse_rq4_table(rq4_text(bh_add_pc="12x"))


RQ2_TEXT = "\n".join([
    "unit     req/prod    helpers/rnd   round ends               | BH RD        BH PC        whole | "
    "M3 RD        M3 PC        whole | end",
    "sw-31    1/1         1:1           1:252                    | 68.6         —            no    | "
    "68.6         —            no    | stock_fork:root",
    "         sources BH RD [prefix:p0] PC [-]  M3 RD [prefix_p0] PC [-]  M3 helpers imported 1 dispatch 569 limit 1206",
    "bge-32   1/1         1:1           1:344                    | n/a (no BH final launched) n/a (no BH final "
    "launched) no    | —            —            no    | stock_fork:root",
    "         sources BH RD [-] PC [-]  M3 RD [-] PC [-]  M3 helpers imported 1 dispatch 542 limit 1234",
    "bge-35   3/3         1:2,2:2,3:2   1:233,2:463,3:739        | 821          821          yes   | "
    "885          885          yes   | batch3_retry:proved_under_certified_h",
    "         sources BH RD [x] PC [x]  M3 RD [s] PC [s]  M3 helpers imported 6 dispatch 876 limit 900",
])


class TestRQ2(unittest.TestCase):
    def test_parse(self):
        u = mt.parse_rq2_show(RQ2_TEXT)
        self.assertEqual([x["unit"] for x in u], ["sw-31", "bge-32", "bge-35"])
        self.assertEqual(u[0]["bh"], {"rd": 68.6, "pc": None})
        self.assertEqual(u[1]["bh"], {"rd": "n/a", "pc": "n/a"})
        self.assertEqual(u[2]["round_ends"], [(1, 233.0), (2, 463.0), (3, 739.0)])
        self.assertEqual(u[2]["helpers_per_round"], [(1, 2), (2, 2), (3, 2)])
        self.assertEqual((u[2]["dispatch"], u[2]["limit"], u[2]["m3_helpers_imported"]), (876, 900, 6))

    def test_missing_sources_refused(self):
        with self.assertRaises(mt.RecordError):
            mt.parse_rq2_show("\n".join(RQ2_TEXT.splitlines()[:2]))

    def test_classify(self):
        none3 = {"rd": [None, None, None], "pc": [None, None, None]}
        self.assertEqual(mt.classify_vs_cap2({"rd": 821.0, "pc": 821.0}, none3, 3, "x")[0], "gained (RD, PC)")
        cap2 = {"rd": [69, 69, 68], "pc": [867, 484, None]}
        self.assertEqual(mt.classify_vs_cap2({"rd": 69, "pc": 1100}, cap2, 3, "x")[0], "no change")
        self.assertEqual(mt.classify_vs_cap2({"rd": 69, "pc": 1168}, cap2, 3, "x")[0], "later (PC)")
        # a property lost at cap 4 is not a gain or a delay
        self.assertEqual(mt.classify_vs_cap2({"rd": None, "pc": None}, cap2, 4, "cap_reached")[0], "no change")
        self.assertEqual(mt.classify_vs_cap2({"rd": 1.0, "pc": 1.0}, none3, 2, "x")[0], "n/a (no 3rd round)")
        self.assertEqual(mt.classify_vs_cap2({"rd": 1.0, "pc": 1.0}, none3, 3, "stock_fork:root")[0],
                         "n/a (no 3rd round)")
        self.assertEqual(mt.classify_vs_cap2({"rd": "n/a", "pc": "n/a"}, none3, 3, "x")[0], "no change")
        mixed = {"rd": [None, None, None], "pc": [100, None, 200]}
        self.assertEqual(mt.classify_vs_cap2({"rd": 50, "pc": 600}, mixed, 4, "x")[0], "gained (RD); later (PC)")


class TestCrossCheckAndKeys(unittest.TestCase):
    def test_same_time(self):
        self.assertTrue(mt.same_time(668.0, 668.4))
        self.assertFalse(mt.same_time(668.0, 673.9))
        self.assertTrue(mt.same_time(68.6, 68.567))
        self.assertFalse(mt.same_time(68.6, 68.8))
        self.assertTrue(mt.same_time(None, None))
        self.assertFalse(mt.same_time(None, 5.0))

    def test_arm_credit(self):
        pair = {"arms": {"bh": {"credited": {"rd": {"stage": "p0", "t": 68.567}}}}}
        self.assertEqual(mt.arm_credit(pair, "bh", "x")[0], {"rd": 68.567, "pc": None})
        with self.assertRaises(mt.RecordError):
            mt.arm_credit({"arms": {}}, "bh", "x")
        with self.assertRaises(mt.RecordError):
            mt.arm_credit({"arms": {"bh": {"credited": {"rd": {"stage": "p0"}}}}}, "bh", "x")

    def test_pct(self):
        self.assertEqual(mt.pct_change(6909, 9949), "-31")
        self.assertEqual(mt.pct_change(110, 100), "+10")

    def _keys(self):
        t = mt.parse_rq4_table(rq4_text())
        rq4 = {d: t for d in mt.RQ4_DRAWS}
        per = {ins: {"rd": 1.0, "pc": None} for ins in mt.INSTRUCTIONS}
        rq1 = {"BH": {d: per for d in mt.RQ1_DRAWS}, "M3": {d: per for d in mt.RQ1_DRAWS}}
        rq2 = [{"vs_cap2": {"BH": {"label": "gained (RD)"}, "M3": {"label": "no change"}}},
               {"vs_cap2": {"BH": {"label": "n/a (no 3rd round)"}, "M3": {"label": "n/a (no 3rd round)"}}}]
        return mt.build_report_keys(rq1, rq4, rq2)

    def test_keys(self):
        k = self._keys()
        self.assertEqual(k["bh_proved_d22"], "9")
        self.assertEqual(k["bh_total54"], "27")
        self.assertEqual(k["rq4_bhs450_total_d23"], "4,680")
        self.assertEqual(k["rq4_bhs450_pct_pooled"], mt.pct_change(3 * 4680, 3 * 2058))
        self.assertEqual(k["rq2_used_3rd_round"], "1")
        self.assertEqual(k["rq2_bh_gained"], "1")
        self.assertEqual(k["rq2_m3_no_change"], "1")
        self.assertNotIn("rq2_gained", k)  # BH and M3 disagree -> no unqualified key

    def test_assemble(self):
        tables = {"rq1-table1": "T1\n", "rq4-main": "T4\n", "rq2-cap4": "T2\n"}
        out = mt.assemble("# R\nBH {{bh}} of 18\n<!-- TABLE:rq4-main -->\nend", tables, {"bh": "14"})
        self.assertEqual(out, "# R\nBH 14 of 18\nT4\nend\n")
        for bad in ("{{nokey}}", "<!-- TABLE:nope -->", "x <!-- TABLE:rq4-main -->", "{{ bad-key }}"):
            with self.assertRaises(mt.RecordError):
                mt.assemble(bad, tables, {"bh": "14"})


class TestRQ4Six(unittest.TestCase):
    """Synthetic six-draw tree: finished draws get a finish table; draw 25 carries an SLT substitution."""

    HEADER = ["BH alone", "BH-S T = 450", "BH-S T = 600", "BH-S+ (C, T = 600)"]

    def table_text(self, d, bh_xori_pc=D):
        rows = []
        for ins in mt.INSTRUCTIONS:
            for p in ("RD", "PC"):
                bh = "100"
                if (ins, p) == ("xori", "PC"):
                    bh = bh_xori_pc
                if ins == "bge":
                    bh = D
                plus = "1,030" if ins == "bge" else "100"
                pool = "**200**" if (ins, p) == ("xori", "PC") and bh == D else "100"
                if ins == "bge":
                    pool = D
                rows.append("| %s | %s | %s | %s | %s | %s |" % (ins.upper(), p, bh, pool, pool, plus))
        t = mt.parse_rq4_table("\n".join(
            ["| Case | Prop. | " + " | ".join(self.HEADER) + " |", "|---|---|---|---|---|---|"] + rows +
            ["| **Proved (of 18)** | | 0 | 0 | 0 | 0 |",
             "| **Total time of the nine instructions (s)** | | 0 | 0 | 0 | 0 |"]))
        # write correct summary rows
        rec = mt.recompute_rq4(t)
        lines = ["### Draw %d" % d, "", "| Case | Prop. | " + " | ".join(self.HEADER) + " |",
                 "|---|---|---|---|---|---|"] + rows
        lines.append("| **Proved (of 18)** | | " + " | ".join(str(n) for n, _ in rec) + " |")
        lines.append("| **Total time of the nine instructions (s)** | | " +
                     " | ".join("{:,}".format(tt) for _, tt in rec) + " |")
        return "\n".join(lines) + "\n"

    def build(self, td, finished=(22, 23, 24), substitution=True, commits=True, missing_cell=False):
        import json
        n = os.path.join(td, "all8-rerun-2026-12-07")
        pools = os.path.join(n, "stage-2", "pools")
        checks = os.path.join(n, "stage-2", "checks")
        os.makedirs(pools)
        os.makedirs(checks)
        reg = os.path.join(n, "stage-1", "tools-global", "registration-slt-28.json")
        os.makedirs(os.path.dirname(reg))
        with open(reg, "w") as f:
            f.write("{}")
        cdir = os.path.join(n, "stage-1/tools-global/roots/slt-25/client/cells/a8-g-slt-25")
        os.makedirs(cdir)
        with open(os.path.join(cdir, "cell.json"), "w") as f:
            json.dump({"wall": {"real_seconds_since_t0": 401.8167}, "stop": {"outcome": "witness_target_mismatch"}}, f)
        with open(os.path.join(cdir, "acceptance.json"), "w") as f:
            json.dump({"reading": {"targets": {"rd": {"credited": True, "first_defensible_t": 67.9508},
                                               "pc": {"credited": False}}}}, f)
        open(os.path.join(cdir, "h-request.json"), "w").close()
        for d in mt.RQ4_SIX_DRAWS:
            subs = []
            if substitution and d == 25:
                subs = [{"case": "slt", "draw": 25, "replaces": "slt-25", "used_root": "slt-28",
                         "registration": reg, "technically_valid": True}]
            bh = {ins: {"rd": 100.0, "pc": 100.0, "technically_valid": True} for ins in mt.INSTRUCTIONS}
            bh["bge"] = {"rd": None, "pc": None, "technically_valid": True}
            bh["xori"]["pc"] = None
            p2 = {"draw": d, "pool_size": 25, "list": ["xori", "bge"], "bh_alone": bh, "substitutions": subs}
            p4 = dict(p2, pool_size=20)
            with open(os.path.join(pools, "d%d-p2list.json" % d), "w") as f:
                json.dump(p2, f)
            with open(os.path.join(pools, "d%d-p2list-T450.json" % d), "w") as f:
                json.dump(p4, f)
            h = {"cells": {}, "helpers": [], "substitutions": subs}
            if commits and d >= 25:
                h["stage1_commits"] = {ins: {"all8.commit": ("e2aa201f" if ins == "slt" else "b5c2476a")}
                                       for ins in mt.INSTRUCTIONS}
            with open(os.path.join(pools, "d%d-helpers.json" % d), "w") as f:
                json.dump(h, f)
            with open(os.path.join(pools, "d%d-pools.json" % d), "w") as f:
                json.dump({"d%d-T600" % d: {"pool": ["h"] * 25}}, f)
            with open(os.path.join(pools, "d%d-pools-T450.json" % d), "w") as f:
                json.dump({"d%d-T450" % d: {"pool": ["h"] * 20}}, f)
            if d in finished:
                with open(os.path.join(checks, "d%d-table.md" % d), "w") as f:
                    f.write(self.table_text(d))
                for ins, started in (("xori", False), ("bge", True)):
                    if missing_cell and ins == "bge":
                        continue
                    cd = os.path.join(n, "stage-2/p2/cells/s2c-d%d-%s" % (d, ins))
                    os.makedirs(cd)
                    with open(os.path.join(cd, "cell.json"), "w") as f:
                        json.dump({"l": {"started": started}}, f)
        return n

    def test_pending_draws(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            n = self.build(td)
            six = mt.collect_rq4_six(n, self.HEADER)
            self.assertIsNone(six[25]["table"])
            k = mt.build_rq4_six_keys(six, self.HEADER)
            self.assertEqual(k["rq4_bh_proved_d25"], "pending")
            self.assertEqual(k["rq4_bhsplus_lanes_d26"], "pending")
            self.assertEqual(k["rq4_bhs600_pct_all6"], "pending")
            self.assertEqual(k["rq4_bh_proved_h1"], str(3 * 15))
            self.assertEqual(k["rq4_draws_finished"], "3")
            self.assertEqual(k["rq4_reading_a_h2_done"], "0")
            self.assertEqual(k["rq4_pool_t450_d26"], "20")  # pool sizes exist before the finish
            table = mt.render_rq4_six(six, self.HEADER)
            self.assertIn("pending / pending / pending", table)
            self.assertIn("| BGE | RD | 0/3 · — | 0/3 · — | 0/3 · — | 3/3 · 1,030 |", table)
            self.assertEqual(mt.rq4_six_checks(six, self.HEADER), [])

    def test_substitution_footnote(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            n = self.build(td, finished=mt.RQ4_SIX_DRAWS)
            six = mt.collect_rq4_six(n, self.HEADER)
            per = mt.render_rq4_per_draw(six, self.HEADER)
            main = mt.render_rq4_six(six, self.HEADER)
            k = mt.build_rq4_six_keys(six, self.HEADER)
        sentence = ("SLT in draw 25 is the registered repeat slt-28; the first unit (slt-25) was stopped by the "
                    "controller at 401.8 s with RD proved (68.0 s) and PC not proved after the first helper round.")
        self.assertIn(sentence, per)
        self.assertIn(sentence, main)
        self.assertIn("| SLT | RD | 100 | 100 | 100 | 100 ‡ | 100 | 100 |", per)
        self.assertIn("| SLT ‡ | RD |", main)
        self.assertEqual(k["rq4_substitution_d25"], "slt-25 -> slt-28")
        self.assertEqual((k["rq4_subst_slt25_stop_s"], k["rq4_subst_slt25_rd_s"], k["rq4_subst_slt25_pc_s"]),
                         ("401.8", "68.0", "not proved"))
        self.assertEqual(k["rq4_stage1_commit_e2aa201_units"], "slt-28, slt-26, slt-27")
        self.assertEqual(k["rq4_stage1_commits_d22"], "not recorded")

    def test_six_draw_pooling(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            n = self.build(td, finished=mt.RQ4_SIX_DRAWS)
            six = mt.collect_rq4_six(n, self.HEADER)
            k = mt.build_rq4_six_keys(six, self.HEADER)
        # per draw: BH 15 (bge 2 and xori pc open), BH-S 16 (xori pc gained), BH-S+ 18
        self.assertEqual(k["rq4_bh_proved_all6"], "90")
        self.assertEqual(k["rq4_bhs600_proved_h2"], "48")
        self.assertEqual(k["rq4_bhsplus_proved_all6"], "108")
        self.assertEqual(k["rq4_bhs600_gains_d27"], "XORI PC")
        self.assertEqual(k["rq4_bhsplus_gains_d25"], "XORI PC, BGE RD, BGE PC")
        self.assertEqual(k["rq4_bhsplus_ngains_all6"], "18")
        self.assertEqual(k["rq4_bhs450_nlosses_all6"], "0")
        bh_tot = 7 * 100 + 1800 + 1800  # seven closed instructions, xori and bge open
        pool_tot = 7 * 100 + 200 + 1800  # xori now 200 s, bge still open
        self.assertEqual(k["rq4_bh_total_all6"], "{:,}".format(6 * bh_tot))
        self.assertEqual(k["rq4_bhs600_pct_all6"], mt.pct_change(6 * pool_tot, 6 * bh_tot))
        self.assertEqual(k["rq4_reading_a_all6"], "6")
        self.assertEqual(k["rq4_reading_b_all6"], "0")  # one gain per draw, not two
        self.assertEqual(k["rq4_bhsplus_lanes_d25"], "1")

    def test_refusals(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as td:
            n = self.build(td, finished=(22, 23, 24, 25), missing_cell=True)
            with self.assertRaises(mt.RecordError):
                mt.collect_rq4_six(n, self.HEADER)
        with tempfile.TemporaryDirectory() as td:
            n = self.build(td)
            with self.assertRaises(mt.RecordError):
                mt.collect_rq4_six(n, ["BH alone", "other", "BH-S T = 600", "BH-S+ (C, T = 600)"])
        with tempfile.TemporaryDirectory() as td:
            n = self.build(td)
            p = os.path.join(n, "stage-2/pools/d25-helpers.json")
            with open(p) as f:
                h = json.load(f)
            h["substitutions"] = []
            with open(p, "w") as f:
                json.dump(h, f)
            with self.assertRaises(mt.RecordError):
                mt.collect_rq4_six(n, self.HEADER)
        with tempfile.TemporaryDirectory() as td:
            n = self.build(td)
            os.remove(os.path.join(n, "stage-1/tools-global/roots/slt-25/client/cells/a8-g-slt-25/acceptance.json"))
            with self.assertRaises(mt.RecordError):
                mt.collect_rq4_six(n, self.HEADER)


class TestOldKeysUnchanged(unittest.TestCase):
    def test_six_keys_do_not_overlap_old_keys(self):
        import tempfile
        t = mt.parse_rq4_table(rq4_text())
        per = {ins: {"rd": 1.0, "pc": None} for ins in mt.INSTRUCTIONS}
        rq1 = {"BH": {d: per for d in mt.RQ1_DRAWS}, "M3": {d: per for d in mt.RQ1_DRAWS}}
        old = mt.build_report_keys(rq1, {d: t for d in mt.RQ4_DRAWS}, [])
        with tempfile.TemporaryDirectory() as td:
            n = TestRQ4Six().build(td, finished=mt.RQ4_SIX_DRAWS)
            six = mt.collect_rq4_six(n, TestRQ4Six.HEADER)
        new = mt.build_rq4_six_keys(six, TestRQ4Six.HEADER)
        self.assertEqual(set(old) & set(new), set())
        self.assertIn("rq4_bhs600_pct_pooled", old)
        self.assertIn("rq4_bhs600_total_sum", old)


class TestStage4(unittest.TestCase):
    def rec(self, **kw):
        r = {"cell": "a8-m1r-add-41", "kind": "m1r", "case": "add", "draw": 41, "problems": [],
             "credit_seconds": {"rd": 613.7, "pc": None}, "valid": True, "settings": {}}
        r.update(kw)
        return r

    def test_valid(self):
        e = mt.parse_stage4_record(self.rec(), "a8-m1r-add-41", "x")
        self.assertEqual((e["status"], e["rd"], e["pc"]), ("valid", 613.7, None))

    def test_over_limit_and_invalid(self):
        e = mt.parse_stage4_record(self.rec(credit_seconds={"rd": 1800.2, "pc": 5}), "a8-m1r-add-41", "x")
        self.assertEqual((e["rd"], e["pc"]), (None, 5.0))
        e = mt.parse_stage4_record(self.rec(valid=False, problems=["width 2"]), "a8-m1r-add-41", "x")
        self.assertEqual((e["status"], e["problems"]), ("invalid", ["width 2"]))
        e = mt.parse_stage4_record(self.rec(valid_reading=False), "a8-m1r-add-41", "x")
        self.assertEqual(e["status"], "invalid")
        e = mt.parse_stage4_record(self.rec(valid_reading="valid (no final needed)"), "a8-m1r-add-41", "x")
        self.assertEqual((e["status"], e["reading_note"]), ("valid", "valid (no final needed)"))
        with self.assertRaises(mt.RecordError):
            mt.parse_stage4_record(self.rec(valid_reading="maybe"), "a8-m1r-add-41", "x")

    def test_malformed(self):
        for bad in (self.rec(cell="a8-m1r-add-42"), self.rec(draw=42), self.rec(valid="yes"),
                    self.rec(credit_seconds={"rd": None}), self.rec(credit_seconds={"rd": "1", "pc": None}),
                    self.rec(problems=None)):
            with self.assertRaises(mt.RecordError):
                mt.parse_stage4_record(bad, "a8-m1r-add-41", "x")
        r = self.rec()
        del r["valid"]
        with self.assertRaises(mt.RecordError):
            mt.parse_stage4_record(r, "a8-m1r-add-41", "x")

    def test_load_and_keys(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as td:
            cdir = os.path.join(td, "stage-4", "checks")
            os.makedirs(cdir)
            for ins in mt.INSTRUCTIONS:
                cid = "a8-b0-%s-41" % ins
                with open(os.path.join(cdir, cid + ".json"), "w") as f:
                    json.dump({"cell": cid, "kind": "b0", "case": ins, "draw": 41, "problems": [],
                               "credit_seconds": {"rd": 10.0, "pc": None}, "valid": True}, f)
            with open(os.path.join(cdir, "a8-bc-add-42.json"), "w") as f:
                json.dump({"cell": "a8-bc-add-42", "kind": "bc", "case": "add", "draw": 42,
                           "problems": ["p"], "credit_seconds": {"rd": None, "pc": None}, "valid": False}, f)
            s4 = mt.load_stage4(td)
        self.assertEqual(mt.stage4_done(s4), 10)
        self.assertTrue(mt.stage4_draw_complete(s4, "B0", 41))
        self.assertFalse(mt.stage4_draw_complete(s4, "B0", 42))
        self.assertEqual(s4["BC"][42]["add"]["status"], "invalid")
        self.assertEqual(s4["M1"][43]["sb"]["status"], "pending")
        t = mt.parse_rq4_table(rq4_text())
        per = {ins: {"rd": 1.0, "pc": None} for ins in mt.INSTRUCTIONS}
        rq1 = {"BH": {d: per for d in mt.RQ1_DRAWS}, "M3": {d: per for d in mt.RQ1_DRAWS}}
        k = mt.build_report_keys(rq1, {d: t for d in mt.RQ4_DRAWS}, [], s4)
        self.assertEqual(k["b0_proved_d41"], "9")
        self.assertEqual(k["b0_proved_d42"], "pending")
        self.assertEqual(k["b0_total54"], "pending")
        self.assertEqual((k["b0_add_rd_draws"], k["b0_add_rd_draws_done"]), ("1", "1"))
        self.assertEqual((k["bc_add_rd_draws"], k["bc_add_rd_draws_done"]), ("0", "0"))
        self.assertEqual(k["stage4_cells_done"], "10")
        table = mt.render_rq1(rq1, [], [], s4)
        self.assertIn("pending (0 of 9 cells)", table)
        self.assertIn("a8-bc-add-42: p", table)
        self.assertIn("| ADD | RD | 10 / pending / pending | pending / invalid / pending |", table)

    def _repeat_tree(self, td, d43_valid=False, register=True, repeat=None):
        import json
        cdir = os.path.join(td, "stage-4", "checks")
        os.makedirs(cdir)
        os.makedirs(os.path.join(td, "stage-4", "repeat-registered"))

        def put(cid, case, draw, valid, rd=10.0, problems=()):
            with open(os.path.join(cdir, cid + ".json"), "w") as f:
                json.dump({"cell": cid, "kind": "bc", "case": case, "draw": draw, "problems": list(problems),
                           "credit_seconds": {"rd": rd, "pc": None}, "valid": valid}, f)
        for ins in mt.INSTRUCTIONS:
            if ins == "add":
                put("a8-bc-add-43", "add", 43, d43_valid, problems=["source_end: None", "final source {}"])
            else:
                put("a8-bc-%s-43" % ins, ins, 43, True)
        if register:
            open(os.path.join(td, "stage-4", "repeat-registered", "a8-bc-add-53"), "w").close()
        if repeat is not None:
            put("a8-bc-add-53", "add", 53, repeat, rd=600.4)

    def test_repeat_valid(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            self._repeat_tree(td, repeat=True)
            s4 = mt.load_stage4(td)
        e = s4["BC"][43]["add"]
        self.assertEqual((e["status"], e["rd"], e["repeat"]["draw"]), ("valid", 600.4, 53))
        self.assertEqual(e["repeat"]["first_problem"], "source_end: None")
        self.assertTrue(mt.stage4_draw_complete(s4, "BC", 43))
        self.assertEqual(mt.stage4_done(s4), 9)
        per = {ins: {"rd": 1.0, "pc": None} for ins in mt.INSTRUCTIONS}
        rq1 = {"BH": {d: per for d in mt.RQ1_DRAWS}, "M3": {d: per for d in mt.RQ1_DRAWS}}
        table = mt.render_rq1(rq1, [], [], s4)
        self.assertIn("pending / 600 \u2021", table)
        self.assertIn("technical repeat (draw 53, `a8-bc-add-53`) of a8-bc-add-43, which was invalid: "
                      "source_end: None", table)
        self.assertIn("| **Proved (of 18)** | | pending (0 of 9 cells) / pending (0 of 9 cells) / pending (0 of 9 "
                      "cells) | pending (0 of 9 cells) / pending (0 of 9 cells) / 9 |", table)

    def test_repeat_pending_and_invalid(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            self._repeat_tree(td)
            s4 = mt.load_stage4(td)
        self.assertEqual(s4["BC"][43]["add"]["status"], "pending")
        self.assertEqual(mt.stage4_done(s4), 8)
        self.assertFalse(mt.stage4_draw_complete(s4, "BC", 43))
        with tempfile.TemporaryDirectory() as td:
            self._repeat_tree(td, repeat=False)
            s4 = mt.load_stage4(td)
        self.assertEqual(s4["BC"][43]["add"]["status"], "invalid")
        self.assertEqual(mt.stage4_done(s4), 8)

    def test_invalid_without_registration_stays_invalid(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            self._repeat_tree(td, register=False)
            s4 = mt.load_stage4(td)
        self.assertEqual(s4["BC"][43]["add"]["status"], "invalid")
        self.assertNotIn("repeat", s4["BC"][43]["add"])

    def test_unregistered_or_unneeded_repeat_refused(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            self._repeat_tree(td, register=False, repeat=True)
            with self.assertRaises(mt.RecordError):
                mt.load_stage4(td)
        with tempfile.TemporaryDirectory() as td:
            self._repeat_tree(td, d43_valid=True, repeat=True)
            with self.assertRaises(mt.RecordError):
                mt.load_stage4(td)

    def test_missing_dir_refused(self):
        with self.assertRaises(mt.RecordError):
            mt.load_stage4("/nonexistent")


import json  # noqa: E402
import tempfile  # noqa: E402
import paper_tables as pt  # noqa: E402


def _write(path, obj, raw=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(obj if raw else json.dumps(obj))


class TestPaperClassify(unittest.TestCase):
    def test_classes(self):
        self.assertEqual(pt.classify(1000.0, 650.0), "faster")
        self.assertEqual(pt.classify(1000.0, 700.0), "within")   # exactly 300 s is within
        self.assertEqual(pt.classify(1000.0, 1300.1), "slower")
        self.assertEqual(pt.classify(None, 500.0), "M3 only")
        self.assertEqual(pt.classify(500.0, None), "BH only")
        self.assertEqual(pt.classify(None, None), "neither")

    def test_counts_and_work_time(self):
        per_bh = {ins: {"rd": 100.0, "pc": 1000.0} for ins in pt.INSTRUCTIONS}
        per_m3 = {ins: {"rd": 100.0, "pc": 600.0} for ins in pt.INSTRUCTIONS}
        rows = {}
        for ins in pt.INSTRUCTIONS:
            for d in pt.RQ3_DRAWS:
                for p in pt.PROPS:
                    bh, m3 = per_bh[ins][p], per_m3[ins][p]
                    work = m3 + 150.0
                    rows[(ins, p, d)] = {"bh": bh, "m3": m3, "con": 150.0, "work": work,
                                         "clock": pt.classify(bh, m3), "work_cls": pt.classify(bh, work)}
        c = pt.m3_counts(rows)
        self.assertEqual(c["pc"]["both"], 27)
        self.assertEqual(c["pc"]["clock_faster"], 27)     # 400 s earlier on the clock
        self.assertEqual(c["pc"]["work_cls_within"], 27)  # 250 s earlier with the session added
        self.assertEqual(c["rd"]["clock_within"], 27)
        k = pt.m3_keys(rows)
        self.assertEqual(k["m3t_pc_clock_fws"], "27 / 0 / 0")
        self.assertEqual(k["m3t_pc_work_fws"], "0 / 27 / 0")


class TestPaperAlignment(unittest.TestCase):
    def test_positive(self):
        for e in ["(((wrapper.uut.cpu.gen_debug.debug.pc & 3) == 0) && x)",
                  "wrapper.uut.i_rst || (wrapper.uut.cpu.gen_debug.debug.pc[1:0] == 2'b00)",
                  "(wrapper.uut.cpu.ctrl.o_ibus_adr[1:0] == 2'b00)",
                  "!wrapper.uut.cpu.ctrl.o_ibus_adr[0]",
                  "(rvfi_pc_rdata % 4) == 0"]:
            self.assertTrue(pt.states_alignment(e), e)

    def test_negative(self):
        for e in ["wrapper.uut.cpu.gen_debug.debug.pc == wrapper.uut.cpu.ctrl.o_ibus_adr",
                  "wrapper.uut.cpu.state.gen_cnt_w_eq_1.cnt_lsb[1:1] == 0",
                  "((wrapper.uut.cpu.gen_debug.debug.rvfi_insn >> 2) & 31)",
                  "wrapper.uut.cpu.decode.funct3 == wrapper.uut.cpu.gen_debug.debug.rvfi_insn[14:12]"]:
            self.assertFalse(pt.states_alignment(e), e)


def _guard(path, steps):
    """steps: list of (end offset, next turn kind or None)."""
    lines = [{"event": "t0", "monotonic": 1000.0, "t0": 1000.0}]
    for i, (t, nxt) in enumerate(steps, 1):
        lines.append({"event": "step_start", "seq": i, "monotonic": 1000.0, "t0": 1000.0})
        lines.append({"event": "step_end", "seq": i, "monotonic": 1000.0 + t, "t0": 1000.0})
        if nxt:
            lines.append({"event": "turn_start", "kind": nxt, "monotonic": 1000.0 + t + 1, "t0": 1000.0})
    _write(path, "\n".join(json.dumps(l) for l in lines) + "\n", raw=True)


class TestPaperContract(unittest.TestCase):
    def test_one_round(self):
        with tempfile.TemporaryDirectory() as td:
            g = os.path.join(td, "g.jsonl")
            _guard(g, [(77.6, "contract"), (194.7, None)])
            t, r = pt.contract_complete(g, [])
            self.assertAlmostEqual(t, 194.7, places=6)
            self.assertEqual(r, 1)

    def test_no_round_needed(self):
        with tempfile.TemporaryDirectory() as td:
            g = os.path.join(td, "g.jsonl")
            _guard(g, [(70.6, "helper"), (300.0, None)])
            t, r = pt.contract_complete(g, ["pending"])
            self.assertAlmostEqual(t, 70.6, places=6)
            self.assertEqual(r, 0)

    def test_not_complete(self):
        with tempfile.TemporaryDirectory() as td:
            g = os.path.join(td, "g.jsonl")
            _guard(g, [(90.0, "contract"), (220.0, "contract"), (380.0, "contract"), (590.0, "contract"),
                       (748.2, None)])
            self.assertEqual(pt.contract_complete(g, ["abstract_cex_unresolved"]), (None, 4))

    def test_missing_guard_refused(self):
        with self.assertRaises(pt.RecordError):
            pt.contract_complete("/nonexistent/guard.jsonl", [])

    def test_expectation4_text(self):
        def cell(c, t, r):
            return {"cell": c, "contract_t": t, "contract_rounds": r, "false_cex": False}
        cut = {"data": {arm: {ins: {"cut1": [cell("a8-x-%s-41" % ins, 70.0 if ins == "sb" else 150.0,
                                                  0 if ins == "sb" else 1)] * 3}
                              for ins in pt.INSTRUCTIONS} for arm in ("BC", "M1")}}
        e4 = pt.expectation4(cut)
        self.assertFalse(e4["holds"])
        self.assertEqual(e4["one_round"], 48)
        self.assertIn("SB", e4["text"])
        self.assertIn("wrong", e4["text"])


class TestPaperReplay(unittest.TestCase):
    def audit(self, **kw):
        a = {"valid": True, "set": "own (1)", "planned_helpers": ["h_a"], "helpers_not": [],
             "width": {"readback": {"at=start": {"max_jobs": "8"}, "at=end": {"max_jobs": "8"}}},
             "result": {"RD": {"proved": True, "session_s": 70.38, "final_s": 51.66},
                        "PC": {"proved": False, "status": "undetermined"}}}
        a.update(kw)
        return a

    def test_run(self):
        r = pt._s5_run({"X": self.audit()}, "X", "s5.json")
        self.assertEqual(r["RD"], 70.38)
        self.assertIsNone(r["PC"])
        self.assertEqual(pt._rp(r["PC"]), "not proved in 300 s")

    def test_refusals(self):
        with self.assertRaises(pt.RecordError):
            pt._s5_run({"X": self.audit(valid=False)}, "X", "s5.json")
        bad = self.audit()
        bad["width"]["readback"]["at=end"]["max_jobs"] = "2"
        with self.assertRaises(pt.RecordError):
            pt._s5_run({"X": bad}, "X", "s5.json")
        bad = self.audit()
        bad["result"]["PC"]["proved"] = "no"
        with self.assertRaises(pt.RecordError):
            pt._s5_run({"X": bad}, "X", "s5.json")
        with self.assertRaises(pt.RecordError):
            pt._s5_run({}, "X", "s5.json")


class TestPaperM1Rounds(unittest.TestCase):
    def rep(self, jobs=8, rd=604.9, pc=None):
        return {"cell": "ri-m1r-add-2",
                "credit": {"rd": {"credited": True, "offset_seconds": rd},
                           "pc": {"credited": False, "label": "pending"} if pc is None else
                           {"credited": True, "offset_seconds": pc}},
                "server": {"rounds": [{"round": 1}, {"round": 2, "helper": {"proofs": {
                    "a": {"verdict": "proved_local"}, "b": {"verdict": "proved_local"}, "c": {"verdict": "x"}}}}]},
                "final": {"launched": True, "dispatch_offset": 623.7, "width_problems": []},
                "native_calls_learning": [{"engine_jobs": jobs}]}

    def test_report(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "r.json")
            _write(path, self.rep(pc=1900.0))
            r = pt.m1_report(path)
            self.assertEqual((r["rounds"], r["helpers"]), (1, 2))
            self.assertEqual(r["rd"], 604.9)
            self.assertIsNone(r["pc"])  # over the 1,800 s clock
            _write(path, self.rep(jobs=2))
            with self.assertRaises(pt.RecordError):
                pt.m1_report(path)

    def test_table4_crosscheck(self):
        row = {"rd": 605.0, "pc": 876.0, "rounds": 2, "helpers": 4, "final_start": 624.0, "final_reason": None,
               "cell": "c"}
        data = {cap: {ins: [dict(row), dict(row)] for ins in pt.M1_ROUNDS_CASES} for cap in ("cap2", "cap4")}
        body = []
        for ins in pt.M1_ROUNDS_CASES:
            body += ["| %s | RD | 605 / 605 | 605 / 605 | x | x | x | x |" % ins.upper(),
                     "| | PC | 876 / 876 | **876** / 876 | x | x | x | x |",
                     "| | Rounds taken | 2 / 2 | 2 / 2 | x | x | | |",
                     "| | Helpers proved | 4 / 4 | 4 / 4 | x | x | | |"]
        text = "\n".join(["**Table 4. Helper-round cap 2 against cap 4** x", "",
                          "| Case | Row | M1, cap 2 | M1, cap 4 | a | b | c | d |", "|---|---|---|---|---|---|---|---|"]
                         + body + ["| **Proved (of 8)** | | 5 / 5 |"])
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "REPORT.md")
            _write(path, text, raw=True)
            self.assertEqual(pt.crosscheck_table4(path, data)["mismatch"], [])
            data["cap2"]["add"][0]["rd"] = 606.0
            self.assertEqual(len(pt.crosscheck_table4(path, data)["mismatch"]), 1)


class TestPaperKeysDisjoint(unittest.TestCase):
    def test_paper_key_prefixes_unused_by_old_keys(self):
        t = mt.parse_rq4_table(rq4_text())
        per = {ins: {"rd": 1.0, "pc": None} for ins in mt.INSTRUCTIONS}
        rq1 = {"BH": {d: per for d in mt.RQ1_DRAWS}, "M3": {d: per for d in mt.RQ1_DRAWS}}
        old = mt.build_report_keys(rq1, {d: t for d in mt.RQ4_DRAWS}, [])
        for k in old:
            self.assertFalse(k.startswith(("m2h_", "m3t_", "s5_", "m1r_", "cut_", "pool_")), k)


class TestPaperSecondSet(unittest.TestCase):
    def test_pc_fetch_clause(self):
        self.assertTrue(pt.states_pc_fetch("a.gen_debug.debug.pc == a.ctrl.o_ibus_adr"))
        self.assertTrue(pt.states_pc_fetch("(x) && w.ctrl.o_ibus_adr == w.gen_debug.debug.pc"))
        self.assertFalse(pt.states_pc_fetch("w.ctrl.o_ibus_adr == w.debug.rvfi_pc_rdata + 4"))
        self.assertFalse(pt.states_pc_fetch("w.ctrl.o_ibus_adr[1:0] == w.debug.pc[1:0]"))

    def test_instr_total(self):
        per = {(i, p): 100.0 for i in mt.INSTRUCTIONS for p in mt.PROPS}
        self.assertEqual(pt.instr_total(per), 900)
        per[("bge", "rd")] = None
        per[("add", "pc")] = 300.0
        self.assertEqual(pt.instr_total(per), 100 * 7 + 300 + 1800)

    def test_pct_sign(self):
        self.assertEqual(pt._pcts(pt._pct(60, 100)), "\u221240 %")
        self.assertEqual(pt._pcts(pt._pct(110, 100)), "+10 %")

    def test_round_prefix(self):
        self.assertEqual([pt._round_prefix(k) for k in (1, 2, 3, 4)], ["", "child-", "ag3-", "ag4-"])

    def test_cti_rounds_and_counts(self):
        with tempfile.TemporaryDirectory() as td:
            def req(name, low):
                fr = [{"dut_internal": {pt.PC_SIGNAL: "0" * 30 + low}}]
                _write(os.path.join(td, name), {"context": {"trace": {"frames": fr}}})
            req("h-request.json", "00")
            _write(os.path.join(td, "h-response.json"), {"candidates": [{"id": "h_a", "expression": "x == y"}]})
            req("h2-request.json", "10")
            _write(os.path.join(td, "h2-response.json"),
                   {"candidates": [{"id": "h_al", "expression": "w.debug.pc[1:0] == 2'b00"}]})
            os.makedirs(os.path.join(td, "calls"))
            with open(os.path.join(td, "calls", "7-child-h-proof-h_al.out"), "w") as f:
                f.write("log line\n" + json.dumps({"verdict": "refuted_global"}))
            rs = pt.cti_rounds(td)
            self.assertEqual([r["aligned"] for r in rs], [True, False])
            self.assertEqual(rs[1]["align"], [{"id": "h_al", "fate": "refuted"}])
            c = pt.cti_counts({1: rs})
            self.assertEqual((c["first"]["states_align"], c["later"]["states_align_misaligned"]), (0, 1))

    def test_parse_table1_proved(self):
        text = "| **Proved (of 18)** | | 9 / 11 / 9 | 10 / 12 / 10 | 14 / 14 / 14 | 14 / 15 / 14 | 13 / 14 / 14 |"
        self.assertEqual(pt.parse_table1_proved(text)[3], [14, 15, 14])
        with self.assertRaises(pt.RecordError):
            pt.parse_table1_proved("nothing")


class TestConditionalFinals(unittest.TestCase):
    """Report rule: a conditional-final credit is the verdict stamp, applied to the parsed draw tables."""

    def cf(self, stored, stamp, d=99):
        return {("bh", d, "slt", "pc"): {"unit": "slt-%d" % d, "stage": "cfinal-bh", "stored": stored,
                                          "stamp": stamp, "stamp_file": "x"}}

    def table(self, slt_pc):
        rows = []
        for ins in mt.INSTRUCTIONS:
            for p in ("RD", "PC"):
                v = slt_pc if (ins, p) == ("slt", "PC") else ("100", "100", "100", "100")
                rows.append("| %s | %s | %s |" % (ins.upper(), p, " | ".join(v)))
        n = 18
        tot = 8 * 100 + max(100, int(slt_pc[0].replace(",", "")))
        return mt.parse_rq4_table("\n".join([
            "| Case | Prop. | BH alone | BH-S T = 450 | BH-S T = 600 | BH-S+ (C, T = 600) |",
            "|---|---|---|---|---|---|"] + rows + [
            "| **Proved (of 18)** | | %d | %d | %d | %d |" % (n, n, n, n),
            "| **Total time of the nine instructions (s)** | | {0:,} | 1,340 | 1,482 | 1,505 |".format(tot)]))

    def test_session_values_kept_above_t(self):
        t = self.table(("1,783", "540", "682", "705"))
        ch = mt.apply_cfinal_rq4(t, 99, self.cf(1782.98, 464.58))
        self.assertEqual(t["rows"][("slt", "pc")], [(465, False), (540, False), (465, False), (465, False)])
        self.assertEqual(sorted(c[2] for c in ch), ["BH alone", "BH-S T = 600", "BH-S+ (C, T = 600)"])
        self.assertEqual(t["summary"][mt.TOTAL_KEY][0], 2583 - 1318)
        self.assertEqual(t["summary"][mt.TOTAL_KEY][1], 1340)
        self.assertEqual(t["summary"][mt.TOTAL_KEY][2], 1482 - 217)

    def test_own_time_below_t(self):
        t = self.table(("430", "430", "430", "430"))
        mt.apply_cfinal_rq4(t, 99, self.cf(430.4, 420.45))
        self.assertEqual([c[0] for c in t["rows"][("slt", "pc")]], [420, 420, 420, 420])

    def test_other_draw_untouched(self):
        t = self.table(("430", "430", "430", "430"))
        self.assertEqual(mt.apply_cfinal_rq4(t, 98, self.cf(430.4, 420.45)), [])

    def test_table_not_holding_the_call_end_refuses(self):
        t = self.table(("431", "431", "431", "431"))
        with self.assertRaises(mt.RecordError):
            mt.apply_cfinal_rq4(t, 99, self.cf(430.4, 420.45))

    def test_corrections_from_stamp_file(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            n = os.path.join(root, "n")
            for d in mt.RQ4_SIX_DRAWS:
                os.makedirs(os.path.join(n, "stage-2/pools"), exist_ok=True)
                bh = {ins: {"rd": 50.0, "pc": 60.0, "how": {}, "technically_valid": True} for ins in mt.INSTRUCTIONS}
                if d == 23:
                    bh["slt"]["pc"] = 1782.982
                with open(os.path.join(n, "stage-2/pools/d%d-p2list.json" % d), "w") as f:
                    json.dump({"draw": d, "bh_alone": bh}, f)
                for ins in mt.INSTRUCTIONS:
                    u = "%s-%d" % (ins, d)
                    cdir = os.path.join(n, "stage-1/tools-global/roots/%s/client/cells/a8-g-%s" % (u, u))
                    os.makedirs(cdir)
                    cred = {"rd": {"stage": "p0", "t": 50.0}}
                    if u == "slt-23":
                        cred["pc"] = {"stage": "cfinal-bh", "t": 1782.9819}
                    with open(os.path.join(cdir, "cell.json"), "w") as f:
                        json.dump({"pair": {"arms": {"bh": {"credited": cred}, "m2": {"credited": {}}}},
                                   "branches": {"bh": {"cfinal": {"dispatch_t": 454.25}}}}, f)
            sdir = os.path.join(n, "stage-1/global/slt-23/stamps")
            with self.assertRaises(mt.RecordError):
                mt.cfinal_corrections(n)  # stamp file missing
            os.makedirs(sdir)
            with open(os.path.join(sdir, "a8-g-slt-23-cfinal-bh.jsonl"), "w") as f:
                f.write(json.dumps({"event": "wrapper_start", "t": 100.0}) + "\n")
                f.write(json.dumps({"event": "log", "t": 110.33, "line": 'The property "c.o_pc_wdata_match" was '
                                    'proven in 3.1 s'}) + "\n")
            cf = mt.cfinal_corrections(n)
            self.assertEqual(list(cf), [("bh", 23, "slt", "pc")])
            self.assertAlmostEqual(cf[("bh", 23, "slt", "pc")]["stamp"], 464.58, places=6)
            self.assertIn("stored call end 1,783.0 s", mt.cfinal_note(cf, [23], ("bh",))[0])
            self.assertEqual(mt.cfinal_note(cf, [22], ("bh",)), [])


if __name__ == "__main__":
    unittest.main()
