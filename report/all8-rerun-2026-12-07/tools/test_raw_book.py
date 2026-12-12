#!/usr/bin/env python3
"""Tests for raw_book.py and raw_verify.py.

Synthetic tests need nothing outside a temporary directory. The record tests (class TestOnRecords) build the book
from the local records and are skipped when the records are not on this machine; they also hold the cross-check of
the raw book against the existing generated tables (a test, not content of the book).
"""

import csv
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import raw_book as rb  # noqa: E402
import raw_verify as rv  # noqa: E402

D = rb.DASH
HERE = os.path.dirname(os.path.abspath(__file__))
W = rb.default_root(HERE)  # records root: the workspace, or experiments/ in the repository
TABLES = os.path.join(os.path.dirname(HERE), "tables")
HAVE_RECORDS = os.path.isdir(os.path.join(W, "all8-rerun-2026-12-07", "stage-4", "cells"))

# Differences between the records and the existing tables. make_tables.py shows BC / M1 seconds from the cells'
# fresh.json and B0 seconds from the runs' b0.json, each rounded once, so none is expected.
EXPECTED_DIFFS = []


class TestFormat(unittest.TestCase):
    def test_whole(self):
        self.assertEqual(rb.whole(None), D)
        self.assertEqual(rb.whole(1800.0), "1,800")
        self.assertEqual(rb.whole(1800.01), D)
        self.assertEqual(rb.whole(589.484), "589")
        self.assertEqual(rb.whole(589.5), "590")
        self.assertEqual(rb.whole(68.572), "69")

    def test_pointer(self):
        self.assertEqual(rb.P("a", "b/c", 0), "/a/b~1c/0")
        self.assertEqual(rb.P("runs", "[id=S-d22-T600-add]", "x"), "/runs/[id=S-d22-T600-add]/x")
        self.assertEqual(rb.P("k~1"), "/k~01")


