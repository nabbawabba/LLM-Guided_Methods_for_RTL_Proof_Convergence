#!/usr/bin/env python3
"""Offline tests of the stage-2 tools (no server, no Jasper, no model).  python3 -B test_s2.py"""
import json
import shutil
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import s2_paths as SP          # noqa: E402
import s2_base                 # noqa: E402
import s2_cell                 # noqa: E402
import s2_gather               # noqa: E402
import s2_server               # noqa: E402
import s2_at_server            # noqa: E402
import s2_bhs_server           # noqa: E402
import s2_bhs_prep             # noqa: E402
import s2_show                 # noqa: E402
import s2_launch               # noqa: E402

AW = SP.OLD / "stage-aw"


class Guard(unittest.TestCase):
    def test_guard(self):
        self.assertTrue(SP.guard(SP.SERVER_AREA + "/p2/cells/s2c-d22-add").endswith("s2c-d22-add"))
        for bad in (SP.FP + "/artifacts/boundary-rfram-20261201/stage-aw/p2/x", SP.SERVER_AREA,
                    SP.SERVER_AREA + "/../stage-1/x", SP.ROOT + "/stage-1/global/x", "/tmp/x"):
            with self.assertRaises(SystemExit):
                SP.guard(bad)

    def test_server_guard(self):
        self.assertTrue(s2_at_server.guard(s2_at_server.A + "/p2/cells/X-a"))
        with self.assertRaises(SystemExit):
            s2_at_server.guard(s2_at_server.FP + "/artifacts/boundary-rfram-20261201/stage-aw/p2/cells/x")
        with self.assertRaises(SystemExit):
            s2_at_server.guard(s2_at_server.A + "/../stage-1/x")

    def test_ids(self):
        self.assertEqual(SP.c_cell_id(22, "bge"), "s2c-d22-bge")
        self.assertEqual(SP.c_cell_id(22, "bge", 450), "s2c-d22-t450-bge")
        self.assertEqual(SP.bhs_id(22, 450, "add"), "S-d22-T450-add")

    def test_bhscall_paths(self):
        t = (HERE / "s2_bhscall.sh").read_text()
        self.assertIn("AN=$FP/artifacts/all8-rerun-20261207/stage-2/bhs", t)
        self.assertIn("WT=$FP/worktrees/all8-rerun-20261207", t)
        self.assertIn('[ "$JOBS" = "8" ]', t)
        self.assertNotIn("boundary-rfram", t)

    def test_t4watch_byte_copy(self):
        import hashlib
        pins = json.loads((HERE / "pins.json").read_text())["copied_from"]
        self.assertEqual(hashlib.sha256((HERE / "t4watch.py").read_bytes()).hexdigest(), pins["t4watch.py"]["sha256"])

    def test_no_old_tool_imported(self):
        for f in HERE.glob("*.py"):
            if f.name == "test_s2.py":
                continue
            t = f.read_text()
            for mod in ("import at_cell", "import aw_cell", "import au_gather", "import av_server", "import at_server\n",
                        "import aw_show", "import bhs_table", "import aw_launch", "experiments"):
                self.assertNotIn(mod, t.replace("import s2_at_server", ""), "%s in %s" % (mod, f.name))


class FakeCell:
    def __init__(self):
        self.saved = 0

    def save(self):
        self.saved += 1


class Width(unittest.TestCase):
    def test_flags(self):
        c = FakeCell()
        c.r, c.arm = Path("/x"), "std"
        f = [str(x) for x in s2_base.Cell.flags(c)]
        self.assertIn("--consumer-jobs", f)
        self.assertEqual(f[f.index("--consumer-jobs") + 1], "8")
        self.assertEqual(f[f.index("--h-proof-jobs") + 1], "8")

    def test_init_binding(self):
        c = FakeCell()
        s2_base.Cell.width_binding(c, "init", "civ.serv_global", ["init"], 0,
                                   {"consumer_jobs": 8, "h_proof_jobs": 8}, {})
        for payload in ({"consumer_jobs": None, "h_proof_jobs": 8}, {"consumer_jobs": 2, "h_proof_jobs": 8}, {}):
            with self.assertRaises(s2_base.CellStop) as e:
                s2_base.Cell.width_binding(c, "child-init", "civ.serv_global", ["init"], 0, payload, {})
            self.assertEqual(e.exception.outcome, "width_binding")

    def test_call_binding(self):
        c = FakeCell()
        s2_base.Cell.width_binding(c, "p0", "civ.serv_global", ["p0"], 0, {}, {"call": {"engine_jobs": 8}})
        for call in ({"engine_jobs": 2}, None, {}):
            with self.assertRaises(s2_base.CellStop):
                s2_base.Cell.width_binding(c, "retry", "civ.serv_global", ["retry"], 0, {}, {"call": call})
        # a refused stage without call.json is the stage's own refusal, not a width failure
        s2_base.Cell.width_binding(c, "gate", "civ.serv_global", ["gate"], 1, {}, {"call": None})
        with self.assertRaises(s2_base.CellStop):
            s2_base.Cell.width_binding(c, "gate", "civ.serv_global", ["gate"], 1, {}, {"call": {"engine_jobs": 2}})

    def test_readback_parse(self):
        with tempfile.TemporaryDirectory() as t:
            Path(t, "width-readback.txt").write_text("at=start requested=8 max_jobs=8 max_local_jobs=8\n"
                                                     "at=end requested=8 max_jobs=8 max_local_jobs=8")   # no newline
            rb = s2_at_server.readback(Path(t), {"width_readback": "width-readback.txt"})
            self.assertTrue(s2_at_server.readback_ok(rb))
            self.assertEqual(rb, s2_bhs_server.width_readback(Path(t), {"width_readback": "width-readback.txt"}))
            Path(t, "width-readback.txt").write_text("at=start requested=8 max_jobs=2 max_local_jobs=2\n")
            rb = s2_at_server.readback(Path(t), {"width_readback": "width-readback.txt"})
            self.assertFalse(s2_at_server.readback_ok(rb, need_end=False))
            Path(t, "width-readback.txt").write_text("at=start requested=8 max_jobs=8 max_local_jobs=8\n")
            rb = s2_at_server.readback(Path(t), {"width_readback": "width-readback.txt"})
            self.assertFalse(s2_at_server.readback_ok(rb))
            self.assertTrue(s2_at_server.readback_ok(rb, need_end=False))
            self.assertIsNone(s2_at_server.readback(Path(t), {}))
            self.assertFalse(s2_at_server.readback_ok(None, need_end=False))

    def test_runner_cmd(self):
        with mock.patch.object(s2_at_server, "HERE", "/some/cell/pool"):    # recert re-points HERE (AT2's way)
            cmd = s2_at_server.runner_cmd("/s.tcl", "a8s2-x-F", 100)
        self.assertEqual(cmd[2], str(HERE / "s2_runner.py"))
        self.assertEqual(cmd[cmd.index("--jobs") + 1], "8")


