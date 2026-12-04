"""Offline tests of the Stage P real-time M2-con tool and the Stage P rl_imports (no ssh, no Jasper, no model).
    cd boundary-rfram-2026-12-01/stage-p/tools && python3 -B -m unittest test_rp -v
The Waiter tests drive the real waiting/launch code with a fake clock, fake learner/global files and a fake remote
(faked stamps: the global final's request.json appears at F, learner.json at C)."""
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rp_con  # noqa: E402
import rl_imports  # noqa: E402

STAGE_M = rp_con.STAGE.parent / "stage-m"
GM = STAGE_M / "tools-global" / "roots"
T0 = "2026-12-02T08:00:00Z"
G0 = rp_con.epoch(T0)
E5 = rl_imports.E5


class Pure(unittest.TestCase):
    def test_ids_and_draws(self):
        self.assertEqual(rp_con.cell_id("BC", "sw", 8, 3), "rp-c-sw-3")
        with self.assertRaises(SystemExit):
            rp_con.cell_id("BC", "sw", 8, 4)

    def test_learner_never_launches_a_final(self):
        d = rp_con.LearnDriver.__new__(rp_con.LearnDriver)
        d.record, d.clock = {"events": []}, (lambda: 1.0)
        self.assertEqual(d.final(None, 900, 400.0), (None, None))
        self.assertFalse(d.record["final"]["launched"])

    def test_decide(self):
        self.assertEqual(rp_con.decide(500.0, 480.0, True, False), "launch")
        self.assertEqual(rp_con.decide(500.0, 480.0, False, False), "wait")
        self.assertEqual(rp_con.decide(500.0, None, True, False), "wait")
        self.assertEqual(rp_con.decide(900.0, None, True, True), "stop:global_cell_ended_without_a_bh_final")
        self.assertEqual(rp_con.decide(1746.0, None, True, False), "stop:no_room")
        self.assertEqual(rp_con.decide(1746.0, 1700.0, True, False), "launch")      # refused later by the limit

    def test_rt_alignment(self):
        clock = {"t0_epoch": G0 + 4.0, "learning_end_epoch": G0 + 210.0}
        a = rp_con.rt_alignment(G0, 480.0, clock, 492.5)
        self.assertEqual((a["C"], a["bound_by"], a["limit"], a["ok"]), (210.0, "F", 1282, True))
        self.assertAlmostEqual(a["wait_after_max_F_C"], 12.5)
        self.assertFalse(rp_con.rt_alignment(G0, 480.0, dict(clock, t0_epoch=G0 + 61), 492.5)["ok"])
        self.assertFalse(rp_con.rt_alignment(G0, 480.0, clock, 470.0)["ok"])          # before F_seen
        self.assertFalse(rp_con.rt_alignment(G0, 1700.0, clock, 1750.0)["ok"])        # limit 25 < 30

    def test_poll_cmd_and_parse(self):
        cmd = rp_con.poll_cmd("/x/rp-g-add-1")
        for d in rp_con.FINAL_DIRS:
            self.assertIn(f"/x/rp-g-add-1/{d}/request.json", cmd)
            self.assertIn(f"/x/rp-g-add-1/{d}/base-script.tcl", cmd)
        self.assertEqual(rp_con.parse_poll('@@final-shared\n{"certificates": []}'), ("final-shared", {"certificates": []}))
        self.assertEqual(rp_con.parse_poll("@@none\n"), (None, None))
        self.assertEqual(rp_con.parse_poll('@@final-bh\n{"cert'), (None, None))      # half written: next poll

    def test_spec_keeps_only_direct_global(self):
        req = {"certificates": [{"assume": "civ_gh_cert_1", "candidate_id": "a", "kind": "direct_global",
                                 "direct_run_id": "r1", "expression": "x", "helper_key": "k1"},
                                {"assume": "civ_gh_cert_2", "candidate_id": "h", "kind": "conditional_bh",
                                 "expression": "y", "helper_key": "k2"}]}
        s = rp_con.spec_from_request(req, "cfinal-bh", "/ws/c", "rp-g-sw-1", 700.0, 200.0, 690.0)
        self.assertEqual([c["candidate_id"] for c in s["certificates"]], ["a"])
        self.assertEqual(s["shared_final_dir"], "/ws/c/cfinal-bh")
        self.assertNotIn("shared_final_run_id", s)

    @unittest.skipUnless((GM / "sw" / "client" / "cells" / "rm-g-sw-1" / "cell.json").is_file(), "Stage M cells")
    def test_final_record_on_saved_stage_m_cells(self):
        add = json.loads((GM / "add" / "client" / "cells" / "rm-g-add-1" / "cell.json").read_text())
        r = rp_con.final_record(add, "final-shared")
        self.assertEqual((r["branch"], len(r["certificates"])), ("shared", 4))
        self.assertAlmostEqual(r["dispatch_t"], 477.9, delta=1.0)
        self.assertTrue(r["run_id"].endswith(add["branches"]["shared"]["final"]["native"]["call"]["run_id"][-12:]))
        sw = json.loads((GM / "sw" / "client" / "cells" / "rm-g-sw-1" / "cell.json").read_text())
        r = rp_con.final_record(sw, "final-bh")
        self.assertEqual(([c["candidate_id"] for c in r["certificates"]], round(r["dispatch_t"], 1)),
                         (["h_pc_shadow_sync", "h_pc_shadow_sync_serial", "h_ctrl_fetch_quiescent"], 645.2))
        self.assertEqual(list(rp_con.prefix_credit(sw, r["dispatch_t"])), ["rd"])

    def test_learner_render_equals_stage_m(self):
        """Fresh interpreters: Stage M rm_con's learner render vs this one, every case, modulo stage and ids."""
        run = lambda p, mod: json.loads(subprocess.run(
            [sys.executable, "-B", "-c", f"import json,sys;sys.path.insert(0,{p!r});import {mod} as x;x.rebind();"
             "print(json.dumps({c: x.ri.render('BC', c) for c in x.ri.DRIVER}))"],
            capture_output=True, text=True, check=True).stdout)
        m, p = run(str(STAGE_M / "tools"), "rm_con"), run(str(HERE), "rp_con")
        for case in m:
            a, b = (json.dumps(x[case], sort_keys=True).replace("stage-m", "<S>").replace("rm-c-", "<C>")
                    .replace("stage-p", "<S>").replace("rp-c-", "<C>") for x in (m, p))
            self.assertEqual(a, b, case)


