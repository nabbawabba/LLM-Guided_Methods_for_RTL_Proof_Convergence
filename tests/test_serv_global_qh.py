"""Combined-tree Q=H round trip: the REAL serv_global.revalidate_helper reached through the
REAL serv_hierarchy_native.helper_goal / verify_modular, then serv_global.verify_certificate and the retry.

Offline: no Jasper, model or network. Native events and run directories are hand-written runner-shaped
fixtures (test_serv_global, test_serv_hierarchy, test_serv_qh_goal); nothing here is tool evidence. Only
the request/model layer is a stand-in: test_serv_global.RequestApiDouble, served as civ.serv_helper_request
while SERV's helper_goal calls the runtime revalidator (which loads the request layer itself). No runtime,
native or certificate function is stubbed. The prepared job carries real prepared.json source pins
(test_serv_qh_goal.GoalWorkspace), which the double reports as the request's source table.
"""

from contextlib import contextmanager
import json
import sys
from types import ModuleType
import unittest

from civ import generation, serv_global as sg, serv_helper
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
import test_serv_global as tg
import test_serv_qh_goal as qg

D = h.DECODE
O_RD_OP = f"{D.instance}.o_rd_op"                  # a decode port: global vocabulary, not cut-private
H = f"{O_RD_OP} == 1'b0"                           # mechanism fixture: excludes the witness (o_rd_op = 1)
OTHER = f"{O_RD_OP} != 1'b0"                       # holds on the witness: not blocked
VOCAB = [{"path": O_RD_OP, "width": 1, "msb": None, "lsb": None, "declared_range": None}]
VCD_QH = (tg.VCD.replace("$var reg 5 + opcode [4:0] $end", "$var reg 5 + opcode [4:0] $end\n$var wire 1 , o_rd_op $end")
          .replace("bx1 +\n", "bx1 +\n1,\n"))


@contextmanager
def request_layer(api):
    """TEST-ONLY: the request double as civ.serv_helper_request for the runtime's own import of it."""
    module = ModuleType(sg.REQUEST_API)
    for name in sg.REQUEST_CALLS:
        setattr(module, name, getattr(api, name))
    previous = sys.modules.get(sg.REQUEST_API)
    sys.modules[sg.REQUEST_API] = module
    try:
        yield module
    finally:
        if previous is None:
            sys.modules.pop(sg.REQUEST_API, None)
        else:
            sys.modules[sg.REQUEST_API] = previous


def braced(line):
    return line[line.index("{") + 1:line.rindex("}")]


