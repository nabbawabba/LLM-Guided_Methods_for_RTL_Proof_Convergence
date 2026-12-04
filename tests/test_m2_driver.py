"""Offline tests for the thin M2 driver against the copied reviewed toy hp.

FakeJasper (from test_hierarchy_pilot) stands in for Jasper, including its SST projection
and its scripted MOCK gate cover statuses; helper/contract responses are test fixtures,
not model output. The main paths use the ACTUAL hp gate: `resume-helper` makes the one
gate call and the driver reads it through hp's read-only `blocking_gate`. The few
controller-only checks that need a status hp cannot produce use an explicitly named
`mock_gate`; they are not integration evidence. Nothing here is native evidence.
"""

import contextlib
import io
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest import mock

from civ import hierarchy_pilot as hp
from civ import m2_driver as m2
from test_hierarchy_pilot import FakeJasper, HELPER, LEGAL, TOP_FALSE_CEX, TRUE_CEX

ORIGIN = "test-fixture:not-model-output"
PENDING = ("undetermined", None)
PROVEN = ("proven", None)
H1 = "pb != 2'h3"
NO_READBACK = {"blocking_gate": lambda events: [e for e in events if not e["event"].startswith("blk_init")]}


def mock_gate(statuses, eligible=None):
    """MOCK gate for controller-only route checks (not hp, not integration): id -> status."""
    def gate(cti_job, record):
        status = statuses.get(record["id"], "inconclusive")
        return {"candidate_id": record["id"], "expression": record["text"], "status": status,
                "eligible": status == "blocked" if eligible is None else eligible,
                "check_key": "mock", "gate_run_id": "mock-run"}
    return gate


class DriverCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.dir = self.root / "m2"

    def tearDown(self):
        self.tmp.cleanup()

    def driver(self, fake, gate=m2.blocking_gate, **policy):
        d = m2.Driver(self.dir, launcher=fake, gate=gate)
        if not (self.dir / m2.FILE).exists():
            d.init(**policy)
        return d

    def response(self, *expressions):
        path = self.root / f"helper-{len(list(self.root.glob('helper-*.json')))}.json"
        vocabulary = set(hp.TOP_VOCABULARY)
        path.write_text(json.dumps({"candidates": [
            {"id": f"h_fixture_{i}", "expression": text, "rationale": "test fixture, not model output",
             "signals": sorted(set(re.findall(r"[a-z]+", text)) & vocabulary)}
            for i, text in enumerate(expressions)]}))
        return path

    def answer(self, d, action, path, origin=ORIGIN):
        return d.step(path, action["request_sha256"], origin)

    def purposes(self, fake):
        return [purpose for purpose, _ in fake.scripts]

    def state(self, name):
        return json.loads((self.dir / "jobs" / name / hp.STATE).read_text())

    def job(self, name):
        return str(self.dir / "jobs" / name)

    def edit(self, name, change):
        path = self.dir / "jobs" / name / hp.STATE
        state = json.loads(path.read_text())
        change(state)
        path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