class FakeWorld:
    """Fake clock + files + remote for one case-draw. Events: F at f (request.json visible), C at c (learner.json)."""

    def __init__(self, d, f=480.0, c=210.0, ended_at=None, host_bh="eda-1", load=10.0, dispatch_seen=True,
                 cert_kinds=("direct_global", "direct_global"), final_dir="final-shared", report_secs=(7.0, 250.0)):
        self.d, self.f, self.c, self.ended_at, self.load = Path(d), f, c, ended_at, load
        self.t, self.calls, self.final_dir, self.report_secs = G0 - 5.0, [], final_dir, report_secs
        self.kinds = cert_kinds
        gt, con, m2c = self.d / "tools-global", self.d / "con", self.d / "m2c"
        (gt / "roots" / "add-1" / "client" / "cells" / "rp-g-add-1").mkdir(parents=True)
        (gt / "roster.json").write_text(json.dumps({"cells": {"add-1": {
            "case": "add", "cell": "rp-g-add-1", "server_area": "artifacts/x/stage-p/global/add-1"}}}))
        if dispatch_seen:
            (gt / "roots" / "add-1" / "DISPATCHED.json").write_text(json.dumps({"host": host_bh}))
        self.gt, self.con, self.m2c = gt, con, m2c
        self.cell_json = gt / "roots" / "add-1" / "client" / "cells" / "rp-g-add-1" / "cell.json"

    def certs(self):
        return [{"assume": f"civ_gh_cert_{i}", "candidate_id": f"h{i}", "kind": k, "direct_run_id": f"r{i}",
                 "expression": f"e{i}", "helper_key": f"k{i}", "certificate_sha256": "s"}
                for i, k in enumerate(self.kinds, 1)]

    def now(self):
        return self.t - G0

    def clock(self):
        self.refresh()
        return self.t

    def sleep(self, s):
        self.t += s
        self.refresh()

    def refresh(self):
        now = self.now()
        cell = {"case": "serv_insn_add", "targets": {"rd": {"credited": True, "stage": "p0", "first_defensible_t": 60.0}}}
        if now >= 60:
            cell["t0_utc"] = T0
        if self.ended_at is not None and now >= self.ended_at:
            cell["elapsed_since_t0"] = now
        if now >= 60:
            self.cell_json.write_text(json.dumps(cell))
        side = self.con / "cells" / "rp-c-add-1"
        if now >= self.c and not (side / "learner.json").exists():
            (side).mkdir(parents=True)
            (self.con / "runs" / "rp-c-add-1").mkdir(parents=True)
            (side / "fresh.json").write_text(json.dumps({
                "outcome": "completed", "lane_released": True,
                "learning": {"route_complete": True, "targets": {}, "end_offset": self.c - 6.0},
                "events": [{"event": "learning_end", "monotonic": 1000.0 + self.c - 3.0,
                            "utc": rp_con.iso(G0 + self.c)}]}))
            (self.con / "runs" / "rp-c-add-1" / "guard.jsonl").write_text(json.dumps({"event": "t0", "monotonic": 1000.0}) + "\n")
            (side / "learner.json").write_text("{}")

    def remote(self, host, cmd, stdin=None, timeout=300):
        self.calls.append((host, cmd.split()[0] if cmd else cmd, cmd))
        out = {"returncode": 0, "timed_out": False, "seconds": 0.5, "stderr": ""}
        if "@@visible" in cmd:                                       # v2: revalidated visibility on the final host
            return dict(out, stdout=f"@@visible {self.t} {self.t + 0.01}\n")
        if "@@none" in cmd:                                          # the blocking poll: up to 60 s
            for _ in range(60):
                if self.now() >= self.f:
                    self.t += 0.3
                    tail = f"\n@@mtime {G0 + self.f} {G0 + self.f}\n" if "ls -a" in cmd else ""
                    return dict(out, stdout=f"@@{self.final_dir}\n" + json.dumps({"certificates": self.certs()}) + tail)
                self.sleep(1)
            return dict(out, stdout="@@none\n")
        if "loadavg" in cmd:
            return dict(out, stdout=f"{self.load} 1 1 1/1 1\n96\n")
        if "rl_imports.py" in cmd:
            spec = json.loads(stdin)
            self.spec = spec
            return dict(out, stdout=json.dumps({"imported": [{"assume": c["assume"].replace("gh_cert", "ih")}
                                                             for c in spec["certificates"]], "refused": [],
                                                "not_imported": [], "source": {"shared_final_dir": spec["shared_final_dir"]}}))
        if "noclobber" in cmd:
            self.t += 0.4
            return dict(out, stdout="")
        if "lfs_l.py" in cmd:
            secs = int(cmd.split("--seconds ")[1].split()[0])
            off = float(cmd.split("--offset ")[1].split()[0])
            self.t += 260.0
            rep = {"status": "completed", "seconds": secs, "imports": {"offset_seconds": off},
                   "immutability": {"unchanged": True},
                   "targets": {"rd": {"proved": True, "first": {"part": "cut", "seconds_from_tool_start": self.report_secs[0]}},
                               "pc": {"proved": True, "first": {"part": "cut", "seconds_from_tool_start": self.report_secs[1]}}}}
            return dict(out, stdout=json.dumps(rep), seconds=260.0)
        raise AssertionError(f"unexpected remote command {cmd[:80]}")