class QhRoundTrip(tg.Base):
    WORKSPACE = qg.GoalWorkspace

    def setUp(self):
        super().setUp()
        self.api = tg.RequestApiDouble(pins=native.prepared_source_pins(self.job), vocab=VOCAB)

    def test_a_pending_global_helper_is_certified_by_its_q_proof_and_its_direct_proof_stays_pending(self):
        # BH: P0, SST, request/turn (double), native gate, direct H proof natively pending.
        self.start()
        self.sst(files={"cti-signals.vcd": VCD_QH, "cti.vcd": VCD_QH})
        report = self.gate(turn=self.model_turn((("h_a", H), ("h_b", OTHER)), signals=(O_RD_OP,)))
        self.assertEqual({i: r["eligible"] for i, r in report["rows"].items()}, {"h_a": True, "h_b": False})
        self.assertEqual(self.proof(status="time_limit")["verdict"], "pending_global")

        # Q=H goal from the real revalidator, called as SERV calls it (no api argument).
        with request_layer(self.api):
            revalidated = sg.revalidate_helper(self.job, self.root, self.out, "h_a")
            key = revalidated["helper_key"]
            binding = {"global_run_dir": str(self.out), "candidate_id": "h_a", "helper_key": key}
            goal, identity = native.helper_goal(self.job, self.root, binding)
        self.assertEqual(identity, revalidated["identity"])
        self.assertEqual((goal["helper_key"], goal["expression"], goal["binding"]), (key, H, binding))
        self.assertEqual(key, generation.digest(generation.json_bytes(identity)))
        self.assertEqual(identity["source_sha256"], native.prepared_source_pins(self.job))
        self.assertEqual(identity["context"]["job"], str(self.job.resolve()))
        direct = revalidated["direct"]
        self.assertEqual((direct["verdict"], direct["helper_key"], direct["policy"]),
                         ("pending_global", key, native.DIRECT_POLICY))

        # Q consumer proved (fixture native events), then the real modular and global certificate checks.
        q_script = native.consumer_script(self.job, D, [], goal)
        phase_dir, call = self.ws.run("consumer", q_script, qg.goal_events(goal))
        (phase_dir / "record.json").write_text(json.dumps({
            "phase": "consumer", "call": call, "boundary": "decode", "case_id": "serv_insn_add",
            "contracts": [], "gate_required": True, "goal": goal}))
        cert = sg.certificate(native.MODULAR_KIND, self.out, "h_a", key, consumer_phase=str(phase_dir))
        launches, before = len(self.runs.launches), tg.tree(self.out)
        with request_layer(self.api):
            self.assertEqual(native.verify_modular(self.job, self.root, cert), identity)
            self.assertEqual(sg.verify_certificate(self.job, self.root, cert, self.api), identity)
            again = sg.revalidate_helper(self.job, self.root, self.out, "h_a")
        self.assertEqual(again["direct"], direct)                                      # never relabelled
        self.assertEqual((len(self.runs.launches), tg.tree(self.out)), (launches, before))   # never rerun

        # Final retry of both P under the modular certificate only.
        roster = {"event": "cti_rosters", "asserts": " ".join(h.TARGETS.values()),
                  "assumes": " ".join([*h.ASSUMPTIONS, "<embedded>::civ_gh_cert_1"])}
        self.runs.queue.append((tg.connected(roster, tg.record(tg.RD, sg.P_KIND, "proven"),
                                             tg.record(tg.PC, sg.P_KIND, "time_limit")), {}))
        with request_layer(self.api):
            final = sg.retry(self.out, [cert], self.api)
        self.assertEqual(final["helpers"], [{"assume": "civ_gh_cert_1", "expression": H, "helper_key": key,
                                             "kind": native.MODULAR_KIND}])
        self.assertEqual({t: r["outcome"] for t, r in final["targets"].items()},
                         {"rd": "proved_under_certified_h", "pc": "pending"})
        self.assertFalse(final["whole_case_proved"])

        # The proved, Q-asserted and assumed properties are one property: exact bytes, no guard, same clock.
        proof = (self.out / "h-proof-h_a" / "script.tcl").read_text().splitlines()
        retry = (self.out / "retry" / "script.tcl").read_text().splitlines()
        q = q_script.decode().splitlines()
        lines = {"proof": f"assert -name civ_gh_1 {{{H}}}", "q": native.goal_lines(goal)[0],
                 "retry": f"assume -name civ_gh_cert_1 {{{H}}}"}
        self.assertEqual(lines["q"], f"set civ_goal_targets [list [assert -name civ_q_h_a {{{H}}}]]")
        load = list(serv_helper.tcl_load(self.job, native.descriptor()))
        for name, script in (("proof", proof), ("q", q), ("retry", retry)):
            with self.subTest(script=name):
                self.assertEqual(script.count(lines[name]), 1)
                self.assertEqual(braced(lines[name]), identity["expression"])
                self.assertEqual(script[:len(load)], load)                             # one clock/reset setup
                self.assertFalse(any(l.startswith(("clock ", "reset ")) or "disable iff" in l
                                     for l in script[len(load):]))


