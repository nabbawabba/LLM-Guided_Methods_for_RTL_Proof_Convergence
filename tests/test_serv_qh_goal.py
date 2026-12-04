"""Offline tests for the Q=H goal seam (serv_hierarchy, _native, _request, serv_bc_loop).

No Jasper, no model. Native events and run directories are hand-written fixtures in runner
shape (test_serv_hierarchy). The runtime revalidator `serv_global.revalidate_helper` is replaced
by a TEST-ONLY double through a scoped patch of `native._runtime` (the lookup production uses),
so INTEGRATION WITH THE REAL RUNTIME IS NOT VALIDATED HERE; the combined-tree test with
the real serv_global covers that. The helper expressions below are mechanism fixtures, not
candidates. `QChain` runs one realistic Q=H contract chain through the production functions;
it needs the local same-case prepared RTL (CIV_FLOW_EVIDENCE) and is skipped, with the reason
printed, where that copy is absent.

Default byte identity is checked against the frozen e9 source (CIV_REFERENCE_SRC, default the
a sibling reference tree) loaded as a separate package `civ_ref`; that class is
skipped, with the reason printed, if the reference tree is absent.
"""

from contextlib import contextmanager
import importlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch

from civ import blocking as blk
from civ import serv_bc_loop as bc
from civ import serv_helper_request as req
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
from civ import serv_hierarchy_request as bridge
from civ.generation import digest, json_bytes
from optional_paths import beside
import test_serv_bc_loop as tl
import test_serv_hierarchy as sh

D = h.DECODE
REPO = Path(__file__).resolve().parents[1]
REFERENCE = Path(os.environ.get("CIV_REFERENCE_SRC", REPO.parent / "replay-flow" / "src"))
EXPRESSION = f"{D.instance}.o_rd_op == 1'b0"          # mechanism fixture only
PRIVATE = f"{D.instance}.opcode == 5'h0"              # a cut-private name, mechanism fixture only
FLOW = Path(os.environ.get("CIV_FLOW_EVIDENCE") or beside(REPO, 3, "flow-blocking-2026-11-23"))
PREPARED_RTL = (FLOW / "evidence" / "serv-final-analysis" / "artifacts" / "flow-blocking" / "native-02"
                / "serv-add" / "prepared")
CHAIN_FILES = ("serv_decode.v", "serv_top.v", "serv.init", "rvfi_insn_check.sv", "insn_add.v")


def reference():
    """The frozen e9 modules as package `civ_ref`, or None."""
    init = REFERENCE / "civ" / "__init__.py"
    if not init.is_file():
        return None
    if "civ_ref" not in sys.modules:
        spec = importlib.util.spec_from_file_location("civ_ref", init,
                                                      submodule_search_locations=[str(REFERENCE / "civ")])
        module = importlib.util.module_from_spec(spec)
        sys.modules["civ_ref"] = module
        spec.loader.exec_module(module)
    return {name: importlib.import_module(f"civ_ref.{name}")
            for name in ("serv_hierarchy", "serv_hierarchy_native", "serv_hierarchy_request", "serv_bc_loop")}


def interface_removed(script):
    """The consumer script without exactly the interface-export94 lines (each must occur once)."""
    text = script.decode()
    for old, new in (("            foreach civ_s $civ_interface { visualize -add_sig $civ_s }\n", ""),
                     (" interface $civ_interface]", "]")):
        if text.count(old) != 1:
            raise AssertionError(f"interface export line not found exactly once: {old!r}")
        text = text.replace(old, new)
    lines = text.split("\n")
    lines = [line for line in lines if not line.startswith("set civ_interface {")]
    if len(lines) != len(text.split("\n")) - 1:
        raise AssertionError("set civ_interface not found exactly once")
    return "\n".join(lines).encode()


@contextmanager
def runtime(revalidate):
    """TEST-ONLY stand-in for the runtime-owned civ.serv_global (integration not validated).

    It patches the one lookup production uses, `native._runtime`, for the duration of the block
    and restores it afterwards. A real civ.serv_global already imported (and cached as a package
    attribute) by another test module therefore cannot win, whatever the test order.
    """
    module = ModuleType("serv_global_test_double")
    module.revalidate_helper = revalidate
    with patch.object(native, "_runtime", return_value=module):
        yield module


class GoalWorkspace(sh.Workspace):
    """The test_serv_hierarchy workspace plus a prepared.json pin table with source files."""

    def __init__(self, root):
        super().__init__(root)
        prepared = self.job / "prepared"
        for name, data in (("serv_decode.v", b"// TEST-ONLY placeholder\n"),
                           ("rvfi_macros.vh", b"// TEST-ONLY placeholder header\n")):
            (prepared / name).write_bytes(data)
        pins = {p.name: digest(p.read_bytes()) for p in sorted(prepared.iterdir()) if p.name != "case.json"}
        (prepared / "prepared.json").write_text(json.dumps({"case_id": "serv_insn_add", "sha256": pins}))


def identity(ws, expression=EXPRESSION, **changes):
    record = {"scope": "global", "candidate_id": "h_a", "expression": expression,
              "expression_sha256": digest(expression.encode()),
              "referenced": changes.get("referenced") or req.referenced_bases(expression),
              "context": {"job": str(ws.job.resolve()),
                          "prepared_case_sha256": native.job_record(ws.job)["prepared_case_sha256"]},
              "source_sha256": native.prepared_source_pins(ws.job),
              "gate": {"run_id": "test-gate-run", "verdict": "blocked", "baseline": "covered"}}
    record.update(changes)
    return record


def revalidator(ident, direct=None, key=None, calls=None):
    key = key or digest(json_bytes(ident))
    direct = dict({"helper_key": key, "verdict": "pending_global", "policy": dict(native.DIRECT_POLICY)},
                  **(direct or {}))

    def revalidate_helper(job, workspace, global_run_dir, candidate_id):
        if calls is not None:
            calls.append((str(job), str(workspace), global_run_dir, candidate_id))
        return {"identity": ident, "helper_key": key, "direct": direct}
    return revalidate_helper


def binding(ident, **changes):
    return dict({"global_run_dir": "/abs/global-run", "candidate_id": "h_a",
                 "helper_key": digest(json_bytes(ident))}, **changes)


def goal_events(goal, status="proven", rendered="native"):
    events = [sh.SERV_CONTEXT, *sh.cut_events(),
              {"event": "h_query", "id": "module", "status": "ok", "raw": "serv_decode"},
              {"event": "h_query", "id": "clk_equiv", "status": "ok", "raw": "clock wrapper.clock"},
              {"event": "h_connected_parameter", "name": "MDU", "value": "1'b0"},
              {"event": "h_connected_parameter", "name": "PRE_REGISTER", "value": "1'b1"},
              *sh.init_events(D.instance + "."), {"event": "h_assumes", "assumes": " ".join(h.ASSUMPTIONS)},
              sh.policy("consumer", 60)]
    name = h.goal_property(goal)
    if rendered == "native":
        events.append({"event": "h_goal", "properties": name})
    elif rendered is not None:
        events.append({"event": "h_goal", "properties": rendered})
    extra = {"trace_length": "2", "trace_id": "1"} if status == "cex" else {}
    events.append(sh.result_event(name, "abstract_consumer", status, **extra))
    if status == "cex":
        events.append({"event": "h_trace", "property": name, "trace_id": "1", "waveform": "civ-trace-0.vcd"})
    return events


class GoalCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = GoalWorkspace(self.tmp.name)
        self.ident = identity(self.ws)

    def goal(self, ident=None, **direct):
        ident = ident or self.ident
        with runtime(revalidator(ident, direct)):
            return native.helper_goal(self.ws.job, self.ws.workspace, binding(ident))

    def q_consumer(self, goal, status="proven", rendered="native", record_goal=None):
        script = native.consumer_script(self.ws.job, D, [], goal)
        phase_dir, call = self.ws.run("consumer", script, goal_events(goal, status, rendered))
        record = {"phase": "consumer", "call": call, "boundary": "decode", "case_id": "serv_insn_add",
                  "contracts": [], "gate_required": True, "goal": record_goal or goal}
        (phase_dir / "record.json").write_text(json.dumps(record))
        return phase_dir, call


@unittest.skipUnless(reference(), f"frozen e9 reference source absent under {REFERENCE}")
class DefaultByteIdentity(unittest.TestCase):
    """goal=None: scripts, records and loop state equal the frozen e9 code."""

    def setUp(self):
        self.ref = reference()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_scripts_and_sequences(self):
        r = self.ref["serv_hierarchy_native"]
        job = Path("/nonexistent/job")
        contract = {"assume": "civ_hc_a", "consumer_expression": h.bind("!o_mdu_op", D, "consumer")}
        for contracts in ([], [contract]):
            # interface-export94: the consumer differs from e9 only by its interface export lines.
            self.assertEqual(interface_removed(native.consumer_script(job, D, contracts)),
                             r.consumer_script(job, self.ref["serv_hierarchy"].DECODE, contracts))
        self.assertEqual(native.replay_script(job, "(reset)"), r.replay_script(job, "(reset)"))
        wanted = {p for paths in h.replay_paths(D).values() for p in paths}
        samples = h.vcd_samples(sh.Replay.VCD, wanted, 2)
        for target in ("rd", "pc"):
            self.assertEqual(h.replay_cover(samples, D, target),
                             self.ref["serv_hierarchy"].replay_cover(samples, self.ref["serv_hierarchy"].DECODE, target))
        rb = self.ref["serv_hierarchy_request"]
        for hold, capture in ((False, False), (True, False), (True, True)):
            self.assertEqual(bridge.instructions(D, "rd", 3, hold, capture),
                             rb.instructions(self.ref["serv_hierarchy"].DECODE, "rd", 3, hold, capture))

    def test_consumer_and_replay_records(self):
        ws = sh.Workspace(self.tmp.name)
        events = [sh.SERV_CONTEXT, *sh.cut_events(),
                  {"event": "h_query", "id": "module", "status": "ok", "raw": "serv_decode"},
                  {"event": "h_query", "id": "clk_equiv", "status": "ok", "raw": "clock wrapper.clock"},
                  {"event": "h_connected_parameter", "name": "MDU", "value": "1'b0"},
                  {"event": "h_connected_parameter", "name": "PRE_REGISTER", "value": "1'b1"},
                  *sh.init_events(D.instance + "."), {"event": "h_assumes", "assumes": " ".join(h.ASSUMPTIONS)},
                  sh.policy("consumer", 60)]
        events += [sh.result_event(t, "abstract_consumer", "cex", trace_length="2", trace_id="1")
                   for t in h.TARGETS.values()]
        phase_dir, call = ws.run("consumer", native.consumer_script(ws.job, D, []), events)
        r = self.ref["serv_hierarchy_native"]
        with patch.object(r, "consumer_script", native.consumer_script):   # the export delta is checked above
            self.assertEqual(native.consumer_evidence(ws.job, phase_dir, ws.workspace, call, []),
                             r.consumer_evidence(ws.job, phase_dir, ws.workspace, call, []))
        plan = {"sequence": sh.ReplayClassification.PLAN["sequence"]}
        replay_events = [sh.SERV_CONTEXT, sh.roster("replay"),
                         {"event": "h_replay_cover", "property": sh.ReplayClassification.COVER},
                         sh.policy("replay", 60), sh.result_event(sh.ReplayClassification.COVER, "replay", "covered")]
        replay_dir, replay_call = ws.run("replay", native.replay_script(ws.job, plan["sequence"]), replay_events)
        new = native.replay_evidence(ws.job, replay_dir, ws.workspace, replay_call, plan)
        self.assertEqual(new, r.replay_evidence(ws.job, replay_dir, ws.workspace, replay_call, plan))
        self.assertEqual(new["verdict"], "original_violation_witness")

    def test_gate_script(self):
        r = self.ref["serv_hierarchy_native"]
        case = sh.BlockingGate("test_gate_runs_in_the_consumer_context_with_in_window_candidates")
        case.setUp()
        try:
            with patch.object(r.guards, "macro_pin", return_value={"guard": "test pin"}), \
                    patch.object(r, "consumer_script", native.consumer_script):   # export delta checked above
                new = native.gate_inputs(case.ws.job, case.ws.workspace, case.consumer_dir, case.replay_dir, case.data)
                old = r.gate_inputs(case.ws.job, case.ws.workspace, case.consumer_dir, case.replay_dir, case.data)
            self.assertEqual(new["script"], old["script"])
            self.assertEqual((new["choice"], new["pins"], new["context_sha256"]),
                             (old["choice"], old["pins"], old["context_sha256"]))
        finally:
            case.doCleanups()

    def test_loop_state(self):
        rbc = self.ref["serv_bc_loop"]
        reports = []
        for module, name in ((bc, "new"), (rbc, "ref")):
            root = Path(self.tmp.name) / name
            ops = tl.FakeOps(root, [tl.both(tl.CEX)], ["original_violation_witness"])
            loop = module.Loop(root / "loop", ops)
            data = loop.init(ops.job)
            reports.append((sorted(data), loop.step()))
        (new_keys, new), (old_keys, old) = reports
        self.assertEqual(new_keys, old_keys)
        self.assertNotIn("goal_binding", new_keys)
        self.assertEqual(sorted(new), sorted(old))
        for key in ("status", "outcome", "target", "targets", "note", "policy"):
            self.assertEqual(new[key], old[key])


class Scope(unittest.TestCase):
    def test_private_cut_body_refused(self):
        ports = [f"{D.instance}.{p.name}" for p in D.ports if p.name != D.clock]
        self.assertEqual(h.goal_scope(ports + ["wrapper.uut.cpu.state.o_cnt_en"], D),
                         sorted(ports + ["wrapper.uut.cpu.state.o_cnt_en"]))
        for name in (f"{D.instance}.opcode", f"{D.instance}.clk", D.instance):
            with self.assertRaisesRegex(h.Refused, "unresolved_h_scope"):
                h.goal_scope([name], D)


