#!/usr/bin/env python3
"""Tests for paper_data.py (stdlib only; synthetic data, plus one run on the real index when it is present)."""

import csv
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paper_data as pd  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
INDEX = os.path.join(HERE, "..", "raw", "raw-index.csv")
HAVE_INDEX = os.path.isfile(INDEX) and os.path.isdir(os.path.join(REPO, "experiments", "all8-rerun-2026-12-07"))

FIELDS = ["table", "column", "instruction", "quantity", "draw_shown", "draw_id", "value", "status", "source", "file",
          "field", "operands", "formula", "not_local", "note"]


def row(**kw):
    r = dict.fromkeys(FIELDS, "")
    r.update(kw)
    return r


class TestPrefix(unittest.TestCase):
    def test_plain_path(self):
        self.assertEqual(pd.prefix_paths("all8-rerun-2026-12-07/stage-4/x.json"),
                         "experiments/all8-rerun-2026-12-07/stage-4/x.json")

    def test_no_double_prefix(self):
        s = "experiments/all8-rerun-2026-12-07/stage-4/x.json"
        self.assertEqual(pd.prefix_paths(s), s)
        self.assertEqual(pd.prefix_paths(pd.prefix_paths("boundary-rfram-2026-12-01/a")),
                         "experiments/boundary-rfram-2026-12-01/a")

    def test_operands_with_fragments(self):
        ops = ("all8-rerun-2026-12-07/a/s.jsonl#line:1 | all8-rerun-2026-12-07/b/cell.json#/branches/x/dispatch_t"
               " | boundary-rfram-2026-12-01/stage-x/c.json#/credit/pc")
        self.assertEqual(pd.prefix_paths(ops),
                         "experiments/all8-rerun-2026-12-07/a/s.jsonl#line:1 | experiments/all8-rerun-2026-12-07/b/"
                         "cell.json#/branches/x/dispatch_t | experiments/boundary-rfram-2026-12-01/stage-x/c.json"
                         "#/credit/pc")
        r = row(file="all8-rerun-2026-12-07/a/s.jsonl", operands=ops)
        self.assertEqual(pd.row_paths(r), ["experiments/all8-rerun-2026-12-07/a/s.jsonl",
                                           "experiments/all8-rerun-2026-12-07/b/cell.json",
                                           "experiments/boundary-rfram-2026-12-01/stage-x/c.json"])

    def test_text_untouched(self):
        for s in ("own BH time if <= 600, else 600 + session seconds", "credited stage retry",
                  "/audits/B-35-wo2/valid", "xall8-rerun-2026-12-07/a", "N/all8-rerun-2026-12-07/a", ""):
            self.assertEqual(pd.prefix_paths(s), s)
        note = "validity from all8-rerun-2026-12-07/stage-5/checks/s5-results.json /audits/B-35-wo2/valid"
        self.assertEqual(pd.prefix_paths(note), "validity from experiments/all8-rerun-2026-12-07/stage-5/checks/"
                                                "s5-results.json /audits/B-35-wo2/valid")
        self.assertEqual(pd.paths_in(pd.prefix_paths(note)),
                         ["experiments/all8-rerun-2026-12-07/stage-5/checks/s5-results.json"])


class TestSelection(unittest.TestCase):
    def rows(self):
        return [
            row(table="A", column="B0", instruction="add", quantity="RD", draw_id="41", value="—"),
            row(table="C", column="M1 cap 2", instruction="add", quantity="RD", draw_id="ri-m1r-add-2"),
            row(table="C", column="M1 cap 4", instruction="add", quantity="RD", draw_id="rw-m1r-add-1"),
            row(table="C", column="BH cap 4", instruction="add", quantity="RD", draw_id="31"),
            row(table="D", column="replay", instruction="bge", quantity="RD", draw_id="A-31-align"),
            row(table="D", column="replay", instruction="bge", quantity="RD", draw_id="A-31-own"),
            row(table="E", column="BH-S T = 450", instruction="add", quantity="RD", draw_id="22"),
            row(table="E", column="pool size T = 450", quantity="pool size", draw_id="22"),
            row(table="E", column="pool re-proof T = 450", instruction="add", quantity="pool_phase_s", draw_id="22"),
            row(table="E", column="BH-S T = 600", instruction="add", quantity="RD", draw_id="22"),
            row(table="F", column="unit", instruction="add", quantity="route", draw_id="22"),
            row(table="F", column="helper", instruction="add", quantity="fate h_x", draw_id="22"),
            row(table="F", column="CTI a: BH alone", instruction="bge", quantity="round 1 candidates", draw_id="22"),
        ]

    def test_exclusions(self):
        items = pd.select(self.rows())
        self.assertEqual([len(items[k]) for k in range(1, 9)], [1, 1, 1, 0, 1, 1, 1, 1])
        self.assertEqual(items[6][0]["draw_id"], "A-31-own")
        self.assertEqual(items[7][0]["column"], "BH-S T = 600")
        flat = [r for k in items for r in items[k]]
        self.assertFalse(any("T = 450" in r["column"] or r["column"].startswith("M1 cap") or
                             r["draw_id"].endswith("-align") for r in flat))

    def test_expected_count(self):
        exp = {k: 0 for k in range(1, 9)}
        with self.assertRaises(pd.PaperDataError):
            pd.select(self.rows(), exp)

    def test_duplicate(self):
        rs = self.rows() + [self.rows()[0]]
        with self.assertRaisesRegex(pd.PaperDataError, "duplicated"):
            pd.select(rs)

    def test_missing_required_row(self):
        R = pd.Rows([row(table="B", column="Cut 2 contract learning run", instruction="add",
                         draw_id="rx-bc-add-rcasf-n10-1", quantity="contract complete at", value="1,305")])
        with self.assertRaisesRegex(pd.PaperDataError, "missing index row: .*contract rounds"):
            R.one(column="Cut 2 contract learning run", instruction="add", draw_id="rx-bc-add-rcasf-n10-1",
                  quantity="contract rounds")