class TestRoutes(DriverCase):
    def test_reviewed_hp_dependencies_are_present(self):
        self.assertTrue(callable(hp.blocking_gate) and callable(hp.direct_h_predecessor))
        self.assertEqual(m2.IMPORT_CAP, hp.MAX_HELPERS * hp.MAX_HELPER_ROUNDS)
        self.assertEqual((hp.MAX_HELPERS, m2.IMPORT_CAP), (2, 4))

    def test_direct_success_stops_early_and_is_idempotent(self):
        fake = FakeJasper(self.root, b0=[PROVEN])
        d = self.driver(fake)
        result = d.step()
        self.assertEqual(result["outcome"], "p_proved_directly")
        self.assertEqual(self.purposes(fake), ["b0_full"])
        self.assertEqual(d.step()["outcome"], "p_proved_directly")
        self.assertEqual(len(fake.scripts), 1)  # re-derived, nothing relaunched
        self.assertEqual(result["accumulated_external_call_seconds"], 1.5)

    def test_natural_pending_actual_gate_direct_h_then_p_under_h(self):
        fake = FakeJasper(self.root, b0=[PENDING], sst=[{}], direct=[PROVEN], p=[PROVEN])
        d = self.driver(fake)
        waiting = d.step()
        self.assertEqual((waiting["status"], waiting["kind"]), ("awaiting_response", "helper"))
        self.assertEqual(self.state("cti1")["sst_role"], "after_natural_pending")
        self.assertEqual(d.step()["request_sha256"], waiting["request_sha256"])  # no relaunch, no duplicate
        self.assertEqual(self.purposes(fake), ["b0_full", "sst_cti"])
        done = self.answer(d, waiting, self.response(HELPER))
        self.assertEqual(done["outcome"], "p_proved_under_certified_h")
        self.assertEqual([h["certified_via"] for h in done["helpers"]], ["direct"])
        # resume-helper made the one gate call; the driver only read it.
        self.assertEqual(self.purposes(fake),
                         ["b0_full", "sst_cti", "blocking_gate", "direct_h_full", "p_under_certified_h"])
        row, = done["gates"][0]["candidates"]
        cti = self.state("cti1")
        self.assertEqual((row["id"], row["expression"], row["blocking"], row["eligible"]),
                         ("h_fixture_0", HELPER, "blocked", True))
        self.assertEqual(row["gate_run_id"], cti["helper_gate"]["link"]["run_id"])
        self.assertEqual(row["check_key"], self.state("h1-h_fixture_0-direct")["h_binding"]["gate"]["check_key"])
        self.assertEqual(len(done["manual_pauses"]), 1)
        self.assertEqual(len([e for e in d.data["log"] if e["kind"] == "request_emitted"]), 1)
        self.assertEqual(d.step()["outcome"], "p_proved_under_certified_h")
        with contextlib.redirect_stdout(io.StringIO()):
            m2.main(["status", "--driver", str(self.dir)], launcher=fake)
        self.assertEqual(self.purposes(fake).count("blocking_gate"), 1)  # no extra gate after resume-helper

    def test_natural_direct_pending_goes_through_core_with_predecessor(self):
        fake = FakeJasper(self.root, b0=[PENDING], sst=[{}], direct=[PENDING],
                          cut=[("cex", TRUE_CEX[:1]), PROVEN], replay=["unreachable"],
                          provider=[PROVEN], p=[PROVEN])
        d = self.driver(fake)
        contract = self.answer(d, d.step(), self.response(HELPER))
        self.assertEqual((contract["status"], contract["kind"]), ("awaiting_response", "contract"))
        core = self.state("h1-h_fixture_0-core")
        self.assertEqual(core["route"], "natural")
        self.assertEqual(core["direct_h"]["job"], self.job("h1-h_fixture_0-direct"))
        done = d.step(LEGAL, contract["request_sha256"], "seeded-control:test")
        self.assertEqual(done["outcome"], "p_proved_under_certified_h")
        self.assertEqual(done["helpers"][0]["certified_via"], "modular")
        self.assertEqual(self.state("p2")["dependencies"][0]["job"], self.job("h1-h_fixture_0-core"))

    def test_core_with_other_direct_predecessor_is_refused(self):
        fake = FakeJasper(self.root, b0=[PENDING], sst=[{}], direct=[PENDING],
                          cut=[("cex", TRUE_CEX[:1])], replay=["unreachable"])
        d = self.driver(fake)
        self.answer(d, d.step(), self.response(HELPER))
        self.edit("h1-h_fixture_0-core", lambda s: s.update(direct_h={"job": "/elsewhere/direct"}))
        with self.assertRaises(ValueError):
            d.step()

    def test_false_h_is_dropped_and_p_is_not_reproved(self):
        fake = FakeJasper(self.root, b0=[PENDING], sst=[{}], direct=[("cex", TOP_FALSE_CEX)])
        d = self.driver(fake)
        done = self.answer(d, d.step(), self.response(HELPER))
        self.assertEqual(done["outcome"], "unresolved_no_new_certified_helper")
        self.assertEqual(self.state("h1-h_fixture_0-direct")["outcome"], "helper_refuted_p_unaffected")
        self.assertNotIn("p_under_certified_h", self.purposes(fake))

    def test_p_still_pending_after_one_round(self):
        fake = FakeJasper(self.root, b0=[PENDING], sst=[{}], direct=[PROVEN], p=[PENDING])
        d = self.driver(fake)
        done = self.answer(d, d.step(), self.response(HELPER))
        self.assertEqual(done["outcome"], "unresolved_p_pending_under_certified_h")

    def test_second_round_retains_and_appends_certified_h(self):
        fake = FakeJasper(self.root, b0=[PENDING], sst=[{}, {}], direct=[PROVEN, PROVEN], p=[PENDING, PROVEN])
        d = self.driver(fake, max_helper_rounds=2)
        second = self.answer(d, d.step(), self.response(HELPER))
        self.assertEqual(second["job"], self.job("cti2"))
        self.assertEqual([dep["job"] for dep in self.state("p2")["dependencies"]], [self.job("h1-h_fixture_0-direct")])
        done = self.answer(d, second, self.response(H1))
        self.assertEqual(done["outcome"], "p_proved_under_certified_h")
        expected = [self.job(n) for n in ("h1-h_fixture_0-direct", "h2-h_fixture_0-direct")]
        self.assertEqual([dep["job"] for dep in self.state("p3")["dependencies"]], expected)
        for job in expected:  # every assumed H was itself proved and certified, never a peer assumption
            self.assertEqual(json.loads((Path(job) / hp.STATE).read_text())["outcome"], "proved_full")
            hp.certified_helper(job, "M2")
        self.assertEqual([h["round"] for h in done["helpers"]], [1, 2])
        self.assertEqual(self.purposes(fake).count("blocking_gate"), 2)  # one per CTI, none added

    def test_two_rounds_of_two_h_import_all_four(self):
        fake = FakeJasper(self.root, b0=[PENDING], sst=[{}, {}], direct=[PROVEN] * 4, p=[PENDING, PROVEN])
        d = self.driver(fake, max_helper_rounds=2)
        second = self.answer(d, d.step(), self.response(HELPER, H1))
        self.assertEqual(second["job"], self.job("cti2"))
        self.assertEqual(len(self.state("p2")["dependencies"]), 2)
        done = self.answer(d, second, self.response("pc != 2'h3", "pb != 2'h2"))
        self.assertEqual(done["outcome"], "p_proved_under_certified_h")
        expected = [self.job(f"h{r}-h_fixture_{i}-direct") for r in (1, 2) for i in (0, 1)]
        self.assertEqual([dep["job"] for dep in self.state("p3")["dependencies"]], expected)  # none dropped
        self.assertEqual([h["job"] for h in done["helpers"]], expected)
        self.assertEqual(done["import_cap"], 4)
        for job in expected:
            hp.certified_helper(job, "M2")

    def test_import_cap_stops_explicitly_before_another_cti(self):
        fake = FakeJasper(self.root, b0=[PENDING], sst=[{}], direct=[PROVEN, PROVEN], p=[PENDING])
        d = self.driver(fake, max_helper_rounds=2)
        with mock.patch.object(m2, "IMPORT_CAP", 2):  # the real cap is 4; this exercises the guard only
            done = self.answer(d, d.step(), self.response(HELPER, H1))
        self.assertEqual((done["outcome"], done["import_limit"]), ("unresolved_helper_import_limit", 2))
        self.assertEqual(len(done["helpers"]), 2)  # both certified H listed, none silently dropped
        self.assertFalse((self.dir / "jobs" / "cti2").exists())

    def test_forced_diagnostic_after_proved_p_and_proved_direct_h(self):
        fake = FakeJasper(self.root, b0=[PROVEN], sst=[{}], direct=[PROVEN],
                          cut=[("cex", TRUE_CEX[:1]), PROVEN], replay=["unreachable"],
                          provider=[PROVEN], p=[PROVEN])
        d = self.driver(fake, forced_diagnostic=True)
        contract = self.answer(d, d.step(), self.response(HELPER))
        self.assertIsNone(self.state("h1-h_fixture_0-core").get("direct_h"))  # forced core names no predecessor
        done = d.step(LEGAL, contract["request_sha256"], "seeded-control:test")
        self.assertEqual(done["outcome"], "diagnostic_p_proved_under_certified_h")
        self.assertEqual(self.state("cti1")["sst_role"], "diagnostic_after_proved")
        self.assertEqual(done["gates"][0]["candidates"][0]["blocking"], "blocked")
        for name in ("p1", "cti1", "h1-h_fixture_0-direct", "h1-h_fixture_0-core", "p2"):
            self.assertEqual(self.state(name)["route"], "forced_diagnostic", name)


