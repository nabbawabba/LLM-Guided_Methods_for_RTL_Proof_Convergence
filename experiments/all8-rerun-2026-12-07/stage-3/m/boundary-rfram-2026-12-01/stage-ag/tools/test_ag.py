#!/usr/bin/env python3
"""Stage AG unit tests (zero model, zero Jasper, no ssh): the controller rule on a fake cell and fake clock, the final's
argv split, the extension audit program, the attribution re-compile, and the two waiter fixes on a fake remote.

  python3 -B stage-ag/tools/test_ag.py
"""
import importlib.util
import json
from pathlib import Path, PurePosixPath
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
L = HERE.parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ag_g = load("ag_g_under_test", HERE / "ag_g.py")
bg = load("bgcl8g_under_test", HERE / "server" / "bgcl8g.py")
aa = load("ag_attrib_under_test", HERE / "server" / "ag_attrib.py")


class Stop(Exception):
    def __init__(self, outcome, **details):
        super().__init__(outcome)
        self.outcome, self.details = outcome, details


class FakeLC:
    CellStop = Stop
    MODEL, EFFORT, MAX_H = "claude-opus-5-5", "high", 2


class FakeB2:
    GUARD = {"retry": 75.0, "child_setup": 20.0, "child_model_min": 60.0, "child_after_model": 120.0, "proof": 60.0}


class FakeMG:
    CHILD_DEPTH = 3

    class MGCell:
        pass


class Base:
    """What AGMixin needs from the stock cell: shared / paired record the call; a fake clock."""

    def __init__(self, left=1000.0):
        self.left, self.t = left, 0.0
        self.record = {"b2": {"batch1": None, "retry": None, "child": None}, "stages": {}, "portable": {"init": {},
                                                                                                       "direct": {}}}
        self.calls, self.r, self.target, self.parent_set = [], PurePosixPath("/S/cell"), "rd", []
        self.case_session, self.session = "case-sess", "case-sess"

    def now(self):
        return self.t

    def save(self):
        pass

    def fits(self, need):
        return self.left >= need

    def prefinal_left(self):
        return self.left

    def shared(self, final_set, reason):
        self.calls.append(("shared", list(final_set), reason))

    def paired(self, run, eligible, common, pending):
        self.calls.append(("paired", run))

    def branch_args(self, name, chosen, extra):
        return ["stock", name] + list(chosen)


class Cell(ag_g.AGMixin, Base):
    AG = {"lc": FakeLC, "b2": FakeB2, "mg": FakeMG, "fb": None, "rp": None}

    def __init__(self, script, retries=None, left=1000.0, cost=0.0):
        Base.__init__(self, left)
        self.ag_init()
        self.script, self.retries, self.cost, self.ran = list(script), dict(retries or {}), cost, []
        self.fp, self.case_key = "/S", "serv_insn_add"

    def ag_batch(self, n, parent, basis):
        out = self.script.pop(0)
        self.ran.append((n, parent.name, basis))
        info = {"batch": n, "run": f"batch{n}", "parent": parent.name, "basis": basis, "outcome": out[0],
                "certified": list(out[1]), "productive": bool(out[1]), "requested": out[0] != "repeated_cti"}
        self.record["ag"]["batches"].append(info)
        self.left -= self.cost
        return info

    def ag_retry(self, label, run, row):
        row["retry"] = {"status": "finished", "label": label}
        self.ag_retry_runs.append([label, run])
        return self.retries.get(label, "pending")


def b1(outcome, certified=()):
    return {"outcome": outcome, "candidates": ["h_a", "h_b"], "certified": list(certified), "eligible": [],
            "pending": [], "end_t": 100.0}