class TestVerifyFormulas(unittest.TestCase):
    def test_sec_and_credit(self):
        c = rv.compute
        self.assertEqual(c("sec", [None]), D)
        self.assertEqual(c("sec", [1257.901]), "1,258")
        self.assertEqual(c("credit", [{"credited": True, "offset_seconds": 613.68}]), "614")
        self.assertEqual(c("credit", [{"credited": False, "label": "abstract_cex_unresolved"}]), "false cex")
        self.assertEqual(c("credit", [{"credited": False, "label": "not_proved"}]), D)
        self.assertEqual(c("credit", [{"credited": True, "offset_seconds": 1900.0}]), D)

    def test_credited_obj(self):
        d = {"rd": {"stage": "p0", "t": 68.57}}
        self.assertEqual(rv.compute("credited_obj:rd", [d]), "69")
        self.assertEqual(rv.compute("credited_obj:pc", [d]), D)

    def test_bhs(self):
        self.assertEqual(rv.compute("bhs:600", [466.016]), "466")
        self.assertEqual(rv.compute("bhs:600", [1257.901, {"proved": True, "session_s": 74.16}]), "674")
        self.assertEqual(rv.compute("bhs:450", [None, {"proved": False}]), D)
        self.assertEqual(rv.compute("bhs:450", [None, {"proved": True, "session_s": 1400.0}]), D)
        with self.assertRaises(rv.VerifyError):
            rv.compute("bhs:450", [900.0])

    def test_bhsplus(self):
        self.assertEqual(rv.compute("bhsplus:rd", [466.0]), "466")
        self.assertEqual(rv.compute("bhsplus:pc", [1257.9, {"pc": {"credited": True, "case_s": 686.72}}]), "687")
        self.assertEqual(rv.compute("bhsplus:pc", [None, {}]), D)

    def test_b0(self):
        t = {"label": "proven", "determined_seconds_from_anchor": 7.458}
        self.assertEqual(rv.compute("b0", [t]), "7")
        self.assertEqual(rv.compute("b0", [dict(t, determined_seconds_from_anchor=779.502)]), "780")
        self.assertEqual(rv.compute("b0", [{"label": "undetermined", "determined_seconds_from_anchor": None}]), D)
        self.assertEqual(rv.compute("b0", [dict(t, determined_seconds_from_anchor=1800.5)]), D)

    def _stamp(self, prop="rd", verdict="proven"):
        line = 'INFO (IPF057): 2.0.Hp: The property "testbench.checker_inst.o_%s_wdata_match" was %s in 8.33 s.' % (
            prop, verdict)
        return [{"event": "log", "line": line, "t": 1000.25}, {"event": "wrapper_start", "t": 980.0}, 445.7]

    def test_stamp(self):
        self.assertEqual(rv.compute("stamp:rd", self._stamp()), "466")
        with self.assertRaises(rv.VerifyError):
            rv.compute("stamp:pc", self._stamp())
        with self.assertRaises(rv.VerifyError):
            rv.compute("stamp:rd", self._stamp(verdict="violated"))
        with self.assertRaises(rv.VerifyError):
            rv.compute("stamp:rd", [self._stamp()[1], self._stamp()[0], 1.0])

    def _session(self, status="proven"):
        man = {"created_utc": "2026-12-08T09:40:42.500000+00:00", "queue_seconds": 0.5}
        start = 1796722843.0  # 2026-12-08T09:40:43Z
        pr = {"event": "property", "property": "<embedded>::testbench.checker_inst.o_pc_wdata_match",
              "status": status}
        det = {"event": "cf_determined", "property": pr["property"], "status": "proven",
               "epoch_ms": str(int((start + 74.16) * 1000))}
        return pr, man, det

    def test_bhs2_and_bhsplus2(self):
        pr, man, det = self._session()
        cred = {"pc": {"stage": "final-shared", "t": 1263.99}}
        self.assertEqual(rv.compute("bhs2:600:cred:pc", [cred, pr, man, det]), "674")
        self.assertEqual(rv.compute("bhs2:600:stamp:rd", self._stamp()), "466")
        self.assertEqual(rv.compute("bhs2:450:cred:pc", [cred, self._session("undetermined")[0], man]), D)
        self.assertEqual(rv.compute("bhs2:450:cred:rd", [cred, dict(pr, property="x.o_rd_wdata_match"), man,
                                                          dict(det, property="x.o_rd_wdata_match")]), "524")
        self.assertEqual(rv.compute("bhsplus2:cred:pc", [cred, {"pc": {"credited": True, "case_s": 686.72}}]), "687")
        self.assertEqual(rv.compute("bhsplus2:stamp:rd", self._stamp()), "466")

    def test_pool_phase_and_replay(self):
        pr, man, det = self._session()
        mk = {"event": "cf_mark", "mark": "prove_start", "epoch_ms": str(int((1796722843.0 + 73.75) * 1000))}
        self.assertEqual(rv.compute("pool_phase", [man, mk]), "73.8")
        ss = {"event": "cf_mark", "mark": "script_start", "epoch_ms": "1796856005335"}
        de = {"event": "cf_determined", "property": "a.o_rd_wdata_match", "status": "proven", "epoch_ms": "1796856062890"}
        p = {"event": "property", "property": "a.o_rd_wdata_match", "status": "proven"}
        self.assertEqual(rv.compute("replay_ev:RD", [p, ss, de]), "57.6")  # 57.555 s, rounded once
        de2 = dict(de, epoch_ms=str(1796856005335 + 45052))
        self.assertEqual(rv.compute("replay_ev:RD", [p, ss, de2]), "45.1")  # 45.052 s (stored 45.05 shows 45.0)
        mk2 = dict(mk, epoch_ms=str(int(round((1796722843.0 + 75.3533) * 1000))))
        self.assertEqual(rv.compute("pool_phase", [man, mk2]), "75.4")  # stored 75.35 shows 75.3
        self.assertEqual(rv.compute("replay_ev:RD", [dict(p, status="undetermined")]), "not proved in 300 s")
        self.assertEqual(rv.compute("join_key:candidate_id", [[{"candidate_id": "h_a"}, {"candidate_id": "h_b"}]]),
                         "h_a, h_b")

    def test_misc(self):
        c = rv.compute
        self.assertEqual(c("diff", [10586700.5, 10586500.0]), "201")
        self.assertEqual(c("len", [[1, 2, 3]]), "3")
        self.assertEqual(c("count_eq:proved_local", [{"a": {"verdict": "proved_local"}, "b": {"verdict": "x"}}]), "1")
        self.assertEqual(c("len_with:helper", [[{"helper": {}}, {"helper": {"a": 1}}, {}]]), "1")
        self.assertEqual(c("replay", [{"proved": True, "session_s": 60.94}]), "60.9")
        self.assertEqual(c("replay", [{"proved": False}]), "not proved in 300 s")
        self.assertEqual(c("fate", [None]), "rejected before proof")
        self.assertEqual(c("fate", ["pending_global"]), "still unproved at 60 s")
        self.assertEqual(c("low2", ["0001000010"]), "10")
        self.assertEqual(c("pool_t", ["sw/h_x@340.1"]), "340.1")
        self.assertEqual(c("final_start", [{"launched": False, "reason": "natural_completion_learning"}]),
                         "none (natural_completion_learning)")
        self.assertEqual(c("final_start", [{"launched": True, "dispatch_offset": 763.79}]), "764")
        self.assertEqual(c("dispatch_or_none", [None]), "none")
        self.assertEqual(c("listing_sec", [D]), D)
        self.assertEqual(c("listing_sec", ["668"]), "668")
        self.assertEqual(c("cex_incomplete", [{"label": "abstract_cex_unresolved"}, {"credited": True}]),
                         "not complete (false cex)")
        with self.assertRaises(rv.VerifyError):
            c("cex_incomplete", [{"credited": True}, {"credited": True}])
        with self.assertRaises(rv.VerifyError):
            c("no_such_formula", [1])