class Audit(unittest.TestCase):
    def make(self, t, rid, jobs=8, console="8", rb=("8", "8"), outcome="completed"):
        rd = Path(t, "artifacts", "runs", rid)
        rd.mkdir(parents=True)
        man = {"engine_jobs": jobs, "label": "x"}
        if rb is not None:
            man["width_readback"] = "width-readback.txt"
            lines = ["at=start requested=8 max_jobs=%s max_local_jobs=%s" % (rb[0], rb[0])]
            if rb[1] is not None:
                lines.append("at=end requested=8 max_jobs=%s max_local_jobs=%s" % (rb[1], rb[1]))
            (rd / "width-readback.txt").write_text("\n".join(lines) + "\n")
        (rd / "manifest.json").write_text(json.dumps(man))
        (rd / "console.log").write_text("  proofgrid_max_jobs = %s\n" % console)
        (rd / "result.json").write_text(json.dumps({"outcome": outcome}))
        return str(rd)

    def cell(self, t, runs, flow=(8, 8), job=8):
        cd = Path(t, "artifacts", "all8-rerun-20261207", "stage-2", "p2", "cells", "s2c-d22-add")
        (cd / "root").mkdir(parents=True)
        for i, rd in enumerate(runs):
            (cd / "root" / ("s%d" % i)).mkdir()
            (cd / "root" / ("s%d" % i) / "call.json").write_text(json.dumps({"run_dir": rd, "engine_jobs": 8}))
        (cd / "root" / "flow.json").write_text(json.dumps({"probe": "serv_global", "consumer_jobs": flow[0],
                                                           "h_proof_jobs": flow[1]}))
        (cd / "job").mkdir()
        (cd / "job" / "job.json").write_text(json.dumps({"engine_jobs": job}))
        return str(cd)

    def run_audit(self, t, cd):
        at = s2_server._at()
        with mock.patch.object(at, "FP", str(Path(t))):
            return s2_server.audit([cd])

    def test_ok_and_failures(self):
        with tempfile.TemporaryDirectory() as t:
            t = os.path.realpath(t)
            good = [self.make(t, "20261207T000000Z-a-1"), self.make(t, "20261207T000001Z-b-2")]
            v = self.run_audit(t, self.cell(t, good))
            self.assertTrue(v["ok"], v)
            self.assertEqual(v["runs"], 2)
        for kw, flow, job in (({"jobs": 2}, (8, 8), 8), ({"console": "2"}, (8, 8), 8), ({"rb": None}, (8, 8), 8),
                              ({"rb": ("8", None)}, (8, 8), 8), ({}, (None, 8), 8), ({}, (8, 8), 2),
                              ({"rb": ("2", "2")}, (8, 8), 8)):
            with tempfile.TemporaryDirectory() as t:
                t = os.path.realpath(t)
                runs = [self.make(t, "20261207T000000Z-a-1"), self.make(t, "20261207T000002Z-c-3", **kw)]
                v = self.run_audit(t, self.cell(t, runs, flow, job))
                self.assertFalse(v["ok"], (kw, flow, job))

    def test_stopped_run_may_lack_end_readback(self):
        with tempfile.TemporaryDirectory() as t:
            t = os.path.realpath(t)
            runs = [self.make(t, "20261207T000000Z-a-1", rb=("8", None), outcome="interrupted")]
            self.assertTrue(self.run_audit(t, self.cell(t, runs))["ok"])

    def test_nothing_referenced_is_not_ok(self):
        with tempfile.TemporaryDirectory() as t:
            t = os.path.realpath(t)
            self.assertFalse(self.run_audit(t, self.cell(t, []))["ok"])