class RuleTest(unittest.TestCase):
    def test_plan(self):
        P = ag_g.plan
        for o in ("empty_batch", "no_admitted_helper", "no_blocked_helper", "no_proved_helper", "model_turn_failed"):
            self.assertEqual(P(f"no_certified_first_batch:{o}"), ("p0", 2))
        for o in ("no_usable_cti", "pre_final_budget_exhausted"):
            self.assertIsNone(P(f"no_certified_first_batch:{o}"))
        for o in ("certified", "empty_batch", "no_admitted_helper", "no_proved_helper", "model_turn_failed"):
            self.assertEqual(P(f"no_naturally_pending_h:child_{o}"), ("child", 3))
        for o in ("skipped_time", "skipped_time:model", "no_usable_cti:proved", "stage_refused:child-gate"):
            self.assertIsNone(P(f"no_naturally_pending_h:child_{o}"))
        for r in ("no_child:retry_proved_under_certified_h", "no_child:skipped_time", "target_not_pending:proved",
                  "h_window_not_beyond_60s:root", "fallback_after_first_batch_gate_refusal", None):
            self.assertIsNone(P(r))
        self.assertIsNone(P("no_naturally_pending_h:child_certified", cap=2))     # cap 2 is the stock rule

    def test_cti_identity(self):
        a = {"verdict": "cti", "target": "rd", "trace": {"length": 3}, "operand_frames": [[1, 2], [3, 4]]}
        self.assertEqual(ag_g.cti_identity(a), ag_g.cti_identity(json.loads(json.dumps(a))))
        self.assertNotEqual(ag_g.cti_identity(a), ag_g.cti_identity(dict(a, operand_frames=[[1, 2], [3, 5]])))
        self.assertNotEqual(ag_g.cti_identity(a), ag_g.cti_identity(dict(a, trace={"length": 4})))
        self.assertIsNone(ag_g.cti_identity(dict(a, verdict="cti_unusable")))
        self.assertIsNone(ag_g.cti_identity(None))

    def test_level_args(self):
        f = ag_g.level_args
        self.assertEqual(f(["h_r"], ["h_c"], [("batch3", ["h_3"]), ("batch4", ["h_4", "h_5"])],
                           ["h_r", "h_c", "h_3", "h_4", "h_5"]),
                         ["--expect", "h_r", "--expect-child", "h_c", "--ag-batch", "batch3:h_3",
                          "--ag-batch", "batch4:h_4", "--ag-batch", "batch4:h_5"])
        self.assertEqual(f([], [], [("batch2", ["h_2"])], ["h_2"]), ["--expect-none", "--ag-batch", "batch2:h_2"])
        with self.assertRaises(ValueError):
            f(["h_r"], [], [("batch3", ["h_3"])], ["h_3", "h_r"])
        with self.assertRaises(ValueError):
            f([], ["h_c"], [], ["h_c"])

    def test_split_argv(self):
        rest, lv = bg.split_argv(["run", "--expect", "h_a", "--ag-batch", "batch3:h_b", "--ag-batch", "batch3:h_c",
                                  "--ag-batch", "batch4:h_d", "--remaining", "9"])
        self.assertEqual(rest, ["run", "--expect", "h_a", "--remaining", "9"])
        self.assertEqual(lv, [("batch3", ["h_b", "h_c"]), ("batch4", ["h_d"])])
        self.assertEqual(bg.split_argv(["run", "--expect-none"]), (["run", "--expect-none"], []))
        for bad in (["--ag-batch"], ["--ag-batch", "child:h_a"], ["--ag-batch", "batch3:x"],
                    ["--ag-batch", "batch3:h_a", "--ag-batch", "batch4:h_b", "--ag-batch", "batch3:h_c"]):
            with self.assertRaises(SystemExit):
                bg.split_argv(bad)

    def test_audit_program(self):
        fc_here = L.parent / "report-evaluation-2026-11-30" / "combined-width" / "acceptance" / "bundle" / "frozen" / \
            "matched-serv-2026-11-29" / "frozen-m2"
        prog = ag_g.audit_program((fc_here / "audit_cell.py").read_bytes(), ag_g.AUDIT_TAIL.read_bytes()).decode()
        self.assertEqual(prog.count('if __name__ == "__main__":'), 1)
        self.assertIn("def ag_audit(cell, runs):", prog)
        self.assertIn("def audit(cell):", prog)
        self.assertNotIn("print(json.dumps(audit(sys.argv[1])", prog)
        compile(prog, "<agaudit>", "exec")
        with self.assertRaises(ValueError):
            ag_g.audit_program(b"x = 1\n", b"")


