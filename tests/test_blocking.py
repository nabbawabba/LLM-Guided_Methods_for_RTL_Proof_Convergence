"""Offline tests for civ.blocking: rendering, placement and classification only.

No Jasper. Native records below are hand-written in the shape `civ::record`
emits; they are not evidence about the installed tool.
"""

import unittest

from civ import blocking
from civ.blocking import Candidate, Refused, Signal, Witness

SIGNALS = (Signal("en", 1), Signal("dut.pb", 2), Signal("w", 4, lsb=2))
ANCHORS = ("!rst && first_sample", "!rst && !first_sample")


def cex(frames=({"en": "1", "dut.pb": "11"}, {"en": "1", "dut.pb": "11"}), **kw):
    kw.setdefault("anchors", ANCHORS[:len(frames)] if len(frames) <= 2 else ("",) * len(frames))
    return Witness("initialized_cex", SIGNALS, frames, kw.pop("anchors"), kw.pop("endpoint", "!(!dut.err)"),
                   **kw)


def cti(frames=({"en": "1", "dut.pb": "11"}, {"en": "1"}), **kw):
    return Witness("uninitialized_cti", SIGNALS, frames, ("",) * len(frames), "!(!err)",
                   hypothesis=kw.pop("hypothesis", "!err"), prefix_frames=kw.pop("prefix_frames", 1), **kw)


def event(name, status, kind="blocking_gate", **flags):
    record = {"event": "property", "property": name, "query_kind": kind, "status": status,
              "validity_status": status, "raw_reason": status, "helper": "0", "sst": "0",
              "target_bound": "0"}
    record.update(flags)
    return record


class Pins(unittest.TestCase):
    def test_resolved_bits_only_with_declared_indices(self):
        w = cex(({"en": "1", "dut.pb": "x1", "w": "1z0x"}, {"en": None, "dut.pb": "10"}))
        self.assertEqual(blocking.pins(w, 0), ["dut.pb[0] == 1'b1", "en == 1'b1", "w[5] == 1'b1", "w[3] == 1'b0"])
        self.assertEqual(blocking.pins(w, 1), ["dut.pb == 2'b10"])

    def test_malformed_witnesses_are_refused(self):
        for frames, reason in (
            (({"en": "10"},), "not 1 bits"), (({"dut.pb": "1"},), "not 2 bits"),
            (({"other": "1"},), "undeclared"), (({"en": "2"},), "0/1/x/z"),
            (({"en": None, "dut.pb": "xx"},), "pins nothing"), ((), "at least one frame"),
        ):
            with self.subTest(frames=frames), self.assertRaisesRegex(Refused, reason):
                Witness("initialized_cex", SIGNALS, frames, ("",) * len(frames), "!(!err)")
        with self.assertRaisesRegex(Refused, "distinct"):
            Witness("initialized_cex", (Signal("a", 1), Signal("a", 1)), ({"a": "1"},), ("",), "!b")
        for bad in (Signal, ):
            with self.assertRaises(Refused):
                bad("a[1]", 1)
            with self.assertRaises(Refused):
                bad("a", 0)

    def test_endpoint_anchor_and_hypothesis_rules(self):
        for endpoint in ("", "1'b1", " 1 ", "true", "a } { b", "a; b", "a\nb", 'a "b"'):
            with self.subTest(endpoint=endpoint), self.assertRaises(Refused):
                cex(endpoint=endpoint)
        with self.assertRaises(Refused):
            cex(anchors=("first_sample {", ""))
        with self.assertRaisesRegex(Refused, "no induction prefix"):
            cex(hypothesis="!err", prefix_frames=1)
        with self.assertRaisesRegex(Refused, "never the endpoint"):
            cti(prefix_frames=2)
        with self.assertRaisesRegex(Refused, "never the endpoint"):
            cti(prefix_frames=0)
        free = Witness("uninitialized_cti", SIGNALS, ({"en": "0"}, {"en": "1"}), ("", ""), "q != r")
        self.assertEqual(free.prefix_frames, 0)


