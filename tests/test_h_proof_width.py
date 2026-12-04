"""Opt-in direct H screen width (`serv_global init --h-proof-jobs`): public declarations, legacy untagged runs, the
h-proof-only scope bound to Jasper's own readback, native Q=H eligibility widths and certificate refusal.

Offline: the real global flow on test_serv_global's runner-shaped records; only runner.run is replaced, here by a
double that also writes what runner.run(width_readback=True) adds (the manifest's readback file name and the two
readback lines)."""

import json
from pathlib import Path
import unittest
from unittest import mock

from civ import runner, serv_global as sg
from civ import serv_hierarchy_native as native
import test_serv_global as tg


def readback(jobs, end=None):
    end = jobs if end is None else end
    return "".join(f"at={at} requested={jobs} max_jobs={j} max_local_jobs={j}\n" for at, j in (("start", jobs), ("end", end)))


class WidthRuns(tg.Runs):
    def __init__(self, end=None):
        super().__init__()
        self.end, self.readbacks = end, []

    def __call__(self, script, label, timeout, jobs, workspace_root, queue_timeout, width_readback=False):
        result = super().__call__(script, label, timeout, jobs, workspace_root, queue_timeout)
        self.readbacks.append(width_readback)
        if width_readback:
            run_dir = Path(result["run_dir"])
            manifest = json.loads((run_dir / "manifest.json").read_bytes())
            (run_dir / "manifest.json").write_text(json.dumps(dict(manifest, width_readback=runner.WIDTH_READBACK_FILE)))
            (run_dir / runner.WIDTH_READBACK_FILE).write_text(readback(jobs, self.end))
        return result


