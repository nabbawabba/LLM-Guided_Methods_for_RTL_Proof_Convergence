"""Offline tests for the unattended SERV BC request/resume coordinator.

Real pieces: the BC loop CLI (`serv_bc_loop.main`) and its loop index, the bridge's
`convert` with provider-artifact binding, the measured Claude provider and
adapter in their own subprocess, the turn-evidence reader, the accounting
recorder and envelope, and this module's server operations. Fakes: the native
phases (the loop's TEST-ONLY `FakeOps`), the Claude CLI executable (it
replays a recorded result envelope) and the SSH hop (`FakeServer` runs the exact
argv in process; `FakeSSH` tests run it through a local `sh`). Nothing here is
native or model evidence.
"""

import base64
import contextlib
import fcntl
import io
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

from civ import generation
from civ import serv_bc_loop as bc
from civ import serv_hierarchy_request as bridge
from civ import unattended as un
from civ.generation import digest, json_bytes
import test_serv_bc_loop as loopfx  # the loop's FakeOps (its tests are not re-run here)
from test_claude_provider import MODEL_5_5, RESUMED, as_model

CEX, SP, PROVED = loopfx.CEX, loopfx.SP, loopfx.PROVED
both = loopfx.both
CANDIDATE = {"id": "c_rd_stable", "expression": "o_rd_op == o_rd_op", "signals": ["o_rd_op"],
             "rationale": "test fixture, not model output"}
NAME = f"c1_{digest((CANDIDATE['id'] + chr(10) + CANDIDATE['expression']).encode())[:12]}"
SIGNALS = (("i_wb_en", "input"), ("o_rd_op", "output"), ("o_e_op", "output"))
FAKE_CLAUDE = """
import json, pathlib, sys
here = pathlib.Path(__file__).resolve().parent
argv = sys.argv[1:]
with open(here / "calls.jsonl", "a") as log:
    log.write(json.dumps(argv) + "\\n")
sys.stdin.read()
if (here / "fail").exists():
    sys.exit(3)
flag = "--resume" if "--resume" in argv else "--session-id"
record = json.loads((here / "template.json").read_text())
answer = {"candidates": [json.loads((here / "candidate.json").read_text())]}
record.update(session_id=argv[argv.index(flag) + 1], result=json.dumps(answer), structured_output=answer)
sys.stdout.write(json.dumps(record))
"""
FAKE_SSH = """
import os, subprocess, sys, time
args = sys.argv[1:]
while args and args[0] == "-o":
    args = args[2:]
time.sleep(float(os.environ.get("FAKE_SSH_SLEEP", "0")))
sys.exit(subprocess.run(["sh", "-c", " ".join(args[1:])]).returncode)
"""


def request_bytes(n):
    """A bridge-shaped contract request, distinct per call."""
    context = {k: {} for k in ("sources", "environment", "clock", "reset")}
    context.update(trace={"call": n}, bridge={"name": bridge.BRIDGE},
                   case={"case_id": "serv_insn_add", "boundary": "decode"}, target={"choice": "rd"},
                   bindings={}, contract_dialect=generation.VECTOR_DIALECT,
                   contract_interface={"namespace": generation.VECTOR_NAMESPACE,
                                       "elaborated_group_top": "serv_decode", "cut_host_top": "testbench",
                                       "signals": [{"name": s, "width": 1, "signedness": "unsigned",
                                                    "kind": f"cut_instance_{d}", "cut_boundary_net": f"u.{s}",
                                                    "cut_instance": "u"} for s, d in SIGNALS]})
    context["context_sha256"] = digest(json_bytes(context))
    return generation.GenerationRequest.create(instructions="x", context=context, max_candidates=3,
                                               task=generation.CONTRACT_CANDIDATES).payload


class BridgeOps(loopfx.FakeOps):
    """FakeOps native phases with a real bridge request shape and the real `bridge.convert`."""

    def request(self, job, consumer, replay, feedback, max_candidates, shapes):
        super().request(job, consumer, replay, feedback, max_candidates, shapes)
        return request_bytes(len(self.calls))

    def convert(self, request_path, response_path, origin, sha, artifacts=None):
        return bridge.convert(request_path, response_path, origin, sha, artifacts)


