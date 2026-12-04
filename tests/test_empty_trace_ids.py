from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from civ.helper_flow import CANDIDATE_CEX, SST_QUERY


ROOT = Path(__file__).resolve().parents[1]
STUB = """
namespace eval civ {}
proc civ::record {args} {puts "recorded"}
proc civ::emit {event} {}
proc civ::limits {} {}
proc civ::prove {args} {puts "proved query called"; return "no_sst_trace"}
proc prove {args} {return "no_sst_trace"}
proc get_property_info {flag field target} {
    if {$field eq "status"} {return "cex"}
    return [list {}]
}
proc get_property_list {flag filter} {
    if {$filter eq {type assert}} {return {<embedded>::m2_connected.P}}
    return {}
}
proc get_trace_info {id} {error "unexpected native trace lookup"}
proc visualize {args} {error "unexpected waveform export"}
proc clear {args} {}
proc analyze {args} {}
proc elaborate {args} {}
proc reset {args} {}
proc clock {args} {}
proc set_engine_mode {args} {}
proc set_proven_directive {args} {}
proc report {args} {puts "reported"}
"""


@unittest.skipUnless(shutil.which("tclsh"), "requires Tcl for native-script regression")
class EmptyTraceIdTest(unittest.TestCase):
    def run_tcl(self, body):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "test.tcl"
            path.write_text(STUB + body)
            result = subprocess.run(["tclsh", str(path)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def test_global_helper_sst_and_candidate_snippets(self):
        stdout = self.run_tcl("set target P\nset sst_seconds 5\n" + SST_QUERY)
        self.assertEqual(stdout.strip(), "recorded")
        stdout = self.run_tcl("set candidate_name h\nset reason cex\n" + CANDIDATE_CEX)
        self.assertEqual(stdout, "")

    def test_valid_sst_id_still_exports_waveform(self):
        prefix = [
            "set target P",
            "set sst_seconds 5",
            "proc get_property_info {args} {return [list 1]}",
            "proc get_trace_info {id} {return [dict create tag SST length 2]}",
            "proc visualize {args} {puts {visualized}}",
            "proc civ::emit {event} {puts [dict get $event trace_id]}",
        ]
        stdout = self.run_tcl("\n".join(prefix) + "\n" + SST_QUERY)
        self.assertEqual(stdout.splitlines(), ["recorded", "visualized", "visualized", "1"])

    def test_cti_fixture_reports_missing_expected_trace_after_snapshot(self):
        path = ROOT / "examples/cti/fixture.tcl"
        stdout = self.run_tcl(f"""
if {{![catch {{source {{{path}}}}} failure]}} {{error "fixture expected a trace"}}
if {{$failure ne "Fixture did not produce an SST-tagged trace for requested length 2"}} {{
    error $failure
}}
puts "missing expected trace"
""")
        self.assertEqual(stdout.splitlines(), ["recorded", "reported", "missing expected trace"])

    def test_m2_counter_reports_no_sst_waveform_normally(self):
        path = ROOT / "examples/m2_counter/phase.tcl"
        stdout = self.run_tcl(f"""
set top m2_connected
set phase sst_p
set context_key toy
set assumptions {{}}
set assertion {{}}
set budget 5s
set target m2_connected.P
source {{{path}}}
""")
        self.assertEqual(stdout.splitlines(), ["proved query called", "reported"])

    def test_modular_helper_retains_cex_status_without_waveform_id(self):
        path = ROOT / "examples/modular_helpers/phase.tcl"
        stdout = self.run_tcl(f"""
set top connected
set phase direct
set context_key toy
set budget 5s
set target H
source {{{path}}}
""")
        self.assertEqual(stdout.splitlines(), ["proved query called", "reported"])
