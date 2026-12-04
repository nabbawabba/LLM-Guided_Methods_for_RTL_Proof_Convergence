import tempfile
import unittest
from pathlib import Path

from civ.contracts import (
    Sample,
    projection_sequence,
    read_witness,
    replay_outcome,
    replay_sequence,
)


VCD = """$scope module local_cut $end
$var wire 1 a clk $end
$var wire 1 b rst $end
$var wire 1 c tag $end
$var wire 1 d left $end
$var wire 1 e right $end
$var wire 1 f history $end
$upscope $end
$enddefinitions $end
#0
1a
0b
0c
1d
0e
0f
#5
0a
#10
1a
1c
1f
#15
0a
#20
"""


class ContractReplayTests(unittest.TestCase):
    def witness(self, contents, target="P_EQ", length=2):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "witness.vcd"
            path.write_text(contents, encoding="utf-8")
            return read_witness(path, target, length)

    def test_prefix_and_failure_are_constrained(self):
        samples = self.witness(VCD)
        self.assertEqual(samples, (Sample(0, 1, 0, 0), Sample(1, 1, 0, 1)))
        sequence = replay_sequence("P_EQ", samples)
        self.assertEqual(
            sequence,
            "(!rst && first_sample && tag == 1'b0 && left == 1'b1 && right == 1'b0"
            " && history == 1'b0 && !check_targets.bad_eq) ##1 "
            "(!rst && !first_sample && tag == 1'b1 && left == 1'b1 && right == 1'b0"
            " && history == 1'b1 && check_targets.bad_eq)",
        )

    def test_partial_waveforms_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "concrete"):
            self.witness(VCD.replace("0e", "xe"))
        with self.assertRaisesRegex(ValueError, "found 2"):
            self.witness(VCD, length=3)
        with self.assertRaisesRegex(ValueError, "first fail"):
            self.witness(VCD, "P_NO_BOTH")

    def test_projection_is_a_diagnostic_not_a_failure_query(self):
        samples = self.witness(VCD)
        self.assertEqual(
            projection_sequence("left", samples),
            "(!rst && first_sample && left == 1'b1) ##1 "
            "(!rst && !first_sample && left == 1'b1)",
        )

    def test_only_an_explicit_unreachable_cover_is_unsat(self):
        self.assertEqual(replay_outcome("covered"), "sat")
        self.assertEqual(replay_outcome("unreachable"), "unsat")
        for status in ("undetermined", "unprocessed", "ar_covered", "proven", "timeout", ""):
            with self.subTest(status=status):
                self.assertEqual(replay_outcome(status), "unknown")
