"""Offline tests for the opt-in M1 mode of the unattended coordinator (`--arm M1`).

Real pieces, as in test_unattended: this module's coordinator and server operations, the measured
Claude provider and adapter in their own subprocess, the turn-evidence reader and the accounting
recorder. Fakes: the Claude CLI (test_unattended's replaying executable), the SSH hop (in process)
and the controller: `FakeController` is a TEST-ONLY scripted stand-in for the SERV M1 controller CLI
(status/step, the documented awaiting_response shapes and declared-provider flags). It is not
serv_bc_loop and decides nothing; the real controller's C/H choice is SERV's and is tested there.
"""

import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

from civ import generation
from civ import unattended as un
from civ.generation import digest
import test_unattended as tu

HELPER = {"id": "h_a", "expression": "o_rd_op == 1'b0", "signals": ["o_rd_op"],
          "rationale": "test fixture, not model output"}
M1_POLICY = {"max_h_batches": 1, "max_helpers": 2, "h_after_c_rounds": 1, "label": "development_pilot"}


def helper_request(n, max_candidates=2):
    """A helper-task request in GenerationRequest shape, distinct per call."""
    context = {k: {} for k in ("sources", "environment", "clock", "reset")}
    context.update(trace={"call": n}, target={"choice": "pc"})
    return generation.GenerationRequest.create(instructions="x", context=context, max_candidates=max_candidates,
                                               task=generation.HELPER_CANDIDATES).payload


class FakeController:
    """TEST-ONLY scripted controller CLI over a fixed list of awaiting requests, then `finished`."""

    def __init__(self, loop):
        self.loop, self.path = loop, loop / "fake-controller.json"

    def state(self):
        return json.loads(self.path.read_text())

    def current(self):
        state = self.state()
        return state["script"][state["index"]] if state["index"] < len(state["script"]) else None

    def status(self, state):
        data = json.loads((self.loop / "loop.json").read_text())
        base = {"job": data["job"], "policy": data["policy"]}
        if state["index"] >= len(state["script"]):
            return dict(base, status="finished", outcome="test_finished")
        a = state["script"][state["index"]]
        return dict(base, status="awaiting_response", kind=a["kind"], round=a["round"], request_path=a["path"],
                    request_sha256=a["sha"], **{a.get("who_key", un.KINDS[a["kind"]]["who"]): "rd"})

    def main(self, argv):
        action, args = argv[0], dict(zip(argv[1::2], argv[2::2]))
        state = self.state()
        if action == "step" and "--response" in args:
            a = state["script"][state["index"]]
            if args["--request-sha256"] != a["sha"] or not Path(args["--response"]).is_file():
                return 1
            state["submissions"].append({"kind": a["kind"], "round": a["round"],
                                         "declared": {k: v for k, v in args.items() if k.startswith("--declared")}})
            state["index"] += 1
            self.path.write_text(json.dumps(state))
        print(json.dumps(self.status(state)))
        return 0


class FakeM1Server(un.Remote):
    """The real Remote's argv, executed in process; the controller is the scripted fake."""

    def __init__(self, controller, faults, hooks, argvs, *args):
        super().__init__(*args)
        self.controller_fake, self.faults, self.hooks, self.argvs = controller, faults, hooks, argvs

    def call(self, argv, payload=None, accepted_codes=(0,), op="ssh"):
        prefix = ["sh", "-c", un.CD, "civ-unattended", str(self.repository), "env",
                  f"PYTHONPATH={self.repository}/src", f"CIV_WORKSPACE_ROOT={self.workspace}",
                  "python3", "-B", "-m"]
        assert argv[:len(prefix)] == prefix, argv
        module, args = argv[len(prefix)], argv[len(prefix) + 1:]
        self.argvs.append((module, list(args)))
        fault = self.faults[op].pop(0) if self.faults.get(op) else "ok"
        if op in self.hooks:
            self.hooks[op]()
        if fault == "fail":
            raise un.RemoteFailed(f"{op} failed")
        started = time.monotonic()
        main = {"civ.unattended": un.main, "civ.serv_bc_loop": self.controller_fake.main}[module]
        code, out, err = tu.in_process(main, args, payload)
        self.spans.append({"op": op, "seconds": time.monotonic() - started, "returncode": code,
                           "timed_out": False, "journal": None})
        if code not in accepted_codes:
            raise un.RemoteFailed(f"{op} exited {code}: {err}")
        return out


