"""Offline tests for the opt-in child option --drive-past-p0-proved (init --parent ... drive_past_p0=True).

A root whose P0 proved RD (PC pending) and whose retry left BOTH pending: a stock child drives RD (the job's
driving order over the retry outcomes); the opt-in child skips RD (proved in the root P0) and drives PC, and every
later verb of that child re-derives the same binding. Fixtures are test_serv_global / test_serv_global_rounds'.
"""

import json
import unittest
from unittest import mock

from civ import serv_global as sg
from civ import serv_hierarchy as h
import test_serv_global as tg
import test_serv_global_rounds as tr


class DrivePastP0(tr.Rounds):
    def root_rd_p0_retry_both_pending(self):
        upstream_retry = self.make_root(rd="time_limit", pc="time_limit")   # start(): RD proven, PC pending in P0
        self.assertEqual({t: r["outcome"] for t, r in upstream_retry["targets"].items()},
                         {"rd": "pending", "pc": "pending"})
        return tg.tree(self.root_out)

    def opt_in_child(self, name="child"):
        self.out = self.tmp / name
        return sg.init(self.job, self.root, self.out, self.api, parent=self.root_out, drive_past_p0=True)

    def test_stock_child_drives_rd_and_records_nothing_new(self):
        self.root_rd_p0_retry_both_pending()
        record = self.child()
        self.assertEqual(record["parent"]["target"], "rd")
        self.assertNotIn(sg.DRIVE_PAST_P0_KEY, record)
        self.assertNotIn(sg.DRIVE_PAST_P0_KEY, record["parent"])
        self.assertEqual(sg.predecessor(self.out, self.job, record, self.api)["driving"], "rd")

    def test_opt_in_child_drives_pc_and_its_sst_targets_pc(self):
        upstream = self.root_rd_p0_retry_both_pending()
        record = self.opt_in_child()
        self.assertIs(record[sg.DRIVE_PAST_P0_KEY], True)
        self.assertEqual(record["parent"]["target"], "pc")
        self.assertEqual(record["parent"][sg.DRIVE_PAST_P0_KEY], ["rd"])
        sst = self.child_sst()                                  # checked() re-derives the same binding
        self.assertEqual((sst["target"], sst["verdict"]), ("pc", "cti"))
        script = (self.out / "sst" / "script.tcl").read_text()
        self.assertIn("set target {%s}" % h.TARGETS["pc"], script)
        self.assertNotIn("set target {%s}" % h.TARGETS["rd"], script)
        self.assertEqual(tg.tree(self.root_out), upstream)      # the root is never written

    def test_opt_in_needs_a_parent_and_no_batch_cap(self):
        self.root_rd_p0_retry_both_pending()
        with self.assertRaisesRegex(sg.GlobalRefused, "needs --parent"):
            sg.init(self.job, self.root, self.tmp / "x", self.api, drive_past_p0=True)
        with self.assertRaisesRegex(sg.GlobalRefused, "does not take a batch cap"):
            sg.init(self.job, self.root, self.tmp / "y", self.api, parent=self.root_out, h_batch_cap=3, batch=2,
                    drive_past_p0=True)
        with self.assertRaisesRegex(sg.GlobalRefused, "needs --parent"):
            sg.init(self.job, self.root, self.tmp / "z", self.api, parent=self.root_out, drive_past_p0="yes")
        self.assertFalse((self.tmp / "x").exists() or (self.tmp / "y").exists() or (self.tmp / "z").exists())

    def test_opt_in_with_nothing_left_refuses(self):
        # P0: RD proven, PC pending; retry: RD pending, PC proved -> the root is not a child basis at all (stock rule)
        self.make_root(rd="time_limit", pc="proven")
        with self.assertRaises(sg.GlobalRefused):
            self.opt_in_child()

    def test_nothing_proved_in_p0_opt_in_is_the_stock_target(self):
        # root P0 proved nothing (p0_proved -> []): nothing is skipped, the opt-in child drives the stock target
        self.root_rd_p0_retry_both_pending()
        with mock.patch.object(sg, "p0_proved", return_value=[]):
            record = self.opt_in_child()
        self.assertEqual((record["parent"]["target"], record["parent"][sg.DRIVE_PAST_P0_KEY]), ("rd", []))

    def test_cli_flag(self):
        self.root_rd_p0_retry_both_pending()
        self.out = self.tmp / "cli-child"
        sg.main(["init", "--job", str(self.job), "--workspace-root", str(self.root), "--out", str(self.out),
                 "--parent", str(self.root_out), "--drive-past-p0-proved"], self.api)
        record = json.loads((self.out / "flow.json").read_text())
        self.assertEqual((record[sg.DRIVE_PAST_P0_KEY], record["parent"]["target"]), (True, "pc"))


if __name__ == "__main__":
    unittest.main()
