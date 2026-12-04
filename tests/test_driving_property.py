"""Offline tests: the optional per-job driving property (`serv_hierarchy_native start --driving-property rd|pc`).

The pin selects only which original target may drive learning (global SST/H, a C round's replayed CEX, an M1
local H batch). Defaults are unchanged; a pinned target that has no eligible witness leaves that branch
unavailable; both targets are still consumed, replayed and checked; a Q=H loop keeps its own goal. Fake native
phases and fixture records only: no Jasper and no model.
"""

import contextlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from civ import serv_bc_loop as bc
from civ import serv_global as g
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
import test_serv_bc_loop as tl
import test_serv_m1_loop as tm

CEX, PROVED, PENDING, SP = tl.CEX, tl.PROVED, tl.PENDING, tl.SP


def job_dir(root, pin=None, **extra):
    job = Path(root) / "job"
    job.mkdir(parents=True, exist_ok=True)
    record = dict({"case_id": "serv_insn_add", "boundary": "alu", "prepared_case_sha256": "p" * 64}, **extra)
    if pin is not None:
        record[h.DRIVING_PROPERTY] = pin
    (job / "job.json").write_text(json.dumps(record))
    return job


class Selector(unittest.TestCase):
    def test_default_and_pins(self):
        self.assertEqual(h.driving_order({}), ("rd", "pc"))
        self.assertEqual(h.driving_order(None), ("rd", "pc"))
        self.assertEqual(h.driving_order({h.DRIVING_PROPERTY: "pc"}), ("pc",))
        self.assertEqual(h.driving_order({h.DRIVING_PROPERTY: "rd"}), ("rd",))
        for bad in ("PC", "q_h_x", "", 1, ["pc"]):
            with self.assertRaises(h.Refused):
                h.driving_order({h.DRIVING_PROPERTY: bad})

    def test_one_order_for_every_flow(self):
        self.assertEqual(set(h.DRIVING_ORDER), set(h.TARGETS))
        self.assertIs(native.DRIVING_ORDER, h.DRIVING_ORDER)
        self.assertEqual(tuple(bc.TARGETS), h.DRIVING_ORDER)       # the loop's default order is unchanged

    def test_unused_native_selector_follows_a_given_order(self):
        open_ = {"verdict": CEX, "trace": {"waveform": "w"}}
        evidence = {"targets": {"rd": open_, "pc": open_}}
        self.assertEqual(native.driving_target(evidence), "rd")
        self.assertEqual(native.driving_target(evidence, ("pc",)), "pc")
        self.assertIsNone(native.driving_target({"targets": {"rd": open_, "pc": {"verdict": PROVED}}}, ("pc",)))