class M1Base(tu.Base):
    def prepare(self, script, max_c_rounds=2, m1=M1_POLICY):
        """script: (kind, round[, request bytes[, status key for the target]])."""
        requests = self.loop / "requests"
        requests.mkdir(parents=True)
        data = {"loop": "serv_bc_loop", "job": "/test/job", "case_id": "serv_insn_add", "boundary": "decode",
                "policy": {"max_c_rounds": max_c_rounds}, "created_utc": "2026-11-24T00:00:00Z",
                "rounds": [], "log": []}
        if m1 is not None:
            data["m1"] = m1
        (self.loop / "loop.json").write_text(json.dumps(data))
        actions = []
        for n, entry in enumerate(script):
            kind, r = entry[0], entry[1]
            raw = entry[2] if len(entry) > 2 else (tu.request_bytes(n) if kind == "contract" else helper_request(n))
            path = requests / un.KINDS[kind]["request"].format(r=r)
            path.write_bytes(raw)
            action = {"kind": kind, "round": r, "path": str(path), "sha": digest(raw)}
            if len(entry) > 3:
                action["who_key"] = entry[3]
            actions.append(action)
        self.controller = FakeController(self.loop)
        self.controller.path.write_text(json.dumps({"script": actions, "index": 0, "submissions": []}))
        self.argvs = []
        self.hooks["request"] = self.answer_by_kind   # the fake Claude CLI answers the current request's task

    def answer_by_kind(self):
        current = self.controller.current()
        candidate = HELPER if current and current["kind"] == "helper" else tu.CANDIDATE
        (self.claude.parent / "candidate.json").write_text(json.dumps(candidate))

    def run_case(self, case="case", **changes):
        changes = dict({"arm": "M1", "max_turns": 3}, **changes)
        return un.run(self.options(case, **changes),
                      lambda *args: FakeM1Server(self.controller, self.faults, self.hooks, self.argvs, *args))

    def turns(self, case="case"):
        return sorted(p.name for p in (self.case_dir(case) / "turns").iterdir())

    def launch_argv(self, name, case="case"):
        return json.loads((self.case_dir(case) / "turns" / name / "result.json").read_text())["argv"]


