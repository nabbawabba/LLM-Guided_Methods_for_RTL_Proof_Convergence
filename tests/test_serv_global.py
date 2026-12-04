"""Offline tests for the connected global helper flow (serv_global, serv_cti). No Jasper, model or network.

Hand-written runner-shaped records (the `test_serv_hierarchy` fixtures), a small
SST export and measured-provider artifacts written in the adapter's own shape. Nothing here is
tool evidence. The request layer is represented by `RequestApiDouble`, an explicit TEST DOUBLE of
the four api32 calls this flow uses from `civ.serv_helper_request`. `RequestApiIntegration` checks
this flow's bundle and identity material against the real module and is skipped where that module
is absent; a real rebuild/admit needs a real prepared job and is not exercised offline here.
"""

import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from civ import blocking as blk
from civ import generation, runner, serv_cti as cti, serv_global as sg, serv_helper
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
import test_measured_claude_provider as mp
import test_serv_hierarchy as sh

RD, PC = h.TARGETS["rd"], h.TARGETS["pc"]
OPCODE = "wrapper.uut.cpu.decode.opcode"          # decode-private body: allowed in global scope (test string)
H1, H2 = f"{OPCODE}[0] == 1'b0", f"{OPCODE} != 5'b11111"
VOCAB = [{"path": OPCODE, "width": 5, "msb": 4, "lsb": 0, "declared_range": "[4:0]"}]
DECLARED = {"model": mp.MODEL, "effort": "high", "session_id": mp.SESSION}
VCD = """$scope module testbench $end
$var wire 1 ! clock $end
$var reg 1 " reset $end
$var wire 1 # check $end
$var wire 32 $ rvfi_pc_wdata [31:0] $end
$scope module checker_inst $end
$var wire 1 % spec_valid $end
$var wire 1 & mem_access_fault $end
$var wire 1 ' spec_trap $end
$var wire 32 ( spec_pc_wdata [31:0] $end
$upscope $end
$scope module wrapper $end
$scope module uut $end
$scope module rf_ram $end
$var reg 2 ) memory[0] [1:0] $end
$var reg 2 * memory[1] [1:0] $end
$upscope $end
$scope module cpu $end
$scope module decode $end
$var reg 5 + opcode [4:0] $end
$upscope $end
$upscope $end
$upscope $end
$upscope $end
$upscope $end
$enddefinitions $end
#0
1!
0"
0#
b0 $
1%
0&
0'
b0 (
b01 )
b10 *
bx1 +
#5
0!
#10
1!
1#
b100 (
#15
0!
#20
"""


SPEC = "checker_inst.spec_pc_wdata"               # a checker operand: never helper vocabulary
VCD_X = VCD.replace("b0 (", "bx (").replace("b100 (", "bx (")
VCD_UNDECLARED = (VCD.replace("$var wire 32 ( spec_pc_wdata [31:0] $end\n", "")
                  .replace("b0 (\n", "").replace("b100 (\n", ""))          # one operand never declared
SIGNALS = [{"event": "sst_signals", "trace_id": "1", "waveform": "cti-signals.vcd"}]   # as sst_lines emits
FAILED = [{"event": "sst_signals_error", "trace_id": "1", "message": "test: visualize -add_sig failed"}]
PINS = {"serv_top.v": "0" * 64}                    # stands for the request's .v/.sv/.vh pin table


def spec_declarations(declared_range):
    """The existing export reader on a one-operand header with the given $var range text."""
    text = ("$scope module testbench $end\n$var wire 1 ! clock $end\n$scope module checker_inst $end\n"
            f"$var wire 32 ( spec_pc_wdata {declared_range}$end\n$upscope $end\n$upscope $end\n$enddefinitions $end\n")
    return cti.export_declarations(text, ["check", SPEC])


def tree(*roots):
    return {str(p): p.read_bytes() for root in roots for p in sorted(Path(root).rglob("*")) if p.is_file()}