class WaiterRealTime(unittest.TestCase):
    def world(self, **kw):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        w = FakeWorld(d.name, **kw)
        def no_ssh(*a, **k):
            raise AssertionError("a Waiter test reached the real ssh")
        for name, val in (("GT", w.gt), ("CON", w.con), ("M2C", w.m2c), ("ssh", no_ssh)):
            old = getattr(rp_con, name)
            setattr(rp_con, name, val)
            self.addCleanup(setattr, rp_con, name, old)
        return w

    def waiter(self, w, host="eda-2", **kw):
        return rp_con.Waiter("add", 1, host, clock=w.clock, sleep=w.sleep, remote=w.remote, **kw)

    def test_launch_at_F_while_bh_final_runs(self):
        w = self.world(f=480.0, c=210.0)
        out = self.waiter(w).run()
        rec = json.loads((w.m2c / "cells" / "rp-m2c-add-1" / "m2c.json").read_text())
        al, fin = rec["alignment"], rec["final"]
        self.assertEqual(rec["outcome"], "completed")
        self.assertEqual(al["bound_by"], "F")
        self.assertGreaterEqual(al["offset"], 480.0)
        self.assertLess(al["offset"] - 480.0, 3.0)                       # poll granularity + one probe
        self.assertEqual(fin["limit"], math.floor(1800 - al["offset"] - 25))
        self.assertGreaterEqual(fin["dispatch"], al["offset"])
        self.assertAlmostEqual(rec["credit"]["pc"]["offset_seconds"], fin["dispatch"] + 250.0)
        self.assertEqual(rec["credit"]["rd"]["stage"], "prefix_p0")      # P0 RD at 60 s stays the earliest
        self.assertEqual(w.spec["shared_final_dir"].rsplit("/", 1)[1], "final-shared")
        self.assertTrue(all(h == "eda-2" for h, _, _ in w.calls))
        self.assertEqual(out["final_label"], "final_completed")
        # audit re-derivation on the finished global record (final dispatched 8 s before its files were seen)
        cell = {"t0_utc": T0, "elapsed_since_t0": 1800.0,
                "targets": {"rd": {"credited": True, "stage": "p0", "first_defensible_t": 60.0}},
                "branches": {"shared": {"final": {"dispatch_t": 472.0, "launched": True, "certificates": w.certs(),
                                                  "native": {"call": {"run_id": "RUN"}}}}}}
        fresh, guard = rp_con.read_learner(w.con / "cells" / "rp-c-add-1", w.con / "runs" / "rp-c-add-1")
        got, problems = rp_con.audit_record(rec, cell, fresh, guard)
        self.assertEqual(problems, [])
        self.assertEqual(got["final_record"]["run_id"], "RUN")
        bad = json.loads(json.dumps(rec))
        bad["final"]["limit"] += 1
        self.assertTrue(rp_con.audit_record(bad, cell, fresh, guard)[1])
        late = json.loads(json.dumps(cell))
        late["branches"]["shared"]["final"]["dispatch_t"] = rec["seen"]["F"] + 5
        self.assertTrue(any("F_seen" in p for p in rp_con.audit_record(rec, late, fresh, guard)[1]))

    def test_launch_at_C_when_the_contract_is_later(self):
        w = self.world(f=450.0, c=700.0)
        self.waiter(w).run()
        rec = json.loads((w.m2c / "cells" / "rp-m2c-add-1" / "m2c.json").read_text())
        self.assertEqual(rec["alignment"]["bound_by"], "C")
        self.assertGreaterEqual(rec["alignment"]["offset"], 700.0)
        self.assertLess(rec["alignment"]["offset"] - 700.0, 4.0)

    def test_fork_imports_only_the_certified_set(self):
        w = self.world(final_dir="cfinal-bh", cert_kinds=("direct_global", "conditional_bh", "direct_global"))
        self.waiter(w).run()
        self.assertEqual([c["candidate_id"] for c in w.spec["certificates"]], ["h1", "h3"])

    def test_global_cell_ends_without_a_final(self):
        w = self.world(f=10_000.0, c=210.0, ended_at=300.0)
        out = self.waiter(w).run()
        rec = json.loads((w.m2c / "cells" / "rp-m2c-add-1" / "m2c.json").read_text())
        self.assertEqual(rec["final"], {"launched": False, "reason": "global_cell_ended_without_a_bh_final"})
        self.assertTrue(rec["credit"]["rd"]["credited"])
        self.assertFalse(any("lfs_l.py" in c for _, _, c in w.calls))
        self.assertIsNone(out["final_label"])

    def test_no_room(self):
        w = self.world(f=10_000.0, c=210.0)
        self.waiter(w).run()
        rec = json.loads((w.m2c / "cells" / "rp-m2c-add-1" / "m2c.json").read_text())
        self.assertEqual(rec["final"]["reason"], "no_room")

    def test_refusals_same_host_existing_record_load(self):
        w = self.world(host_bh="eda-2")
        self.assertIn("BH final's host", self.waiter(w).run()["refused"])
        self.assertFalse((w.m2c / "cells" / "rp-m2c-add-1").exists())
        w2 = self.world(load=50.0)
        self.waiter(w2).run()
        rec = json.loads((w2.m2c / "cells" / "rp-m2c-add-1" / "m2c.json").read_text())
        self.assertEqual(rec["outcome"], "refused")                      # never retried
        self.assertFalse(any("lfs_l.py" in c for _, _, c in w2.calls))
        self.assertIn("refused", self.waiter(w2).run())                  # the id is never reused


