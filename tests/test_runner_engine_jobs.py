"""Engine jobs per run: default 2, accepted 1..8, refused otherwise; manifest, launch.tcl and support Tcl agree.

No Jasper: the gate, the Jasper process and its drain are replaced in-process; nothing outside a temporary
workspace is written.
"""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from civ import runner


class FakeGate:
    def __init__(self, *args, **kwargs):
        self.slot = None

    def acquire(self, run_id):
        self.slot = "slot-test"

    def release(self):
        self.slot = None


class FakeProcess:
    pid = 2 ** 22 + 1
    returncode = 0

    def wait(self, timeout=None):
        return 0

    def poll(self):
        return 0


class EngineJobs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name)
        (self.ws / "cadencerc").write_text("# test setup\n")
        self.script = self.ws / "s.tcl"
        self.script.write_text("# no proof\n")

    def launch(self, **kwargs):
        with mock.patch.object(runner, "RunGate", FakeGate), \
                mock.patch.object(runner, "git_metadata", return_value={"commit": None, "worktree_status": None}), \
                mock.patch.object(runner, "source_fingerprint", return_value={}), \
                mock.patch.object(runner, "stop_process_group", return_value=0.0), \
                mock.patch.object(runner.subprocess, "Popen", return_value=FakeProcess()) as popen:
            result = runner.run(self.script, "engine-jobs-test", workspace_root=self.ws, **kwargs)
        run_dir = Path(result["run_dir"])
        manifest = json.loads((run_dir / "manifest.json").read_text())
        return manifest, (run_dir / "launch.tcl").read_text(), popen

    def runs(self):
        root = self.ws / "artifacts" / "runs"
        return sorted(root.iterdir()) if root.is_dir() else []

    def test_constants(self):
        self.assertEqual((runner.DEFAULT_ENGINE_JOBS, runner.MAX_ENGINE_JOBS), (2, 8))

    def test_default_is_unchanged(self):
        manifest, launch, popen = self.launch()
        self.assertEqual(manifest["engine_jobs"], 2)
        self.assertIn("set ::civ::engine_jobs 2\nciv::limits\n", launch)
        self.assertEqual(popen.call_count, 1)

    def test_accepted_widths_reach_launch_and_manifest(self):
        for jobs in (1, 2, 4, 8):
            with self.subTest(jobs=jobs):
                manifest, launch, _ = self.launch(jobs=jobs)
                self.assertEqual(manifest["engine_jobs"], jobs)
                self.assertIn(f"set ::civ::engine_jobs {jobs}\nciv::limits\n", launch)

    def test_refused_before_any_side_effect(self):
        for jobs in (0, 9, 16, -1, True, 8.0, "8", None):
            with self.subTest(jobs=jobs):
                with mock.patch.object(runner.subprocess, "Popen", side_effect=AssertionError("no launch")), \
                        self.assertRaises(ValueError):
                    runner.run(self.script, "engine-jobs-test", jobs=jobs, workspace_root=self.ws)
        self.assertEqual(self.runs(), [])

    def test_support_applies_both_caps_from_the_runner_value(self):
        support = (Path(runner.__file__).resolve().parents[2] / "support" / "civ.tcl").read_text()
        self.assertIn("set_proofgrid_max_jobs $engine_jobs", support)
        self.assertIn("set_proofgrid_max_local_jobs $engine_jobs", support)

    def test_cli_default_and_explicit_width(self):
        for argv, jobs in ((["--script", "s.tcl", "--label", "x"], 2),
                           (["--script", "s.tcl", "--label", "x", "--jobs", "4"], 4),
                           (["--script", "s.tcl", "--label", "x", "--jobs", "8"], 8)):
            with self.subTest(argv=argv), \
                    mock.patch.object(runner, "run", return_value={"outcome": "completed"}) as run, \
                    mock.patch.object(sys, "argv", ["runner"] + argv), mock.patch("builtins.print"):
                self.assertEqual(runner.main(), 0)
                self.assertEqual(run.call_args[0][3], jobs)


if __name__ == "__main__":
    unittest.main()
