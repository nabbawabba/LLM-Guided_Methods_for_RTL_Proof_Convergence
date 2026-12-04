"""Offline tests for the opt-in scope sources of C requests (`--scope-sources`).

No Jasper, no model. The derived file set is tested on synthetic module text shaped like the SERV register-file
top (and, where CIV_RFRAM_PREPARED names a prepared SERV job directory, on its pinned bytes). The request tests use
the bridge's synthetic decode job (test_serv_hierarchy_request's fixture, plus one extra pinned file). The loop
tests reuse test_serv_bc_loop's FakeOps.
"""

import contextlib
import dataclasses
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

from civ import claude_provider, generation
from civ import serv_bc_loop as bc
from civ import serv_hierarchy as h
from civ import serv_hierarchy_request as bridge
from civ.generation import digest, json_bytes
import test_serv_bc_loop as tl
import test_serv_m1_loop as ml
import test_serv_hierarchy_request as tr

PREPARED = os.environ.get("CIV_RFRAM_PREPARED")
IF, RAM = h.BOUNDARIES["rf_ram_if"], h.BOUNDARIES["rf_ram"]


def module(name, body=""):
    return f"// synthetic scaffolding, not SERV RTL\nmodule {name}\n  #(parameter width = 0)\n  (input wire i_clk);\n{body}endmodule\n"


def inst(module_name, instance):
    return f"  {module_name}\n    #(.width (2))\n  {instance}\n    (.i_clk (clk));\n"


# The SERV register-file top: rf_ram_if, rf_ram and the cpu under wrapper.uut; the cpu has its own submodules.
TEXTS = {
    "serv_rf_top.v": module("serv_rf_top", inst("serv_rf_ram_if", "rf_ram_if") + inst("serv_rf_ram", "rf_ram")
                            + "  /* serv_debug commented (.i_clk (clk)); */\n" + inst("serv_top", "cpu")),
    "serv_rf_ram_if.v": module("serv_rf_ram_if"),
    "serv_rf_ram.v": module("serv_rf_ram"),
    "serv_top.v": module("serv_top", inst("serv_state", "state") + inst("serv_decode", "decode")
                         + inst("serv_debug", "not_in_hierarchy")),
    "serv_state.v": module("serv_state"),
    "serv_decode.v": module("serv_decode"),
    "serv_debug.v": module("serv_debug"),
    "insn_add.v": module("rvfi_insn_add"),
}


class DerivedSet(unittest.TestCase):
    def test_behind_cut_boundary_gets_the_ram_only(self):
        self.assertEqual(bridge.scope_source_files(IF, TEXTS), ["serv_rf_ram.v"])

    def test_module_scope_boundary_gets_nothing(self):
        self.assertEqual(bridge.scope_source_files(RAM, TEXTS), [])
        self.assertEqual(bridge.scope_source_files(h.DECODE, TEXTS), [])

    def test_module_scope_follows_the_instance_subtree(self):
        top = dataclasses.replace(RAM, instance="wrapper.uut", module="serv_rf_top", source_file="serv_rf_top.v")
        self.assertEqual(bridge.scope_source_files(top, TEXTS),
                         ["serv_decode.v", "serv_rf_ram.v", "serv_rf_ram_if.v", "serv_state.v", "serv_top.v"])

    def test_cut_side_and_unelaborated_instances_are_never_followed(self):
        texts = dict(TEXTS, **{"serv_rf_top.v": TEXTS["serv_rf_top.v"].replace(
            inst("serv_top", "cpu"), inst("serv_top", "cpu") + inst("serv_debug", "dbg_not_elaborated"))})
        self.assertEqual(bridge.scope_source_files(IF, texts), ["serv_rf_ram.v"])
        other_cut = dataclasses.replace(IF, behind_cut_cut="wrapper.uut.rf_ram")
        self.assertEqual(bridge.scope_source_files(other_cut, TEXTS),
                         ["serv_decode.v", "serv_state.v", "serv_top.v"])

    def test_missing_parent_or_duplicate_module_gives_nothing_not_a_guess(self):
        self.assertEqual(bridge.scope_source_files(IF, {k: v for k, v in TEXTS.items() if k != "serv_rf_top.v"}), [])
        twice = dict(TEXTS, **{"copy.v": TEXTS["serv_rf_ram.v"]})
        self.assertEqual(bridge.scope_source_files(IF, twice), [])

    @unittest.skipUnless(PREPARED, "CIV_RFRAM_PREPARED (a prepared SERV job directory) not set")
    def test_pinned_serv_bytes(self):
        prepared = Path(PREPARED)
        texts = {p.name: p.read_text() for p in prepared.iterdir() if p.suffix in (".v", ".sv")}
        self.assertEqual(bridge.scope_source_files(IF, texts), ["serv_rf_ram.v"])
        self.assertEqual(bridge.scope_source_files(RAM, texts), [])

    def test_sentence_is_neutral(self):
        text = bridge.SCOPE_SOURCES_TEXT
        self.assertEqual(text.count("."), 2)   # one sentence: "context.sources" and the final full stop
        self.assertTrue(text.endswith("proved."))
        for word in ("ready", "rdata", "rreq", "x0", "zero", "mask", "o_", "i_", "rf_ram", "serial", "$past",
                     "hist_v1", "register", "address", "law", "instruction", "read", "write"):
            self.assertNotIn(word, text.lower())


