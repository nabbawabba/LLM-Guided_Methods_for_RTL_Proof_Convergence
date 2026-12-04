import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest.mock import patch

from civ import runner
from civ.runner import run


class RunnerTests(unittest.TestCase):
    def fixture(self, root, program):
        root = Path(root)
        binary = root / "bin"
        binary.mkdir()
        fake = binary / "jg"
        fake.write_text("#!/usr/bin/env python3\n" + textwrap.dedent(program))
        fake.chmod(0o755)
        (root / "cadencerc").write_text('export PATH="%s:$PATH"\n' % binary)
        script = root / "fixture.tcl"
        script.write_text("# fixture\n")
        return script

    def test_success_preserves_property_unknown(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, '''
                from pathlib import Path
                Path('events.jsonl').write_text('{"event":"property","status":"undetermined"}\\n')
                Path('script-completed').write_text('complete')
            ''')
            result = run(script, "success", workspace_root=root)
            self.assertEqual(result["outcome"], "completed")
            self.assertEqual(result["events"][0]["status"], "undetermined")
            self.assertEqual(list((Path(root) / '.jasper-run-slots').iterdir()), [])

    def test_zero_exit_without_completion_is_error(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, "pass\n")
            result = run(script, "early-exit", workspace_root=root)
            self.assertEqual(result["outcome"], "tool_error")

    def test_watchdog_keeps_partial_evidence_and_releases_slot(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, '''
                from pathlib import Path
                import time
                Path('events.jsonl').write_text('{"event":"started"}\\n')
                time.sleep(30)
            ''')
            result = run(script, "watchdog", timeout=.5, workspace_root=root)
            self.assertEqual(result["outcome"], "watchdog_timeout")
            self.assertEqual(result["events"], [{"event": "started"}])
            self.assertEqual(list((Path(root) / '.jasper-run-slots').iterdir()), [])

    def test_changed_source_not_accepted(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, '''
                from pathlib import Path
                Path(%r).write_text('# changed')
                Path('script-completed').write_text('complete')
            ''' % str(Path(root) / "fixture.tcl"))
            result = run(script, "mutation", workspace_root=root)
            self.assertEqual(result["outcome"], "source_changed")

    def test_malformed_event_is_artifact_error(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, '''
                from pathlib import Path
                Path('events.jsonl').write_text('{bad json')
                Path('script-completed').write_text('complete')
            ''')
            result = run(script, "bad-artifact", workspace_root=root)
            self.assertEqual(result["outcome"], "artifact_error")

    def test_watchdog_preserved_with_torn_event(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, '''
                from pathlib import Path
                import time
                Path('events.jsonl').write_text('{"event":"valid"}\\n{bad')
                time.sleep(30)
            ''')
            result = run(script, "torn", timeout=.5, workspace_root=root)
            self.assertEqual(result['outcome'], 'watchdog_timeout')
            self.assertEqual(result['events'], [{'event': 'valid'}])
            self.assertTrue(result['artifact_errors'])

    def test_cleanup_failure_never_success_or_frees_slot(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, '''
                from pathlib import Path
                Path('script-completed').write_text('complete')
            ''')
            with patch('civ.runner.stop_process_group', side_effect=RuntimeError('uncertain')):
                result = run(script, "cleanup", workspace_root=root)
            self.assertEqual(result['outcome'], 'cleanup_error')
            self.assertIsNotNone(result['retained_slot'])
            self.assertTrue(Path(result['retained_slot']).exists())

    def test_changed_setup_not_accepted(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, '''
                from pathlib import Path
                Path(%r).write_text('# changed')
                Path('script-completed').write_text('complete')
            ''' % str(Path(root) / 'cadencerc'))
            self.assertEqual(run(script, 'setup', workspace_root=root)['outcome'], 'source_changed')

    def test_manifest_records_global_cap_and_engine_jobs(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, '''
                from pathlib import Path
                Path('script-completed').write_text('complete')
            ''')
            for jobs in (1, 2, 4, 8):
                with self.subTest(jobs=jobs):
                    result = run(script, "cap-%d" % jobs, jobs=jobs, workspace_root=root)
                    self.assertEqual(result["outcome"], "completed")
                    manifest = json.loads((Path(result["run_dir"]) / "manifest.json").read_text())
                    self.assertEqual(manifest["global_run_cap"], 10)
                    self.assertEqual(manifest["engine_jobs"], jobs)
                    self.assertIn("set ::civ::engine_jobs %d" % jobs,
                                  (Path(result["run_dir"]) / "launch.tcl").read_text())

    def test_engine_jobs_stay_one_to_eight(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, 'pass\n')
            for jobs in (0, 9, 10):
                with self.subTest(jobs=jobs), self.assertRaises(ValueError):
                    run(script, 'jobs', jobs=jobs, workspace_root=root)

    def test_wide_jobs_need_explicit_opt_in(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, 'pass\n')
            for jobs in (9, 24, 32):
                with self.subTest(jobs=jobs), self.assertRaises(ValueError):
                    run(script, 'wide', jobs=jobs, workspace_root=root)
            for jobs in (0, 33, 64, True):
                with self.subTest(jobs=jobs), self.assertRaises(ValueError):
                    run(script, 'wide', jobs=jobs, workspace_root=root, allow_wide_jobs=True)
            with self.assertRaises(ValueError):
                run(script, 'wide', jobs=24, workspace_root=root, allow_wide_jobs=1)
            self.assertFalse((Path(root) / 'artifacts').exists())

    def test_wide_jobs_opt_in_records_manifest(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, '''
                from pathlib import Path
                Path('script-completed').write_text('complete')
            ''')
            for jobs in (8, 24, 32):
                with self.subTest(jobs=jobs):
                    result = run(script, "wide-%d" % jobs, jobs=jobs, workspace_root=root, allow_wide_jobs=True,
                                 width_readback=True)
                    self.assertEqual(result["outcome"], "completed")
                    run_dir = Path(result["run_dir"])
                    manifest = json.loads((run_dir / "manifest.json").read_text())
                    self.assertEqual(manifest["engine_jobs"], jobs)
                    self.assertIs(manifest["allow_wide_jobs"], True)
                    self.assertEqual(manifest["max_engine_jobs_admitted"], 32)
                    launch = (run_dir / "launch.tcl").read_text()
                    self.assertIn("set ::civ::engine_jobs %d" % jobs, launch)
                    self.assertIn("requested=%d " % jobs, launch)

    def test_default_manifest_has_no_wide_fields(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, '''
                from pathlib import Path
                Path('script-completed').write_text('complete')
            ''')
            manifest = json.loads((Path(run(script, "narrow", workspace_root=root)["run_dir"]) / "manifest.json").read_text())
            self.assertEqual(manifest["engine_jobs"], 2)
            self.assertNotIn("allow_wide_jobs", manifest)
            self.assertNotIn("max_engine_jobs_admitted", manifest)

    def test_cli_wide_jobs_flag(self):
        captured = {}
        def fake_run(*args, **kwargs):
            captured["args"], captured["kwargs"] = args, kwargs
            return {"outcome": "completed"}
        for argv, wide in ((["--script", "s", "--label", "l", "--jobs", "24", "--allow-wide-jobs"], True),
                           (["--script", "s", "--label", "l"], False)):
            with self.subTest(wide=wide), patch.object(sys, "argv", ["civ.runner"] + argv), \
                    patch("civ.runner.run", side_effect=fake_run), patch("builtins.print"):
                self.assertEqual(runner.main(), 0)
                self.assertIs(captured["kwargs"]["allow_wide_jobs"], wide)
                self.assertEqual(captured["args"][3], 24 if wide else 2)

    def test_full_shared_gate_queues_out_without_launch_or_eviction(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, '''
                from pathlib import Path
                Path('script-completed').write_text('complete')
            ''')
            slots = Path(root) / '.jasper-run-slots'
            # Ten live runs elsewhere, five of them from old clients on slot-0..4.
            for index in range(10):
                (slots / ('slot-%d' % index)).mkdir(parents=True)
                (slots / ('slot-%d' % index) / 'owner.json').write_text(
                    json.dumps({"token": "other-%d" % index}))
            result = run(script, 'full', queue_timeout=0, workspace_root=root)
            self.assertEqual(result['outcome'], 'queue_timeout')
            self.assertIsNone(result['retained_slot'])
            self.assertFalse((Path(result['run_dir']) / 'console.log').exists())
            for index in range(10):
                owner = json.loads((slots / ('slot-%d' % index) / 'owner.json').read_text())
                self.assertEqual(owner['token'], 'other-%d' % index)
            self.assertEqual(len(list(slots.iterdir())), 10)

    def test_nonfinite_budget_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, 'pass\n')
            with self.assertRaises(ValueError):
                run(script, 'nan', queue_timeout=float('nan'), workspace_root=root)


    def test_completed_run_records_drain_seconds(self):
        with tempfile.TemporaryDirectory() as root:
            script = self.fixture(root, """
                from pathlib import Path
                Path('script-completed').write_text('complete')
            """)
            result = run(script, "drain", workspace_root=root)
            self.assertEqual(result["outcome"], "completed")
            self.assertIsInstance(result["drain_seconds"], float)
            self.assertLess(result["drain_seconds"], 5)
            recorded = json.loads((Path(result["run_dir"]) / "result.json").read_text())
            self.assertEqual(recorded["drain_seconds"], result["drain_seconds"])