class TestHelpers(unittest.TestCase):
    def test_proved_count(self):
        self.assertEqual(pd.proved_count(["—", "594", "1,357", "not proved in 300 s", "false cex", "34.7", ""]), 3)

    def test_median(self):
        self.assertEqual(pd.median(["6.4", "6.3", "7.1"]), ("6.4", 3, ["6.4"]))
        self.assertEqual(pd.median(["6.4", "6.3"]), ("6.35", 2, ["6.3", "6.4"]))
        self.assertEqual(pd.median(["1,200", "800"]), ("1000", 2, ["800", "1,200"]))
        self.assertEqual(pd.median(["0.50", "0.02", "0.30", "9"]), ("0.40", 4, ["0.30", "0.50"]))
        self.assertEqual(pd.median_label("call wall s", pd.median(["6.4", "6.3", "7.1"])),
                         "Median call wall s (n = 3)")
        self.assertEqual(pd.median_label("call wall s", pd.median(["6.4", "6.3"])),
                         "Median call wall s (n = 2; mean of the two middle values 6.3 and 6.4)")
        with self.assertRaises(pd.PaperDataError):
            pd.median([])

    def test_helper_table_rounds(self):
        cell = "all8-rerun-2026-12-07/x/cell.json"
        rs = [row(instruction="add", draw_id="22", quantity="fate h_a", value="proved", file=cell,
                  field="/b2/batch1/direct/h_a"),
              row(instruction="add", draw_id="22", quantity="call wall s h_a", value="6.4", file=cell,
                  field="/stages/h-proof-h_a/call/elapsed_seconds_including_queue"),
              row(instruction="add", draw_id="22", quantity="fate h_b", value="still unproved at 60 s", file=cell,
                  field="/b2/child/direct/h_b"),
              row(instruction="add", draw_id="22", quantity="Jasper s h_b", value="48.30",
                  file="all8-rerun-2026-12-07/x/calls/047-child-h-proof-h_b.out", field="/native_events/0/time")]
        t = pd.helper_table(rs)
        self.assertEqual([(u, r, h) for u, r, h, _ in t], [("add-22", 1, "h_a"), ("add-22", 2, "h_b")])
        n, counts, wall, jas = pd.helper_summary(t)
        self.assertEqual((n, counts), (2, [("proved", 1), ("still unproved at 60 s", 1)]))
        self.assertEqual((wall, jas), (("6.4", 1, ["6.4"]), ("48.30", 1, ["48.30"])))


@unittest.skipUnless(HAVE_INDEX, "repository index or records not present")
class TestOnIndex(unittest.TestCase):
    def test_deterministic_and_resolved(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "report", "paper-data")
            a = pd.build(INDEX, out, REPO, "STAMP")[1]
            b = pd.build(INDEX, out, REPO, "STAMP")[1]
            self.assertEqual(a, b)
            self.assertEqual(sorted(a), sorted(pd.FILES + [pd.INDEX_FILE]))
            rd = csv.DictReader(io.StringIO(a[pd.INDEX_FILE]))
            rows = list(rd)
            self.assertEqual(len(rows), sum(pd.EXPECTED.values()))
            self.assertTrue(all(r["file"].startswith("experiments/") for r in rows))
            self.assertFalse(any("experiments/experiments/" in r["operands"] + r["note"] for r in rows))
            for name in pd.FILES:
                self.assertTrue(a[name].endswith("at STAMP.\n"))

    def test_refuses_without_contract_rounds(self):
        with open(INDEX, newline="", encoding="utf-8") as f:
            rd = csv.DictReader(f)
            fields, rows = rd.fieldnames, [r for r in rd if r["quantity"] != "contract rounds"]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "raw-index.csv")
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
                w.writeheader()
                w.writerows(rows)
            with self.assertRaisesRegex(pd.PaperDataError, "missing index row: .*contract rounds"):
                pd.build(path, os.path.join(tmp, "out"), REPO, "STAMP")


if __name__ == "__main__":
    unittest.main()
