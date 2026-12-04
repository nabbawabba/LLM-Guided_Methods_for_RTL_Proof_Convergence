"""Offline tests for the SERV hierarchy-only pilot adapter.

No Jasper, no model, no server. Native events and run directories below are
hand-written fixtures laid out the way `runner.run` writes them; they are not
evidence about the installed tool. Source checks read the pinned RTL only when a
local copy is present (CIV_SERV_RTL or the sibling review checkout).
"""

import hashlib
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

from civ import experiments, generation
from civ import serv_hierarchy as h
from civ import serv_hierarchy_request as bridge
from civ import serv_hierarchy_native as native
from optional_paths import beside

REPO = Path(__file__).resolve().parents[1]
RTL = Path(os.environ.get("CIV_SERV_RTL") or beside(REPO, 2, "benchmark-review-2026-11-11", "sources",
                                                       "gipsyh_cill-exp", "serv", "rtl"))
D = h.DECODE
LOCAL_PARAMETERS = {"MDU": "1'b0", "PRE_REGISTER": "1'b1"}


def roster(phase):
    return {"event": "h_rosters", "phase": phase, "asserts": " ".join(h.TARGETS.values()),
            "assumes": " ".join(h.ASSUMPTIONS)}


def cut_events(boundary=D, stopped=None, extra_free=()):
    cpu = boundary.instance.rsplit(".", 1)[0]
    events, base_free = [], "clock check ibus_rdt ibus_ack dbus_rdt dbus_ack"
    for phase in ("before", "after"):
        for port in boundary.ports:
            events.append({"event": "h_port", "phase": phase, "port": port.name,
                           "width": str(port.width), "port_type": port.direction,
                           "equiv": f"{boundary.instance}.{port.name} {cpu}.{h._base(port.parent_net)}"})
        events.append(roster(phase))
        events.append({"event": "h_hierarchy", "phase": phase,
                       "instances": " ".join(("testbench",) + h.HIERARCHY)})
    names = [f"{boundary.instance}.{p.name}" for p in boundary.outputs] if stopped is None else stopped
    events.append({"event": "h_cut", "phase": "before", "stopats": "", "env_stopats": "",
                   "free_inputs": base_free})
    events.append({"event": "h_cut", "phase": "after", "stopats": " ".join(names), "env_stopats": "",
                   "free_inputs": " ".join([base_free, *names, *extra_free])})
    return events


def init_events(prefix, initialised=()):
    events = []
    for bit in h.expected_state_bits(D):
        value = "1'b0" if bit in initialised else "X"
        events.append({"event": "h_connected_init", "signal": prefix + bit, "value": value})
        if bit not in initialised:
            events.append({"event": "h_connected_x", "signal": prefix + bit, "value": "X"})
    return events


def provider_context_events():
    events = [{"event": "h_local_parameter", "name": n, "value": v} for n, v in D.parameters]
    events.append({"event": "h_local_context", "inputs": "clk i_wb_rdt[31:2] i_wb_en",
                   "outputs": " ".join(p.name for p in D.outputs), "flops": "",
                   "constants": "", "asserts": "", "assumes": "", "stopats": "",
                   "env_stopats": "", "free_inputs": "clk i_wb_en i_wb_rdt"})
    events += [{"event": "h_local_port", "port": p.name, "width": str(p.width),
                "port_type": p.direction} for p in D.ports]
    for phase in ("before", "after"):
        for bit in h.expected_state_bits(D):
            for name in ("h_local_x", "h_local_init"):
                events.append({"event": name, "phase": phase, "signal": bit, "value": "X"})
    return events


def result_event(prop, kind, status="proven", **fields):
    event = {"event": "property", "property": prop, "query_kind": kind, "raw_reason": status,
             "status": status, "validity_status": status, "target_bound": "0", "helper": "0",
             "sst": "0", "trace_length": "0"}
    event.update(fields)
    return event


def policy(purpose, seconds):
    return {"event": "proof_policy", "purpose": purpose, "prove_time_limit": f"{seconds}s",
            "engine_mode": "auto"}


SERV_CONTEXT = {"event": "serv_context", "original_targets": " ".join(h.TARGETS.values()),
                "original_assumptions": " ".join(h.ASSUMPTIONS), "init_state": "serv.init"}


def edit_json(path, change):
    data = json.loads(Path(path).read_text())
    change(data)
    Path(path).write_text(json.dumps(data))


class Workspace:
    """A temporary workspace with one prepared job and runner-shaped run directories."""

    def __init__(self, root):
        self.workspace = Path(root).resolve() / "ws"
        self.job = self.workspace / "artifacts" / "serv-hierarchy" / "job"
        prepared = self.job / "prepared"
        prepared.mkdir(parents=True)
        files = {"b0.tcl": b"# b0\n", "load.tcl": b"# load\n"}
        for name, data in files.items():
            (prepared / name).write_bytes(data)
        case = {"schema_version": 1, "case_id": "serv_insn_add", "scope": "unbounded_safety",
                "original_targets": list(h.TARGETS.values()), "b0_script": "b0.tcl",
                "inputs": {n: hashlib.sha256(d).hexdigest() for n, d in files.items()},
                "environment": ["load.tcl"], "settings": native.suite_manifest()["settings"]}
        (prepared / "case.json").write_text(json.dumps(case))
        (self.job / "job.json").write_text(json.dumps({
            "adapter": native.ADAPTER, "case_id": "serv_insn_add", "boundary": "decode",
            "prepared_case_sha256": native.digest((prepared / "case.json").read_bytes())}))
        self.count = 0

    def run(self, phase, script, events, extra=None):
        self.count += 1
        phase_dir = self.job / "phases" / f"{phase}-{self.count:012x}"
        phase_dir.mkdir(parents=True)
        for name, data in (extra or {}).items():
            (phase_dir / name).write_bytes(data)
        (phase_dir / "script.tcl").write_bytes(script)
        run_id = f"run-{phase}-{self.count}"
        run_dir = self.workspace / "artifacts" / "runs" / run_id
        run_dir.mkdir(parents=True)
        budget = native.BUDGETS[phase]
        (run_dir / "manifest.json").write_text(json.dumps({
            "run_id": run_id, "label": native.phase_label(self.job, phase),
            "script": str((phase_dir / "script.tcl").resolve()), "script_sha256": native.digest(script),
            "engine_jobs": budget["engine_jobs"], "watchdog_seconds": budget["watchdog_seconds"]}))
        (run_dir / "result.json").write_text(json.dumps({
            "run_id": run_id, "run_dir": str(run_dir), "outcome": "completed", "returncode": 0,
            "error": None, "events": events, "sources_changed": False, "artifact_errors": [],
            "retained_slot": None, "elapsed_seconds": 1.0}))
        self.write_events(run_dir, events)
        (run_dir / "helper-native.json").write_text(json.dumps({"version": "2024.12"}))
        return phase_dir, {"run_id": run_id, "run_dir": str(run_dir)}

    @staticmethod
    def write_events(run_dir, events):
        (Path(run_dir) / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))

    def edit_events(self, call, change):
        """Rewrite result.json and events.jsonl consistently, as a forger would."""
        run_dir = Path(call["run_dir"])
        result = json.loads((run_dir / "result.json").read_text())
        result["events"] = change(result["events"])
        (run_dir / "result.json").write_text(json.dumps(result))
        self.write_events(run_dir, result["events"])


class BoundaryTables(unittest.TestCase):
    def test_decode_shape(self):
        self.assertEqual(len(D.outputs), 44)
        self.assertEqual(D.output_bits, 57)
        self.assertEqual([p.name for p in D.inputs], ["clk", "i_wb_rdt", "i_wb_en"])
        self.assertEqual(D.state_bits, 14)
        self.assertEqual(len(h.expected_state_bits(D)), 14)
        self.assertEqual(D.constant_outputs, ("o_mdu_op",))

    def test_alu_shape(self):
        self.assertEqual(h.ALU.output_bits, 2)
        self.assertEqual(h.ALU.state_bits, 2)
        self.assertEqual(sum(p.width for p in h.ALU.inputs if p.name != "clk"), 13)

    @unittest.skipUnless((RTL / "serv_decode.v").is_file(), "pinned SERV RTL not available")
    def test_tables_match_pinned_source(self):
        top = (RTL / "serv_top.v").read_text()
        for boundary in (D, h.ALU):
            result = h.verify_source(boundary, (RTL / boundary.source_file).read_text(), top)
            self.assertTrue(result["instantiation_matches"])

    def test_source_mismatch_refused(self):
        module = "module serv_alu #(parameter W = 1, parameter B = W-1) (input wire clk, output wire o_rd); endmodule"
        with self.assertRaises(h.Refused):
            h.verify_source(h.ALU, module, "serv_alu #(.W (W)) alu (.clk (clk), .o_rd (alu_rd));")