class RequestApiDouble:
    """TEST DOUBLE of api32 rebuild / read_request / admit / candidate; NOT the SERV request layer.

    Its context carries the proof-context fields the production GenerationRequest requires, in
    the request layer's shape, with no inlined source text."""

    def __init__(self, pins=PINS, vocab=VOCAB):
        self.pins, self.vocab = pins, vocab

    def rebuild(self, bundle):
        choice, trace = bundle["target"]["choice"], bundle["cti"]
        context = {"slice": {"name": "test double", "scope": bundle["scope"]},
                   "sources": {}, "source_sha256": self.pins,
                   "target": {"choice": choice, "property": h.TARGETS[choice], "violation": h.VIOLATIONS[choice]},
                   "environment": {"original_assumptions": list(h.ASSUMPTIONS)},
                   "clock": f"posedge {h.TOP}.{h.CONSUMER_CLOCK}", "reset": "reset -init_state serv.init",
                   "trace": {k: trace[k] for k in ("run_id", "trace_id", "length", "prefix_frames", "export_sha256")},
                   "bindings": bundle["bindings"], "vocabulary": {"scope": bundle["scope"], "allowed": self.vocab}}
        context["context_sha256"] = generation.digest(generation.json_bytes(context))
        return generation.GenerationRequest.create(instructions="test double", context=context, max_candidates=2,
                                                   task=generation.HELPER_CANDIDATES)

    def read_request(self, path):
        data = Path(path).read_bytes()
        return generation.GenerationRequest(data, 2, generation.HELPER_CANDIDATES), json.loads(data)["context"]

    def admit(self, request_path, response_path):
        request, context = self.read_request(request_path)
        raw = Path(response_path).read_bytes()
        rows = [{"id": c["id"], "expression": c["expression"], "signals": c["signals"], "verdict": "admitted_for_gate",
                 "referenced": sorted(set(c["signals"]))} for c in json.loads(raw)["candidates"]]
        return {"scope": context["vocabulary"]["scope"], "request_sha256": generation.digest(request.payload),
                "response_sha256": generation.digest(raw), "context_sha256": context["context_sha256"],
                "outcome": "admitted" if rows else "empty", "candidates": rows,
                "admitted_for_gate": [r["id"] for r in rows]}

    def candidate(self, admission, candidate_id):
        row = next(c for c in admission["candidates"] if c["id"] == candidate_id)
        return {"candidate_id": candidate_id, "expression": row["expression"],
                "expression_sha256": generation.digest(row["expression"].encode()), "signals": row["signals"],
                "referenced": row["referenced"]}


class OtherAdmission(RequestApiDouble):
    def admit(self, request_path, response_path):
        return dict(super().admit(request_path, response_path), response_sha256="0" * 64)


class Runs:
    """Replaces runner.run: writes one runner-shaped run per launch from a queue of (events, files)."""

    def __init__(self):
        self.queue, self.launches = [], []

    def __call__(self, script, label, timeout, jobs, workspace_root, queue_timeout):
        events, files = self.queue.pop(0)
        self.launches.append((label, timeout, jobs))
        data = Path(script).read_bytes()
        run_id = f"run-global-{len(self.launches)}"
        run_dir = Path(workspace_root) / "artifacts" / "runs" / run_id
        run_dir.mkdir(parents=True)
        (run_dir / "manifest.json").write_text(json.dumps({
            "run_id": run_id, "label": label, "script": str(Path(script).resolve()),
            "script_sha256": hashlib.sha256(data).hexdigest(), "engine_jobs": jobs, "watchdog_seconds": timeout,
            "queue_timeout_seconds": queue_timeout, "queue_seconds": 0.0}))
        sh.Workspace.write_events(run_dir, events)
        (run_dir / "helper-native.json").write_text(json.dumps({"version": "2024.12"}))
        for name, text in files.items():
            (run_dir / name).write_text(text)
        result = {"run_id": run_id, "run_dir": str(run_dir), "outcome": "completed", "returncode": 0, "error": None,
                  "events": events, "sources_changed": False, "artifact_errors": [], "retained_slot": None,
                  "elapsed_seconds": 3.0}
        (run_dir / "result.json").write_text(json.dumps(result))
        return result


def record(prop, kind, status, **fields):
    if status == "time_limit":
        return sh.result_event(prop, kind, "undetermined", raw_reason="time_limit", **fields)
    if status == "cex":
        fields = dict({"trace_id": "1", "trace_length": "5"}, **fields)
    return sh.result_event(prop, kind, status, **fields)


def connected(*extra):
    return [sh.SERV_CONTEXT, sh.roster("connected"), sh.policy("consumer", 60), *extra]


def init_events(effective=None):
    loaded = {"wrapper.uut.cpu.gen_debug.debug.pc[0]": "1'b0", f"{OPCODE}[0]": "X"}
    effective = {s: "X" for s in loaded} if effective is None else effective
    rows = []
    for phase, table in (("loaded", loaded), ("effective", effective), ("final", effective)):
        for signal, value in table.items():
            rows.append({"event": "cti_init", "phase": phase, "list": "all", "signal": signal, "value": value})
            if cti.is_x(value):
                rows.append({"event": "cti_init", "phase": phase, "list": "x", "signal": signal, "value": value})
    return rows + [{"event": "cti_init_override", "init_state": str(native.EMPTY_INIT)},
                   {"event": "cti_constants", "registers": ""}]


