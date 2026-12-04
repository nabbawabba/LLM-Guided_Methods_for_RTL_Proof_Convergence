"""The optional-evidence fallback never raises, whatever the checkout depth."""

from pathlib import Path
import unittest

from optional_paths import ABSENT, beside


class Beside(unittest.TestCase):
    def test_deep_checkout_keeps_the_shared_layout(self):
        self.assertEqual(beside("/w/x/y/repo", 2, "evidence", "a"), Path("/w/evidence/a"))

    def test_shallow_checkout_gives_an_absent_path(self):
        for anchor, levels in (("/repo", 2), ("/tmp/repo", 2), ("/tmp/repo", 3)):
            with self.subTest(anchor=anchor, levels=levels):
                found = beside(anchor, levels, "flow-blocking-2026-11-23")
                self.assertEqual(found, Path(anchor) / ABSENT / "flow-blocking-2026-11-23")
                self.assertFalse(found.exists())


if __name__ == "__main__":
    unittest.main()