class Request(unittest.TestCase):
    """The decode fixture plus one extra pinned file; the derived set is patched to name it."""

    def setUp(self):
        fx = tr.BridgeTest("test_request_is_a_typed_vector_contract_request")
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        self.fx = fx
        prepared = fx.job / "prepared"
        self.extra = module("serv_neighbour")
        (prepared / "serv_neighbour.v").write_text(self.extra)
        pins = json.loads((prepared / "prepared.json").read_text())
        pins["sha256"]["serv_neighbour.v"] = digest(self.extra.encode())
        (prepared / "prepared.json").write_text(json.dumps(pins))

    def build(self, **kwargs):
        return self.fx.build(gate=True, **kwargs)

    def test_off_and_empty_scope_are_byte_identical(self):
        default = self.build()
        self.assertEqual(self.build(scope_sources=False).payload, default.payload)
        self.assertEqual(self.build(scope_sources=True).payload, default.payload)   # decode: nothing in scope
        self.assertNotIn(b"rest of the design", default.payload)

    def test_on_adds_the_file_its_pin_and_the_sentence_only(self):
        default = self.build()
        with mock.patch.object(bridge, "scope_source_files", return_value=["serv_neighbour.v"]) as derive:
            opted = self.build(scope_sources=True)
        self.assertIs(derive.call_args[0][0], h.DECODE)
        a, b = json.loads(default.payload), json.loads(opted.payload)
        self.assertEqual(b["instructions"], a["instructions"]
                         + bridge.SCOPE_SOURCES_TEXT.format(files="serv_neighbour.v"))
        self.assertEqual(b["context"]["sources"], dict(a["context"]["sources"], **{"serv_neighbour.v": self.extra}))
        self.assertEqual(b["context"]["source_sha256"],
                         dict(a["context"]["source_sha256"], **{"serv_neighbour.v": digest(self.extra.encode())}))
        strip = lambda c: {k: v for k, v in c.items() if k not in ("sources", "source_sha256", "context_sha256")}
        self.assertEqual(strip(b["context"]), strip(a["context"]))
        self.assertEqual({k: v for k, v in b.items() if k not in ("instructions", "context")},
                         {k: v for k, v in a.items() if k not in ("instructions", "context")})
        self.assertEqual(b["context"]["context_sha256"], digest(json_bytes(
            {k: v for k, v in b["context"].items() if k != "context_sha256"})))
        self.assertEqual(generation.contract_dialect(opted).names, generation.contract_dialect(default).names)
        self.assertIn(b"rest of the design", claude_provider.render_prompt(opted))
        # the CLI writes the same bytes
        output = self.fx.root / "cli.json"
        args = ["request", "--job", str(self.fx.job), "--consumer", str(self.fx.consumer_dir), "--replay",
                str(self.fx.replay_dir), "--blocking-gate", "--scope-sources", "--output", str(output)]
        for s in tr.SIGNALS:
            args += ["--signal", s]
        with mock.patch.object(bridge, "scope_source_files", return_value=["serv_neighbour.v"]), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bridge.main(args), 0)
        self.assertEqual(output.read_bytes(), opted.payload)

    def test_drift_and_bad_values_refuse(self):
        with self.assertRaisesRegex(bridge.Refused, "true or false"):
            self.build(scope_sources="yes")
        (self.fx.job / "prepared" / "serv_neighbour.v").write_text("module serv_neighbour; endmodule\n")
        with self.assertRaisesRegex(bridge.Refused, "drift"):
            self.build(scope_sources=True)



class ScopeOps(tl.FakeOps):
    def request(self, job, consumer, replay, feedback, max_candidates, shapes, scope_sources=False):
        self.calls.append(("request", str(replay), list(feedback), max_candidates, shapes, scope_sources))
        return json.dumps({"replay": str(replay), "n": len(self.calls), "ss": scope_sources}).encode()


class ScopeM1Ops(ml.M1Ops):
    def request(self, job, consumer, replay, feedback, max_candidates, shapes, scope_sources=False):
        self.calls.append(("request", str(replay), list(feedback), max_candidates, shapes, scope_sources))
        return json.dumps({"replay": str(replay), "n": len(self.calls), "ss": scope_sources}).encode()