class Base(unittest.TestCase):
    WORKSPACE = sh.Workspace

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.tmp = Path(scratch.name).resolve()
        self.ws = self.WORKSPACE(self.tmp)
        self.job, self.root = self.ws.job, self.ws.workspace
        self.api, self.runs = RequestApiDouble(), Runs()
        patch = mock.patch.object(runner, "run", self.runs)
        patch.start()
        self.addCleanup(patch.stop)
        # The fake prepared files carry no RVFI header: the existing validator is modelled explicitly,
        # as in test_serv_hierarchy (real headers are checked by the actual fresh prepare).
        self.guard = {"guard": "test pin"}
        pin = mock.patch.object(native.guards, "macro_pin", side_effect=lambda job, sources: self.guard)
        self.macro_pin = pin.start()
        self.addCleanup(pin.stop)
        self.out = self.tmp / "global"

    def start(self, rd="proven", pc="time_limit"):
        sg.init(self.job, self.root, self.out, self.api)
        events = [record(RD, sg.P_KIND, rd), record(PC, sg.P_KIND, pc)]
        events += [{"event": "h_trace", "property": p, "trace_id": "1", "waveform": "civ-trace-0.vcd"}
                   for p, s in ((RD, rd), (PC, pc)) if s == "cex"]
        self.runs.queue.append((connected(*events), {}))
        return sg.p0(self.out, self.api)

    def sst(self, trace=True, raw="return_value determined_or_skipped num_sst_traces 1", files=None,
            export_events=None):
        events = [record(PC, "sst", "undetermined", raw_reason=raw, sst="1", trace_id="1" if trace else "")]
        if trace:
            events += [{"event": "trace", "trace_id": "1", "tag": "SST", "waveform": "cti.vcd"},
                       {"event": "sst_trace_info", "trace_id": "1", "length": "2"},
                       *(SIGNALS if export_events is None else export_events)]
        self.runs.queue.append((connected(*events), files or {"cti-signals.vcd": VCD, "cti.vcd": VCD}))
        return sg.sst(self.out, self.api)

    def sst_run(self):
        return Path(json.loads((self.out / "sst" / "call.json").read_bytes())["run_dir"])

    def model_turn(self, candidates=((("h_a", H1)), ("h_b", H2)), signals=(OPCODE,)):
        request = self.api.rebuild(json.loads(json.dumps(sg.bundle(self.out, self.api)))).payload
        response = generation.json_bytes({"candidates": [
            {"id": i, "expression": e, "rationale": "test string", "signals": list(signals)} for i, e in candidates]})
        turn = self.tmp / f"turn-{len(list(self.tmp.glob('turn-*')))}"
        turn.mkdir()
        (turn / "request.json").write_bytes(request)
        (turn / "response.json").write_bytes(response)
        mp.write_turn(turn / "artifacts", request, response=response)
        return turn

    def gate(self, statuses=None, turn=None, declared=DECLARED):
        turn = turn or self.model_turn()
        binding = {"request": str(turn / "request.json"), "response": str(turn / "response.json"),
                   "artifacts": str(turn / "artifacts"), "declared": declared}
        prepared = sg.admitted_gate(self.out, self.job, sg.flow_record(self.out), self.api, binding)
        widths = [{"event": "cti_width", "path": s.path, "width": str(s.width)} for s in prepared["witness"].signals]
        statuses = dict({"BASE": "covered", "H1": "unreachable", "H2": "covered"}, **(statuses or {}))
        covers = [sh.result_event(f"<embedded>::{blk.COVER_PREFIX}{sg.PREFIX}_{k}", sg.GATE_KIND, v)
                  for k, v in statuses.items()]
        self.runs.queue.append((connected(*init_events(), *widths, *covers), {}))
        return sg.gate(self.out, binding["request"], binding["response"], binding["artifacts"], declared, self.api)

    def proof(self, candidate="h_a", status="proven", records=None):
        rows = [record("civ_gh_1", sg.PROOF_KIND, status)] if records is None else records
        roster = {"event": "cti_rosters", "asserts": " ".join([*h.TARGETS.values(), "<embedded>::civ_gh_1"]),
                  "assumes": " ".join(h.ASSUMPTIONS)}
        self.runs.queue.append((connected(roster, *rows), {}))
        return sg.h_proof(self.out, candidate, self.api)

    def through_gate(self):
        self.start()
        self.sst()
        return self.gate()