class A8Stopped(unittest.TestCase):
    WANT = "['at=start requested=8 max_jobs=8 max_local_jobs=8', 'at=end requested=8 max_jobs=8 max_local_jobs=8']"

    def bad(self, label, lines):
        return "20261208T070031Z-%s-fc25986cfdd2 (%s): native readback %s != %s" % (label, label, lines, self.WANT)

    def test_stopped_track_with_start_line_is_accepted(self):
        a8 = {"bad": [self.bad("a8s2-s2c-d22-bge-F", "['at=start requested=8 max_jobs=8 max_local_jobs=8']"),
                      self.bad("a8s2-s2c-d22-bge-F2", "['at=start requested=8 max_jobs=8 max_local_jobs=8']")]}
        rest, ok = s2_show.a8_stopped_only(a8, True)
        self.assertEqual(rest, [])
        self.assertEqual(len(ok), 2)

    def test_everything_else_is_refused(self):
        start2 = "['at=start requested=8 max_jobs=2 max_local_jobs=2']"
        for label, lines, own in [("a8s2-s2c-d22-bge-F", "None", True),           # stopped before any readback
                                  ("a8s2-s2c-d22-bge-F", start2, True),           # a width other than 8
                                  ("a8s2-s2c-d22-bge-A-p0", "['at=start requested=8 max_jobs=8 max_local_jobs=8']",
                                   True),                                          # not a stoppable track
                                  ("a8s2-s2c-d22-bge-F", "['at=start requested=8 max_jobs=8 max_local_jobs=8']",
                                   False)]:                                        # our own audit failed
            rest, ok = s2_show.a8_stopped_only({"bad": [self.bad(label, lines)]}, own)
            self.assertEqual((len(rest), ok), (1, []), (label, lines, own))
        rest, ok = s2_show.a8_stopped_only({"bad": None}, True)          # failure without a problem list
        self.assertEqual(len(rest), 1)


class CellIds(unittest.TestCase):
    def test_make_cell_rules(self):
        pools, helpers = AW / "pools" / "d16-pools.json", AW / "pools" / "d16-helpers.json"
        x = s2_cell.make_cell("X-add-d16-r", "eda-1", "add", "d16-T600", pools, helpers,
                              fixtures={"template": "/nonexistent"}, final_cap=60.0, lanes=1, T=600)
        self.assertTrue(str(x.r).startswith(SP.SERVER_AREA + "/p2/rehearsal/cells/"))
        self.assertEqual(x.record["engine_jobs_required"], 8)
        self.assertEqual(x.record["stage"], "A8-S2")
        self.assertEqual(x.track_label("F"), "a8s2-X-add-d16-r-F")
        for args in (("s2c-d16-add", "d16-T600"),            # not a stage-1 draw
                     ("s2c-d22-add", "d22-T600"),            # pool file not under stage-2/pools
                     ("aw2-d22-add", "d22-T600")):           # old id
            with self.assertRaises(SystemExit):
                s2_cell.make_cell(args[0], "eda-1", "add", args[1], pools, helpers, lanes=1, T=600)
        # registered id must match the draw / case / T / lanes
        with self.assertRaises(SystemExit):
            s2_cell.make_cell("s2c-d22-xori", "eda-1", "add", "d22-T600", SP.STAGE / "pools" / "d22-pools.json",
                              SP.STAGE / "pools" / "d22-helpers.json", lanes=1, T=600)


class Gather(unittest.TestCase):
    def test_replay_aw_d16_local(self):
        """The stored Stage AW draw 16 through this gather (local route): helpers, pools T600 and T450 equal."""
        s2_gather.REPLAY["draw"] = 16
        try:
            hs = []
            for c in SP.CASES9:
                hs += s2_gather.local_helpers(16, c)[1]
        finally:
            s2_gather.REPLAY["draw"] = None
        P = AW / "pools"
        self.assertEqual(hs, json.loads((P / "d16-helpers.json").read_text())["helpers"])
        self.assertEqual(s2_gather.pools_doc(hs, 16), json.loads((P / "d16-pools.json").read_text()))
        self.assertEqual(s2_gather.pools_doc(hs, 16, 450), json.loads((P / "d16-pools-T450.json").read_text()))

    def test_t450_from_stored(self):
        with tempfile.TemporaryDirectory() as t:
            for n in ("helpers", "p2list"):
                Path(t, "d16-%s.json" % n).write_text((AW / "pools" / ("d16-%s.json" % n)).read_text())
            pdoc, ldoc = s2_gather.t450(16, t)
            self.assertEqual(pdoc, json.loads((AW / "pools" / "d16-pools-T450.json").read_text()))
            stored = json.loads((AW / "pools" / "d16-p2list-T450.json").read_text())
            self.assertEqual({k: ldoc[k] for k in ("list", "reasons", "pool_size", "dropped")},
                             {k: stored[k] for k in ("list", "reasons", "pool_size", "dropped")})
            with self.assertRaises(FileExistsError):                        # written once
                s2_gather.t450(16, t)

    def test_stage1_mapping_and_layout_refusal(self):
        self.assertEqual(s2_gather.cell_of(22, "add"), ("stage-1", "a8-g-add-22"))
        self.assertEqual(s2_gather.cell_dir(22, "bge"), SP.stage1_cell_dir(22, "bge"))
        with self.assertRaises(SystemExit):
            s2_gather.cell_of(16, "add")
        with tempfile.TemporaryDirectory() as t:
            Path(t, "cell.json").write_text(json.dumps({"stages": {}}))
            with self.assertRaises(SystemExit):
                s2_gather.local_helpers(22, "add", t)

    def test_main_refusals(self):
        with self.assertRaises(SystemExit):
            s2_gather.main(["gather", "--draw", "16"])
        with self.assertRaises(SystemExit):
            s2_gather.main(["gather", "--replay-aw", "16", "--out-dir", str(SP.STAGE / "pools")])
        with self.assertRaises(SystemExit):
            s2_gather.main(["gather", "--draw", "22", "--out-dir", "/tmp"])