class WaiterV2(WaiterRealTime):
    """rp_m2c2: the poll runs on the BH host with READDIR revalidation; visibility is checked on the final host."""

    def test_poll_on_bh_host_then_visibility_on_final_host(self):
        import rp_m2c2
        w = self.world(f=480.0, c=210.0, host_bh="eda-1")
        rp_m2c2.Waiter2("add", 1, "eda-2", clock=w.clock, sleep=w.sleep, remote=w.remote).run()
        polls = [h for h, _, c in w.calls if "@@none" in c]
        self.assertTrue(polls and set(polls) == {"eda-1"})                  # never the final host
        self.assertTrue(all("ls -a" in c for _, _, c in w.calls if "@@none" in c))
        vis = [h for h, _, c in w.calls if "@@visible" in c]
        self.assertEqual(vis, ["eda-2"])
        rest = {h for h, _, c in w.calls if "@@none" not in c and "@@visible" not in c}
        self.assertEqual(rest, {"eda-2"})                                   # imports, spec, final: final host
        d = w.m2c / "cells" / "rp-m2c-add-1"
        self.assertEqual(json.loads((d / "waiter.json").read_text())["poll_host"], "eda-1")
        rows = [json.loads(x) for x in (d / "wait.jsonl").read_text().splitlines()]
        f = next(r for r in rows if r["event"] == "F_file")
        self.assertAlmostEqual(f["F_file"], 480.0)
        self.assertLess(f["lateness"], 1.0)
        self.assertTrue(f["final_host_visible"])
        rec = json.loads((d / "m2c.json").read_text())
        self.assertEqual(rec["final"]["label"], "final_completed")
        self.assertLess(rec["alignment"]["offset"] - 480.0, 3.0)

    def test_v1_unchanged_poll_stays_on_final_host(self):
        w = self.world(f=480.0, c=210.0, host_bh="eda-1")
        self.waiter(w).run()
        self.assertEqual({h for h, _, c in w.calls if "@@none" in c}, {"eda-2"})
        self.assertFalse((w.m2c / "cells" / "rp-m2c-add-1" / "waiter.json").exists())

    def test_split_mtime(self):
        import rp_m2c2
        self.assertEqual(rp_m2c2.split_mtime('@@final-bh\n{"a": 1}\n@@mtime 1.5 2.5\n'),
                         ('@@final-bh\n{"a": 1}\n', [1.5, 2.5]))
        self.assertEqual(rp_m2c2.split_mtime("@@none\n"), ("@@none\n", None))