class LoopTest(unittest.TestCase):
    def run_cell(self, cell, reason, final_set):
        cell.shared(final_set, reason)
        return cell.calls[-1]

    def test_p0_unproductive_then_repeated_cti(self):
        c = Cell([("no_proved_helper", []), ("repeated_cti", [])])
        c.record["b2"]["batch1"] = b1("no_proved_helper")
        call = self.run_cell(c, "no_certified_first_batch:no_proved_helper", [])
        self.assertEqual(c.ran, [(2, "root", "p0"), (3, "root", "p0")])     # unproductive: same parent, P0 basis
        self.assertEqual(call, ("shared", [], "ag:repeated_cti"))
        self.assertEqual(c.record["ag"]["end"]["reason"], "repeated_cti")
        self.assertEqual([b["batch"] for b in c.record["ag"]["batches"]], [1, 2, 3])

    def test_child_chain_to_cap(self):
        c = Cell([("certified", ["h_3"]), ("certified", ["h_4"])])
        c.parent_set = ["h_r"]
        c.record["b2"].update(batch1=b1("certified", ["h_r"]), child=b1("certified", ["h_c"]))
        call = self.run_cell(c, "no_naturally_pending_h:child_certified", ["h_r", "h_c"])
        self.assertEqual(c.ran, [(3, "child", "retry"), (4, "batch3", "retry")])
        self.assertEqual(call[1], ["h_r", "h_c", "h_3", "h_4"])
        self.assertEqual(c.record["ag"]["end"]["reason"], "cap_reached")
        self.assertEqual(c.ag_retry_runs, [["child-retry", "child"], ["ag3-retry", "batch3"]])  # none at the cap
        self.assertEqual(c.branch_args("shared", call[1], []),
                         ["--ws", "/S", "--case", "serv_insn_add", "--server-cell", PurePosixPath("/S/cell"),
                          "--driving", "rd", "--branch", "shared", "--expect", "h_r", "--expect-child", "h_c",
                          "--ag-batch", "batch3:h_3", "--ag-batch", "batch4:h_4"])

    def test_unproductive_child_keeps_root_basis(self):
        c = Cell([("empty_batch", []), ("certified", ["h_4"])])
        c.parent_set = ["h_r"]
        c.record["b2"].update(batch1=b1("certified", ["h_r"]), child=b1("empty_batch"))
        call = self.run_cell(c, "no_naturally_pending_h:child_empty_batch", ["h_r"])
        self.assertEqual(c.ran, [(3, "root", "retry"), (4, "root", "retry")])
        self.assertEqual(call[1], ["h_r", "h_4"])
        self.assertEqual(c.ag_retry_runs, [])                                 # child unproductive; batch 4 at the cap
        self.assertEqual(c.branch_args("shared", call[1], [])[-4:], ["--expect", "h_r", "--ag-batch", "batch4:h_4"])

    def test_retry_proves_target(self):
        c = Cell([("certified", ["h_3"])], retries={"ag3-retry": "proved_under_certified_h"})
        c.parent_set = ["h_r"]
        c.record["b2"].update(batch1=b1("certified", ["h_r"]), child=b1("no_proved_helper"))
        call = self.run_cell(c, "no_naturally_pending_h:child_no_proved_helper", ["h_r"])
        self.assertEqual(call, ("shared", ["h_r", "h_3"], "ag:batch3_retry:proved_under_certified_h"))

    def test_child_retry_proves_target(self):
        c = Cell([], retries={"child-retry": "proved_under_certified_h"})
        c.parent_set = ["h_r"]
        c.record["b2"].update(batch1=b1("certified", ["h_r"]), child=b1("certified", ["h_c"]))
        call = self.run_cell(c, "no_naturally_pending_h:child_certified", ["h_r", "h_c"])
        self.assertEqual(c.ran, [])
        self.assertEqual(call, ("shared", ["h_r", "h_c"], "ag:child_retry:proved_under_certified_h"))
        self.assertEqual(c.record["ag"]["batches"][-1]["retry"]["label"], "child-retry")

    def test_window(self):
        c = Cell([("no_proved_helper", [])] * 3, left=450.0, cost=200.0)
        c.record["b2"]["batch1"] = b1("empty_batch")
        call = self.run_cell(c, "no_certified_first_batch:empty_batch", [])
        self.assertEqual([r[0] for r in c.ran], [2, 3])                      # 450 -> 250 -> 50 < 200
        self.assertEqual(c.record["ag"]["end"]["reason"], "window")
        self.assertEqual(call[2], "ag:window")

    def test_stop_outcomes_end_learning(self):
        for out in ("no_usable_cti:proved", "skipped_time:model", "stage_refused:ag2-gate"):
            c = Cell([(out, [])])
            c.record["b2"]["batch1"] = b1("empty_batch")
            self.run_cell(c, "no_certified_first_batch:empty_batch", [])
            self.assertEqual(c.record["ag"]["end"]["reason"], f"batch2:{out}")

    def test_stock_reasons_untouched(self):
        for reason in ("no_child:retry_proved_under_certified_h", "target_not_pending:proved",
                       "no_naturally_pending_h:child_skipped_time"):
            c = Cell([])
            c.record["b2"]["batch1"] = b1("certified", ["h_r"])
            call = self.run_cell(c, reason, ["h_r"])
            self.assertEqual(call, ("shared", ["h_r"], reason))              # the stock reason and set, no batch
            self.assertEqual(c.ran, [])
            self.assertEqual(c.branch_args("shared", ["h_r"], []), ["stock", "shared", "h_r"])

    def test_fork_untouched(self):
        c = Cell([])
        c.record["b2"]["batch1"] = b1("no_proved_helper")
        c.paired("root", ["h_a"], [], ["h_a"])
        self.assertEqual(c.calls, [("paired", "root")])
        self.assertEqual(c.record["ag"]["end"]["reason"], "stock_fork:root")
        c.shared([], "h_window_not_beyond_60s:root")                        # MGCell's no-window path, not routed
        self.assertEqual(c.calls[-1], ("shared", [], "h_window_not_beyond_60s:root"))

    def test_finalize_summary(self):
        c = Cell([("no_proved_helper", []), ("certified", ["h_3"]), ("no_proved_helper", [])],
                 retries={"ag3-retry": "pending"})
        c.record["b2"]["batch1"] = b1("no_proved_helper")
        Base.finalize = lambda self: None
        try:
            self.run_cell(c, "no_certified_first_batch:no_proved_helper", [])
            c.finalize()
        finally:
            del Base.finalize
        s = c.record["ag"]["summary"]
        self.assertEqual((s["started"], s["requested"], s["productive"]), (4, 4, 1))
        self.assertEqual(s["certified_per_batch"], [[1, "root", []], [2, "batch2", []], [3, "batch3", ["h_3"]],
                                                    [4, "batch4", []]])