class Expressions(unittest.TestCase):
    def test_single_cycle_interface_only(self):
        self.assertEqual(h.check_expression("!o_rd_alu_en || !o_rd_mem_en", D),
                         ("o_rd_alu_en", "o_rd_mem_en"))
        self.assertEqual(h.check_expression("o_ctrl_jal_or_jalr == (o_branch_op && !o_cond_branch)", D),
                         ("o_branch_op", "o_cond_branch", "o_ctrl_jal_or_jalr"))
        for bad in ("opcode == 5'b01100", "clk", "wrapper.uut.cpu.decode.o_rd_op",
                    "@(posedge clk) o_rd_op", "disable iff (i_wb_en) o_rd_op",
                    "$display(o_rd_op)", "o_rd_op; o_dbus_en", "1'b1", "o_rd_op = 1'b1",
                    "$past(opcode)", "o_rd_op } {"):
            with self.assertRaises(h.Refused, msg=bad) as caught:
                h.check_expression(bad, D)
            self.assertNotIsInstance(caught.exception, h.TemporalUnsupported, msg=bad)

    def test_temporal_is_explicitly_unsupported(self):
        for expr in ("$past(i_wb_en) || o_rd_op", "o_rd_op ##1 o_dbus_en", "o_rd_op |-> o_dbus_en",
                     "o_rd_op |=> o_dbus_en", "o_rd_op [*2]", "o_rd_op [=2]",
                     "o_rd_op throughout o_dbus_en", "o_rd_op -> o_dbus_en",
                     "o_rd_op ##[1:$] o_dbus_en", "$stable(o_rd_op)", "o_rd_op and o_dbus_en"):
            with self.assertRaises(h.TemporalUnsupported, msg=expr):
                h.check_expression(expr, D)

    def test_bind_preserves_text(self):
        expr = "((o_immdec_en[3] == 1'b1) && (o_alu_rd_sel != 3'b000)) ? o_rd_op : !i_wb_en"
        bound = h.bind(expr, D, "consumer")
        expected = expr
        for name in ("o_immdec_en", "o_alu_rd_sel", "o_rd_op", "i_wb_en"):
            expected = expected.replace(name, f"{D.instance}.{name}")
        self.assertEqual(bound, expected)
        self.assertEqual(h.bind(expr, D, "provider"), expr)
        self.assertIn("wrapper.uut.cpu.decode.i_wb_rdt[6:2]",
                      h.bind("i_wb_rdt[6:2] != 5'b0 || o_rd_op", D, "consumer"))
        with self.assertRaises(h.TemporalUnsupported):
            h.bind("$past(o_rd_op)", D, "consumer")


class CutChecks(unittest.TestCase):
    def test_full_cut_accepted(self):
        summary = h.check_cut(cut_events(), D)
        self.assertEqual((summary["outputs_cut"], summary["output_bits_cut"]), (44, 57))
        self.assertEqual(summary["inputs_retained"], ["clk", "i_wb_rdt", "i_wb_en"])
        self.assertIn("one `stopat` per output port path", summary["implementation"])
        self.assertIn("o_mdu_op", summary["alias_closures"])
        self.assertEqual(summary["source_constant_outputs"], ["o_mdu_op"])

    def test_alias_and_bit_names_accepted(self):
        names = [f"wrapper.uut.cpu.{h._base(p.parent_net)}" for p in D.outputs]
        names[0] += "[0]"
        self.assertEqual(h.check_cut(cut_events(stopped=names), D)["outputs_cut"], 44)

    def test_missing_extra_or_input_cut_refused(self):
        outputs = [f"{D.instance}.{p.name}" for p in D.outputs]
        for stopped in (outputs[1:], [o for o in outputs if not o.endswith("o_mdu_op")],
                        outputs + ["wrapper.uut.cpu.cnt_en"], outputs + [f"{D.instance}.i_wb_en"]):
            with self.assertRaises(h.Refused):
                h.check_cut(cut_events(stopped=stopped), D)
        with self.assertRaises(h.Refused):
            h.check_cut(cut_events(extra_free=("wrapper.uut.cpu.cnt_en",)), D)

    @staticmethod
    def replaced(port, names):
        out = [f"{D.instance}.{p.name}" for p in D.outputs if p.name != port]
        return out + names

    def test_partial_vector_cut_refused(self):
        for names in ([f"{D.instance}.o_alu_bool_op[0]"],
                      ["wrapper.uut.cpu.immdec_en[3:1]"],
                      # bits split across two alias names are not counted as full
                      [f"{D.instance}.o_alu_rd_sel[2]", "wrapper.uut.cpu.alu_rd_sel[1:0]"]):
            port = "o_alu_bool_op" if "bool" in names[0] else (
                "o_immdec_en" if "immdec" in names[0] else "o_alu_rd_sel")
            with self.assertRaises(h.Refused, msg=names):
                h.check_cut(cut_events(stopped=self.replaced(port, names)), D)

    def test_full_bit_coverage_accepted(self):
        for port, names in (
            ("o_alu_bool_op", [f"{D.instance}.o_alu_bool_op[1]", f"{D.instance}.o_alu_bool_op[0]"]),
            ("o_immdec_en", ["wrapper.uut.cpu.immdec_en[3:0]"]),
            ("o_alu_rd_sel", ["wrapper.uut.cpu.alu_rd_sel[2]", "wrapper.uut.cpu.alu_rd_sel[1:0]"]),
        ):
            summary = h.check_cut(cut_events(stopped=self.replaced(port, names)), D)
            self.assertEqual(summary["coverage_by_output"][port], "all_bits")
            self.assertEqual(summary["output_bits_cut"], 57)
        self.assertEqual(set(h.check_cut(cut_events(), D)["coverage_by_output"].values()), {"unindexed"})

    def test_declared_range_respected(self):
        port = h.Port("x", 30, "output", "x", (), 2)
        self.assertEqual(h.full_cut(["p.x[31:2]"], {"p.x"}, port), "all_bits")
        self.assertIsNone(h.full_cut(["p.x[29:0]"], {"p.x"}, port))
        self.assertIsNone(h.full_cut(["q.x"], {"p.x"}, port))

    def test_hierarchy_retained(self):
        self.assertEqual(h.check_hierarchy(cut_events())["unmatched_source_paths"], [])
        events = [e for e in cut_events() if not (e["event"] == "h_hierarchy" and e["phase"] == "after")]
        events.append({"event": "h_hierarchy", "phase": "after", "instances": "testbench"})
        with self.assertRaises(h.Refused):
            h.check_hierarchy(events)
        empty = [dict(e, instances="") if e["event"] == "h_hierarchy" else e for e in cut_events()]
        with self.assertRaises(h.Refused):
            h.check_hierarchy(empty)


class InitAndProvider(unittest.TestCase):
    def test_init_relation(self):
        self.assertEqual(h.init_relation(init_events(D.instance + "."), D)["relation"], "equal_all_free")
        self.assertEqual(h.init_relation(init_events("testbench." + D.instance + "."), D)["relation"],
                         "equal_all_free")
        self.assertEqual(h.init_relation(init_events(D.instance + ".", ("op20",)), D)["relation"],
                         "local_superset")
        with self.assertRaises(h.Refused):
            h.init_relation([], D)

    def test_provider_context(self):
        self.assertEqual(h.check_provider_context(provider_context_events(), D)["state_bits_all_x"], 14)
        events = provider_context_events()
        events[0] = {"event": "h_local_parameter", "name": "MDU", "value": "1'b1"}
        with self.assertRaises(h.Refused):
            h.check_provider_context(events, D)
        events = [e for e in provider_context_events() if e.get("signal") != "imm30"]
        with self.assertRaises(h.Refused):
            h.check_provider_context(events, D)

    def test_literal_value(self):
        self.assertEqual([h.literal_value(v) for v in ("1'b1", "1", "32'd0", "8'h_f")], [1, 1, 0, 15])


