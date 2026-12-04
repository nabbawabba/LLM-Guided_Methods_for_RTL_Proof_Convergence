"""Offline checks for the four-cell Gray proof-policy diagnostic. No Jasper here."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from examples.diagnostics import gray_proof_policy as policy


def property_event(target, kind, **fields):
    event = {
        "event": "property", "property": target, "query_kind": kind,
        "status": "proven", "validity_status": "proven", "raw_reason": "proven",
        "target_bound": "0", "sst": "0", "helper": "0", "engine": "N",
    }
    event.update(fields)
    return event


def runner_result(events, outcome="completed", returncode=0, **extra):
    data = {
        "run_id": "RUN-1", "run_dir": "/nonexistent-gray-policy-run", "outcome": outcome,
        "returncode": returncode, "error": None, "elapsed_seconds": 1.5, "events": events,
        "sources_changed": False, "artifact_errors": [], "retained_slot": None,
    }
    data.update(extra)
    return data


def clean_pins(phase):
    return {"phase": phase, "digests": {"cell.tcl": "a" * 64}, "mismatches": []}


def record_for(events, cell=policy.CELLS[0], pins_before=None, pins_after=None, **extra):
    result = runner_result(events, **extra)
    return policy.cell_record(
        cell, Path("cell.tcl"), "0" * 64, result, policy.SOURCE_PIN,
        pins_before or clean_pins("before"), pins_after or clean_pins("after"),
    )


class CellMatrixTests(unittest.TestCase):
    def test_four_serial_cells_cross_the_two_flag_groups(self):
        self.assertEqual(len(policy.CELLS), 4)
        self.assertEqual(len({cell.name for cell in policy.CELLS}), 4)
        self.assertEqual(
            {(cell.prefer_shortest, cell.dump_trace) for cell in policy.CELLS},
            {(False, False), (False, True), (True, False), (True, True)},
        )
        for cell in policy.CELLS:
            with self.subTest(cell=cell.name):
                flags = cell.flags()
                self.assertEqual(flags.count(policy.PREFER_FLAG), int(cell.prefer_shortest))
                self.assertEqual(
                    [token for token in policy.DUMP_FLAGS if token in flags],
                    list(policy.DUMP_FLAGS) if cell.dump_trace else [],
                )
                self.assertEqual(flags[flags.index("-time_limit") + 1], policy.PROVE_LIMIT)


class ScriptTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.output = self.root / "evidence"
        self.output.mkdir()
        self.scripts = {}
        for cell in policy.CELLS:
            contents, contract_call = policy.render_script(cell, self.output)
            self.scripts[cell.name] = (contents.decode("utf-8"), contract_call)

    def test_scripts_differ_only_in_the_contract_prove_line(self):
        baseline = self.scripts[policy.CELLS[0].name][0].encode()
        for cell in policy.CELLS:
            with self.subTest(cell=cell.name):
                text, contract_call = self.scripts[cell.name]
                difference = policy.script_difference(baseline, text.encode())
                self.assertEqual(len(difference), 0 if cell is policy.CELLS[0] else 1)
                # No cell identity enters the proof script, so the only varying line
                # is the contract prove line itself.
                self.assertNotIn(cell.name, text)
                self.assertIn(f"set cell \"{policy.SCRIPT_LABEL}\"", text)
                for entry in difference:
                    self.assertIn(f"civ::prove {policy.CONTRACT_TARGET}", entry["cell"])
                    self.assertIn(f"civ::prove {policy.CONTRACT_TARGET}", entry["baseline"])
                    self.assertEqual(entry["cell"], contract_call)
                # The varied groups appear only on the contract query. Count whole
                # tokens: `-dump_trace` is a prefix of `-dump_trace_type` and
                # `-dump_trace_dir`, so substring counting would overcount.
                script_tokens = text.split()
                call_tokens = contract_call.split()
                self.assertEqual(script_tokens.count(policy.PREFER_FLAG),
                                 int(cell.prefer_shortest))
                self.assertEqual(call_tokens.count(policy.PREFER_FLAG),
                                 int(cell.prefer_shortest))
                for token in policy.DUMP_FLAGS:
                    self.assertEqual(script_tokens.count(token), int(cell.dump_trace), token)
                    self.assertEqual(call_tokens.count(token), int(cell.dump_trace), token)
                # The whole dump group travels together, in order, on that one line.
                if cell.dump_trace:
                    start = call_tokens.index(policy.DUMP_FLAGS[0])
                    self.assertEqual(call_tokens[start:start + len(policy.DUMP_FLAGS)],
                                     list(policy.DUMP_FLAGS))

    def test_helper_query_and_global_default_are_identical_everywhere(self):
        helper_lines = set()
        for cell in policy.CELLS:
            text = self.scripts[cell.name][0]
            lines = text.splitlines()
            helper = [line for line in lines if f"civ::prove {policy.HELPER_TARGET}" in line]
            self.assertEqual(len(helper), 1)
            helper_lines.add(helper[0])
            helper_tokens = helper[0].split()
            self.assertNotIn(policy.PREFER_FLAG, helper_tokens)
            for token in policy.DUMP_FLAGS:
                self.assertNotIn(token, helper_tokens)
            self.assertIn(f"-time_limit {policy.PROVE_LIMIT}", helper[0])
            # The documented default is set explicitly in every cell, including prefer-off.
            self.assertEqual(text.count("set_prove_prefer_shortest off"), 1)
            self.assertIn(f"contract_setup {policy.TOP}", text)
            self.assertNotIn("set_engine_mode", text)
            self.assertNotIn("jg ", text)
        self.assertEqual(len(helper_lines), 1)

    def test_helper_gate_precedes_and_guards_the_contract_query(self):
        lines = self.scripts[policy.CELLS[0].name][0].splitlines()

        def where(fragment):
            matches = [index for index, line in enumerate(lines) if fragment in line]
            self.assertEqual(len(matches), 1, fragment)
            return matches[0]

        # Each step is located by its own command, never by an offset from another.
        at = {
            "empty_inventory_check": where("Unexpected pre-existing native property inventory"),
            "helper_assert": where(f"assert -name {policy.HELPER_TARGET}"),
            "helper_prove": where(f"civ::prove {policy.HELPER_TARGET}"),
            "helper_info": where(f"get_property_info {policy.HELPER_TARGET}"),
            "accepted_reasons": where("set accepted_reasons {"),
            "rejected_reasons": where("set rejected_reasons {"),
            "gate_expression": where("set helper_ok [expr"),
            "gate_event": where("event helper_gate"),
            "gate_branch": where("if {!$helper_ok} {"),
            "skip_event": where("event contract_skipped"),
            "else_branch": where("} else {"),
            "assume_support": where(f"assume -name {policy.HELPER_SUPPORT}"),
            "assume_inventory_scan": where("lappend observed_assumes"),
            "assume_inventory_check": where("[lsort $observed_assumes] ne"),
            "assume_inventory_error": where("Unexpected native assume inventory"),
            "contract_assert": where(f"assert -name {policy.CONTRACT_TARGET}"),
            "contract_prove": where(f"civ::prove {policy.CONTRACT_TARGET}"),
        }
        expected = [
            "empty_inventory_check", "helper_assert", "helper_prove", "helper_info",
            "accepted_reasons", "rejected_reasons", "gate_expression", "gate_event",
            "gate_branch", "skip_event", "else_branch", "assume_support",
            "assume_inventory_scan", "assume_inventory_check", "assume_inventory_error",
            "contract_assert", "contract_prove",
        ]
        self.assertEqual(sorted(expected, key=at.get), expected)
        # The skip emit is the whole negative branch; the contract work is the positive one.
        self.assertLess(at["gate_branch"], at["skip_event"])
        self.assertLess(at["skip_event"], at["else_branch"])
        self.assertLess(at["else_branch"], at["contract_prove"])
        self.assertTrue(lines[at["contract_prove"]].startswith("    "))
        self.assertTrue(lines[at["assume_support"]].startswith("    "))
        # The gate consults the reason of this very prove call, not only the flags.
        gate = lines[at["gate_expression"]]
        self.assertIn("$rejected_reasons $helper_reason", gate)
        self.assertIn("$accepted_reasons $helper_reason", gate)
        for field in ("status", "validity_status", "target_bound", "sst", "helper"):
            self.assertIn(f"dict get $helper_info {field}", gate)
        self.assertIn("set accepted_reasons {proven determined}", lines[at["accepted_reasons"]])
        rejected_list = lines[at["rejected_reasons"]].split("{")[1].split("}")[0].split()
        for rejected in ("overconstrained", "failed", "aborted", "time_limit"):
            self.assertIn(rejected, rejected_list)
        # The inventory check names exactly the one proved support, nothing else.
        check = lines[at["assume_inventory_check"]]
        self.assertIn(policy.HELPER_SUPPORT, check)
        self.assertNotIn(policy.CONTRACT_TARGET, check)
        self.assertIn(policy.HELPER_SUPPORT, lines[at["assume_support"]])


class RecordTests(unittest.TestCase):
    def test_proved_helper_then_queried_contract_is_recorded_without_errors(self):
        record = record_for([
            property_event(policy.HELPER_TARGET, policy.HELPER_KIND),
            {"event": "helper_gate", "cell": policy.CELLS[0].name, "accepted": "1",
             "reason": "proven"},
            property_event(policy.CONTRACT_TARGET, policy.CONTRACT_KIND,
                           status="undetermined", validity_status="unknown",
                           raw_reason="time_limit", min_length="815"),
        ])
        self.assertTrue(record["helper"]["natively_proved"])
        self.assertTrue(record["contract_queried"])
        self.assertEqual(record["contract"]["verdict"], "pending")
        self.assertEqual(record["contract"]["native"]["min_length"], "815")
        self.assertEqual(record["integrity_errors"], [])
        self.assertEqual(record["launch_attempts"], 1)
        self.assertTrue(record["native_exit_zero_is_not_proof"])

    def test_native_exit_zero_is_not_a_proof(self):
        for name, fields in {
            "undetermined": {"status": "undetermined", "validity_status": "unknown",
                             "raw_reason": "time_limit"},
            "sst_trace": {"sst": "1"},
            "bounded": {"target_bound": "3"},
            "helper_flag": {"helper": "1"},
        }.items():
            with self.subTest(case=name):
                record = record_for([property_event(policy.HELPER_TARGET, policy.HELPER_KIND, **fields)])
                self.assertEqual(record["runner"]["returncode"], 0)
                self.assertTrue(record["runner_outcome_completed"])
                self.assertFalse(record["helper"]["natively_proved"])
                self.assertEqual(record["helper"]["verdict"], "pending")

    def test_pending_or_interrupted_helper_prevents_the_contract_query(self):
        pending = record_for([
            property_event(policy.HELPER_TARGET, policy.HELPER_KIND, status="undetermined",
                           validity_status="unknown", raw_reason="time_limit"),
            {"event": "helper_gate", "cell": policy.CELLS[0].name, "accepted": "0",
             "reason": "undetermined"},
            {"event": "contract_skipped", "cell": policy.CELLS[0].name,
             "reason": "helper_not_proved"},
        ])
        self.assertFalse(pending["helper"]["natively_proved"])
        self.assertFalse(pending["contract_queried"])
        self.assertEqual(pending["contract"]["verdict"], "pending")
        self.assertEqual(pending["contract_skipped_reason"], "helper_not_proved")
        self.assertEqual(pending["integrity_errors"], [])

        interrupted = record_for([], outcome="watchdog_timeout", returncode=None)
        self.assertFalse(interrupted["helper"]["queried"])
        self.assertFalse(interrupted["contract_queried"])
        self.assertFalse(interrupted["runner_outcome_completed"])
        self.assertEqual(interrupted["integrity_errors"], [])
        summary = policy.summarize(
            {"artifact_dir": "x", "claims": "c", "pair_manifest": {}, "inputs": {}},
            [interrupted],
        )
        # An interrupted cell is pending, and the diagnostic is not complete.
        self.assertFalse(summary["diagnostic_completed"])
        self.assertEqual(summary["correlation"][0]["contract_verdict"], "pending")

    def test_a_stale_proven_flag_with_an_unsuccessful_reason_cannot_enable_the_contract(self):
        for reason in ("time_limit", "overconstrained", "failed", "aborted"):
            with self.subTest(reason=reason):
                # Flags look proved, but this call's own reason was not a fresh proof.
                record = record_for([
                    property_event(policy.HELPER_TARGET, policy.HELPER_KIND, raw_reason=reason),
                    {"event": "contract_skipped", "cell": policy.SCRIPT_LABEL,
                     "reason": "helper_not_proved"},
                ])
                self.assertFalse(record["helper"]["natively_proved"])
                self.assertEqual(record["helper"]["verdict"], "pending")
                self.assertFalse(record["contract_queried"])
                self.assertEqual(record["integrity_errors"], [])
                accepted = record_for([
                    property_event(policy.HELPER_TARGET, policy.HELPER_KIND, raw_reason=reason),
                    {"event": "helper_gate", "cell": policy.SCRIPT_LABEL, "accepted": "1",
                     "reason": reason},
                ])
                self.assertIn(f"Native helper gate accepted the reason {reason!r}",
                              accepted["integrity_errors"])
                self.assertFalse(accepted["usable_for_correlation"])
        # Control: the accepted reasons still prove the helper.
        for reason in policy.ACCEPTED_REASONS:
            with self.subTest(reason=reason):
                record = record_for([
                    property_event(policy.HELPER_TARGET, policy.HELPER_KIND, raw_reason=reason),
                    {"event": "helper_gate", "cell": policy.SCRIPT_LABEL, "accepted": "1",
                     "reason": reason},
                ])
                self.assertTrue(record["helper"]["natively_proved"])
                self.assertEqual(record["integrity_errors"], [])

    def test_inconsistent_gate_and_query_combinations_are_flagged(self):
        unproved_but_queried = record_for([
            property_event(policy.HELPER_TARGET, policy.HELPER_KIND, status="undetermined",
                           validity_status="unknown", raw_reason="time_limit"),
            property_event(policy.CONTRACT_TARGET, policy.CONTRACT_KIND),
        ])
        self.assertIn("Contract was queried without an independently proved helper",
                      unproved_but_queried["integrity_errors"])

        proved_but_skipped = record_for([
            property_event(policy.HELPER_TARGET, policy.HELPER_KIND),
            {"event": "contract_skipped", "cell": policy.CELLS[0].name, "reason": "x"},
        ])
        self.assertIn("Helper was proved yet the contract query was skipped",
                      proved_but_skipped["integrity_errors"])

        disagreeing_gate = record_for([
            property_event(policy.HELPER_TARGET, policy.HELPER_KIND, status="undetermined",
                           validity_status="unknown", raw_reason="time_limit"),
            {"event": "helper_gate", "cell": policy.CELLS[0].name, "accepted": "1",
             "reason": "proven"},
        ])
        self.assertIn("Native helper gate disagrees with the recorded evidence",
                      disagreeing_gate["integrity_errors"])


class PinVerificationTests(unittest.TestCase):
    """The proof inputs live under artifacts, so they are rechecked around each run."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.output = self.root / "evidence"
        self.output.mkdir()
        self.source = self.output / "shared_input.sv"
        self.source.write_text("module provider_pair; endmodule\n")
        self.loader = self.output / "fixture.tcl"
        self.loader.write_text("proc contract_setup {top} {}\n")
        pins = patch.multiple(
            policy,
            SOURCE_PIN=hashlib.sha256(self.source.read_bytes()).hexdigest(),
            LOADER_PIN=hashlib.sha256(self.loader.read_bytes()).hexdigest(),
        )
        pins.start()
        self.addCleanup(pins.stop)
        self.script = self.output / "cell-01.tcl"
        self.script.write_bytes(policy.render_script(policy.CELLS[0], self.output)[0])
        self.baseline = policy.active_files(self.output, self.script)

    def test_unchanged_active_files_verify_clean_and_cover_the_siblings(self):
        for phase in ("before", "after"):
            check = policy.verify_active_files(self.baseline, self.output, self.script, phase)
            self.assertEqual(check["mismatches"], [])
            self.assertEqual(check["phase"], phase)
        # The runner fingerprint misses these siblings, so they must be covered here.
        self.assertIn(str(self.source), self.baseline)
        self.assertIn(str(self.loader), self.baseline)
        self.assertIn(str(self.script), self.baseline)
        self.assertTrue(any(name.endswith("support/civ.tcl") for name in self.baseline))
        self.assertTrue(any(name.endswith("civ/runner.py") for name in self.baseline))

    def test_changed_input_or_script_is_detected_and_refuses_the_result(self):
        for name, path, text in (
            ("rtl", self.source, "module provider_pair; // edited\nendmodule\n"),
            ("loader", self.loader, "proc contract_setup {top} { # edited\n}\n"),
            ("script", self.script, "puts edited\n"),
        ):
            with self.subTest(changed=name):
                original = path.read_bytes()
                path.write_text(text)
                self.addCleanup(path.write_bytes, original)
                after = policy.verify_active_files(self.baseline, self.output, self.script, "after")
                self.assertTrue(after["mismatches"])
                self.assertTrue(any(entry["path"] == str(path) for entry in after["mismatches"]))
                record = record_for(
                    [property_event(policy.HELPER_TARGET, policy.HELPER_KIND),
                     property_event(policy.CONTRACT_TARGET, policy.CONTRACT_KIND)],
                    pins_after=after,
                )
                self.assertIn("Pinned proof inputs or script changed after the run",
                              record["integrity_errors"])
                self.assertFalse(record["pins_intact"])
                self.assertFalse(record["usable_for_correlation"])
                # A result on changed inputs is not accepted as a proof.
                self.assertFalse(record["helper"]["natively_proved"])
                self.assertEqual(record["contract"]["verdict"], "pending")
                path.write_bytes(original)

    def test_a_mismatch_before_the_run_prevents_the_launch(self):
        scripts = {
            cell.name: {"path": self.script, "sha256": "0" * 64, "pins": self.baseline}
            for cell in policy.CELLS
        }
        inputs = {"copies": {"shared_input.sv": policy.SOURCE_PIN}}
        self.source.write_text("module provider_pair; // changed before the run\nendmodule\n")
        with patch.object(policy.runner, "run", side_effect=AssertionError("must not launch")):
            records = policy.run_cells(self.output, scripts, inputs, str(self.root), 1)
        self.assertEqual(len(records), len(policy.CELLS))
        for record in records:
            with self.subTest(cell=record["cell"]):
                self.assertEqual(record["runner"]["outcome"], "not_launched")
                self.assertIn("Pinned proof inputs or script changed before the run",
                              record["integrity_errors"])
                self.assertFalse(record["usable_for_correlation"])
                self.assertEqual(record["helper"]["verdict"], "pending")
        summary = policy.summarize(
            {"artifact_dir": str(self.output), "claims": "c", "pair_manifest": {}, "inputs": {}},
            records,
        )
        self.assertFalse(summary["diagnostic_completed"])
        self.assertFalse(any(row["pins_intact"] for row in summary["correlation"]))

    def test_unverified_pins_are_recorded_as_an_integrity_error(self):
        result = runner_result([property_event(policy.HELPER_TARGET, policy.HELPER_KIND)])
        record = policy.cell_record(
            policy.CELLS[0], self.script, "0" * 64, result, policy.SOURCE_PIN,
        )
        self.assertIn("Pinned proof inputs were not verified around the run",
                      record["integrity_errors"])
        self.assertFalse(record["helper"]["natively_proved"])


class PreparationTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.fixture = self.root / "fixture"
        self.fixture.mkdir()
        self.source = self.fixture / policy.SOURCE_NAME
        self.source.write_text("module provider_pair; endmodule\n")
        self.loader = self.fixture / "fixture.tcl"
        self.loader.write_text("proc contract_setup {top} {}\n")
        pins = patch.multiple(
            policy,
            SOURCE_PIN=hashlib.sha256(self.source.read_bytes()).hexdigest(),
            LOADER_PIN=hashlib.sha256(self.loader.read_bytes()).hexdigest(),
        )
        pins.start()
        self.addCleanup(pins.stop)

    def test_pinned_inputs_copy_reviewed_bytes_and_record_the_selection_policy(self):
        output = self.root / "out"
        output.mkdir()
        inputs = policy.pinned_inputs(self.fixture, output)
        self.assertEqual(inputs["copies"]["shared_input.sv"], policy.SOURCE_PIN)
        self.assertEqual(inputs["copies"]["fixture.tcl"], policy.LOADER_PIN)
        self.assertEqual((output / "shared_input.sv").read_bytes(), self.source.read_bytes())
        self.assertIn("LOADER_PIN", inputs["loader"]["selection_policy"])
        self.assertEqual(inputs["template"], policy.TEMPLATE)

    def test_changed_source_or_loader_refuses_preparation(self):
        output = self.root / "changed"
        output.mkdir()
        self.source.write_text("module provider_pair; // edited\nendmodule\n")
        with self.assertRaisesRegex(ValueError, "Gray source differs"):
            policy.pinned_inputs(self.fixture, output)
        # Accept the edited source by its own digest, then break only the loader.
        with patch.object(policy, "SOURCE_PIN",
                          hashlib.sha256(self.source.read_bytes()).hexdigest()):
            self.loader.write_text("proc contract_setup {top} { # edited\n}\n")
            with self.assertRaisesRegex(ValueError, "No fixture loader matches"):
                policy.pinned_inputs(self.fixture, output)

    def test_dry_run_prepares_scripts_and_manifest_without_launching_jasper(self):
        workspace = self.root / "workspace"
        workspace.mkdir()
        with patch.object(policy.runner, "run", side_effect=AssertionError("must not launch")):
            self.assertEqual(policy.main([
                "--fixture", str(self.fixture), "--workspace-root", str(workspace), "--dry-run",
            ]), 0)
        roots = list((workspace / "artifacts" / "gray-proof-policy").iterdir())
        self.assertEqual(len(roots), 1)
        output = roots[0]
        self.assertEqual(len(sorted(output.glob("cell-*.tcl"))), 4)
        manifest = json.loads((output / "manifest.json").read_bytes())
        pair = manifest["pair_manifest"]
        self.assertEqual(pair["varied_groups"], ["prefer_shortest", "dump_trace"])
        self.assertEqual(pair["fixed"]["helper_flags"], ["-time_limit", policy.PROVE_LIMIT])
        self.assertEqual(pair["fixed"]["engine_jobs"], 1)
        self.assertEqual(set(pair["cells"]), {cell.name for cell in policy.CELLS})
        self.assertEqual(pair["cells"][pair["baseline_cell"]]["difference_from_baseline"], [])
        for cell in policy.CELLS:
            entry = pair["cells"][cell.name]
            with self.subTest(cell=cell.name):
                self.assertEqual(len(entry["difference_from_baseline"]),
                                 0 if cell.name == pair["baseline_cell"] else 1)
                self.assertEqual(len({value["script_sha256"] for value in pair["cells"].values()}), 4)
        self.assertFalse((output / "results.json").exists())
        self.assertIn("No causal claim", manifest["claims"])