def in_process(main, args, payload):
    raw = io.BytesIO()
    text = io.TextIOWrapper(raw, encoding="utf-8")
    stdin = io.TextIOWrapper(io.BytesIO(payload or b""), encoding="utf-8")
    with mock.patch("sys.stdout", text), mock.patch("sys.stdin", stdin), \
            contextlib.redirect_stderr(io.StringIO()) as err:
        try:
            code = main(args) or 0
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
        text.flush()
    return code, raw.getvalue(), err.getvalue()


class OldGateOps(BridgeOps):
    """The gate goes through production NativeOps on a runtime without it: the loop step stops."""

    def blocking(self, job, ws, consumer, replay, contracts_path):
        old = SimpleNamespace(__name__="old_serv_hierarchy_native")
        return bc.NativeOps(old, SimpleNamespace()).blocking(job, ws, consumer, replay, contracts_path)


class FakeServer(un.Remote):
    """The real Remote's argv, executed in process instead of over SSH."""

    def __init__(self, ops, faults, hooks, *args):
        super().__init__(*args)
        self.ops, self.faults, self.hooks = ops, faults, hooks

    def call(self, argv, payload=None, accepted_codes=(0,), op="ssh"):
        prefix = ["sh", "-c", un.CD, "civ-unattended", str(self.repository), "env",
                  f"PYTHONPATH={self.repository}/src", f"CIV_WORKSPACE_ROOT={self.workspace}",
                  "python3", "-B", "-m"]
        assert argv[:len(prefix)] == prefix, argv
        module, args = argv[len(prefix)], argv[len(prefix) + 1:]
        fault = (self.faults.get(op) or ["ok"]).pop(0) if self.faults.get(op) else "ok"
        if op in self.hooks:
            self.hooks[op]()
        if fault == "before":
            raise un.RemoteUncertain(f"connection lost before {op} ran")
        if fault == "fail":
            raise un.RemoteFailed(f"{op} failed")
        started = time.monotonic()
        main = {"civ.unattended": un.main, "civ.serv_bc_loop": lambda a: bc.main(a, ops=self.ops)}[module]
        code, out, err = in_process(main, args, payload)
        self.spans.append({"op": op, "seconds": time.monotonic() - started, "returncode": code,
                           "timed_out": False, "journal": None})
        if fault == "after":
            raise un.RemoteUncertain(f"connection lost after {op} ran")
        if code not in accepted_codes:
            raise un.RemoteFailed(f"{op} exited {code}: {err}")
        return out