class ProviderCertification(unittest.TestCase):
    """Import only what the retained provider run re-derives."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Workspace(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def provider_run(self, entries, contract_events):
        data = json.dumps({"contracts": entries}).encode()
        source = Path(self.tmp.name) / f"candidates-{self.ws.count}.json"
        source.write_bytes(data)
        supported, _ = native.load_contracts(source, D)
        events = provider_context_events() + [
            policy("smoke", 10), result_event("<embedded>::civ_hs_pulse", "provider_smoke", "covered"),
            result_event("<embedded>::civ_hs_level", "provider_smoke", "covered"),
            policy("contract", 30), *contract_events]
        phase_dir, call = self.ws.run("provider", native.provider_script(self.ws.job, D, supported),
                                      events, extra={native.CONTRACTS_FILE: data})
        record = native.provider_record(self.ws.job, phase_dir, self.ws.workspace, call)
        return phase_dir, call, record

    def proved_run(self):
        return self.provider_run([{"name": "a", "expression": "!o_mdu_op"}],
                                 [result_event("civ_hp_a", "provider_contract")])

    def load(self, phase_dir, boundary=D):
        return native.load_certified(self.ws.job, [phase_dir], boundary, self.ws.workspace)

    def test_baseline_import(self):
        phase_dir, _, record = self.proved_run()
        self.assertTrue(record["usable"], record["problems"])
        (contract,) = self.load(phase_dir)
        self.assertEqual(contract["consumer_expression"], "!wrapper.uut.cpu.decode.o_mdu_op")
        self.assertEqual(contract["local_parameters"], LOCAL_PARAMETERS)

    def test_expression_changed_in_retained_candidates(self):
        phase_dir, _, _ = self.proved_run()
        (phase_dir / native.CONTRACTS_FILE).write_text(
            json.dumps({"contracts": [{"name": "a", "expression": "!o_rd_op"}]}))
        with self.assertRaises(ValueError):
            self.load(phase_dir)

    def test_expression_changed_in_record_claim(self):
        phase_dir, _, _ = self.proved_run()
        edit_json(phase_dir / "record.json", lambda r: r["certified"][0].update(expression="!o_rd_op"))
        with self.assertRaises(ValueError):
            self.load(phase_dir)

    def test_event_from_other_query(self):
        for change in (
            lambda es: [dict(e, property="civ_hp_b") if e.get("property") == "civ_hp_a" else e for e in es],
            lambda es: [dict(e, query_kind="provider_smoke") if e.get("property") == "civ_hp_a" else e
                        for e in es],
            lambda es: [dict(e, helper="1") if e.get("property") == "civ_hp_a" else e for e in es],
            lambda es: [dict(e, target_bound="20") if e.get("property") == "civ_hp_a" else e for e in es],
            lambda es: es + [result_event("civ_hp_a", "abstract_consumer")],
        ):
            phase_dir, call, _ = self.proved_run()
            self.ws.edit_events(call, change)
            with self.assertRaises(ValueError):
                self.load(phase_dir)

    def test_refuted_contract_not_imported(self):
        phase_dir, _, record = self.provider_run(
            [{"name": "a", "expression": "!o_mdu_op"}],
            [result_event("civ_hp_a", "provider_contract", "cex", trace_length="3", trace_id="1")])
        self.assertEqual(record["contracts"][0]["verdict"], "local_cex")
        with self.assertRaises(ValueError):
            self.load(phase_dir)

    def test_other_boundary(self):
        phase_dir, _, _ = self.proved_run()
        with self.assertRaises(ValueError):
            self.load(phase_dir, h.ALU)
        edit_json(self.ws.job / "job.json", lambda r: r.update(boundary="alu"))
        with self.assertRaises(ValueError):
            self.load(phase_dir, h.ALU)

    def test_init_missing(self):
        phase_dir, call, _ = self.proved_run()
        self.ws.edit_events(call, lambda es: [e for e in es if e.get("event") != "h_local_x"])
        with self.assertRaises(ValueError):
            self.load(phase_dir)

    def test_dirty_or_unbound_run(self):
        mutations = (
            lambda call: edit_json(Path(call["run_dir"]) / "result.json", lambda r: r.update(outcome="tool_error")),
            lambda call: edit_json(Path(call["run_dir"]) / "manifest.json", lambda r: r.update(script_sha256="0" * 64)),
            lambda call: edit_json(Path(call["run_dir"]) / "manifest.json", lambda r: r.update(watchdog_seconds=999)),
            lambda call: Workspace.write_events(call["run_dir"], []),
            lambda call: (Path(call["run_dir"]) / "helper-native.json").unlink(),
        )
        for mutate in mutations:
            phase_dir, call, _ = self.proved_run()
            mutate(call)
            with self.assertRaises((ValueError, OSError)):
                self.load(phase_dir)

    def test_run_outside_workspace_refused(self):
        phase_dir, call, _ = self.proved_run()
        edit_json(phase_dir / "record.json", lambda r: r["call"].update(run_dir="/elsewhere/run"))
        with self.assertRaises(ValueError):
            self.load(phase_dir)

    def test_temporal_candidate_recorded_never_rendered(self):
        entries = [{"name": "a", "expression": "!o_mdu_op"},
                   {"name": "t", "expression": "$past(i_wb_en) || o_rd_op"}]
        phase_dir, _, record = self.provider_run(entries, [result_event("civ_hp_a", "provider_contract")])
        verdicts = {c["name"]: c["verdict"] for c in record["contracts"]}
        self.assertEqual(verdicts, {"a": "proved", "t": native.UNSUPPORTED})
        self.assertNotIn("$past", (phase_dir / "script.tcl").read_text())
        self.assertEqual([c["name"] for c in self.load(phase_dir)], ["a"])
        # A forged proof record for the temporal candidate is refused, not imported.
        phase_dir, call, _ = self.provider_run(entries, [result_event("civ_hp_a", "provider_contract")])
        self.ws.edit_events(call, lambda es: es + [result_event("civ_hp_t", "provider_contract")])
        with self.assertRaises(ValueError):
            self.load(phase_dir)


# Exactly as the fresh native consumer runs returned it (bare cut and C import).
NATIVE_MODULE_RECORD = {"event": "h_query", "id": "module", "status": "ok",
                        "raw": "serv_decode:(PRE_REGISTER=1'b1,MDU=1'b0)", "message": ""}


class ConsumerTransfer(unittest.TestCase):
    CONTRACT = {"name": "a", "expression": "!o_mdu_op", "assume": "civ_hc_a",
                "consumer_expression": "!wrapper.uut.cpu.decode.o_mdu_op",
                "provider_phase": "/p", "provider_run_id": "r", "provider_script_sha256": "s",
                "local_parameters": LOCAL_PARAMETERS}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Workspace(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def evidence(self, contracts, clock="clock wrapper.clock", module="serv_decode",
                 mdu="1'b0", status="proven", module_records=None):
        assumes = list(h.ASSUMPTIONS) + [f"<embedded>::{c['assume']}" for c in contracts]
        if module_records is None:
            module_records = [{"event": "h_query", "id": "module", "status": "ok", "raw": module}]
        events = [SERV_CONTEXT, *cut_events(), *module_records,
                  {"event": "h_query", "id": "clk_equiv", "status": "ok", "raw": clock},
                  {"event": "h_connected_parameter", "name": "MDU", "value": mdu},
                  {"event": "h_connected_parameter", "name": "PRE_REGISTER", "value": "1'b1"},
                  *init_events(D.instance + "."),
                  {"event": "h_assumes", "assumes": " ".join(assumes)}, policy("consumer", 60)]
        extra = {"trace_length": "4", "trace_id": "1"} if status == "cex" else {}
        events += [result_event(t, "abstract_consumer", status, **extra) for t in h.TARGETS.values()]
        if status == "cex":
            events.append({"event": "h_trace", "property": h.TARGETS["rd"], "trace_id": "1",
                           "waveform": "civ-trace-0.vcd"})
        phase_dir, call = self.ws.run("consumer", native.consumer_script(self.ws.job, D, contracts), events)
        return native.consumer_evidence(self.ws.job, phase_dir, self.ws.workspace, call, contracts)

    def test_bare_probe_needs_no_transfer(self):
        result = self.evidence([], clock="", module="")
        self.assertTrue(result["usable"])
        self.assertIsNone(result["transfer"])
        self.assertTrue(result["whole_case_proved"])

    def test_closed_transfer_attributes_proof(self):
        result = self.evidence([self.CONTRACT])
        self.assertTrue(result["transfer"]["closed"], result["transfer"])
        self.assertEqual(result["targets"]["rd"]["verdict"], "proved")

    def test_unclosed_transfer_blocks_attribution(self):
        for kwargs in ({"clock": "wrapper.uut.cpu.clk"}, {"module": "serv_alu"}, {"mdu": "1'b1"}):
            result = self.evidence([self.CONTRACT], **kwargs)
            self.assertFalse(result["transfer"]["closed"], kwargs)
            self.assertFalse(result["usable"])
            self.assertFalse(result["whole_case_proved"])
            self.assertEqual({t["verdict"] for t in result["targets"].values()}, {"pending"})

    def test_native_parameterized_module_readback_closes_transfer(self):
        result = self.evidence([self.CONTRACT], module_records=[NATIVE_MODULE_RECORD])
        self.assertTrue(result["transfer"]["closed"], result["transfer"])
        readback = result["checks"]["module_readback"]
        self.assertEqual(readback["raw"], NATIVE_MODULE_RECORD["raw"])
        self.assertEqual((readback["form"], readback["parameters"]),
                         ("parameterized", {"PRE_REGISTER": "1'b1", "MDU": "1'b0"}))
        self.assertEqual(result["targets"]["rd"]["verdict"], "proved")
        self.assertTrue(result["whole_case_proved"])

    def test_module_readback_still_needs_separate_parameters(self):
        # The suffix matches, but the separate native parameter readback does not.
        for module in (NATIVE_MODULE_RECORD["raw"], "serv_decode"):
            result = self.evidence([self.CONTRACT], module=module, mdu="1'b1")
            self.assertFalse(result["transfer"]["closed"], module)
            self.assertIn("connected parameters were not read back", result["transfer"]["missing"])

    def test_bad_module_readback_blocks_attribution(self):
        bad = ("serv_alu:(PRE_REGISTER=1'b1,MDU=1'b0)", "serv_decode:(PRE_REGISTER=1'b0,MDU=1'b0)",
               "serv_decode:(PRE_REGISTER=1'b1)", "serv_decode:(PRE_REGISTER=1'b1,MDU=1'b0,W=1)",
               "serv_decode:(PRE_REGISTER=1'b1,MDU=1'b0,MDU=1'b0)",
               "serv_decode:(PRE_REGISTER=1'b1,MDU=1'b0,MDU=1'b1)",
               "serv_decode:(PRE_REGISTER=1'b1,MDU=1'b0)x", "xserv_decode:(PRE_REGISTER=1'b1,MDU=1'b0)",
               "top.serv_decode", "serv_decode:()", "serv_decode:(PRE_REGISTER=1'b1, MDU=1'b0)",
               "serv_decode:(PRE_REGISTER=yes,MDU=1'b0)", "serv_decode serv_decode", " serv_decode", "")
        for raw in bad:
            result = self.evidence([self.CONTRACT], module=raw)
            self.assertFalse(result["checks"]["module"], raw)
            self.assertFalse(result["transfer"]["closed"], raw)
            self.assertEqual({t["verdict"] for t in result["targets"].values()}, {"pending"}, raw)
        for records in ([NATIVE_MODULE_RECORD, NATIVE_MODULE_RECORD], [],
                        [dict(NATIVE_MODULE_RECORD, status="error")]):
            result = self.evidence([self.CONTRACT], module_records=records)
            self.assertFalse(result["transfer"]["closed"], records)

    def test_module_identity_parser(self):
        events = [NATIVE_MODULE_RECORD]
        self.assertEqual(native.module_identity(events, D)["form"], "parameterized")
        bare = native.module_identity([dict(NATIVE_MODULE_RECORD, raw="serv_decode")], D)
        self.assertEqual((bare["ok"], bare["form"], bare["parameters"]), (True, "bare", None))
        wrong = native.module_identity([dict(NATIVE_MODULE_RECORD, raw="serv_alu")], D)
        self.assertFalse(wrong["ok"])
        self.assertIn("serv_alu", wrong["problem"])

    def test_abstract_cex_needs_only_the_cut(self):
        result = self.evidence([self.CONTRACT], clock="", status="cex")
        self.assertFalse(result["usable"])
        self.assertTrue(result["cut_valid"])
        self.assertEqual(result["targets"]["rd"]["verdict"], "abstract_cex_unresolved")
        self.assertEqual(result["targets"]["rd"]["trace"]["waveform"], "civ-trace-0.vcd")

    def test_script_must_match_contracts(self):
        events = [SERV_CONTEXT, *cut_events()]
        phase_dir, call = self.ws.run("consumer", native.consumer_script(self.ws.job, D, []), events)
        with self.assertRaises(ValueError):
            native.consumer_evidence(self.ws.job, phase_dir, self.ws.workspace, call, [self.CONTRACT])


class ReplayClassification(unittest.TestCase):
    PLAN = {"sequence": "(reset) ##1 (!reset && (checker_inst.spec_rd_wdata != rvfi_rd_wdata))"}
    COVER = "<embedded>::civ_h_replay"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Workspace(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def classify(self, record_fields=None, cover=COVER, records=1, plan=None):
        record = result_event(self.COVER, "replay", "unreachable")
        record.update(record_fields or {})
        events = [SERV_CONTEXT, roster("replay"), {"event": "h_replay_cover", "property": cover},
                  policy("replay", 60)] + [record] * records
        phase_dir, call = self.ws.run("replay", native.replay_script(self.ws.job, self.PLAN["sequence"]),
                                      events)
        return native.replay_evidence(self.ws.job, phase_dir, self.ws.workspace, call, plan or self.PLAN)

    def test_conclusive(self):
        self.assertEqual(self.classify()["verdict"], "spurious_for_this_projection")
        covered = {"status": "covered", "validity_status": "covered", "raw_reason": "covered"}
        self.assertEqual(self.classify(covered)["verdict"], "original_violation_witness")

    def test_not_conclusive_is_unknown(self):
        cases = (
            ({"target_bound": "12"}, {}),
            ({"helper": "1"}, {}),
            ({"sst": "2"}, {}),
            ({"status": "undetermined", "validity_status": "undetermined", "raw_reason": "time_limit"}, {}),
            ({"validity_status": "undetermined"}, {}),
            ({"raw_reason": "determined"}, {}),
            ({}, {"cover": "<embedded>::other_cover"}),
            ({}, {"records": 2}),
            ({}, {"records": 0}),
        )
        for fields, kwargs in cases:
            self.assertEqual(self.classify(fields, **kwargs)["verdict"], "unknown", (fields, kwargs))

    def test_other_sequence_refused(self):
        with self.assertRaises(ValueError):
            self.classify(plan={"sequence": "(reset)"})


class Replay(unittest.TestCase):
    VCD = """$scope module testbench $end