class BhsPrep(unittest.TestCase):
    def test_sessions_rule(self):
        own = {"22": {c: {"rd": 100.0, "pc": 200.0} for c in SP.CASES9}}
        own["22"]["bge"] = {"rd": None, "pc": None}
        own["22"]["srai"] = {"rd": 500.0, "pc": 100.0}
        own["22"]["jalr"] = {"rd": 700.0, "pc": 100.0}
        doc = s2_bhs_prep.sessions(own)
        ids = [x["id"] for x in doc["run"]]
        self.assertEqual(ids[:2], ["S-d22-T600-bge", "S-d22-T450-bge"])
        self.assertIn("S-d22-T450-srai", ids)
        self.assertNotIn("S-d22-T600-srai", ids)
        self.assertIn("S-d22-T600-jalr", ids)
        self.assertEqual(len(ids), 5)

    def test_pool_rule_equals_gather(self):
        hs = json.loads((AW / "pools" / "d16-helpers.json").read_text())["helpers"]
        for T in (450, 600):
            mine, dup = s2_bhs_prep.pool(hs, 16, T)
            ref = s2_gather.pools_doc(hs, 16, T)["d16-T%d" % T]
            self.assertEqual((mine, dup), (ref["pool"], ref["dropped"]))

    def test_registered_draws_only(self):
        _, _, _, problems = s2_bhs_prep.build([16])
        self.assertTrue(any("stage-1 draws" in p for p in problems))

    def test_all_specs_refuses_capped_registered(self):
        with tempfile.TemporaryDirectory() as t:
            Path(t, "sessions.json").write_text(json.dumps({"run": [{"id": "S-d22-T600-add", "draw": 22, "T": 600,
                                                                     "case": "add", "cap_s": 60}], "rehearsals": []}))
            with mock.patch.object(s2_bhs_server, "HERE", t):
                with self.assertRaises(SystemExit):
                    s2_bhs_server.all_specs()
            Path(t, "sessions.json").write_text(json.dumps({"run": [{"id": "S-d22-T600-add", "draw": 22, "T": 600,
                                                                     "case": "add"}],
                                                            "rehearsals": [{"id": "X-a", "draw": 16, "T": 600,
                                                                            "case": "xori", "cap_s": 120}]}))
            with mock.patch.object(s2_bhs_server, "HERE", t):
                self.assertEqual(len(s2_bhs_server.all_specs()), 2)
                self.assertEqual(s2_bhs_server.spec_extra("X-a"), (True, 120))
                self.assertEqual(s2_bhs_server.spec_extra("S-d22-T600-add"), (False, None))
            self.assertEqual(s2_bhs_server.tag("S-d22-T600-add"), "s2bhs-S-d22-T600-add")


def rec_ok(cell="s2c-d22-add"):
    return {"cell": cell, "stage": "A8-S2", "engine_jobs_required": 8, "policy": {"version": "C", "lanes": 1, "T": 600},
            "case": "add", "driver": "rd", "lanes": {"A": {}}, "turns": [], "pool_key": "d22-T600",
            "clock": {"t_share": 600.0}, "credits": {}, "server_head": SP.COMMIT, "recert": {"valid": True},
            "tracks": {"F": {"state": "ended", "valid": True}}, "rounds": [], "ended_utc": "x",
            "stages": {"init": {"rc": 0, "width": {"consumer_jobs": 8, "h_proof_jobs": 8}},
                       "p0": {"rc": 0, "call": {"engine_jobs": 8}}},
            "pools_file": __file__, "pools_sha256": s2_base.sha256_file(__file__),
            "helpers_file": __file__, "helpers_sha256": s2_base.sha256_file(__file__)}


