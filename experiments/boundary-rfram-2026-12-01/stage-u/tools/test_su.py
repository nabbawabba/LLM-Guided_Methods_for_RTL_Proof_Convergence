#!/usr/bin/env python3
"""Stage U offline tests (no ssh, no Jasper, no model). Each binding runs in its own subprocess (the wrapped tools
allow one binding per process).

  python3 -B -m unittest discover -s <stage-u/tools> -p test_su.py -v

  1. audited bytes: ri_local, ro_local, rp_con, rp_m2c2, sp.py, roster.json and nb0run.sh sha256 unchanged.
  2. BC / M1R: ru_local plan-check renders the six existing cases equal to ro_local plan-check in every field after
     normalising only ids (ro- / ru-) and areas (stage-o / stage-u); the three new cases pass Stage I's checks.
  3. M2-con learner: su_con's rp_con.plan_check render of each of the six existing cases equals plain rp_con's
     after normalising only ids (rp-c- / ru-c-) and areas (stage-p / stage-u/con); the retagged functions' source
     equals the original source with exactly the id literals replaced; ids, paths and the waiter rid are Stage U's.
  4. Global: for each of the six existing cases, a plan-only Cell under plain sp.py and under su_g.py's binding
     (temporary roots) has the same launcher namespace, target, widths, clock and record, except exactly: ids and
     areas (incl. the staged portable.json, which holds the server area), the four added server files, the tool map
     entries routed to the u entries, their sha256 rows, the recorded TARGET_MAP's three new keys and the random
     session id.
     The client tables gain exactly the three new entries.
  5. Server: ucase.apply on a fake lcpc chain adds exactly the three entries and refuses a changed table.
  6. Refusals: ru_local run of an existing case, su_g.py on a Stage P root, su_con on an existing case.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

T = Path(__file__).resolve().parent
U = T.parent
L = U.parent
PY = [sys.executable, "-B"]
AUDITED = {L / "stage-i/tools/ri_local.py": "eac5f665177005f443b63885c1887b85dc2de2cbea2e208fb77cf9a331d4ba91",
           L / "stage-p/tools-global/sp.py": "595cb7818df4848d60e6ef01ea49a5afbf453b90a7db9bcc1a91bff220702686",
           L / "stage-n/tools/nb0run.sh": "bee137ac2901180f8414568d2831d7b7a868db2eea2311d66b4e3a1e9f65ebf1"}
PREFIX = {L / "stage-p/tools/rp_con.py": "f05fcabe", L / "stage-p/tools/rp_m2c2.py": "895913c5",
          L / "stage-p/tools-global/roster.json": "1b2d242c"}
SIX = ("add", "xori", "srai", "jalr", "bge", "sw")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def py(code, *args):
    p = subprocess.run(PY + ["-c", code, *args], capture_output=True, text=True, cwd=str(L))
    if p.returncode:
        raise AssertionError(f"subprocess failed: {p.stderr[-3000:]}")
    return json.loads(p.stdout.strip().splitlines()[-1])


def norm(x, pairs):
    s = json.dumps(x, sort_keys=True, default=str)
    for a, b in pairs:
        s = s.replace(a, b)
    return json.loads(s)


def diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            out += diff(a.get(k, "<absent>"), b.get(k, "<absent>"), f"{path}/{k}")
        return out
    return [] if a == b else [path]


class Audited(unittest.TestCase):
    def test_bytes(self):
        for p, h in AUDITED.items():
            self.assertEqual(sha(p), h, p)
        for p, h in PREFIX.items():
            self.assertTrue(sha(p).startswith(h), p)


class BCM1(unittest.TestCase):
    def test_six_equal_stage_o(self):
        u = json.loads(subprocess.run(PY + [str(T / "ru_local.py"), "plan-check"], capture_output=True, text=True).stdout)
        o = json.loads(subprocess.run(PY + [str(L / "stage-o/tools/ro_local.py"), "plan-check"], capture_output=True,
                                      text=True).stdout)
        self.assertTrue(u["ok"], u["problems"])
        self.assertTrue(o["ok"])
        pu = [("/stage-u/", "/stage-X/"), ('"ru-', '"XX-'), ("/ru-", "/XX-"), (" ru-", " XX-")]
        po = [("/stage-o/", "/stage-X/"), ('"ro-', '"XX-'), ("/ro-", "/XX-"), (" ro-", " XX-")]
        self.assertEqual(len(o["cells"]), 12)
        for cell, v in o["cells"].items():
            self.assertEqual(diff(norm(v, po), norm(u["cells"]["ru-" + cell[3:]], pu)), [], cell)
        for c in ("andi", "sb", "slt"):
            for lab in ("bc", "m1r"):
                r = u["cells"][f"ru-{lab}-{c}-1"]
                self.assertTrue(all(r["checks"].values()), r["checks"])
                self.assertIn(f"serv_insn_{c} ", r["start"])
                self.assertIn(f"--driving-property {dict(andi='rd', sb='pc', slt='rd')[c]} --engine-jobs 8", r["start"])

    def test_refusals(self):
        code = textwrap.dedent("""
            import json, sys; sys.path.insert(0, sys.argv[1]); import ru_local as r
            r.bind_stage_u()
            out = {"existing": r.run("BC", "add", "eda-1", 1), "draw2": r.run("BC", "andi", "eda-1", 2)}
            try:
                r.cell_id("BC", "lw")
                out["lw"] = "accepted"
            except SystemExit as e:
                out["lw"] = str(e)
            print(json.dumps(out))""")
        out = py(code, str(T))
        self.assertIn("only the new cases", out["existing"]["refused"])
        self.assertIn("draw 2 only", out["draw2"]["refused"])
        self.assertIn("ru-<bc|m1r>", out["lw"])


RENDER_CON = textwrap.dedent("""
    import json, sys
    sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2])
    mode = sys.argv[3]
    if mode == "u":
        import su_con
        su_con.bind()
    import rp_con
    out = {c: rp_con.plan_check(c) for c in ("add", "xori", "srai", "jalr", "bge", "sw")}
    print(json.dumps(out, default=str))""")


class Con(unittest.TestCase):
    def test_six_equal_stage_p(self):
        p = py(RENDER_CON, str(L / "stage-p/tools"), str(T), "p")
        u = py(RENDER_CON, str(L / "stage-p/tools"), str(T), "u")
        pp = [("/stage-p/con/", "/X/"), ("stage-p/cells", "X/cells"), ("stage-p/tools/lfs_l", "X/tools/lfs_l"),
              ("rp-c-", "XX-c-")]
        pu = [("/stage-u/con/", "/X/"), ("stage-u/con/cells", "X/cells"), ("stage-u/con/tools/lfs_l", "X/tools/lfs_l"),
              ("ru-c-", "XX-c-")]
        for c in SIX:
            self.assertTrue(p[c]["ok"], p[c]["problems"])
            self.assertTrue(u[c]["ok"], u[c]["problems"])
            self.assertEqual(diff(norm(p[c], pp), norm(u[c], pu)), [], c)

    def test_retag_and_ids(self):
        code = textwrap.dedent("""
            import json, sys, inspect, textwrap
            sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2])
            import rp_con
            orig = {n: textwrap.dedent(inspect.getsource(f)) for n, f in (("cell_id", rp_con.cell_id),
                    ("global_paths", rp_con.global_paths), ("final_check", rp_con.final_check),
                    ("audit", rp_con.audit), ("plan_check", rp_con.plan_check), ("init", rp_con.Waiter.__init__))}
            import su_con, retag
            su_con.bind()
            new = {"cell_id": rp_con.cell_id, "global_paths": rp_con.global_paths, "final_check": rp_con.final_check,
                   "audit": rp_con.audit, "plan_check": rp_con.plan_check, "init": rp_con.Waiter.__init__}
            same = {}
            for n, f in new.items():
                reps = f.__stage_u_retag__["replacements"]
                want = orig[n]
                for a, b, k in reps:
                    want = want.replace(a, b)
                got = f.__stage_u_retag__["source"]
                same[n] = {"source_equals_original_with_only_id_literals": got == want, "replacements": reps,
                           "globals_are_rp_con": f.__globals__ is vars(rp_con)}
            root, gdir, server_cell, gcell = rp_con.global_paths("andi", 1)
            w = rp_con.Waiter("sb", 2, "eda-1")
            print(json.dumps({"same": same, "learner": rp_con.cell_id("BC", "andi", 8, 1), "gcell": gcell,
                              "server_cell": server_cell, "gdir": str(gdir), "rid": w.rid, "rec_dir": str(w.rec_dir),
                              "lcell": w.lcell, "area": rp_con.AREA, "finals": rp_con.FINALS_M2C,
                              "pin": rp_con.PIN, "con": str(rp_con.CON), "draws": rp_con.DRAWS,
                              "driver": rp_con.ri.DRIVER}))""")
        out = py(code, str(L / "stage-p/tools"), str(T))
        for n, v in out["same"].items():
            self.assertTrue(v["source_equals_original_with_only_id_literals"], n)
            self.assertTrue(v["globals_are_rp_con"], n)
        self.assertEqual(out["learner"], "ru-c-andi-1")
        self.assertEqual(out["gcell"], "ru-g-andi-1")
        self.assertTrue(out["server_cell"].endswith("artifacts/boundary-rfram-20261201/stage-u/global/andi-1/ru-g-andi-1"))
        self.assertTrue(out["gdir"].endswith("stage-u/tools-global/roots/andi-1/client/cells/ru-g-andi-1"))
        self.assertEqual((out["rid"], out["lcell"]), ("ru-m2c-sb-2", "ru-c-sb-2"))
        self.assertTrue(out["rec_dir"].endswith("stage-u/m2c/cells/ru-m2c-sb-2"))
        self.assertEqual(out["area"], "artifacts/boundary-rfram-20261201/stage-u/con")
        self.assertEqual(out["finals"], "artifacts/boundary-rfram-20261201/stage-u/con/finals-m2c")
        self.assertEqual(out["pin"]["commit"], "1b2a13830e6d4d4917b0760f2fc21c84bd8dbb32")
        self.assertEqual(out["draws"], [1, 2])
        self.assertEqual(out["driver"], {"add": "rd", "xori": "rd", "srai": "rd", "bge": "pc", "jalr": "pc",
                                         "sw": "pc", "andi": "rd", "sb": "pc", "slt": "rd"})

    def test_refusals(self):
        p = subprocess.run(PY + [str(T / "su_con.py"), "learn", "--case", "add", "--draw", "1", "--host", "eda-1"],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("invalid choice", p.stderr)
        p = subprocess.run(PY + [str(T / "su_con.py"), "learn", "--case", "andi", "--draw", "3", "--host", "eda-1"],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)


RENDER_G = textwrap.dedent("""
    import json, sys, os
    from pathlib import Path
    mode, case, tmp, L = sys.argv[1], sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
    if mode == "u":
        sys.path.insert(0, str(L / "stage-u/tools-global"))
        import su_g
        su_g.bind_u()
        sp = su_g.sp
        sp.CASES, sp.ROOT_NAMES = (case,), (f"{case}-1",)
        tag, area = "ru-g", "artifacts/boundary-rfram-20261201/stage-u/global/"
    else:
        import importlib.util
        spec = importlib.util.spec_from_file_location("sp", L / "stage-p/tools-global/sp.py")
        sp = importlib.util.module_from_spec(spec); sys.modules["sp"] = spec and sp; spec.loader.exec_module(sp)
        tag, area = "rp-g", sp.AREA_PREFIX
    sp.HERE, sp.ROSTER, sp.ROOTS = tmp, tmp / "roster.json", tmp / "roots"
    cfg = json.loads((L / "stage-p/tools-global/roots/add-1/config.json").read_text())
    cells = {}
    for n in sp.ROOT_NAMES:
        c, d = n.rsplit("-", 1)
        cells[n] = {"case": c, "cell": f"{tag}-{c}-{d}", "config": f"roots/{n}/config.json",
                    "outputs": f"roots/{n}/client", "server_area": area + n}
    name = f"{case}-1"
    (tmp / "roots" / name).mkdir(parents=True)
    (tmp / "roots" / name / "config.json").write_text(json.dumps(dict(cfg, server_area=area + name)))
    (tmp / "roster.json").write_text(json.dumps({"cells": cells}))
    r = sp.load_json(sp.ROSTER)
    e, cfg, out, portable, Cell = sp.bind(name, r, roots=sp.ROOTS, host="eda-4")
    c = Cell(sp.build_args(portable, cfg, case, "plan-only", out), case, cfg, out)
    rec = {k: v for k, v in c.record.items()}
    res = {"args": {k: str(v) for k, v in sorted(vars(c.a).items())}, "target": c.target, "jobs": c.jobs,
           "h_jobs": c.h_jobs, "tools_dir": str(c.tools),
           "tool_files": {n: sp.sha(p) for n, p in sorted(c.tool_files.items())}, "record": rec,
           "map": dict(portable.MAP), "fb_case": portable.fb.CASES[case], "target_map": portable.rp.TARGET_MAP[case],
           "tables": {"fb": dict(portable.fb.CASES), "tm": dict(portable.rp.TARGET_MAP),
                      "pc": list(portable.CASES), "mg": portable.mg.CELL_ID.pattern}}
    print(json.dumps(res, default=str, sort_keys=True))""")

ALLOWED_GLOBAL = {
    "/tool_files/bgcl8u.py", "/tool_files/lccwu.py", "/tool_files/pscwu.py", "/tool_files/ucase.py",
    "/map/b2_final.py", "/map/pair_final.py", "/map/longc.py", "/map/longh.py",
    "/record/prospective_siblings/tool_map/b2_final.py", "/record/prospective_siblings/tool_map/pair_final.py",
    "/record/prospective_siblings/tool_map/longc.py", "/record/prospective_siblings/tool_map/longh.py",
    "/record/prospective_siblings/tool_map/prem.py",
    "/record/prospective_siblings/sha256/bgcl8u.py", "/record/prospective_siblings/sha256/lccwu.py",
    "/record/prospective_siblings/sha256/pscwu.py", "/record/prospective_siblings/sha256/ucase.py",
    "/record/stage_l/sha256/bgcl8u.py", "/record/stage_l/sha256/lccwu.py", "/record/stage_l/sha256/pscwu.py",
    "/record/stage_l/sha256/ucase.py",
    "/record/stage_l/tool_map/b2_final.py", "/record/stage_l/tool_map/pair_final.py",
    "/record/stage_l/tool_map/longc.py", "/record/stage_l/tool_map/longh.py",
    "/tables/fb/andi", "/tables/fb/sb", "/tables/fb/slt", "/tables/tm/andi", "/tables/tm/sb", "/tables/tm/slt",
    "/tables/pc", "/tables/mg",
    "/record/role_study/target_map/andi", "/record/role_study/target_map/sb", "/record/role_study/target_map/slt",
    "/tool_files/portable.json",          # the staged server config: its server_area is the Stage U root's
    "/record/session_id"}                 # a fresh random session id per constructed cell


class Global(unittest.TestCase):
    def test_six_equal_stage_p(self):
        seen = set()
        for c in SIX:
            with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
                p = py(RENDER_G, "p", c, a, str(L))
                u = py(RENDER_G, "u", c, b, str(L))
                pp = [(a, "TMP"), ("rp-g-", "XX-g-"), ("stage-p/global/", "X/global/")]
                pu = [(b, "TMP"), ("ru-g-", "XX-g-"), ("stage-u/global/", "X/global/")]
                d = diff(norm(p, pp), norm(u, pu))
                d = [x for x in d if not x.startswith("/record/started_utc") and "utc" not in x.rsplit("/", 1)[-1]]
                extra = [x for x in d if x not in ALLOWED_GLOBAL]
                self.assertEqual(extra, [], c)
                seen |= set(d)
                self.assertEqual(u["map"], {"b2_final.py": "bgcl8u.py", "pair_final.py": "bgcl8u.py",
                                            "longc.py": "lccwu.py", "longh.py": "lccwu.py"})
                self.assertEqual(u["record"]["prospective_siblings"]["tool_map"]["prem.py"], "pscwu.py")
                self.assertEqual((p["fb_case"], p["target_map"]), (u["fb_case"], u["target_map"]))
                self.assertEqual(sorted(set(u["tables"]["fb"]) - set(p["tables"]["fb"])), ["andi", "sb", "slt"])
                self.assertTrue(all(u["tables"]["fb"][k] == v for k, v in p["tables"]["fb"].items()))
                self.assertTrue(all(u["tables"]["tm"][k] == v for k, v in p["tables"]["tm"].items()))
        print("\nglobal six-case differences (all allowed):", sorted(seen))

    def test_new_case_cell(self):
        with tempfile.TemporaryDirectory() as b:
            u = py(RENDER_G, "u", "sb", b, str(L))
        self.assertEqual((u["target"], u["fb_case"], u["jobs"], u["h_jobs"]), ("pc", "serv_insn_sb", 8, 8))
        self.assertIn("serv_insn_sb", u["args"]["case"])
        self.assertEqual(u["args"]["boundary"], "rf_ram")

    def test_refuses_stage_p_root(self):
        p = subprocess.run(PY + [str(U / "tools-global/su_g.py"), "verify", "--root", "add-1"], capture_output=True,
                           text=True)
        self.assertNotEqual(p.returncode, 0)


class Server(unittest.TestCase):
    def test_ucase(self):
        code = textwrap.dedent("""
            import json, sys, types
            sys.path.insert(0, sys.argv[1])
            fr = types.ModuleType("fixed_retry"); fr.CASES = {c: f"serv_insn_{c}" for c in ("add", "sw")}
            fsv = types.ModuleType("final_solve"); fsv.CASES = {c: f"serv_insn_{c}" for c in
                                                               ("add", "xori", "srai", "bge", "jalr", "sw")}
            fsv.fr = fr; fr.CASES = dict(fr.CASES, **fsv.CASES)
            longh = types.SimpleNamespace(fsv=fsv); longc = types.SimpleNamespace(fr=fr, longh=longh)
            lcpc = types.ModuleType("lcpc"); lcpc.longc = longc
            sys.modules.update(lcpc=lcpc, final_solve=fsv, fixed_retry=fr)
            import ucase
            out = {"applied": ucase.apply(), "fsv": dict(fsv.CASES), "fr": dict(fr.CASES)}
            fsv.CASES["andi"] = "serv_insn_other"
            try:
                ucase.apply(); out["conflict"] = "accepted"
            except SystemExit as e:
                out["conflict"] = str(e)
            print(json.dumps(out))""")
        out = py(code, str(U / "tools-global/server"))
        want = {c: f"serv_insn_{c}" for c in ("add", "xori", "srai", "bge", "jalr", "sw", "andi", "sb", "slt")}
        self.assertEqual(out["fsv"], want)
        self.assertEqual(out["fr"], want)
        self.assertIn("already maps andi", out["conflict"])

    def test_entries_run_stage_p_bytes(self):
        for e in ("bgcl8", "lccw", "pscw"):
            src = (U / "tools-global/server" / f"{e}u.py").read_text()
            self.assertIn(f'ucase.run_entry("{e}.py")', src)
            self.assertNotIn("import prem", src)


if __name__ == "__main__":
    unittest.main()