class RepeatDraw4(unittest.TestCase):
    """rp_d4.py: draw 4 exists only for xori (the registered technical repeat); rp_con.py itself is unchanged."""

    def test_draw4_wrapper(self):
        import rp_d4
        self.assertEqual(rp_con.DRAWS, (1, 2, 3))
        with self.assertRaises(SystemExit):
            rp_con.cell_id("BC", "xori", 8, 4)
        saved = (rp_con.DRAWS, rp_con.cell_id, rp_con.global_paths)
        self.addCleanup(lambda: setattr(rp_con, "DRAWS", saved[0]) or setattr(rp_con, "cell_id", saved[1])
                        or setattr(rp_con, "global_paths", saved[2]))
        rp_d4.bind()
        self.assertEqual(rp_con.cell_id("BC", "xori", 8, 4), "rp-c-xori-4")
        with self.assertRaises(SystemExit):
            rp_con.cell_id("BC", "sw", 8, 4)
        root, gdir, server, gcell = rp_con.global_paths("xori", 4)
        self.assertEqual((root.name, gcell), ("xori-4", "rp-g-xori-4"))
        self.assertTrue(server.endswith("stage-p/global/xori-4/rp-g-xori-4"))
        self.assertEqual(rp_con.global_paths("xori", 3)[3], "rp-g-xori-3")
        self.assertEqual(rp_d4.main(["final-check", "--case", "add", "--draw", "4"]), 2)


