"""Offline tests for the SERV hierarchy request/response bridge.

The job is a synthetic fixture generated from the SERV boundary table: its RTL is
port/register scaffolding only, its phase records are hand-written shapes and
every candidate expression below is a test string, not a proposed contract. No
native, model or network call is made.

Before integration `civ.serv_hierarchy` lives in the SERV worktree; it is loaded
read-only from CIV_SERV_HIERARCHY or the sibling checkout, else the tests skip.
"""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import civ
from civ import claude_provider, generation
from civ.generation import GenerationRequest, digest, json_bytes


def load_serv_hierarchy():
    try:
        from civ import serv_hierarchy
        return serv_hierarchy
    except ImportError:
        pass
    default = Path(__file__).resolve().parents[2] / "serv" / "src" / "civ" / "serv_hierarchy.py"
    path = Path(os.environ.get("CIV_SERV_HIERARCHY", default))
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("civ.serv_hierarchy", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["civ.serv_hierarchy"] = module
    spec.loader.exec_module(module)
    civ.serv_hierarchy = module
    return module


h = load_serv_hierarchy()
if h is not None:
    from civ import serv_hierarchy_request as bridge

SIGNALS = ["i_wb_rdt", "i_wb_en", "o_rd_op", "o_alu_rd_sel"]
CONSUMER_RUN, REPLAY_RUN = "20261124T000000Z-consumer-000000000000", "20261124T000100Z-replay-000000000000"
VCD = """$scope module testbench $end
$var wire 1 ! clock $end
$scope module wrapper $end
$scope module uut $end
$scope module cpu $end
$scope module decode $end
$var wire 30 " i_wb_rdt [31:2] $end
$var wire 1 # i_wb_en $end
$upscope $end
$upscope $end
$upscope $end
$upscope $end
$upscope $end
$enddefinitions $end
#0
0!
b0 "
0#
#5
1!
#10
0!
b101 "
1#
#15
1!
#20
0!
"""


def module_text(boundary):
    ports = []
    for port in boundary.ports:
        if port.name == "i_wb_rdt":
            rng = "[31:2] "
        else:
            rng = f"[{port.width - 1}:0] " if port.width > 1 else ""
        ports.append(f"  {port.direction} wire {rng}{port.name}")
    regs = [f"  reg {f'[{w - 1}:0] ' if vector else ''}{name};" for name, w, vector in boundary.state]
    return ("// synthetic scaffolding for bridge tests, not SERV RTL\n"
            f"module {boundary.module} #(parameter [0:0] PRE_REGISTER = 1, parameter [0:0] MDU = 0) (\n"
            + ",\n".join(ports) + ");\n" + "\n".join(regs) + "\nendmodule\n")


def top_text(boundary):
    conns = ",\n".join(f"    .{p.name}({p.parent_net})" for p in boundary.ports)
    return ("module serv_top;\n  serv_decode #(.PRE_REGISTER(PRE_REGISTER), .MDU(MDU)) decode (\n"
            + conns + ");\nendmodule\n")


@unittest.skipIf(h is None, "civ.serv_hierarchy is not available")
class BridgeTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.boundary = h.DECODE
        self.job = self.make_job()

    # --- fixture -----------------------------------------------------------------

    def make_job(self, case_id="serv_insn_add"):
        job = self.root / "job"
        prepared = job / "prepared"
        prepared.mkdir(parents=True)
        files = {"serv_decode.v": module_text(self.boundary), "serv_top.v": top_text(self.boundary),
                 "serv.init": "reset 1'b1\n", "rvfi_insn_check.sv": "// checker fixture\n",
                 "insn_add.v": "// spec fixture\n"}
        for name, text in files.items():
            (prepared / name).write_text(text)
        (prepared / "prepared.json").write_text(json.dumps(
            {"case_id": case_id, "sha256": {n: digest(t.encode()) for n, t in files.items()}}))
        (prepared / "case.json").write_text('{"case_id": "%s"}\n' % case_id)
        (prepared / "hierarchy-case.json").write_text(json.dumps(
            {"case": {"case_id": case_id, "insn": "add"}}))
        record = {"adapter": "serv_hierarchy", "case_id": case_id, "boundary": "decode",
                  "instance": self.boundary.instance, "module": self.boundary.module,
                  "prepared_case_sha256": digest((prepared / "case.json").read_bytes()),
                  "source_check": h.verify_source(self.boundary, files["serv_decode.v"],
                                                  files["serv_top.v"])}
        (job / "job.json").write_text(json.dumps(record))
        run_dir = self.root / "workspace" / "artifacts" / "runs" / CONSUMER_RUN
        run_dir.mkdir(parents=True)
        (run_dir / "civ-trace-0.vcd").write_text(VCD)
        self.trace = {"property": h.TARGETS["rd"], "trace_id": "1", "waveform": "civ-trace-0.vcd"}
        self.consumer_dir = job / "phases" / "consumer-aaaaaaaaaaaa"
        self.replay_dir = job / "phases" / "replay-bbbbbbbbbbbb"
        self.consumer = {
            "phase": "consumer", "boundary": "decode", "case_id": case_id, "contracts": [],
            "call": {"run_id": CONSUMER_RUN, "run_dir": str(run_dir)}, "cut_valid": True,
            "checks": {"init_relation": {"relation": "equal_all_free"},
                       "connected_parameters": {"MDU": "1'b0", "PRE_REGISTER": "1'b1"}},
            "targets": {
                "rd": {"property": h.TARGETS["rd"], "verdict": "abstract_cex_unresolved",
                       "native": {"trace_length": "2", "trace_id": "1"}, "trace": self.trace},
                "pc": {"property": h.TARGETS["pc"], "verdict": "pending", "native": None,
                       "trace": None}},
        }
        raw = VCD.encode()
        frames = [{"frame": i, "reset": "1" if i == 0 else "0",
                   **{p.name: ("0" * p.width if p.name != "o_ext_funct3" else None)
                      for p in self.boundary.outputs}} for i in range(2)]
        self.replay = {
            "phase": "replay", "call": {"run_id": REPLAY_RUN}, "consumer_phase": str(self.consumer_dir),
            "consumer_run_id": CONSUMER_RUN, "target": "rd", "trace": self.trace,
            "waveform": {"file": str(run_dir / "civ-trace-0.vcd"), "sha256": digest(raw),
                         "bytes": len(raw)},
            "frames": frames,
            "unresolved_terms": [{"frame": i, "port": "o_ext_funct3", "value": None} for i in range(2)],
            "violation": h.VIOLATIONS["rd"], "sequence_sha256": "0" * 64,
            "verdict": "spurious_for_this_projection", "problems": [],
        }
        self.write_records()
        return job

    def write_records(self):
        for directory, record in ((self.consumer_dir, self.consumer), (self.replay_dir, self.replay)):
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "record.json").write_text(json.dumps(record))

    def build(self, **kwargs):
        kwargs.setdefault("signals", SIGNALS)
        return bridge.build_request(self.job, self.consumer_dir, self.replay_dir, **kwargs)

    def write_request(self):
        request = self.build()
        path = self.root / "request.json"
        path.write_bytes(request.payload)
        return path, digest(request.payload)

    def respond(self, candidates, **extra):
        path = self.root / f"response-{len(list(self.root.glob('response-*')))}.json"
        path.write_bytes(json_bytes({"candidates": candidates, "model_id": "claude-opus-5-5",
                                     "backend_id": "claude-cli", **extra}))
        return path

    @staticmethod
    def candidate(expression, signals, cid="c_test"):
        return {"id": cid, "expression": expression, "rationale": "test string", "signals": signals}

    # --- request ------------------------------------------------------------------

    def test_request_is_a_typed_vector_contract_request(self):
        request = self.build()
        record = claude_provider.read_request(request.payload)   # what the CLI reads on stdin
        self.assertEqual(record.task, generation.CONTRACT_CANDIDATES)
        self.assertEqual(request.max_candidates, 3)
        interface = generation.contract_dialect(request)
        self.assertEqual(interface.names, tuple(SIGNALS))
        self.assertEqual(dict(interface.signals)["i_wb_rdt"], 30)
        self.assertIn(b"context.contract_interface", claude_provider.render_prompt(request))
        context = json.loads(request.payload)["context"]
        declared = {d["name"]: d for d in context["port_declarations"]}
        self.assertEqual(len(declared), len(self.boundary.ports))
        self.assertEqual((declared["i_wb_rdt"]["declared_range"], declared["i_wb_rdt"]["msb_index"],
                          declared["i_wb_rdt"]["lsb_index"]), ("[31:2]", 31, 2))
        self.assertTrue(declared["o_rd_op"]["in_contract_interface"])
        self.assertFalse(declared["o_csr_en"]["in_contract_interface"])
        self.assertEqual(context["contract_interface"]["signals"][0]["cut_boundary_net"],
                         "wrapper.uut.cpu.decode.i_wb_rdt")
        self.assertEqual(context["target"]["property"], h.TARGETS["rd"])
        self.assertEqual(context["target"]["violation"], h.VIOLATIONS["rd"])
        self.assertEqual(context["environment"]["original_assumptions"], list(h.ASSUMPTIONS))
        # Bindings name the exact bytes read.
        bindings = context["bindings"]
        self.assertEqual(bindings["job.json_sha256"], digest((self.job / "job.json").read_bytes()))
        self.assertEqual(bindings["waveform_sha256"], digest(VCD.encode()))
        self.assertEqual(bindings["consumer_record_sha256"],
                         digest((self.consumer_dir / "record.json").read_bytes()))
        self.assertEqual(bindings["replay_run_id"], REPLAY_RUN)
        # The witness: replayed cut outputs plus inputs sampled from the waveform.
        frames = context["trace"]["frames"]
        self.assertEqual([f["reset"] for f in frames], ["1", "0"])
        self.assertIsNone(frames[0]["cut_outputs"]["o_ext_funct3"])
        self.assertEqual(frames[1]["retained_inputs"], {"i_wb_rdt": "0" * 27 + "101", "i_wb_en": "1"})
        self.assertEqual(len(context["trace"]["unresolved_replay_terms"]), 2)
        # Nothing seeds a formula: no accepted or prior contract text in a fresh request.
        self.assertEqual((context["accepted"], context["prior_attempts"]), ([], []))
        self.assertIn("temporal", context["contract_grammar"])
        self.assertEqual(context["context_sha256"],
                         digest(json_bytes({k: v for k, v in context.items() if k != "context_sha256"})))

    def test_default_interface_is_every_non_clock_port(self):
        request = self.build(signals=[])
        expected = [p.name for p in self.boundary.ports if p.name != "clk"]
        self.assertEqual(len(expected), 46)
        interface = generation.contract_dialect(request)
        self.assertEqual(list(interface.names), expected)
        widths = dict(interface.signals)
        self.assertEqual((widths["i_wb_rdt"], widths["o_immdec_en"], widths["o_ext_funct3"]),
                         (30, 4, 3))
        context = json.loads(request.payload)["context"]
        self.assertEqual([s["kind"] for s in context["contract_interface"]["signals"]].count(
            "cut_instance_output"), 44)
        declared = {d["name"]: d for d in context["port_declarations"]}
        self.assertTrue(all(d["in_contract_interface"] for n, d in declared.items() if n != "clk"))
        self.assertFalse(declared["clk"]["in_contract_interface"])
        self.assertEqual({k: declared["i_wb_rdt"][k] for k in
                          ("declared_range", "msb_index", "lsb_index", "width", "direction")},
                         {"declared_range": "[31:2]", "msb_index": 31, "lsb_index": 2,
                          "width": 30, "direction": "input"})
        self.assertEqual(declared["o_alu_rd_sel"]["declared_range"], "[2:0]")
        # The CLI default is the same full interface, without --signal.
        output = self.root / "default.json"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bridge.main(["request", "--job", str(self.job), "--consumer",
                                          str(self.consumer_dir), "--replay", str(self.replay_dir),
                                          "--output", str(output)]), 0)
        self.assertEqual(output.read_bytes(), request.payload)

    def test_explicit_interface_selection_is_checked(self):
        for names, reason in ((["opcode", "o_rd_op"], "not non-clock"),
                              (["clk", "o_rd_op"], "not non-clock"),
                              (["i_wb_rdt", "i_wb_en"], "at least one cut output"),
                              (["o_rd_op", "o_rd_op"], "distinct")):
            with self.subTest(names=names), self.assertRaisesRegex(bridge.Refused, reason):
                self.build(signals=names)
        with patch.object(bridge, "MAX_VECTOR_SIGNALS", 45), \
                self.assertRaisesRegex(bridge.Refused, "1..45 distinct"):
            self.build(signals=[])   # oversized is refused, never filtered

    def test_feedback_is_carried_from_the_same_job_only(self):
        provider = self.job / "phases" / "provider-cccccccccccc"
        provider.mkdir()
        (provider / "record.json").write_text(json.dumps({
            "phase": "provider", "boundary": "decode", "case_id": "serv_insn_add",
            "call": {"run_id": "P1"}, "usable": True, "problems": [],
            "contracts": [{"name": "c1_x", "expression": "test string", "verdict": "local_cex",
                           "property": "civ_hp_c1_x", "event": {"raw": "ignored"}}]}))
        context = json.loads(self.build(feedback_dirs=[provider]).payload)["context"]
        self.assertEqual(context["prior_attempts"][0]["contracts"],
                         [{"name": "c1_x", "expression": "test string", "verdict": "local_cex"}])
        (provider / "record.json").write_text(json.dumps({"phase": "provider", "boundary": "decode",
                                                          "case_id": "serv_insn_xori"}))
        with self.assertRaisesRegex(bridge.Refused, "another case"):
            self.build(feedback_dirs=[provider])

    def test_blocking_gate_is_stated_only_when_requested(self):
        default = self.build()
        self.assertNotIn(b"blocking_gate", default.payload)
        self.assertNotIn(bridge.GATE_INSTRUCTION.strip().encode(), default.payload)
        gated = json.loads(self.build(gate=True).payload)
        self.assertTrue(gated["instructions"].endswith(bridge.GATE_INSTRUCTION))
        self.assertIn("exclude the witness", gated["instructions"])
        self.assertIn("hold for every behaviour of the real module", gated["instructions"])
        self.assertIn("null values are unknown", gated["context"]["blocking_gate"]["witness"])
        self.assertEqual(gated["context"]["context_sha256"], digest(json_bytes(
            {k: v for k, v in gated["context"].items() if k != "context_sha256"})))

    def test_blocking_feedback_keeps_ids_verdicts_and_reasons(self):
        gate = self.job / "phases" / "blocking-dddddddddddd"
        gate.mkdir()
        (gate / "record.json").write_text(json.dumps({
            "phase": "blocking", "boundary": "decode", "case_id": "serv_insn_add", "call": {"run_id": "G1"},
            "usable": True, "problems": [], "target": "rd", "baseline": "covered", "eligible": ["c1_x"],
            "candidates": {"c1_x": {"expression": "o_rd_op == 1'b0", "shape": None, "verdict": "blocked",
                                    "candidate_id": "c_a", "check_key": "k"},
                           "c2_y": {"expression": "o_rd_op == o_rd_op", "shape": None,
                                    "verdict": "not_blocked", "candidate_id": "c_b"}},
            "not_eligible": [{"name": "c2_y", "verdict": "not_blocked",
                              "reason": "does not exclude the driving witness"}]}))
        attempt = json.loads(self.build(feedback_dirs=[gate]).payload)["context"]["prior_attempts"][0]
        self.assertEqual((attempt["phase"], attempt["target"], attempt["eligible"]), ("blocking", "rd", ["c1_x"]))
        self.assertEqual([c["verdict"] for c in attempt["candidates"]], ["blocked", "not_blocked"])
        self.assertEqual(attempt["not_eligible"][0]["reason"], "does not exclude the driving witness")
        self.assertNotIn("check_key", json.dumps(attempt))

    LOCAL = {"kind": "local_helper", "candidate_id": "h_a", "assume": "civ_lh_h_a", "expression": "test string",
             "proof_phase": "/phases/hproof-eeeeeeeeeeee", "proof_run_id": "HP1", "proof_script_sha256": "1" * 64,
             "gate_phase": "/phases/hgate-ffffffffffff", "gate_run_id": "HG1", "sst_phase": "/phases/sst-0",
             "consumer_phase": "/phases/consumer-0", "request_sha256": "2" * 64, "response_sha256": "3" * 64,
             "contracts_used": [{"name": "c1_x", "expression": "o_rd_op == 1'b0", "provider_run_id": "P1"}]}
    OLD_CHECK = ("each candidate alone must exclude the witness in context.trace, in this same abstract consumer "
                 "(cut, original assumptions, initial state and imported contracts), before it is proved")

    def with_local(self, *local):
        self.consumer["contracts"] = [{"name": "c1_x", "expression": "o_rd_op == 1'b0", "provider_run_id": "P1"}]
        self.consumer["local_helpers"] = list(local)
        self.write_records()

    def test_local_helpers_are_stated_with_their_binding(self):
        self.with_local(self.LOCAL)
        request = json.loads(self.build(gate=True).payload)
        context = request["context"]
        self.assertEqual(context["environment"]["imported_contracts"], ["c1_x"])
        self.assertEqual(context["environment"]["local_helpers"], ["civ_lh_h_a"])
        self.assertEqual(context["local_helpers"]["helpers"], [{
            "candidate_id": "h_a", "assume": "civ_lh_h_a", "expression": "test string", "proof_run_id": "HP1",
            "proof_script_sha256": "1" * 64, "gate_run_id": "HG1", "helper_request_sha256": "2" * 64,
            "helper_response_sha256": "3" * 64, "contracts_used": ["c1_x"]}])
        self.assertEqual(context["local_helpers"]["assumed_in"],
                         ["the abstract consumer that produced context.trace",
                          "the blocking gate in context.blocking_gate"])
        self.assertIn("not contract vocabulary", context["local_helpers"]["contract_signals"])
        self.assertIn("imported contracts and the local helpers in context.local_helpers",
                      context["blocking_gate"]["check"])
        self.assertNotIn("proof_phase", json.dumps(context["local_helpers"]))
        self.assertEqual(context["bindings"]["consumer_record_sha256"],
                         digest((self.consumer_dir / "record.json").read_bytes()))
        self.assertEqual(context["context_sha256"],
                         digest(json_bytes({k: v for k, v in context.items() if k != "context_sha256"})))
        ungated = json.loads(self.build().payload)["context"]
        self.assertEqual(ungated["local_helpers"]["assumed_in"],
                         ["the abstract consumer that produced context.trace"])
        self.assertNotIn("blocking_gate", ungated)
        two = dict(self.LOCAL, candidate_id="h_b", assume="civ_lh_h_b")
        self.with_local(self.LOCAL, two)
        self.assertEqual(json.loads(self.build(gate=True).payload)["context"]["environment"]["local_helpers"],
                         ["civ_lh_h_a", "civ_lh_h_b"])
        for local in ([], [self.LOCAL, two, dict(two, candidate_id="h_c", assume="civ_lh_h_c")],
                      [dict(self.LOCAL, assume="civ_lh_h_b")], [dict(self.LOCAL, kind="certificate")],
                      [dict(self.LOCAL, expression="")], [dict(self.LOCAL, expression="x" * 4001)], ["h_a"]):
            with self.subTest(local=str(local)[:60]), self.assertRaisesRegex(bridge.Refused, "local helper"):
                self.with_local(*local)
                self.build(gate=True)

    def test_requests_without_local_helpers_are_unchanged(self):
        for gate in (False, True):
            with self.subTest(gate=gate):
                payload = self.build(gate=gate).payload
                self.assertNotIn(b"local_helper", payload)
                context = json.loads(payload)["context"]
                self.assertEqual(set(context["environment"]), {"original_assumptions", "imported_contracts", "note"})
                if gate:
                    self.assertEqual(context["blocking_gate"]["check"], self.OLD_CHECK)
        self.consumer["contracts"] = [{"name": "c1_x", "expression": "o_rd_op == 1'b0", "provider_run_id": "P1"}]
        self.write_records()
        plain = json.loads(self.build(gate=True).payload)
        self.with_local(self.LOCAL)
        local = json.loads(self.build(gate=True).payload)
        context = local["context"]
        del context["local_helpers"], context["environment"]["local_helpers"]
        context["blocking_gate"]["check"] = self.OLD_CHECK
        for record in (plain, local):
            del record["context"]["context_sha256"], record["context"]["bindings"]["consumer_record_sha256"]
        self.assertEqual(json_bytes(local), json_bytes(plain))

    def test_unusable_or_mismatched_witnesses_are_refused(self):
        cases = (
            ("replay witness", lambda: self.replay.update(verdict="original_violation_witness"),
             "not a clean"),
            ("replay unknown", lambda: self.replay.update(verdict="unknown"), "not a clean"),
            ("replay problems", lambda: self.replay.update(problems=["policy"]), "not a clean"),
            ("other consumer", lambda: self.replay.update(consumer_run_id="other"), "not planned"),
            ("other trace", lambda: self.replay.update(trace=dict(self.trace, trace_id="2")),
             "not planned"),
            ("unknown target", lambda: self.replay.update(target="mem"), "unknown target"),
            ("other violation", lambda: self.replay.update(violation="1"), "violation differs"),
            ("waveform digest", lambda: self.replay["waveform"].update(sha256="0" * 64),
             "Waveform bytes"),
            ("frame count", lambda: self.replay.update(frames=self.replay["frames"][:1]), "frames"),
            ("proved target", lambda: self.consumer["targets"]["rd"].update(verdict="proved"),
             "no exported"),
            ("invalid cut", lambda: self.consumer.update(cut_valid=False), "cut is not valid"),
            ("other case", lambda: self.consumer.update(case_id="serv_insn_sw"), "another case"),
            ("other boundary", lambda: self.consumer.update(boundary="alu"), "another case"),
        )
        for name, mutate, reason in cases:
            with self.subTest(case=name):
                saved = json.loads(json.dumps((self.consumer, self.replay)))
                mutate()
                self.write_records()
                with self.assertRaisesRegex(bridge.Refused, reason):
                    self.build()
                self.consumer, self.replay = saved
                self.write_records()
        self.build()  # control: restored records build

    def test_source_drift_and_foreign_phase_directories_are_refused(self):
        outside = self.root / "consumer-dddddddddddd"
        outside.mkdir()
        (outside / "record.json").write_text(json.dumps(self.consumer))
        with self.assertRaisesRegex(bridge.Refused, "not a consumer phase directory of this job"):
            bridge.build_request(self.job, outside, self.replay_dir, SIGNALS)
        with self.assertRaisesRegex(bridge.Refused, "not a consumer phase"):
            bridge.build_request(self.job, self.replay_dir, self.replay_dir, SIGNALS)
        decode = self.job / "prepared" / "serv_decode.v"
        decode.write_text(decode.read_text() + "// edited\n")
        with self.assertRaisesRegex(bridge.Refused, "Source drift: prepared serv_decode.v"):
            self.build()

    def test_cli_writes_fresh_files_only(self):
        output = self.root / "fresh.json"
        argv = ["request", "--job", str(self.job), "--consumer", str(self.consumer_dir),
                "--replay", str(self.replay_dir), "--output", str(output)]
        argv += [item for name in SIGNALS for item in ("--signal", name)]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(bridge.main(argv), 0)
        self.assertEqual(json.loads(out.getvalue())["sha256"], digest(output.read_bytes()))
        before = output.read_bytes()
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(bridge.main(argv), 1)
        self.assertIn("overwrite", err.getvalue())
        self.assertEqual(output.read_bytes(), before)

    # --- response -----------------------------------------------------------------

    def test_response_is_bound_to_the_exact_request_and_copied_verbatim(self):
        request, sha = self.write_request()
        expression = "o_rd_op  !=  (i_wb_en & 1'b1)"   # odd spacing must survive
        response = self.respond([self.candidate(expression, ["o_rd_op", "i_wb_en"])])
        status, out = bridge.convert(request, response, "claude-cli:claude-opus-5-5", sha)
        self.assertEqual(status, "contracts")
        (contract,) = out["contracts"]
        self.assertEqual(set(contract), {"name", "expression", "origin"})
        self.assertEqual(contract["expression"], expression)
        self.assertRegex(contract["name"], r"\Ac1_[0-9a-f]{12}\Z")
        self.assertRegex(contract["name"], bridge.CONTRACT_NAME)
        provenance = out["provenance"]
        self.assertEqual(provenance["request_sha256"], sha)
        self.assertEqual(provenance["response_sha256"], digest(response.read_bytes()))
        self.assertEqual(provenance["model_id"], "claude-opus-5-5")
        self.assertEqual(provenance["artifact_binding"], "unbound_to_provider_artifacts")
        self.assertEqual(provenance["candidate_names"][0]["candidate_id"], "c_test")
        self.assertEqual(provenance["replay_run_id"], REPLAY_RUN)
        # The native contracts loader reads exactly this shape.
        self.assertEqual(h.check_expression(contract["expression"], self.boundary),
                         ("i_wb_en", "o_rd_op"))

    def test_hash_context_and_artifact_mismatches_are_refused(self):
        request, sha = self.write_request()
        response = self.respond([])
        with self.assertRaisesRegex(bridge.Refused, "hash to"):
            bridge.convert(request, response, "claude-cli:claude-opus-5-5", "0" * 64)
        # Edited context with a recomputed outer hash: the context digest still fails.
        record = json.loads(request.read_bytes())
        record["context"]["target"]["choice"] = "pc"
        edited = self.root / "edited.json"
        edited.write_bytes(json_bytes(record))
        with self.assertRaisesRegex(bridge.Refused, "context_sha256"):
            bridge.convert(edited, response, "o", digest(edited.read_bytes()))
        artifacts = self.root / "native"
        artifacts.mkdir()
        (artifacts / "request.json").write_bytes(request.read_bytes())
        (artifacts / "normalized-response.json").write_bytes(b'{"candidates": []}\n')
        with self.assertRaisesRegex(bridge.Refused, "different normalized response"):
            bridge.convert(request, response, "o", sha, artifacts)
        (artifacts / "normalized-response.json").write_bytes(response.read_bytes())
        status, out = bridge.convert(request, response, "o", sha, artifacts)
        self.assertEqual((status, out["provenance"]["artifact_binding"]),
                         ("no_candidate", "provider_artifacts_match"))
        self.assertEqual(out["contracts"], [])
        with self.assertRaisesRegex(bridge.Refused, "one-line"):
            bridge.convert(request, response, "two\nlines", sha)

    def test_unsupported_private_or_excess_answers_stay_visible(self):
        request, sha = self.write_request()
        cases = (
            ("selected-out port", self.candidate("o_csr_en == 1'b0", ["o_csr_en"]), "outside"),
            ("private register", self.candidate("opcode == 5'h0", ["opcode"]), "outside"),
            ("bit select", self.candidate("i_wb_rdt[4] == 1'b1", ["i_wb_rdt"]), "token"),
            ("temporal", self.candidate("$past(o_rd_op) == 1'b0", ["o_rd_op"]), "grammar"),
            ("implication", self.candidate("i_wb_en |-> o_rd_op", ["i_wb_en", "o_rd_op"]), "grammar"),
        )
        for name, candidate, reason in cases:
            with self.subTest(case=name):
                status, out = bridge.convert(request, self.respond([candidate]), "o", sha)
                self.assertEqual((status, out["contracts"]), ("inadmissible", []))
                self.assertIn(reason, out["reason"])
        many = [self.candidate("o_rd_op", ["o_rd_op"], f"c_{i}") for i in range(4)]
        status, out = bridge.convert(request, self.respond(many), "o", sha)
        self.assertEqual(status, "inadmissible")
        self.assertIn("at most 3", out["reason"])

    def test_native_unsupported_verdict_is_reported_not_imported(self):
        request, sha = self.write_request()
        response = self.respond([self.candidate("o_rd_op", ["o_rd_op"])])
        with patch.object(h, "check_expression", side_effect=h.TemporalUnsupported("test refusal")):
            status, out = bridge.convert(request, response, "o", sha)
        self.assertEqual((status, out["contracts"]), ("none_admitted", []))
        self.assertEqual(out["not_imported"][0]["verdict"], "unsupported")
        self.assertEqual(out["not_imported"][0]["expression"], "o_rd_op")

    def test_response_cli_exit_codes_and_fresh_output(self):
        request, sha = self.write_request()
        good = self.respond([self.candidate("o_rd_op", ["o_rd_op"])])
        bad = self.respond([self.candidate("opcode", ["opcode"])])
        base = ["response", "--request", str(request), "--request-sha256", sha,
                "--origin", "claude-cli:claude-opus-5-5"]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(bridge.main(base + ["--response", str(good), "--output",
                                                 str(self.root / "c1.json")]), 0)
        summary = json.loads(out.getvalue())
        # Admitted candidates only: no native proof or import has happened.
        self.assertEqual((summary["status"], summary["admitted_candidates"], summary["not_imported"]),
                         ("contracts", 1, 0))
        self.assertNotIn("imported", summary)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bridge.main(base + ["--response", str(bad), "--output",
                                                 str(self.root / "c2.json")]), 1)
        self.assertEqual(json.loads((self.root / "c2.json").read_bytes())["status"], "inadmissible")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(bridge.main(base + ["--response", str(good), "--output",
                                                 str(self.root / "c1.json")]), 1)