class Show(unittest.TestCase):
    def check(self, rec):
        with mock.patch.object(s2_show, "load", lambda c: rec), mock.patch.object(s2_show, "telemetry", lambda c: []):
            return s2_show.check(rec["cell"])

    def test_local_only_is_not_valid(self):
        v = self.check(rec_ok())
        self.assertIsNone(v["valid"])
        self.assertTrue(v["local_only"])
        self.assertIn("LOCAL-ONLY", s2_show.verdict_line(v))

    def test_width_problems(self):
        r = rec_ok()
        r["stages"]["p0"]["call"]["engine_jobs"] = 2
        self.assertFalse(self.check(r)["valid"])
        r = rec_ok()
        r["stages"]["child-init"] = {"rc": 0, "width": {"consumer_jobs": None, "h_proof_jobs": 8}}
        self.assertFalse(self.check(r)["valid"])
        r = rec_ok()
        r["stages"]["b-init"] = {"rc": 0}
        self.assertFalse(self.check(r)["valid"])
        r = rec_ok()
        r["stop"] = {"outcome": "width_binding"}
        self.assertFalse(self.check(r)["valid"])
        r = rec_ok()
        r["stage"] = "AW"
        self.assertFalse(self.check(r)["valid"])

    def test_server_audit_decides(self):
        r = rec_ok()
        r["server_cell"] = SP.SERVER_AREA + "/p2/cells/s2c-d22-add"
        good = json.dumps({"ok": True, "runs": 3, "bad": []})
        bad = json.dumps({"ok": False, "runs": 3, "bad": [{"run_id": "x", "problem": "manifest engine_jobs 2"}]})
        for out, want in ((good, True), (bad, False), ("garbage", False)):
            with mock.patch.object(s2_show, "load", lambda c: r), mock.patch.object(s2_show, "telemetry", lambda c: []), \
                    mock.patch.object(s2_show, "ssh", lambda h, c: (0, out + "\n", "")):
                self.assertEqual(s2_show.check(r["cell"], "eda-1")["valid"], want, out)

    def test_table_credits(self):
        with tempfile.TemporaryDirectory() as t:
            st = Path(t)
            (st / "pools").mkdir()
            bh = {c: {"rd": 100.0, "pc": 200.0, "how": {}} for c in SP.CASES9}
            bh["bge"] = {"rd": None, "pc": None, "how": {}}
            bh["srai"] = {"rd": 500.0, "pc": 100.0, "how": {}}
            (st / "pools" / "d22-p2list.json").write_text(json.dumps({"bh_alone": bh, "list": ["bge"]}))
            by = {"S-d22-T600-bge": {"state": "ended", "valid": True,
                                     "result": {"RD": {"proved": True, "session_s": 90.0},
                                                "PC": {"proved": True, "session_s": 91.0}}},
                  "S-d22-T450-bge": {"state": "ended", "valid": False, "result": {}},
                  "S-d22-T450-srai": {"state": "ended", "valid": True,
                                      "result": {"RD": {"proved": True, "session_s": 100.0},
                                                 "PC": {"proved": True, "session_s": 3.0}}}}
            rec = {"credits": {"rd": {"credited": True, "case_s": 700.0, "how": "F"},
                               "pc": {"credited": True, "case_s": 1900.0, "how": "F"}}, "end": {"reason": "x"}}
            with mock.patch.object(s2_show, "STAGE", st), mock.patch.object(s2_show, "CHECKS", st / "checks"), \
                    mock.patch.object(s2_show, "load", lambda c: rec if c == "s2c-d22-bge" else None):
                out = s2_show.table(22, by)
                self.assertIn("| BGE | RD | — | — | **690** | — |", out)       # C cell without a saved check
                (st / "checks").mkdir()
                (st / "checks" / "s2c-d22-bge.json").write_text(json.dumps({"valid": True, "local_only": False}))
                out = s2_show.table(22, by)
                self.assertIn("| BGE | RD | — | — | **690** | **700** |", out)
                self.assertIn("| BGE | PC | — | — | **691** | — |", out)      # 1,900 > 1,800: not credited
                self.assertIn("| SRAI | RD | 500 | **550** |".replace("**550**", "550"), out)
                self.assertIn("BH-S T = 450 (INCOMPLETE: 1 runs)", out)