class ImportsRealTime(unittest.TestCase):
    """Stage P rl_imports: the pre-launch source (request.json + base-script.tcl) and the unchanged stock source."""

    def make(self, d):
        ws = Path(d) / "ws"
        cell = ws / "artifacts" / "g" / "rp-g-sw-1"
        certs = []
        for i, kind in ((1, "direct_global"), (2, "conditional_bh"), (3, "direct_global")):
            expr = f"wrapper.uut.cpu.x{i} || 1'b1"
            c = {"assume": f"civ_gh_cert_{i}", "candidate_id": f"h{i}", "kind": kind, "expression": expr,
                 "helper_key": f"k{i}"}
            if kind == "direct_global":
                run = ws / "artifacts" / "runs" / f"r{i}"
                run.mkdir(parents=True)
                script = run / "script.tcl"
                script.write_text(f"assert -name H{i} {{{expr}}}\nprove -all\n")
                (run / "manifest.json").write_text(json.dumps({"script": str(script), "script_sha256": hashlib.sha256(
                    script.read_bytes()).hexdigest(), "engine_jobs": 8}))
                (run / "result.json").write_text(json.dumps({"outcome": "completed", "returncode": 0, "events": [
                    {"event": "property", "property": f"<embedded>::H{i}", "status": "proven", "validity_status": "proven",
                     "raw_reason": "proven", "query_kind": "global_helper", "sst": "0", "helper": "0",
                     "target_bound": "0", "engine": "Hp", "time": "1.0"},
                    {"event": "cti_rosters", "assumes": " ".join(E5)}]}))
                c["direct_run_id"] = f"r{i}"
            certs.append(c)
        fd = cell / "cfinal-bh"
        fd.mkdir(parents=True)
        (fd / "request.json").write_text(json.dumps({"certificates": certs}))
        (fd / "base-script.tcl").write_text("".join(f"assume -name {c['assume']} {{{c['expression']}}}\n" for c in certs))
        spec = rp_con.spec_from_request({"certificates": certs}, "cfinal-bh", str(cell), "rp-g-sw-1", 700.0, 200.0, 690.0)
        return ws, cell, spec

    def test_pre_launch_source(self):
        with tempfile.TemporaryDirectory() as d:
            ws, cell, spec = self.make(d)
            out = rl_imports.verify_all(str(ws), spec)
            self.assertEqual(out["refused"], [])
            self.assertEqual([x["assume"] for x in out["imported"]], ["civ_ih_1", "civ_ih_3"])
            self.assertEqual([x["candidate_id"] for x in out["not_imported"]], ["h2"])
            bad = json.loads(json.dumps(spec))
            bad["certificates"][0]["expression"] += " "
            self.assertTrue(rl_imports.verify_all(str(ws), bad)["refused"])
            outside = dict(spec, shared_final_dir=str(cell.parent / "elsewhere" / "final-shared"))
            self.assertTrue(rl_imports.verify_all(str(ws), outside)["refused"])

    def test_stock_source_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            ws, cell, spec = self.make(d)
            run = ws / "artifacts" / "runs" / "FINAL"
            run.mkdir(parents=True)
            (run / "script.tcl").write_bytes((cell / "cfinal-bh" / "base-script.tcl").read_bytes())
            (run / "manifest.json").write_text(json.dumps({"script": str(run / "script.tcl")}))
            (run / "result.json").write_text("{}")
            stock = {k: v for k, v in spec.items() if k != "shared_final_dir"}
            stock["shared_final_run_id"] = "FINAL"
            out = rl_imports.verify_all(str(ws), stock)
            self.assertEqual([x["assume"] for x in out["imported"]], ["civ_ih_1", "civ_ih_3"])
            self.assertEqual(out["refused"], ["the shared final assumed certificates not listed by the cell: "
                                              "['civ_gh_cert_2']"])          # Stage L/M rule, unchanged


if __name__ == "__main__":
    unittest.main()