def make_vcd(decls, frames):
    """decls: (scope under testbench, name, width, range text or None, id); frames: id -> bits."""
    lines = ["$scope module testbench $end", "$var wire 1 ! clock $end"]
    for scope, name, width, rng, ident in decls:
        lines += [f"$scope module {part} $end" for part in scope]
        lines.append(f"$var wire {width} {ident} {name}{' ' + rng if rng else ''} $end")
        lines += ["$upscope $end"] * len(scope)
    lines += ["$upscope $end", "$enddefinitions $end"]
    widths = {ident: width for _, _, width, _, ident in decls}
    for index, values in enumerate(frames):
        lines += [f"#{10 * index}", "0!"]
        lines += [f"{bits}{ident}" if widths[ident] == 1 else f"b{bits} {ident}"
                  for ident, bits in values.items()]
        lines += [f"#{10 * index + 5}", "1!"]
    lines += [f"#{10 * len(frames)}", "0!"]
    return "\n".join(lines) + "\n"


@unittest.skipIf(h is None, "civ.serv_hierarchy is not available")
class InputProjectionTest(unittest.TestCase):
    """Generic names only: a block `blk` under `top_u` with parent nets in `top_u`."""

    def boundary(self, *inputs):
        ports = (h.Port("clk", 1, "input", "clk"), *inputs, h.Port("q", 1, "output", "q_net"))
        return h.Boundary(key="blk", instance="top_u.blk", module="blk_m", source_file="blk.v",
                          parameters=(), clock="clk", ports=ports, state=(), note="")

    def project(self, boundary, ranges, decls, frames):
        text = make_vcd(decls, frames)
        plans = bridge.projection_plans(text, boundary, dict(ranges, clk=("", 0, 0), q=("", 0, 0)))
        samples = h.vcd_samples(text, {p["vcd_path"] for p in plans.values() if p["vcd_path"]},
                                len(frames))
        values, unresolved = bridge.project_inputs(samples, plans)
        return plans, values, unresolved

    def test_direct_instance_port_covering_its_declared_range(self):
        port = h.Port("a", 6, "input", "bus_a[9:4]")
        plans, values, unresolved = self.project(
            self.boundary(port), {"a": ("[9:4]", 9, 4)},
            [(("top_u", "blk"), "a", 6, "[9:4]", "a"), (("top_u",), "bus_a", 12, "[11:0]", "b")],
            [{"a": "101101", "b": "000000000000"}])
        self.assertEqual((plans["a"]["source"], plans["a"]["vcd_path"]),
                         ("instance_port", "testbench.top_u.blk.a"))
        self.assertEqual((values, unresolved), ([{"a": "101101"}], []))

    def test_verified_parent_identifier_alias(self):
        port = h.Port("en", 1, "input", "ack_net")
        plans, values, _ = self.project(self.boundary(port), {"en": ("", 0, 0)},
                                        [(("top_u",), "ack_net", 1, None, "k")],
                                        [{"k": "1"}, {"k": "0"}])
        plan = plans["en"]
        self.assertEqual((plan["source"], plan["vcd_path"], plan["slice"]),
                         ("parent_connection", "testbench.top_u.ack_net", None))
        self.assertIn("testbench.top_u.blk.en: not in the trace", plan["tried"])
        self.assertEqual(values, [{"en": "1"}, {"en": "0"}])

    def test_part_select_of_a_zero_based_parent_into_a_nonzero_lsb_port(self):
        port = h.Port("word", 30, "input", "bus[31:2]")
        bits = "11" + "0" * 26 + "1001"   # parent [31:0], MSB first
        plans, values, unresolved = self.project(
            self.boundary(port), {"word": ("[31:2]", 31, 2)},
            # The instance's own declaration covers only [31:7]: never used as the whole port.
            [(("top_u", "blk"), "word", 25, "[31:7]", "p"), (("top_u",), "bus", 32, "[31:0]", "w")],
            [{"p": "1" * 25, "w": bits}])
        plan = plans["word"]
        self.assertEqual((plan["source"], plan["vcd_declaration"], plan["slice"], plan["port_range"]),
                         ("parent_connection", "[31:0]", "[31:2]", "[31:2]"))
        self.assertTrue(any("does not cover the port [31:2]" in t for t in plan["tried"]))
        self.assertEqual(values[0]["word"], bits[:30])          # parent bits 31..2
        self.assertEqual(unresolved, [])

    def test_select_from_a_parent_with_nonzero_lsb(self):
        port = h.Port("nib", 4, "input", "w[13:10]")
        plans, values, _ = self.project(self.boundary(port), {"nib": ("[3:0]", 3, 0)},
                                        [(("top_u",), "w", 8, "[15:8]", "w")],
                                        [{"w": "01101001"}])     # bits 15..8
        self.assertEqual(plans["nib"]["slice"], "[13:10]")
        self.assertEqual(values[0]["nib"], "1010")                # bits 13..10

    def test_unsupported_connection_forms_stay_unknown(self):
        for name, net in (("bit select", "bus[5]"), ("computed", "a_net & b_net"),
                          ("concatenation", "{a_net, b_net}"), ("ascending", "bus[2:5]")):
            with self.subTest(form=name):
                port = h.Port("x", 1 if name != "ascending" else 4, "input", net)
                plans, values, unresolved = self.project(
                    self.boundary(port), {"x": ("", 0, 0) if name != "ascending" else ("[3:0]", 3, 0)},
                    [(("top_u",), "bus", 8, "[7:0]", "w"), (("top_u",), "a_net", 1, None, "k")],
                    [{"w": "11111111", "k": "1"}])
                self.assertIsNone(plans["x"]["source"])
                self.assertEqual(values, [{"x": None}])
                self.assertTrue(unresolved[0]["reason"])

    def test_missing_and_unresolved_values_are_null_with_reasons(self):
        port = h.Port("en", 1, "input", "ack_net")
        plans, values, unresolved = self.project(self.boundary(port), {"en": ("", 0, 0)},
                                                 [(("top_u",), "ack_net", 1, None, "k")],
                                                 [{}, {"k": "x"}, {"k": "1"}])
        self.assertEqual(values, [{"en": None}, {"en": None}, {"en": "1"}])
        self.assertEqual([u["reason"] for u in unresolved],
                         ["no value in the trace at this frame", "unresolved bits 'x'"])
        absent = self.project(self.boundary(h.Port("en", 1, "input", "gone_net")), {"en": ("", 0, 0)},
                              [(("top_u",), "ack_net", 1, None, "k")], [{"k": "1"}])
        self.assertEqual(absent[1], [{"en": None}])
        self.assertIn("gone_net: not in the trace", absent[2][0]["reason"])

    def test_partial_vectors_are_kept_only_on_request_and_never_zero_filled(self):
        port = h.Port("word", 30, "input", "bus[31:2]")
        decls = [(("top_u",), "bus", 32, "[31:0]", "w")]
        frames = [{"w": "x" * 28 + "1100"}, {"w": "0" * 32}]
        text = make_vcd(decls, frames)
        plans = bridge.projection_plans(text, self.boundary(port), {"word": ("[31:2]", 31, 2), "clk": ("", 0, 0),
                                                                     "q": ("", 0, 0)})
        samples = h.vcd_samples(text, {p["vcd_path"] for p in plans.values() if p["vcd_path"]}, 2)
        default, unresolved = bridge.project_inputs(samples, plans)
        self.assertEqual(default[0], {"word": None})                    # request trace: unknown stays null
        self.assertNotIn("partial", unresolved[0])
        plans = bridge.projection_plans(text, self.boundary(port), {"word": ("[31:2]", 31, 2), "clk": ("", 0, 0),
                                                                     "q": ("", 0, 0)})
        kept, unresolved = bridge.project_inputs(samples, plans, keep_partial=True)
        self.assertEqual(kept[0]["word"], "x" * 28 + "11")             # bits 31..2, x kept as x
        self.assertEqual(kept[1]["word"], "0" * 30)
        self.assertEqual(unresolved, [{"frame": 0, "port": "word", "reason": "unresolved bits '" + "x" * 28 + "11'",
                                       "partial": True}])

    def test_wrong_width_and_inconsistent_declarations_are_refused(self):
        cases = (
            ("wider whole net", h.Port("x", 4, "input", "bus"), ("[3:0]", 3, 0),
             [(("top_u",), "bus", 8, "[7:0]", "w")], "whole-net connection"),
            ("select outside", h.Port("x", 4, "input", "bus[9:6]"), ("[3:0]", 3, 0),
             [(("top_u",), "bus", 8, "[7:0]", "w")], "does not contain"),
            ("select width", h.Port("x", 4, "input", "bus[6:2]"), ("[3:0]", 3, 0),
             [(("top_u",), "bus", 8, "[7:0]", "w")], "not the port's 4 bits"),
            ("range vs width", h.Port("x", 4, "input", "bus[3:0]"), ("[3:0]", 3, 0),
             [(("top_u",), "bus", 8, "[3:0]", "w")], "is not 8 bits"),
            ("duplicate", h.Port("x", 4, "input", "bus[3:0]"), ("[3:0]", 3, 0),
             [(("top_u",), "bus", 8, "[7:0]", "w"), (("top_u",), "bus", 8, "[7:0]", "v")],
             "more than once"),
        )
        for name, port, rng, decls, reason in cases:
            with self.subTest(case=name):
                frames = [{d[4]: "0" * d[2] for d in decls}]
                plans, values, unresolved = self.project(self.boundary(port), {"x": rng}, decls, frames)
                self.assertIsNone(plans["x"]["source"])
                self.assertEqual(values, [{"x": None}])
                self.assertIn(reason, plans["x"]["reason"])

    def test_request_reads_parent_nets_when_the_cut_drops_instance_inputs(self):
        case = BridgeTest("test_request_is_a_typed_vector_contract_request")
        case.setUp()
        self.addCleanup(case.doCleanups)
        parent_only = make_vcd(
            [(("wrapper", "uut", "cpu"), "i_wb_rdt", 32, "[31:0]", "r"),
             (("wrapper", "uut", "cpu"), "wb_ibus_ack", 1, None, "k")],
            [{"r": "1" * 30 + "00", "k": "0"}, {"r": "0" * 29 + "101", "k": "1"}])
        waveform = Path(case.replay["waveform"]["file"])
        waveform.write_text(parent_only)
        case.replay["waveform"].update(sha256=digest(parent_only.encode()),
                                       bytes=len(parent_only.encode()))
        case.write_records()
        context = json.loads(case.build().payload)["context"]
        trace = context["trace"]
        self.assertEqual([f["retained_inputs"] for f in trace["frames"]],
                         [{"i_wb_rdt": "1" * 30, "i_wb_en": "0"},
                          {"i_wb_rdt": "0" * 29 + "1", "i_wb_en": "1"}])
        projection = trace["input_projection"]
        self.assertEqual({k: (v["source"], v["vcd_path"], v["slice"]) for k, v in projection.items()},
                         {"i_wb_rdt": ("parent_connection", "testbench.wrapper.uut.cpu.i_wb_rdt",
                                       "[31:2]"),
                          "i_wb_en": ("parent_connection", "testbench.wrapper.uut.cpu.wb_ibus_ack",
                                      None)})
        self.assertEqual(trace["unresolved_inputs"], [])
        self.assertEqual(context["bindings"]["waveform_sha256"], digest(parent_only.encode()))


if __name__ == "__main__":
    unittest.main()