class Leaf(Base):
    """The stock stage below AGMixin.stage: records init args, answers an SST payload."""

    def stage(self, label, module, args, timeout, stage_dir=None):
        self.steps.append(label)
        self.record["stages"][label] = {}
        if label.endswith("-init"):
            self.init_args = [str(a) for a in args]
            return {"out": "x", "h_proof_jobs": 8, "consumer_jobs": getattr(self, "flow_consumer", 8)}
        self.record["stages"][label] = {"call": {"engine_jobs": getattr(self, "width", 8), "clean": True}}
        return dict(self.sst)


class StepCell(ag_g.AGMixin, Leaf):
    AG = {"lc": FakeLC, "b2": FakeB2, "mg": FakeMG, "fb": None, "rp": None}

    def __init__(self, sst):
        Leaf.__init__(self)
        self.ag_init()
        self.sst, self.steps, self.jobs, self.h_jobs = sst, [], 8, 8
        self.fp, self.a = "/S", type("A", (), {"native_ssh_timeout": 600, "model_timeout": 300.0})()
        self.local = Path("/nonexistent-local")

    def fetch(self, *a):
        raise AssertionError("request fetched")


class BatchStepTest(unittest.TestCase):
    """ag_batch on a fake stage: init flags; the repeated-CTI check happens before any request or model turn."""
    SST = {"verdict": "cti", "target": "rd", "trace": {"length": 3}, "operand_frames": [[1]], "run_id": "r"}

    def test_repeated_cti_before_request(self):
        c = StepCell(self.SST)
        c.ag_prev = ag_g.cti_identity(self.SST)
        info = c.ag_batch(3, PurePosixPath("/S/cell/child"), "retry")
        self.assertEqual(info["outcome"], "repeated_cti")
        self.assertTrue(info["repeated_cti_check"]["same"])
        self.assertFalse(info["requested"])
        self.assertEqual(c.steps, ["ag3-init", "ag3-sst"])
        self.assertEqual(c.init_args[c.init_args.index("--parent") + 1], "/S/cell/child")
        self.assertEqual(c.init_args[-10:], ["--h-batch-cap", "4", "--batch", "3", "--sst-depth", "3",
                                             "--h-proof-jobs", "8", "--consumer-jobs", "8"])
        self.assertEqual(c.record["portable"]["init"]["ag3-init"], {"out": "x", "h_proof_jobs": 8, "consumer_jobs": 8})
        self.assertEqual(c.record["ag"]["widths"], {"ag3-sst": 8})

    def test_new_cti_goes_on(self):
        c = StepCell(self.SST)
        c.ag_prev = ag_g.cti_identity(dict(self.SST, operand_frames=[[2]]))
        with self.assertRaises(AssertionError):
            c.ag_batch(3, PurePosixPath("/S/cell/child"), "retry")
        self.assertEqual(c.ag_prev, ag_g.cti_identity(self.SST))
        self.assertEqual(c.steps, ["ag3-init", "ag3-sst", "ag3-bundle", "ag3-request"])

    def test_wrong_target_and_no_cti(self):
        c = StepCell(dict(self.SST, target="pc"))
        with self.assertRaises(Stop):
            c.ag_batch(3, PurePosixPath("/S/cell/child"), "retry")
        c = StepCell(dict(self.SST, verdict="proved"))
        self.assertEqual(c.ag_batch(3, PurePosixPath("/S/cell/root"), "p0")["outcome"], "no_usable_cti:proved")

    def test_width_binding(self):
        c = StepCell(self.SST)
        c.jobs = 2
        with self.assertRaises(Stop):
            c.ag_batch(3, PurePosixPath("/S/cell/child"), "retry")