class FakeProc:
    def __init__(self, clock, exits_at=0.0, pid=424242):
        self.clock, self.exits_at, self.pid = clock, exits_at, pid
        self.returncode = None

    def poll(self):
        if self.returncode is None and self.clock.now >= self.exits_at:
            self.returncode = -9
        return self.returncode

    def wait(self, timeout=None):
        if self.poll() is None:
            self.clock.now = min(self.exits_at, self.clock.now + timeout)
            if self.poll() is None:
                raise subprocess.TimeoutExpired("jg", timeout)
        return self.returncode


class FakeClock:
    def __init__(self):
        self.now = 1000.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class StopProcessGroupTests(unittest.TestCase):
    def drive(self, proc, clock, running):
        signals = []
        with patch("civ.runner.os.killpg", side_effect=lambda pgid, sig: signals.append(sig)), \
                patch("civ.runner.group_running", side_effect=lambda pgid: running(clock.now)), \
                patch("civ.runner.time.monotonic", clock.monotonic), \
                patch("civ.runner.time.sleep", clock.sleep):
            return runner.stop_process_group(proc), signals

    def test_slow_group_under_load_drains_within_deadline(self):
        clock = FakeClock()
        proc = FakeProc(clock)
        drained_at = clock.now + 30
        seconds, signals = self.drive(proc, clock, lambda now: now < drained_at)
        self.assertEqual(signals, [signal.SIGTERM, signal.SIGKILL])
        self.assertGreaterEqual(seconds, 30)
        self.assertLess(seconds, runner.DRAIN_SECONDS)
        self.assertEqual(max(clock.sleeps), 1)
        self.assertLess(len(clock.sleeps), 60)

    def test_slow_leader_after_sigkill_is_reaped_not_fatal(self):
        clock = FakeClock()
        proc = FakeProc(clock, exits_at=clock.now + 20)
        seconds, _ = self.drive(proc, clock, lambda now: proc.returncode is None)
        self.assertEqual(proc.returncode, -9)
        self.assertGreaterEqual(seconds, 20)

    def test_stuck_group_still_raises_and_does_not_report_drained(self):
        clock = FakeClock()
        proc = FakeProc(clock)
        start = clock.now
        with self.assertRaisesRegex(RuntimeError, "not drained; retaining run slot"):
            self.drive(proc, clock, lambda now: True)
        self.assertGreaterEqual(clock.now - start, runner.DRAIN_SECONDS)
        self.assertLessEqual(clock.now - start, runner.DRAIN_SECONDS + 6)

    def test_stuck_leader_still_raises(self):
        clock = FakeClock()
        proc = FakeProc(clock, exits_at=float("inf"))
        with self.assertRaisesRegex(RuntimeError, "not drained"):
            self.drive(proc, clock, lambda now: False)

    def test_vanished_group_returns_without_sigkill(self):
        clock = FakeClock()
        proc = FakeProc(clock)
        with patch("civ.runner.os.killpg", side_effect=ProcessLookupError) as killpg, \
                patch("civ.runner.group_running") as running:
            seconds = runner.stop_process_group(proc)
        self.assertLess(seconds, 1)
        self.assertEqual(proc.returncode, -9)
        killpg.assert_called_once_with(proc.pid, signal.SIGTERM)
        running.assert_not_called()

    @unittest.skipUnless(Path("/proc/self/stat").exists(), "needs /proc")
    def test_real_group_with_term_ignoring_child_drains_fast(self):
        code = ("import signal, subprocess, sys, time\n"
                "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                "subprocess.Popen([sys.executable, '-c', 'import signal, time; "
                "signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'])\n"
                "time.sleep(60)\n")
        proc = subprocess.Popen([sys.executable, "-c", code], start_new_session=True)
        time.sleep(.5)
        seconds = runner.stop_process_group(proc)
        self.assertFalse(runner.group_running(proc.pid))
        self.assertIsNotNone(proc.returncode)
        self.assertLess(seconds, 15)

    @unittest.skipUnless(Path("/proc/self/stat").exists(), "needs /proc")
    def test_group_scan_tolerates_processes_exiting_mid_scan(self):
        with patch.object(Path, "read_text", side_effect=ProcessLookupError):
            self.assertFalse(runner.group_running(os.getpgid(0)))


if __name__ == "__main__": unittest.main()