class Base(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.ws, self.repo = self.root / "ws", self.root / "ws" / "repo"
        self.repo.mkdir(parents=True)
        self.loop = self.ws / "artifacts" / "loops" / "add-1"
        self.cases = self.root / "cases"
        self.faults, self.hooks = {}, {}
        tool = self.root / "claude"
        tool.mkdir()
        self.claude = tool / "fake-claude"
        self.claude.write_text(f"#!{sys.executable}\n{FAKE_CLAUDE}")
        self.claude.chmod(0o700)
        (tool / "template.json").write_text(json.dumps(as_model(RESUMED, MODEL_5_5)))
        (tool / "candidate.json").write_text(json.dumps(CANDIDATE))

    def prepare(self, consumers, replays, proves=(), gate=None, ops=None, **policy):
        self.ops = (ops or BridgeOps)(self.ws / "artifacts", consumers, replays, proves, gate)
        bc.Loop(self.loop, self.ops).init(self.ops.job, **policy)

    def one_round(self):
        self.prepare([both(CEX), both(PROVED)], [SP, SP], proves=[[NAME]], gate={NAME: "blocked"},
                     max_c_rounds=1)

    def options(self, case="case", **changes):
        options = {"case_dir": str(self.cases / case), "host": "eda-1", "workspace": str(self.ws),
                   "repository": str(self.repo), "loop": str(self.loop), "case_id": "serv_insn_add",
                   "model": MODEL_5_5, "effort": "high", "claude": str(self.claude), "model_timeout": 30.0,
                   "ssh_timeout": 60.0, "max_turns": 1, "execution_class": "development_control"}
        options.update(changes)
        return options

    def run_case(self, case="case", **changes):
        return un.run(self.options(case, **changes),
                      lambda *args: FakeServer(self.ops, self.faults, self.hooks, *args))

    def model_calls(self):
        path = self.claude.parent / "calls.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def submissions(self):
        return [e for e in json.loads((self.loop / bc.FILE).read_text())["log"] if e["kind"] == "response_submitted"]

    def case_dir(self, case="case"):
        return self.cases / case

    def turn(self, case="case"):
        (turn,) = sorted((self.case_dir(case) / "turns").iterdir())
        return turn

    def experiment(self, summary, case="case"):
        return json.loads((self.case_dir(case) / "accounting" / "experiments"
                           / f"{summary['experiment_id']}.json").read_text())


class TestUnattendedRun(Base):
    def test_one_round_runs_unattended_with_staged_provider_artifacts_and_nested_timing(self):
        self.one_round()
        summary = self.run_case()
        self.assertEqual(summary["outcome"], "finished:proved_under_certified_contracts")
        config = json.loads((self.case_dir() / "case.json").read_text())
        (argv,) = self.model_calls()
        self.assertEqual(argv[argv.index("--session-id") + 1], config["session_id"])
        self.assertEqual(argv[argv.index("--tools") + 1], "")  # tool-free adapter, unchanged
        turn = self.turn()
        staged = self.loop / "unattended" / "turns" / turn.name / "provider"
        local = {p.name: p.read_bytes() for p in (turn / "provider").iterdir()}
        self.assertEqual({p.name: p.read_bytes() for p in staged.iterdir()}, local)
        admitted = json.loads((self.loop / "contracts" / "round-1-admitted.json").read_text())
        provenance = admitted["provenance"]
        self.assertEqual(provenance["artifact_binding"], "provider_artifacts_match")
        self.assertEqual(provenance["provider_artifacts"], str(staged))
        self.assertEqual(provenance["response_file"], str(staged / "normalized-response.json"))
        self.assertEqual(provenance["origin"], "claude-cli:claude-opus-5-5")
        self.assertEqual([c["name"] for c in admitted["contracts"]], [NAME])
        self.assertFalse((self.case_dir() / "inflight.json").exists())
        # Timing: reported side by side, nested, never subtracted.
        self.assertTrue(summary["uninterrupted_prepared_loop_envelope"])
        self.assertEqual(summary["scope"], un.SCOPE_FRESH)
        native = summary["native"]
        self.assertTrue(native["complete"], native["reasons"])
        self.assertEqual(len(native["phases_this_segment"]), native["loop_phases"])
        self.assertEqual(native["this_segment_seconds"], 2.0 * native["loop_phases"])
        (row,) = summary["model"]["turns"]
        self.assertEqual((row["session_mode"], row["verified"], row["task"]["completed_turns"]), ("new", True, 1))
        process = row["process"]["provider_process_seconds"]
        self.assertLessEqual(row["task"]["wrapper_seconds"], process)
        self.assertEqual(summary["model"]["provider_process_seconds_this_segment"], process)
        ssh = sum(span["seconds"] for span in summary["ssh"]["calls"])
        self.assertGreaterEqual(summary["envelope"]["seconds"], process + ssh)
        self.assertNotIn("residual", json.dumps(summary))
        envelope = self.experiment(summary)
        self.assertEqual((envelope["state"], envelope["execution_class"]), ("finished", "development_control"))
        self.assertEqual(envelope["case_latency_seconds"], summary["envelope"]["seconds"])
        self.assertEqual([t["task_id"] for t in envelope["tasks"]], [row["task"]["task_id"]])

    def test_a_request_changed_after_status_is_refused_before_any_paid_call(self):
        self.one_round()
        request = self.loop / "requests" / "round-1.json"
        self.hooks["request"] = lambda: request.write_bytes(request.read_bytes() + b" ")
        summary = self.run_case()
        self.assertEqual(summary["stop"]["reason"], "request_hash_mismatch")
        self.assertEqual(self.model_calls(), [])
        self.assertFalse((self.case_dir() / "turns").exists())

    def test_a_completed_turn_is_reused_after_a_failed_upload_without_a_new_call(self):
        self.one_round()
        self.faults["stage"] = ["fail"]
        first = self.run_case()
        self.assertEqual(first["stop"]["reason"], "upload_failed")
        self.assertEqual(self.submissions(), [])
        second = self.run_case()
        self.assertEqual(second["outcome"], "finished:proved_under_certified_contracts")
        self.assertEqual(len(self.model_calls()), 1)
        self.assertEqual(len(self.submissions()), 1)
        self.assertFalse(second["model"]["turns"][0]["launched_this_segment"])
        # A continuation is not full-case latency and claims no complete native total.
        self.assertEqual(second["scope"], un.SCOPE_CONTINUATION)
        self.assertFalse(second["uninterrupted_prepared_loop_envelope"])
        self.assertFalse(second["native"]["complete"])
        self.assertGreater(second["native"]["phases_before_segment"], 0)

    def test_a_partial_upload_is_completed_and_a_differing_staged_file_stops(self):
        self.one_round()
        self.faults["stage"] = ["fail"]
        self.run_case()
        turn = self.turn()
        staged = self.loop / "unattended" / "turns" / turn.name / "provider"
        staged.mkdir(parents=True)
        (staged / "request.json").write_bytes((turn / "provider" / "request.json").read_bytes())
        (staged / "normalized-response.json").write_bytes(b'{"candidates": []}')
        stopped = self.run_case()
        self.assertEqual(stopped["stop"]["reason"], "upload_failed")
        self.assertIn("differs", stopped["stop"]["error"])
        self.assertEqual(self.submissions(), [])
        (staged / "normalized-response.json").unlink()  # the operator removes the bad partial file
        finished = self.run_case()
        self.assertEqual(finished["outcome"], "finished:proved_under_certified_contracts")
        self.assertEqual(len(self.model_calls()), 1)

    def test_a_failed_turn_is_never_retried_and_keeps_its_envelope(self):
        self.one_round()
        (self.claude.parent / "fail").touch()
        summary = self.run_case()
        self.assertEqual(summary["stop"]["reason"], "model_turn_failed")
        envelope = self.experiment(summary)
        self.assertEqual(envelope["outcome"], "stopped:model_turn_failed")
        self.assertIsInstance(envelope["case_latency_seconds"], float)
        (failed,) = summary["model"]["turns"]
        self.assertEqual((failed["verified"], failed["process"]["returncode"]), (False, 1))
        self.assertEqual(failed["task"]["process_status"], "error")
        self.assertEqual(summary["model"]["launched_this_segment"], 1)
        self.assertIsInstance(summary["model"]["provider_process_seconds_this_segment"], float)
        (self.claude.parent / "fail").unlink()
        again = self.run_case()
        self.assertEqual(again["stop"]["reason"], "turn_unverified")
        self.assertEqual(len(self.model_calls()), 1)
        self.assertTrue((self.turn() / "reservation.json").exists())

    def test_a_tampered_completed_turn_is_not_reused(self):
        self.one_round()
        self.faults["stage"] = ["fail"]
        self.run_case()
        completion = self.turn() / "provider" / "completion.json"
        record = json.loads(completion.read_text())
        completion.write_text(json.dumps(dict(record, session_id="11111111-2222-3333-4444-555555555555")))
        summary = self.run_case()
        self.assertEqual(summary["stop"]["reason"], "turn_unverified")
        self.assertTrue(any("session_id" in p for p in summary["stop"]["problems"]))
        self.assertEqual((len(self.model_calls()), self.submissions()), (1, []))

    def test_a_resume_with_another_configuration_or_source_is_refused(self):
        self.one_round()
        self.faults["stage"] = ["fail"]
        self.run_case()
        segments = len(list((self.case_dir() / "segments").iterdir()))
        for change in ({"effort": "medium"}, {"model_timeout": 31.0}, {"loop": str(self.loop) + "-other"}):
            with self.subTest(change=change), self.assertRaisesRegex(un.Refused, "bound to other"):
                self.run_case(**change)
        with mock.patch.object(un, "file_sources", return_value={"unattended.py": "0" * 64}), \
                self.assertRaisesRegex(un.Refused, "sources changed"):
            self.run_case()
        self.assertEqual(len(list((self.case_dir() / "segments").iterdir())), segments)

    def test_a_crash_after_submission_resumes_from_controller_state_without_resubmitting(self):
        self.one_round()
        self.faults["step"] = ["ok", "after"]  # the step carrying the response ran, then SSH dropped
        first = self.run_case()
        self.assertEqual(first["stop"]["reason"], "remote_step_uncertain")
        self.assertEqual(len(self.submissions()), 1)
        marker = json.loads((self.case_dir() / "inflight.json").read_text())
        self.assertTrue(marker["with_response"])
        with self.assertRaisesRegex(un.Refused, "reconcile"):
            self.run_case()
        un.reconcile(self.case_dir(), "operator checked: no remote step alive")
        second = self.run_case()
        self.assertEqual(second["outcome"], "finished:proved_under_certified_contracts")
        self.assertEqual((len(self.model_calls()), len(self.submissions())), (1, 1))
        self.assertIn("reconciled", " ".join(second["native"]["reasons"]))
        preserved = list((self.case_dir() / "reconciled").glob("*.inflight.json"))
        self.assertEqual(json.loads(preserved[0].read_text()), marker)

    def test_an_uncertain_step_that_never_ran_resubmits_the_same_verified_turn(self):
        self.one_round()
        self.faults["step"] = ["ok", "before"]
        self.assertEqual(self.run_case()["stop"]["reason"], "remote_step_uncertain")
        self.assertEqual(self.submissions(), [])
        un.reconcile(self.case_dir(), "operator checked: the step never reached the server")
        summary = self.run_case()
        self.assertEqual(summary["outcome"], "finished:proved_under_certified_contracts")
        self.assertEqual((len(self.model_calls()), len(self.submissions())), (1, 1))

    def test_the_second_round_resumes_the_same_session(self):
        self.prepare([both(CEX)], [SP, SP], max_c_rounds=2)  # gate inconclusive: request again
        summary = self.run_case(max_turns=2)
        self.assertEqual(summary["outcome"], "finished:unresolved_c_rounds_exhausted")
        session = json.loads((self.case_dir() / "case.json").read_text())["session_id"]
        first, second = self.model_calls()
        self.assertEqual(first[first.index("--session-id") + 1], session)
        self.assertEqual(second[second.index("--resume") + 1], session)
        modes = [json.loads((t / "provider" / "invocation.json").read_text())["session_mode"]
                 for t in sorted((self.case_dir() / "turns").iterdir())]
        self.assertEqual(modes, ["new", "resume"])

    def test_a_four_round_bc_loop_takes_four_turns_and_finishes_at_its_own_bound(self):
        self.prepare([both(CEX)], [SP, SP], max_c_rounds=4)  # gate inconclusive every round: reused context
        summary = self.run_case(max_turns=4)
        self.assertEqual(summary["outcome"], "finished:unresolved_c_rounds_exhausted")
        self.assertEqual((len(self.model_calls()), len(self.submissions())), (4, 4))
        self.assertEqual(len(list((self.case_dir() / "turns").iterdir())), 4)
        with self.assertRaisesRegex(un.Refused, "exceeds the loop's own contract-round bound"):
            self.run_case("five", max_turns=5)

    def test_a_ten_round_bc_loop_takes_ten_turns_with_two_digit_round_names(self):
        self.prepare([both(CEX)], [SP, SP], max_c_rounds=10)  # the BC ceiling of 10 (long diagnostics)
        summary = self.run_case(max_turns=10)
        self.assertEqual(summary["outcome"], "finished:unresolved_c_rounds_exhausted")
        self.assertEqual((len(self.model_calls()), len(self.submissions())), (10, 10))
        names = sorted(p.name for p in (self.case_dir() / "turns").iterdir())
        self.assertEqual(len(names), 10)
        self.assertEqual(sum(n.startswith("round-10-") for n in names), 1)
        self.assertTrue(all(un.TURN.fullmatch(n) for n in names))
        with self.assertRaisesRegex(un.Refused, "max_turns must be 1..10"):
            self.run_case("eleven", max_turns=11)

    def test_the_turn_budget_counts_reserved_turns_within_the_loop_bound(self):
        self.prepare([both(CEX)], [SP, SP], max_c_rounds=2)
        summary = self.run_case(max_turns=1)
        self.assertEqual(summary["stop"]["reason"], "turn_budget_exhausted")
        self.assertEqual(len(self.model_calls()), 1)
        self.assertEqual(len(list((self.case_dir() / "turns").iterdir())), 1)

    def test_more_turns_than_the_loop_allows_are_refused(self):
        self.one_round()  # max_c_rounds = 1
        with self.assertRaisesRegex(un.Refused, "contract-round bound"):
            self.run_case(max_turns=2)
        self.assertFalse((self.case_dir() / "case.json").exists())

    def test_the_server_lease_and_the_local_lock_are_exclusive(self):
        self.one_round()
        self.faults["stage"] = ["fail"]
        self.run_case("a")
        with self.assertRaisesRegex(un.Refused, "owned by another case run"):
            self.run_case("b")
        with open(self.case_dir("a") / ".lock", "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(un.Refused, "Another local process"):
                self.run_case("a")
        owner = json.loads((self.loop / "unattended" / "owner.json").read_text())
        self.assertEqual(owner["case_run_id"],
                         json.loads((self.case_dir("a") / "case.json").read_text())["case_run_id"])

    def test_an_unexpected_failure_still_finishes_the_envelope(self):
        self.one_round()
        self.hooks["status"] = mock.Mock(side_effect=[None, RuntimeError("disk vanished"),
                                                      RuntimeError("still gone")])
        with self.assertRaisesRegex(RuntimeError, "disk vanished"):
            self.run_case()
        (segment,) = (self.case_dir() / "segments").iterdir()
        summary = json.loads((segment / "summary.json").read_text())
        envelope = self.experiment(summary)
        self.assertEqual(envelope["outcome"], "error")
        self.assertIn("disk vanished", envelope["error"])
        self.assertIsInstance(envelope["case_latency_seconds"], float)
        self.assertEqual(summary["native"]["known"], False)


class TestFailureAccounting(Base):
    """Stops, failed or interrupted turns and steps stay visible and are never retried."""

    def provider_only(self, effect):
        """Replace only the coordinator's provider launch; every other subprocess runs normally."""
        real = un.subprocess.run

        def run(argv, *args, **kwargs):
            if argv[:3] == [sys.executable, "-c", un.BOOTSTRAP]:
                raise effect
            return real(argv, *args, **kwargs)
        return mock.patch.object(un.subprocess, "run", run)

    def test_a_controller_stop_returned_by_a_step_ends_the_segment_with_its_reason(self):
        self.prepare([both(CEX)], [SP, SP], ops=OldGateOps, max_c_rounds=1)
        summary = self.run_case()
        stop = summary["stop"]
        self.assertEqual((stop["reason"], stop["controller_stage"]), ("controller_stopped", "awaiting_reviewed_runtime"))
        self.assertIn("blocking is absent", stop["controller_reason"])
        self.assertEqual(len(self.submissions()), 1)
        self.assertFalse(summary["inflight_marker_retained"])
        self.assertEqual(summary["ssh"]["by_op"]["step"]["count"], 2)  # no spin to the iteration bound

    def test_a_provider_that_never_started_is_a_visible_incomplete_turn_and_is_not_retried(self):
        self.one_round()
        with self.provider_only(FileNotFoundError(2, "No such file", "python")):
            summary = self.run_case()
        self.assertEqual(summary["stop"]["reason"], "model_turn_failed")
        (row,) = summary["model"]["turns"]
        self.assertEqual((row["process"]["launch"], row["process"]["returncode"]), ("not_started", None))
        self.assertIn("FileNotFoundError", row["process"]["error"])
        self.assertIsNone(row["task"])  # no accounting record exists, and none is invented
        self.assertEqual((summary["model"]["launched_this_segment"], summary["model"]["verified_this_segment"]),
                         (1, 0))
        self.assertEqual(self.run_case()["stop"]["reason"], "turn_unverified")
        self.assertEqual(self.model_calls(), [])

    def test_an_interrupted_provider_process_is_recorded_and_the_reservation_kept(self):
        self.one_round()
        with self.provider_only(KeyboardInterrupt()), self.assertRaises(KeyboardInterrupt):
            self.run_case()
        (segment,) = (self.case_dir() / "segments").iterdir()
        summary = json.loads((segment / "summary.json").read_text())
        self.assertEqual(summary["outcome"], "cancelled")
        (row,) = summary["model"]["turns"]
        self.assertEqual(row["process"]["launch"], "interrupted_unknown")
        self.assertEqual(self.experiment(summary)["error"], "KeyboardInterrupt: ")
        self.assertEqual(self.run_case()["stop"]["reason"], "turn_unverified")

    def test_untrusted_evidence_after_a_successful_process_keeps_the_paid_turn_visible(self):
        self.one_round()
        real = un.read_turn_evidence

        def disagreeing(directory, expected):
            evidence = real(directory, expected=expected)
            return dict(evidence, conflicts=evidence["conflicts"] + ["completion.session_id differs"])
        with mock.patch.object(un, "read_turn_evidence", disagreeing):
            summary = self.run_case()
        self.assertEqual(summary["stop"]["reason"], "turn_unverified")
        (row,) = summary["model"]["turns"]
        self.assertEqual((row["process"]["returncode"], row["verified"]), (0, False))
        self.assertIn("completion.session_id differs", row["problems"])
        self.assertEqual((row["task"]["state"], row["task"]["completed_turns"]), ("finished", 1))
        self.assertEqual(summary["model"]["provider_process_seconds_this_segment"],
                         row["process"]["provider_process_seconds"])  # one span, never wrapper + process
        self.assertEqual((len(self.model_calls()), self.submissions()), (1, []))

    def test_an_interrupt_during_a_mutating_step_keeps_the_marker_and_reads_nothing_more(self):
        self.one_round()
        self.hooks["step"] = mock.Mock(side_effect=[None, KeyboardInterrupt()])
        with self.assertRaises(KeyboardInterrupt):
            self.run_case()
        (segment,) = (self.case_dir() / "segments").iterdir()
        summary = json.loads((segment / "summary.json").read_text())
        self.assertEqual(summary["outcome"], "cancelled")
        self.assertTrue(summary["inflight_marker_retained"])
        self.assertFalse(summary["native"]["known"])
        statuses = summary["ssh"]["by_op"]["status"]["count"]
        self.assertEqual(statuses, 2)  # none after the interrupt
        with self.assertRaisesRegex(un.Refused, "reconcile"):
            self.run_case()

    def test_an_error_during_a_mutating_step_never_reports_native_work_complete(self):
        self.one_round()
        self.hooks["step"] = mock.Mock(side_effect=[None, RuntimeError("socket closed")])
        with self.assertRaisesRegex(RuntimeError, "socket closed"):
            self.run_case()
        (segment,) = (self.case_dir() / "segments").iterdir()
        summary = json.loads((segment / "summary.json").read_text())
        self.assertEqual((summary["outcome"], summary["inflight_marker_retained"]), ("error", True))
        self.assertTrue(summary["native"]["known"])
        self.assertFalse(summary["native"]["complete"])
        self.assertTrue(any("interrupted" in r for r in summary["native"]["reasons"]))
        self.assertFalse(summary["uninterrupted_prepared_loop_envelope"])

    def test_a_crash_after_submission_with_a_next_request_never_regenerates_the_old_turn(self):
        self.prepare([both(CEX)], [SP, SP], max_c_rounds=2)
        self.faults["step"] = ["ok", "after"]
        self.assertEqual(self.run_case(max_turns=2)["stop"]["reason"], "remote_step_uncertain")
        (old,) = (self.case_dir() / "turns").iterdir()
        un.reconcile(self.case_dir(), "operator checked: no remote step alive")
        summary = self.run_case(max_turns=2)
        self.assertEqual(summary["outcome"], "finished:unresolved_c_rounds_exhausted")
        rows = {r["turn"]: r for r in summary["model"]["turns"]}
        self.assertFalse(rows[old.name]["launched_this_segment"])
        (new,) = [r for r in rows.values() if r["launched_this_segment"]]
        self.assertEqual((new["round"], new["session_mode"]), (2, "resume"))
        self.assertEqual((len(self.model_calls()), len(self.submissions())), (2, 2))
        self.assertFalse(summary["native"]["complete"])


class TestTransport(unittest.TestCase):
    """The real SSH command path, through a local `sh` instead of a network hop."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name).resolve()
        self.ws = root / "work space"  # exercises quoting
        self.repo = self.ws / "repo"
        self.repo.mkdir(parents=True)
        (self.repo / "src").symlink_to(un.SRC_ROOT)
        self.loop = self.ws / "artifacts" / "loops" / "add 1"
        (self.loop / "requests").mkdir(parents=True)
        (self.loop / bc.FILE).write_text(json.dumps({
            "schema": 2, "loop": "serv_bc_loop", "job": str(self.ws / "artifacts" / "job"),
            "case_id": "serv_insn_add", "boundary": "decode", "policy": bc.DEFAULT_POLICY,
            "created_utc": "t", "rounds": [], "log": []}))
        (self.loop / "requests" / "round-1.json").write_bytes(b"exact request bytes")
        self.journal = root / "journal"
        ssh = root / "fake-ssh"
        ssh.write_text(FAKE_SSH)
        patcher = mock.patch.object(un.Remote, "SSH", (sys.executable, str(ssh)))
        patcher.start()
        self.addCleanup(patcher.stop)

    def remote(self, timeout=60):
        return un.Remote("eda-2", str(self.ws), str(self.repo), str(self.loop), self.journal, timeout)

    def test_fixed_server_operations_run_from_the_pinned_repository_and_keep_journals(self):
        remote = self.remote()
        self.assertEqual(remote.server("loop")["case_id"], "serv_insn_add")
        owner = {"case_run_id": "r1"}
        self.assertEqual(remote.server("claim", payload=json_bytes(owner)), {"claimed": True, "owner": owner})
        self.assertFalse(remote.server("claim", payload=json_bytes({"case_run_id": "r2"}))["claimed"])
        self.assertEqual(remote.server("request", round_=1, binary=True), b"exact request bytes")
        files = {"request.json": b"exact request bytes", "normalized-response.json": b"{}"}
        manifest = {"case_run_id": "r1", "turn": "round-1-" + "a" * 16,
                    "files": {n: digest(d) for n, d in files.items()}}
        payload = json_bytes({"manifest": manifest, "files": {
            n: base64.b64encode(d).decode() for n, d in files.items()}})
        staged = remote.server("stage", turn=manifest["turn"], payload=payload)
        self.assertEqual(staged["files"], manifest["files"])
        self.assertEqual(remote.server("stage", turn=manifest["turn"], payload=payload), staged)  # idempotent
        with self.assertRaises(un.RemoteFailed) as caught:  # the real controller refuses the fake job
            remote.controller("status")
        stderr = Path(caught.exception.journal + ".stderr").read_text()
        self.assertIn("SERV BC loop refused", stderr)
        command = json.loads(Path(caught.exception.journal + ".command.json").read_text())
        argv = shlex.split(command[-1])
        self.assertEqual(argv[:5], ["sh", "-c", un.CD, "civ-unattended", str(self.repo)])
        self.assertIn(f"CIV_WORKSPACE_ROOT={self.ws}", argv)
        self.assertEqual(argv[-4:], ["--loop", str(self.loop), "--workspace-root", str(self.ws)])
        names = sorted(p.name for p in self.journal.iterdir())
        self.assertIn("ssh-001-loop.result.json", names)
        self.assertEqual(len([n for n in names if n.endswith(".result.json")]), remote.sequence)

    def test_a_timeout_is_uncertain_and_keeps_its_span_and_output_files(self):
        remote = self.remote(timeout=0.5)
        with mock.patch.dict(os.environ, {"FAKE_SSH_SLEEP": "5"}), \
                self.assertRaises(un.RemoteUncertain) as caught:
            remote.controller("step")
        result = json.loads(Path(caught.exception.journal + ".result.json").read_text())
        self.assertTrue(result["timed_out"])
        self.assertGreaterEqual(result["seconds"], 0.5)
        self.assertTrue(Path(caught.exception.journal + ".stderr").exists())

    def test_only_fixed_commands_hosts_and_roots_are_accepted(self):
        with self.assertRaises(ValueError):
            un.Remote("eda-9", str(self.ws), str(self.repo), str(self.loop), self.journal, 5)
        with self.assertRaises(ValueError):
            un.Remote("eda-1", str(self.ws), str(self.repo), "/elsewhere/loop", self.journal, 5)
        with self.assertRaises(un.Refused):
            un.Remote("eda-1", str(self.ws), str(self.repo), str(self.ws / "artifacts"), self.journal, 5)
        remote = self.remote()
        for call in (lambda: remote.controller("init"), lambda: remote.server("rm")):
            with self.assertRaises(un.Refused):
                call()
        self.assertEqual(sorted(self.journal.iterdir()) if self.journal.exists() else [], [])
        for turn in ("../x", "round-1-" + "A" * 16):
            with self.assertRaises(un.Refused):
                un.server_op("digests", str(self.ws), str(self.loop), turn=turn)
        un.server_op("claim", str(self.ws), str(self.loop), payload=json_bytes({"case_run_id": "r1"}))
        bad = {"manifest": {"case_run_id": "r1", "turn": "round-1-" + "b" * 16, "files": {"id_rsa": digest(b"k")}},
               "files": {"id_rsa": "aw=="}}
        with self.assertRaises(un.Refused):
            un.server_op("stage", str(self.ws), str(self.loop), turn="round-1-" + "b" * 16,
                         payload=json_bytes(bad))
        provider = self.loop / "unattended" / "turns" / ("round-1-" + "c" * 16) / "provider"
        provider.mkdir(parents=True)
        (provider / "request.json").symlink_to(self.loop / bc.FILE)
        with self.assertRaises((un.Refused, OSError)):
            un.server_op("digests", str(self.ws), str(self.loop), turn="round-1-" + "c" * 16)


if __name__ == "__main__":
    unittest.main()