class Flow(Base):
    # --- scripts and contexts -------------------------------------------------------------

    def test_connected_scripts_keep_the_original_design_and_policy(self):
        load = serv_helper.tcl_load(self.job, native.descriptor())
        context = sg.connected_context(self.job)
        self.assertEqual(context[:len(load)], load)
        self.assertEqual(sg.effective_context(self.job), load + cti.override_lines() + context[len(load):])
        for script in (sg.p_script(self.job), sg.sst_script(self.job, "pc")):
            lines = script.decode().splitlines()
            self.assertFalse(any(l.startswith(("stopat ", "assume ", "reset ")) for l in lines))   # no cut, no C
            self.assertEqual(lines.count("set_prove_time_limit 60s"), 1)
        self.assertIn("set civ_reason [prove -property $original_targets]", sg.p_script(self.job).decode())
        proof = sg.proof_script(self.job, {"assert": "civ_gh_1", "expression": H1}).decode().splitlines()
        self.assertEqual([l for l in proof if l.startswith("assert ")], [f"assert -name civ_gh_1 {{{H1}}}"])
        self.assertFalse(any(l.startswith(("assume ", "reset ")) or "set_helper" in l for l in proof))
        self.assertEqual([l for l in proof if l.startswith("civ::prove ")], ["civ::prove civ_gh_1 global_helper"])
        retry = sg.p_script(self.job, [{"assume": "civ_gh_cert_1", "expression": H1}]).decode().splitlines()
        self.assertEqual([l for l in retry if l.startswith("assume ")], [f"assume -name civ_gh_cert_1 {{{H1}}}"])

    def test_the_rvfi_address_guard_is_pinned_at_init_and_rederived_before_every_launch(self):
        self.macro_pin.side_effect = native.guards.Refused("rvfi_macros.vh digest changed: test")
        with self.assertRaisesRegex(sg.GlobalRefused, "guard does not hold"):
            sg.init(self.job, self.root, self.out, self.api)
        self.assertFalse(self.out.exists())
        self.macro_pin.side_effect = lambda job, sources: self.guard
        self.start()
        job, sources = self.macro_pin.call_args.args
        self.assertEqual((Path(job), sources), (self.job, native.guard_sources(self.job)))
        self.assertEqual(sg.flow_record(self.out)["guard"], {"guard": "test pin"})
        launches = len(self.runs.launches)
        self.guard = {"guard": "redefined"}
        with self.assertRaisesRegex(sg.GlobalRefused, "differs from the one pinned"):
            self.sst()
        self.macro_pin.side_effect = native.guards.Refused("Address guards declared more than once: test")
        with self.assertRaisesRegex(sg.GlobalRefused, "guard does not hold"):
            sg.bundle(self.out, self.api)
        self.assertEqual(len(self.runs.launches), launches)                              # nothing launched
        self.assertFalse((self.out / "sst").exists())
        self.runs.queue.clear()

    # --- P0 and SST --------------------------------------------------------------------------

    def test_p0_status_is_strict_and_picks_the_first_natively_pending_target(self):
        cases = {("proven", "time_limit"): ("pc", "proved", "pending"),
                 ("time_limit", "time_limit"): ("rd", "pending", "pending"),
                 ("undetermined", "time_limit"): ("pc", "error", "pending"),           # no limit reason: error
                 ("cex", "proven"): (None, "original_violation", "proved")}
        for (rd, pc), (driving, rd_out, pc_out) in cases.items():
            with self.subTest(rd=rd, pc=pc):
                self.out = self.tmp / f"g-{rd}-{pc}"
                report = self.start(rd, pc)
                self.assertEqual((report["driving"], report["targets"]["rd"]["outcome"],
                                  report["targets"]["pc"]["outcome"]), (driving, rd_out, pc_out))
        self.out = self.tmp / "g-cex-untraced"
        sg.init(self.job, self.root, self.out, self.api)
        self.runs.queue.append((connected(record(RD, sg.P_KIND, "cex"), record(PC, sg.P_KIND, "proven")), {}))
        self.assertEqual(sg.p0(self.out, self.api)["targets"]["rd"]["outcome"], "error")   # trace must bind

    def test_sst_cti_uses_only_selected_paths_and_no_trace_stops_the_route(self):
        self.start()
        report = self.sst()
        self.assertEqual((report["verdict"], report["target"], report["export"]["file"]), ("cti", "pc", "cti-signals.vcd"))
        self.assertEqual(report["operand_frames"][1][f"{h.TOP}.check"], "1")            # RAM duplicates never read
        self.out = self.tmp / "g-no-cti"
        self.start()
        self.assertEqual(self.sst(trace=False, raw="time_limit")["verdict"], "sst_pending")
        with self.assertRaisesRegex(sg.GlobalRefused, "No usable CTI"):
            sg.bundle(self.out, self.api)

    def test_the_bundle_has_the_api32_global_shape_from_re_derived_records(self):
        p0 = self.start()
        sst = self.sst()
        bundle = sg.bundle(self.out, self.api)
        self.assertEqual(set(bundle), {"scope", "job_dir", "target", "cti", "bindings", "prior_attempts"})
        self.assertEqual((bundle["scope"], bundle["job_dir"]), ("global", str(self.job.resolve())))
        self.assertEqual(bundle["target"]["choice"], "pc")
        self.assertEqual(bundle["target"]["predecessor_native"]["property"], PC)
        self.assertEqual({t: v["verdict"] for t, v in bundle["target"]["verdicts"].items()},
                         {"rd": "proved", "pc": "pending"})
        self.assertEqual(bundle["target"]["verdicts"]["pc"]["raw_reason"], "time_limit")
        self.assertEqual(set(bundle["cti"]), {"run_id", "label", "script_sha256", "trace_id", "length", "prefix_frames",
                                              "export_file", "export_sha256", "export_bytes", "selected_names"})
        self.assertEqual((bundle["cti"]["length"], bundle["cti"]["prefix_frames"]), (2, 1))
        self.assertEqual(bundle["cti"]["selected_names"], cti.operands("pc"))
        export = Path(bundle["cti"]["export_file"])
        self.assertEqual((cti.sha(export), len(export.read_bytes())),
                         (bundle["cti"]["export_sha256"], bundle["cti"]["export_bytes"]))
        self.assertEqual(bundle["bindings"], {
            "job": str(self.job.resolve()), "prepared_case_sha256": native.job_record(self.job)["prepared_case_sha256"],
            "sst_run_id": sst["run_id"], "sst_script_sha256": sst["script_sha256"], "p0_run_id": p0["run_id"],
            "p0_script_sha256": p0["script_sha256"],
            "connected_context_sha256": generation.digest("\n".join(sg.connected_context(self.job)).encode())})
        self.assertEqual(sg.bundle(self.out, self.api), bundle)                           # idempotent file

    def test_the_first_sst_classification_retains_the_export_and_later_reads_are_read_only(self):
        self.through_gate()
        self.proof()
        kept, native_vcd = self.out / "sst" / "cti-signals.vcd", self.sst_run() / "cti-signals.vcd"
        original = native_vcd.read_bytes()
        self.assertEqual(kept.read_bytes(), original)                                    # first retention
        self.assertFalse((self.out / "sst" / "cti.vcd").exists())                        # untried: never copied
        before = tree(self.out, self.root)
        sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)
        sg.bundle(self.out, self.api)
        self.assertEqual(tree(self.out, self.root), before)                              # no write of any kind
        kept.write_bytes(original + b"\n")
        with self.assertRaisesRegex(cti.Refused, "differs from its native export"):
            sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)
        self.assertEqual(kept.read_bytes(), original + b"\n")                            # drift never overwritten
        kept.unlink()
        with self.assertRaisesRegex(cti.Refused, "is not retained"):
            sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)
        self.assertFalse(kept.exists())                                                  # missing never recreated
        kept.write_bytes(original)
        native_vcd.unlink()
        with self.assertRaisesRegex(cti.Refused, "native export is gone"):
            sg.bundle(self.out, self.api)

    def test_a_fallback_export_is_retained_once_and_then_only_verified(self):
        self.start()
        report = self.sst(files={"cti.vcd": VCD}, export_events=FAILED)                 # no second export natively
        self.assertEqual(report["export"]["file"], "cti.vcd")
        self.assertEqual((self.out / "sst" / "cti.vcd").read_bytes(), (self.sst_run() / "cti.vcd").read_bytes())
        self.assertFalse((self.out / "sst" / "cti-signals.vcd").exists())
        before = tree(self.out / "sst")
        self.assertEqual(sg.bundle(self.out, self.api)["cti"]["export_file"], str(self.out / "sst" / "cti.vcd"))
        self.assertEqual(tree(self.out / "sst"), before)

    def test_only_an_export_attributed_to_the_sst_trace_is_used(self):
        unbound = {"error": FAILED, "missing": [], "duplicate": SIGNALS * 2,
                   "other trace": [dict(SIGNALS[0], trace_id="2")], "other file": [dict(SIGNALS[0], waveform="cti.vcd")],
                   "event and error": SIGNALS + FAILED}
        for name, export_events in unbound.items():
            with self.subTest(name=name):
                self.out = self.tmp / f"g-{name.replace(' ', '-')}"
                self.start()
                report = self.sst(files={"cti-signals.vcd": VCD}, export_events=export_events)   # no fallback file
                self.assertEqual(report["verdict"], "cti_unusable")
                self.assertTrue(report["export_problems"][0].startswith("cti-signals.vcd: "))
                self.assertFalse((self.out / "sst" / "cti-signals.vcd").exists())        # never read or retained
                with self.assertRaisesRegex(sg.GlobalRefused, "No usable CTI"):
                    sg.bundle(self.out, self.api)
        self.out = self.tmp / "g-fallback"
        self.start()
        report = self.sst(files={"cti-signals.vcd": VCD_X, "cti.vcd": VCD}, export_events=FAILED)
        self.assertEqual((report["verdict"], report["export"]["file"]), ("cti", "cti.vcd"))   # its own trace event
        self.assertFalse((self.out / "sst" / "cti-signals.vcd").exists())
        self.assertEqual(sg.bundle(self.out, self.api)["cti"]["export_file"], str(self.out / "sst" / "cti.vcd"))

    def test_an_undeclared_operand_makes_an_export_unusable_but_a_declared_all_x_one_does_not(self):
        self.start()
        report = self.sst(files={"cti-signals.vcd": VCD_UNDECLARED, "cti.vcd": VCD_UNDECLARED})
        self.assertEqual(report["verdict"], "cti_unusable")
        self.assertEqual(len(report["export_problems"]), 2)
        self.assertTrue(all(f"{h.TOP}.{SPEC}" in p for p in report["export_problems"]))
        self.assertEqual(list((self.out / "sst").glob("*.vcd")), [])
        with self.assertRaisesRegex(sg.GlobalRefused, "No usable CTI"):
            sg.bundle(self.out, self.api)
        self.out = self.tmp / "g-declared-fallback"
        self.start()
        report = self.sst(files={"cti-signals.vcd": VCD_UNDECLARED, "cti.vcd": VCD})
        self.assertEqual((report["verdict"], report["export"]["file"]), ("cti", "cti.vcd"))
        self.out = self.tmp / "g-declared-all-x"
        self.start()
        report = self.sst(files={"cti-signals.vcd": VCD_X, "cti.vcd": VCD_X})
        self.assertEqual((report["verdict"], report["export"]["file"]), ("cti", "cti-signals.vcd"))
        self.assertEqual({f[f"{h.TOP}.{SPEC}"] for f in report["operand_frames"]}, {"x" * 32})   # declared, free

    # --- CTI witness values --------------------------------------------------------------------

    def test_all_x_operands_are_free_and_partial_bits_need_the_exports_own_descending_range(self):
        x32 = "x" * 32
        for free in (x32, "z" * 32):
            with self.subTest(free=free):                                                # was refused: no index needed
                witness = cti.cti_witness("pc", {"check": ["0", "1"], SPEC: [free, free]}, {}, {}, spec_declarations(""))
                self.assertEqual([s.path for s in witness.signals], ["check"])
                self.assertEqual(witness.source["unknown"], [SPEC])
        known = cti.cti_witness("pc", {"check": ["0", "1"], SPEC: ["0" * 31 + "1", x32]}, {}, {}, spec_declarations(""))
        self.assertIn(f"{SPEC} == 32'b{'0' * 31}1", blk.pins(known, 0))                  # whole value: no index
        self.assertIsNone(known.frames[1][SPEC])
        partial = {"check": ["0", "1"], SPEC: ["x" * 28 + "0100", x32]}
        for declared_range, lsb in (("[31:0] ", 0), ("[34:3] ", 3)):
            with self.subTest(declared_range=declared_range):
                witness = cti.cti_witness("pc", partial, {}, {}, spec_declarations(declared_range))
                self.assertEqual([t for t in blk.pins(witness, 0) if t.startswith(SPEC)],
                                 [f"{SPEC}[{lsb + 3}] == 1'b0", f"{SPEC}[{lsb + 2}] == 1'b1",
                                  f"{SPEC}[{lsb + 1}] == 1'b0", f"{SPEC}[{lsb}] == 1'b0"])
        for declarations in (spec_declarations(""), spec_declarations("[0:31] "), {}):
            with self.subTest(declarations=declarations):
                with self.assertRaisesRegex(cti.Refused, "no bit index is guessed"):
                    cti.cti_witness("pc", partial, {}, {}, declarations)

    def test_an_all_x_checker_operand_is_left_free_in_the_gate(self):
        self.start()
        self.sst(files={"cti-signals.vcd": VCD_X, "cti.vcd": VCD_X})
        report = self.gate()
        self.assertEqual(report["problems"], [])
        lines = (self.out / "gate" / "script.tcl").read_text().splitlines()
        self.assertFalse(any(f"cti_width path {SPEC} " in l for l in lines))           # not a witness signal
        h1 = next(l for l in lines if l.startswith(f"cover -name {blk.COVER_PREFIX}GH_H1 "))
        self.assertNotIn(f"{SPEC} == 32'b", h1)
        self.assertNotIn(f"{SPEC}[", h1)
        self.assertIn(f"{OPCODE}[0] == 1'b1", h1)                                        # allowed names unchanged

    # --- gate ----------------------------------------------------------------------------------

    def test_the_gate_binds_the_rebuilt_request_and_the_declared_provider_turn(self):
        self.start()
        self.sst()
        turn = self.model_turn()
        (turn / "request.json").write_bytes((turn / "request.json").read_bytes() + b" ")
        with self.assertRaisesRegex(sg.GlobalRefused, "not the one rebuilt"):
            self.gate(turn=turn)
        with self.assertRaisesRegex(cti.Refused, "declared trusted completed turn"):
            self.gate(declared=dict(DECLARED, effort="medium"))
        with self.assertRaisesRegex(sg.GlobalRefused, "At most 2"):
            self.gate(turn=self.model_turn(candidates=(("h_a", H1), ("h_b", H2), ("h_c", H1))))
        self.api = OtherAdmission()
        with self.assertRaisesRegex(sg.GlobalRefused, "admission is not of this request"):
            self.gate()
        self.api = RequestApiDouble()
        self.assertFalse((self.out / "gate").exists())                                   # refusals use no stage
        self.assertEqual(len(self.runs.launches), 2)

    def test_the_gate_pins_global_private_names_in_the_prefix_and_decides_eligibility(self):
        report = self.through_gate()
        self.assertEqual(report["problems"], [])
        self.assertEqual({i: r["eligible"] for i, r in report["rows"].items()}, {"h_a": True, "h_b": False})
        self.assertEqual(report["rows"]["h_b"]["feedback"], "not_blocked")
        lines = (self.out / "gate" / "script.tcl").read_text().splitlines()
        self.assertIn(f"reset -init_state {runner.tcl_string(native.EMPTY_INIT)}", lines)
        h1 = next(l for l in lines if l.startswith(f"cover -name {blk.COVER_PREFIX}GH_H1 "))
        frames = h1.split("{", 1)[1].rsplit("}", 1)[0].split(" ##1 ")
        self.assertIn(f"({H1})", frames[0])
        self.assertNotIn(f"({H1})", frames[1])                                           # prefix only
        self.assertIn(f"{OPCODE}[0] == 1'b1", frames[0])                                 # decode-private, known bit
        self.assertNotIn(f"{OPCODE}[1]", frames[0])                                      # unknown bits stay free
        self.assertNotIn("clock", h1)

    def test_an_uncovered_baseline_or_unknown_cover_makes_nothing_eligible(self):
        for name, statuses in {"base": {"BASE": "unreachable"}, "unknown": {"H1": "undetermined"}}.items():
            with self.subTest(name=name):
                self.out = self.tmp / f"g-{name}"
                self.start()
                self.sst()
                report = self.gate(statuses)
                self.assertFalse(report["rows"]["h_a"]["eligible"])

    # --- direct proof, revalidation and certificates -------------------------------------------

    def test_direct_proof_and_revalidated_identity(self):
        self.through_gate()
        with self.assertRaisesRegex(sg.GlobalRefused, "not a gate-blocked helper"):
            self.proof("h_b")
        self.assertEqual(self.proof()["verdict"], "proved_global")
        first = sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)
        second = sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)
        self.assertEqual(first["helper_key"], second["helper_key"])
        ident = first["identity"]
        self.assertEqual((ident["scope"], ident["expression"], ident["referenced"]), ("global", H1, [OPCODE]))
        self.assertEqual((ident["gate"]["verdict"], ident["gate"]["baseline"]), ("blocked", "covered"))
        self.assertEqual(ident["provider"]["declared"], DECLARED)
        self.assertEqual((ident["source_sha256"], ident["context"]["job"]), (PINS, str(self.job.resolve())))
        self.assertEqual(ident["expression_sha256"], generation.digest(H1.encode()))
        self.assertEqual(first["helper_key"], generation.digest(generation.json_bytes(ident)))
        self.assertEqual((first["direct"]["verdict"], first["direct"]["helper_key"]), ("proved_global", first["helper_key"]))
        self.assertEqual(first["direct"]["policy"], {"prove_seconds": 60, "engine_jobs": 2, "watchdog_seconds": 150})
        with self.assertRaisesRegex(sg.GlobalRefused, "not an individually blocked"):
            sg.revalidate_helper(self.job, self.root, self.out, "h_b", self.api)

    def test_pending_refuted_and_malformed_direct_proofs_are_distinct(self):
        cases = {"time_limit": "pending_global", "cex": "refuted_global", "undetermined": "error"}
        for status, verdict in cases.items():
            with self.subTest(status=status):
                self.out = self.tmp / f"g-proof-{status}"
                self.through_gate()
                self.assertEqual(self.proof(status=status)["verdict"], verdict)
        self.out = self.tmp / "g-proof-dup"
        self.through_gate()
        dup = [record("civ_gh_1", sg.PROOF_KIND, "proven")] * 2
        self.assertEqual(self.proof(records=dup)["verdict"], "error")

    def test_the_retry_uses_only_verified_certificates_and_keeps_per_target_outcomes(self):
        self.through_gate()
        with self.assertRaisesRegex(sg.GlobalRefused, "no direct proof run yet"):
            sg.retry(self.out, api=self.api)
        self.proof()
        key = sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)["helper_key"]
        wrong = sg.certificate("direct_global", self.out, "h_a", "0" * 64)
        with self.assertRaisesRegex(sg.GlobalRefused, "another helper identity"):
            sg.retry(self.out, [wrong], self.api)
        unbound = dict(sg.certificate("direct_global", self.out, "h_a", key), helper_key="0" * 64)
        with self.assertRaisesRegex(sg.GlobalRefused, "different helper keys"):
            sg.verify_certificate(self.job, self.root, unbound, self.api)
        modular = sg.certificate("modular_q_eq_h", self.out, "h_a", key, consumer_phase=str(self.tmp / "qh"))
        self.assertEqual(modular["binding"], {"global_run_dir": str(self.out), "candidate_id": "h_a", "helper_key": key})
        if not callable(getattr(native, "verify_modular", None)):
            with self.assertRaisesRegex(sg.GlobalRefused, "verify_modular is not integrated"):
                sg.verify_certificate(self.job, self.root, modular, self.api)
        ident = sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)["identity"]
        with mock.patch.object(native, "verify_modular", lambda job, ws, cert: ident, create=True):
            self.assertEqual(sg.verify_certificate(self.job, self.root, modular, self.api), ident)
        with mock.patch.object(native, "verify_modular", lambda job, ws, cert: dict(ident, expression="1"), create=True):
            with self.assertRaisesRegex(sg.GlobalRefused, "does not return this helper identity"):
                sg.verify_certificate(self.job, self.root, modular, self.api)
        roster = {"event": "cti_rosters", "asserts": " ".join(h.TARGETS.values()),
                  "assumes": " ".join([*h.ASSUMPTIONS, "<embedded>::civ_gh_cert_1"])}
        self.runs.queue.append((connected(roster, record(RD, sg.P_KIND, "proven"),
                                          record(PC, sg.P_KIND, "time_limit")), {}))
        report = sg.retry(self.out, api=self.api)
        self.assertEqual({t: r["outcome"] for t, r in report["targets"].items()},
                         {"rd": "proved_under_certified_h", "pc": "pending"})
        self.assertFalse(report["whole_case_proved"])
        self.assertEqual([x["expression"] for x in report["helpers"]], [H1])
        with self.assertRaisesRegex(cti.Refused, "at most once"):
            sg.retry(self.out, api=self.api)

    def test_a_refuted_helper_gives_no_certificate_and_code_drift_refuses(self):
        self.through_gate()
        self.proof(status="cex")
        with self.assertRaisesRegex(sg.GlobalRefused, "No certified helper"):
            sg.retry(self.out, api=self.api)
        record_ = sg.flow_record(self.out)
        record_["code"] = dict(record_["code"], drift="0")
        (self.out / "flow.json").write_bytes(generation.json_bytes(record_))
        with self.assertRaisesRegex(sg.GlobalRefused, "code changed"):
            sg.bundle(self.out, self.api)