class TestGate(DriverCase):
    def test_missing_hp_gate_fails_closed(self):
        fake = FakeJasper(self.root, b0=[PENDING], sst=[{}])
        d = self.driver(fake)
        with mock.patch.object(hp, "blocking_gate", None):
            stopped = self.answer(d, d.step(), self.response(HELPER))
            self.assertEqual((stopped["status"], stopped["stage"]), ("stopped", "awaiting_blocking_gate"))
            self.assertEqual(d.step()["stage"], "awaiting_blocking_gate")
        self.assertEqual(self.purposes(fake), ["b0_full", "sst_cti", "blocking_gate"])  # hp's one gate; no H proof

    def test_id_and_formula_mapping_to_hp(self):
        fake = FakeJasper(self.root, b0=[PENDING], sst=[{}], gate=[{"H0": "undetermined"}], direct=[PROVEN],
                          p=[PROVEN])
        d = self.driver(fake)
        waiting = d.step()
        with mock.patch.object(hp, "blocking_gate", wraps=hp.blocking_gate) as spy:
            done = self.answer(d, waiting, self.response(HELPER, H1))
        cti = self.job("cti1")
        self.assertEqual(spy.call_args_list[:2], [mock.call(cti, "h_fixture_0", expression=HELPER),
                                                  mock.call(cti, "h_fixture_1", expression=H1)])
        self.assertEqual(done["outcome"], "p_proved_under_certified_h")
        self.assertEqual([(g["id"], g["blocking"], g["eligible"]) for g in done["gates"][0]["candidates"]],
                         [("h_fixture_0", "inconclusive", False), ("h_fixture_1", "blocked", True)])
        self.assertFalse((self.dir / "jobs" / "h1-h_fixture_0-direct").exists())  # only blocked is proved
        self.assertTrue((self.dir / "jobs" / "h1-h_fixture_1-direct").exists())

    def test_actual_ineligible_statuses_stop_with_no_blocking_helper(self):
        cases = {"not_blocked": ({"H0": "covered"}, {}), "inconclusive": ({"H0": "undetermined"}, {}),
                 "inconclusive_context": ({}, NO_READBACK)}
        for status, (gate, mutate) in cases.items():
            with self.subTest(status=status):
                shutil.rmtree(self.dir, ignore_errors=True)
                fake = FakeJasper(self.root, b0=[PENDING], sst=[{}], gate=[gate])
                fake.mutate.update(mutate)
                d = self.driver(fake)
                done = self.answer(d, d.step(), self.response(HELPER))
                self.assertEqual(self.state("cti1")["outcome"], "no_blocking_helper")
                self.assertEqual(done["outcome"], "unresolved_no_blocking_helper")
                self.assertEqual((done["gate"][0]["blocking"], done["gate"][0]["eligible"]), (status, False))
                self.assertNotIn("direct_h_full", self.purposes(fake))
                self.assertEqual(self.purposes(fake).count("blocking_gate"), 1)

    def test_no_admissible_helper_runs_no_gate(self):
        fake = FakeJasper(self.root, b0=[PENDING], sst=[{}])
        d = self.driver(fake)
        done = self.answer(d, d.step(), self.response("qq != 1'b0"))
        self.assertEqual(self.state("cti1")["outcome"], "no_admissible_helper")
        self.assertEqual(done["outcome"], "unresolved_no_admissible_helper")
        self.assertEqual(self.purposes(fake), ["b0_full", "sst_cti"])

    def test_stored_or_native_gate_edits_are_refused(self):
        fake = FakeJasper(self.root, b0=[PENDING], sst=[{}], gate=[{"H0": "covered"}])
        d = self.driver(fake)
        self.answer(d, d.step(), self.response(HELPER))
        def promote(state):  # a stored-JSON shortcut would now see an eligible, admitted H
            state["helper_gate"]["verdicts"]["H0"] = "blocked"
            state["candidates"][0]["gate"] = "blocked"
            state["outcome"] = "helper_candidates_admitted"
        self.edit("cti1", promote)
        with self.assertRaises(ValueError):
            d.step()
        self.assertNotIn("direct_h_full", self.purposes(fake))
        shutil.rmtree(self.dir)
        fake = FakeJasper(self.root, b0=[PENDING], sst=[{}], direct=[PROVEN], p=[PROVEN])
        d = self.driver(fake)
        waiting = d.step()
        with mock.patch.object(m2.Driver, "candidate", side_effect=AssertionError("stop before H proof")):
            with self.assertRaises(AssertionError):
                self.answer(d, waiting, self.response(HELPER))
        run_dir = Path(self.state("cti1")["helper_gate"]["link"]["run_dir"])
        result = json.loads((run_dir / "result.json").read_text())
        for event in result["events"]:
            if event.get("property") == "CIV_BLK_H_H0":
                event.update(status="covered", validity_status="covered", raw_reason="covered", trace_id="1")
        (run_dir / "result.json").write_text(json.dumps(result))
        with self.assertRaises(ValueError):
            d.step()
        self.assertNotIn("direct_h_full", self.purposes(fake))

    def test_controller_only_mock_statuses_never_prove(self):
        # MOCK gate: hp cannot produce these; they check the driver's own status handling only.
        for gate in (mock_gate({"h_fixture_0": "maybe"}), mock_gate({"h_fixture_0": "not_blocked"}, eligible=True)):
            with self.subTest(gate=gate):
                shutil.rmtree(self.dir, ignore_errors=True)
                fake = FakeJasper(self.root, b0=[PENDING], sst=[{}])
                d = self.driver(fake, gate=gate)
                with self.assertRaises(ValueError):
                    self.answer(d, d.step(), self.response(HELPER))
                self.assertNotIn("direct_h_full", self.purposes(fake))

    def test_gate_answer_for_another_candidate_is_refused(self):
        record = {"id": "h_fixture_0", "text": HELPER}
        other = {"candidate_id": "h_fixture_0", "expression": H1, "status": "blocked", "eligible": True}
        with mock.patch.object(hp, "blocking_gate", return_value=other):
            with self.assertRaisesRegex(ValueError, "another candidate"):
                m2.blocking_gate("/cti", record)