class Start(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def start(self, pin, name):
        def prepare(cill_exp, case_id, out):
            Path(out).mkdir(parents=True)
            (Path(out) / "case.json").write_text("{}")
        with mock.patch.object(native.runpy, "run_path", return_value={"prepare": prepare}), \
                mock.patch.object(native, "load_case", return_value=SimpleNamespace(case_id="serv_insn_add")), \
                mock.patch.object(native, "source_check", return_value={"ok": True}), \
                mock.patch.object(native.guards, "loader_defines", return_value=()):
            return native.start("cill", "serv_insn_add", self.root / name, "alu", pin)

    def test_default_job_record_is_unchanged_and_the_pin_is_persisted(self):
        default = self.start(None, "a")
        self.assertNotIn(h.DRIVING_PROPERTY, default)
        self.assertNotIn(h.DRIVING_PROPERTY, json.loads((self.root / "a" / "job.json").read_text()))
        pinned = self.start("pc", "b")
        self.assertEqual({k: v for k, v in pinned.items() if k != h.DRIVING_PROPERTY}, default)
        self.assertEqual(native.driving_order_of(self.root / "b"), ("pc",))

    def test_a_bad_pin_refuses_before_anything_is_created(self):
        with self.assertRaises(h.Refused):
            self.start("q_h", "c")
        self.assertFalse((self.root / "c").exists())

    def test_cli(self):
        seen = {}

        def fake(cill, case, job, boundary, pin, objective=None):
            seen["pin"] = pin
            return {}
        base = ["start", "--serv-cill-exp", "x", "--case", "serv_insn_add", "--job", str(self.root / "j"),
                "--workspace-root", str(self.root)]
        with mock.patch.object(native, "start", fake), contextlib.redirect_stdout(io.StringIO()):
            native.main(base + ["--driving-property", "pc"])
            self.assertEqual(seen["pin"], "pc")
            native.main(base)
            self.assertIsNone(seen["pin"])
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                native.main(base + ["--driving-property", "both"])


class Global(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_driving_of(self):
        both = {"rd": "pending", "pc": "pending"}
        self.assertEqual(g.driving_of(job_dir(self.root / "d"), both), "rd")
        self.assertEqual(g.driving_of(job_dir(self.root / "p", "pc"), both), "pc")
        rd_job = job_dir(self.root / "r", "rd")
        self.assertIsNone(g.driving_of(rd_job, {"rd": "proved", "pc": "pending"}))   # never borrows PC
        self.assertIsNone(g.driving_of(rd_job, {"rd": "error", "pc": "pending"}))

    def p0(self, pin, outcomes):
        job = job_dir(self.root / f"p0-{pin}", pin)
        out = self.root / f"out-{pin}"
        (out / "p0").mkdir(parents=True)
        targets = {t: {"outcome": o} for t, o in outcomes.items()}
        with mock.patch.object(g.cti, "sha", lambda p: "x"), mock.patch.object(g, "digest", lambda b: "x"), \
                mock.patch.object(g, "p_script", lambda job, helpers=(): b""), \
                mock.patch.object(g.cti, "reread", lambda d: ({"run_id": "R", "events": []}, {"script_sha256": "s"})), \
                mock.patch.object(g, "connected_checks", lambda *a, **k: ([], "v")), \
                mock.patch.object(g, "label", lambda job, stage: stage), \
                mock.patch.object(g, "target_outcomes", lambda *a: targets):
            return g.p0_state(out, job)

    def test_p0_state_drives_the_pinned_target_and_records_it(self):
        default = self.p0(None, {"rd": "pending", "pc": "pending"})
        self.assertEqual(default["driving"], "rd")
        self.assertNotIn(h.DRIVING_PROPERTY, default)                       # default record unchanged
        pinned = self.p0("pc", {"rd": "pending", "pc": "pending"})
        self.assertEqual((pinned["driving"], pinned[h.DRIVING_PROPERTY]), ("pc", "pc"))
        self.assertIsNone(self.p0("rd", {"rd": "proved", "pc": "pending"})["driving"])

    def flow(self, job, pin, name):
        out = self.root / name
        out.mkdir()
        record = {"job": str(job), "prepared_case_sha256": "p" * 64, "guard": "G", "code": "C", "workspace": "W",
                  "out": str(out)}
        if pin is not None:
            record[h.DRIVING_PROPERTY] = pin
        (out / "flow.json").write_text(json.dumps(record))
        return out

    def checked(self, out):
        with mock.patch.object(g, "code_identity", lambda api: "C"), mock.patch.object(g.native, "load_case"), \
                mock.patch.object(g, "guard_pin", lambda job: "G"):
            return g.checked(out, object())

    def test_checked_requires_the_job_pin_recorded_at_init(self):
        job = job_dir(self.root / "c", "pc")
        self.assertEqual(self.checked(self.flow(job, "pc", "same"))[0][h.DRIVING_PROPERTY], "pc")
        for name, pin in (("missing", None), ("other", "rd")):
            with self.assertRaises(g.GlobalRefused):
                self.checked(self.flow(job, pin, name))
        default = job_dir(self.root / "dflt")
        self.checked(self.flow(default, None, "default"))                   # default runs unchanged
        with self.assertRaises(g.GlobalRefused):
            self.checked(self.flow(default, "pc", "added"))

    def test_init_records_the_job_pin_only(self):
        for pin in (None, "pc"):
            job = job_dir(self.root / f"init-{pin}", pin)
            with mock.patch.object(g, "request_api", lambda api: api), mock.patch.object(g.native, "load_case"), \
                    mock.patch.object(g, "guard_pin", lambda job: "G"), mock.patch.object(g, "code_identity",
                                                                                     lambda api: "C"):
                record = g.init(job, self.root, self.root / f"flow-{pin}", api=object(),
                                helper_objective="strengthen")
            on_disk = json.loads((self.root / f"flow-{pin}" / "flow.json").read_text())
            self.assertEqual(on_disk.get(h.DRIVING_PROPERTY), pin)
            self.assertEqual(record.get(h.DRIVING_PROPERTY), pin)
            self.assertEqual(pin is None, h.DRIVING_PROPERTY not in on_disk)


class PinnedOps(tl.FakeOps):
    def __init__(self, root, consumers, replays, pin=None, **kw):
        super().__init__(root, consumers, replays, **kw)
        self.pin = pin

    def check_job(self, job):
        record = super().check_job(job)
        return dict(record, **({h.DRIVING_PROPERTY: self.pin} if self.pin is not None else {}))


class PinnedM1Ops(tm.M1Ops):
    def __init__(self, root, consumers, replays, pin=None, **kw):
        super().__init__(root, consumers, replays, **kw)
        self.pin = pin

    def check_job(self, job):
        record = super().check_job(job)
        return dict(record, **({h.DRIVING_PROPERTY: self.pin} if self.pin is not None else {}))


class Loop(tl.LoopCase):
    def replays(self, ops):
        return [c[1] for c in ops.calls if c[0] == "replay"]

    def test_pinned_pc_drives_the_contract_round_both_cex_still_replayed(self):
        ops = PinnedOps(self.root, [tl.both(CEX)], [SP, SP], pin="pc")
        loop = self.loop(ops)
        first = loop.step()
        self.assertEqual((first["status"], first["driver"]), ("awaiting_response", "pc"))
        self.assertEqual(self.replays(ops), ["rd", "pc"])
        self.assertEqual(self.index()[h.DRIVING_PROPERTY], "pc")

    def test_default_drives_rd_and_records_no_pin(self):
        ops = PinnedOps(self.root, [tl.both(CEX)], [SP, SP])
        first = self.loop(ops).step()
        self.assertEqual(first["driver"], "rd")
        self.assertNotIn(h.DRIVING_PROPERTY, self.index())

    def test_pinned_target_without_a_spurious_cex_is_unavailable(self):
        ops = PinnedOps(self.root, [{"rd": PROVED, "pc": CEX}], [SP], pin="rd")
        done = self.loop(ops).step()
        self.assertEqual((done["status"], done["outcome"]), ("finished", "unresolved_no_usable_cex"))
        self.assertEqual(done[h.DRIVING_PROPERTY], "rd")
        self.assertEqual(done["replays"], {"pc": SP})                       # PC replayed, not borrowed
        self.assertEqual(ops.count("request"), 0)

    def test_an_original_violation_of_the_other_target_still_stops(self):
        ops = PinnedOps(self.root, [tl.both(CEX)], [SP, "original_violation_witness"], pin="rd")
        done = self.loop(ops).step()
        self.assertEqual((done["outcome"], done["target"]), ("original_violation_witness", "pc"))

    def test_the_job_pin_must_not_change_under_a_loop(self):
        ops = PinnedOps(self.root, [tl.both(CEX)], [SP, SP], pin="pc")
        self.loop(ops)
        ops.pin = "rd"
        with self.assertRaises(bc.LoopRefused):
            bc.Loop(self.root / "loop", ops).step()
        ops.pin = None
        with self.assertRaises(bc.LoopRefused):
            bc.Loop(self.root / "loop", ops).step()

    def test_a_malformed_pin_refuses_init(self):
        with self.assertRaises(h.Refused):
            self.loop(PinnedOps(self.root, [], [], pin="both"))
        self.assertFalse((self.root / "loop").exists())

    def test_a_q_eq_h_loop_drives_its_own_goal(self):
        loop = bc.Loop(self.root / "q")
        loop.data = {"goal_binding": {"name": "q_h_a"}, h.DRIVING_PROPERTY: "rd"}
        self.assertEqual(loop.drivers(["q_h_a"]), ["q_h_a"])
        loop.data = {h.DRIVING_PROPERTY: "pc"}
        self.assertEqual(loop.drivers(["rd", "pc"]), ["pc"])
        self.assertEqual(loop.drivers(["rd"]), [])


class M1(tm.M1Case):
    def test_pinned_pc_selects_the_local_helper_target(self):
        ops = PinnedM1Ops(self.root, [tl.both(PENDING)], [], pin="pc")
        action = self.m1loop(ops).step()
        self.assertEqual((action["kind"], action["target"]), ("helper", "pc"))
        self.assertEqual([c[2] for c in ops.calls if c[0] == "helper_sst"], ["pc"])

    def test_default_selects_rd(self):
        action = self.m1loop(PinnedM1Ops(self.root, [tl.both(PENDING)], [])).step()
        self.assertEqual(action["target"], "rd")

    def test_pinned_target_not_strictly_pending_leaves_h_unavailable(self):
        ops = PinnedM1Ops(self.root, [{"rd": PROVED, "pc": PENDING}], [], pin="rd")
        done = self.m1loop(ops).step()
        self.assertEqual((done["status"], done["outcome"]), ("finished", "unresolved_no_usable_cex"))
        self.assertEqual(ops.count("helper_sst"), 0)


if __name__ == "__main__":
    unittest.main()