class M1Route(M1Base):
    def test_c_then_h_then_c_runs_in_one_session_with_kind_bound_turns(self):
        self.prepare([("contract", 1), ("helper", 2), ("contract", 3)])
        summary = self.run_case()
        self.assertEqual(summary["outcome"], "finished:test_finished")
        config = json.loads((self.case_dir() / "case.json").read_text())
        self.assertEqual((config["kind"], config["bound"]["arm"], config["loop_identity"]["m1"]),
                         ("unattended_serv_m1_case", "M1", M1_POLICY))
        for name in ("serv_cti.py", "serv_helper_request.py", "serv_guards.py", "serv_bc_loop.py"):
            self.assertIn(name, config["remote_sources"])
        calls = self.model_calls()
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0][calls[0].index("--session-id") + 1], config["session_id"])
        self.assertTrue(all(c[c.index("--resume") + 1] == config["session_id"] for c in calls[1:]))
        names = self.turns()
        self.assertEqual([n.split("-")[0] + "-" + n.split("-")[1] for n in names], ["helper-2", "round-1", "round-3"])
        for name in names:
            argv = self.launch_argv(name)
            kind = "helper" if name.startswith("helper-") else "contract"
            self.assertEqual((argv[argv.index("--arm") + 1], argv[argv.index("--purpose") + 1]),
                             ("M1", un.KINDS[kind]["purpose"]))
            reservation = json.loads((self.case_dir() / "turns" / name / "reservation.json").read_text())
            self.assertEqual(reservation["kind"], kind)
            manifest = json.loads((self.loop / "unattended" / "turns" / name / "manifest.json").read_text())
            self.assertEqual(manifest["kind"], kind)
        declared = {"--declared-model": tu.MODEL_5_5, "--declared-effort": "high",
                    "--declared-session": config["session_id"]}
        self.assertEqual([(s["kind"], s["declared"]) for s in self.controller.state()["submissions"]],
                         [("contract", {}), ("helper", declared), ("contract", {})])
        requests = [a for m, a in self.argvs if m == "civ.unattended" and a[1] == "request"]
        self.assertEqual([a[a.index("--kind") + 1] for a in requests], ["contract", "helper", "contract"])
        fingerprint = next(a for m, a in self.argvs if m == "civ.unattended" and a[1] == "fingerprint")
        self.assertEqual(fingerprint[fingerprint.index("--arm") + 1], "M1")
        model = summary["model"]["by_kind"]
        self.assertEqual({k: (v["launched_this_segment"], v["verified_this_segment"], v["cap"])
                          for k, v in model.items()}, {"contract": (2, 2, 2), "helper": (1, 1, 1)})
        self.assertEqual((summary["arm"], summary["controller_m1"]), ("M1", M1_POLICY))

    def test_a_four_round_loop_allows_four_contract_turns_and_one_helper_turn(self):
        self.prepare([("contract", 1), ("contract", 2), ("helper", 3), ("contract", 4), ("contract", 5)],
                     max_c_rounds=4)
        summary = self.run_case(max_turns=5)
        self.assertEqual(summary["outcome"], "finished:test_finished")
        self.assertEqual([s["kind"] for s in self.controller.state()["submissions"]],
                         ["contract", "contract", "helper", "contract", "contract"])
        self.assertEqual({k: (v["launched_this_segment"], v["cap"]) for k, v in summary["model"]["by_kind"].items()},
                         {"contract": (4, 4), "helper": (1, 1)})
        self.assertEqual(len(self.model_calls()), 5)

    def test_the_helper_turn_never_becomes_an_extra_contract_turn(self):
        self.prepare([("contract", r) for r in range(1, 6)], max_c_rounds=4)   # a fifth C request
        summary = self.run_case(max_turns=5)
        self.assertEqual((summary["stop"]["reason"], summary["stop"]["kind"], summary["stop"]["max_turns"]),
                         ("turn_budget_exhausted", "contract", 4))
        self.assertEqual((len(self.model_calls()), len(self.turns())), (4, 4))

    def test_a_contract_and_a_helper_request_in_the_same_round_never_share_a_reservation(self):
        self.prepare([("helper", 1), ("contract", 1)])
        summary = self.run_case(max_turns=2)
        self.assertEqual(summary["outcome"], "finished:test_finished")
        names = self.turns()
        self.assertEqual([n[:8] for n in names], ["helper-1", "round-1-"])
        self.assertTrue(all(row["verified"] for row in summary["model"]["turns"]))