class LoopOption(ml.M1Case):
    def two_rounds(self, ops, **init):
        loop = self.loop(ops, **init)
        first = loop.step()
        second = self.answer(loop, first, ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual((second["status"], second["round"]), ("awaiting_response", 2))
        return loop, second

    def test_default_loop_passes_no_option_and_pins_nothing(self):
        ops = tl.FakeOps(self.root, [tl.both(tl.CEX)] * 2, [tl.SP] * 4, proves=[["c1"]], gate={"c1": "blocked"})
        loop, report = self.two_rounds(ops)   # FakeOps.request has no scope_sources keyword
        self.assertNotIn("scope_sources", self.index())
        self.assertNotIn("scope_sources", report)

    def test_pinned_option_reaches_every_c_request(self):
        ops = ScopeOps(self.root, [tl.both(tl.CEX)] * 2, [tl.SP] * 4, proves=[["c1"]], gate={"c1": "blocked"})
        loop, report = self.two_rounds(ops, scope_sources=True)
        self.assertIs(self.index()["scope_sources"], True)
        self.assertIs(report["scope_sources"], True)
        self.assertEqual([c[-1] for c in ops.calls if c[0] == "request"], [True, True])

    def test_m1_contract_rounds_get_it_and_the_helper_request_is_unchanged(self):
        ops = ScopeM1Ops(self.root, [{"rd": tl.CEX, "pc": tl.PENDING}] * 3, [tl.SP] * 3,
                         proves=[["c1"], ["c2"]], gate={"c1": "blocked", "c2": "blocked"})
        loop = self.m1loop(ops, scope_sources=True)
        first = loop.step()
        self.assertEqual((first["kind"], first["round"]), ("contract", 1))
        second = self.answer(loop, first, ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual(second["kind"], "helper")   # M1Ops.helper_request takes no scope_sources keyword
        third = self.answer_h(loop, second, "h1")
        self.assertEqual((third["kind"], third["round"]), ("contract", 3))
        self.assertEqual([c[-1] for c in ops.calls if c[0] == "request"], [True, True])
        self.assertIs(self.index()["scope_sources"], True)

    def test_tampered_or_bad_values_refuse(self):
        ops = ScopeOps(self.root, [tl.both(tl.CEX)], [tl.SP] * 2)
        with self.assertRaises(ValueError):
            bc.Loop(self.root / "bad", ops).init(ops.job, scope_sources="yes")
        loop = self.loop(ops, scope_sources=True)
        for value in (False, "true", 1):
            data = self.index()
            data["scope_sources"] = value
            self.rewrite(data)
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "exactly true"):
                loop.status()

    def test_cli_flag(self):
        ops = ScopeOps(self.root, [], [])
        with contextlib.redirect_stdout(io.StringIO()):
            bc.main(["init", "--loop", str(self.root / "loop"), "--job", str(ops.job), "--scope-sources",
                     "--divergence-report", "--divergence-relevance", "--relevance-admission"], ops=ops)
            bc.main(["init", "--loop", str(self.root / "plain"), "--job", str(ops.job)], ops=ops)
        self.assertIs(self.index()["scope_sources"], True)
        self.assertEqual(self.index()["divergence"], {"admission": "relevant_output_required", "relevance": True})
        self.assertNotIn("scope_sources", json.loads((self.root / "plain" / bc.FILE).read_text()))

    def test_native_ops_needs_the_keyword_only_when_opted_in(self):
        seen = []

        def build_request(job_dir, consumer_dir, replay_dir, signals=(), feedback_dirs=(), max_candidates=3,
                          shapes=(), gate=False, consumer_context=False, divergence=None, divergence_admission=None,
                          scope_sources=False):
            seen.append((gate, consumer_context, divergence, scope_sources))
            return SimpleNamespace(payload=b"{}")

        ops = bc.NativeOps(mock.Mock(), SimpleNamespace(__name__="bridge", build_request=build_request))
        ops.request("J", "C", "R", [], 3, ())
        ops.request("J", "C", "R", [], 3, (), scope_sources=True)
        ops.request("J", "C", "R", [], 3, (), scope_sources=True, divergence="d", divergence_admission="all")
        self.assertEqual(seen, [(True, False, None, False), (True, False, None, True), (True, False, "d", True)])

        def old(job_dir, consumer_dir, replay_dir, signals=(), feedback_dirs=(), max_candidates=3, shapes=(),
                gate=False, consumer_context=False, divergence=None, divergence_admission=None):
            return SimpleNamespace(payload=b"{}")
        old_ops = bc.NativeOps(mock.Mock(), SimpleNamespace(__name__="bridge", build_request=old))
        old_ops.request("J", "C", "R", [], 3, ())
        with self.assertRaisesRegex(bc.RuntimeUnavailable, "scope_sources"):
            old_ops.request("J", "C", "R", [], 3, (), scope_sources=True)


if __name__ == "__main__":
    unittest.main()
