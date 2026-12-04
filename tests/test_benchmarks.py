"""Reproducibility check for the SERV import, with a local pinned checkout."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from civ.experiments import Case


CASE = Path(__file__).resolve().parents[1] / "benchmarks/pilot/serv_insn_add"


class ServPreparationTest(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("CIV_CILL_EXP"), "set CIV_CILL_EXP to a CIll Git checkout")
    def test_reproducible_and_preserves_checker(self):
        reference = Path(os.environ["CIV_CILL_EXP"]).resolve()
        commit = json.loads((CASE / "manifest.json").read_text())["cill_exp"]["commit"]
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "one"
            second = Path(directory) / "two"
            for output in (first, second):
                subprocess.run(
                    [
                        sys.executable, str(CASE / "prepare.py"),
                        "--cill-exp", str(reference),
                        "--output", str(output),
                    ],
                    check=True,
                )

            hashes = json.loads((first / "prepared.json").read_text())["sha256"]
            self.assertEqual((first / "prepared.json").read_bytes(),
                             (second / "prepared.json").read_bytes())
            self.assertEqual(
                set(hashes) | {"case.json", "prepared.json"}, {p.name for p in first.iterdir()}
            )
            self.assertEqual((first / "case.json").read_bytes(), (second / "case.json").read_bytes())
            case = Case.load(first / "case.json")
            case.verify_inputs()
            self.assertEqual(case.settings.prove_limit_seconds, 60)
            self.assertEqual(case.settings.watchdog_seconds, 120)
            self.assertEqual(case.settings.engine_jobs, 2)
            self.assertEqual(dict(case.inputs), hashes)
            for name, expected in hashes.items():
                self.assertEqual(hashlib.sha256((first / name).read_bytes()).hexdigest(), expected)

            checker = subprocess.check_output(
                ["git", "-C", str(reference), "show", f"{commit}:riscv-formal/rvfi_insn_check.sv"]
            )
            self.assertEqual(
                (first / "rvfi_insn_check.sv").read_bytes(),
                checker.replace(b"`default_nettype none", b"`default_nettype wire", 1),
            )

            prepare_again = subprocess.run(
                [
                    sys.executable, str(CASE / "prepare.py"),
                    "--cill-exp", str(reference),
                    "--output", str(first),
                ],
                capture_output=True,
            )
            self.assertNotEqual(prepare_again.returncode, 0)
            self.assertEqual((first / "prepared.json").read_bytes(),
                             (second / "prepared.json").read_bytes())
