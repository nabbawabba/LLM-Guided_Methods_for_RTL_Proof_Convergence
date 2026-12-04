from pathlib import Path
import tempfile
import unittest

from civ.helper_feedback import (
    CONSOLE_SCAN_LIMIT, MESSAGE_LIMIT, TRACE_FILE, VCD_LIMIT,
    format_candidate_feedback, read_candidate_feedback,
)


HELPER = "h_q_zero"
WAVEFORM = b"$scope module top $end\n$enddefinitions $end\n#0\n"


def native(status="cex", **changes):
    return {
        "event": "property", "property": HELPER, "query_kind": "independent",
        "status": status, "validity_status": status, "raw_reason": status,
        "helper": "0", "sst": "0", "target_bound": "0", "trace_id": "1", "trace_length": "2",
        **changes,
    }


def export(**changes):
    return {
        "event": "helper_cex_trace", "property": HELPER, "query_kind": "independent",
        "trace_id": "1", "tag": "", "waveform": TRACE_FILE, **changes,
    }


def run(*events, **changes):
    return {"run_id": "native-run-id", "outcome": "completed", "returncode": 0, "events": list(events),
            **changes}


class HelperFeedbackTest(unittest.TestCase):
    def test_compiler_excerpts_are_filtered_and_bounded(self):
        result = run({"event": "tool_error", "message": "ERROR (ENL034): Failed to compile"},
                     outcome="tool_error", returncode=1)
        console = (
            b'puts stderr "CIV_SCRIPT_ERROR echoed Tcl"\n'
            b"[ERROR (VERI-1234)] design.sv(4): syntax error\n"
            + "[ERROR (VERI-9876)] ".encode() + ("超" * 1800).encode()
        )
        feedback = format_candidate_feedback(result, HELPER, console_chunks=[console])
        self.assertEqual(feedback["kind"], "compile_error")
        text = feedback["messages"]["text"]
        self.assertIn("VERI-1234", text)
        self.assertNotIn("echoed Tcl", text)
        self.assertLessEqual(len(text.encode()), MESSAGE_LIMIT)
        self.assertTrue(feedback["messages"]["truncated"])
        self.assertNotIn("trace", feedback)

    def test_distinguishes_timeout_bounded_and_unusable_evidence(self):
        for result, expected in (
            (run(native("undetermined", raw_reason="time_limit")), "proof_timeout"),
            (run(native("undetermined", raw_reason="per_property_time_limit")), "proof_timeout"),
            (run(native(), outcome="watchdog_timeout", artifact_errors=["partial"]), "watchdog_timeout"),
            (run(outcome="queue_timeout"), "queue_timeout"),
            (run(native("undetermined", validity_status="bounded_proven_auto")), "bounded"),
            (run(native(target_bound="8")), "bounded"),
            (run(native(), sources_changed=True), "unusable_run"),
            (run(native(), retained_slot="held"), "unusable_run"),
            (run(native("proven", raw_reason="overconstrained")), "overconstrained"),
            (run(native(), outcome="interrupted"), "tool_error"),
            (run(native("proven", raw_reason="cex")), "inconclusive"),
            (run(native(), native()), "missing_native_result"),
            (run(native(raw_reason=["cex"])), "inconclusive"),
        ):
            with self.subTest(expected=expected):
                feedback = format_candidate_feedback(result, HELPER)
                self.assertEqual(feedback["kind"], expected)
                self.assertNotIn("trace", feedback)

    def test_initial_cex_metadata_is_valid_without_waveform(self):
        feedback = format_candidate_feedback(run(native()), HELPER)
        self.assertEqual(feedback["kind"], "initialized_helper_cex")
        self.assertEqual(feedback["trace"], {
            "kind": "initialized_helper_cex", "trace_id": "1", "trace_length": "2",
            "waveform_state": "not_exported", "truncated": False,
        })

    def test_only_exact_typed_waveform_is_included(self):
        valid = format_candidate_feedback(run(native(), export()), HELPER, waveform=WAVEFORM)
        self.assertEqual(valid["trace"]["waveform_state"], "included")
        self.assertEqual(valid["trace"]["vcd"].encode(), WAVEFORM)
        for wrong_export in (
            export(tag="SST"),
            export(property="h_other"),
            export(trace_id="2"),
            export(query_kind="sst"),
            export(waveform="../cti.vcd"),
        ):
            with self.subTest(wrong_export=wrong_export):
                feedback = format_candidate_feedback(run(native(), wrong_export), HELPER, waveform=WAVEFORM)
                self.assertEqual(feedback["trace"]["waveform_state"], "not_exported")
                self.assertNotIn("vcd", feedback["trace"])
        with_artifact = run(native(sst="1"), export())
        self.assertNotIn("trace", format_candidate_feedback(with_artifact, HELPER, waveform=WAVEFORM))

    def test_large_and_invalid_vcd_omit_partial_trace_text(self):
        for data, state, truncated in (
            (b"x" * (VCD_LIMIT + 1), "too_large", True),
            (b"not a waveform", "invalid_vcd", False),
            (None, "missing", False),
        ):
            with self.subTest(state=state):
                feedback = format_candidate_feedback(run(native(), export()), HELPER, waveform=data)
                self.assertEqual(feedback["trace"]["waveform_state"], state)
                self.assertEqual(feedback["trace"]["truncated"], truncated)
                self.assertNotIn("vcd", feedback["trace"])

    def test_artifact_reader_scans_bounded_console_and_skips_symlinks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            console = (
                b"[ERROR (VERI-7001)] syntax error near start\n"
                + b"ordinary log\n" * (CONSOLE_SCAN_LIMIT // 8)
                + b"[ERROR (VERI-7002)] syntax error near end\n"
            )
            (root / "console.log").write_bytes(console)
            error = read_candidate_feedback(run(run_dir=directory, outcome="tool_error"), HELPER)
            self.assertEqual(error["kind"], "compile_error")
            self.assertTrue(error["messages"]["scan_truncated"])
            self.assertIn("VERI-7001", error["messages"]["text"])
            self.assertIn("VERI-7002", error["messages"]["text"])
            wave = root / TRACE_FILE
            other = root / "other.vcd"
            other.write_bytes(WAVEFORM)
            wave.symlink_to(other)
            result = run(native(), export(), run_dir=directory)
            self.assertEqual(read_candidate_feedback(result, HELPER)["trace"]["waveform_state"], "missing")
            wave.unlink()
            wave.write_bytes(WAVEFORM)
            self.assertEqual(read_candidate_feedback(result, HELPER)["trace"]["waveform_state"], "included")
            self.assertEqual((root / "console.log").read_bytes(), console)