class Placement(unittest.TestCase):
    def test_baseline_sequence(self):
        self.assertEqual(blocking.sequence(cex()),
                         "(!rst && first_sample && dut.pb == 2'b11 && en == 1'b1) ##1 "
                         "(!rst && !first_sample && dut.pb == 2'b11 && en == 1'b1 && (!(!dut.err)))")
        self.assertEqual(blocking.sequence(cti()),
                         "(dut.pb == 2'b11 && en == 1'b1 && (!err)) ##1 (en == 1'b1 && (!(!err)))")

    def test_contract_every_frame_helper_exactly_the_declared_prefix(self):
        c = Candidate("C1", "contract", "dut.pb != 2'h3")
        h = Candidate("H1", "helper", "hx == 1'b0")
        three = cti(({"en": "1"}, {"en": "1"}, {"en": "0"}))
        frames = blocking.sequence(three, (c, h)).split(" ##1 ")
        self.assertTrue(all("(dut.pb != 2'h3)" in f for f in frames))
        self.assertEqual([f.count("(hx == 1'b0)") for f in frames], [1, 0, 0])   # prefix_frames=1
        self.assertEqual([f.count("&& (!err)") for f in frames], [1, 0, 0])      # same frames as P
        self.assertTrue(frames[2].endswith("&& (!(!err)))"))

    def test_four_frame_trace_with_n2_prefix_gates_only_frame_zero(self):
        # -sst 2 may return a longer trace; the induction prefix stays frames 0..N-2.
        four = cti(({"en": "1"}, {"en": "0"}, {"en": "0"}, {"en": "1"}), prefix_frames=1)
        h_eq_p = Candidate("H_EQ_P", "helper", "!err")
        later = Candidate("H_LATE", "helper", "late == 1'b0")
        frames = blocking.sequence(four, (h_eq_p,)).split(" ##1 ")
        self.assertEqual([f.count("(!err)") - f.count("(!(!err))") for f in frames], [2, 0, 0, 0])
        frames = blocking.sequence(four, (later,)).split(" ##1 ")
        self.assertEqual(["(late == 1'b0)" in f for f in frames], [True, False, False, False])
        # The same N with a declared two-frame prefix is a different, explicit window.
        wider = blocking.sequence(cti(four.frames, prefix_frames=2), (later,)).split(" ##1 ")
        self.assertEqual(["(late == 1'b0)" in f for f in wider], [True, True, False, False])

    def test_helpers_need_a_declared_induction_prefix(self):
        h = Candidate("H1", "helper", "!err")
        free = Witness("uninitialized_cti", SIGNALS, ({"en": "0"}, {"en": "1"}), ("", ""), "q != r")
        for witness in (cex(), free):
            with self.subTest(scope=witness.scope), self.assertRaisesRegex(Refused, "induction prefix"):
                blocking.sequence(witness, (h,))
        # Free-start HOLD controls use the contract role and need no prefix.
        blocking.sequence(free, (Candidate("C1", "contract", "q == q"),))

    def test_hold_v1_lowering_through_the_shared_matcher(self):
        ports = {"en": (1, "input"), "q": (4, "output"), "o": (1, "output")}
        bind = {"en": "dut.en", "q": "dut.q", "o": "dut.o"}
        hold = Candidate.hold_v1("HOLD", "(en == 1'b0) |=> (q == $past(q) && o == $past(o))", ports, bind)
        self.assertEqual(hold.hold, ("dut.en", 0, ("dut.q", "dut.o")))
        frames = blocking.sequence(cti(({"en": "1"}, {"en": "0"}, {"en": "1"}), hypothesis="",
                                       prefix_frames=0), (hold,)).split(" ##1 ")
        lowered = "(($past(dut.en) != 1'b0) || (dut.q == $past(dut.q) && dut.o == $past(dut.o)))"
        self.assertNotIn("$past", frames[0])
        self.assertTrue(all(lowered in f for f in frames[1:]))
        self.assertNotIn("|=>", " ".join(frames))
        for text in ("(en == 1'b0) |-> (q == $past(q))", "q == 4'h0"):
            with self.subTest(text=text), self.assertRaisesRegex(Refused, "not the hold_v1 template"):
                Candidate.hold_v1("X", text, ports, bind)
        with self.assertRaisesRegex(Refused, "without a host binding"):
            Candidate.hold_v1("X", "(en == 1'b0) |=> (q == $past(q))", ports, {"en": "dut.en"})
        with self.assertRaises(ValueError):   # the matcher's own refusal is not swallowed
            Candidate.hold_v1("X", "(q == 1'b0) |=> (o == $past(o))", ports, bind)

    def test_candidate_validation(self):
        for args in (("bad name", "contract", "a"), ("C", "lemma", "a"), ("C", "contract", "a; b"),
                     ("C", "contract", "a } exec {"), ("C", "helper", "x", ("e", 0, ("q",))),
                     ("BASE", "contract", "a"), ("JOINT", "helper", "a")):
            with self.subTest(args=args), self.assertRaises(Refused):
                Candidate(*args)