class M1Refusals(M1Base):
    def test_each_kind_has_its_own_cap_and_no_extra_contract_turn_is_reserved(self):
        self.prepare([("helper", 1), ("helper", 2)])
        summary = self.run_case()
        self.assertEqual((summary["stop"]["reason"], summary["stop"]["kind"]), ("turn_budget_exhausted", "helper"))
        self.assertEqual((len(self.model_calls()), len(self.turns())), (1, 1))
        self.prepare_again([("contract", 1), ("contract", 2)], max_c_rounds=1)
        summary = self.run_case("case-c", max_turns=2)
        self.assertEqual((summary["stop"]["reason"], summary["stop"]["kind"]), ("turn_budget_exhausted", "contract"))
        self.assertEqual(len(self.turns("case-c")), 1)
        for case, turns in (("case-d", 3), ("case-d4", 4), ("case-d5", 5)):   # 1 C round + 1 H batch = 2
            with self.subTest(turns=turns), self.assertRaisesRegex(un.Refused, "per-kind bounds"):
                self.run_case(case, max_turns=turns)
        with self.assertRaisesRegex(un.Refused, "max_turns must be 1..5"):
            self.run_case("case-e", max_turns=6)

    def prepare_again(self, script, **kwargs):
        for path in self.loop.rglob("*"):
            if path.is_file():
                path.unlink()
        for path in sorted(self.loop.rglob("*"), reverse=True):
            path.rmdir()
        self.prepare(script, **kwargs)

    def test_a_request_whose_task_is_not_its_kind_is_refused_before_any_paid_call(self):
        cases = {"helper bytes as a contract": [("contract", 1, helper_request(0))],
                 "contract bytes as a helper": [("helper", 1, tu.request_bytes(0))]}
        for n, (name, script) in enumerate(cases.items()):
            with self.subTest(name=name):
                self.prepare_again(script) if n else self.prepare(script)
                summary = self.run_case(f"case-{n}")
                self.assertEqual(summary["stop"]["reason"], "request_kind_mismatch")
                self.assertFalse((self.case_dir(f"case-{n}") / "turns").exists())
        self.assertEqual(self.model_calls(), [])

    def test_a_helper_request_over_the_helper_bound_or_on_a_wrong_path_is_refused(self):
        self.prepare([("helper", 1, helper_request(0, max_candidates=3))])
        self.assertEqual(self.run_case()["stop"]["reason"], "helper_request_over_bound")
        self.prepare_again([("helper", 1, helper_request(0), "driver")])         # a helper names its target
        self.assertEqual(self.run_case("case-2")["stop"]["reason"], "controller_request_unrecognized")
        self.prepare_again([("helper", 5)])                                        # beyond 2 C + 1 H + 1 rounds
        self.assertEqual(self.run_case("case-3")["stop"]["reason"], "controller_request_unrecognized")
        self.assertEqual(self.model_calls(), [])

    def test_local_and_server_prompt_and_schema_sources_must_agree_before_any_paid_turn(self):
        real = un.file_sources
        for n, (name, side) in enumerate((("claude_provider.py", "local"), ("claude_provider.py", "server"),
                                          ("generation.py", "local"), ("generation.py", "server"))):
            with self.subTest(name=name, side=side):
                names = un.LOCAL_SOURCES if side == "local" else un.M1_REMOTE_SOURCES

                def one_sided(root, listed, name=name, names=names):
                    out = real(root, listed)
                    return dict(out, **{name: "0" * 64}) if listed is names else out

                self.prepare_again([("helper", 1)]) if n else self.prepare([("helper", 1)])
                with mock.patch.object(un, "file_sources", one_sided):
                    with self.assertRaisesRegex(un.Refused, f"Local and server \\['{name}'\\] differ"):
                        self.run_case(f"drift-{n}")
                self.assertFalse((self.case_dir(f"drift-{n}") / "case.json").exists())
                self.assertFalse((self.case_dir(f"drift-{n}") / "turns").exists())
                self.assertFalse((self.loop / "unattended").exists())               # no ownership claimed
        self.assertEqual(self.model_calls(), [])
        # The fixtures' local and in-process server sources are the same tree, so they agree (as deployed).
        self.assertEqual(self.run_case("agree")["outcome"], "finished:test_finished")

    def test_the_arm_and_the_loop_must_agree_and_never_fall_back(self):
        self.prepare([("contract", 1)])
        with self.assertRaisesRegex(un.Refused, "needs --arm M1"):
            un.run(self.options("bc", max_turns=1),
                   lambda *args: FakeM1Server(self.controller, self.faults, self.hooks, self.argvs, *args))
        self.prepare_again([("contract", 1)], m1=None)
        with self.assertRaisesRegex(un.Refused, "not an M1 loop"):
            self.run_case("m1")
        self.prepare_again([("contract", 1)], m1=dict(M1_POLICY, max_helpers=3))
        with self.assertRaisesRegex(un.Refused, "not an M1 loop"):
            self.run_case("m1-wide")