class GoalBinding(GoalCase):
    def test_valid_goal_keeps_exact_expression_bytes(self):
        calls = []
        with runtime(revalidator(self.ident, calls=calls)):
            goal, ident = native.helper_goal(self.ws.job, self.ws.workspace, binding(self.ident))
        self.assertEqual(ident, self.ident)
        self.assertEqual(goal, {"kind": "helper", "name": "q_h_a", "property": "civ_q_h_a",
                                "expression": EXPRESSION, "violation": f"!({EXPRESSION})",
                                "helper_key": digest(json_bytes(self.ident)), "binding": binding(self.ident)})
        self.assertEqual(calls, [(str(self.ws.job), str(self.ws.workspace), "/abs/global-run", "h_a")])

    def test_missing_or_mismatched_binding_refused(self):
        with runtime(revalidator(self.ident)):
            for bad in ({}, {"candidate_id": "h_a", "helper_key": "k"},
                        dict(binding(self.ident), extra="x"), binding(self.ident, helper_key="0" * 64),
                        binding(self.ident, candidate_id="c_a"), "not a dict"):
                with self.subTest(bad=bad):
                    with self.assertRaises(native.Refused):
                        native.helper_goal(self.ws.job, self.ws.workspace, bad)

    def test_runtime_absent_refuses_before_any_call(self):
        with patch.object(native, "run_phase", side_effect=AssertionError("no native call may start")):
            with patch.object(native, "_runtime", side_effect=ImportError("runtime absent in this test")):
                with self.assertRaisesRegex(native.Refused, "not integrated"):
                    native.consumer(self.ws.job, self.ws.workspace, (), True, binding(self.ident))
            with self.assertRaisesRegex(native.Refused, "require_gate"):
                native.consumer(self.ws.job, self.ws.workspace, (), False, binding(self.ident))

    def assertIneligible(self, outcome, call):
        with self.assertRaises(native.GoalIneligible) as caught:
            call()
        self.assertEqual(caught.exception.outcome, outcome)
        self.assertTrue(str(caught.exception).startswith(outcome))

    def assertInconsistent(self, call, pattern):
        with self.assertRaisesRegex(native.Refused, pattern) as caught:
            call()
        self.assertNotIsInstance(caught.exception, native.GoalIneligible)

    def test_identity_mismatches_refused(self):
        other_pins = dict(self.ident["source_sha256"], **{"serv_decode.v": "0" * 64})
        inconsistent = {
            "scope": {"scope": "consumer"},
            "candidate": {"candidate_id": "h_b"},
            "expression digest": {"expression_sha256": "0" * 64},
            "job": {"context": dict(self.ident["context"], job="/elsewhere")},
            "prepared case": {"context": dict(self.ident["context"], prepared_case_sha256="0" * 64)},
            "source pins": {"source_sha256": other_pins},
            "references": {"referenced": [f"{D.instance}.o_rd_op", "wrapper.uut.cpu.extra"]},
        }
        for name, change in inconsistent.items():
            with self.subTest(name=name):           # bad metadata, source or context: a refusal, not an outcome
                self.assertInconsistent(lambda: self.goal(identity(self.ws, **change)), "re-derive")
        for name, change in {"gate not blocked": {"gate": dict(self.ident["gate"], verdict="not_blocked")},
                             "baseline": {"gate": dict(self.ident["gate"], baseline="inconclusive")}}.items():
            with self.subTest(name=name):           # consistent but not eligible: an outcome
                self.assertIneligible("unresolved_q_eq_h_ineligible", lambda: self.goal(identity(self.ws, **change)))

    def test_native_pending_guard(self):
        for direct in ({"verdict": "proved_global"}, {"verdict": "refuted_global"}, {"verdict": "error"},
                       {"verdict": "pending"}, {"policy": dict(native.DIRECT_POLICY, prove_seconds=5)},
                       {"policy": dict(native.DIRECT_POLICY, engine_jobs=1)}):
            with self.subTest(direct=direct):
                self.assertIneligible("unresolved_q_eq_h_ineligible", lambda: self.goal(**direct))
                with self.assertRaisesRegex(native.Refused, "natively pending"):
                    self.goal(**direct)
        with runtime(lambda *args: {"identity": self.ident, "helper_key": digest(json_bytes(self.ident)),
                                    "direct": None}):        # no direct proof yet: not eligible, nothing launched
            self.assertIneligible("unresolved_q_eq_h_ineligible",
                                  lambda: native.helper_goal(self.ws.job, self.ws.workspace, binding(self.ident)))
        self.assertInconsistent(lambda: self.goal(helper_key="0" * 64), "direct record of this helper key")

    def test_grammar_and_private_scope_refused(self):
        self.assertIneligible("unresolved_h_scope", lambda: self.goal(identity(self.ws, expression=PRIVATE)))
        for bad in (f"$past({D.instance}.o_rd_op)", f"{D.instance}.o_rd_op = 1'b0"):
            with self.subTest(bad=bad):
                self.assertInconsistent(
                    lambda: self.goal(identity(self.ws, expression=bad, referenced=[f"{D.instance}.o_rd_op"])),
                    "outside the helper grammar")

    def test_native_ops_classifies_read_only_and_consumer_never_launches(self):
        ops = bc.NativeOps(native, bridge)
        private = identity(self.ws, expression=PRIVATE)
        with patch.object(native, "run_phase", side_effect=AssertionError("no native call may start")):
            with runtime(revalidator(self.ident)):
                self.assertIsNone(ops.goal_eligibility(self.ws.job, self.ws.workspace, binding(self.ident)))
                with self.assertRaises(native.Refused):        # bad metadata stays a refusal with its reason
                    ops.goal_eligibility(self.ws.job, self.ws.workspace, binding(self.ident, helper_key="0" * 64))
            with runtime(revalidator(self.ident, {"verdict": "proved_global"})):
                found = ops.goal_eligibility(self.ws.job, self.ws.workspace, binding(self.ident))
                self.assertEqual(found["outcome"], "unresolved_q_eq_h_ineligible")
                with self.assertRaises(native.GoalIneligible):
                    native.consumer(self.ws.job, self.ws.workspace, (), True, binding(self.ident))
            with runtime(revalidator(private)):
                found = ops.goal_eligibility(self.ws.job, self.ws.workspace, binding(private))
                self.assertEqual(found["outcome"], "unresolved_h_scope")
                with self.assertRaises(native.GoalIneligible):
                    native.consumer(self.ws.job, self.ws.workspace, (), True, binding(private))

    def test_stub_wins_over_a_cached_runtime_module(self):
        """The combined-tree order bug: a real civ.serv_global cached as a package attribute."""
        import civ

        def decoy(*args):
            raise AssertionError("the cached module was used instead of the scoped test double")
        cached = ModuleType("civ.serv_global")
        cached.revalidate_helper = decoy
        with patch.dict(sys.modules, {"civ.serv_global": cached}), \
                patch.object(civ, "serv_global", cached, create=True):
            goal, _ = self.goal()
            self.assertEqual(goal["name"], "q_h_a")
            self.assertIs(native._runtime(), cached)     # outside the double, production finds the cached module


