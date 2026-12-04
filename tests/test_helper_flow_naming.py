import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from civ.helper_flow import (
    MAX_TRACE_NAMES, Flow, declared_trace_paths, expression_name_map, signal_naming,
)
from civ.serv_helper import TARGETS as SERV_TARGETS


FIXTURE = Path(__file__).resolve().parents[1] / "examples/cti/flow"
FIXTURE_TOP = "helper_flow_fixture"
FIXTURE_TARGET = FIXTURE_TOP + ".P"
OPERATORS = ("==", "!=", "^", ">>", "&&", "||", "+")


def vcd(top, *declarations):
    """One minimal VCD declaration header in the shape Jasper writes."""
    return "$timescale 1ns $end\n$scope module %s $end\n%s\n$upscope $end\n%s\n#0\n0!\n" % (
        top, "\n".join(declarations), "$enddefinitions $end",
    )


CONNECTED = vcd(
    "m2_connected",
    "$var wire 1 ! clk $end",
    "$var reg 1 \" bad $end",
    "$scope module b $end",
    "$var reg 24 # count [23:0] $end",
    "$upscope $end",
    "$scope module c $end",
    "$var reg 24 $ count [23:0] $end",
    "$upscope $end",
)
SERV_TRACE = vcd(
    "testbench",
    "$var wire 1 ! clock $end",
    "$scope module wrapper $end",
    "$scope module serv $end",
    "$var reg 1 # init $end",
    "$upscope $end",
    "$upscope $end",
)


def event(target, kind, status, **updates):
    record = {
        "event": "property", "property": target, "query_kind": kind,
        "status": status, "validity_status": status, "raw_reason": status,
        "target_bound": "0", "sst": "0", "helper": "0", "trace_id": "", "trace_length": "0",
    }
    record.update(updates)
    return record


class SignalNamingMetadataTest(unittest.TestCase):
    def test_connected_nested_instance_paths_are_rewritten_exactly(self):
        paths = declared_trace_paths(CONNECTED)
        self.assertEqual(paths, [
            "m2_connected.clk", "m2_connected.bad",
            "m2_connected.b.count", "m2_connected.c.count",
        ])
        mapping, status = expression_name_map(paths, "m2_connected")
        self.assertEqual(status, "exact_prefix_verified")
        self.assertEqual(mapping, {
            "m2_connected.clk": "clk", "m2_connected.bad": "bad",
            "m2_connected.b.count": "b.count", "m2_connected.c.count": "c.count",
        })
        # The nested instance path survives; only the elaborated top is removed.
        self.assertTrue(all(not name.startswith("m2_connected") for name in mapping.values()))

    def test_metadata_separates_the_property_identifier_from_expression_names(self):
        naming = signal_naming("m2_connected", "m2_connected.P", CONNECTED)
        self.assertEqual(naming["elaborated_top"], "m2_connected")
        self.assertEqual(naming["expression_namespace"], "top_relative_signal_paths")
        self.assertEqual(naming["property_namespace"]["original_target"], "m2_connected.P")
        self.assertIn("different namespace", naming["property_namespace"]["note"])
        trace = naming["trace_names"]
        self.assertEqual(trace["remove_leading_prefix"], "m2_connected.")
        self.assertIn("not directly pasteable", trace["note"])
        self.assertIn("neither a list of available signals", trace["mapping_note"])
        values = list(trace["trace_to_expression_names"].values())
        self.assertNotIn("P", values)
        self.assertTrue(all("<embedded>::" not in name for name in values))
        self.assertIn("ENL002", naming["validation"])
        self.assertIn("does not refute", naming["validation"])

    def test_metadata_carries_no_example_invariant_or_operator(self):
        naming = signal_naming("m2_connected", "m2_connected.P", CONNECTED)
        trace = dict(naming["trace_names"])
        trace.pop("trace_to_expression_names")
        prose = json.dumps(dict(naming, trace_names=trace))
        for operator in OPERATORS:
            self.assertNotIn(operator, prose)
        for seed in ("gray_count", "binary_count", "shadow_count", "flip_mask"):
            self.assertNotIn(seed, prose)

    def test_prepared_serv_top_uses_the_same_contract(self):
        target = SERV_TARGETS["rd"]
        naming = signal_naming("testbench", target, SERV_TRACE)
        self.assertEqual(naming["elaborated_top"], "testbench")
        self.assertEqual(naming["trace_names"]["trace_to_expression_names"], {
            "testbench.clock": "clock", "testbench.wrapper.serv.init": "wrapper.serv.init",
        })
        self.assertEqual(naming["property_namespace"]["original_target"], target)
        self.assertTrue(target.startswith("<embedded>::testbench."))

    def test_unverifiable_declarations_omit_the_mapping_with_a_reason(self):
        other = signal_naming("m2_connected", "m2_connected.P", SERV_TRACE)
        self.assertIsNone(other["trace_names"]["trace_to_expression_names"])
        self.assertEqual(other["trace_names"]["mapping_status"],
                         "omitted_declarations_outside_the_elaborated_top")
        empty = signal_naming("top", "top.P", vcd("top"))
        self.assertEqual(empty["trace_names"]["mapping_status"], "omitted_no_declarations")
        crowded = vcd("top", *(
            "$var wire 1 i%d s%d $end" % (index, index) for index in range(MAX_TRACE_NAMES + 1)
        ))
        self.assertEqual(signal_naming("top", "top.P", crowded)["trace_names"]["mapping_status"],
                         "omitted_more_declarations_than_the_metadata_limit")
        for broken in ("", "$scope module top $end\n$var wire 1 ! clk $end\n", "$upscope $end\n"):
            with self.subTest(broken=broken):
                status = signal_naming("top", "top.P", broken)["trace_names"]["mapping_status"]
                self.assertTrue(status.startswith("omitted_unreadable_declarations"), status)
        with self.assertRaises(ValueError):
            declared_trace_paths("$scope module $end\n$enddefinitions $end\n")