class Plan(unittest.TestCase):
    def test_queries_and_tcl_lines(self):
        a, b = Candidate("A", "contract", "x == 1'b0"), Candidate("B", "contract", "y")
        plan = blocking.queries("P1", [a, b])
        self.assertEqual(list(plan), ["CIV_BLK_P1_BASE", "CIV_BLK_P1_A", "CIV_BLK_P1_B", "CIV_BLK_P1_JOINT"])
        self.assertEqual(plan["CIV_BLK_P1_JOINT"], (a, b))
        self.assertNotIn("CIV_BLK_P1_JOINT", blocking.queries("P1", [a]))
        lines = blocking.cover_lines(cex(), plan, seconds=30)
        self.assertEqual(len(lines), 8)
        self.assertTrue(lines[0].startswith("cover -name CIV_BLK_P1_BASE {(") and lines[0].endswith(")}"))
        self.assertEqual(lines[4], "civ::prove CIV_BLK_P1_BASE blocking_gate -time_limit 30s")
        self.assertFalse(any(line.startswith("assume") for line in lines))
        with self.assertRaisesRegex(Refused, "distinct"):
            blocking.queries("P1", [a, Candidate("A", "helper", "z")])
        with self.assertRaises(Refused):
            blocking.cover_lines(cex(), plan, seconds=0)
        for bad in ({"X": (a,)}, {"X": (), "Y": ()}):
            with self.subTest(plan=list(bad)), self.assertRaisesRegex(Refused, "exactly one baseline"):
                blocking.cover_lines(cex(), bad)