class QConsumer(GoalCase):
    def test_script_proves_only_the_goal_after_every_assume(self):
        goal, _ = self.goal()
        text = native.consumer_script(self.ws.job, D, [], goal).decode()
        default = native.consumer_script(self.ws.job, D, []).decode()
        assert_line = f"set civ_goal_targets [list [assert -name civ_q_h_a {{{EXPRESSION}}}]]"
        self.assertIn(assert_line, text)
        self.assertLess(text.index("h_assumes"), text.index(assert_line))
        self.assertIn("set civ_reason [prove -property $civ_goal_targets]", text)
        self.assertNotIn("prove -property $original_targets", text)
        self.assertTrue(text.startswith("\n".join(native.consumer_context(self.ws.job, D, [])) + "\n"))
        self.assertEqual(text.replace("\n".join(native.goal_lines(goal)) + "\n", "")
                         .replace("$civ_goal_targets", "$original_targets"), default)

    def test_evidence_is_goal_only_and_never_whole_case(self):
        goal, _ = self.goal()
        phase_dir, call = self.q_consumer(goal)
        evidence = native.consumer_evidence(self.ws.job, phase_dir, self.ws.workspace, call, [], goal)
        self.assertEqual(set(evidence["targets"]), {"q_h_a"})
        self.assertEqual(evidence["targets"]["q_h_a"]["verdict"], "proved")
        self.assertFalse(evidence["whole_case_proved"])
        self.assertEqual(evidence["goal"], goal)
        for rendered in (None, "<embedded>::other"):
            with self.subTest(rendered=rendered):
                phase_dir, call = self.q_consumer(goal, rendered=rendered)
                bad = native.consumer_evidence(self.ws.job, phase_dir, self.ws.workspace, call, [], goal)
                self.assertFalse(bad["cut_valid"])
                self.assertNotEqual(bad["targets"]["q_h_a"]["verdict"], "proved")
        phase_dir, call = self.q_consumer(goal, rendered="civ_q_h_a")     # bare readback form
        self.assertEqual(native.consumer_evidence(self.ws.job, phase_dir, self.ws.workspace, call, [], goal)
                         ["cut_valid"], True)

    def test_replay_of_q_cex_refutes_h_not_p(self):
        wanted = {p for paths in h.replay_paths(D).values() for p in paths}
        samples = h.vcd_samples(sh.Replay.VCD, wanted, 2)
        sequence, _, _ = h.replay_cover(samples, D, "q_h_a", violation=f"!({EXPRESSION})")
        self.assertTrue(sequence.endswith(f"(!({EXPRESSION})))"))
        self.assertNotIn(h.VIOLATIONS["rd"], sequence)
        with self.assertRaises(h.Refused):
            h.replay_cover(samples, D, "q_h_a")
        plan = {"sequence": sequence, "goal": {"name": "q_h_a", "helper_key": "k"}}
        verdicts = {}
        for status in ("covered", "unreachable"):
            events = [sh.SERV_CONTEXT, sh.roster("replay"),
                      {"event": "h_replay_cover", "property": sh.ReplayClassification.COVER},
                      sh.policy("replay", 60), sh.result_event(sh.ReplayClassification.COVER, "replay", status)]
            phase_dir, call = self.ws.run("replay", native.replay_script(self.ws.job, sequence), events)
            verdicts[status] = native.replay_evidence(self.ws.job, phase_dir, self.ws.workspace, call, plan)["verdict"]
        self.assertEqual(verdicts, {"covered": "h_violated_in_original", "unreachable": "spurious_for_this_projection"})

    def test_driving_target_is_the_goal(self):
        evidence = {"goal": {"name": "q_h_a"}, "targets": {"q_h_a": {"verdict": "abstract_cex_unresolved",
                                                                     "trace": {"waveform": "civ-trace-0.vcd"}}}}
        self.assertEqual(native.driving_target(evidence), "q_h_a")


class ModularCertificate(GoalCase):
    def cert(self, phase_dir, **changes):
        return dict({"kind": native.MODULAR_KIND, "helper_key": digest(json_bytes(self.ident)),
                     "binding": binding(self.ident), "consumer_phase": str(phase_dir)}, **changes)

    def test_attributable_q_proof_certifies_the_identity(self):
        goal, _ = self.goal()
        phase_dir, _ = self.q_consumer(goal)
        with runtime(revalidator(self.ident)):
            self.assertEqual(native.verify_modular(self.ws.job, self.ws.workspace, self.cert(phase_dir)), self.ident)

    def test_unproved_or_unbound_certificates_refused(self):
        goal, _ = self.goal()
        cex_dir, _ = self.q_consumer(goal, status="cex")
        pending_dir, _ = self.q_consumer(goal, status="undetermined")
        proved_dir, _ = self.q_consumer(goal)
        other = dict(goal, expression=f"{D.instance}.o_rd_op == 1'b1")
        other_dir, _ = self.q_consumer(goal, record_goal=other)
        with runtime(revalidator(self.ident)):
            for cert in (self.cert(cex_dir), self.cert(pending_dir), self.cert(other_dir),
                         self.cert(proved_dir, kind="direct_global"), self.cert(proved_dir, helper_key="0" * 64),
                         self.cert(proved_dir, consumer_phase=str(self.ws.workspace)),
                         dict(self.cert(proved_dir), extra=1)):
                with self.subTest(cert=cert):
                    with self.assertRaises(native.Refused):
                        native.verify_modular(self.ws.job, self.ws.workspace, cert)
        with runtime(revalidator(self.ident, {"verdict": "proved_global"})):
            with self.assertRaises(native.Refused):                    # a direct certificate is not modular
                native.verify_modular(self.ws.job, self.ws.workspace, self.cert(proved_dir))


class ProgressGoal(GoalCase):
    def test_retry_for_another_goal_refused(self):
        goal, _ = self.goal()
        driving, _ = self.q_consumer(goal, status="cex")
        retry, _ = self.q_consumer(goal, record_goal=dict(goal, name="q_h_b"))
        gate_dir = self.ws.job / "phases" / "blocking-00000000aaaa"
        gate_dir.mkdir()
        (gate_dir / "record.json").write_text(json.dumps({"consumer_phase": str(driving)}))
        with patch.object(native, "revalidate_blocking", return_value={"prior_certified": []}):
            with self.assertRaisesRegex(native.Refused, "another goal"):
                native.revalidate_progress(self.ws.job, gate_dir, retry, self.ws.workspace)


class ChainWorkspace(sh.Workspace):
    """A workspace job that `serv_hierarchy_request.load_job` accepts.

    The five files load_job needs are copied byte for byte from the local same-case prepared
    copy; the job record gains the boundary identity and the source check computed from them.
    """

    def __init__(self, root):
        super().__init__(root)
        prepared = self.job / "prepared"
        for name in CHAIN_FILES:
            (prepared / name).write_bytes((PREPARED_RTL / name).read_bytes())
        (prepared / "hierarchy-case.json").write_text(json.dumps({"case": {"case_id": "serv_insn_add",
                                                                           "insn": "add"}}))
        pins = {p.name: digest(p.read_bytes()) for p in sorted(prepared.iterdir())
                if p.name not in ("case.json", "hierarchy-case.json")}
        (prepared / "prepared.json").write_text(json.dumps({"case_id": "serv_insn_add", "sha256": pins}))
        record = native.job_record(self.job)
        record.update(instance=D.instance, module=D.module, source_check=native.source_check(self.job, D))
        (self.job / "job.json").write_text(json.dumps(record))


@unittest.skipUnless(all((PREPARED_RTL / n).is_file() for n in CHAIN_FILES),
                     f"same-case prepared RTL absent under {PREPARED_RTL}")