class RequestNamingContractTest(unittest.TestCase):
    """End-to-end: a real Flow request gains the contract and rewrites no answer."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / "cadencerc").touch()
        self.flow = Flow(self.root / "job", self.root)
        self.count = 0

    def result(self, *events, waveform=None):
        self.count += 1
        directory = self.root / ("run-%d" % self.count)
        directory.mkdir()
        if waveform is not None:
            (directory / "cti.vcd").write_text(waveform)
        return {"run_dir": str(directory), "run_id": directory.name, "events": list(events),
                "outcome": "completed", "returncode": 0}

    def unresolved(self):
        return self.result(event(FIXTURE_TARGET, "initialized", "undetermined",
                                 raw_reason="time_limit"))

    def sst(self):
        return self.result(
            event(FIXTURE_TARGET, "sst", "undetermined", sst="1", trace_id="1", trace_length="2"),
            {"event": "trace", "tag": "SST", "waveform": "cti.vcd", "trace_id": "1"},
            waveform=vcd(
                FIXTURE_TOP,
                "$var wire 1 ! clk $end",
                "$scope module dut $end",
                "$var reg 3 # q [2:0] $end",
                "$upscope $end",
            ),
        )

    def request_context(self, state):
        return json.loads(Path(state["request"]).read_text(encoding="utf-8"))

    def test_request_states_the_elaborated_top_and_relative_paths(self):
        with patch("civ.helper_flow.runner.run", side_effect=[self.unresolved(), self.sst()]):
            state = self.flow.start(FIXTURE / "case.json")
        payload = self.request_context(state)
        naming = payload["context"]["signal_naming"]
        self.assertEqual(naming["elaborated_top"], FIXTURE_TOP)
        self.assertEqual(naming["property_namespace"]["original_target"], FIXTURE_TARGET)
        self.assertEqual(naming["trace_names"]["trace_to_expression_names"], {
            FIXTURE_TOP + ".clk": "clk", FIXTURE_TOP + ".dut.q": "dut.q",
        })
        self.assertEqual(payload["context"]["target"], FIXTURE_TARGET)
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["max_candidates"], 2)
        instructions = payload["instructions"]
        self.assertIn("context.signal_naming", instructions)
        self.assertIn("relative to the", instructions)
        self.assertIn("rewrites nothing", instructions)
        for operator in OPERATORS:
            self.assertNotIn(operator, instructions)

    def test_a_full_scope_path_answer_is_checked_natively_without_rewriting(self):
        expression = "%s.dut.q == 3'd0" % FIXTURE_TOP
        response = self.root / "response.json"
        response.write_text(json.dumps({"candidates": [{
            "id": "h_full_scope_path", "expression": expression,
            "rationale": "Taken from the waveform scope names.",
            "signals": ["%s.dut.q" % FIXTURE_TOP],
        }]}), encoding="utf-8")
        parse_error = self.result({
            "event": "tool_error",
            "message": "[ERROR (ENL002)] Unable to find signal %s.dut.q" % FIXTURE_TOP,
        })
        results = [self.unresolved(), self.sst(), parse_error, self.sst()]
        with patch("civ.helper_flow.runner.run", side_effect=results) as run:
            first = self.flow.start(FIXTURE / "case.json")
            second = self.flow.resume(response, first["request_sha256"])
        helper, = second["attempts"][0]["helpers"]
        # The exact model text reaches the tool and is recorded unchanged.
        self.assertEqual(helper["expression"], expression)
        self.assertIn(expression, run.call_args_list[2].kwargs["script"].read_text())
        # A parse error is an error, not a counterexample and not a refuted invariant.
        self.assertEqual(helper["verdict"], "error")
        self.assertEqual(helper["feedback"]["kind"], "tool_error")
        self.assertNotIn("trace", helper["feedback"])
        self.assertIn("ENL002", helper["feedback"]["messages"]["text"])
        self.assertEqual(second["admitted_helpers"], [])
        self.assertEqual(second["attempts"][0]["selected"], [])
        # The unchanged expression is carried into the next request as prior evidence.
        self.assertEqual(second["stage"], "awaiting_response")
        self.assertEqual(second["round"], 2)
        later = self.request_context(second)["context"]
        self.assertEqual(later["prior_helper_checks"][0]["expression"], expression)
        self.assertEqual(later["signal_naming"]["elaborated_top"], FIXTURE_TOP)