class TestRefusals(DriverCase):
    def refused(self, call):
        with self.assertRaises(ValueError):
            call()

    def test_policy_bounds(self):
        for policy in ({"max_helper_rounds": 3}, {"max_contract_rounds": 3}, {"h_direct_limit": 20.0},
                       {"max_helpers": hp.MAX_HELPERS + 1}, {"jobs": 3}, {"target": "H"}):
            self.refused(lambda: m2.Driver(self.root / f"x{len(policy)}{list(policy)[0]}").init(**policy))
        self.refused(lambda: m2.Driver(Path("relative")))

    def test_index_and_child_tampering(self):
        fake = FakeJasper(self.root, b0=[PROVEN])
        d = self.driver(fake)
        d.step()
        data = json.loads((self.dir / m2.FILE).read_text())
        data["policy"]["max_helper_rounds"] = 3
        (self.dir / m2.FILE).write_text(json.dumps(data))
        self.refused(d.step)
        data["policy"]["max_helper_rounds"] = 1
        (self.dir / m2.FILE).write_text(json.dumps(data))
        (self.dir / "jobs" / "extra").mkdir()
        self.refused(d.step)

    def test_child_with_other_route_is_refused(self):
        fake = FakeJasper(self.root, b0=[PROVEN])
        d = self.driver(fake)
        with contextlib.redirect_stdout(io.StringIO()):
            hp.main(["full", "--job", self.job("p1"), "--target", "P_TRUE", "--route",
                     "forced_diagnostic", "--arm", "M2", "--time-limit", "20", "--timeout", "120"], launcher=fake)
        self.refused(d.step)

    def test_core_without_pending_direct_is_refused(self):
        fake = FakeJasper(self.root, b0=[PENDING], sst=[{}], direct=[PROVEN], p=[PROVEN])
        d = self.driver(fake)
        self.answer(d, d.step(), self.response(HELPER))
        (self.dir / "jobs" / "h1-h_fixture_0-core").mkdir()
        self.refused(d.step)

    def test_wrong_or_unexpected_response(self):
        fake = FakeJasper(self.root, b0=[PENDING], sst=[{}])
        d = self.driver(fake)
        waiting = d.step()
        self.refused(lambda: d.step(self.response(HELPER), "0" * 64, ORIGIN))
        self.refused(lambda: d.step(self.response(HELPER), waiting["request_sha256"], " "))
        shutil.rmtree(self.dir)
        d2 = self.driver(FakeJasper(self.root, b0=[PROVEN]))
        d2.step()
        self.refused(lambda: d2.step(self.response(HELPER), "0" * 64, ORIGIN))

    def test_cli(self):
        fake = FakeJasper(self.root, b0=[PROVEN])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            m2.main(["init", "--driver", str(self.dir)], launcher=fake)
            m2.main(["step", "--driver", str(self.dir)], launcher=fake)
        self.assertIn('"outcome": "p_proved_directly"', out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as status:
            m2.main(["status", "--driver", str(self.dir)], launcher=fake)
        self.assertIn("p_proved_directly", status.getvalue())
        self.assertEqual(len(fake.scripts), 1)


if __name__ == "__main__":
    unittest.main()
