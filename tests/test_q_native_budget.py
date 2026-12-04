"""Offline tests of the opt-in first Q=H consumer limit (serv_hierarchy_native + serv_bc_loop).

No Jasper, no model: runner-shaped fixtures (test_serv_hierarchy.Workspace) and the TEST-ONLY runtime double of
test_serv_qh_goal. The limit is a per-phase record field; the shared BUDGETS table must never change.
"""

import copy
import json
from pathlib import Path
import unittest
from unittest import mock

from civ import serv_bc_loop as bc
from civ import serv_hierarchy_native as native
from civ import runner
from civ.generation import digest, json_bytes
import test_serv_bc_loop as tl
import test_serv_hierarchy as sh
import test_serv_qh_goal as qg

D = qg.D
BASE = copy.deepcopy(native.BUDGETS)


def limit_lines(script):
    return [line for line in script.decode().split("\n") if line.startswith("set_prove_time_limit")]


class Bounds(unittest.TestCase):
    def tearDown(self):
        self.assertEqual(native.BUDGETS, BASE)                  # never mutated, by any test

    def test_accepted_and_refused_values(self):
        for ok in (61, 120, 300):
            self.assertEqual(native.check_query_seconds(ok), ok)
        for bad in (60, 0, -1, 301, 900, True, 61.0, "120", None):
            with self.subTest(bad=bad), self.assertRaises(native.Refused):
                native.check_query_seconds(bad)

    def test_phase_budget_is_a_copy(self):
        self.assertIs(native.consumer_budget(), native.BUDGETS["consumer"])
        b = native.consumer_budget(300)
        self.assertEqual(b, {"engine_jobs": 2, "limits": {"consumer": 300}, "watchdog_seconds": 390})
        b["limits"]["consumer"] = 1
        self.assertEqual(native.BUDGETS["consumer"]["limits"]["consumer"], 60)


