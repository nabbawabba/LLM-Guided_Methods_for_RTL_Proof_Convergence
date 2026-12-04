"""Offline tests for the SERV M1 consumer-local helper phases (serv_hierarchy_native). No Jasper/model/network.

Native runs are hand-written runner-shaped records (`test_serv_global.Runs` replacing runner.run,
laid out as `test_serv_hierarchy.Workspace` does) with a small SST export, and measured-provider
artifacts in the adapter's own shape (`test_measured_claude_provider.write_turn`). The actual
runtime-owned `serv_cti.helper_gate_parts` is required (no copy). TEST DOUBLE: the request layer
(`test_serv_global.RequestApiDouble`, patched as `native.hreq`; a real rebuild needs a real
prepared job); `RealRequestLayer` checks the same native bundle, export and vocabulary against the
real `civ.serv_helper_request`. The C gate/provider fixtures are test_serv_hierarchy.BlockingGate's.
Helper texts are fixture strings, never candidates. Nothing here is native evidence.
"""

import inspect
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from civ import blocking as blk
from civ import generation, runner, serv_bc_loop as bc, serv_cti as cti
from civ import serv_helper_request as real_request   # the real module; native.hreq is patched below
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
import test_measured_claude_provider as mp
import test_serv_global as tg
import test_serv_hierarchy as sh

D, PC, RD = h.DECODE, h.TARGETS["pc"], h.TARGETS["rd"]
INTERNAL = "wrapper.uut.cpu.bufreg.c_r"                 # a retained DUT internal outside the cut (test string)
H1, H2 = f"{INTERNAL} == 1'b0", f"{INTERNAL} != 1'b1"   # fixture strings, not candidates
VOCAB = [{"path": INTERNAL, "width": 1, "msb": 0, "lsb": 0, "declared_range": ""}]
DECLARED = tg.DECLARED
API51 = ["target", "operand_frames", "export_text", "length", "allowed", "admitted", "prefix", "source",
         "assert_prefix"]
M1_BUDGET = {"engine_jobs": 2, "limits": {"consumer": 60}, "watchdog_seconds": 150}


def m1_vcd():
    """test_serv_global.VCD plus every cut port (declared, no values: free) and one retained internal."""
    ports = "".join(f"$var wire {p.width} p{i} {p.name} {f'[{p.width - 1}:0] ' if p.width > 1 else ''}$end\n"
                    for i, p in enumerate(D.ports) if p.name != D.clock)
    opcode = "$var reg 5 + opcode [4:0] $end\n"
    text = tg.VCD.replace(opcode, opcode + ports)
    text = text.replace("$scope module decode $end", "$scope module bufreg $end\n$var reg 1 q c_r $end\n$upscope $end\n"
                        "$scope module decode $end", 1)
    return text.replace("bx1 +\n", "bx1 +\n0q\n", 1)


VCD = m1_vcd()
GUARD = {"guard": "test pin"}


def assumes_event(contracts=(), local=()):
    names = list(h.ASSUMPTIONS) + [f"<embedded>::{c['assume']}" for c in contracts] + [f"<embedded>::{a}" for a in local]
    return {"event": "h_assumes", "assumes": " ".join(names)}


def context_events(contracts=(), local=()):
    """The abstract consumer's context records (as test_serv_hierarchy.BlockingGate writes them)."""
    return [sh.SERV_CONTEXT, *sh.cut_events(),
            {"event": "h_query", "id": "module", "status": "ok", "raw": "serv_decode"},
            {"event": "h_query", "id": "clk_equiv", "status": "ok", "raw": "clock wrapper.clock"},
            {"event": "h_connected_parameter", "name": "MDU", "value": "1'b0"},
            {"event": "h_connected_parameter", "name": "PRE_REGISTER", "value": "1'b1"},
            *sh.init_events(D.instance + "."), assumes_event(contracts, local), sh.policy("consumer", 60)]