class Launch(unittest.TestCase):
    def test_cell_cmd(self):
        cmd = s2_launch.cell_cmd("s2c-d22-bge", "bge", 22, "eda-2")
        for k, v in (("--lanes", "1"), ("--T", "600"), ("--pool-key", "d22-T600"), ("--host", "eda-2")):
            self.assertEqual(cmd[cmd.index(k) + 1], v)
        self.assertTrue(cmd[cmd.index("--pools") + 1].endswith("stage-2/pools/d22-pools.json"))
        self.assertEqual(cmd[2], str(HERE / "s2_cell.py"))

    def room(self, gate, ours, live, running, loads=None, pending=None, kind="c", max_sessions=10):
        loads = loads or {h: 1.0 for h in s2_launch.HOSTS}
        with mock.patch.object(s2_launch, "bhs_calls", lambda: ({r: "running" for r in running},
                                                                 {r: "eda-1" for r in running})), \
                mock.patch.object(s2_launch, "live_c", lambda: live), \
                mock.patch.object(s2_launch, "gate_detail", lambda *a: {"gate": gate, "ours": ours}), \
                mock.patch.object(s2_launch, "load", lambda h: loads[h]):
            return s2_launch.room(kind, s2_launch.HOSTS, 1, 3, 4, max_sessions, pending or {})

    def test_room_rules(self):
        h, f = self.room(0, 0, {}, [])
        self.assertEqual(h, "eda-1")
        h, f = self.room(8, 0, {}, [])                           # others 8 + need 2 = 10: ok
        self.assertIsNotNone(h)
        h, f = self.room(9, 0, {}, [])                           # 9 + 2 > 10
        self.assertIsNone(h)
        live = {"s2c-d22-a": "eda-1", "s2c-d22-b": "eda-2", "s2c-d22-c": "eda-3"}
        h, f = self.room(3, 3, live, [])                         # own 6, others 0: ok, host eda-4
        self.assertEqual(h, "eda-4")
        self.assertEqual(f["own"], 6)
        h, f = self.room(3, 0, live, [])                         # unlabelled slots counted as others: 3 + 6 + 2 > 10
        self.assertIsNone(h)
        live4 = dict(live, **{"s2c-d22-d": "eda-4"})
        h, f = self.room(0, 0, live4, [])                        # max cells 4
        self.assertIsNone(h)
        h, f = self.room(0, 0, {}, [], loads={"eda-1": 30, "eda-2": 5, "eda-3": 2, "eda-4": 25})
        self.assertEqual(h, "eda-3")
        h, f = self.room(0, 0, {}, ["S-d22-T600-a", "S-d22-T600-b", "S-d22-T600-c"], kind="bhs")
        self.assertNotEqual(h, "eda-1")                          # eda-1 holds 3 BH-S sessions (per-host 3)
        h, f = self.room(0, 0, {}, [], pending={"s2c-d22-x": ("c", "eda-1", __import__("time").time())},
                         max_sessions=3)
        self.assertIsNone(h)                                     # a just-spawned cell counts 2

    def test_queue_refusals(self):
        with tempfile.TemporaryDirectory() as t:
            with mock.patch.object(s2_launch, "STAGE", Path(t)):
                self.assertEqual(s2_launch.launch(22, ["c"], [600], 600, 1, s2_launch.HOSTS, 1, 3, 4, 10, True, None),
                                 2)
                self.assertEqual(s2_launch.launch(16, ["c"], [600], 600, 1, s2_launch.HOSTS, 1, 3, 4, 10, True, None),
                                 2)

    def test_queue_skips_existing_c_cells(self):
        with tempfile.TemporaryDirectory() as t:
            T = Path(t)
            (T / "pools").mkdir()
            (T / "state").mkdir()
            (T / "pools" / "d23-p2list.json").write_text(json.dumps({"list": ["add", "xori", "srai", "bge"]}))
            for n in ("d23-pools.json", "d23-helpers.json"):
                (T / "pools" / n).write_text("{}")
            (T / "p2" / "cells" / "s2c-d23-add").mkdir(parents=True)          # running cell: a directory
            (T / "state" / "s2c-d23-srai.json").write_text("{}")             # a state file only
            lf = T / "l.log"
            with mock.patch.object(s2_launch, "STAGE", T), mock.patch.object(s2_launch, "STATE", T / "state"), \
                    mock.patch("sys.stdout"):
                q = s2_launch.build_queue(23, ["c"], [600], 600, 1, True, lf)
                self.assertEqual(q, [("c", "s2c-d23-xori", "xori"), ("c", "s2c-d23-bge", "bge")])
                self.assertIn("skipped existing C cells", lf.read_text())
                self.assertIn("s2c-d23-add", lf.read_text())
                for c in ("xori", "bge"):
                    (T / "p2" / "cells" / ("s2c-d23-" + c)).mkdir()
                self.assertEqual(s2_launch.build_queue(23, ["c"], [600], 600, 1, True, lf), [])   # all exist: empty
                (T / "pools" / "d23-pools.json").unlink()                    # other refusals unchanged
                self.assertIsNone(s2_launch.build_queue(23, ["c"], [600], 600, 1, True, lf))
                (T / "pools" / "d23-p2list.json").unlink()
                self.assertIsNone(s2_launch.build_queue(23, ["c"], [600], 600, 1, True, lf))
            # nothing existing was touched
            self.assertEqual((T / "state" / "s2c-d23-srai.json").read_text(), "{}")
            self.assertEqual(list((T / "p2" / "cells" / "s2c-d23-add").iterdir()), [])

    def test_stage_c_tools_never_restages_under_live_cells(self):
        want = {n: s2_launch.sha256_local(n) for n in s2_launch.C_SERVER_TOOLS}
        with mock.patch.object(s2_launch, "run") as run, mock.patch("sys.stdout"):
            with mock.patch.object(s2_launch, "staged_c_tools", return_value=want):
                self.assertEqual(s2_launch.stage_c_tools("eda-1", "d23"), 0)            # same bytes: skipped
            with mock.patch.object(s2_launch, "staged_c_tools", return_value={}), \
                    mock.patch.object(s2_launch, "live_c", return_value={"s2c-d23-add": "eda-4"}):
                self.assertEqual(s2_launch.stage_c_tools("eda-1", "d23"), 3)            # differ + live: refused
            run.assert_not_called()
            run.return_value = 0
            with mock.patch.object(s2_launch, "staged_c_tools", return_value={}), \
                    mock.patch.object(s2_launch, "live_c", return_value={}):
                self.assertEqual(s2_launch.stage_c_tools("eda-1", "d23"), 0)            # nothing live: staged
            run.assert_called_once()

    def test_alive_needle(self):
        self.assertTrue(s2_launch.alive(os.getpid()))
        self.assertFalse(s2_launch.alive(os.getpid(), "no-such-needle-s2c-d99"))
        self.assertFalse(s2_launch.alive(None))