class TestReaderAndRoundTrip(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = self.tmp.name
        with open(os.path.join(r, "a.json"), "w") as f:
            json.dump({"runs": [{"id": "x", "v": 1.4}, {"id": "y", "v": 2.6}], "k/s": {"n": None}}, f)
        with open(os.path.join(r, "g.jsonl"), "w") as f:
            f.write(json.dumps({"event": "step_start"}) + "\n\n" + json.dumps({"monotonic": 300.6, "t0": 100.0}) + "\n")
        with open(os.path.join(r, "c.out"), "w") as f:
            f.write("noise before\n" + json.dumps({"verdict": "proved_global"}))
        with open(os.path.join(r, "l.txt"), "w") as f:
            f.write("unit a b\nadd-31   2/2   x  y  |  489  668  yes\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_reader(self):
        r = self.tmp.name
        self.assertEqual(rv.read_field(r, "a.json", "/runs/[id=y]/v"), 2.6)
        self.assertIsNone(rv.read_field(r, "a.json", "/k~1s/n"))
        self.assertEqual(rv.read_field(r, "g.jsonl", "line:3/monotonic"), 300.6)
        self.assertEqual(rv.read_field(r, "c.out", "/verdict"), "proved_global")
        self.assertEqual(rv.read_field(r, "l.txt", "unit:add-31#7"), "668")
        with self.assertRaises(rv.VerifyError):
            rv.read_field(r, "a.json", "/runs/[id=z]/v")
        with self.assertRaises(rv.VerifyError):
            rv.read_field(r, "missing.json", "/a")

    def _rows(self, value):
        return [{"table": "T", "column": "c", "instruction": "add", "quantity": "RD", "draw_id": "1", "value": value,
                 "file": "g.jsonl", "field": "line:3/monotonic", "operands": "g.jsonl#line:3/t0", "formula": "diff"}]

    def test_round_trip_detects_difference(self):
        rv._cache.clear()
        n, bad = rv.verify_rows(self._rows("201"), self.tmp.name)
        self.assertEqual((n, bad), (1, []))
        rv._cache.clear()
        n, bad = rv.verify_rows(self._rows("200"), self.tmp.name)
        self.assertEqual(len(bad), 1)
        self.assertIn("'200'", bad[0])

    def test_book_refuses_missing_file(self):
        b = rb.Book(self.tmp.name)
        with self.assertRaises(rb.BookError):
            b.add("T", "c", "add", "RD", 1, 1, "1", "proved", os.path.join(self.tmp.name, "nope.json"), "/a", "sec")

    def test_guard_rule(self):
        p = os.path.join(self.tmp.name, "guard.jsonl")
        ev = [{"event": "step_start", "seq": 1}, {"event": "step_end", "seq": 1, "monotonic": 50.0, "t0": 0.0},
              {"event": "turn_start", "kind": "contract"}, {"event": "step_start", "seq": 2},
              {"event": "step_end", "seq": 2, "monotonic": 140.4, "t0": 0.0}, {"event": "turn_start", "kind": "helper"}]
        with open(p, "w") as f:
            f.write("\n".join(json.dumps(e) for e in ev) + "\n")
        ln, e = rb.Book(self.tmp.name).guard_complete(p)
        self.assertEqual((ln, e["seq"]), (5, 2))
        ev[5]["kind"] = "contract"
        ev.append({"event": "step_end", "seq": 3, "monotonic": 9.0, "t0": 0.0})
        with open(p, "w") as f:
            f.write("\n".join(json.dumps(e) for e in ev) + "\n")
        ln, e = rb.Book(self.tmp.name).guard_complete(p)
        self.assertEqual(e["seq"], 3)

    def _guard_rounds(self, ev):
        p = os.path.join(self.tmp.name, "rounds.jsonl")
        with open(p, "w") as f:
            f.write("\n".join(json.dumps(e) for e in ev) + "\n\n")
        return p

    def test_contract_rounds(self):
        ev = [{"event": "step_start", "seq": 1}, {"event": "step_end", "seq": 1, "monotonic": 50.0, "t0": 0.0},
              {"event": "turn_start", "kind": "contract"}, {"event": "turn_end", "kind": "contract"},
              {"event": "step_start", "seq": 2}, {"event": "step_end", "seq": 2, "monotonic": 90.0, "t0": 0.0},
              {"event": "turn_start", "kind": "contract"}, {"event": "step_start", "seq": 3},
              {"event": "step_end", "seq": 3, "monotonic": 140.4, "t0": 0.0}, {"event": "turn_start", "kind": "helper"}]
        p = self._guard_rounds(ev)
        self.assertEqual(len(rv.read_field(self.tmp.name, "rounds.jsonl", "lines:all")), len(ev))
        self.assertEqual(rv.compute("count_contract_rounds", [rv.read_field(self.tmp.name, "rounds.jsonl",
                                                                            "lines:all")]), "2")
        self.assertEqual(rv.compute("count_contract_rounds", [[]]), "0")
        with self.assertRaises(rv.VerifyError):
            rv.compute("count_contract_rounds", [{"event": "turn_start"}])
        b = rb.Book(self.tmp.name)
        self.assertEqual(b.contract_rounds("B", "c", "add", 1, "x", p), "2")
        row = b.rows[-1]
        self.assertEqual((row["field"], row["formula"], row["file"]), ("lines:all", "count_contract_rounds",
                                                                         "rounds.jsonl"))
        rv._cache.clear()
        self.assertEqual(rv.verify_rows([row], self.tmp.name), (1, []))
        rv._cache.clear()
        self.assertEqual(len(rv.verify_rows([dict(row, value="3")], self.tmp.name)[1]), 1)
        # a contract turn_start that does not follow a step_end: the two counts differ, the builder refuses
        p = self._guard_rounds(ev + [{"event": "step_start", "seq": 4}, {"event": "turn_start", "kind": "contract"}])
        with self.assertRaises(rb.BookError):
            rb.Book(self.tmp.name).contract_rounds("B", "c", "add", 1, "x", p)

    def test_csv_round_trip_of_writer(self):
        rows = [{k: "x" for k in rb.CSV_FIELDS}]
        rows[0]["value"] = "1,258"
        back = list(csv.DictReader(io.StringIO(rb.write_csv(rows))))
        self.assertEqual(back[0]["value"], "1,258")


class TestMakeTablesShownSeconds(unittest.TestCase):
    """make_tables.py: BC / M1 seconds from fresh.json and B0 seconds from b0.json, rounded once."""

    def setUp(self):
        import make_tables as mt
        self.mt = mt
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _fresh(self, cid, rd, pc):
        d = os.path.join(self.tmp.name, "stage-4/cells", cid)
        os.makedirs(d)
        cr = {}
        for p, v in (("rd", rd), ("pc", pc)):
            cr[p] = {"credited": True, "offset_seconds": v} if v is not None else {"credited": False}
        with open(os.path.join(d, "fresh.json"), "w") as f:
            json.dump({"credit": cr}, f)

    def _b0(self, ins, d, rd, pc):
        p = os.path.join(self.tmp.name, "stage-4/b0-1800-d%d/serv_insn_%s/b0.json" % (d, ins))
        os.makedirs(os.path.dirname(p))
        tg = {}
        for q, v in (("rd", rd), ("pc", pc)):
            tg[self.mt.B0_TARGET % q] = ({"label": "proven", "determined_seconds_from_anchor": v} if v is not None
                                         else {"label": "undetermined", "determined_seconds_from_anchor": None})
        with open(p, "w") as f:
            json.dump({"classification": {"targets": tg}}, f)

    def _all(self, bc_jalr_41=(None, 589.484), sb_41=(7.458, None)):
        mt = self.mt
        for m in ("bc", "m1r"):
            for d in mt.STAGE4_DRAWS:
                for i in mt.INSTRUCTIONS:
                    v = bc_jalr_41 if (m, d, i) == ("bc", 41, "jalr") else (None, None)
                    self._fresh("a8-%s-%s-%d" % (m, i, d), *v)
        for d in mt.STAGE4_DRAWS:
            for i in mt.INSTRUCTIONS:
                self._b0(i, d, *(sb_41 if (d, i) == (41, "sb") else (None, None)))

    def _stage4(self, rd, pc):
        e = lambda: {"status": "valid", "rd": None, "pc": None, "problems": []}  # noqa: E731
        s4 = {m: {d: {i: e() for i in self.mt.INSTRUCTIONS} for d in self.mt.STAGE4_DRAWS}
              for m in self.mt.STAGE4_METHODS}
        s4["BC"][41]["jalr"].update({"rd": rd, "pc": pc})
        s4["B0"][41]["sb"].update({"rd": 7.5})
        return s4

    def test_rounded_once(self):
        mt = self.mt
        self._all()
        shown = mt.stage4_shown(self.tmp.name, self._stage4(None, 589.5))
        self.assertEqual(mt.fmt_sec(shown[("BC", 41, "jalr", "pc")]), "589")
        self.assertEqual(mt.fmt_sec(shown[("B0", 41, "sb", "rd")]), "7")

    def test_own_record_disagreeing_with_check_refuses(self):
        self._all(bc_jalr_41=(100.0, 589.484))
        with self.assertRaises(self.mt.RecordError):
            self.mt.stage4_shown(self.tmp.name, self._stage4(None, 589.5))

    def test_b0_disagreeing_with_check_refuses(self):
        self._all(sb_41=(7.61, None))
        with self.assertRaises(self.mt.RecordError):
            self.mt.stage4_shown(self.tmp.name, self._stage4(None, 589.5))


class TestRepoLayout(unittest.TestCase):
    def test_transform(self):
        import make_tables as mt
        src = ("Sources (relative to `all8-rerun-2026-12-07/`): `stage-2/pools/x.json`.\n"
               "- Source: `stage-5/checks/s5-results.json`; `boundary-rfram-2026-12-01/stage-x/cells/`; "
               "Table 6 of report-2026-12-03: agree; see (`report-2026-12-03/`), `REPORT.template.md`.\n"
               "added on December 8, `oldgap-2026-12-08/RESULTS.md`).")
        out = mt.to_repo_layout(src, "t")
        self.assertIn("relative to `experiments/all8-rerun-2026-12-07/`): `stage-2/pools/x.json`", out)
        self.assertIn("`experiments/all8-rerun-2026-12-07/stage-5/checks/s5-results.json`", out)
        self.assertIn("`experiments/boundary-rfram-2026-12-01/stage-x/cells/`", out)
        self.assertIn("Table 6 of the December 3 report (`report/REPORT.md`): agree", out)
        self.assertIn("see (`report/REPORT.md`), `tools/REPORT.template.md`", out)
        self.assertIn("added on December 8).", out)
        self.assertEqual(mt.to_repo_layout(out, "t"), out)
        with self.assertRaises(mt.RecordError):
            mt.to_repo_layout("see /home/x", "t")


@unittest.skipUnless(HAVE_RECORDS, "local records not present")
class TestOnRecords(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = rb.Book(W).build()

    def test_every_row_round_trips(self):
        rows = list(csv.DictReader(io.StringIO(rb.write_csv(self.book.rows))))
        n, bad = rv.verify_rows(rows, W)
        self.assertEqual(bad, [])
        self.assertEqual(n, len(rows))

    def test_cited_paths_exist(self):
        for r in self.book.rows:
            self.assertTrue(os.path.isfile(os.path.join(W, r["file"])), r["file"])
            for op in filter(None, r["operands"].split(" | ")):
                self.assertTrue(os.path.isfile(os.path.join(W, op.split("#")[0])), op)

    def test_every_row_cites_an_original(self):
        self.assertEqual([r for r in self.book.rows if r["source"] != "original" or r["not_local"]], [])

    def test_no_row_cites_a_generated_table(self):
        for r in self.book.rows:
            self.assertFalse(r["file"].startswith("report-all8-2026-12-07/"), r["file"])
            self.assertFalse(r["file"].endswith(".md"), r["file"])

    def test_shape(self):
        a = [r for r in self.book.rows if r["table"] == "A"]
        self.assertEqual(len(a), 18 * 6 * 3)
        self.assertEqual(len([r for r in self.book.rows if r["table"] == "E" and r["quantity"] in ("RD", "PC")]),
                         18 * 4 * 3)
        self.assertEqual(len({r["draw_id"] for r in self.book.rows if r["table"] == "D"}), 29)
        self.assertEqual(len({r["draw_id"] for r in self.book.rows if r["table"] == "C"
                              and r["column"].endswith("cap 4") and r["quantity"] == "rounds used"}), 13)

    def test_m2_follows_classification(self):
        forks = {"sw-22", "bge-22", "slt-23"}
        for r in self.book.rows:
            if r["table"] == "A" and r["column"] == "M2":
                unit = "%s-%s" % (r["instruction"], r["draw_id"])
                if unit not in forks:
                    self.assertEqual(r["status"], "same run as BH", unit)

    def test_conditional_finals_use_the_stamp(self):
        got = {r["column"]: r for r in self.book.rows if r["table"] == "A" and r["instruction"] == "slt"
               and r["draw_id"] == "23" and r["quantity"] == "PC"}
        self.assertEqual((got["BH"]["value"], got["M2"]["value"]), ("465", "461"))
        self.assertEqual(got["BH"]["formula"], "stamp:pc")
        self.assertEqual([k for k, _ in self.book.cfinal], ["M2 sw-22 PC", "BH slt-23 PC", "M2 slt-23 PC"])

    def test_crosscheck_against_existing_tables(self):
        seen = {}
        diffs = rb.crosscheck(self.book, TABLES, seen)
        self.assertEqual(sorted(diffs), EXPECTED_DIFFS)
        # cells (or rows) compared per existing table: every row of each table was parsed
        self.assertEqual(seen, {"rq1-table1.md": 18 * 5, "rq4-draws-22-24.md": 18 * 4, "rq4-cut.md": 27 * 6,
                                "rq2-cap4.md": 13, "rq5-m1-rounds.md": 4 * 5 * 2 * 2, "rq5-replay.md": 8 + 7})


if __name__ == "__main__":
    unittest.main()