class AttribTest(unittest.TestCase):
    def test_extend(self):
        path = L.parent / "report-evaluation-2026-11-30" / "combined-width" / "server" / "cw_attrib.py"
        cw = load("cw_attrib_copy", path)
        aa.extend(cw)
        self.assertEqual(cw.classify("batch3/h-proof-h_x/script.tcl"), cw.SCREEN)
        self.assertEqual(cw.classify("child/h-proof-h_x/script.tcl"), cw.SCREEN)
        self.assertEqual(cw.classify("batch3/retry/script.tcl"), cw.OTHER)
        self.assertEqual(cw.classify("batch3/sst/script.tcl"), cw.OTHER)
        self.assertEqual(cw.classify("cfinal-bh/solve/script.tcl"), cw.FINAL)
        self.assertEqual(cw.classify("final-shared/solve/script.tcl"), cw.FINAL)
        with tempfile.TemporaryDirectory() as t:                            # the re-compiled loop scans batch dirs
            for d in ("root", "batch2", "batch3", "batchx", "final-shared"):
                (Path(t) / d).mkdir()
            names = eval(aa.LOOP_AG[len("for name in "):-1], {"cell": Path(t), "AG_BATCH": aa.BATCH, "sorted": sorted,
                                                              "tuple": tuple})
            self.assertEqual(names, ("root", "child", "batch2", "batch3"))


class WaiterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.con = load("ag_con_under_test", HERE / "ag_con.py")
        cls.con.bind()

    def waiter(self, loads, visible=True, bh="eda-2"):
        con = self.con
        calls = []

        def remote(host, cmd, stdin=None, timeout=300):
            calls.append((host, cmd))
            if cmd.startswith("cat /proc/loadavg"):
                return {"stdout": f"{loads[host]} 1 1 1/1 1\n96\n", "returncode": 0}
            if "@@visible" in cmd:
                return {"stdout": "@@visible 1.0 1.5\n" if visible else "@@not_visible 1 61\n", "returncode": 0}
            raise AssertionError(cmd)
        clock = {"t": 0.0}
        w = con.Waiter2AG("add", 6, "eda-3", clock=lambda: clock["t"],
                          sleep=lambda s: clock.__setitem__("t", clock["t"] + s), remote=remote)
        w.bh_host = lambda: bh
        w.rec_dir = Path(tempfile.mkdtemp())
        w.final_dir_seen = "final-shared"
        return w, calls, clock

    def test_load_ok_no_switch(self):
        w, calls, _ = self.waiter({"eda-3": 10.0})
        p = w.remote_load()
        self.assertEqual((p["problems"], w.host, w.guard["switched_to"]), ([], "eda-3", None))

    def test_switch_to_least_loaded_passing_host_not_bh(self):
        w, calls, _ = self.waiter({"eda-1": 30.0, "eda-2": 1.0, "eda-3": 40.0, "eda-4": 20.0})
        p = w.remote_load()
        self.assertEqual((w.host, w.guard["switched_to"], p["problems"]), ("eda-4", "eda-4", []))
        self.assertNotIn("eda-2", {h for h, c in calls})                    # the BH host is never probed
        self.assertTrue(any(h == "eda-4" and "@@visible" in c for h, c in calls))

    def test_bounded_wait_then_refusal(self):
        w, calls, clock = self.waiter({"eda-1": 50.0, "eda-3": 40.0, "eda-4": 60.0})
        p = w.remote_load()
        self.assertTrue(p["problems"])
        self.assertEqual(w.host, "eda-3")
        self.assertLessEqual(clock["t"], self.con.LOAD_WAIT)
        self.assertGreaterEqual(clock["t"], self.con.LOAD_WAIT - self.con.LOAD_STEP)

    def test_switch_needs_visibility(self):
        w, calls, clock = self.waiter({"eda-1": 50.0, "eda-3": 40.0, "eda-4": 1.0}, visible=False)
        p = w.remote_load()
        self.assertTrue(p["problems"])
        self.assertEqual(w.host, "eda-3")

    def test_wait_and_launch_hook(self):
        src = self.con.WAIT_AND_LAUNCH.__stage_u_retag__["source"]
        self.assertEqual(src.count(self.con.HOOK), 1)
        self.assertNotIn("lists no direct_global certificate", src)

    def test_contract_only_final(self):
        con = self.con
        w, calls, clock = self.waiter({"eda-3": 1.0})
        w.g0, clock["t"] = 0.0, 1400.0
        sent = []

        def run_final(host, cmd, stdin=None, timeout=300):
            sent.append((host, cmd))
            return {"stdout": "", "stderr": "", "returncode": 0, "timed_out": False, "seconds": 1.0}
        w.remote = run_final
        w.global_state = lambda: ({}, True)
        orig = (con.rp_con.fl.classify_final, con.rp_con.credit, con.rp_con.prefix_credit, con.rp_con.final_credit)
        con.rp_con.fl.classify_final = lambda span, out: ({"seconds": 375}, "completed")
        con.rp_con.credit = lambda *a: {"rd": {}, "pc": {}}
        con.rp_con.prefix_credit = con.rp_con.final_credit = lambda *a: {}
        try:
            rec = {}
            w.contract_only_final(rec, {"certificates": []}, {"certificates": [{"kind": "direct_long", "assume": "x"}]},
                                  "final-shared", 1390.0, {"limit": 375, "offset": 1400.0}, {}, {}, {}, [], {})
        finally:
            (con.rp_con.fl.classify_final, con.rp_con.credit, con.rp_con.prefix_credit,
             con.rp_con.final_credit) = orig
        cmd = sent[0][1]
        self.assertNotIn("--imports-spec", cmd)
        self.assertTrue(cmd.endswith(" --offset 1400.0"))
        self.assertIn("--seconds 375 --final cut --jobs 8", cmd)
        self.assertIn("ag-c-add-6", cmd)
        self.assertTrue(rec["imports"]["contract_only"] and rec["final"]["contract_only"])
        self.assertEqual(rec["imports"]["not_imported"], [{"assume": "x", "candidate_id": None, "kind": "direct_long"}])
        rec["final"]["launched"] = True
        out, problems = self.fake_audit(rec, [con.OFFSET_PROBLEM])
        self.assertEqual(problems, [])
        self.assertIn("contract_only_accepted", out)
        out, problems = self.fake_audit(rec, [con.OFFSET_PROBLEM, "other"])
        self.assertEqual(problems, ["other"])
        rec2 = json.loads(json.dumps(rec))
        rec2["imports"]["contract_only"] = False
        _, problems = self.fake_audit(rec2, [con.OFFSET_PROBLEM])
        self.assertEqual(problems, [con.OFFSET_PROBLEM])                    # only a contract-only record

    def fake_audit(self, rec, problems):
        con = self.con
        saved = con.AUDIT_RECORD
        con.AUDIT_RECORD = lambda *a: ({}, list(problems))
        try:
            return con.audit_record_ag(rec, {}, {}, [])
        finally:
            con.AUDIT_RECORD = saved


if __name__ == "__main__":
    unittest.main(verbosity=1)