class Stage1Draws(unittest.TestCase):
    """December 8 changes: draws 22-27, draw 21 void; stage-1 validity; early-ending cells (copies of the two
    stage-1 rehearsal cells; the originals are read only and only copied)."""
    REH = SP.STAGE1 / "tools-rehearsal" / "roots"

    def copy(self, t, name):
        src = self.REH / name / "client" / "cells" / ("a8-g-" + name)
        if not src.is_dir():
            self.skipTest("stage-1 rehearsal cell %s absent" % name)
        dst = Path(t, "a8-g-" + name)
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("h-model", "h2-model", "calls"))
        return dst

    def test_draws(self):
        self.assertEqual(SP.DRAWS, (22, 23, 24, 25, 26, 27))
        self.assertEqual(s2_bhs_server.DRAWS, list(SP.DRAWS))
        with self.assertRaises(SystemExit):
            s2_gather.cell_of(21, "add")
        self.assertEqual(s2_gather.cell_of(27, "slt"), ("stage-1", "a8-g-slt-27"))
        with mock.patch("sys.stdout"):
            self.assertEqual(s2_launch.main(["gather", "--draw", "21", "--dry"]), 2)
            self.assertEqual(s2_launch.main(["bhs", "--draw", "21", "--dry"]), 2)
            self.assertEqual(s2_show.main(["table", "--draw", "21"]), 2)
        with self.assertRaises(SystemExit):
            s2_gather.main(["gather", "--draw", "21"])

    def test_stage1_validity_reads_technically_valid_only(self):
        with tempfile.TemporaryDirectory() as t:
            Path(t, "acceptance.json").write_text(json.dumps(
                {"technically_valid": True, "width": {"reading": "not valid", "structurally_valid": False}}))
            Path(t, "audit-all8.json").write_text("{}")
            self.assertIs(s2_gather.stage1_valid(t)[0], True)
            Path(t, "acceptance.json").write_text(json.dumps({"technically_valid": False, "width": {"reading": "ok"}}))
            self.assertIs(s2_gather.stage1_valid(t)[0], False)

    def test_retry_proved_cell_few_helpers(self):
        with tempfile.TemporaryDirectory() as t:
            D = self.copy(t, "jalr-91")
            rec, hs = s2_gather.local_helpers(91, "jalr", D)
            self.assertEqual(rec["pair"]["reason"], "no_child:retry_proved_under_certified_h")
            self.assertEqual([h["candidate_id"] for h in hs],
                             ["h_serv_fetch_count_handshake", "h_serv_decode_matches_rvfi_insn"])
            times, how = s2_gather.bh_times(rec, None)          # retry credit: no stamp needed
            self.assertEqual(times, {"rd": None, "pc": 197.917})
            self.assertEqual(how, {"pc": "retry"})
            self.assertEqual(len(s2_gather.pool(hs, 91, 100)[0]), 0)   # certified after T: nothing in the pool
            self.assertEqual(len(s2_gather.pool(hs, 91, 450)[0]), 2)

    def test_final_credit_without_host_is_marked_not_stamped(self):
        with tempfile.TemporaryDirectory() as t:
            D = self.copy(t, "add-91")
            rec, hs = s2_gather.local_helpers(91, "add", D)
            self.assertEqual(len(hs), 4)
            times, how = s2_gather.bh_times(rec, None)
            self.assertEqual(how["rd"], "final-shared")              # call-end, never labelled a stamp
            rows = [{"event": "wrapper_start", "t": 1000.0},
                    {"event": "log", "t": 1018.87, "line": 'INFO (IPF057): 2.0.Hp: The property '
                     '"testbench.checker_inst.o_rd_wdata_match" was proven in 7.57 s.'}]
            with mock.patch.object(s2_gather, "stamps_rows", return_value=("p", rows)):
                times, how = s2_gather.bh_times(rec, "eda-3")
            F = rec["branches"]["shared"]["final"]["dispatch_t"]
            self.assertAlmostEqual(times["rd"], round(F + 18.87, 3), places=3)
            self.assertIn("determination stamp", how["rd"])

    def test_zero_helper_and_p0_complete_cells(self):
        with tempfile.TemporaryDirectory() as t:
            D = self.copy(t, "jalr-91")
            rec = json.loads((D / "cell.json").read_text())
            rec["b2"]["batch1"]["certified"] = []
            (D / "cell.json").write_text(json.dumps(rec))
            self.assertEqual(s2_gather.local_helpers(91, "jalr", D)[1], [])
            p0 = {"outcome": "natural_completion_p0", "server_cell": "/x", "stages": {"p0": {"end_t": 67.9}},
                  "all8": {"driving_rule": {"p0": {"rd": "proved", "pc": "proved"}}}}
            (D / "cell.json").write_text(json.dumps(p0))
            rec2, hs = s2_gather.local_helpers(91, "slt", D)
            self.assertEqual(hs, [])
            times, how = s2_gather.bh_times(rec2, None)
            self.assertEqual(times, {"rd": 67.9, "pc": 67.9})
            del p0["outcome"]                                      # no pair, no b2 and no P0 marker: refused
            (D / "cell.json").write_text(json.dumps(p0))
            with self.assertRaises(SystemExit):
                s2_gather.local_helpers(91, "slt", D)