class Phase(qg.GoalCase):
    def tearDown(self):
        self.assertEqual(native.BUDGETS, BASE)

    def q_run(self, goal, script_seconds=None, record_seconds=None, policy_seconds=60, watchdog=150,
              contracts=(), status="proven"):
        script = native.consumer_script(self.ws.job, D, [], goal, seconds=script_seconds)
        events = qg.goal_events(goal, status)
        events = [sh.policy("consumer", policy_seconds) if e.get("event") == "proof_policy" else e for e in events]
        phase_dir, call = self.ws.run("consumer", script, events)
        manifest = Path(call["run_dir"]) / "manifest.json"
        m = json.loads(manifest.read_text())
        m["watchdog_seconds"] = watchdog
        manifest.write_text(json.dumps(m))
        record = {"phase": "consumer", "call": call, "boundary": "decode", "case_id": "serv_insn_add",
                  "contracts": list(contracts), "gate_required": True, "goal": goal}
        if record_seconds is not None:
            record[native.QUERY_SECONDS_KEY] = record_seconds
        (phase_dir / "record.json").write_text(json.dumps(record))
        return phase_dir

    def revalidate(self, phase_dir):
        with qg.runtime(qg.revalidator(self.ident)):
            return native.revalidate_consumer(self.ws.job, phase_dir, self.ws.workspace)

    def cert(self, phase_dir):
        return {"kind": native.MODULAR_KIND, "helper_key": digest(json_bytes(self.ident)),
                "binding": qg.binding(self.ident), "consumer_phase": str(phase_dir)}

    def test_default_script_and_only_the_limit_line_moves(self):
        goal, _ = self.goal()
        default = native.consumer_script(self.ws.job, D, [], goal)
        self.assertEqual(default, native.consumer_script(self.ws.job, D, [], goal, seconds=None))
        self.assertEqual(limit_lines(default), ["set_prove_time_limit 60s"])
        long = native.consumer_script(self.ws.job, D, [], goal, seconds=300)
        diff = [(a, b) for a, b in zip(default.decode().split("\n"), long.decode().split("\n")) if a != b]
        self.assertEqual(diff, [("set_prove_time_limit 60s", "set_prove_time_limit 300s")])
        self.assertEqual(native.consumer_script(self.ws.job, D, []), native.consumer_script(self.ws.job, D, [], None))
        for kwargs in ({"goal": None}, {"goal": goal, "contracts": [{"assume": "c"}]},
                       {"goal": goal, "local": [{"assume": "l"}]}):
            with self.subTest(kwargs=list(kwargs)), self.assertRaises(native.Refused):
                native.consumer_script(self.ws.job, D, kwargs.get("contracts", []), kwargs["goal"],
                                       kwargs.get("local", ()), seconds=300)

    def test_old_default_phase_still_validates_and_certifies(self):
        goal, _ = self.goal()
        phase = self.q_run(goal)
        evidence = self.revalidate(phase)
        self.assertTrue(evidence["cut_valid"])
        self.assertEqual(evidence["targets"][goal["name"]]["verdict"], "proved")
        with qg.runtime(qg.revalidator(self.ident)):
            self.assertEqual(native.verify_modular(self.ws.job, self.ws.workspace, self.cert(phase)), self.ident)

    def test_persisted_300s_phase_validates_and_certifies(self):
        goal, _ = self.goal()
        phase = self.q_run(goal, 300, 300, policy_seconds=300, watchdog=390)
        evidence = self.revalidate(phase)
        self.assertTrue(evidence["cut_valid"], evidence["problems"])
        with qg.runtime(qg.revalidator(self.ident)):
            self.assertEqual(native.verify_modular(self.ws.job, self.ws.workspace, self.cert(phase)), self.ident)

    def test_a_60s_phase_never_validates_as_300s_and_back(self):
        goal, _ = self.goal()
        refused = {
            "record 300, script and run 60": self.q_run(goal, None, 300),
            "record absent, script and run 300": self.q_run(goal, 300, None, policy_seconds=300, watchdog=390),
            "record and script 300, manifest watchdog 150": self.q_run(goal, 300, 300, policy_seconds=300),
            "record and run 60 but record says 60 explicitly": self.q_run(goal, None, 60),
        }
        for name, phase in refused.items():
            with self.subTest(name), self.assertRaises(native.Refused):
                self.revalidate(phase)
        # script, manifest and record agree on 300 s, but the native readback says 60 s: no attribution
        phase = self.q_run(goal, 300, 300, policy_seconds=60, watchdog=390)
        evidence = self.revalidate(phase)
        self.assertFalse(evidence["cut_valid"])
        self.assertIn("300 s budget", " ".join(evidence["problems"]))
        with qg.runtime(qg.revalidator(self.ident)), self.assertRaises(native.Refused):
            native.verify_modular(self.ws.job, self.ws.workspace, self.cert(phase))

    def test_record_field_outside_a_first_q_consumer_refused(self):
        goal, _ = self.goal()
        with self.assertRaises(native.Refused):
            native.record_query_seconds({native.QUERY_SECONDS_KEY: 300}, None, [])
        with self.assertRaises(native.Refused):
            native.record_query_seconds({native.QUERY_SECONDS_KEY: 300}, goal, [{"assume": "c"}])
        self.assertIsNone(native.record_query_seconds({}, goal, []))

    def test_launch_binds_runner_watchdog_script_and_record(self):
        goal, _ = self.goal()
        seen = {}

        def fake_run(path, label, timeout, jobs, workspace_root, queue_timeout):
            script = Path(path).read_bytes()
            seen.update(timeout=timeout, jobs=jobs, limits=limit_lines(script))
            events = [sh.policy("consumer", 300) if e.get("event") == "proof_policy" else e
                      for e in qg.goal_events(goal)]
            run_id = "run-launch"
            run_dir = Path(workspace_root) / "artifacts" / "runs" / run_id
            run_dir.mkdir(parents=True)
            (run_dir / "manifest.json").write_text(json.dumps({
                "run_id": run_id, "label": label, "script": str(Path(path).resolve()),
                "script_sha256": native.digest(script), "engine_jobs": jobs, "watchdog_seconds": timeout}))
            result = {"run_id": run_id, "run_dir": str(run_dir), "outcome": "completed", "returncode": 0,
                      "error": None, "events": events, "sources_changed": False, "artifact_errors": [],
                      "retained_slot": None, "elapsed_seconds": 1.0}
            (run_dir / "result.json").write_text(json.dumps(result))
            sh.Workspace.write_events(run_dir, events)
            (run_dir / "helper-native.json").write_text(json.dumps({"version": "2024.12"}))
            return result

        with qg.runtime(qg.revalidator(self.ident)), mock.patch.object(runner, "run", fake_run):
            directory, record = native.consumer(self.ws.job, self.ws.workspace, [], require_gate=True,
                                                goal_binding=qg.binding(self.ident), prove_seconds=300)
            again = native.revalidate_consumer(self.ws.job, directory, self.ws.workspace)
        self.assertEqual(seen, {"timeout": 390, "jobs": 2, "limits": ["set_prove_time_limit 300s"]})
        self.assertEqual(record[native.QUERY_SECONDS_KEY], 300)
        self.assertEqual(record["call"]["prove_limits_seconds"], {"consumer": 300})
        self.assertEqual(record["call"]["watchdog_seconds"], 390)
        self.assertTrue(record["cut_valid"] and again["cut_valid"])

    def test_refused_before_any_call(self):
        with mock.patch.object(runner, "run", side_effect=AssertionError("no native call")):
            for kwargs in ({"prove_seconds": 300},                                      # no goal
                           {"prove_seconds": 60, "goal_binding": qg.binding(self.ident)},
                           {"prove_seconds": 300, "goal_binding": qg.binding(self.ident), "certified": ["/p"]}):
                with self.subTest(kwargs=sorted(kwargs)), self.assertRaises(native.Refused):
                    native.consumer(self.ws.job, self.ws.workspace, kwargs.pop("certified", []),
                                    require_gate=True, **kwargs)


