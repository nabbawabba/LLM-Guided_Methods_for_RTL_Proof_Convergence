"""Opt-in consumer-stage width (`serv_global init --consumer-jobs`): P0, SST, gate and retry (root and later batch)
launch at the declared width and are re-derived against it by manifest and Jasper's own readback; the direct H proofs
keep their own `--h-proof-jobs` setting; legacy and explicit-default runs are unchanged; a later batch must state its
parent's setting.

Offline: the real global flow on test_serv_global's runner-shaped records; only runner.run is replaced, here by
test_h_proof_width's double that also writes what runner.run(width_readback=True) adds."""

import json
import unittest
from unittest import mock

from civ import runner, serv_global as sg
import test_h_proof_width as tw
import test_serv_global as tg
import test_serv_global_rounds as tr


def flow(out):
    return json.loads((out / "flow.json").read_bytes())


class Width(tr.Rounds):
    def setUp(self):
        super().setUp()
        self.runs = tw.WidthRuns()
        patch = mock.patch.object(runner, "run", self.runs)
        patch.start()
        self.addCleanup(patch.stop)

    def root_run(self, consumer=None, screen=None):
        """init -> P0 -> SST -> gate -> one direct H proof -> retry, returning the retry report."""
        kw = {}
        if consumer is not None:
            kw["consumer_jobs"] = consumer
        if screen is not None:
            kw["h_proof_jobs"] = screen
        self.out = self.root_out
        sg.init(self.job, self.root, self.out, self.api, **kw)
        self.runs.queue.append((tg.connected(tg.record(tg.RD, sg.P_KIND, "proven"),
                                             tg.record(tg.PC, sg.P_KIND, "time_limit")), {}))
        sg.p0(self.out, self.api)
        self.sst()
        self.gate()
        self.proof()
        events = [tr.rosters(tr.ROOT_ASSUMES), tg.record(tg.RD, sg.P_KIND, "proven"),
                  tg.record(tg.PC, sg.P_KIND, "time_limit")]
        self.runs.queue.append((tg.connected(*events), {}))
        return sg.retry(self.out, api=self.api)

    def widths(self, start=0):
        return [j for _, _, j in self.runs.launches[start:]], self.runs.readbacks[start:]

    def stage_problems(self, out, name):
        return json.loads((out / name / "classification.json").read_bytes())["problems"]

    def test_declared_width_binds_p0_sst_gate_and_retry(self):
        for jobs in (4, 8):
            with self.subTest(jobs=jobs):
                self.root_out = self.tmp / f"c{jobs}"
                n = len(self.runs.launches)
                report = self.root_run(consumer=jobs)
                # P0, SST, gate, h-proof (its own default 2), retry
                self.assertEqual(self.widths(n), ([jobs, jobs, jobs, 2, jobs], [True, True, True, False, True]))
                self.assertEqual(flow(self.root_out)[sg.CONSUMER_JOBS_KEY], jobs)
                self.assertNotIn(sg.H_PROOF_JOBS_KEY, flow(self.root_out))
                self.assertEqual(report["problems"], [])
                for name in ("p0", "gate"):
                    self.assertEqual(self.stage_problems(self.root_out, name), [])
                self.assertEqual(sg.p0_state(self.root_out, self.job)["problems"], [])

    def test_all_eight_with_the_screen_width(self):
        report = self.root_run(consumer=8, screen=8)
        self.assertEqual(self.widths(), ([8] * 5, [True] * 5))
        self.assertEqual(report["problems"], [])
        record = flow(self.root_out)
        self.assertEqual((record[sg.CONSUMER_JOBS_KEY], record[sg.H_PROOF_JOBS_KEY]), (8, 8))

    def test_legacy_and_explicit_default_are_the_same_untagged_run(self):
        for jobs in (None, 2):
            with self.subTest(jobs=jobs):
                self.root_out = self.tmp / f"c-{jobs}"
                n = len(self.runs.launches)
                report = self.root_run(consumer=jobs)
                self.assertEqual(self.widths(n), ([2] * 5, [False] * 5))
                self.assertNotIn(sg.CONSUMER_JOBS_KEY, flow(self.root_out))
                self.assertEqual(report["problems"], [])

    def test_readback_not_matching_the_declaration_is_a_problem(self):
        self.runs.end = 2                                     # Jasper read back 2 at the end of a declared-8 run
        sg.init(self.job, self.root, self.out, self.api, consumer_jobs=8)
        self.runs.queue.append((tg.connected(tg.record(tg.RD, sg.P_KIND, "proven"),
                                             tg.record(tg.PC, sg.P_KIND, "time_limit")), {}))
        state = sg.p0(self.out, self.api)
        self.assertTrue(state["problems"])
        self.assertIsNone(state["driving"])                   # an errored P0 drives nothing

    def test_record_not_matching_the_receipt_is_a_problem(self):
        for name, change in (("declared 4", lambda f: dict(f, **{sg.CONSUMER_JOBS_KEY: 4})),
                             ("declaration removed",
                              lambda f: {k: v for k, v in f.items() if k != sg.CONSUMER_JOBS_KEY})):
            with self.subTest(name=name):
                self.root_out = self.tmp / f"r-{name.replace(' ', '-')}"
                self.root_run(consumer=8)
                path = self.root_out / "flow.json"
                path.write_text(json.dumps(change(flow(self.root_out))))     # receipt at 8, record says otherwise
                self.assertTrue(sg.p0_state(self.root_out, self.job)["problems"])

    def test_a_later_batch_states_the_parents_width_and_runs_at_it(self):
        self.root_out = self.tmp / "root8"
        self.root_run(consumer=8)
        for bad in (None, 2, 4):
            with self.subTest(bad=bad), self.assertRaisesRegex(sg.GlobalRefused, "consumer width"):
                sg.init(self.job, self.root, self.tmp / f"child-{bad}", self.api, parent=self.root_out,
                        **({} if bad is None else {"consumer_jobs": bad}))
        self.out = self.tmp / "child8"
        sg.init(self.job, self.root, self.out, self.api, parent=self.root_out, consumer_jobs=8)
        self.assertEqual(flow(self.out)[sg.CONSUMER_JOBS_KEY], 8)
        n = len(self.runs.launches)
        self.child_sst()
        self.child_gate()
        self.assertEqual(self.widths(n), ([8, 8], [True, True]))
        self.assertEqual(self.stage_problems(self.out, "gate"), [])

    def test_a_default_parent_refuses_a_declared_child(self):
        self.make_root()
        with self.assertRaisesRegex(sg.GlobalRefused, "consumer width"):
            sg.init(self.job, self.root, self.tmp / "child", self.api, parent=self.root_out, consumer_jobs=8)
        self.child()                                          # the stock child is unchanged
        self.assertNotIn(sg.CONSUMER_JOBS_KEY, flow(self.out))

    def test_public_declarations(self):
        self.assertEqual((sg.CONSUMER_JOBS, sg.CONSUMER_DECLARED), ((2, 4, 8), (4, 8)))
        for bad in (2.0, 8.0, True, False, 1, 3, 16, "8"):
            with self.subTest(bad=bad):
                out = self.tmp / f"bad-{bad!r}"
                with self.assertRaises(sg.GlobalRefused):
                    sg.init(self.job, self.root, out, self.api, consumer_jobs=bad)
                self.assertFalse(out.exists())
                with self.assertRaises(sg.GlobalRefused):
                    sg.c_jobs({sg.CONSUMER_JOBS_KEY: bad})
        with self.assertRaises(sg.GlobalRefused):
            sg.c_jobs({sg.CONSUMER_JOBS_KEY: 2})               # a written 2 is not the canonical (absent) form
        self.assertIsNone(sg.c_jobs({}))
        self.assertEqual(sg.c_width({}), {})
        self.assertEqual(sg.c_width({sg.CONSUMER_JOBS_KEY: 8}), {"jobs": 8})

        def cli(flag):
            out = self.tmp / f"cli-{flag}"
            with mock.patch("sys.stdout"), mock.patch("sys.stderr"):
                sg.main(["init", "--job", str(self.job), "--workspace-root", str(self.root), "--out", str(out),
                         "--consumer-jobs", flag], api=self.api)
            return flow(out)
        self.assertNotIn(sg.CONSUMER_JOBS_KEY, cli("2"))
        self.assertEqual((cli("4")[sg.CONSUMER_JOBS_KEY], cli("8")[sg.CONSUMER_JOBS_KEY]), (4, 8))
        for flag in ("2.0", "8.0", "1", "3"):
            with self.subTest(flag=flag), self.assertRaises(SystemExit):
                cli(flag)

    def test_checked_refuses_a_corrupt_declaration(self):
        self.root_run(consumer=8)
        path = self.root_out / "flow.json"
        path.write_text(json.dumps(dict(flow(self.root_out), **{sg.CONSUMER_JOBS_KEY: 8.0})))
        with self.assertRaises(sg.GlobalRefused):
            sg.checked(self.root_out, self.api)


if __name__ == "__main__":
    unittest.main()