$var wire 1 ! clock $end
$var wire 1 " reset $end
$scope module wrapper $end
$scope module uut $end
$scope module cpu $end
$var wire 1 # rd_alu_en $end
$scope module decode $end
$var wire 3 $ o_alu_rd_sel [2:0] $end
$upscope $end
$upscope $end
$upscope $end
$upscope $end
$upscope $end
$enddefinitions $end
#0
0!
1"
0#
b1 $
#5
1!
#10
0!
0"
1#
bx01 $
#15
1!
"""

    def test_vcd_and_cover(self):
        wanted = {p for paths in h.replay_paths(D).values() for p in paths}
        samples = h.vcd_samples(self.VCD, wanted, 2)
        self.assertEqual(samples[0]["testbench.wrapper.uut.cpu.decode.o_alu_rd_sel"], "001")
        sequence, pinned, unresolved = h.replay_cover(samples, D, "rd")
        self.assertTrue(sequence.startswith("(reset && "))
        self.assertIn("wrapper.uut.cpu.decode.o_alu_rd_sel == 3'b001", sequence)
        self.assertIn("wrapper.uut.cpu.decode.o_rd_alu_en == 1'b1", sequence)
        self.assertTrue(sequence.endswith(h.VIOLATIONS["rd"] + "))"))
        self.assertIsNone(pinned[1]["o_alu_rd_sel"])
        self.assertEqual(len(unresolved), 2 * 44 - 3)

    def test_frame_zero_must_be_reset(self):
        with self.assertRaises(h.Refused):
            h.replay_cover(({"testbench.reset": "0"},), D, "pc")


class NativeRendering(unittest.TestCase):
    JOB = Path("/nonexistent/job")

    def test_consumer_script(self):
        contract = {"assume": "civ_hc_a", "consumer_expression": h.bind("!o_mdu_op", D, "consumer")}
        text = native.consumer_script(self.JOB, D, [contract]).decode()
        self.assertIn("set civ_outputs {" + " ".join(p.name for p in D.outputs) + "}", text)
        self.assertIn("foreach civ_port $civ_outputs { stopat ${civ_inst}.$civ_port }", text)
        self.assertIn("assume -name civ_hc_a {!wrapper.uut.cpu.decode.o_mdu_op}", text)
        self.assertIn("set civ_reason [prove -property $original_targets]", text)
        self.assertLess(text.index("civ_h_facts after"), text.index("assume -name civ_hc_a"))

    def test_provider_script(self):
        text = native.provider_script(self.JOB, D, [{"name": "a", "expression": "!o_mdu_op"}]).decode()
        self.assertIn("elaborate -top serv_decode", text)
        self.assertIn("reset -init_state " + native.runner.tcl_string(native.EMPTY_INIT), text)
        self.assertIn("cover -name civ_hs_pulse {i_wb_en ##1 !i_wb_en}", text)
        self.assertIn("assert -name civ_hp_a {!o_mdu_op}", text)
        self.assertNotIn("assume -name", text)
        self.assertFalse(any(line.startswith("stopat ") for line in text.splitlines()))

    def test_policy(self):
        events = [policy("smoke", 10), policy("contract", 30)]
        self.assertTrue(native.policy_ok({"events": events}, "provider"))
        self.assertFalse(native.policy_ok({"events": events[:1]}, "provider"))

    def test_contract_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "contracts.json"
            path.write_text(json.dumps({"contracts": [{"name": "a", "expression": "opcode[4]"}]}))
            with self.assertRaises(h.Refused):
                native.load_contracts(path, D)
            path.write_text(json.dumps({"contracts": [{"name": "a", "expression": "!o_mdu_op"}]}))
            supported, unsupported = native.load_contracts(path, D)
            self.assertEqual((supported[0]["ports"], unsupported), (("o_mdu_op",), []))


class Suite(unittest.TestCase):
    def test_manifest(self):
        suite = native.suite_manifest()
        ids = [c["case_id"] for c in suite["cases"]]
        # The six development cases, then the transfer cases frozen before evaluation (ANDI and SB, then SLT).
        transfer = ("andi", "sb", "slt")
        self.assertEqual(ids, [f"serv_insn_{i}" for i in ("add", "xori", "srai", "bge", "jalr", "sw") + transfer])
        for case in suite["cases"]:
            self.assertIn(f"insn_{case['insn']}.v", suite["riscv_formal"]["vendor"])
            self.assertTrue(case["problems"])
        experiments.Settings.from_json(suite["settings"])
        legacy = json.loads((native.SUITE.parent / "serv_insn_add" / "manifest.json").read_text())
        self.assertEqual(suite["original_targets"], [f"<embedded>::{t}" for t in legacy["targets"]])
        self.assertEqual(suite["original_targets"], list(h.TARGETS.values()))
        self.assertEqual(suite["original_assumption_count"], len(h.ASSUMPTIONS))
        self.assertEqual(suite["riscv_formal"]["commit"], legacy["riscv_formal"]["commit"])
        self.assertEqual(suite["riscv_formal"]["vendor"]["insn_add.v"]["sha256"],
                         legacy["riscv_formal"]["vendor"]["insn_add.v"]["sha256"])

    def test_legacy_vendor_reused(self):
        prepare = runpy.run_path(str(native.SUITE / "prepare.py"))
        # vendor_bytes checks the pinned SHA-256; the legacy copy serves ADD and COPYING.
        self.assertEqual(len(prepare["vendor_bytes"]("insn_add.v")), 2375)
        self.assertEqual(len(prepare["vendor_bytes"]("COPYING.riscv-formal")), 757)

    def test_legacy_prepare_pinned(self):
        prepare = runpy.run_path(str(native.SUITE / "prepare.py"))
        legacy_path = native.SUITE.parent / "serv_insn_add" / "prepare.py"
        self.assertEqual(hashlib.sha256(legacy_path.read_bytes()).hexdigest(),
                         native.suite_manifest()["legacy_prepare_sha256"])
        self.assertTrue(callable(prepare["legacy"]()["adapt_wrapper"]))

    def test_modified_legacy_refused_without_executing(self):
        prepare = runpy.run_path(str(native.SUITE / "prepare.py"))
        module_globals = prepare["legacy"].__globals__
        original = module_globals["LEGACY"]
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "executed"
            (Path(directory) / "prepare.py").write_text(
                f"open({str(marker)!r}, 'w').write('ran')\n")
            module_globals["LEGACY"] = Path(directory)
            try:
                with self.assertRaises(ValueError):
                    prepare["legacy"]()
            finally:
                module_globals["LEGACY"] = original
            self.assertFalse(marker.exists())

    def test_empty_init(self):
        self.assertEqual(native.EMPTY_INIT.stat().st_size, 0)


# Two-frame consumer CEX: decoder outputs at the instance, inputs only as parent nets.
GATE_VCD = """$scope module testbench $end
$var wire 1 ! clock $end
$var wire 1 " reset $end
$scope module wrapper $end
$scope module uut $end
$scope module cpu $end
$var wire 32 % i_wb_rdt [31:0] $end
$var wire 1 & wb_ibus_ack $end
$scope module decode $end
$var wire 1 # o_rd_op $end
$var wire 3 $ o_alu_rd_sel [2:0] $end
$upscope $end
$upscope $end
$upscope $end
$upscope $end
$upscope $end
$enddefinitions $end
#0
0!
1"
1#
b1 $
b11111111111111111111111111111101 %
0&
#5
1!
#10
0!
0"
0#
bx01 $
bx100 %
1&
#15
1!
"""
# Test strings, not proposed contracts. Names follow the bridge's deterministic rule.
CANDIDATES = (("true", "c_true", "o_rd_op == 1'b0", ["o_rd_op"]),
              ("taut", "c_taut", "o_rd_op == o_rd_op", ["o_rd_op"]),
              ("hold", "c_hold", "(i_wb_en == 1'b0) |=> (o_rd_op == $past(o_rd_op))", ["i_wb_en", "o_rd_op"]))
NAMES = {key: f"c{i}_{native.digest((cid + chr(10) + text).encode())[:12]}"
         for i, (key, cid, text, _) in enumerate(CANDIDATES, 1)}


class BlockingGate(unittest.TestCase):
    """Hand-written native records in runner shape; not evidence about Jasper.

    The admission chain is real: a bridge-shaped request bound to these runs, a
    response, and the existing `bridge.convert`.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Workspace(self.tmp.name)
        pin = patch.object(native.guards, "macro_pin", return_value={"guard": "test pin"})
        pin.start()
        self.addCleanup(pin.stop)
        self.files = Path(self.tmp.name) / "admission"
        self.files.mkdir()
        self.consumer_dir = self.consumer([], {"rd": "cex", "pc": "proven"})
        self.replay_dir = self.replay(self.consumer_dir)
        self.data = self.admit(self.consumer_dir, self.replay_dir)
        self.admitted = json.loads(self.data)

    def admit(self, consumer_dir, replay_dir, candidates=CANDIDATES, target="rd", gate_flag=True, **override):
        """A real admission: request bytes bound to these runs, a response, bridge.convert."""
        consumer = json.loads((consumer_dir / "record.json").read_text())
        replay = json.loads((replay_dir / "record.json").read_text())
        bindings = {"consumer_run_id": consumer["call"]["run_id"], "replay_run_id": replay["call"]["run_id"],
                    "consumer_phase": str(consumer_dir.resolve()), "replay_phase": str(replay_dir.resolve()),
                    "case.json_sha256": native.job_record(self.ws.job)["prepared_case_sha256"],
                    "waveform_sha256": native.digest(GATE_VCD.encode())}
        bindings.update(override)
        signals = [{"name": n, "width": w, "signedness": "unsigned", "kind": f"cut_instance_{d}",
                    "cut_boundary_net": f"{D.instance}.{n}", "cut_instance": D.instance}
                   for n, w, d in (("i_wb_en", 1, "input"), ("o_rd_op", 1, "output"))]
        context = {k: {} for k in ("sources", "environment", "clock", "reset", "trace")}
        context.update(bridge={"name": bridge.BRIDGE}, case={"case_id": "serv_insn_add", "boundary": "decode"},
                       target={"choice": target}, bindings=bindings, contract_dialect=generation.VECTOR_DIALECT,
                       contract_interface={"namespace": generation.VECTOR_NAMESPACE,
                                           "elaborated_group_top": "serv_decode", "cut_host_top": "testbench",
                                           "signals": signals},
                       contract_shapes=["single_cycle", "hold_v1"])
        if gate_flag:
            context["blocking_gate"] = {"check": "test"}
        context["context_sha256"] = generation.digest(generation.json_bytes(context))
        request = generation.GenerationRequest.create(instructions="test", context=context, max_candidates=3,
                                                      task=generation.CONTRACT_CANDIDATES)
        stem = f"{len(list(self.files.iterdir()))}"
        request_path, response_path = self.files / f"req-{stem}.json", self.files / f"resp-{stem}.json"
        request_path.write_bytes(request.payload)
        response_path.write_bytes(generation.json_bytes({"candidates": [
            {"id": cid, "expression": text, "rationale": "test string", "signals": sig}
            for _, cid, text, sig in candidates]}))
        status, out = bridge.convert(request_path, response_path, "test-origin", native.digest(request.payload))
        self.assertEqual(status, "contracts", out.get("reason"))
        return generation.json_bytes(out)

    def consumer(self, contracts, statuses, gate_required=False):
        assumes = list(h.ASSUMPTIONS) + [f"<embedded>::{c['assume']}" for c in contracts]
        events = [SERV_CONTEXT, *cut_events(),
                  {"event": "h_query", "id": "module", "status": "ok", "raw": "serv_decode"},
                  {"event": "h_query", "id": "clk_equiv", "status": "ok", "raw": "clock wrapper.clock"},
                  {"event": "h_connected_parameter", "name": "MDU", "value": "1'b0"},
                  {"event": "h_connected_parameter", "name": "PRE_REGISTER", "value": "1'b1"},
                  *init_events(D.instance + "."), {"event": "h_assumes", "assumes": " ".join(assumes)},
                  policy("consumer", 60)]
        for choice, target in h.TARGETS.items():
            extra = {"trace_length": "2", "trace_id": "1"} if statuses[choice] == "cex" else {}
            events.append(result_event(target, "abstract_consumer", statuses[choice], **extra))
        events.append({"event": "h_trace", "property": h.TARGETS["rd"], "trace_id": "1",
                       "waveform": "civ-trace-0.vcd"})
        phase_dir, call = self.ws.run("consumer", native.consumer_script(self.ws.job, D, contracts), events)
        (Path(call["run_dir"]) / "civ-trace-0.vcd").write_text(GATE_VCD)
        record = {"phase": "consumer", "call": call, "boundary": "decode", "case_id": "serv_insn_add",
                  "contracts": contracts, **({"gate_required": True} if gate_required else {})}
        (phase_dir / "record.json").write_text(json.dumps(record))
        return phase_dir

    def replay(self, consumer_dir, status="unreachable"):
        plan = native.replay_plan(self.ws.job, self.ws.workspace, consumer_dir, "rd")
        events = [SERV_CONTEXT, roster("replay"), {"event": "h_replay_cover", "property": "<embedded>::civ_h_replay"},
                  policy("replay", 60), result_event("<embedded>::civ_h_replay", "replay", status)]
        phase_dir, call = self.ws.run("replay", native.replay_script(self.ws.job, plan["sequence"]), events)
        (phase_dir / "record.json").write_text(json.dumps({"phase": "replay", "call": call, "target": "rd",
                                                           "consumer_phase": str(consumer_dir.resolve())}))
        return phase_dir

    def gate(self, statuses, data=None, context=True, consumer_dir=None, replay_dir=None):
        data = self.data if data is None else data
        consumer_dir, replay_dir = consumer_dir or self.consumer_dir, replay_dir or self.replay_dir
        bundle = native.gate_inputs(self.ws.job, self.ws.workspace, consumer_dir, replay_dir, data)
        assumes = list(h.ASSUMPTIONS) + [f"<embedded>::{c['assume']}" for c in bundle["certified"]]
        events = ([SERV_CONTEXT, *cut_events()] if context else cut_events()) + [
            {"event": "h_assumes", "assumes": " ".join(assumes)}, policy("blocking", 60)]
        events += [result_event(f"<embedded>::{name}", native.GATE_KIND, statuses.get(name, "covered"))
                   for name in bundle["queries"]]
        phase_dir, call = self.ws.run("blocking", bundle["script"], events, extra={
            native.GATE_FILE: data, native.GATE_REQUEST: bundle["request_bytes"],
            native.GATE_RESPONSE: bundle["response_bytes"]})
        record = native.blocking_record(self.ws.job, phase_dir, self.ws.workspace, call, consumer_dir, replay_dir)
        return phase_dir, record, bundle

    def cover(self, key):
        return f"CIV_BLK_G_{NAMES[key]}" if key in NAMES else f"CIV_BLK_G_{key}"

    def expected_statuses(self, **changes):
        statuses = {self.cover("BASE"): "covered", self.cover("true"): "unreachable",
                    self.cover("taut"): "covered", self.cover("hold"): "unreachable",
                    self.cover("JOINT"): "unreachable"}
        statuses.update({self.cover(k): v for k, v in changes.items()})
        return statuses

    def test_gate_runs_in_the_consumer_context_with_in_window_candidates(self):
        bundle = native.gate_inputs(self.ws.job, self.ws.workspace, self.consumer_dir, self.replay_dir, self.data)
        text = bundle["script"].decode()
        context = "\n".join(native.consumer_context(self.ws.job, D, []))
        self.assertTrue(text.startswith(context + "\n"))
        self.assertNotIn("prove -property $original_targets", text)
        self.assertNotIn("\nassume -name", text.split(context)[1])
        base = next(l for l in text.splitlines() if l.startswith(f"cover -name {self.cover('BASE')} "))
        frames = base[base.index("{") + 1:-1].split(" ##1 ")
        self.assertTrue(frames[0].startswith("(reset && ") and frames[1].startswith("(!reset && "))
        self.assertIn("wrapper.uut.cpu.decode.o_rd_op == 1'b1", frames[0])
        self.assertIn("wrapper.uut.cpu.decode.o_alu_rd_sel == 3'b001", frames[0])
        # Partial output bits stay existential; declared [31:2] input projected from the 32-bit parent.
        self.assertIn("wrapper.uut.cpu.decode.o_alu_rd_sel[1] == 1'b0", frames[1])
        self.assertNotIn("o_alu_rd_sel[2]", frames[1])
        self.assertIn("wrapper.uut.cpu.decode.i_wb_rdt == 30'b" + "1" * 30, frames[0])
        self.assertIn("wrapper.uut.cpu.decode.i_wb_en == 1'b0", frames[0])
        self.assertTrue(frames[1].endswith(f"({h.VIOLATIONS['rd']}))"))
        hold = next(l for l in text.splitlines() if l.startswith(f"cover -name {self.cover('hold')} "))
        hold_frames = hold[hold.index("{") + 1:-1].split(" ##1 ")
        self.assertNotIn("$past", hold_frames[0])
        self.assertIn("(($past(wrapper.uut.cpu.decode.i_wb_en) != 1'b0) || "
                      "(wrapper.uut.cpu.decode.o_rd_op == $past(wrapper.uut.cpu.decode.o_rd_op)))", hold_frames[1])
        true = next(l for l in text.splitlines() if l.startswith(f"cover -name {self.cover('true')} "))
        self.assertEqual(true.count("(wrapper.uut.cpu.decode.o_rd_op == 1'b0)"), 2)   # every frame
        self.assertEqual(bundle["witness"].source["input_projection"]["i_wb_rdt"]["slice"], "[31:2]")
        # A partly unknown input keeps its known bit (declared index 2), not the whole vector or zero.
        self.assertIn("wrapper.uut.cpu.decode.i_wb_rdt[2] == 1'b1", frames[1])
        self.assertNotIn("wrapper.uut.cpu.decode.i_wb_rdt ==", frames[1])
        self.assertNotIn("i_wb_rdt[3]", frames[1])
        source = bundle["witness"].source
        self.assertEqual(source["bits"]["inputs"], {"pinned_bits": 30 + 1 + 1 + 1, "omitted_bits": 29})
        self.assertEqual(source["bits"]["outputs"]["pinned_bits"], 1 + 3 + 1 + 2)
        self.assertEqual([u["partial"] for u in source["unresolved_inputs"]], [True])

    def test_individually_blocked_candidates_are_the_only_eligible_ones(self):
        phase_dir, record, _ = self.gate(self.expected_statuses())
        self.assertTrue(record["usable"], record["problems"])
        self.assertEqual(record["eligible"], [NAMES["true"], NAMES["hold"]])
        self.assertEqual({r["name"]: r["verdict"] for r in record["not_eligible"]}, {NAMES["taut"]: "not_blocked"})
        self.assertEqual(record["joint"]["verdict"], "blocked")
        self.assertEqual(record["candidates"][NAMES["true"]]["candidate_id"], "c_true")
        self.assertTrue(all(row["check_key"] for row in record["candidates"].values()))
        provenance = self.admitted["provenance"]
        self.assertEqual((record["source"]["request_sha256"], record["source"]["response_sha256"]),
                         (provenance["request_sha256"], provenance["response_sha256"]))
        self.assertEqual(record["attribution"]["request_file"], provenance["request_file"])
        self.assertEqual(record["context"], "clean")
        self.assertEqual((phase_dir / native.GATE_REQUEST).read_bytes(),
                         Path(provenance["request_file"]).read_bytes())
        evidence = native.revalidate_blocking(self.ws.job, phase_dir, self.ws.workspace)
        self.assertEqual(evidence["eligible"], record["eligible"])

    def test_admission_must_rederive_for_this_witness_before_any_call(self):
        gate = lambda data: native.gate_inputs(self.ws.job, self.ws.workspace, self.consumer_dir,
                                               self.replay_dir, data)
        edited = json.loads(self.data)
        edited["contracts"][1]["expression"] = "o_rd_op == 1'b1"            # hashes kept, formula edited
        with self.assertRaisesRegex(ValueError, "re-derived admission"):
            gate(generation.json_bytes(edited))
        with self.assertRaisesRegex(ValueError, "another witness: consumer run"):
            gate(self.admit(self.consumer_dir, self.replay_dir, consumer_run_id="run-consumer-999"))
        with self.assertRaisesRegex(ValueError, "another witness: target"):
            gate(self.admit(self.consumer_dir, self.replay_dir, target="pc"))
        with self.assertRaisesRegex(ValueError, "another witness: waveform"):
            gate(self.admit(self.consumer_dir, self.replay_dir, waveform_sha256="0" * 64))
        with self.assertRaisesRegex(ValueError, "did not state the blocking gate"):
            gate(self.admit(self.consumer_dir, self.replay_dir, gate_flag=False))
        swapped = json.loads(self.data)
        other = json.loads(self.admit(self.consumer_dir, self.replay_dir, target="pc"))
        swapped["provenance"]["request_file"] = other["provenance"]["request_file"]
        swapped["provenance"]["request_sha256"] = other["provenance"]["request_sha256"]
        with self.assertRaises(ValueError):
            gate(generation.json_bytes(swapped))
        Path(self.admitted["provenance"]["response_file"]).write_text('{"candidates": []}\n')
        with self.assertRaisesRegex(ValueError, "no longer hashes"):
            gate(self.data)
        Path(self.admitted["provenance"]["request_file"]).unlink()
        with self.assertRaisesRegex(ValueError, "original request file .* is missing"):
            gate(self.data)

    def test_gate_fails_closed(self):
        _, record, _ = self.gate(self.expected_statuses(BASE="unreachable"))
        self.assertEqual(record["eligible"], [])
        self.assertTrue(all(r["verdict"] == "inconclusive_context" for r in record["not_eligible"]))
        _, record, _ = self.gate(self.expected_statuses(), context=False)
        self.assertFalse(record["context_ok"])
        self.assertEqual(record["context"], "readback_problems")
        self.assertEqual(record["eligible"], [])
        # Raw verdicts stay visible, but nothing is reported as blocked under a bad readback.
        self.assertEqual({r["verdict"] for r in record["candidates"].values()}, {"inconclusive_context"})
        self.assertEqual(record["candidates"][NAMES["true"]]["raw_verdict"], "blocked")
        self.assertEqual(record["joint"]["verdict"], "inconclusive_context")
        _, record, _ = self.gate(self.expected_statuses(true="undetermined"))
        self.assertNotIn(NAMES["true"], record["eligible"])
        no_hashes = json.dumps({"contracts": self.admitted["contracts"]}).encode()
        with self.assertRaisesRegex(ValueError, "does not name its request and response"):
            native.gate_inputs(self.ws.job, self.ws.workspace, self.consumer_dir, self.replay_dir, no_hashes)
        phase_dir, _, _ = self.gate(self.expected_statuses())
        (phase_dir / native.GATE_RESPONSE).write_text("{}")
        with self.assertRaisesRegex(ValueError, "snapshot"):
            native.revalidate_blocking(self.ws.job, phase_dir, self.ws.workspace)
        phase_dir, _, _ = self.gate(self.expected_statuses())
        edit_json(phase_dir / "record.json", lambda r: r.update(eligible=[NAMES["taut"]]))
        with self.assertRaisesRegex(ValueError, "record claims differ"):
            native.revalidate_blocking(self.ws.job, phase_dir, self.ws.workspace)
        phase_dir, _, _ = self.gate(self.expected_statuses())
        changed = json.loads(self.data)
        changed["contracts"][1]["expression"] = "o_rd_op == 1'b1"
        (phase_dir / native.GATE_FILE).write_text(json.dumps(changed))
        with self.assertRaises(ValueError):
            native.revalidate_blocking(self.ws.job, phase_dir, self.ws.workspace)

    def test_revalidated_gate_is_memoized_until_a_file_it_read_changes(self):
        native.clear_revalidation_cache()
        self.addCleanup(native.clear_revalidation_cache)
        phase_dir, record, _ = self.gate(self.expected_statuses())
        revalidate = lambda: native.revalidate_blocking(self.ws.job, phase_dir, self.ws.workspace)
        with patch.object(native, "blocking_evidence", wraps=native.blocking_evidence) as derive:
            first = revalidate()
            first["eligible"].append("forged")
            first["source"].clear()
            second = revalidate()
            self.assertEqual(derive.call_count, 1)
            self.assertEqual(second["eligible"], record["eligible"])
            self.assertEqual(second["source"], record["source"])
            # The consumer waveform is read only by the nested consumer/replay re-derivation.
            consumer = json.loads((self.consumer_dir / "record.json").read_text())
            with (Path(consumer["call"]["run_dir"]) / "civ-trace-0.vcd").open("a") as stream:
                stream.write("\n")
            for count in (2, 3):   # a refusal is re-derived every time, never cached
                with self.assertRaises(ValueError):
                    revalidate()
                self.assertEqual(derive.call_count, count)

    def test_only_a_spurious_replay_drives_a_gate(self):
        self.replay_dir = self.replay(self.consumer_dir, status="covered")
        with self.assertRaisesRegex(ValueError, "only a spurious CEX"):
            native.gate_inputs(self.ws.job, self.ws.workspace, self.consumer_dir, self.replay_dir, self.data)

    def provider_run(self, data, statuses=None):
        supported, _ = native.parse_contracts(json.loads(data), D)
        events = provider_context_events() + [
            policy("smoke", 10), result_event("<embedded>::civ_hs_pulse", "provider_smoke", "covered"),
            result_event("<embedded>::civ_hs_level", "provider_smoke", "covered"), policy("contract", 30)]
        events += [result_event(f"civ_hp_{c['name']}", "provider_contract", (statuses or {}).get(c["name"], "proven"))
                   for c in supported]
        phase_dir, call = self.ws.run("provider", native.provider_script(self.ws.job, D, supported), events,
                                      extra={native.CONTRACTS_FILE: data})
        gate = json.loads(data).get("gate")
        return phase_dir, native.provider_record(self.ws.job, phase_dir, self.ws.workspace, call, gate)

    def test_provider_proves_only_the_eligible_admitted_entries(self):
        gate_dir, _, _ = self.gate(self.expected_statuses())
        data, gate = native.gate_subset(self.ws.job, gate_dir, self.ws.workspace)
        subset = json.loads(data)
        self.assertEqual(subset["contracts"], [self.admitted["contracts"][0], self.admitted["contracts"][2]])
        provenance = self.admitted["provenance"]
        self.assertEqual((gate["request_sha256"], gate["response_sha256"], gate["target"]),
                         (provenance["request_sha256"], provenance["response_sha256"], "rd"))
        self.assertEqual(gate["contracts_sha256"], native.digest(self.data))
        provider_dir, record = self.provider_run(data)
        self.assertEqual(record["gate"]["eligible"], gate["eligible"])
        imported = native.load_certified(self.ws.job, [provider_dir], D, self.ws.workspace, require_gate=True)
        self.assertEqual({c["name"] for c in imported}, set(gate["eligible"]))
        self.assertTrue(all(c["gate_phase"] == str(gate_dir.resolve()) for c in imported))
        # The old diagnostic route still works without the flag and is refused with it.
        plain_dir, _ = self.provider_run(json.dumps({"contracts": self.admitted["contracts"][:1]}).encode())
        self.assertEqual(len(native.load_certified(self.ws.job, [plain_dir], D, self.ws.workspace)), 1)
        with self.assertRaisesRegex(ValueError, "not bound to a blocking gate"):
            native.load_certified(self.ws.job, [plain_dir], D, self.ws.workspace, require_gate=True)
        # A provider that smuggles a non-eligible entry under the same gate binding is refused.
        forged = dict(subset, contracts=subset["contracts"] + [self.admitted["contracts"][1]])
        forged_dir, _ = self.provider_run(json.dumps(forged).encode())
        with self.assertRaisesRegex(ValueError, "not an eligible admitted entry"):
            native.load_certified(self.ws.job, [forged_dir], D, self.ws.workspace, require_gate=True)
        # A binding whose request hash or target no longer matches the revalidated gate is refused.
        for change in ({"request_sha256": "0" * 64}, {"target": "pc"}):
            tampered = dict(subset, gate=dict(subset["gate"], **change))
            tampered_dir, _ = self.provider_run(json.dumps(tampered).encode())
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "gate binding differs"):
                native.load_certified(self.ws.job, [tampered_dir], D, self.ws.workspace, require_gate=True)
        with self.assertRaisesRegex(ValueError, "no eligible candidate"):
            nothing, _, _ = self.gate(self.expected_statuses(true="covered", hold="covered"))
            native.gate_subset(self.ws.job, nothing, self.ws.workspace)

    def test_progress_needs_gate_proof_and_closed_import(self):
        gate_dir, _, _ = self.gate(self.expected_statuses())
        data, _ = native.gate_subset(self.ws.job, gate_dir, self.ws.workspace)
        provider_dir, _ = self.provider_run(data, {NAMES["hold"]: "cex"})   # HOLD refuted independently
        contracts = native.load_certified(self.ws.job, [provider_dir], D, self.ws.workspace, require_gate=True)
        retry = self.consumer(contracts, {"rd": "cex", "pc": "cex"}, gate_required=True)
        progress = native.revalidate_progress(self.ws.job, gate_dir, retry, self.ws.workspace)
        self.assertTrue(progress["old_witness_excluded"])
        self.assertEqual(progress["by"], [NAMES["true"]])      # the refuted HOLD never counts
        self.assertTrue(progress["transfer_closed"])
        ungated = self.consumer(contracts, {"rd": "cex", "pc": "cex"})
        with self.assertRaisesRegex(ValueError, "imported through the gate"):
            native.revalidate_progress(self.ws.job, gate_dir, ungated, self.ws.workspace)

    def test_progress_needs_the_prior_certified_contracts_the_gate_assumed(self):
        # Round 1: a certified C imported through its gate.
        gate1, _, _ = self.gate(self.expected_statuses())
        data1, _ = native.gate_subset(self.ws.job, gate1, self.ws.workspace)
        provider1, _ = self.provider_run(data1, {NAMES["hold"]: "cex"})
        prior = native.load_certified(self.ws.job, [provider1], D, self.ws.workspace, require_gate=True)
        # Round 2 is driven by the consumer that already imports that C.
        consumer2 = self.consumer(prior, {"rd": "cex", "pc": "cex"}, gate_required=True)
        replay2 = self.replay(consumer2)
        second = (("next", "c_next", "o_rd_op != 1'b1", ["o_rd_op"]),)
        data2 = self.admit(consumer2, replay2, candidates=second)
        name2 = f"c1_{native.digest(('c_next' + chr(10) + 'o_rd_op != 1' + chr(39) + 'b1').encode())[:12]}"
        gate2, record2, _ = self.gate({f"CIV_BLK_G_BASE": "covered", f"CIV_BLK_G_{name2}": "unreachable"},
                                      data=data2, consumer_dir=consumer2, replay_dir=replay2)
        self.assertEqual(record2["eligible"], [name2])
        self.assertEqual([c["name"] for c in record2["prior_certified"]], [NAMES["true"]])
        provider2, _ = self.provider_run(native.gate_subset(self.ws.job, gate2, self.ws.workspace)[0])
        new = native.load_certified(self.ws.job, [provider2], D, self.ws.workspace, require_gate=True)
        dropped = self.consumer(new, {"rd": "cex", "pc": "cex"}, gate_required=True)
        progress = native.revalidate_progress(self.ws.job, gate2, dropped, self.ws.workspace)
        self.assertFalse(progress["old_witness_excluded"])
        self.assertEqual(progress["dropped_prior_certified"], [NAMES["true"]])
        both = native.load_certified(self.ws.job, [provider1, provider2], D, self.ws.workspace, require_gate=True)
        kept = self.consumer(both, {"rd": "cex", "pc": "cex"}, gate_required=True)
        progress = native.revalidate_progress(self.ws.job, gate2, kept, self.ws.workspace)
        self.assertEqual((progress["old_witness_excluded"], progress["by"]), (True, [name2]))

    def test_driving_target_prefers_rd(self):
        open_ = {"verdict": "abstract_cex_unresolved", "trace": {"waveform": "civ-trace-0.vcd"}}
        self.assertEqual(native.driving_target({"targets": {"rd": open_, "pc": open_}}), "rd")
        self.assertEqual(native.driving_target({"targets": {"rd": {"verdict": "proved"}, "pc": open_}}), "pc")
        self.assertIsNone(native.driving_target({"targets": {"rd": dict(open_, trace=None),
                                                             "pc": {"verdict": "pending"}}}))


if __name__ == "__main__":
    unittest.main()