class QChain(unittest.TestCase):
    """One Q=H contract chain through the production functions, C included.

    Q CEX -> connected replay (replay_plan via record_goal) -> build_request(gate=True) on the
    goal consumer -> bridge.convert -> gate_inputs/blocking_record -> gate-bound provider ->
    load_certified(require_gate) -> Q retry importing that C -> verify_modular / progress.
    Only native runner output is hand-written (runner-shaped, as in test_serv_hierarchy), the
    runtime revalidator is the scoped test double, and `macro_pin` carries the same test pin as
    test_serv_hierarchy.BlockingGate. No verification result is patched.
    """

    CANDIDATE = {"id": "c_true", "expression": "o_rd_op == 1'b0", "rationale": "test string",
                 "signals": ["o_rd_op"]}                    # a test string, not a proposed contract

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = ChainWorkspace(self.tmp.name)
        pin = patch.object(native.guards, "macro_pin", return_value={"guard": "test pin"})
        pin.start()
        self.addCleanup(pin.stop)
        self.files = Path(self.tmp.name) / "admission"
        self.files.mkdir()
        self.ident = identity(self.ws)
        double = runtime(revalidator(self.ident))
        double.__enter__()
        self.addCleanup(double.__exit__, None, None, None)
        self.goal, _ = native.helper_goal(self.ws.job, self.ws.workspace, binding(self.ident))
        self.name = sh.NAMES["true"]

    def q_consumer(self, contracts, status, mdu="1'b0"):
        prop = h.goal_property(self.goal)
        assumes = list(h.ASSUMPTIONS) + [f"<embedded>::{c['assume']}" for c in contracts]
        events = [sh.SERV_CONTEXT, *sh.cut_events(),
                  {"event": "h_query", "id": "module", "status": "ok", "raw": "serv_decode"},
                  {"event": "h_query", "id": "clk_equiv", "status": "ok", "raw": "clock wrapper.clock"},
                  {"event": "h_connected_parameter", "name": "MDU", "value": mdu},
                  {"event": "h_connected_parameter", "name": "PRE_REGISTER", "value": "1'b1"},
                  *sh.init_events(D.instance + "."), {"event": "h_assumes", "assumes": " ".join(assumes)},
                  sh.policy("consumer", 60), {"event": "h_goal", "properties": prop}]
        extra = {"trace_length": "2", "trace_id": "1"} if status == "cex" else {}
        events.append(sh.result_event(prop, "abstract_consumer", status, **extra))
        if status == "cex":
            events.append({"event": "h_trace", "property": prop, "trace_id": "1", "waveform": "civ-trace-0.vcd"})
        script = native.consumer_script(self.ws.job, D, contracts, self.goal)
        phase_dir, call = self.ws.run("consumer", script, events)
        if status == "cex":
            (Path(call["run_dir"]) / "civ-trace-0.vcd").write_text(sh.GATE_VCD)
        record = {"phase": "consumer", "call": call, "boundary": "decode", "case_id": "serv_insn_add",
                  "contracts": contracts, "gate_required": True, "goal": self.goal}
        record.update(native.consumer_evidence(self.ws.job, phase_dir, self.ws.workspace, call, contracts, self.goal))
        (phase_dir / "record.json").write_bytes(json_bytes(record))
        return phase_dir

    def replay(self, consumer_dir):
        plan = native.replay_plan(self.ws.job, self.ws.workspace, consumer_dir, self.goal["name"])
        cover = sh.ReplayClassification.COVER
        events = [sh.SERV_CONTEXT, sh.roster("replay"), {"event": "h_replay_cover", "property": cover},
                  sh.policy("replay", 60), sh.result_event(cover, "replay", "unreachable")]
        phase_dir, call = self.ws.run("replay", native.replay_script(self.ws.job, plan["sequence"]), events)
        record = {"phase": "replay", "call": call, **{k: v for k, v in plan.items() if k != "sequence"},
                  "sequence_sha256": digest(plan["sequence"].encode())}
        record.update(native.replay_evidence(self.ws.job, phase_dir, self.ws.workspace, call, plan))
        (phase_dir / "record.json").write_bytes(json_bytes(record))
        return phase_dir, plan, record

    def admit(self, consumer_dir, replay_dir):
        request = bridge.build_request(self.ws.job, consumer_dir, replay_dir, (), (), 3, (), gate=True)
        request_path, response_path = self.files / "request.json", self.files / "response.json"
        request_path.write_bytes(request.payload)
        response_path.write_bytes(json_bytes({"candidates": [self.CANDIDATE]}))
        status, out = bridge.convert(request_path, response_path, "test-origin", digest(request.payload))
        self.assertEqual(status, "contracts", out.get("not_imported"))
        return json.loads(request.payload), json_bytes(out)

    def gate(self, consumer_dir, replay_dir, data):
        bundle = native.gate_inputs(self.ws.job, self.ws.workspace, consumer_dir, replay_dir, data)
        base = blk.baseline_of(bundle["queries"])
        assumes = list(h.ASSUMPTIONS) + [f"<embedded>::{c['assume']}" for c in bundle["certified"]]
        events = [sh.SERV_CONTEXT, *sh.cut_events(), {"event": "h_assumes", "assumes": " ".join(assumes)},
                  sh.policy("blocking", 60)]
        events += [sh.result_event(f"<embedded>::{name}", native.GATE_KIND, "covered" if name == base else "unreachable")
                   for name in bundle["queries"]]
        phase_dir, call = self.ws.run("blocking", bundle["script"], events, extra={
            native.GATE_FILE: data, native.GATE_REQUEST: bundle["request_bytes"],
            native.GATE_RESPONSE: bundle["response_bytes"]})
        record = native.blocking_record(self.ws.job, phase_dir, self.ws.workspace, call, consumer_dir, replay_dir)
        return phase_dir, record, bundle

    def provider(self, gate_dir, gated=True):
        data, gate = native.gate_subset(self.ws.job, gate_dir, self.ws.workspace)
        if not gated:                                       # the old diagnostic route: same text, no gate binding
            data, gate = json_bytes({"contracts": json.loads(data)["contracts"]}), None
        supported, _ = native.parse_contracts(json.loads(data), D)
        events = sh.provider_context_events() + [
            sh.policy("smoke", 10), sh.result_event("<embedded>::civ_hs_pulse", "provider_smoke", "covered"),
            sh.result_event("<embedded>::civ_hs_level", "provider_smoke", "covered"), sh.policy("contract", 30)]
        events += [sh.result_event(f"civ_hp_{c['name']}", "provider_contract", "proven") for c in supported]
        phase_dir, call = self.ws.run("provider", native.provider_script(self.ws.job, D, supported), events,
                                      extra={native.CONTRACTS_FILE: data})
        return phase_dir, native.provider_record(self.ws.job, phase_dir, self.ws.workspace, call, gate)

    def chain(self):
        q1 = self.q_consumer([], "cex")
        replay_dir, plan, replay_record = self.replay(q1)
        request, data = self.admit(q1, replay_dir)
        gate_dir, gate_record, bundle = self.gate(q1, replay_dir, data)
        return {"q1": q1, "replay": replay_dir, "plan": plan, "replay_record": replay_record, "request": request,
                "data": data, "gate": gate_dir, "gate_record": gate_record, "bundle": bundle}

    def cert(self, consumer_dir):
        return {"kind": native.MODULAR_KIND, "helper_key": digest(json_bytes(self.ident)),
                "binding": binding(self.ident), "consumer_phase": str(consumer_dir)}

    def test_q_cex_through_gate_bound_c_to_modular_certificate(self):
        c = self.chain()
        violation = f"!({EXPRESSION})"
        self.assertEqual((c["plan"]["violation"], c["plan"]["goal"]["name"]), (violation, "q_h_a"))
        self.assertTrue(c["plan"]["sequence"].endswith(f"({violation}))"))
        self.assertEqual(c["replay_record"]["verdict"], "spurious_for_this_projection")
        context = c["request"]["context"]
        self.assertEqual((context["target"]["choice"], context["target"]["kind"],
                          context["target"]["helper_expression"]), ("q_h_a", "q_eq_h_global_helper", EXPRESSION))
        self.assertTrue(c["request"]["instructions"].startswith(bridge.goal_subject(self.goal)))
        self.assertIn("blocking_gate", context)
        self.assertTrue(all(s["cut_boundary_net"].startswith(D.instance + ".")
                            for s in context["contract_interface"]["signals"]))
        self.assertEqual((c["bundle"]["witness"].endpoint, c["bundle"]["choice"]), (violation, "q_h_a"))
        self.assertEqual((c["gate_record"]["usable"], c["gate_record"]["eligible"], c["gate_record"]["target"]),
                         (True, [self.name], "q_h_a"))
        provider_dir, provider_record = self.provider(c["gate"])
        self.assertEqual(([x["name"] for x in provider_record["certified"]], provider_record["gate"]["target"]),
                         ([self.name], "q_h_a"))
        contracts = native.load_certified(self.ws.job, [provider_dir], D, self.ws.workspace, require_gate=True)
        self.assertEqual(contracts[0]["gate_phase"], str(c["gate"].resolve()))
        retry = self.q_consumer(contracts, "proven")
        evidence = native.revalidate_consumer(self.ws.job, retry, self.ws.workspace)
        self.assertTrue(evidence["usable"] and evidence["transfer"]["closed"])
        self.assertEqual(evidence["targets"]["q_h_a"]["verdict"], "proved")
        self.assertFalse(evidence["whole_case_proved"])
        self.assertEqual(native.verify_modular(self.ws.job, self.ws.workspace, self.cert(retry)), self.ident)
        progress = native.revalidate_progress(self.ws.job, c["gate"], retry, self.ws.workspace)
        self.assertEqual((progress["old_witness_excluded"], progress["by"], progress["retry_targets"]),
                         (True, [self.name], {"q_h_a": "proved"}))

    def test_open_parameter_transfer_refused(self):
        c = self.chain()
        provider_dir, _ = self.provider(c["gate"])
        contracts = native.load_certified(self.ws.job, [provider_dir], D, self.ws.workspace, require_gate=True)
        retry = self.q_consumer(contracts, "proven", mdu="1'b1")
        with self.assertRaisesRegex(native.Refused, "does not attribute a proof"):
            native.verify_modular(self.ws.job, self.ws.workspace, self.cert(retry))

    def test_provider_without_gate_binding_refused(self):
        c = self.chain()
        plain_dir, _ = self.provider(c["gate"], gated=False)
        contracts = native.load_certified(self.ws.job, [plain_dir], D, self.ws.workspace)   # diagnostic import
        retry = self.q_consumer(contracts, "proven")
        with self.assertRaisesRegex(native.Refused, "not bound to a blocking gate"):
            native.verify_modular(self.ws.job, self.ws.workspace, self.cert(retry))

    def test_provider_drift_and_missing_gate_refused(self):
        c = self.chain()
        provider_dir, _ = self.provider(c["gate"])
        contracts = native.load_certified(self.ws.job, [provider_dir], D, self.ws.workspace, require_gate=True)
        retry = self.q_consumer(contracts, "proven")
        self.assertEqual(native.verify_modular(self.ws.job, self.ws.workspace, self.cert(retry)), self.ident)
        sh.edit_json(provider_dir / "record.json", lambda r: r["certified"][0].update(expression="o_rd_op == 1'b1"))
        with self.assertRaisesRegex(native.Refused, "record claims differ"):
            native.verify_modular(self.ws.job, self.ws.workspace, self.cert(retry))
        sh.edit_json(provider_dir / "record.json", lambda r: r["certified"][0].update(expression="o_rd_op == 1'b0"))
        self.assertEqual(native.verify_modular(self.ws.job, self.ws.workspace, self.cert(retry)), self.ident)
        (c["gate"] / "record.json").unlink()
        with self.assertRaises((native.Refused, OSError)):
            native.verify_modular(self.ws.job, self.ws.workspace, self.cert(retry))


