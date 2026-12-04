"""Offline tests for the shared helper-gate assembly `serv_cti.helper_gate_parts` (runtime 51).

No Jasper, model or network. Exports and native records are the hand-written fixtures of
test_serv_global; nothing here is tool evidence. `FrozenGlobalBytes` runs the same fixture flow on
the frozen global-flow source (CIV_GLOBAL_REFERENCE_SRC, default the sibling global-flow/src) loaded
as a separate package and requires byte-identical gate and direct-proof scripts; it is skipped,
with the reason printed, when that tree is absent.
"""

import importlib
import importlib.util
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

from civ import blocking as blk
from civ import generation, runner, serv_cti as cti, serv_global as sg
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
import test_serv_global as tg

REPO = Path(__file__).resolve().parents[1]
FROZEN = Path(os.environ.get("CIV_GLOBAL_REFERENCE_SRC", REPO.parent / "global-flow" / "src"))
PC_PATHS = [f"{h.TOP}.{n}" for n in ["clock"] + cti.operands("pc")]
SOURCE = {"sst_run_id": "test-sst", "trace_id": "1", "export_sha256": "0" * 64, "request_sha256": "0" * 64}
OPCODE_VAR = "$var reg 5 + opcode [4:0] $end\n"


def frozen_global():
    """The frozen global-flow modules as package `civ_global_ref`, or None."""
    init = FROZEN / "civ" / "__init__.py"
    if not init.is_file() or FROZEN.resolve() == (REPO / "src").resolve():
        return None
    if "civ_global_ref" not in sys.modules:
        spec = importlib.util.spec_from_file_location("civ_global_ref", init,
                                                      submodule_search_locations=[str(FROZEN / "civ")])
        module = importlib.util.module_from_spec(spec)
        sys.modules["civ_global_ref"] = module
        spec.loader.exec_module(module)
    return {name: importlib.import_module(f"civ_global_ref.{name}")
            for name in ("serv_global", "runner", "serv_hierarchy_native")}


def admitted(*rows):
    """serv_helper_request.candidate-shaped material: (id, expression, referenced bases)."""
    return [{"candidate_id": i, "expression": e, "expression_sha256": generation.digest(e.encode()),
             "signals": sorted(r), "referenced": sorted(r)} for i, e, r in rows]


TWO = admitted(("h_a", tg.H1, [tg.OPCODE]), ("h_b", tg.H2, [tg.OPCODE]))


def parts(vcd=tg.VCD, candidates=TWO, allowed=tg.VOCAB, prefix="LH", assert_prefix="civ_lh_"):
    frames = cti.select_frames(vcd, PC_PATHS, 2)
    return cti.helper_gate_parts("pc", frames, vcd, 2, allowed, candidates, prefix, SOURCE, assert_prefix)


class Parts(unittest.TestCase):
    def test_local_names_are_separate_and_the_witness_does_not_depend_on_them(self):
        local, shared = parts(), parts(prefix="GH", assert_prefix="civ_gh_")
        self.assertEqual([(x["id"], x["query"], x["assert"]) for x in local["helpers"]],
                         [("h_a", "H1", "civ_lh_1"), ("h_b", "H2", "civ_lh_2")])
        self.assertEqual([x["assert"] for x in shared["helpers"]], ["civ_gh_1", "civ_gh_2"])
        self.assertEqual(local["witness"].key(), shared["witness"].key())
        covers = [l for l in cti.gate_lines(["# context"], local["witness"], local["plan"], "local_gate")
                  if l.startswith("cover ")]
        self.assertEqual(sorted(l.split()[2] for l in covers),
                         sorted(f"{blk.COVER_PREFIX}LH_{q}" for q in ("BASE", "H1", "H2")))
        self.assertEqual([s.path for s in local["witness"].signals][-1], tg.OPCODE)    # internals after operands
        self.assertEqual(local["witness"].source, dict(SOURCE, unknown=[]))

    def test_a_partly_known_internal_reference_pins_only_its_known_bits(self):
        pins = blk.pins(parts()["witness"], 0)
        self.assertIn(f"{tg.OPCODE}[0] == 1'b1", pins)                                  # export's own [4:0]
        self.assertFalse(any(p.startswith(f"{tg.OPCODE}[1]") for p in pins))

    def test_an_all_x_internal_reference_is_left_free(self):
        witness = parts(vcd=tg.VCD.replace("bx1 +", "bx +"))["witness"]
        self.assertNotIn(tg.OPCODE, [s.path for s in witness.signals])
        self.assertEqual(witness.source["unknown"], [tg.OPCODE])

    def test_an_operand_reference_needs_no_vocabulary_row(self):
        result = parts(candidates=admitted(("h_a", "check == 1'b1", ["check"])), allowed=[])
        self.assertEqual([s.path for s in result["witness"].signals].count("check"), 1)

    def test_internal_references_must_be_vocabulary_and_declared_exactly_once(self):
        with self.assertRaisesRegex(cti.Refused, "outside the request vocabulary"):
            parts(allowed=[])
        cases = {"undeclared": tg.VCD.replace(OPCODE_VAR, "").replace("bx1 +\n", ""),
                 "declared twice": tg.VCD.replace(OPCODE_VAR, OPCODE_VAR + "$var reg 5 , opcode [4:0] $end\n")}
        for name, vcd in cases.items():
            with self.subTest(name=name):
                with self.assertRaisesRegex(cti.Refused, "not declared exactly once"):
                    parts(vcd=vcd)


@unittest.skipUnless(frozen_global(), f"frozen global-flow source absent under {FROZEN}")
class FrozenGlobalBytes(tg.Base):
    def flow(self, module, out, native_module=native):
        """One full fixture route; the fixtures' native events (init_events' EMPTY_INIT readback) are
        stamped by the same tree's serv_hierarchy_native that classifies them. Both patches are scoped."""
        self.out = out
        with mock.patch.object(tg, "sg", module), mock.patch.object(tg, "native", native_module):
            gate = self.through_gate()
            self.assertEqual((gate["problems"], gate["rows"]["h_a"]["eligible"]), ([], True))
            self.assertEqual(self.proof()["verdict"], "proved_global")
        self.assertIs(tg.sg, sg)
        self.assertIs(tg.native, native)                                               # restored
        return {name: (out / name / "script.tcl").read_text() for name in ("gate", "h-proof-h_a")}

    def test_the_global_gate_and_direct_proof_scripts_are_byte_identical_to_the_frozen_flow(self):
        ref = frozen_global()
        with mock.patch.object(ref["runner"], "run", self.runs), \
                mock.patch.object(ref["serv_hierarchy_native"].guards, "macro_pin",
                                  side_effect=lambda job, sources: self.guard):
            old = self.flow(ref["serv_global"], self.tmp / "frozen", ref["serv_hierarchy_native"])
        new = self.flow(sg, self.tmp / "current")
        self.assertNotEqual(old["gate"], "")
        self.assertNotEqual(old["h-proof-h_a"], "")
        empty = (ref["runner"].tcl_string(ref["serv_hierarchy_native"].EMPTY_INIT), runner.tcl_string(native.EMPTY_INIT))
        self.assertEqual({k: v.replace(*empty) for k, v in old.items()}, new)          # only the tree path differs
        self.assertIn(f"cover -name {blk.COVER_PREFIX}GH_H1 ", new["gate"])
        self.assertIn(f"assert -name civ_gh_1 {{{tg.H1}}}", new["h-proof-h_a"])


if __name__ == "__main__":
    unittest.main()