class Substitution(unittest.TestCase):
    """December 8: draw 25's SLT is the registered repeat slt-28 (copies of the stage-1 rehearsal cell add-91 stand in
    for real records; nothing under stage-1 is written)."""
    SRC = SP.STAGE1 / "tools-rehearsal" / "roots" / "add-91" / "client" / "cells" / "a8-g-add-91"
    REG = {"root": "slt-28", "repeats": "slt-25", "series": "bh-only", "reason": "test"}

    def tree(self, t, draw, cases, valid=True, commit=None, root_draw=None):
        if not self.SRC.is_dir():
            self.skipTest("stage-1 rehearsal cell add-91 absent")
        for c in cases:
            rd = root_draw or draw
            D = Path(t, "tools-global", "roots", "%s-%d" % (c, rd), "client", "cells", "a8-g-%s-%d" % (c, rd))
            shutil.copytree(self.SRC, D, ignore=shutil.ignore_patterns("h-model", "h2-model", "calls"))
            rec = json.loads((D / "cell.json").read_text())
            rec["cell"] = D.name
            if commit:
                rec["expected_commit"] = rec["server_head"] = commit
                rec.setdefault("all8", {})["commit"] = commit
            (D / "cell.json").write_text(json.dumps(rec))
            acc = json.loads((D / "acceptance.json").read_text())
            acc["technically_valid"] = valid
            (D / "acceptance.json").write_text(json.dumps(acc))
        return Path(t)

    def patched(self, t):
        reg = Path(t, "tools-global", "registration-slt-28.json")
        subs = {(25, "slt"): dict(SP.SUBSTITUTES[(25, "slt")], registration=reg)}
        return reg, [mock.patch.object(SP, "STAGE1", Path(t)), mock.patch.dict(SP.SUBSTITUTES, subs, clear=True)]

    def run_patched(self, t, fn):
        reg, ps = self.patched(t)
        for p in ps:
            p.start()
        try:
            return fn(reg)
        finally:
            for p in reversed(ps):
                p.stop()

    def test_mapping_only_for_draw25_slt(self):
        self.assertEqual(list(SP.SUBSTITUTES), [(25, "slt")])
        self.assertEqual(SP.stage1_cell_dir(25, "slt").parts[-4:], ("slt-28", "client", "cells", "a8-g-slt-28"))
        self.assertEqual(SP.stage1_cell_dir(25, "add").parts[-4:], ("add-25", "client", "cells", "a8-g-add-25"))
        self.assertEqual(SP.stage1_cell_dir(26, "slt").parts[-4:], ("slt-26", "client", "cells", "a8-g-slt-26"))
        self.assertEqual(SP.stage1_cell_dir(22, "slt").parts[-4:], ("slt-22", "client", "cells", "a8-g-slt-22"))
        self.assertEqual(s2_gather.cell_of(25, "slt"), ("stage-1", "a8-g-slt-28"))
        self.assertNotIn(28, SP.DRAWS)
        for d in (22, 23, 24, 26, 27):
            self.assertIsNone(s2_gather.substitution(d, "slt"))

    def test_refusals(self):
        with tempfile.TemporaryDirectory() as t:
            def go(reg):
                with self.assertRaisesRegex(SystemExit, "registration file missing"):
                    s2_gather.substitution(25, "slt")
                reg.parent.mkdir(parents=True, exist_ok=True)
                reg.write_text(json.dumps(dict(self.REG, repeats="slt-24")))
                with self.assertRaisesRegex(SystemExit, "names root"):
                    s2_gather.substitution(25, "slt")
                reg.write_text(json.dumps(self.REG))
                with self.assertRaisesRegex(SystemExit, "no cell.json"):
                    s2_gather.substitution(25, "slt")
                self.tree(t, 25, ["slt"], valid=False, root_draw=28)
                with self.assertRaisesRegex(SystemExit, "not technically valid"):
                    s2_gather.substitution(25, "slt")
                ck = s2_gather.check(25)
                self.assertFalse(ck["ready_to_gather"])
                self.assertIn("REFUSED", ck["cells"]["slt"])
                with self.assertRaisesRegex(SystemExit, "not technically valid"):
                    s2_gather.gather(25, "eda-3", None)
            self.run_patched(t, go)

    def test_gather_uses_slt28_and_records_it(self):
        with tempfile.TemporaryDirectory() as t:
            def go(reg):
                self.tree(t, 25, [c for c in SP.CASES9 if c != "slt"], commit="b5c2476" + "0" * 33)
                self.tree(t, 25, ["slt"], commit="e2aa201" + "0" * 33, root_draw=28)
                bad = Path(t, "tools-global", "roots", "slt-25", "client", "cells", "a8-g-slt-25")
                bad.mkdir(parents=True)
                (bad / "cell.json").write_text("NOT JSON: the replaced cell must never be read")
                reg.parent.mkdir(parents=True, exist_ok=True)
                reg.write_text(json.dumps(self.REG))
                with mock.patch.object(s2_gather, "server_check",
                                       side_effect=lambda d, recs, local, host: {c: "mocked" for c in SP.CASES9}), \
                        mock.patch.object(s2_gather, "stamps_rows", return_value=("p", None)):
                    hdoc, pdoc, ldoc = s2_gather.gather(25, "eda-3", None)
                sub = hdoc["substitutions"]
                self.assertEqual(len(sub), 1)
                self.assertEqual((sub[0]["replaces"], sub[0]["used_root"], sub[0]["cell"]),
                                 ("slt-25", "slt-28", "a8-g-slt-28"))
                import hashlib
                self.assertEqual(sub[0]["registration_sha256"], hashlib.sha256(reg.read_bytes()).hexdigest())
                self.assertEqual(ldoc["substitutions"], sub)
                self.assertEqual(hdoc["cells"]["25/slt"]["cell"], "a8-g-slt-28")
                slt = [h for h in hdoc["helpers"] if h["case"] == "slt"]
                self.assertTrue(slt and all(h["cell"] == "a8-g-slt-28" and h["draw"] == 25 for h in slt))
                self.assertEqual(hdoc["stage1_commits"]["slt"]["expected_commit"][:7], "e2aa201")
                self.assertEqual(hdoc["stage1_commits"]["add"]["expected_commit"][:7], "b5c2476")
                self.assertEqual(len(hdoc["stage1_commit_ids"]), 2)
                p450, l450 = s2_gather.t450_docs(25, hdoc, ldoc)
                self.assertEqual(l450["substitutions"], sub)
            self.run_patched(t, go)

    def test_legacy_draw_format_unchanged(self):
        with tempfile.TemporaryDirectory() as t:
            def go(reg):
                self.tree(t, 22, SP.CASES9)
                with mock.patch.object(s2_gather, "server_check",
                                       side_effect=lambda d, recs, local, host: {c: "mocked" for c in SP.CASES9}), \
                        mock.patch.object(s2_gather, "stamps_rows", return_value=("p", None)):
                    hdoc, pdoc, ldoc = s2_gather.gather(22, "eda-3", None)
                self.assertEqual(sorted(hdoc), ["cells", "helpers"])
                self.assertNotIn("substitutions", ldoc)
            self.run_patched(t, go)


if __name__ == "__main__":
    unittest.main(verbosity=1)
