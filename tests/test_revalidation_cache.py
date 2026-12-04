"""Offline tests for the per-process revalidation memo in civ.serv_hierarchy_native.

No Jasper, no model. The memoized functions below are stand-ins that read files the
way the revalidators do; the real revalidators are covered in test_serv_hierarchy.
"""

import json
from pathlib import Path
import tempfile
import unittest

from civ import serv_global, serv_hierarchy_native as native


class RevalidationMemo(unittest.TestCase):
    def setUp(self):
        native.clear_revalidation_cache()
        self.addCleanup(native.clear_revalidation_cache)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.job, self.ws = root / "job", root / "ws"
        self.phase = self.job / "phases" / "consumer-000000000001"
        self.inner = self.job / "phases" / "provider-000000000002"
        for directory in (self.phase, self.inner, self.ws):
            directory.mkdir(parents=True)
        (self.phase / "record.json").write_text(json.dumps({"phase": "consumer", "n": 1}))
        (self.phase / "script.tcl").write_text("prove\n")
        (self.inner / "record.json").write_text(json.dumps({"phase": "provider"}))
        (self.inner / "run.txt").write_text("proven\n")
        self.calls = {"outer": 0, "inner": 0}
        self.refuse = False

        @native.memoized_revalidation(native._phase_key)
        def inner(job, phase_dir, workspace):
            self.calls["inner"] += 1
            return {"verdict": (Path(phase_dir) / "run.txt").read_text().strip()}

        @native.memoized_revalidation(native._phase_key)
        def outer(job, phase_dir, workspace):
            self.calls["outer"] += 1
            if self.refuse:
                raise native.Refused("refused on purpose")
            record = json.loads((Path(phase_dir) / "record.json").read_bytes())
            return {"record": record, "script": (Path(phase_dir) / "script.tcl").read_text(),
                    "inner": inner(job, self.inner, workspace), "rows": [[1, 2]]}

        self.outer, self.inner_fn = outer, inner

    def call(self):
        return self.outer(self.job, self.phase, self.ws)

    def test_hit_returns_an_equal_deep_copy(self):
        first, second = self.call(), self.call()
        self.assertEqual(first, second)
        self.assertIsNot(first, second)
        self.assertIsNot(first["rows"][0], second["rows"][0])
        self.assertEqual(self.calls, {"outer": 1, "inner": 1})

    def test_mutating_a_returned_value_does_not_poison_the_cache(self):
        first = self.call()
        expected = json.loads(json.dumps(first))
        first["rows"][0].append(3)
        first["record"]["n"] = 99
        second = self.call()
        second["inner"]["verdict"] = "forged"
        self.assertEqual(self.call(), expected)
        self.assertEqual(self.calls["outer"], 1)

    def test_changed_record_json_is_a_miss(self):
        self.call()
        (self.phase / "record.json").write_text(json.dumps({"phase": "consumer", "n": 2}))
        self.assertEqual(self.call()["record"]["n"], 2)
        self.assertEqual(self.calls["outer"], 2)

    def test_changed_file_read_by_the_call_is_a_miss(self):
        self.call()
        (self.phase / "script.tcl").write_text("prove -all\n")
        self.assertEqual(self.call()["script"], "prove -all\n")
        self.assertEqual(self.calls["outer"], 2)

    def test_changed_file_read_by_a_nested_call_is_a_miss_for_both(self):
        self.call()
        (self.inner / "run.txt").write_text("cex\n")
        self.assertEqual(self.call()["inner"], {"verdict": "cex"})
        self.assertEqual(self.calls, {"outer": 2, "inner": 2})

    def test_a_nested_hit_still_binds_the_outer_call_to_its_reads(self):
        self.inner_fn(self.job, self.inner, self.ws)       # cached before the outer call
        self.call()
        self.assertEqual(self.calls, {"outer": 1, "inner": 1})
        (self.inner / "run.txt").write_text("cex\n")
        self.assertEqual(self.call()["inner"], {"verdict": "cex"})
        self.assertEqual(self.calls, {"outer": 2, "inner": 2})

    def test_refusals_are_never_cached(self):
        self.refuse = True
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "refused on purpose"):
                self.call()
        self.assertEqual(self.calls["outer"], 2)
        self.refuse = False
        self.call()
        self.refuse = True
        self.call()                                     # a cached success stays a success while unchanged
        (self.phase / "script.tcl").write_text("changed\n")
        with self.assertRaisesRegex(ValueError, "refused on purpose"):
            self.call()

    def test_a_missing_record_is_not_memoized(self):
        (self.phase / "record.json").unlink()
        for _ in range(2):
            with self.assertRaises(OSError):
                self.call()
        self.assertEqual(self.calls["outer"], 2)

    def test_a_listed_directory_that_changes_is_a_miss(self):
        @native.memoized_revalidation(native._phase_key)
        def listing(job, phase_dir, workspace):
            self.calls["outer"] += 1
            return sorted(p.name for p in Path(phase_dir).iterdir())

        listing(self.job, self.phase, self.ws)
        listing(self.job, self.phase, self.ws)
        self.assertEqual(self.calls["outer"], 1)
        (self.phase / "extra.json").write_text("{}")
        self.assertIn("extra.json", listing(self.job, self.phase, self.ws))
        self.assertEqual(self.calls["outer"], 2)

    def test_clear_forgets_every_entry(self):
        self.call()
        native.clear_revalidation_cache()
        self.call()
        self.assertEqual(self.calls, {"outer": 2, "inner": 2})

    def test_the_revalidators_are_memoized(self):
        for name in ("revalidate_blocking", "revalidate_consumer", "revalidate_replay"):
            self.assertTrue(hasattr(getattr(native, name), "__wrapped__"), name)
        self.assertTrue(hasattr(serv_global.revalidate_helper, "__wrapped__"))


if __name__ == "__main__":
    unittest.main()
