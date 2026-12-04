import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from civ import serv_helper
from civ.experiments import Settings
from civ.helper_flow import Flow, script_for
from civ.generation import Candidate


class ServHelperAdapterTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("CIV_CILL_EXP"), "set CIV_CILL_EXP to the pinned CIll checkout")
    def test_preparation_and_selected_target_preserve_original_context(self):
        with tempfile.TemporaryDirectory() as temporary:
            job = Path(temporary)
            descriptor = serv_helper.prepare(job, os.environ["CIV_CILL_EXP"], "rd", max_fresh_helpers=4)
            case = serv_helper.check_prepared(job, descriptor)
            self.assertEqual(case.targets, tuple(serv_helper.TARGETS.values()))
            self.assertEqual(descriptor["settings"]["engine_jobs"], 2)
            self.assertEqual(descriptor["budgets"], {
                "initial": 60, "target_retry": 60, "candidate": 5, "recheck": 5, "sst": 5,
            })
            self.assertEqual(len(descriptor["original_assumptions"]), 5)
            snapshot = (job / "prepared/serv.init").read_text().splitlines()
            self.assertEqual(len(snapshot), 11)
            self.assertEqual(sum(int(row.split()[1].split("'")[0]) for row in snapshot), 138)
            self.assertEqual(snapshot[0], "reset 1'b1")

            tcl = script_for(job, descriptor, "initial")
            self.assertIn('prepared/load.tcl"', tcl)
            self.assertIn("set_prove_time_limit 60s", tcl)
            self.assertIn('set target "<embedded>::testbench.checker_inst.o_rd_wdata_match"', tcl)
            self.assertIn("civ::prove $target initialized", tcl)
            self.assertNotIn("-with_proven", tcl)
            self.assertNotIn("reset -expression", tcl)
            retry = script_for(job, descriptor, "final")
            self.assertIn("set target_retry_seconds 60", retry)
            self.assertIn("set_prove_time_limit ${target_retry_seconds}s", retry)
            self.assertIn("set recheck_seconds 5", retry)
            self.assertLess(retry.index("event proof_policy"), retry.index("initialized_with_helpers"))
            helper = Candidate("h_test", "wrapper.uut.cpu.alu.add_cy", "example", ("wrapper.uut.cpu.alu.add_cy",))
            candidate_script = script_for(job, descriptor, "candidate", [helper])
            self.assertIn('if {$reason eq "cex"}', candidate_script)
            self.assertLess(candidate_script.index("visualize -save -vcd helper-cex.vcd"),
                            candidate_script.index("event helper_cex_trace"))

            prompt = serv_helper.generation_context(job, descriptor)
            self.assertEqual(prompt["benchmark"]["original_targets"], list(case.targets))
            self.assertEqual(prompt["benchmark"]["prepared_case_manifest"]["inputs"], dict(case.inputs))
            self.assertIn("wrapper.sv", prompt["sources"])
            self.assertLessEqual(prompt["source_selection"]["text_bytes"], serv_helper.SOURCE_TEXT_CAP)
            all_hdl = {name for name, _ in case.inputs if Path(name).suffix in {".v", ".sv", ".vh"}}
            self.assertEqual(set(prompt["sources"]) | set(prompt["source_selection"]["omitted"]), all_hdl)
            with patch.object(serv_helper, "SOURCE_TEXT_CAP", 1024):
                limited = serv_helper.generation_context(job, descriptor)
                self.assertTrue(limited["source_selection"]["omitted"])
                self.assertLessEqual(limited["source_selection"]["text_bytes"], 1024)

            unexpected = job / "prepared/extra.vh"
            unexpected.write_text("")
            with self.assertRaisesRegex(ValueError, "Unexpected file"):
                serv_helper.check_prepared(job, descriptor)
            unexpected.unlink()
            (job / "prepared/serv.init").write_text("reset 1'b0\n")
            with self.assertRaisesRegex(ValueError, "Input hash mismatch"):
                serv_helper.check_prepared(job, descriptor)

    def test_native_roster_and_single_target_status(self):
        targets = list(serv_helper.TARGETS.values())
        descriptor = {"original_targets": targets, "target": targets[0]}
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            (path / "helper-native.json").write_text(json.dumps({"version": "2024.12p002"}))
            context = {
                "event": "serv_context", "original_targets": " ".join(targets),
                "original_assumptions": " ".join(serv_helper.ASSUMPTIONS), "init_state": "serv.init",
            }
            run = {"events": [context], "run_dir": str(path)}
            self.assertEqual(serv_helper.check_native(run, descriptor, "sst"), "2024.12p002")
            context["original_targets"] = targets[0]
            with self.assertRaisesRegex(ValueError, "native SERV context"):
                serv_helper.check_native(run, descriptor, "sst")
        result = serv_helper.target_status(descriptor, {"mode": "normal", "verdict": "proven"})
        self.assertEqual(result["target_statuses"], {targets[0]: "proven", targets[1]: "unattempted"})
        self.assertFalse(result["whole_case_proved"])
        diagnostic = serv_helper.target_status(
            descriptor, {"mode": "capability_diagnostic", "initial_verdict": "inconclusive", "verdict": "proven"},
        )
        self.assertEqual(diagnostic["target_statuses"][targets[0]], "pending")

    def test_final_policy_is_checked_before_native_selected_target(self):
        descriptor = {
            "original_targets": list(serv_helper.TARGETS.values()), "target": serv_helper.TARGETS["rd"],
            "settings": {
                "execution_mode": "serial", "engine_mode": "auto", "engine_jobs": 2,
                "prove_limit_seconds": 60, "watchdog_seconds": 120, "queue_timeout_seconds": 300,
            },
        }
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            (path / "helper-native.json").write_text(json.dumps({"version": "2024.12p002"}))
            context = {
                "event": "serv_context", "original_targets": " ".join(descriptor["original_targets"]),
                "original_assumptions": " ".join(serv_helper.ASSUMPTIONS), "init_state": "serv.init",
            }
            selection = {"event": "selected_helper"}
            policy = {"event": "proof_policy", "prove_time_limit": "60s", "engine_mode": "auto"}
            target = {"event": "property", "query_kind": "initialized_with_helpers",
                      "property": descriptor["target"]}
            run = {"events": [context, selection, policy, target], "run_dir": str(path)}
            self.assertEqual(serv_helper.check_native(run, descriptor, "final"), "2024.12p002")
            run["events"] = [context, selection, target, policy]
            with self.assertRaisesRegex(ValueError, "final proof policy"):
                serv_helper.check_native(run, descriptor, "final")
            run["events"] = [context, selection, dict(policy, prove_time_limit="5s"), target]
            with self.assertRaisesRegex(ValueError, "final proof policy"):
                serv_helper.check_native(run, descriptor, "final")

    def test_watchdog_must_cover_all_fresh_helpers_and_same_target_budget(self):
        settings = Settings("serial", "auto", 2, 60, 110, 300)
        with self.assertRaisesRegex(ValueError, "longest proof phase"):
            serv_helper.phase_budgets(settings, 4)

    def test_no_arbitrary_prepared_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            flow = Flow(Path(temporary) / "job")
            with self.assertRaisesRegex(ValueError, "Select one SERV original target"):
                flow.start_serv(temporary, "substitute")
            self.assertFalse(flow.job.exists())
