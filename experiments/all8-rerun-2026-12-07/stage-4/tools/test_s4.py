#!/usr/bin/env python3
"""Offline tests of the stage-4 tools (no server, no model, no Jasper). Reads old stage folders as data only.

  python3 -B tools/test_s4.py [-v]

Covers: s4_local renders against the stored Stage AI / Stage U / Stage O renders (only ids, areas and the peer path
may differ), the peer copy, id and repeat guards, write locations; s4b0run.sh dry commands and refusals (scratch copy);
s4_width.py on a synthetic run store (8 passes; 2 anywhere fails); s4_check.py settings comparison and width checks on
Stage AI's own records (identical passes; one changed setting or one 2-job call fails); dispatcher helpers (marker
parsing without trailing newlines, pgrep self-match, host choice); the reader's B0 validity.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent
L = STAGE.parent.parent / "boundary-rfram-2026-12-01"
sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOLS))
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
A = FP + "/artifacts/all8-rerun-20261207/stage-4"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


PLAN = {}


def plan():
    if not PLAN:
        r = subprocess.run([sys.executable, "-B", str(TOOLS / "s4_local.py"), "plan-check"], capture_output=True,
                           text=True)
        PLAN.update(json.loads(r.stdout))
    return PLAN


def norm(render, prefix, draw, area_old, local_old):
    s = json.dumps({k: v for k, v in render.items() if k not in ("checks", "peer")}, sort_keys=True)
    s = re.sub(rf"\b{prefix}-(bc|m1r)-([a-z]+)-{draw}\b", r"<ID:\1-\2>", s)
    s = s.replace(area_old, "<AREA>").replace(local_old, "<LOCAL>")
    d = json.loads(s)
    if d.get("unattended_argv"):
        d["unattended_argv"][0] = "<python>"
    return d


class Renders(unittest.TestCase):
    def test_plan_check_ok(self):
        p = plan()
        self.assertTrue(p["ok"], p["problems"])
        self.assertEqual(len(p["cells"]), 54)
        self.assertTrue(all(p["stage_4"].values()), p["stage_4"])

    def test_renders_equal_old_stages(self):
        p = plan()
        refs = [(L / "stage-ai/preflight/rai-plan-check.json", "rai", 3, "artifacts/boundary-rfram-20261201/stage-ai",
                 str(L / "stage-ai")),
                (L / "stage-u/preflight/ru-plan-check.json", "ru", 1, "artifacts/boundary-rfram-20261201/stage-u",
                 str(L / "stage-u")),
                (L / "stage-o/preflight/plan-check.json", "ro", 1, "artifacts/boundary-rfram-20261201/stage-o",
                 str(L / "stage-o"))]
        n = 0
        for path, prefix, draw, area, local in refs:
            ref = json.loads(path.read_text())
            for cell, r in ref["cells"].items():
                _, lab, case, _ = cell.split("-")
                for d in (41, 42, 43):
                    mine = p["cells"][f"a8-{lab}-{case}-{d}"]
                    a = norm(r, prefix, draw, area, local)
                    b = norm(mine, "a8", d, "artifacts/all8-rerun-20261207/stage-4", str(STAGE))
                    diff = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
                    self.assertEqual(diff, [], f"{path.name}:{cell} vs draw {d}: " +
                                     json.dumps({k: [a.get(k), b.get(k)] for k in diff})[:800])
                    n += 1
        self.assertEqual(n, (18 + 18 + 12) * 3)

    def test_peer_copy_identical(self):
        old, new = L / "stage-i/client", STAGE / "client"
        files = sorted(x.relative_to(old) for x in old.rglob("*") if x.is_file() and ".git" not in x.parts)
        self.assertGreater(len(files), 50)
        for f in files:
            self.assertEqual(sha(old / f), sha(new / f), str(f))
        civ = sorted(p.name for p in (new / "src/civ").glob("*.py"))
        self.assertEqual(civ, sorted(p.name for p in (old / "src/civ").glob("*.py")))

    def test_copied_tools_byte_identical(self):
        for n in ("ri_local.py", "ri_report.py", "ri_show.py", "fw_attrib.py", "fwwidth.py", "lfi_attrib.py",
                  "lfs_i.py", "lfs_w8.py", "sessiontime.py"):
            self.assertEqual(sha(TOOLS / n), sha(L / "stage-i/tools" / n), n)
        self.assertEqual(sha(TOOLS / "ro_show.py"), sha(L / "stage-o/tools/ro_show.py"))
        self.assertEqual(sha(STAGE / "bin/ssh"), sha(L / "stage-z/bin/ssh"))


class Guards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import s4_local
        s4_local.bind_stage_4()
        cls.m = s4_local

    def test_ids(self):
        m = self.m
        self.assertEqual(m.cell_id("M1R", "slt", 8, 43), "a8-m1r-slt-43")
        for d in (1, 2, 3, 4, 5, 40, 44, 50, 54):
            with self.assertRaises(SystemExit):
                m.cell_id("BC", "add", 8, d)
        with self.assertRaises(SystemExit):
            m.cell_id("BC", "add", 2, 41)
        with self.assertRaises(SystemExit):
            m.cell_id("BC", "lw", 8, 41)
        self.assertEqual(m.parse_cell("a8-bc-sb-42"), ("BC", "sb", 42))
        for bad in ("rai-bc-sb-3", "a8-bc-sb-3", "a8-b0-sb-41", "a8-bc-sb"):
            with self.assertRaises(SystemExit):
                m.parse_cell(bad)
        self.assertEqual(len(m.ALL_CELLS), 54)

    def test_repeat_refused_without_attempt(self):
        before = sorted(os.listdir(STAGE))
        out = self.m.run("BC", "bge", "eda-x", 51)
        self.assertIn("refused", out)
        self.assertEqual(sorted(os.listdir(STAGE)), before)

    def test_server_path_guard(self):
        ok = self.m.server_path_ok
        self.assertTrue(ok(A + "/cells/a8-bc-add-41"))
        self.assertFalse(ok(A + "/../stage-1/x"))
        self.assertFalse(ok(FP + "/artifacts/boundary-rfram-20261201/stage-ai/cells/x"))
        self.assertFalse(ok(FP + "/artifacts/all8-rerun-20261207/stage-40/x"))

    def test_write_locations(self):
        for label in ("BC", "M1R"):
            for case in ("add", "slt"):
                w = self.m.write_locations(label, case)
                self.assertEqual(w["problems"], [], w)
        self.assertNotIn("launch_cell", sys.modules)


class B0Script(unittest.TestCase):
    S = TOOLS / "s4b0run.sh"

    def sh(self, *args, env=None, script=None):
        r = subprocess.run(["bash", str(script or self.S), *args], capture_output=True, text=True,
                           env=dict(os.environ, **(env or {})))
        return r.returncode, r.stdout.strip()

    def test_dry_command(self):
        for d in (41, 42, 43):
            rc, out = self.sh("b", "sb", "1800", str(d), env={"S4B0_DRY": "1"})
            self.assertEqual(rc, 0)
            self.assertEqual(out, f"PYTHONPATH={FP}/worktrees/boundary-rfram-20261201/src python3 -B -m civ.serv_b0 run "
                                  f"--case serv_insn_sb --workspace {FP} --cill-exp {FP}/references/cill-exp --out "
                                  f"{A}/b0-1800-d{d}/serv_insn_sb --seconds 1800 --jobs 8")
        rc, out = self.sh("b", "sb", "60", "0", env={"S4B0_DRY": "1"})
        self.assertEqual((rc, out.split("--out ")[1].split()[0]), (0, f"{A}/rehearsal-b0-60/serv_insn_sb"))

    def test_same_command_as_stage_ai_except_out(self):
        # Stage AI's recorded B0 command for SB (call.json on the server, copied into tests/ as a fixture by preflight)
        fx = STAGE / "preflight" / "ref-b0-commands.json"
        if not fx.is_file():
            self.skipTest("fixture preflight/ref-b0-commands.json not written yet (s4 preflight step)")
        ref = json.loads(fx.read_text())
        for c, cmd in ref.items():
            rc, out = self.sh("b", c, "1800", "42", env={"S4B0_DRY": "1"})
            self.assertEqual(re.sub(r"--out \S+ ", "--out <OUT> ", out), re.sub(r"--out \S+ ", "--out <OUT> ", cmd))

    def test_refusals(self):
        for args in (("b", "sb", "3600", "41"), ("b", "sb", "60", "41"), ("b", "sb", "1800", "3"),
                     ("b", "sb", "1800", "0"), ("b", "sb", "1800"), ("b", "lw", "1800", "41"), ("x", "sb", "1800", "41")):
            rc, out = self.sh(*args)
            self.assertEqual(rc, 2, (args, out))

    def test_second_launch_and_head_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = Path(tmp) / "s.sh"
            s.write_text(re.sub(r"(?m)^FP=.*$", f"FP={tmp}/fp", self.S.read_text()))
            calls = Path(tmp) / "fp/artifacts/all8-rerun-20261207/stage-4/b0-1800-d41-calls/sw"
            calls.mkdir(parents=True)
            (calls / "call.started").write_text("earlier launch")
            rc, out = self.sh("b", "sw", "1800", "41", script=s)
            self.assertEqual(rc, 3, out)
            self.assertEqual((calls / "call.started").read_text(), "earlier launch")
            rc, out = self.sh("b", "add", "1800", "41", script=s)
            self.assertEqual(rc, 4, out)
            self.assertFalse((calls.parent / "add" / "call.started").exists())


class Width(unittest.TestCase):
    def setUp(self):
        import s4_width
        self.w = s4_width
        self.tmp = tempfile.mkdtemp()
        self.ws = Path(self.tmp)
        self.root = self.ws / "artifacts/all8-rerun-20261207/stage-4/cells/a8-bc-add-41"
        self.root.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_dir(self, rid, jobs=8, launch=None, readback=None, jg=None, script=None, declare_rb=False):
        d = self.ws / "artifacts/runs" / rid
        (d / "jgproject").mkdir(parents=True)
        (d / "manifest.json").write_text(json.dumps({"run_id": rid, "engine_jobs": jobs, "width_readback": declare_rb,
                                                     "script": str(script or self.root / "job/phases/x/run.tcl")}))
        (d / "launch.tcl").write_text(f"source x\nset ::civ::engine_jobs {launch if launch is not None else jobs}\n"
                                      "civ::limits\n")
        if readback is not None:
            (d / "width-readback.txt").write_text(f"at=start requested={readback} max_jobs={readback} "
                                                  f"max_local_jobs={readback}\nat=end requested={readback} "
                                                  f"max_jobs={readback} max_local_jobs={readback}")
        (d / "jgproject/jg.log").write_text(f"    max engine jobs                    = auto (max {jg or jobs})\n")
        return d

    def test_all_eight_passes(self):
        self.run_dir("20261208T010000Z-a")
        self.run_dir("20261208T010100Z-b", readback=8, declare_rb=True)
        self.run_dir("20261208T010200Z-other", jobs=2, script=self.ws / "elsewhere/run.tcl")   # not under the root
        out = self.w.check(str(self.ws), [str(self.root)], 8, None, 2, ["20261208T010000Z-a"])
        self.assertTrue(out["ok"], out["problems"])
        self.assertEqual(out["runs"], 2)

    def test_any_two_fails(self):
        cases = {"manifest": dict(jobs=2, launch=8, jg=8), "launch": dict(launch=2), "readback": dict(readback=2),
                 "jglog": dict(jg=2)}
        for name, kw in cases.items():
            shutil.rmtree(self.ws / "artifacts/runs", ignore_errors=True)
            self.run_dir("20261208T010000Z-ok")
            self.run_dir("20261208T010500Z-" + name, **kw)
            out = self.w.check(str(self.ws), [str(self.root)], 8)
            self.assertFalse(out["ok"], name)
            self.assertTrue(any(name[:4] in p.lower() or "jg.log" in p or "readback" in p for p in out["problems"]),
                            (name, out["problems"]))

    def test_missing_records_fail(self):
        out = self.w.check(str(self.ws), [str(self.root)], 8, None, 1)
        self.assertFalse(out["ok"])
        self.run_dir("20261208T010000Z-a", declare_rb=True)            # readback declared but absent
        out = self.w.check(str(self.ws), [str(self.root)], 8, None, 1, ["missing-run"])
        self.assertFalse(out["ok"])
        self.assertEqual(len(out["problems"]), 2, out["problems"])

    def test_since_and_cli_exit(self):
        self.run_dir("20261201T000000Z-old", jobs=2)
        self.run_dir("20261208T010000Z-new")
        out = self.w.check(str(self.ws), [str(self.root)], 8, "20261208T000000Z")
        self.assertTrue(out["ok"], out["problems"])
        r = subprocess.run([sys.executable, "-B", str(TOOLS / "s4_width.py"), "--ws", str(self.ws), "--root",
                            str(self.root)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)                              # the old 2-job run is found without --since


def as_stage4(arm, case, draw=41):
    """A Stage AI cell's records re-labelled as if they were a stage-4 cell (ids, areas, block name): the shape a
    real stage-4 cell has, built from data, for the comparison tests."""
    src = L / "stage-ai"
    old, new = f"rai-{arm}-{case}-3", f"a8-{arm}-{case}-{draw}"
    rep = [(old, new), ("artifacts/boundary-rfram-20261201/stage-ai", "artifacts/all8-rerun-20261207/stage-4"),
           (str(src), str(STAGE))]

    def conv(obj):
        s = json.dumps(obj)
        for a, b in rep:
            s = s.replace(a, b)
        return json.loads(s)
    fresh = conv(json.loads((src / "cells" / old / "fresh.json").read_text()))
    fresh["stage_4"] = dict(fresh.pop("stage_ai"), draw=draw)
    launcher = conv(json.loads((src / "runs" / old / "cell.json").read_text()))
    result = conv(json.loads((src / "runs" / old / "result.json").read_text()))
    return new, fresh, launcher, result


class Check(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import s4_check
        cls.c = s4_check

    def ref(self, arm, case):
        src = L / "stage-ai"
        cell = f"rai-{arm}-{case}-3"
        return cell, {"fresh": json.loads((src / "cells" / cell / "fresh.json").read_text()),
                      "launcher": json.loads((src / "runs" / cell / "cell.json").read_text()), "runs": str(src / "runs")}

    def test_identical_settings_pass_for_all_18(self):
        for arm in ("bc", "m1r"):
            for case in ("add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"):
                cell, fresh, launcher, result = as_stage4(arm, case)
                ref_cell, ref = self.ref(arm, case)
                rows, diff = self.c.compare_settings({"fresh": fresh, "launcher": launcher, "runs": str(STAGE / "runs")},
                                                     ref, cell, ref_cell)
                self.assertEqual(diff, [], (cell, {k: rows[k] for k in diff}))
                self.assertGreaterEqual(len(rows), 55)
                self.assertEqual(self.c.fixed_checks(fresh, launcher), [], cell)
                wp, n, _ = self.c.width_local(cell, fresh, result, None)
                self.assertEqual(wp, [], cell)
                self.assertGreaterEqual(n, 1)

    def test_changed_setting_detected(self):
        cell, fresh, launcher, result = as_stage4("m1r", "add")
        ref_cell, ref = self.ref("m1r", "add")
        for mutate, key in ((lambda f, l: l.__setitem__("max_turns", 3), "launcher.max_turns"),
                            (lambda f, l: f["fresh_width_local"].__setitem__("residual_depth", 2),
                             "fresh_width_local.residual_depth"),
                            (lambda f, l: l["preflight"]["commands"].__setitem__(
                                "init", l["preflight"]["commands"]["init"].replace(" --enable-prev", "")),
                             "command.init"),
                            (lambda f, l: l["preflight"]["claude"].__setitem__("version", "9.9.9"), "claude_version"),
                            (lambda f, l: f["policy"].__setitem__("learning_seconds", 650.0),
                             "policy.learning_seconds")):
            f2, l2 = copy.deepcopy(fresh), copy.deepcopy(launcher)
            mutate(f2, l2)
            _, diff = self.c.compare_settings({"fresh": f2, "launcher": l2, "runs": str(STAGE / "runs")}, ref, cell,
                                              ref_cell)
            self.assertIn(key, diff)

    def test_two_job_call_detected(self):
        cell, fresh, launcher, result = as_stage4("m1r", "add")
        r2 = copy.deepcopy(result)
        r2["native_calls"]["calls"][0]["engine_jobs"] = 2
        wp, _, _ = self.c.width_local(cell, fresh, r2, None)
        self.assertTrue(any(p.startswith("W1") for p in wp), wp)
        f2 = copy.deepcopy(fresh)
        f2["final"]["report"]["parts"]["cut"]["call"]["engine_jobs"] = 2
        wp, _, _ = self.c.width_local(cell, f2, result, None)
        self.assertTrue(any(p.startswith("W2") for p in wp), wp)
        f3 = copy.deepcopy(fresh)
        f3["final"]["prove_limit_seconds"] += 1
        self.assertTrue(self.c.fixed_checks(f3, launcher))

    def test_since_of(self):
        self.assertEqual(self.c.since_of("2026-12-08T03:04:05.1+00:00"), "20261208T020405Z")
        self.assertIsNone(self.c.since_of(None))


class Dispatcher(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import s4
        cls.s = s4

    def test_marker_parse_without_trailing_newline(self):
        call = json.dumps({"rc": 0, "engine_jobs": 8})
        text = ("\n@@41 sb dir\n2026-12-08T01:00:00Z eda-1 load=1 pid=9 draw=41\n@@json\n" + call + "@@end\n"
                "\n@@41 add nodir\n\n@@json\n\n@@end\n"
                "\n@@42 sw dir\nstarted-no-newline@@json\n\n@@end")
        r = self.s.parse_b0_state(text)
        self.assertEqual(r[(41, "sb")][2], {"rc": 0, "engine_jobs": 8})
        self.assertTrue(r[(41, "sb")][0])
        self.assertEqual(r[(41, "add")], [False, "", None])
        self.assertEqual(r[(42, "sw")][1], "started-no-newline")
        self.assertIsNone(r[(42, "sw")][2])

    def test_pgrep_cannot_match_itself(self):
        q = self.s.b0_pgrep("sb", 41)
        pat = re.search(r"pgrep -f '([^']+)'", q).group(1)
        self.assertIsNone(re.search(pat, q))                          # the remote shell's own command line
        self.assertIsNotNone(re.search(pat, f"bash {A}/b0-tools/s4b0run.sh b sb 1800 41 3"))
        self.assertIsNone(re.search(pat, f"bash {A}/b0-tools/s4b0run.sh b sb 1800 42 3"))

    def test_choose(self):
        s = self.s
        s.CFG.update(load_max=24.0, per_host=3)
        loads = {"eda-1": 5.0, "eda-2": 1.0, "eda-3": 30.0, "eda-4": 2.0}
        live = {"x": {"kind": "local", "host": "eda-2"}}
        self.assertEqual(s.choose("local", live, loads)[0], "eda-4")      # eda-2 lane busy, eda-3 too loaded
        self.assertEqual(s.choose("b0", live, loads)[0], "eda-2")
        live = {f"b{i}": {"kind": "b0", "host": "eda-2"} for i in range(3)}
        self.assertEqual(s.choose("b0", live, loads)[0], "eda-4")         # per-host cap 3
        full = {f"l{h}": {"kind": "local", "host": h} for h in s.HOSTS}
        self.assertIsNone(s.choose("local", full, loads)[0])

    def test_names_and_commands(self):
        s = self.s
        self.assertEqual(s.name_of("m1", "add", 41), "a8-m1r-add-41")
        self.assertEqual(s.name_of("b0", "sb", 43), "a8-b0-sb-43")
        argv = s.local_argv("bc", "slt", 42, "eda-3")
        self.assertEqual(argv[2:], [str(TOOLS / "s4_local.py"), "run", "--label", "BC", "--case", "slt", "--draw", "42",
                                    "--host", "eda-3"])
        self.assertIn(f"bash {A}/b0-tools/s4b0run.sh b sb 1800 41 5 ", s.b0_cmd("sb", 41, 5))
        self.assertTrue(s.b0_cmd("sb", 41, 5).startswith("cd /; setsid nohup "))

    def test_no_argument_prints_help_only(self):
        r = subprocess.run([sys.executable, "-B", str(TOOLS / "s4.py")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertIn("Stage 4 launcher", r.stdout)


class Reader(unittest.TestCase):
    def test_b0_row_validity(self):
        import s4_show
        call = {"rc": 0, "audit_rc": 0, "engine_jobs": 8, "draw": 41, "host": "eda-1",
                "worktree_head": s4_show.PIN_B0, "worktree_clean": "yes"}
        b0 = {"classification": {"engine_jobs": 8, "targets": {
            "x.o_rd_wdata_match": {"label": "proven", "determined_seconds_from_anchor": 7.2},
            "x.o_pc_wdata_match": {"label": "undetermined", "determined_seconds_from_anchor": None}}},
              "run": {"run_id": "r"}}
        audit = {"status": "admissible", "classification_matches": True}
        blobs = {(41, "sb", "call"): json.dumps(call), (41, "sb", "b0"): json.dumps(b0),
                 (41, "sb", "audit"): json.dumps(audit), (41, "sb", "started"): "t eda-1"}
        r = s4_show.b0_row(blobs, 41, "sb")
        self.assertEqual((r["valid"], r["rd"], r["pc"]), (True, 7.2, None))
        call2 = dict(call, engine_jobs=2)
        r = s4_show.b0_row({**blobs, (41, "sb", "call"): json.dumps(call2)}, 41, "sb")
        self.assertFalse(r["valid"])
        r = s4_show.b0_row({**blobs, (41, "sb", "call"): json.dumps(dict(call, draw=42))}, 41, "sb")
        self.assertFalse(r["valid"])
        self.assertEqual(s4_show.parse_blobs("@@41 sb call\n{}\n@@41 sb b0\n"), {(41, "sb", "call"): "{}",
                                                                              (41, "sb", "b0"): ""})


if __name__ == "__main__":
    unittest.main()