@unittest.skipUnless(importlib.util.find_spec("civ.serv_helper_request") is not None,
                     "civ.serv_helper_request (api32) is not integrated in this tree")
class RequestApiIntegration(Base):
    """Against the real module: its call set, its bundle checker and its identity material."""

    def test_the_real_request_layer_offers_the_calls_this_flow_uses(self):
        self.assertIsNotNone(sg.request_api())

    def test_the_real_bundle_checker_accepts_this_flows_bundle(self):
        real = sg.request_api()
        self.start()
        self.sst()
        bundle = json.loads(json.dumps(sg.bundle(self.out, self.api)))
        job = {"dir": self.job, "record": native.job_record(self.job)}
        self.assertEqual(real.check_bundle(bundle, job), ("global", [], []))
        self.assertEqual(real.read_export(bundle["cti"]), (self.out / "sst" / "cti-signals.vcd").read_text())
        vocab = real.vocabulary(real.read_export(bundle["cti"]), h.BOUNDARIES[native.job_record(self.job)["boundary"]],
                                "global")
        self.assertIn(OPCODE, {row["path"] for row in vocab["allowed"]})                 # decode body is global vocabulary
        self.assertEqual(real.referenced_bases(H1), [OPCODE])

    def test_the_real_candidate_material_drives_the_identity(self):
        real = sg.request_api()
        admission = {"candidates": [{"id": "h_a", "expression": H1, "signals": [OPCODE],
                                     "verdict": "admitted_for_gate", "referenced": [OPCODE]}]}
        self.assertEqual(real.candidate(admission, "h_a"), self.api.candidate(admission, "h_a"))


if __name__ == "__main__":
    unittest.main()
