"""Exercise the generated native cut commands with a stubbed Jasper surface.

The stub answers only the hierarchy/clock/stopat queries `native.tcl` issues.
It proves nothing about Jasper semantics: it checks that the reviewed guards
reject unexpected metadata and that the cut is applied after capture.
"""

import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from civ.native_cut import CLOCK_CONFIG, INSTANCE, parse_boundary


ROOT = Path(__file__).resolve().parent.parent
CIV = ROOT / "support" / "civ.tcl"
NATIVE = ROOT / "examples" / "native_cut" / "native.tcl"
PORTS = ("clk", "rst", "shared", "left", "right")
PROCS = """
proc stopat {args} {
    switch -- [lindex $args 0] {
        -list {if {$::cut} {return $::applied_stopats} else {return $::initial_stopats}}
        -env {if {$::cut} {return $::applied_env_stopats} else {return $::initial_env_stopats}}
        -list_all {
            if {$::cut} {return [concat $::free_inputs $::applied_stopats]}
            return $::free_inputs
        }
        default {
            if {$args ne [list original_providers]} {
                error "STUB_HARNESS_ERROR unexpected cut request: $args"
            }
            set ::cut 1
            civ::emit [dict create event stub_cut applied $args]
            return
        }
    }
}
proc clock {args} {
    if {[lsearch -exact $args -task] >= 0} {
        if {$::cut} {return $::task_clock_after} else {return $::task_clock}
    }
    return $::clocks
}
proc get_clock_info {args} {return $::fastest}
proc get_design_info {args} {
    if {[lsearch -exact $args module_name] >= 0} {return $::module}
    return [list input $::inputs output $::outputs parameter $::parameters]
}
proc get_signal_info {args} {
    set key [lindex $args 1]
    switch -- [lindex $args 0] {
        -port_type {return $::directions($key)}
        -width {return $::widths($key)}
        -equiv {return $::equiv($key)}
        default {error "STUB_HARNESS_ERROR unsupported get_signal_info: $args"}
    }
}
"""


def stub_script(**overrides):
    tables = {"directions": {}, "widths": {}, "equiv": {}}
    for name in PORTS:
        direction = "output" if name in ("left", "right") else "input"
        for key in (name, f"{INSTANCE}.{name}"):
            tables["directions"][key] = direction
            tables["widths"][key] = "1"
            tables["equiv"][key] = f"{name} {INSTANCE}.{name}"
    scalars = {
        "initial_stopats": "", "initial_env_stopats": "", "applied_stopats": INSTANCE,
        "applied_env_stopats": "", "free_inputs": "clk rst shared tag",
        "inputs": "clk rst shared", "outputs": "left right", "parameters": "",
        "module": "provider_pair", "clocks": CLOCK_CONFIG, "task_clock": "",
        "task_clock_after": "", "fastest": "clk",
    }
    for key, value in overrides.items():
        if key in tables:
            tables[key].update(value)
        else:
            scalars[key] = value
    lines = [f"source {{{CIV}}}", "set ::cut 0"]
    lines += [f"set ::{key} {{{value}}}" for key, value in scalars.items()]
    for name, table in tables.items():
        lines += [f"set ::{name}({key}) {{{value}}}" for key, value in table.items()]
    lines += [PROCS, f"source {{{NATIVE}}}", "native_cut_boundary", 'puts "stub-complete"']
    return "\n".join(lines) + "\n"