GOAL = {"global_run_dir": "/abs/global-run", "candidate_id": "h_a", "helper_key": "k" * 64}


class GoalOps(tl.FakeOps):
    def goal_eligibility(self, job, ws, binding):
        return None

    def consumer(self, job, ws, certified, goal=None, local=None, prove_seconds=None):
        self.calls.append(("consumer", list(certified), prove_seconds))
        record = {"contracts": [], "gate_required": True, "goal": {"binding": goal}}
        if prove_seconds is not None:
            record[native.QUERY_SECONDS_KEY] = prove_seconds
        return self._phase("consumer", record, targets=self.consumers.pop(0)), {}

    def revalidate_consumer(self, job, phase, ws):
        out = super().revalidate_consumer(job, phase, ws)
        return dict(out, goal={"binding": GOAL, "helper_key": GOAL["helper_key"], "name": "q_h_a"})


class LoopPin(tl.LoopCase):
    def test_init_validation_and_default_state(self):
        ops = GoalOps(self.root, [], [])
        for kwargs in ({"goal_query_seconds": 300}, {"goal": GOAL, "goal_query_seconds": 60},
                       {"goal": GOAL, "goal_query_seconds": 301}, {"goal": GOAL, "goal_query_seconds": True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(bc.LoopRefused):
                bc.Loop(self.root / f"loop-{len(ops.calls)}-{kwargs.get('goal_query_seconds')}", ops).init(
                    ops.job, **kwargs)
        plain = bc.Loop(self.root / "plain", ops).init(ops.job, GOAL)
        self.assertNotIn(bc.GOAL_QUERY_KEY, plain)

    def test_first_consumer_only_gets_the_limit_and_the_phase_keeps_it(self):
        ops = GoalOps(self.root, [{"q_h_a": "pending"}], [])
        loop = bc.Loop(self.root / "loop", ops)
        loop.init(ops.job, GOAL, goal_query_seconds=300)
        done = loop.step()
        self.assertEqual(done["outcome"], "unresolved_no_usable_cex")
        self.assertEqual([c for c in ops.calls if c[0] == "consumer"], [("consumer", [], 300)])
        self.assertEqual(loop.first_query_seconds(1, []), None)
        self.assertEqual(loop.first_query_seconds(0, ["/c"]), None)
        # tamper: the retained round-1 phase no longer carries the loop's pinned limit
        phase = Path(loop.data["rounds"][0]["consumer"])
        record = json.loads((phase / "record.json").read_text())
        del record[native.QUERY_SECONDS_KEY]
        (phase / "record.json").write_text(json.dumps(record))
        with self.assertRaises(bc.LoopRefused):
            bc.Loop(self.root / "loop", ops).status()

    def test_cli_flag(self):
        ops = GoalOps(self.root, [], [])
        args = ["init", "--loop", str(self.root / "cli"), "--job", str(ops.job), "--goal-run-dir", "/abs/global-run",
                "--goal-candidate", "h_a", "--goal-key", "k" * 64, "--goal-query-seconds", "240"]
        with mock.patch("sys.stdout"):
            bc.main(args, ops=ops)
        self.assertEqual(json.loads((self.root / "cli" / bc.FILE).read_text())[bc.GOAL_QUERY_KEY], 240)


if __name__ == "__main__":
    unittest.main()