class RequestWording(unittest.TestCase):
    def test_global_retry_wording_allows_modular_certification(self):
        text = req.INSTRUCTIONS["global"]
        self.assertIn("independently certified, directly by that proof or through a closed modular proof", text)
        self.assertNotIn("certified that way", text)
        self.assertNotIn("modular", req.INSTRUCTIONS["consumer"])


class RequestTarget(unittest.TestCase):
    def test_goal_target_and_subject(self):
        goal = {"name": "q_h_a", "property": "civ_q_h_a", "expression": EXPRESSION,
                "violation": f"!({EXPRESSION})", "helper_key": "k", "kind": "helper"}
        block = bridge.goal_target(goal)
        self.assertEqual((block["choice"], block["kind"], block["helper_expression"], block["violation"]),
                         ("q_h_a", "q_eq_h_global_helper", EXPRESSION, f"!({EXPRESSION})"))
        self.assertIn("context.contract_interface", block["contract_signals"])
        self.assertIn("not proved in this consumer", block["original_targets"])
        for hold, capture in ((False, False), (True, False), (True, True)):
            text = bridge.instructions(D, "q_h_a", 3, hold, capture)
            self.assertTrue(text.startswith("The original target in context.target (q_h_a)"))
            replaced = text.replace("The original target in context.target (q_h_a)", bridge.goal_subject(goal), 1)
            self.assertTrue(replaced.startswith("The Q=H goal in context.target (q_h_a: a global helper"))


class GoalOps(tl.FakeOps):
    """tl.FakeOps (TEST-ONLY) whose consumers carry one Q=H goal; verify_modular is a stand-in."""

    def __init__(self, root, consumers, replays, goal_binding, evidence_binding=None, eligibility=None, **kwargs):
        super().__init__(root, consumers, replays, **kwargs)
        self.binding, self.evidence_binding, self.verified = goal_binding, evidence_binding, []
        self.eligibility = eligibility      # None, an {outcome, reason} record, or an exception to raise

    def goal_eligibility(self, job, ws, goal):
        self.calls.append(("goal_eligibility", goal))
        if isinstance(self.eligibility, Exception):
            raise self.eligibility
        return self.eligibility

    def consumer(self, job, ws, certified, goal=None):
        self.calls.append(("consumer", list(certified), goal))
        contracts = [dict(c, provider_phase=str(Path(p).resolve()), provider_run_id=tl.run_id(p))
                     for p in certified for c in self.data[str(p)]["proved"]]
        return self._phase("consumer", {"contracts": contracts, "gate_required": True},
                           targets=self.consumers.pop(0), goal=goal), {}

    def revalidate_consumer(self, job, phase, ws):
        evidence = super().revalidate_consumer(job, phase, ws)
        bound = self.evidence_binding or self.data[str(phase)]["goal"] or self.binding
        evidence["goal"] = {"name": "q_h_a", "binding": bound, "helper_key": bound["helper_key"]}
        return evidence

    def verify_modular(self, job, ws, cert):
        self.verified.append(cert)
        return {"candidate_id": cert["binding"]["candidate_id"]}