class M1Native(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.tmp = Path(scratch.name).resolve()
        self.ws = sh.Workspace(self.tmp)
        self.job, self.root = self.ws.job, self.ws.workspace
        self.runs = tg.Runs()
        self.api = tg.RequestApiDouble(vocab=VOCAB)
        # The fake prepared files carry no RVFI header: the existing validator is modelled explicitly.
        self.guard = dict(GUARD)
        patches = [mock.patch.object(runner, "run", self.runs),
                   mock.patch.object(native.guards, "macro_pin", side_effect=lambda job, sources: self.guard),
                   mock.patch.object(native, "hreq", self.api)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.files = self.tmp / "admission"     # for the reused BlockingGate admission fixture
        self.files.mkdir()

    # --- fixture phases (production functions; runner.run replaced) -----------------------------
    def consumer(self, statuses, local_proofs=(), local=(), certified=()):
        contracts = (native.load_certified(self.job, list(certified), D, self.root, require_gate=True)
                     if certified else [])
        events = context_events(contracts, local)
        for choice, target in h.TARGETS.items():
            status = statuses[choice]
            if status == "cex":
                events += [sh.result_event(target, "abstract_consumer", "cex", trace_length="2", trace_id="1"),
                           {"event": "h_trace", "property": target, "trace_id": "1", "waveform": "civ-trace-0.vcd"}]
            else:
                events.append(tg.record(target, "abstract_consumer", status))
        files = {"civ-trace-0.vcd": sh.GATE_VCD} if "cex" in statuses.values() else {}
        self.runs.queue.append((events, files))
        directory, record = native.consumer(self.job, self.root, list(certified), require_gate=True,
                                            local_proofs=list(local_proofs))
        self.assertTrue(record["cut_valid"], record.get("problems"))
        return directory

    def sst(self, consumer_dir, target="pc", trace=True, files=None):
        prop = h.TARGETS[target]
        events = context_events() + [tg.record(prop, "sst", "undetermined",
                                               raw_reason="return_value determined_or_skipped num_sst_traces 1",
                                               sst="1", trace_id="1" if trace else "")]
        if trace:
            events += [{"event": "trace", "trace_id": "1", "tag": "SST", "waveform": "cti.vcd"},
                       {"event": "sst_trace_info", "trace_id": "1", "length": "2"}, *tg.SIGNALS]
        self.runs.queue.append((events, files or {"cti-signals.vcd": VCD, "cti.vcd": VCD}))
        return native.helper_sst(self.job, self.root, consumer_dir, target)

    def turn(self, sst_dir, candidates=(("h_a", H1), ("h_b", H2))):
        request = native.helper_request(self.job, self.root, sst_dir)
        response = generation.json_bytes({"candidates": [
            {"id": i, "expression": e, "rationale": "test string", "signals": [INTERNAL]} for i, e in candidates]})
        turn = self.tmp / f"turn-{len(list(self.tmp.glob('turn-*')))}"
        turn.mkdir()
        (turn / "request.json").write_bytes(request)
        (turn / "response.json").write_bytes(response)
        mp.write_turn(turn / "artifacts", request, response=response)
        return {"request": str(turn / "request.json"), "response": str(turn / "response.json"),
                "artifacts": str(turn / "artifacts"), "declared": dict(DECLARED)}

    def gate(self, sst_dir, turn, statuses=None, init=None):
        inputs = dict(turn, sst_phase=str(sst_dir.resolve()))
        prepared = native.helper_gate_inputs(self.job, self.root, inputs)
        widths = [{"event": "cti_width", "path": s.path, "width": str(s.width)} for s in prepared["witness"].signals]
        statuses = dict({"BASE": "covered", "H1": "unreachable", "H2": "covered"}, **(statuses or {}))
        covers = [sh.result_event(f"<embedded>::{blk.COVER_PREFIX}{native.LH_PREFIX}_{k}", native.LH_GATE_KIND, v)
                  for k, v in statuses.items() if k == "BASE" or int(k[1:]) <= len(prepared["helpers"])]
        self.runs.queue.append((context_events() + (tg.init_events() if init is None else init) + widths + covers, {}))
        return native.helper_gate(self.job, self.root, sst_dir, turn["request"], turn["response"], turn["artifacts"],
                                  turn["declared"])

    def proof(self, gate_dir, candidate="h_a", status="proven"):
        name = f"civ_lh_{candidate}"
        roster = {"event": "cti_rosters", "asserts": " ".join([*h.TARGETS.values(), f"<embedded>::{name}"]),
                  "assumes": " ".join(h.ASSUMPTIONS)}
        self.runs.queue.append((context_events() + [roster, tg.record(name, native.LH_PROOF_KIND, status)], {}))
        return native.local_proof(self.job, self.root, gate_dir, candidate)

    def chain(self):
        c0 = self.consumer({"rd": "proven", "pc": "time_limit"})
        sst_dir, _ = self.sst(c0)
        turn = self.turn(sst_dir)
        gate_dir, _ = self.gate(sst_dir, turn)
        proof_dir, _ = self.proof(gate_dir)
        return c0, sst_dir, turn, gate_dir, proof_dir

    def c_gate(self, consumer_dir, replay_dir, data, blocked):
        """test_serv_hierarchy.BlockingGate.gate, with the consumer's local H in the expected roster."""
        bundle = native.gate_inputs(self.job, self.root, consumer_dir, replay_dir, data)
        events = [sh.SERV_CONTEXT, *sh.cut_events(),
                  assumes_event(bundle["certified"], [x["assume"] for x in bundle["local"]]), sh.policy("blocking", 60)]
        events += [sh.result_event(f"<embedded>::{name}", native.GATE_KIND, "unreachable" if name in blocked else "covered")
                   for name in bundle["queries"]]
        phase_dir, call = self.ws.run("blocking", bundle["script"], events, extra={
            native.GATE_FILE: data, native.GATE_REQUEST: bundle["request_bytes"],
            native.GATE_RESPONSE: bundle["response_bytes"]})
        return phase_dir, native.blocking_record(self.job, phase_dir, self.root, call, consumer_dir, replay_dir)

    def c_round(self, proofs=(), local=()):
        """A driving consumer (rd CEX), its spurious replay, a real admission, the C gate and the gate-bound
        provider, with the existing BlockingGate fixtures; returns (gate_dir, gate record, provider_dir)."""
        driving = self.consumer({"rd": "cex", "pc": "time_limit"}, proofs, local)
        replay = sh.BlockingGate.replay(self, driving)
        data = sh.BlockingGate.admit(self, driving, replay)
        gate_dir, record = self.c_gate(driving, replay, data, {f"CIV_BLK_G_{sh.NAMES['true']}"})
        self.assertTrue(record["usable"], record["problems"])
        self.assertEqual(record["eligible"], [sh.NAMES["true"]])
        subset, _ = native.gate_subset(self.job, gate_dir, self.root)
        provider_dir, _ = sh.BlockingGate.provider_run(self, subset)
        return gate_dir, record, provider_dir


class TestDefaultsAndPolicy(M1Native):
    def test_m1_off_scripts_are_byte_identical_and_budgets_are_the_bh_policy(self):
        contract = {"assume": "civ_hc_a", "consumer_expression": h.bind("!o_mdu_op", D, "consumer")}
        for contracts in ([], [contract]):
            self.assertEqual(native.consumer_script(self.job, D, contracts),
                             native.consumer_script(self.job, D, contracts, None, ()))
            self.assertEqual(native.consumer_context(self.job, D, contracts),
                             native.consumer_context(self.job, D, contracts, ()))
            self.assertNotIn("civ_lh_", native.consumer_script(self.job, D, contracts).decode())
        for phase in ("sst", "hgate", "hproof"):
            self.assertEqual(native.BUDGETS[phase], M1_BUDGET)
        self.assertEqual(native.BUDGETS["blocking"]["watchdog_seconds"], 600)   # the C gate cap stays recorded

    def test_the_shared_gate_assembly_is_the_actual_published_api(self):
        self.assertTrue(callable(getattr(cti, "helper_gate_parts", None)), "the runtime serv_cti is required")
        self.assertEqual(list(inspect.signature(cti.helper_gate_parts).parameters), API51)

    def test_an_absent_shared_gate_assembly_refuses(self):
        with mock.patch.object(native, "_cti", return_value=SimpleNamespace()):
            with self.assertRaisesRegex(ValueError, "not integrated"):
                native.shared_gate_parts(target="pc")

    def test_strict_pending_only(self):
        row = lambda event, trace=None: {"native": event, "trace": trace}
        self.assertTrue(native.strictly_pending(row(tg.record(PC, "abstract_consumer", "time_limit"))))
        for event in (sh.result_event(PC, "abstract_consumer", "proven"),
                      tg.record(PC, "abstract_consumer", "time_limit", sst="1"),
                      tg.record(PC, "abstract_consumer", "undetermined", raw_reason="overconstrained")):
            self.assertFalse(native.strictly_pending(row(event)))
        self.assertFalse(native.strictly_pending(row(tg.record(PC, "abstract_consumer", "time_limit"), {"t": 1})))
        self.assertFalse(native.strictly_pending(None))


class TestChain(M1Native):
    def test_sst_request_gate_proof_retry_and_connected_replay(self):
        c0 = self.consumer({"rd": "proven", "pc": "time_limit"})
        launches = len(self.runs.launches)
        with self.assertRaisesRegex(ValueError, "not strictly pending"):
            native.helper_sst(self.job, self.root, c0, "rd")
        self.assertEqual(len(self.runs.launches), launches)                    # refused before any call
        sst_dir, record = self.sst(c0)
        self.assertEqual((record["usable"], record["verdict"]), (True, "cti"), record.get("problems"))
        self.assertEqual(self.runs.launches[-1][1:], (150, 2))
        script = (sst_dir / "script.tcl").read_text()
        self.assertTrue(script.startswith("\n".join(native.consumer_context(self.job, D, [])) + "\n"))
        self.assertIn(f"set target {{{PC}}}", script)
        self.assertEqual(script.count("set_prove_time_limit 60s"), 1)
        self.assertEqual(native.revalidate_sst(self.job, self.root, sst_dir)["run_id"], record["run_id"])
        bundle = native.helper_bundle(self.job, self.root, sst_dir)
        self.assertEqual((bundle["scope"], bundle["target"]["choice"]), ("consumer", "pc"))
        self.assertEqual(bundle["bindings"]["consumer_phase"], str(c0.resolve()))

        turn = self.turn(sst_dir)
        gate_dir, grec = self.gate(sst_dir, turn)
        self.assertTrue(grec["usable"], grec["problems"])
        self.assertEqual((grec["eligible"], grec["baseline"]), (["h_a"], "covered"))
        self.assertEqual(grec["candidates"]["h_b"]["feedback"], "not_blocked")
        self.assertEqual((grec["limits"], grec["c_gate_watchdog_seconds"]), (M1_BUDGET, 600))
        self.assertEqual(self.runs.launches[-1][1:], (150, 2))
        load = native.serv_helper.tcl_load(self.job, native.descriptor())
        gate_script = (gate_dir / "script.tcl").read_text()
        self.assertTrue(gate_script.startswith("\n".join(list(load) + cti.override_lines()) + "\n"))
        self.assertIn("civ_cti_init final", gate_script)
        self.assertNotIn("prove -property $original_targets", gate_script)
        self.assertEqual(native.revalidate_helper_gate(self.job, self.root, gate_dir)["eligible"], ["h_a"])

        with self.assertRaisesRegex(ValueError, "not an individually blocked helper"):
            native.local_proof(self.job, self.root, gate_dir, "h_b")
        proof_dir, prec = self.proof(gate_dir)
        self.assertEqual((prec["usable"], prec["verdict"], prec["contracts_used"]), (True, "proved_local", []))
        proof_script = (proof_dir / "script.tcl").read_text().splitlines()
        self.assertEqual([l for l in proof_script if l.startswith("assert ")], [f"assert -name civ_lh_h_a {{{H1}}}"])
        self.assertEqual([l for l in proof_script if l.startswith("civ::prove ")], ["civ::prove civ_lh_h_a local_helper"])
        self.assertFalse(any("prove -property $original_targets" in l or "civ_lh_h_b" in l for l in proof_script))
        self.assertEqual(self.runs.launches[-1][1:], (150, 2))

        retry = self.consumer({"rd": "cex", "pc": "proven"}, [proof_dir], local=["civ_lh_h_a"])
        record = json.loads((retry / "record.json").read_text())
        self.assertEqual([x["assume"] for x in record["local_helpers"]], ["civ_lh_h_a"])
        self.assertEqual(record["local_helpers"][0]["kind"], native.LOCAL_KIND)   # a local record, no certificate
        self.assertNotIn("certificate", json.dumps(record["local_helpers"]))
        retry_script = (retry / "script.tcl").read_text()
        self.assertIn(f"assume -name civ_lh_h_a {{{H1}}}", retry_script)
        evidence = native.revalidate_consumer(self.job, retry, self.root)
        self.assertEqual(evidence["local_assumes"], ["civ_lh_h_a"])
        context = native.consumer_context(self.job, D, [], record["local_helpers"])
        self.assertIn(f"assume -name civ_lh_h_a {{{H1}}}", context)
        # The usual connected replay stays uncut and assumes neither C nor H.
        plan = native.replay_plan(self.job, self.root, retry, "rd")
        replay = native.replay_script(self.job, plan["sequence"]).decode()
        self.assertFalse(any(l.startswith("stopat ") for l in replay.splitlines()))
        self.assertNotIn("civ_lh_", replay)
        self.assertNotIn(H1, replay)
        # One batch only; no H inside a Q=H consumer.
        with self.assertRaisesRegex(ValueError, "One local-helper batch only"):
            native.helper_sst(self.job, self.root, retry, "pc")
        with self.assertRaisesRegex(ValueError, "Q=H consumer"):
            native.consumer(self.job, self.root, [], require_gate=True, goal_binding={"x": "y"},
                            local_proofs=[proof_dir])
        with self.assertRaisesRegex(ValueError, "Q=H consumer"):
            native.consumer_evidence(self.job, retry, self.root, record["call"], [], {"name": "g"},
                                     record["local_helpers"])

    def test_refuted_and_pending_local_helpers_are_dropped_never_a_p_bug(self):
        _, sst_dir, turn, gate_dir, _ = self.chain()
        for status, verdict in (("cex", "local_refuted"), ("time_limit", "local_pending")):
            with self.subTest(status=status):
                proof_dir, prec = self.proof(gate_dir, status=status)
                self.assertEqual(prec["verdict"], verdict)
                self.assertIn("never an original-target bug", prec["meaning"])
                launches = len(self.runs.launches)
                with self.assertRaisesRegex(ValueError, "not a proved local helper"):
                    native.consumer(self.job, self.root, [], require_gate=True, local_proofs=[proof_dir])
                self.assertEqual(len(self.runs.launches), launches)

    def test_no_usable_cti_gives_no_request(self):
        c0 = self.consumer({"rd": "proven", "pc": "time_limit"})
        sst_dir, record = self.sst(c0, trace=False)
        self.assertNotEqual(record["verdict"], "cti")
        with self.assertRaisesRegex(ValueError, "No usable CTI"):
            native.helper_request(self.job, self.root, sst_dir)

    def test_the_declared_provider_turn_and_batch_bound_are_checked_before_the_gate(self):
        c0 = self.consumer({"rd": "proven", "pc": "time_limit"})
        sst_dir, _ = self.sst(c0)
        turn = self.turn(sst_dir)
        launches = len(self.runs.launches)
        for declared in (dict(DECLARED, effort="medium"), dict(DECLARED, session_id="other"),
                         dict(DECLARED, model="claude-sonnet-5-5")):
            with self.subTest(declared=declared), self.assertRaises(ValueError):
                native.helper_gate(self.job, self.root, sst_dir, turn["request"], turn["response"], turn["artifacts"],
                                   declared)
        three = self.turn(sst_dir, (("h_a", H1), ("h_b", H2), ("h_c", f"{INTERNAL} == {INTERNAL}")))
        with self.assertRaisesRegex(ValueError, "At most 2"):
            native.helper_admission(self.job, self.root, dict(three, sst_phase=str(sst_dir)))
        self.assertEqual(len(self.runs.launches), launches)


class TestRetention(M1Native):
    def test_dropped_dependency_refuses(self):
        _, _, _, _, proof_dir = self.chain()
        proof = native.revalidate_local_proof(self.job, self.root, proof_dir)
        used = {"name": "c1", "expression": "e", "shape": None, "provider_run_id": "run-p", "provider_script_sha256": "0"}
        with mock.patch.object(native, "revalidate_local_proof", return_value=dict(proof, contracts_used=[used])):
            with self.assertRaisesRegex(ValueError, "no longer imports identically"):
                native.load_local(self.job, self.root, [proof_dir], [])
            drifted = dict(used, provider_run_id="run-other")
            with self.assertRaisesRegex(ValueError, "no longer imports identically"):
                native.load_local(self.job, self.root, [proof_dir], [drifted])
            self.assertEqual(len(native.load_local(self.job, self.root, [proof_dir], [dict(used, gate_phase="g")])), 1)
        with self.assertRaisesRegex(ValueError, "Duplicate local helper"):
            native.load_local(self.job, self.root, [proof_dir, proof_dir], [])

    def test_drifted_source_record_or_other_job_fails_closed(self):
        _, sst_dir, turn, gate_dir, proof_dir = self.chain()
        retry = self.consumer({"rd": "proven", "pc": "time_limit"}, [proof_dir], local=["civ_lh_h_a"])
        native.revalidate_consumer(self.job, retry, self.root)
        other = sh.Workspace(self.tmp / "other")
        with self.assertRaises((ValueError, KeyError, OSError)):
            native.load_local(other.job, other.workspace, [proof_dir], [])
        sh.edit_json(proof_dir / "record.json", lambda r: r.update(verdict="local_refuted"))
        with self.assertRaisesRegex(ValueError, "record claims differ"):
            native.revalidate_local_proof(self.job, self.root, proof_dir)
        sh.edit_json(proof_dir / "record.json", lambda r: r.update(verdict="proved_local"))
        Path(turn["response"]).write_bytes(Path(turn["response"]).read_bytes() + b" ")
        with self.assertRaises(ValueError):                                     # the provider turn no longer binds
            native.revalidate_consumer(self.job, retry, self.root)
        launches = len(self.runs.launches)
        with self.assertRaises(ValueError):
            native.consumer(self.job, self.root, [], require_gate=True, local_proofs=[proof_dir])
        self.assertEqual(len(self.runs.launches), launches)

    def test_replay_plan_uses_the_validated_local_set(self):
        *_, turn, _, proof_dir = self.chain()
        retry = self.consumer({"rd": "cex", "pc": "proven"}, [proof_dir], local=["civ_lh_h_a"])
        plan = native.replay_plan(self.job, self.root, retry, "rd")
        self.assertNotIn("civ_lh_", native.replay_script(self.job, plan["sequence"]).decode())   # still no H
        Path(turn["response"]).write_bytes(Path(turn["response"]).read_bytes() + b" ")
        with self.assertRaises(ValueError):                                     # drifted H: fail closed
            native.replay_plan(self.job, self.root, retry, "rd")

    def test_loop_adapter_refuses_m1_inside_q_eq_h(self):
        with self.assertRaisesRegex(ValueError, "Q=H consumer"):
            bc.NativeOps(native, object()).consumer(self.job, self.root, [], goal={"g": 1}, local=["P"])


class TestGuard(M1Native):
    def test_a_wrong_guard_refuses_the_sst_before_any_call(self):
        c0 = self.consumer({"rd": "proven", "pc": "time_limit"})
        launches = len(self.runs.launches)
        with mock.patch.object(native.guards, "macro_pin", side_effect=ValueError("test: guard differs")):
            with self.assertRaisesRegex(ValueError, "guard differs"):
                native.helper_sst(self.job, self.root, c0, "pc")
        self.assertEqual(len(self.runs.launches), launches)

    def test_the_guard_is_bound_to_the_sst_and_gate_records_and_rechecked(self):
        _, sst_dir, turn, gate_dir, _ = self.chain()
        for phase in (sst_dir, gate_dir):
            self.assertEqual(json.loads((phase / "record.json").read_text())["guard"], GUARD)
        self.guard = {"guard": "another pin"}                                   # the pinned header changed
        with self.assertRaisesRegex(ValueError, "record claims differ"):
            native.revalidate_sst(self.job, self.root, sst_dir)
        launches = len(self.runs.launches)
        with self.assertRaises(ValueError):
            native.helper_gate(self.job, self.root, sst_dir, turn["request"], turn["response"], turn["artifacts"],
                               turn["declared"])
        with self.assertRaises(ValueError):
            native.local_proof(self.job, self.root, gate_dir, "h_a")
        self.assertEqual(len(self.runs.launches), launches)
        with mock.patch.object(native.guards, "macro_pin", side_effect=ValueError("test: guard differs")):
            with self.assertRaisesRegex(ValueError, "guard differs"):
                native.revalidate_helper_gate(self.job, self.root, gate_dir)


class TestCGateUnderLocalHelpers(M1Native):
    """The C gate driven by a consumer with local H, its provider, and the retry's progress claim."""

    def test_progress_needs_the_exact_local_helpers_the_gate_assumed(self):
        *_, turn, h_gate, proof = self.chain()
        gate_dir, record, provider = self.c_round([proof], ["civ_lh_h_a"])
        self.assertEqual([x["assume"] for x in record["prior_local"]], ["civ_lh_h_a"])
        self.assertEqual(record["prior_local"][0]["proof_run_id"],
                         native.revalidate_local_proof(self.job, self.root, proof)["run_id"])
        kept = self.consumer({"rd": "cex", "pc": "time_limit"}, [proof], ["civ_lh_h_a"], certified=[provider])
        progress = native.revalidate_progress(self.job, gate_dir, kept, self.root)
        self.assertEqual((progress["old_witness_excluded"], progress["by"]), (True, [sh.NAMES["true"]]))
        self.assertEqual(progress["dropped_prior_local"], [])
        dropped = self.consumer({"rd": "cex", "pc": "time_limit"}, certified=[provider])
        progress = native.revalidate_progress(self.job, gate_dir, dropped, self.root)
        self.assertEqual((progress["old_witness_excluded"], progress["dropped_prior_local"]), (False, ["civ_lh_h_a"]))
        self.assertIn("local helpers", progress["reason"])
        other, _ = self.proof(h_gate)                                             # same H text, another proof
        changed = self.consumer({"rd": "cex", "pc": "time_limit"}, [other], ["civ_lh_h_a"], certified=[provider])
        progress = native.revalidate_progress(self.job, gate_dir, changed, self.root)
        self.assertEqual((progress["old_witness_excluded"], progress["dropped_prior_local"]), (False, ["civ_lh_h_a"]))
        Path(turn["response"]).write_bytes(Path(turn["response"]).read_bytes() + b" ")
        with self.assertRaises(ValueError):                                     # drifted H support: fail closed
            native.revalidate_progress(self.job, gate_dir, kept, self.root)

    def test_without_local_helpers_the_gate_and_progress_records_are_unchanged(self):
        gate_dir, record, provider = self.c_round()
        self.assertNotIn("prior_local", record)
        retry = self.consumer({"rd": "cex", "pc": "time_limit"}, certified=[provider])
        progress = native.revalidate_progress(self.job, gate_dir, retry, self.root)
        self.assertTrue(progress["old_witness_excluded"])
        self.assertNotIn("dropped_prior_local", progress)


class RealRequestLayer(M1Native):
    """The native consumer bundle, export and helper references against the real request layer."""

    def test_the_real_request_layer_accepts_the_native_consumer_bundle(self):
        c0 = self.consumer({"rd": "proven", "pc": "time_limit"})
        sst_dir, _ = self.sst(c0)
        bundle = json.loads(json.dumps(native.helper_bundle(self.job, self.root, sst_dir)))
        job = {"dir": self.job, "record": native.job_record(self.job)}
        self.assertEqual(real_request.check_bundle(bundle, job), ("consumer", [], []))
        text = real_request.read_export(bundle["cti"])
        vocab = real_request.vocabulary(text, D, "consumer")
        allowed = {row["path"]: row for row in vocab["allowed"]}
        excluded = {row["path"]: row["reason"] for row in vocab["excluded"]}
        self.assertEqual((allowed[INTERNAL]["width"], allowed[INTERNAL]["role"]), (VOCAB[0]["width"], "retained"))
        self.assertEqual(excluded[f"{D.instance}.opcode"], "private_cut_body")    # cut body is not vocabulary
        ports = {f"{D.instance}.{p.name}" for p in D.ports if p.name != D.clock}
        self.assertTrue(ports <= set(allowed))                                   # broader port context offered
        self.assertEqual(real_request.referenced_bases(H1), [INTERNAL])
        admission = {"candidates": [{"id": "h_a", "expression": H1, "signals": [INTERNAL],
                                     "verdict": "admitted_for_gate", "referenced": [INTERNAL]}]}
        self.assertEqual(real_request.candidate(admission, "h_a"), self.api.candidate(admission, "h_a"))


if __name__ == "__main__":
    unittest.main()