@unittest.skipUnless(shutil.which("tclsh"), "requires Tcl to exercise the generated cut commands")
class NativeCutCommandTests(unittest.TestCase):
    def run_stub(self, **overrides):
        """Run the stub as a real script so an uncaught guard error terminates it.

        Feeding the same text on stdin would let Tcl report the error and keep
        evaluating the remaining commands, which hides every refusal behind a
        zero exit status.
        """
        with TemporaryDirectory() as temporary:
            script = Path(temporary) / "stub.tcl"
            script.write_text(stub_script(**overrides), encoding="utf-8")
            result = subprocess.run(
                ["tclsh", str(script)], cwd=temporary, text=True, capture_output=True,
            )
            log = Path(temporary) / "events.jsonl"
            events = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
            return result, events

    def test_reviewed_metadata_is_captured_before_the_single_instance_cut(self):
        result, events = self.run_stub()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("stub-complete", result.stdout)
        kinds = [event["event"] for event in events]
        self.assertEqual(kinds.count("native_port"), len(PORTS))
        self.assertEqual(kinds.count("native_boundary"), 1)
        self.assertEqual(kinds.count("stub_cut"), 1)
        self.assertEqual(kinds.index("stub_cut"), len(PORTS))
        self.assertEqual(kinds[-1], "native_boundary")
        boundary = parse_boundary(events)
        self.assertEqual(boundary.instance, INSTANCE)
        self.assertEqual(boundary.cut_stopats, (INSTANCE,))

    def refuses(self, message, cut_applied=False, **overrides):
        """Require the intended production guard, not a harness error, to stop the run."""
        with self.subTest(guard=message, **overrides):
            result, events = self.run_stub(**overrides)
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(message, result.stderr)
            self.assertNotIn("STUB_HARNESS_ERROR", result.stderr)
            self.assertNotIn("no such element", result.stderr)
            self.assertNotIn("stub-complete", result.stdout)
            kinds = [event["event"] for event in events]
            self.assertNotIn("native_boundary", kinds)
            self.assertEqual("stub_cut" in kinds, cut_applied)

    def test_a_pre_existing_task_or_environment_cut_blocks_the_boundary(self):
        self.refuses("Unexpected initial native stopat", initial_stopats=INSTANCE)
        self.refuses("Unexpected initial native stopat", initial_env_stopats="shared")

    def test_unexpected_module_parameter_port_or_clock_metadata_is_refused(self):
        message = "Unexpected native provider or clock metadata"
        self.refuses(message, module="other_pair")
        self.refuses(message, parameters="W")
        self.refuses(message, inputs="clk rst shared extra")
        self.refuses(message, outputs="left right history")
        self.refuses(message, free_inputs="clk rst shared")
        self.refuses(message, fastest="other_clk")
        self.refuses(message, clocks=CLOCK_CONFIG.replace("clk clk 1 1", "clk clk 2 1"))
        self.refuses(message, task_clock="clk clk 1 1")

    def test_nonscalar_or_unmapped_boundary_ports_are_refused(self):
        message = "Unsupported provider port width or alias"
        self.refuses(message, widths={f"{INSTANCE}.left": "2"})
        self.refuses(message, widths={"left": "2"})
        self.refuses(message, widths={f"{INSTANCE}.shared": "24"})
        self.refuses(message, equiv={"left": "left"})
        self.refuses(message, equiv={"left": f"{INSTANCE}.left"})
        self.refuses(message, equiv={f"{INSTANCE}.shared": f"{INSTANCE}.shared"})

    def test_clock_reset_output_aliases_and_other_directions_are_refused(self):
        self.refuses("Unsafe native output alias", equiv={"left": f"left {INSTANCE}.left clk"})
        self.refuses("Unsafe native output alias", equiv={"right": f"right {INSTANCE}.right rst"})
        self.refuses("Unsupported provider port direction",
                     directions={f"{INSTANCE}.left": "inout"})
        self.refuses("Unsupported provider port direction",
                     directions={f"{INSTANCE}.shared": "supply0"})

    def test_an_extra_or_environment_cut_after_the_stopat_is_refused(self):
        message = "Unexpected effective task or environment cut"
        self.refuses(message, cut_applied=True, applied_stopats=f"{INSTANCE} retained")
        self.refuses(message, cut_applied=True, applied_stopats="")
        self.refuses(message, cut_applied=True, applied_env_stopats="shared")

    def test_a_changed_task_clock_rate_after_the_cut_is_refused(self):
        self.refuses("Native cut changed the task clock rate", cut_applied=True,
                     task_clock_after="clk clk 2 1")


if __name__ == "__main__":
    unittest.main()
