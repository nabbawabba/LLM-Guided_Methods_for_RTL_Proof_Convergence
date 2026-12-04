"""Offline composition tests for the integrated M2 controls (integration105). No Jasper, model or network.

The opt-in global options (`init --helper-objective strengthen`, `init --sst-depth k`), the labelled Q=H
routes (`h-proof --proof-seconds N` + `--trigger-control-short-h-budget`, `--forced-development`) and the
`rf_ram` boundary are exercised together through the real serv_global and serv_hierarchy_native code.
Native events, exports and run directories are the hand-written runner-shaped fixtures of
test_serv_global, test_serv_qh_goal, test_sst_depth and test_rf_ram_boundary; the extra SST frames are
TEST-ONLY plumbing, not a native trace. Only the request/model layer is the test double.
"""

import contextlib
import io
import json
import unittest

from civ import blocking as blk
from civ import serv_global as sg
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
import test_rf_ram_boundary as rf
import test_serv_global as tg
import test_serv_global_qh as qht
import test_serv_hierarchy as sh
import test_serv_qh_goal as qg
import test_sst_depth as tsd

D, R = h.DECODE, h.RF_RAM
EXTRA3 = "#20\n1!\n#25\n0!\n#30\n"                   # TEST-ONLY: one more frame (three in all)
VCD_QH4 = qht.VCD_QH[:-len("#20\n")] + tsd.EXTRA
O_RDATA = f"{R.instance}.o_rdata"                   # an rf_ram port: global vocabulary, in Q=H scope
H_RF, OTHER_RF = f"{O_RDATA} == 2'b00", f"{O_RDATA} != 2'b00"      # the witness has o_rdata = 2'b01
VOCAB_RF = [{"path": O_RDATA, "width": 2, "msb": 1, "lsb": 0, "declared_range": "[1:0]"}]
VCD_RF = (tg.VCD.replace("$var reg 2 * memory[1] [1:0] $end", "$var reg 2 * memory[1] [1:0] $end\n"
                         "$var wire 2 , o_rdata [1:0] $end").replace("b10 *\n", "b10 *\nb01 ,\n"))
VCD_RF3 = VCD_RF[:-len("#20\n")] + EXTRA3


def quiet_main(argv, api):
    with contextlib.redirect_stdout(io.StringIO()):
        return sg.main(argv, api=api)


def ram_goal_events(goal):
    """TEST-ONLY rf_ram consumer evidence (test_rf_ram_boundary shape) with the Q goal natively proved."""
    name = h.goal_property(goal)
    return [sh.SERV_CONTEXT, *sh.cut_events(R),
            {"event": "h_query", "id": "module", "status": "ok", "raw": "serv_rf_ram:(width=2)"},
            {"event": "h_query", "id": "clk_equiv", "status": "ok", "raw": "clock wrapper.clock"},
            *({"event": "h_connected_parameter", "name": n, "value": v}
              for n, v in (("csr_regs", "4"), ("depth", "576"), ("width", "2"))),
            *rf.ram_init_events(), {"event": "h_assumes", "assumes": " ".join(h.ASSUMPTIONS)},
            sh.policy("consumer", 60), {"event": "h_goal", "properties": name},
            sh.result_event(name, "abstract_consumer", "proven")]