class QhRoutes(tg.Base):
    """The opt-in forced development and short-budget trigger control routes through the real runtime."""

    WORKSPACE = qg.GoalWorkspace

    def setUp(self):
        super().setUp()
        self.api = tg.RequestApiDouble(pins=native.prepared_source_pins(self.job), vocab=VOCAB)

    def through_gate(self):
        self.start()
        self.sst(files={"cti-signals.vcd": VCD_QH, "cti.vcd": VCD_QH})
        self.gate(turn=self.model_turn((("h_a", H), ("h_b", OTHER)), signals=(O_RD_OP,)))

    def short_proof(self, seconds, status):
        roster = {"event": "cti_rosters", "asserts": " ".join([*h.TARGETS.values(), "<embedded>::civ_gh_1"]),
                  "assumes": " ".join(h.ASSUMPTIONS)}
        events = [tg.sh.SERV_CONTEXT, tg.sh.roster("connected"), tg.sh.policy("consumer", seconds), roster,
                  tg.record("civ_gh_1", sg.PROOF_KIND, status)]
        self.runs.queue.append((events, {}))
        return sg.h_proof(self.out, "h_a", self.api, proof_seconds=seconds)

    def q_certificate(self, binding):
        with request_layer(self.api):
            goal, identity = native.helper_goal(self.job, self.root, binding)
        phase_dir, call = self.ws.run("consumer", native.consumer_script(self.job, D, [], goal), qg.goal_events(goal))
        (phase_dir / "record.json").write_text(json.dumps({
            "phase": "consumer", "call": call, "boundary": "decode", "case_id": "serv_insn_add",
            "contracts": [], "gate_required": True, "goal": goal}))
        return {"kind": native.MODULAR_KIND, "helper_key": binding["helper_key"], "binding": binding,
                "consumer_phase": str(phase_dir)}, identity

    def retry(self, certificates):
        roster = {"event": "cti_rosters", "asserts": " ".join(h.TARGETS.values()),
                  "assumes": " ".join([*h.ASSUMPTIONS, "<embedded>::civ_gh_cert_1"])}
        self.runs.queue.append((tg.connected(roster, tg.record(tg.RD, sg.P_KIND, "time_limit"),
                                             tg.record(tg.PC, sg.P_KIND, "time_limit")), {}))
        with request_layer(self.api):
            return sg.retry(self.out, certificates, self.api)

    def test_forced_development_certifies_a_directly_proved_helper_and_labels_the_retry(self):
        self.through_gate()
        self.assertEqual(self.proof(status="proven")["verdict"], "proved_global")
        with request_layer(self.api):
            key = sg.revalidate_helper(self.job, self.root, self.out, "h_a")["helper_key"]
            natural = {"global_run_dir": str(self.out), "candidate_id": "h_a", "helper_key": key}
            with self.assertRaises(native.GoalIneligible):
                native.helper_goal(self.job, self.root, natural)
        cert, identity = self.q_certificate(dict(natural, route=native.FORCED_ROUTE))
        with request_layer(self.api):
            self.assertEqual(sg.verify_certificate(self.job, self.root, cert, self.api), identity)
            with self.assertRaises(native.Refused):
                sg.verify_certificate(self.job, self.root, dict(cert, binding=natural), self.api)
        final = self.retry([cert])
        self.assertEqual(final["route"], native.FORCED_ROUTE)
        self.assertEqual(final["certificates"][0]["binding"]["route"], native.FORCED_ROUTE)
        self.assertEqual(final["helpers"][0]["kind"], native.MODULAR_KIND)

    def test_short_budget_pending_helper_enters_q_eq_h_only_under_its_label(self):
        self.through_gate()
        default = sg.proof_script(self.job, {"assert": "civ_gh_1", "expression": H})
        self.assertEqual(sg.proof_script(self.job, {"assert": "civ_gh_1", "expression": H}, 60), default)
        state = self.short_proof(20, "time_limit")
        self.assertEqual((state["verdict"], state["route"], state["policy"]),
                         ("pending_global", sg.SHORT_H_ROUTE, dict(sg.POLICY, prove_seconds=20)))
        stage = self.out / "h-proof-h_a"
        self.assertIn("set_prove_time_limit 20s", (stage / "script.tcl").read_text())
        self.assertEqual(json.loads((stage / "call.json").read_text())["prove_limit_seconds"], 20)
        self.assertEqual(self.runs.launches[-1][1:], (sg.POLICY["watchdog_seconds"], sg.POLICY["engine_jobs"]))
        with request_layer(self.api):
            revalidated = sg.revalidate_helper(self.job, self.root, self.out, "h_a")
            self.assertEqual(revalidated["direct"]["route"], sg.SHORT_H_ROUTE)
            natural = {"global_run_dir": str(self.out), "candidate_id": "h_a", "helper_key": revalidated["helper_key"]}
            for bad in (natural, dict(natural, route=native.FORCED_ROUTE)):
                with self.subTest(bad=bad):
                    with self.assertRaises(native.GoalIneligible):
                        native.helper_goal(self.job, self.root, bad)
        cert, identity = self.q_certificate(dict(natural, route=sg.SHORT_H_ROUTE))
        with request_layer(self.api):
            self.assertEqual(sg.verify_certificate(self.job, self.root, cert, self.api), identity)
        final = self.retry([cert])
        self.assertEqual(final["route"], sg.SHORT_H_ROUTE)
        self.assertIn("set_prove_time_limit 60s", (self.out / "retry" / "script.tcl").read_text())
        self.assertNotIn("set_prove_time_limit 20s", (self.out / "retry" / "script.tcl").read_text())

    def test_short_budget_direct_proof_labels_its_default_retry(self):
        self.through_gate()
        self.assertEqual(self.short_proof(15, "proven")["verdict"], "proved_global")
        final = self.retry([])
        self.assertEqual(final["route"], sg.SHORT_H_ROUTE)
        self.assertEqual(final["certificates"][0]["route"], sg.SHORT_H_ROUTE)

    def test_default_direct_proof_and_retry_carry_no_route(self):
        self.through_gate()
        state = self.proof(status="proven")
        self.assertNotIn("route", state)
        self.assertEqual(state["policy"], sg.POLICY)
        final = self.retry([])
        self.assertNotIn("route", final)
        self.assertNotIn("route", final["certificates"][0])

    def test_bad_proof_seconds_refused_before_any_launch(self):
        for bad in (0, 61, 120, -5, True, 20.0):
            with self.subTest(bad=bad):
                with self.assertRaises(sg.GlobalRefused):
                    sg.h_proof(self.out, "h_a", self.api, proof_seconds=bad)
        self.assertEqual(self.runs.launches, [])

    def test_forged_direct_route_refused(self):
        self.through_gate()
        self.proof(status="proven")
        with request_layer(self.api):
            key = sg.revalidate_helper(self.job, self.root, self.out, "h_a")["helper_key"]
            forged = sg.certificate("direct_global", self.out, "h_a", key, route=sg.SHORT_H_ROUTE)
            with self.assertRaises(sg.GlobalRefused):
                sg.verify_certificate(self.job, self.root, forged, self.api)


if __name__ == "__main__":
    unittest.main()
