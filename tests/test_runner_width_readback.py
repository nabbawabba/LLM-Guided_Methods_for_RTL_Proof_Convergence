"""Opt-in width readback of the fresh-width feature pin (no Jasper: a fake jg completes the run)."""
import json
from pathlib import Path
import tempfile
import textwrap
import unittest

from civ import runner
from civ.runner import run


class WidthReadbackTests(unittest.TestCase):
    def fixture(self, root):
        root = Path(root)
        (root / "bin").mkdir()
        fake = root / "bin" / "jg"
        fake.write_text("#!/usr/bin/env python3\n" + textwrap.dedent('''
            from pathlib import Path
            Path('script-completed').write_text('complete')
        '''))
        fake.chmod(0o755)
        (root / "cadencerc").write_text('export PATH="%s:$PATH"\n' % (root / "bin"))
        script = root / "fixture.tcl"
        script.write_text("# fixture\n")
        return script

    def launch(self, result):
        return (Path(result["run_dir"]) / "launch.tcl").read_text()

    def test_default_is_the_plain_launcher(self):
        with tempfile.TemporaryDirectory() as root:
            result = run(self.fixture(root), "plain", workspace_root=root)
            text = self.launch(result)
            self.assertNotIn("get_proofgrid", text)
            self.assertNotIn(runner.WIDTH_READBACK_FILE, text)
            manifest = json.loads((Path(result["run_dir"]) / "manifest.json").read_text())
            self.assertNotIn("width_readback", manifest)
            self.assertEqual(manifest["engine_jobs"], 2)
            lines = text.splitlines()
            self.assertEqual(lines[1:3], ["set ::civ::engine_jobs 2", "civ::limits"])
            self.assertTrue(lines[3].startswith("if {[catch {source "))

    def test_opt_in_reads_back_around_the_script(self):
        with tempfile.TemporaryDirectory() as root:
            for jobs in (2, 8):
                with self.subTest(jobs=jobs):
                    result = run(self.fixture(root) if jobs == 2 else Path(root) / "fixture.tcl", "wr-%d" % jobs,
                                 jobs=jobs, workspace_root=root, width_readback=True)
                    self.assertEqual(result["outcome"], "completed")
                    lines = self.launch(result).splitlines()
                    limits = lines.index("civ::limits")
                    self.assertEqual(lines[limits - 1], "set ::civ::engine_jobs %d" % jobs)
                    start = runner.width_readback_tcl("start", jobs)
                    end = runner.width_readback_tcl("end", jobs)
                    self.assertEqual(lines[limits + 1:limits + 1 + len(start)], start)
                    self.assertTrue(lines[limits + 1 + len(start)].startswith("if {[catch {source "))
                    done = [i for i, l in enumerate(lines) if l.startswith('set done [open "script-completed"')][0]
                    self.assertEqual(lines[done - len(end):done], end)
                    self.assertEqual(lines[done - len(end) - 1], "}")
                    self.assertIn("requested=%d " % jobs, start[-1])
                    manifest = json.loads((Path(result["run_dir"]) / "manifest.json").read_text())
                    self.assertEqual((manifest["engine_jobs"], manifest["width_readback"]),
                                     (jobs, runner.WIDTH_READBACK_FILE))


if __name__ == "__main__":
    unittest.main()