class Composed(tg.Base):
    WORKSPACE = qg.GoalWorkspace
    q_certificate = qht.QhRoutes.q_certificate
    retry = qht.QhRoutes.retry

    def init_cli(self, depth, objective="strengthen"):
        code = quiet_main(["init", "--job", str(self.job), "--workspace-root", str(self.root), "--out", str(self.out),
                           "--helper-objective", objective, "--sst-depth", str(depth)], self.api)
        self.assertEqual(code, 0)
        record = sg.flow_record(self.out)
        self.assertEqual((record["helper_objective"], record["sst_depth"]), (objective, depth))
        self.runs.queue.append((tg.connected(tg.record(tg.RD, sg.P_KIND, "proven"),
                                             tg.record(tg.PC, sg.P_KIND, "time_limit")), {}))
        sg.p0(self.out, self.api)

    def deep_gate(self, depth, vcd, candidates, signals):
        self.runs.queue.append((tg.connected(*tsd.sst_events(depth)), {"cti-signals.vcd": vcd, "cti.vcd": vcd}))
        self.assertEqual(sg.sst(self.out, self.api)["trace"]["declared_prefix_frames"], depth - 1)
        self.assertIn(f"-sst {depth} ", (self.out / "sst" / "script.tcl").read_text())
        bundle = sg.bundle(self.out, self.api)
        self.assertEqual((bundle["helper_objective"], bundle["sst_depth"], bundle["cti"]["prefix_frames"]),
                         ("strengthen", depth, depth - 1))
        report = self.gate(turn=self.model_turn(candidates, signals=signals))
        self.assertEqual({i: r["eligible"] for i, r in report["rows"].items()}, {"h_a": True, "h_b": False})
        lines = (self.out / "gate" / "script.tcl").read_text().splitlines()
        h1 = next(l for l in lines if l.startswith(f"cover -name {blk.COVER_PREFIX}GH_H1 "))
        frames = h1.split("{", 1)[1].rsplit("}", 1)[0].split(" ##1 ")
        self.assertEqual([f"({candidates[0][1]})" in f for f in frames], [True] * (depth - 1) + [False])

    def test_strengthen_depth4_short_budget_trigger_control_on_decode(self):
        self.api = tg.RequestApiDouble(pins=native.prepared_source_pins(self.job), vocab=qht.VOCAB)
        self.init_cli(4)
        self.deep_gate(4, VCD_QH4, (("h_a", qht.H), ("h_b", qht.OTHER)), (qht.O_RD_OP,))
        roster = {"event": "cti_rosters", "asserts": " ".join([*h.TARGETS.values(), "<embedded>::civ_gh_1"]),
                  "assumes": " ".join(h.ASSUMPTIONS)}
        self.runs.queue.append(([tg.sh.SERV_CONTEXT, tg.sh.roster("connected"), tg.sh.policy("consumer", 20),
                                 roster, tg.record("civ_gh_1", sg.PROOF_KIND, "time_limit")], {}))
        self.assertEqual(quiet_main(["h-proof", "--out", str(self.out), "--candidate", "h_a",
                                     "--proof-seconds", "20"], self.api), 0)
        self.assertIn("set_prove_time_limit 20s", (self.out / "h-proof-h_a" / "script.tcl").read_text())
        self.assertIn("set_prove_time_limit 60s", (self.out / "sst" / "script.tcl").read_text())
        with qht.request_layer(self.api):
            revalidated = sg.revalidate_helper(self.job, self.root, self.out, "h_a")
            direct = revalidated["direct"]
            self.assertEqual((direct["verdict"], direct["route"], direct["policy"]["prove_seconds"]),
                             ("pending_global", sg.SHORT_H_ROUTE, 20))
            natural = {"global_run_dir": str(self.out), "candidate_id": "h_a", "helper_key": revalidated["helper_key"]}
            for bad in (natural, dict(natural, route=native.FORCED_ROUTE)):
                with self.subTest(bad=bad), self.assertRaises(native.GoalIneligible):
                    native.helper_goal(self.job, self.root, bad)
        cert, identity = self.q_certificate(dict(natural, route=sg.SHORT_H_ROUTE))
        self.assertEqual(identity["expression"], qht.H)
        with qht.request_layer(self.api):
            self.assertEqual(sg.verify_certificate(self.job, self.root, cert, self.api), identity)
        final = self.retry([cert])
        self.assertEqual((final["route"], final["helpers"][0]["kind"]), (sg.SHORT_H_ROUTE, native.MODULAR_KIND))
        retry_script = (self.out / "retry" / "script.tcl").read_text()
        self.assertIn("set_prove_time_limit 60s", retry_script)
        self.assertNotIn("set_prove_time_limit 20s", retry_script)

    def test_strengthen_depth3_forced_development_on_rf_ram(self):
        sh.edit_json(self.job / "job.json", lambda d: d.update(boundary="rf_ram"))
        self.assertIs(native.boundary_of(self.job), R)
        self.api = tg.RequestApiDouble(pins=native.prepared_source_pins(self.job), vocab=VOCAB_RF)
        self.init_cli(3)
        self.deep_gate(3, VCD_RF3, (("h_a", H_RF), ("h_b", OTHER_RF)), (O_RDATA,))
        state = self.proof(status="proven")
        self.assertEqual((state["verdict"], state["policy"]), ("proved_global", sg.POLICY))
        self.assertNotIn("route", state)
        with qht.request_layer(self.api):
            key = sg.revalidate_helper(self.job, self.root, self.out, "h_a")["helper_key"]
            natural = {"global_run_dir": str(self.out), "candidate_id": "h_a", "helper_key": key}
            with self.assertRaises(native.GoalIneligible):
                native.helper_goal(self.job, self.root, natural)
            forced = dict(natural, route=native.FORCED_ROUTE)
            goal, identity = native.helper_goal(self.job, self.root, forced)
        self.assertEqual((goal["route"], goal["binding"], goal["expression"]), (native.FORCED_ROUTE, forced, H_RF))
        script = native.consumer_script(self.job, R, [], goal)
        self.assertEqual(script.decode().splitlines().count(native.goal_lines(goal)[0]), 1)
        phase_dir, call = self.ws.run("consumer", script, ram_goal_events(goal))
        (phase_dir / "record.json").write_text(json.dumps({
            "phase": "consumer", "call": call, "boundary": "rf_ram", "case_id": "serv_insn_add",
            "contracts": [], "gate_required": True, "goal": goal}))
        cert = {"kind": native.MODULAR_KIND, "helper_key": key, "binding": forced, "consumer_phase": str(phase_dir)}
        with qht.request_layer(self.api):
            self.assertEqual(native.verify_modular(self.job, self.root, cert), identity)
            self.assertEqual(sg.verify_certificate(self.job, self.root, cert, self.api), identity)
            with self.assertRaises(native.Refused):
                sg.verify_certificate(self.job, self.root, dict(cert, binding=natural), self.api)
        final = self.retry([cert])
        self.assertEqual((final["route"], final["helpers"][0]["expression"]), (native.FORCED_ROUTE, H_RF))

    def test_forced_route_on_rf_ram_still_refuses_a_ram_private_helper(self):
        sh.edit_json(self.job / "job.json", lambda d: d.update(boundary="rf_ram"))
        ident = qg.identity(self.ws, expression=f"{R.instance}.regzero == 1'b0")
        with qg.runtime(qg.revalidator(ident, {"verdict": "proved_global"})):
            with self.assertRaises(native.GoalIneligible) as caught:
                native.helper_goal(self.job, self.root, qg.binding(ident, route=native.FORCED_ROUTE))
        self.assertEqual(caught.exception.outcome, "unresolved_h_scope")


if __name__ == "__main__":
    unittest.main()
