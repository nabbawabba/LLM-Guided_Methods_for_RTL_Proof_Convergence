"""Offline tests of the stage-1 tools (no ssh, no Jasper, no model).  python3 -B -m unittest test_a8 (from tools/)."""
import ast
import json
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest

HERE = Path(__file__).resolve().parent
M = HERE.parent / "m"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "server"))
import a8w  # noqa: E402
import a8_audit  # noqa: E402
import a8guard  # noqa: E402


def func_src(path, name, cls=None):
    src = Path(path).read_text()
    for node in ast.walk(ast.parse(src)):
        if cls and isinstance(node, ast.ClassDef) and node.name == cls:
            for n in node.body:
                if isinstance(n, ast.FunctionDef) and n.name == name:
                    return textwrap.dedent(ast.get_source_segment(src, n, padded=True))
        if not cls and isinstance(node, ast.FunctionDef) and node.name == name and node.col_offset == 0:
            return ast.get_source_segment(src, node)
    raise KeyError(name)


def apply(src, reps):
    for a, b, n in reps:
        if src.count(a) != n:
            raise AssertionError((a, src.count(a)))
        src = src.replace(a, b)
    compile(src, "patched", "exec")
    return src


class Patches(unittest.TestCase):
    def test_longh_check_bound_to_final_jobs_with_readback(self):
        src = func_src(M / "report-evaluation-2026-11-30/combined-width/acceptance/bundle/frozen/serv-role-study-2026-11-29"
                       "/m2/longh.py", "check")
        new = apply(src, a8w.LONGH)
        self.assertNotIn('!= 2', new)
        self.assertIn("cti.width_problems(result, manifest, fr.FINAL_JOBS)", new)

    def test_siblong_check_bound_to_final_jobs_with_readback(self):
        src = func_src(M / "boundary-rfram-2026-12-01/stage-p/tools-global/server/prem.py", "check", "SibLong")
        new = apply(src, [(a.replace("\n", "\n    "), b.replace("\n", "\n    "), n) for a, b, n in a8w.SIBLONG])
        self.assertIn("cti.width_problems(result, manifest, fr.FINAL_JOBS)", new)

    def test_widths_refuses_an_unknown_fixed_retry(self):
        class FR:
            FINAL_JOBS, WIDTH_READBACK = 4, False
        with self.assertRaises(SystemExit):
            a8w.widths(FR)
        FR.FINAL_JOBS = 2
        a8w.widths(FR)
        self.assertEqual((FR.FINAL_JOBS, FR.WIDTH_READBACK), (8, True))


class Con(unittest.TestCase):
    def test_no_helper_rule_applies_to_the_waiter_source(self):
        import a8_con   # noqa: F401  (pins checked at import)
        src = func_src(M / "boundary-rfram-2026-12-01/stage-p/tools/rp_con.py", "wait_and_launch", "Waiter")
        dedent = [("\n".join(x[4:] if x.startswith("    ") else x for x in a.split("\n")),
                   "\n".join(x[4:] if x.startswith("    ") else x for x in b.split("\n")), n) for a, b, n in a8_con.NO_HELPER]
        new = apply(src, dedent)
        self.assertIn('A8_OPTIONS["no_helper_final"]', new)
        self.assertIn('if spec["certificates"] else "") + f"--offset', new)


class Audit(unittest.TestCase):
    def test_remote_script_compiles_and_flags_widths(self):
        compile(a8_audit.REMOTE, "remote", "exec")
        self.assertIn("manifest engine_jobs", a8_audit.REMOTE)

    def test_server_path_problems(self):
        ok = f"{a8guard.SERVER_ROOT}/stage-1/global/add-21/tools"
        bad = a8guard.SITE_ROOT + "/artifacts/boundary-rfram-20261201/x"
        self.assertEqual(a8guard.server_path_problems(f"cat {ok} > {bad}"), [bad])


class Guard(unittest.TestCase):
    def test_guard_refuses_writes_outside_the_root(self):
        code = ("import sys; sys.path.insert(0, %r); import a8guard; a8guard.install(); "
                "open(%r, 'w')" % (str(HERE), str(a8guard.PROJECT / "boundary-rfram-2026-12-01" / "a8-guard-probe")))
        r = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("stage-1 guard", r.stderr)
        self.assertFalse((a8guard.PROJECT / "boundary-rfram-2026-12-01" / "a8-guard-probe").exists())


class Roster(unittest.TestCase):
    def test_roster_and_configs(self):
        r = json.loads((HERE.parent / "tools-global" / "roster.json").read_text())
        self.assertEqual(len(r["cells"]), 36)                      # draws 21 (void), 22, 23, 24
        for n, e in r["cells"].items():
            case, d = n.rsplit("-", 1)
            self.assertEqual(e["cell"], f"a8-g-{case}-{d}")
            cfg = json.loads((HERE.parent / "tools-global" / e["config"]).read_text())
            self.assertEqual((cfg["h_proof_jobs"], cfg["worktree"], cfg["commit"][:7]),
                             (8, "worktrees/all8-rerun-20261207", "b5c2476"))
            self.assertTrue(cfg["server_area"].startswith("artifacts/all8-rerun-20261207/stage-1/global/"))


if __name__ == "__main__":
    unittest.main()