class M1Resume(M1Base):
    def test_a_staged_helper_turn_is_reused_never_relaunched_and_a_tampered_one_stops(self):
        self.prepare([("helper", 1)])
        self.faults["stage"] = ["fail"]
        self.assertEqual(self.run_case()["stop"]["reason"], "upload_failed")
        self.assertEqual(len(self.model_calls()), 1)
        (name,) = self.turns()
        reservation = self.case_dir() / "turns" / name / "reservation.json"
        original = reservation.read_bytes()
        record = json.loads(original)
        reservation.write_text(json.dumps(dict(record, kind="contract")))
        self.assertEqual(self.run_case()["stop"]["reason"], "turn_unverified")
        reservation.write_bytes(original)
        summary = self.run_case()
        self.assertEqual(summary["outcome"], "finished:test_finished")
        self.assertEqual(len(self.model_calls()), 1)                               # no regeneration, ever
        self.assertEqual(self.controller.state()["submissions"][0]["declared"]["--declared-effort"], "high")

    def test_a_changed_m1_policy_source_or_arm_refuses_the_case(self):
        self.prepare([("contract", 1), ("helper", 2)])
        self.faults["stage"] = ["fail"]
        self.run_case()
        with self.assertRaisesRegex(un.Refused, "bound to other"):
            self.run_case(arm="BC", max_turns=2)
        data = json.loads((self.loop / "loop.json").read_text())
        (self.loop / "loop.json").write_text(json.dumps(dict(data, m1=dict(M1_POLICY, label="other"))))
        with self.assertRaisesRegex(un.Refused, "identity or pinned server sources changed"):
            self.run_case()
        (self.loop / "loop.json").write_text(json.dumps(data))
        with mock.patch.object(un, "M1_REMOTE_SOURCES", un.M1_REMOTE_SOURCES[:-1]):
            with self.assertRaisesRegex(un.Refused, "identity or pinned server sources changed"):
                self.run_case()


class BCUnchanged(unittest.TestCase):
    """BC argv and source-list bytes; the full BC behaviour is test_unattended, unchanged."""

    def test_bc_server_calls_carry_no_m1_arguments_and_keep_their_source_list(self):
        seen = []

        class Capture(un.Remote):
            def call(self, argv, payload=None, accepted_codes=(0,), op="ssh"):
                seen.append(argv)
                return b"{}"

        journal = tempfile.TemporaryDirectory()
        self.addCleanup(journal.cleanup)
        remote = Capture("eda-1", "/w", "/w/repo", "/w/artifacts/loop", Path(journal.name), 1)
        remote.server("fingerprint")
        remote.server("request", round_=1, binary=True)
        self.assertFalse(any("--kind" in a or "--arm" in a for a in seen))
        self.assertEqual(un.REMOTE_SOURCES, ("unattended.py", "serv_bc_loop.py", "serv_hierarchy.py",
                                             "serv_hierarchy_native.py", "serv_hierarchy_request.py", "blocking.py",
                                             "generation.py", "runner.py", "gate.py"))
        self.assertEqual(un.M1_REMOTE_SOURCES[:len(un.REMOTE_SOURCES)], un.REMOTE_SOURCES)
        self.assertNotIn("arm", un.bound_options(dict(self.options(), arm="BC")))
        self.assertEqual(un.bound_options(dict(self.options(), arm="M1", max_turns=3))["arm"], "M1")
        # Ceilings only; each case must also fit its loop's own caps (turn_caps, checked in run).
        self.assertEqual((un.BC_MAX_TURNS, un.M1_MAX_C_TURNS, un.M1_MAX_TURNS), (10, 4, 5))
        self.assertEqual(un.bound_options(dict(self.options(), max_turns=4))["max_turns"], 4)
        self.assertEqual(un.bound_options(dict(self.options(), arm="M1", max_turns=5))["max_turns"], 5)
        for arm, turns in (("BC", 11), ("M1", 6), ("BC", 0), ("M1", True)):
            with self.subTest(arm=arm, turns=turns), self.assertRaisesRegex(un.Refused, "max_turns must be"):
                un.bound_options(dict(self.options(), arm=arm, max_turns=turns))
        for policy in ({"max_c_rounds": 11}, {"max_c_rounds": "4"}):
            with self.subTest(policy=policy), self.assertRaisesRegex(un.Refused, "C budget"):
                un.turn_caps({}, {"policy": policy})
        self.assertEqual(un.turn_caps({"arm": "M1"}, {"policy": {"max_c_rounds": 4}, "m1": M1_POLICY}),
                         {"contract": 4, "helper": 1})

    def options(self):
        return {"host": "eda-1", "workspace": "/w", "repository": "/w/repo", "loop": "/w/artifacts/l",
                "case_id": "c", "model": tu.MODEL_5_5, "effort": "high", "claude": "claude", "model_timeout": 30.0,
                "ssh_timeout": 60.0, "max_turns": 1, "execution_class": "development_control"}


if __name__ == "__main__":
    unittest.main()