class Classification(unittest.TestCase):
    def setUp(self):
        self.a, self.b = Candidate("A", "contract", "x"), Candidate("B", "contract", "y")
        self.plan = blocking.queries("Q", [self.a, self.b])

    def run_with(self, base, a, b, joint="unreachable", **flags):
        events = [event("CIV_BLK_Q_BASE", base), event("<embedded>::CIV_BLK_Q_A", a, **flags),
                  event("CIV_BLK_Q_B", b), event("CIV_BLK_Q_JOINT", joint)]
        return {k: v["verdict"] for k, v in blocking.classify(events, self.plan).items()}

    def test_verdicts_need_a_covered_baseline(self):
        self.assertEqual(self.run_with("covered", "unreachable", "covered"),
                         {"CIV_BLK_Q_BASE": "baseline_covered", "CIV_BLK_Q_A": "blocked",
                          "CIV_BLK_Q_B": "not_blocked", "CIV_BLK_Q_JOINT": "blocked"})
        for base in ("unreachable", "undetermined"):
            verdicts = self.run_with(base, "covered", "unreachable")
            self.assertEqual({v for k, v in verdicts.items() if k != "CIV_BLK_Q_BASE"},
                             {"inconclusive_context"})

    def test_only_a_clean_ordinary_unreachable_blocks(self):
        self.assertEqual(self.run_with("covered", "undetermined", "covered")["CIV_BLK_Q_A"], "inconclusive")
        for flags in ({"target_bound": "20"}, {"helper": "1"}, {"sst": "1"}, {"raw_reason": "bounded"}):
            with self.subTest(flags=flags):
                self.assertEqual(self.run_with("covered", "unreachable", "covered", **flags)["CIV_BLK_Q_A"],
                                 "inconclusive")
        events = [event("CIV_BLK_Q_BASE", "covered"), event("CIV_BLK_Q_A", "unreachable", kind="other")]
        verdicts = blocking.classify(events, self.plan)
        self.assertEqual(verdicts["CIV_BLK_Q_A"]["verdict"], "inconclusive")   # wrong query kind
        self.assertEqual(verdicts["CIV_BLK_Q_B"]["verdict"], "inconclusive")   # missing record
        doubled = events[:1] + [event("CIV_BLK_Q_A", "unreachable")] * 2
        self.assertEqual(blocking.classify(doubled, self.plan)["CIV_BLK_Q_A"]["verdict"], "inconclusive")

    def test_other_task_records_never_count(self):
        foreign = [event("CIV_BLK_Q_BASE", "covered"), event("other_task::CIV_BLK_Q_A", "unreachable")]
        self.assertEqual(blocking.classify(foreign, self.plan)["CIV_BLK_Q_A"]["verdict"], "inconclusive")
        mixed = foreign + [event("<embedded>::CIV_BLK_Q_A", "unreachable")]
        self.assertEqual(blocking.classify(mixed, self.plan)["CIV_BLK_Q_A"]["verdict"], "inconclusive")
        clean = foreign[:1] + [event("<embedded>::CIV_BLK_Q_A", "unreachable")]
        self.assertEqual(blocking.classify(clean, self.plan)["CIV_BLK_Q_A"]["verdict"], "blocked")

    def test_baseline_is_the_empty_query_not_the_first_key(self):
        reordered = {"CIV_BLK_Q_JOINT": (self.a, self.b), "CIV_BLK_Q_A": (self.a,),
                     "CIV_BLK_Q_BASE": (), "CIV_BLK_Q_B": (self.b,)}
        events = [event("CIV_BLK_Q_BASE", "covered"), event("CIV_BLK_Q_A", "unreachable"),
                  event("CIV_BLK_Q_B", "covered"), event("CIV_BLK_Q_JOINT", "unreachable")]
        verdicts = {k: v["verdict"] for k, v in blocking.classify(events, reordered).items()}
        self.assertEqual(verdicts, {"CIV_BLK_Q_BASE": "baseline_covered", "CIV_BLK_Q_A": "blocked",
                                    "CIV_BLK_Q_B": "not_blocked", "CIV_BLK_Q_JOINT": "blocked"})
        failed = [event("CIV_BLK_Q_BASE", "undetermined")] + events[1:]
        self.assertEqual({v["verdict"] for k, v in blocking.classify(failed, reordered).items()
                          if k != "CIV_BLK_Q_BASE"}, {"inconclusive_context"})

    def test_record_and_exact_reuse_key(self):
        w = cex()
        rec = blocking.gate_record(w, self.plan, {}, context_sha256="c" * 64, context_pins={"a.sv": "1"})
        key = lambda r, n="CIV_BLK_Q_A": r["queries"][n]["check_key"]
        def again(witness=w, plan=None, **kw):
            kw.setdefault("context_sha256", "c" * 64)
            kw.setdefault("context_pins", {"a.sv": "1"})
            return blocking.gate_record(witness, plan or blocking.queries("Q", [self.a, self.b]), {}, **kw)
        self.assertEqual(key(rec), key(again()))
        renamed = blocking.queries("R", [Candidate("Z", "contract", "x"), self.b])
        self.assertEqual(key(rec), key(again(plan=renamed), n="CIV_BLK_R_Z"))   # names are not identity
        for changed in (again(context_sha256="d" * 64), again(context_pins={"a.sv": "2"}),
                        again(kind="other_kind"),
                        again(witness=cex(({"en": "1"}, {"en": "1"}, {"en": "1"}))),
                        again(witness=cex(source={"trace_sha256": "f" * 64})),
                        again(plan=blocking.queries("Q", [Candidate("A", "helper", "x"), self.b]),
                              witness=cti())):
            self.assertNotEqual(key(rec), key(changed))
        self.assertIn("never validity", rec["note"])
        self.assertEqual(rec["baseline"], "CIV_BLK_Q_BASE")

    def test_same_hold_text_with_other_bindings_has_another_key(self):
        ports = {"en": (1, "input"), "q": (4, "output")}
        text = "(en == 1'b0) |=> (q == $past(q))"
        one = Candidate.hold_v1("H", text, ports, {"en": "u0.en", "q": "u0.q"})
        two = Candidate.hold_v1("H", text, ports, {"en": "u1.en", "q": "u1.q"})
        w = cti(hypothesis="", prefix_frames=0)
        keys = [blocking.gate_record(w, blocking.queries("Q", [c]), {}, context_sha256="c" * 64)
                ["queries"]["CIV_BLK_Q_H"] for c in (one, two)]
        self.assertEqual(keys[0]["candidates"][0]["text"], keys[1]["candidates"][0]["text"])
        self.assertNotEqual(keys[0]["sequence_sha256"], keys[1]["sequence_sha256"])
        self.assertNotEqual(keys[0]["check_key"], keys[1]["check_key"])
        self.assertEqual(keys[0]["candidates"][0]["hold"], ["u0.en", 0, ["u0.q"]])


if __name__ == "__main__":
    unittest.main()