class GoalLoop(tl.LoopCase):
    BINDING = {"global_run_dir": "/abs/global-run", "candidate_id": "h_a", "helper_key": "k" * 64}
    Q = "q_h_a"

    def test_bounded_q_path_certifies_only_through_verify_modular(self):
        ops = GoalOps(self.root, [{self.Q: tl.CEX}, {self.Q: tl.PROVED}], [tl.SP], self.BINDING,
                      proves=[["c1"]], gate={"c1": "blocked"})
        loop = self.loop(ops, goal=self.BINDING)
        first = loop.step()
        self.assertEqual((first["status"], first["driver"], first["goal_binding"]),
                         ("awaiting_response", self.Q, self.BINDING))
        done = self.answer(loop, first, ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual(done["outcome"], "h_certified_by_decomposition")
        second = loop.data["rounds"][1]["consumer"]
        self.assertEqual(done["certificate"], {"kind": "modular_q_eq_h", "helper_key": self.BINDING["helper_key"],
                                               "binding": self.BINDING, "consumer_phase": str(Path(second).resolve())})
        self.assertEqual(ops.verified, [done["certificate"]])
        self.assertEqual([c[2] for c in ops.calls if c[0] == "consumer"], [self.BINDING, self.BINDING])
        self.assertIn(("provider", ["c1"], loop.data["rounds"][0]["blocking"]), ops.calls)  # same C route
        self.assertEqual(self.index()["goal_binding"], self.BINDING)

    def test_covered_q_replay_refutes_h_never_p(self):
        ops = GoalOps(self.root, [{self.Q: tl.CEX}], ["h_violated_in_original"], self.BINDING)
        done = self.loop(ops, goal=self.BINDING).step()
        self.assertEqual((done["outcome"], done["target"]), ("h_violated_in_original", self.Q))
        self.assertIn("never an original-target violation", done["note"])
        self.assertEqual((ops.count("request"), ops.verified), (0, []))

    def test_rounds_stay_bounded(self):
        ops = GoalOps(self.root, [{self.Q: tl.CEX}, {self.Q: tl.CEX}], [tl.SP, tl.SP], self.BINDING,
                      proves=[["c1"]], gate={"c1": "blocked"})
        loop = self.loop(ops, goal=self.BINDING, max_c_rounds=1)
        done = self.answer(loop, loop.step(), ("c1", "o_mdu_op == 1'b0"))
        self.assertEqual(done["outcome"], "unresolved_c_rounds_exhausted")
        self.assertEqual(ops.verified, [])

    def test_consumer_of_another_goal_refused(self):
        other = dict(self.BINDING, helper_key="0" * 64)
        ops = GoalOps(self.root, [{self.Q: tl.CEX}], [tl.SP], self.BINDING, evidence_binding=other)
        with self.assertRaises(bc.LoopRefused):
            self.loop(ops, goal=self.BINDING).step()

    def test_ineligible_goal_is_an_outcome_without_any_launch(self):
        for outcome in bc.INELIGIBLE_OUTCOMES:
            with self.subTest(outcome=outcome):
                root = self.root / outcome
                found = {"outcome": outcome, "reason": f"{outcome}: fixture reason"}
                ops = GoalOps(root, [{self.Q: tl.CEX}], [tl.SP], self.BINDING, eligibility=found)
                loop = bc.Loop(root / "loop", ops)
                loop.init(ops.job, self.BINDING)
                for _ in range(2):                                  # repeated steps: same outcome, one record
                    done = loop.step()
                    self.assertEqual((done["status"], done["outcome"], done["reason"]),
                                     ("finished", outcome, found["reason"]))
                self.assertEqual(ops.launches(), [])                # no consumer, replay, request, gate, provider
                index = json.loads((root / "loop" / bc.FILE).read_text())
                self.assertEqual(index["rounds"], [])               # no fake round entry
                logged = [e for e in index["log"] if e["kind"] == "goal_ineligible"]
                self.assertEqual([(e["outcome"], e["reason"]) for e in logged], [(outcome, found["reason"])])

    def test_inconsistent_goal_evidence_stays_a_refusal(self):
        ops = GoalOps(self.root, [{self.Q: tl.CEX}], [tl.SP], self.BINDING,
                      eligibility=native.Refused("The global helper binding does not re-derive consistently: x"))
        loop = self.loop(ops, goal=self.BINDING)
        with self.assertRaisesRegex(ValueError, "does not re-derive consistently"):
            loop.step()
        self.assertEqual(ops.launches(), [])
        bad = GoalOps(self.root / "y", [{self.Q: tl.CEX}], [], self.BINDING,
                      eligibility={"outcome": "proved", "reason": "r"})
        other = bc.Loop(self.root / "y" / "loop", bad)
        other.init(bad.job, self.BINDING)
        with self.assertRaises(bc.LoopRefused):                     # an unknown outcome is never recorded
            other.step()
        self.assertEqual(bad.launches(), [])

    def test_default_loop_never_classifies(self):
        ops = GoalOps(self.root, [tl.both(tl.CEX)], ["original_violation_witness"], self.BINDING,
                      eligibility=AssertionError("a default loop must not classify a goal"))
        ops.revalidate_consumer = lambda job, phase, ws: tl.FakeOps.revalidate_consumer(ops, job, phase, ws)
        done = self.loop(ops).step()
        self.assertEqual(done["outcome"], "original_violation_witness")
        self.assertEqual(ops.count("goal_eligibility"), 0)

    def test_default_loop_refuses_a_goal_consumer_and_bad_bindings(self):
        ops = GoalOps(self.root, [tl.both(tl.CEX)], [tl.SP], self.BINDING)
        with self.assertRaises(bc.LoopRefused):
            self.loop(ops).step()
        self.assertNotIn("goal_binding", self.index())
        for bad in ({}, dict(self.BINDING, extra="x"), dict(self.BINDING, helper_key="")):
            with self.subTest(bad=bad):
                with self.assertRaises(bc.LoopRefused):
                    bc.Loop(self.root / f"loop-{len(str(bad))}", ops).init(ops.job, bad)


FORCED, SHORT = native.FORCED_ROUTE, native.SHORT_H_ROUTE


def routed(ident, route, **changes):
    return dict(dict(binding(ident), route=route), **changes)


def short_direct(seconds=20, **changes):
    return dict({"verdict": "pending_global", "route": SHORT,
                 "policy": dict(native.DIRECT_POLICY, prove_seconds=seconds)}, **changes)


class GoalRoutes(GoalCase):
    """Opt-in routes: forced development (any attempted direct verdict) and short-budget trigger control."""

    def routed_goal(self, which, ident=None, /, **direct):
        ident = ident or self.ident
        with runtime(revalidator(ident, direct)):
            return native.helper_goal(self.ws.job, self.ws.workspace, routed(ident, which))

    def assertOutcome(self, outcome, call):
        with self.assertRaises(native.GoalIneligible) as caught:
            call()
        self.assertEqual(caught.exception.outcome, outcome)

    def test_forced_entry_accepts_a_directly_proved_helper_and_keeps_its_label(self):
        natural, _ = self.goal()
        for verdict in ("proved_global", "pending_global"):
            with self.subTest(verdict=verdict):
                goal, ident = self.routed_goal(FORCED, verdict=verdict)
                self.assertEqual(ident, self.ident)
                self.assertEqual((goal["route"], goal["binding"]), (FORCED, routed(self.ident, FORCED)))
                self.assertEqual({k: v for k, v in goal.items() if k not in ("route", "binding")},
                                 {k: v for k, v in natural.items() if k != "binding"})
                self.assertEqual(native.consumer_script(self.ws.job, D, [], goal),
                                 native.consumer_script(self.ws.job, D, [], natural))

    def test_default_binding_still_refuses_a_directly_proved_helper(self):
        with self.assertRaisesRegex(native.GoalIneligible, "not a natural Q=H goal") as caught:
            self.goal(verdict="proved_global")
        self.assertEqual(caught.exception.outcome, "unresolved_q_eq_h_ineligible")
        self.assertNotIn("route", self.goal()[0])

    def test_forced_entry_keeps_gate_policy_and_scope_checks(self):
        for direct in ({"verdict": "refuted_global"}, {"verdict": "error"},
                       {"verdict": "proved_global", "policy": dict(native.DIRECT_POLICY, prove_seconds=20)},
                       short_direct()):
            with self.subTest(direct=direct):
                self.assertOutcome("unresolved_q_eq_h_ineligible", lambda: self.routed_goal(FORCED, **direct))
        with runtime(lambda *a: {"identity": self.ident, "helper_key": digest(json_bytes(self.ident)), "direct": None}):
            self.assertOutcome("unresolved_q_eq_h_ineligible", lambda: native.helper_goal(
                self.ws.job, self.ws.workspace, routed(self.ident, FORCED)))
        unblocked = identity(self.ws, gate=dict(self.ident["gate"], verdict="not_blocked"))
        self.assertOutcome("unresolved_q_eq_h_ineligible",
                           lambda: self.routed_goal(FORCED, unblocked, verdict="proved_global"))
        private = identity(self.ws, expression=PRIVATE)
        for route, direct in ((FORCED, {"verdict": "proved_global"}), (SHORT, short_direct())):
            with self.subTest(route=route):
                self.assertOutcome("unresolved_h_scope", lambda: self.routed_goal(route, private, **direct))

    def test_bad_routed_bindings_are_refusals_not_outcomes(self):
        with runtime(revalidator(self.ident, {"verdict": "proved_global"})):
            for bad in (routed(self.ident, "natural"), dict(routed(self.ident, FORCED), extra="x"),
                        routed(self.ident, FORCED, helper_key="0" * 64)):
                with self.subTest(bad=bad):
                    with self.assertRaises(native.Refused) as caught:
                        native.helper_goal(self.ws.job, self.ws.workspace, bad)
                    self.assertNotIsInstance(caught.exception, native.GoalIneligible)

    def test_short_budget_route_requires_a_labelled_short_pending_direct_proof(self):
        goal, _ = self.routed_goal(SHORT, **short_direct(20))
        self.assertEqual((goal["route"], goal["binding"]["route"]), (SHORT, SHORT))
        for direct in (short_direct(20, verdict="proved_global"), short_direct(20, route=None),
                       short_direct(60), short_direct(0), {"verdict": "pending_global"},
                       short_direct(20, policy=dict(native.DIRECT_POLICY, prove_seconds=20, engine_jobs=1))):
            with self.subTest(direct=direct):
                self.assertOutcome("unresolved_q_eq_h_ineligible", lambda: self.routed_goal(SHORT, **direct))
        self.assertOutcome("unresolved_q_eq_h_ineligible", lambda: self.goal(**short_direct(20)))   # natural

    def test_routed_certificates_cannot_be_relabelled(self):
        cases = ((FORCED, {"verdict": "proved_global"}), (SHORT, short_direct()))
        for route, direct in cases:
            with self.subTest(route=route):
                goal, _ = self.routed_goal(route, **direct)
                phase_dir, _ = self.q_consumer(goal)
                cert = {"kind": native.MODULAR_KIND, "helper_key": digest(json_bytes(self.ident)),
                        "binding": routed(self.ident, route), "consumer_phase": str(phase_dir)}
                with runtime(revalidator(self.ident, direct)):
                    self.assertEqual(native.verify_modular(self.ws.job, self.ws.workspace, cert), self.ident)
                    with self.assertRaises(native.Refused):
                        native.verify_modular(self.ws.job, self.ws.workspace, dict(cert, binding=binding(self.ident)))
                    other = SHORT if route == FORCED else FORCED
                    with self.assertRaises(native.Refused):
                        native.verify_modular(self.ws.job, self.ws.workspace,
                                              dict(cert, binding=routed(self.ident, other)))
        natural, _ = self.goal()
        natural_dir, _ = self.q_consumer(natural)
        with runtime(revalidator(self.ident)):
            cert = {"kind": native.MODULAR_KIND, "helper_key": digest(json_bytes(self.ident)),
                    "binding": routed(self.ident, FORCED), "consumer_phase": str(natural_dir)}
            with self.assertRaisesRegex(native.Refused, "not run for this goal"):
                native.verify_modular(self.ws.job, self.ws.workspace, cert)

    def test_native_ops_lets_only_the_routed_binding_through(self):
        ops = bc.NativeOps(native, bridge)
        with patch.object(native, "run_phase", side_effect=AssertionError("no native call may start")):
            with runtime(revalidator(self.ident, {"verdict": "proved_global"})):
                self.assertIsNone(ops.goal_eligibility(self.ws.job, self.ws.workspace, routed(self.ident, FORCED)))
                self.assertEqual(ops.goal_eligibility(self.ws.job, self.ws.workspace, binding(self.ident))["outcome"],
                                 "unresolved_q_eq_h_ineligible")

    def test_request_subject_states_the_route(self):
        natural, _ = self.goal()
        forced, _ = self.routed_goal(FORCED, verdict="proved_global")
        short, _ = self.routed_goal(SHORT, **short_direct())
        self.assertIn("stayed natively pending, not an original target", bridge.goal_subject(natural))
        self.assertIn("forced development route", bridge.goal_subject(forced))
        self.assertIn("shortened development time limit", bridge.goal_subject(short))


class RoutedLoop(tl.LoopCase):
    Q = "q_h_a"

    def test_routed_q_paths_are_labelled_and_never_the_natural_outcome(self):
        for route, outcome in ((FORCED, bc.FORCED_CERTIFIED), (SHORT, bc.SHORT_H_CERTIFIED)):
            with self.subTest(route=route):
                self.root = Path(self.tmp.name) / route
                bound = dict(GoalLoop.BINDING, route=route)
                ops = GoalOps(self.root, [{self.Q: tl.CEX}, {self.Q: tl.PROVED}], [tl.SP], bound,
                              proves=[["c1"]], gate={"c1": "blocked"})
                loop = self.loop(ops, goal=bound)
                first = loop.step()
                self.assertEqual(first["goal_binding"], bound)
                done = self.answer(loop, first, ("c1", "o_mdu_op == 1'b0"))
                self.assertEqual((done["outcome"], done["route"]), (outcome, route))
                self.assertNotEqual(done["outcome"], "h_certified_by_decomposition")
                self.assertEqual(done["certificate"]["binding"], bound)
                self.assertEqual(ops.verified, [done["certificate"]])
                self.assertEqual(self.index()["goal_binding"], bound)
                self.assertEqual([c[1] for c in ops.calls if c[0] == "goal_eligibility"], [bound, bound])

    def test_routed_scope_outcome_is_unchanged(self):
        bound = dict(GoalLoop.BINDING, route=FORCED)
        found = {"outcome": "unresolved_h_scope", "reason": "unresolved_h_scope: fixture reason"}
        ops = GoalOps(self.root, [{self.Q: tl.CEX}], [tl.SP], bound, eligibility=found)
        done = self.loop(ops, goal=bound).step()
        self.assertEqual(done["outcome"], "unresolved_h_scope")
        self.assertEqual(ops.launches(), [])

    def test_bad_routes_refused_at_init_and_load(self):
        ops = GoalOps(self.root, [], [], GoalLoop.BINDING)
        for bad in (dict(GoalLoop.BINDING, route="natural"), dict(GoalLoop.BINDING, route=FORCED, helper_key="")):
            with self.subTest(bad=bad):
                with self.assertRaises(bc.LoopRefused):
                    bc.Loop(self.root / f"loop-{len(self.root.parts)}-{bad['route']}", ops).init(ops.job, bad)
        self.loop(ops, goal=dict(GoalLoop.BINDING, route=FORCED))
        data = self.index()
        data["goal_binding"]["route"] = "natural"
        self.rewrite(data)
        with self.assertRaises(bc.LoopRefused):
            bc.Loop(self.root / "loop", ops).load()

    def cli(self, *flags):
        from contextlib import redirect_stdout
        import io
        if not hasattr(self, "ops"):
            self.ops = tl.FakeOps(self.root, [], [])
        ops = self.ops
        loop = self.root / f"cli-{self.n}"
        self.n += 1
        with redirect_stdout(io.StringIO()):
            bc.main(["init", "--loop", str(loop), "--job", str(ops.job), *flags], ops)
        return json.loads((loop / bc.FILE).read_text())

    def test_cli_flags(self):
        goal = ["--goal-run-dir", "/abs/global-run", "--goal-candidate", "h_a", "--goal-key", "k" * 64]
        self.assertEqual(self.cli(*goal)["goal_binding"], GoalLoop.BINDING)
        self.assertNotIn("goal_binding", self.cli())
        self.assertEqual(self.cli(*goal, "--forced-development")["goal_binding"], dict(GoalLoop.BINDING, route=FORCED))
        self.assertEqual(self.cli(*goal, "--trigger-control-short-h-budget")["goal_binding"],
                         dict(GoalLoop.BINDING, route=SHORT))
        for flags in (["--forced-development"], ["--trigger-control-short-h-budget"],
                      [*goal, "--forced-development", "--trigger-control-short-h-budget"],
                      [*goal, "--forced-development", "--enable-m1"]):
            with self.subTest(flags=flags):
                with self.assertRaises(SystemExit):
                    from contextlib import redirect_stderr
                    import io
                    with redirect_stderr(io.StringIO()):
                        self.cli(*flags)


if __name__ == "__main__":
    unittest.main()