class HProofWidth(tg.Base):
    def setUp(self):
        super().setUp()
        self.runs = WidthRuns()
        patch = mock.patch.object(runner, "run", self.runs)
        patch.start()
        self.addCleanup(patch.stop)

    def screen(self, jobs=None, status="proven"):
        """init (declared width, or legacy without one) -> P0 -> SST -> gate -> one direct H proof."""
        sg.init(self.job, self.root, self.out, self.api, **({} if jobs is None else {"h_proof_jobs": jobs}))
        self.runs.queue.append((tg.connected(tg.record(tg.RD, sg.P_KIND, "proven"),
                                             tg.record(tg.PC, sg.P_KIND, "time_limit")), {}))
        sg.p0(self.out, self.api)
        self.sst()
        self.gate()
        return self.proof("h_a", status)

    def certify(self):
        key = sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)["helper_key"]
        return sg.verify_certificate(self.job, self.root, sg.certificate("direct_global", self.out, "h_a", key), self.api)

    def screened(self, jobs):
        """(this screen's launch widths, readback flags): the full history is kept, so run ids stay unique."""
        n = len(self.runs.launches)
        self.assertEqual(self.screen(jobs)["verdict"], "proved_global")
        return [j for _, _, j in self.runs.launches[n:]], self.runs.readbacks[n:]

    def test_declared_widths_bind_only_the_direct_screen(self):
        for jobs in (4, 8):
            with self.subTest(jobs=jobs):
                self.out = self.tmp / f"g{jobs}"
                self.assertEqual(self.screened(jobs), ([2, 2, 2, jobs], [False, False, False, True]))  # P0, SST, gate, h
                self.assertEqual(json.loads((self.out / "flow.json").read_bytes())[sg.H_PROOF_JOBS_KEY], jobs)
                direct = sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)["direct"]
                self.assertEqual(direct["policy"], dict(sg.POLICY, engine_jobs=jobs))
                self.assertTrue(self.certify())

    def test_legacy_and_explicit_default_are_the_same_untagged_run(self):
        for jobs in (None, 2):                             # omitted, or the int 2 supplied explicitly
            with self.subTest(jobs=jobs):
                self.out = self.tmp / f"g-{jobs}"
                self.assertEqual(self.screened(jobs), ([2] * 4, [False] * 4))
                self.assertNotIn(sg.H_PROOF_JOBS_KEY, json.loads((self.out / "flow.json").read_bytes()))
                direct = sg.revalidate_helper(self.job, self.root, self.out, "h_a", self.api)["direct"]
                self.assertEqual(direct["policy"], {"prove_seconds": 60, "engine_jobs": 2, "watchdog_seconds": 150})

    def test_pending_at_eight_stays_pending(self):
        self.assertEqual(self.screen(8, status="time_limit")["verdict"], "pending_global")
        with self.assertRaisesRegex(sg.GlobalRefused, "no direct global proof"):
            self.certify()

    def test_receipt_not_matching_the_declaration_refuses_the_certificate(self):
        self.runs.end = 2                                    # Jasper read back 2 at the end of a declared-8 proof
        self.assertEqual(self.screen(8)["verdict"], "error")
        with self.assertRaises(sg.GlobalRefused):
            self.certify()
        for name, change in (("declared 4", lambda f: dict(f, **{sg.H_PROOF_JOBS_KEY: 4})),
                             ("declaration removed", lambda f: {k: v for k, v in f.items() if k != sg.H_PROOF_JOBS_KEY})):
            with self.subTest(name=name):
                self.out, self.runs.end = self.tmp / f"g-{name.replace(' ', '-')}", None
                self.assertEqual(self.screen(8)["verdict"], "proved_global")
                path = self.out / "flow.json"
                path.write_text(json.dumps(change(json.loads(path.read_bytes()))))   # receipt at 8, record says otherwise
                with self.assertRaises(sg.GlobalRefused):
                    self.certify()

    def test_public_declarations(self):
        self.assertEqual(sg.H_PROOF_JOBS, (2, 4, 8))
        for bad in (2.0, 8.0, True, False, 1, 3, 16, "8"):  # exact type first: never coalesced to a width
            with self.subTest(bad=bad):
                out = self.tmp / f"bad-{bad!r}"
                with self.assertRaises(sg.GlobalRefused):
                    sg.init(self.job, self.root, out, self.api, h_proof_jobs=bad)
                self.assertFalse(out.exists())
                with self.assertRaises(sg.GlobalRefused):       # also as a written record
                    sg.h_jobs({sg.H_PROOF_JOBS_KEY: bad})
        with self.assertRaises(sg.GlobalRefused):
            sg.h_jobs({sg.H_PROOF_JOBS_KEY: 2})                # a written 2 is not the canonical (absent) form
        self.assertEqual(sg.h_jobs({}), 2)

        def cli(flag):
            out = self.tmp / f"cli-{flag}"
            with mock.patch("sys.stdout"), mock.patch("sys.stderr"):
                sg.main(["init", "--job", str(self.job), "--workspace-root", str(self.root), "--out", str(out),
                         "--h-proof-jobs", flag], api=self.api)
            return json.loads((out / "flow.json").read_bytes())
        self.assertNotIn(sg.H_PROOF_JOBS_KEY, cli("2"))           # explicit default == omitted
        self.assertEqual((cli("4")[sg.H_PROOF_JOBS_KEY], cli("8")[sg.H_PROOF_JOBS_KEY]), (4, 8))
        for flag in ("2.0", "8.0", "1", "3"):
            with self.subTest(flag=flag), self.assertRaises(SystemExit):
                cli(flag)

    def test_native_eligibility_accepts_only_supported_int_widths(self):
        self.assertEqual(native.DIRECT_JOBS, sg.H_PROOF_JOBS)
        for jobs, ok in ((2, True), (4, True), (8, True), (1, False), (3, False), (8.0, False), (True, False), (None, False)):
            with self.subTest(jobs=jobs):
                self.assertIs(native.direct_policy_is(dict(native.DIRECT_POLICY, engine_jobs=jobs)), ok)
                self.assertIs(native.direct_policy_is(dict(native.DIRECT_POLICY, prove_seconds=20, engine_jobs=jobs),
                                                      prove_seconds=20), ok)
        self.assertFalse(native.direct_policy_is({k: v for k, v in native.DIRECT_POLICY.items() if k != "engine_jobs"}))
        self.assertFalse(native.direct_policy_is(dict(native.DIRECT_POLICY, engine_jobs=8, prove_seconds=20)))


if __name__ == "__main__":
    unittest.main()
