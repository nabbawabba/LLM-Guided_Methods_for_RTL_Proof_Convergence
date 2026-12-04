"""Exercise the shared Gray loader against a stubbed Jasper command surface.

The stub answers only the commands `examples/shared_gray/native.tcl` issues and
proves nothing about Jasper semantics. Each case runs the real loader as an
actual Tcl script, so an uncaught guard error terminates the run and keeps its
diagnostic; feeding the same text on stdin would let Tcl report the error and
continue with a zero exit status.
"""

import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from civ import shared_gray_cut as gray
from civ import shared_gray_m1_flow as m1
from examples.shared_gray import run_cut


ROOT = Path(__file__).resolve().parent.parent
CIV = ROOT / "support" / "civ.tcl"
NATIVE = ROOT / "examples" / "shared_gray" / "native.tcl"
TARGET = gray.HOST_ORIGINAL_TARGET
CONTRACT = gray.contract_target(gray.stage_candidate("gray_relation"))
COVER = gray.replay_target((
    gray.VectorSample(1, 0, 1, 0, gray.GRAY_FAILURE, 0, 0),
    gray.VectorSample(0, 0, 0, 1, 1, 1, 1),
))
PROCS = r"""
proc set_proofgrid_max_jobs {n} {}
proc set_proofgrid_max_local_jobs {n} {}
proc set_engine_mode {args} {}
proc set_proven_directive {args} {}
proc analyze {args} {lappend ::analyzed [lindex $args end]}
proc elaborate {args} {set ::elaborated $args}
proc reset {args} {
    if {$args ne {-expression rst}} {error "STUB_HARNESS_ERROR unexpected reset: $args"}
}
proc clock {args} {
    if {[lindex $args 0] ne "-list"} {return}
    if {[lsearch -exact $args -task] >= 0} {
        if {$::cut} {return $::task_clock_after} else {return $::task_clock}
    }
    if {$::cut} {return $::clocks_after} else {return $::clocks}
}
proc get_clock_info {args} {return $::fastest}
proc get_property_list {args} {
    set type [lindex [lindex $args 1] 1]
    switch -- $type {
        assert {return $::asserts}
        assume {return $::assumes}
        cover {return $::covers}
        default {error "STUB_HARNESS_ERROR unsupported property filter: $args"}
    }
}
proc assert {args} {
    set name [lindex $args 1]
    lappend ::asserts <embedded>::$name
    return $name
}
proc assume {args} {
    set name [lindex $args 1]
    lappend ::assumes <embedded>::$name
    return $name
}
proc cover {args} {
    set name [lindex $args 1]
    lappend ::covers <embedded>::$name
    return $name
}
proc stopat {args} {
    switch -- [lindex $args 0] {
        -list {if {$::cut} {return $::applied_stopats} else {return $::initial_stopats}}
        -list_user {
            if {$::cut} {return $::applied_user_stopats}
            return $::initial_user_stopats
        }
        -env {if {$::cut} {return $::applied_env_stopats} else {return $::initial_env_stopats}}
        -list_all {if {$::cut} {return $::all_stopats_after} else {return $::all_stopats}}
        default {
            if {$args ni {{dut.b} {dut.c}}} {
                error "STUB_HARNESS_ERROR unexpected cut request: $args"
            }
            lappend ::requested $args
            if {[llength $::requested] >= 2} {set ::cut 1}
            civ::emit [dict create event stub_cut applied $args]
        }
    }
}
proc get_design_info {args} {
    set instance [lindex $args 1]
    if {![info exists ::modules($instance)]} {
        error "STUB_HARNESS_ERROR unknown instance: $instance"
    }
    if {[lsearch -exact $args module_name] >= 0} {return $::modules($instance)}
    return [list input $::inputs($instance) output $::outputs($instance) \
        parameter $::parameters($instance)]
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
proc get_property_info {args} {
    if {[lindex $args 0] eq "-list"} {
        switch -- [lindex $args 1] {
            status {return $::property_status}
            trace_id {return $::property_traces}
            default {error "STUB_HARNESS_ERROR unsupported property field: $args"}
        }
    }
    return [dict create status $::property_status validity_status $::property_validity \
        trace_id $::property_traces trace_length $::property_length \
        sst $::property_sst helper $::property_helper target_bound $::property_bound]
}
proc prove {args} {return $::prove_reason}
proc get_trace_info {id} {
    if {![info exists ::traces($id)]} {
        error "STUB_HARNESS_ERROR unknown trace: $id"
    }
    return $::traces($id)
}
proc visualize {args} {
    switch -- [lindex $args 0] {
        -add_sig {lappend ::added [lindex $args 1]}
        -save {
            set out [open [lindex $args 2] w]
            puts $out "stub-vcd"
            close $out
            civ::emit [dict create event stub_added signals $::added]
        }
    }
}
"""
PHASES = {
    "cut": [
        "gray_setup m2_cut_host",
        "gray_require_original_roster {%(target)s}",
        "gray_require_tails assume {}",
        "gray_require_tails cover {}",
        "gray_cut m2_cut_host {%(target)s}",
    ],
    "uncut": [
        "gray_setup m2_cut_host",
        "gray_require_original_roster {%(target)s}",
        "gray_require_uncut",
        "cover -name {%(cover)s} {(!rst && first_sample)}",
        "gray_require_tails cover {%(cover)s}",
        "gray_require_tails assume {}",
        "gray_uncut m2_cut_host {%(cover)s}",
    ],
    "group": [
        "gray_setup m2_provider_group",
        "gray_require_original_roster {}",
        "gray_require_tails assume {}",
        "gray_require_uncut",
        "set created [assert -name {%(contract)s} {gray_count == binary_count}]",
        "gray_require_tails assert {%(contract)s}",
        "gray_group m2_provider_group {%(contract)s}",
    ],
    "sst": [
        "gray_setup m2_provider_group",
        "gray_require_original_roster {}",
        "gray_require_tails assume {}",
        "gray_require_uncut",
        "set created [assert -name {%(contract)s} {gray_count == binary_count}]",
        "gray_require_tails assert {%(contract)s}",
        "gray_group m2_provider_group {%(contract)s}",
        "gray_group_sst {%(contract)s} {%(sst_kind)s} %(cti_stem)s 15",
    ],
    "export": [
        "gray_setup m2_cut_host",
        "gray_cut m2_cut_host {%(target)s}",
        "gray_export_witness {%(target)s} gray-cut",
    ],
    "diagnostic": [
        "gray_setup m2_cut_host",
        "gray_diagnostic m2_cut_host {dut.c.bit_index}",
    ],
}


GROUP_PHASES = ("group", "sst")


def tables():
    modules = {
        "dut": "m2_connected", "anchor": gray.OBSERVER_MODULE,
        "dut.b": "m2_binary_provider", "dut.c": "m2_gray_provider",
        "b": "m2_binary_provider", "c": "m2_gray_provider",
    }
    inputs = {
        "dut": "clk rst step", "anchor": "clk rst", "dut.b": "clk rst step",
        "dut.c": "clk rst step", "b": "clk rst step", "c": "clk rst step",
    }
    outputs = {
        "dut": "", "anchor": "first_sample", "dut.b": "count", "dut.c": "count",
        "b": "count", "c": "count",
    }
    parameters = dict.fromkeys(modules, "")
    widths = {"first_sample": "1"}
    directions = {}
    equiv = {
        "first_sample": "first_sample anchor.first_sample",
        "dut.clk": "clk dut.clk", "dut.rst": "rst dut.rst", "dut.step": "step dut.step",
    }
    for instance, _, net in gray.CUT_PORTS + gray.GROUP_PORTS:
        widths[f"{instance}.count"] = "24"
        widths[net] = "24"
        directions[f"{instance}.count"] = "output"
        equiv[net] = f"{net} {instance}.count"
        for port in gray.FREE_INPUTS:
            equiv[f"{instance}.{port}"] = f"{port} {instance}.{port}"
    # The installed trace metadata this lane reads: the step query keeps only an
    # SST-tagged trace, and an untagged trace is the initialized counterexample.
    traces = {"11": "tag SST length 2", "12": "tag {} length 3"}
    return {
        "modules": modules, "inputs": inputs, "outputs": outputs, "parameters": parameters,
        "widths": widths, "directions": directions, "equiv": equiv, "traces": traces,
    }


def stub_script(phase, **overrides):
    clocks = gray.CLOCK_CONFIG_PREFIX + "{{clk clk 1 1}} none false clock_declared true"
    top = gray.GROUP_TOP if phase in GROUP_PHASES else gray.CUT_HOST
    # The inventories the installed tool reported: stopat -list_all also lists
    # the undriven for-loop variable of the unchanged gray provider, and the
    # post-cut list adds the two applied cuts by instance name.
    precut_all = " ".join(sorted(gray.FREE_INPUTS + gray.UNDRIVEN_SIGNALS[top]))
    postcut_all = " ".join(
        sorted(gray.FREE_INPUTS + gray.UNDRIVEN_SIGNALS[top] + gray.CUT_INSTANCES)
    )
    cuts = " ".join(gray.CUT_INSTANCES)
    scalars = {
        "cut": "0", "initial_stopats": "", "initial_user_stopats": "", "initial_env_stopats": "",
        "applied_stopats": cuts, "applied_user_stopats": cuts, "applied_env_stopats": "",
        "all_stopats": precut_all, "all_stopats_after": postcut_all,
        "clocks": clocks, "clocks_after": clocks, "task_clock": "", "task_clock_after": "",
        "fastest": "clk", "requested": "", "added": "",
        "asserts": "" if phase in GROUP_PHASES else TARGET,
        "assumes": "", "covers": "",
        "property_status": "cex", "property_traces": "4", "property_length": "2",
        "property_validity": "cex", "property_sst": "0", "property_helper": "0",
        "property_bound": "0", "prove_reason": "sst_cex",
    }
    data = tables()
    for key, value in overrides.items():
        if key in data:
            data[key].update(value)
        else:
            scalars[key] = value
    lines = [f"source {{{CIV}}}"]
    lines += [f"set ::{key} {{{value}}}" for key, value in scalars.items()]
    for name, table in data.items():
        lines += [f"set ::{name}({key}) {{{value}}}" for key, value in table.items()]
    lines.append(PROCS)
    lines.append(f"source {{{NATIVE}}}")
    substitutions = {
        "target": TARGET, "cover": COVER, "contract": CONTRACT,
        "sst_kind": gray.SST_KIND, "cti_stem": run_cut.GROUP_CTI_STEM,
    }
    lines += [command % substitutions for command in PHASES[phase]]
    lines.append('puts "stub-complete"')
    return "\n".join(lines) + "\n"


@unittest.skipUnless(shutil.which("tclsh"), "requires Tcl to exercise the generated commands")
class SharedGrayLoaderTests(unittest.TestCase):
    RECORDS = ("gray_boundary", "gray_group", "gray_uncut")

    def run_stub(self, phase, **overrides):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        script = root / "stub.tcl"
        script.write_text(stub_script(phase, **overrides), encoding="utf-8")
        result = subprocess.run(
            ["tclsh", str(script)], cwd=root, text=True, capture_output=True,
        )
        log = root / "events.jsonl"
        events = ([json.loads(line) for line in log.read_text().splitlines()]
                  if log.exists() else [])
        return result, events, root

    def refuses(self, phase, message, cut_applied=False, forbid=RECORDS, **overrides):
        """Require the intended production guard, not a harness error, to stop the run."""
        with self.subTest(phase=phase, guard=message, **overrides):
            result, events, _ = self.run_stub(phase, **overrides)
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(message, result.stderr)
            self.assertNotIn("STUB_HARNESS_ERROR", result.stderr)
            self.assertNotIn("no such element", result.stderr)
            self.assertNotIn("stub-complete", result.stdout)
            kinds = [event["event"] for event in events]
            for name in forbid:
                self.assertNotIn(name, kinds)
            self.assertEqual("stub_cut" in kinds, cut_applied)

    def test_metadata_is_captured_before_the_two_instance_cuts(self):
        result, events, _ = self.run_stub("cut")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("stub-complete", result.stdout)
        kinds = [event["event"] for event in events]
        self.assertEqual(kinds, ["gray_host", "gray_port", "gray_port", "gray_precut",
                                 "stub_cut", "stub_cut", "gray_boundary"])
        boundary = gray.parse_cut_boundary(events)
        self.assertEqual(boundary.target, TARGET)
        self.assertEqual(boundary.before.stopats, ())
        self.assertEqual(boundary.after.stopats, gray.CUT_INSTANCES)
        self.assertEqual(boundary.after.stopats_user, gray.CUT_INSTANCES)
        self.assertEqual(
            boundary.before.all_stopats,
            tuple(sorted(gray.FREE_INPUTS + gray.UNDRIVEN_SIGNALS[gray.CUT_HOST])),
        )
        self.assertIn(
            ("dut.c.bit_index", "undriven_elaboration_signal"), boundary.before.classified,
        )
        self.assertEqual(boundary.observer.observer_module, gray.OBSERVER_MODULE)
        self.assertEqual([port.parent_net for port in boundary.ports],
                         [net for _, _, net in gray.CUT_PORTS])
        applied = [event["applied"] for event in events if event["event"] == "stub_cut"]
        self.assertEqual(applied, list(gray.CUT_INSTANCES))

    def test_clean_uncut_replay_context_is_recorded(self):
        result, events, _ = self.run_stub("uncut")
        self.assertEqual(result.returncode, 0, result.stderr)
        kinds = [event["event"] for event in events]
        self.assertEqual(kinds, ["gray_host", "gray_uncut"])
        boundary = gray.parse_uncut_boundary(events, COVER)
        self.assertEqual(boundary.cover_tails, (COVER,))
        self.assertEqual(boundary.inventory.stopats, ())
        self.assertEqual(boundary.inventory.stopats_user, ())
        self.assertEqual(boundary.undriven_signals, gray.UNDRIVEN_SIGNALS[gray.CUT_HOST])
        self.assertEqual(boundary.assume_tails, ())

    def test_provider_group_context_is_recorded_with_one_assert(self):
        result, events, _ = self.run_stub("group")
        self.assertEqual(result.returncode, 0, result.stderr)
        kinds = [event["event"] for event in events]
        self.assertEqual(kinds, ["gray_port", "gray_port", "gray_group"])
        group = gray.parse_group_boundary(events, CONTRACT)
        self.assertEqual(group.assert_tails, (CONTRACT,))
        self.assertEqual(group.assume_tails, ())
        self.assertEqual([port.instance for port in group.ports], list(gray.GROUP_INSTANCES))
        self.assertEqual(group.undriven_signals, gray.UNDRIVEN_SIGNALS[gray.GROUP_TOP])
        self.assertIn(("c.bit_index", "undriven_elaboration_signal"), group.inventory.classified)

    def test_the_step_query_exports_one_sst_tagged_trace_the_readers_accept(self):
        """The loader's own event shape must satisfy the Python step binding."""
        result, events, directory = self.run_stub(
            "sst", property_traces="11 12", property_sst="1", property_status="undetermined",
            property_validity="undetermined",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("stub-complete", result.stdout)
        # stub_added is harness bookkeeping from the stubbed visualize -save, so
        # the production records are compared without it and its content is
        # checked separately below.
        kinds = [event["event"] for event in events
                 if not event["event"].startswith("stub_")]
        self.assertEqual(kinds, ["gray_port", "gray_port", "gray_group", "property",
                                 "gray_group_sst_cti"])
        added = [event for event in events if event["event"] == "stub_added"]
        self.assertEqual(len(added), 1)
        # The step export adds no signal list: the host names do not exist here.
        self.assertEqual(added[0]["signals"], "")
        context = gray.group_context(gray.environment("5" * 64), CONTRACT)
        # The loader emits events; the runner supplies the result envelope, and
        # the step reader requires a clean one before reading any record.
        clean = {
            "outcome": "completed", "returncode": 0, "sources_changed": False,
            "retained_slot": None, "artifact_errors": (), "events": events,
        }
        step = m1.sst_record(clean, context)
        self.assertIsNotNone(step)
        self.assertIsNone(m1.sst_record(dict(clean, artifact_errors=("boom",)), context))
        self.assertEqual(step["query_kind"], gray.SST_KIND)
        self.assertEqual(step["raw_reason"], "sst_cex")
        # The step record is not an ordinary verdict record for this lane.
        self.assertIsNone(gray.ordinary_property(events, context, gray.SST_KIND))
        identity = m1.cti_identity(context, step)
        self.assertEqual(identity["query_trace_ids"], ["11", "12"])
        self.assertIsNone(identity["trace_id"])
        export = [event for event in events if event["event"] == "gray_group_sst_cti"][0]
        self.assertEqual(export["trace_id"], "11")
        self.assertEqual(export["tag"], "SST")
        self.assertEqual(export["length"], "2")
        self.assertEqual(export["reported_ids"], "11 12")
        self.assertIsNone(run_cut.GrayCutCase.cti_mismatch(
            export, identity, run_cut.GROUP_CTI_STEM,
        ))
        self.assertEqual(
            (directory / f"{run_cut.GROUP_CTI_STEM}.length").read_text().strip(), "2",
        )
        self.assertTrue((directory / f"{run_cut.GROUP_CTI_STEM}.vcd").exists())

    def test_the_step_query_refuses_a_trace_that_is_not_one_sst_trace(self):
        for name, overrides in {
            "untagged_only": {"property_traces": "12"},
            "two_sst_traces": {"property_traces": "11 11"},
            "no_integer_trace": {"property_traces": "latest"},
        }.items():
            with self.subTest(case=name):
                result, events, directory = self.run_stub("sst", property_sst="1", **overrides)
                self.assertEqual(result.returncode, 0, result.stderr)
                kinds = [event["event"] for event in events]
                self.assertIn("gray_group_sst_skipped", kinds)
                self.assertNotIn("gray_group_sst_cti", kinds)
                skipped = [event for event in events
                           if event["event"] == "gray_group_sst_skipped"][0]
                self.assertEqual(skipped["reason"], "no_single_sst_trace")
                self.assertFalse((directory / f"{run_cut.GROUP_CTI_STEM}.vcd").exists())

    def test_a_failing_trace_query_is_recorded_as_a_step_error(self):
        result, events, directory = self.run_stub(
            "sst", property_sst="1", property_traces="13",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        kinds = [event["event"] for event in events]
        self.assertIn("gray_group_sst_error", kinds)
        self.assertNotIn("gray_group_sst_cti", kinds)
        self.assertFalse((directory / f"{run_cut.GROUP_CTI_STEM}.vcd").exists())

    def test_the_step_query_keeps_the_provider_inventory_guards(self):
        self.refuses("sst", "Unexpected native assertion inventory", asserts=TARGET,
                     forbid=("gray_group", "gray_group_sst_cti"))
        self.refuses("sst", "Unexpected initial native stopat", initial_stopats="b",
                     forbid=("gray_group", "gray_group_sst_cti"))
        self.refuses("sst", "Unexpected native clock configuration", fastest="other_clk",
                     forbid=("gray_group", "gray_group_sst_cti"))

    def test_probe_diagnostic_records_inventories_even_when_a_query_fails(self):
        """A read-only probe record must survive an unsupported or absent query."""
        result, events, _ = self.run_stub("diagnostic")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("stub-complete", result.stdout)
        records = [event for event in events if event["event"] == "gray_diagnostic"]
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["top"], gray.CUT_HOST)
        self.assertEqual(
            record["stopat_all"],
            " ".join(sorted(gray.FREE_INPUTS + gray.UNDRIVEN_SIGNALS[gray.CUT_HOST])),
        )
        self.assertEqual(record["stopat_list"], "")
        self.assertEqual(record["stopat_user"], "")
        self.assertEqual(record["stopat_env"], "")
        self.assertIn("clk clk 1 1", record["clock_config"])
        self.assertEqual(record["fastest_clocks"], "clk")
        for query in ("-width", "-port_type", "-equiv"):
            self.assertIn(
                "QUERY_ERROR", record[f"signal {query} dut.c.bit_index"],
            )
        self.assertEqual(record["equiv dut.b.clk"], "clk dut.b.clk")
        # A diagnostic record is never mistaken for a reviewed boundary record.
        with self.assertRaises(ValueError) as caught:
            gray.parse_cut_boundary(events)
        self.assertIn("pre-cut", str(caught.exception))

    def test_witness_export_dumps_exactly_the_sampled_roster(self):
        result, events, directory = self.run_stub("export")
        self.assertEqual(result.returncode, 0, result.stderr)
        added = [event for event in events if event["event"] == "stub_added"]
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["signals"], " ".join(gray.EXPORT_SIGNALS))
        self.assertEqual((directory / "gray-cut.length").read_text().strip(), "2")
        self.assertTrue((directory / "gray-cut.vcd").exists())

    def test_witness_export_requires_one_counterexample_trace(self):
        self.refuses("export", "Expected an initialized counterexample", cut_applied=True,
                     forbid=("gray_group", "gray_uncut", "stub_added"),
                     property_status="proven")
        self.refuses("export", "Expected one trace", cut_applied=True,
                     forbid=("gray_group", "gray_uncut", "stub_added"),
                     property_traces="4 5")

    def test_a_pre_existing_task_or_environment_cut_blocks_the_boundary(self):
        for phase in ("cut", "uncut", "group"):
            self.refuses(phase, "Unexpected initial native stopat", initial_stopats="dut.b")
            self.refuses(phase, "Unexpected initial native stopat", initial_env_stopats="step")

    def test_unexpected_host_or_monitor_instantiation_is_refused(self):
        message = "Unexpected native host or monitor instantiation"
        self.refuses("cut", message, modules={"dut": "m2_provider_group"})
        self.refuses("cut", message, modules={"anchor": "m2_shadow"})
        self.refuses("cut", message, outputs={"dut": "first_sample"})
        self.refuses("cut", message, inputs={"dut": "clk rst"})
        self.refuses("cut", message, inputs={"anchor": "clk rst step"})
        self.refuses("cut", message, outputs={"anchor": "first_sample spare"})

    def test_monitor_width_alias_and_fanout_guards_are_refused(self):
        self.refuses("cut", "Unexpected native monitor output width or alias",
                     widths={"first_sample": "24"})
        self.refuses("cut", "Unexpected native monitor output width or alias",
                     equiv={"first_sample": "first_sample"})
        self.refuses("cut", "Unexpected native monitor output width or alias",
                     equiv={"first_sample": "first_sample anchor.first_sample clk"})
        self.refuses("cut", "Connected input step is not the original free parent net",
                     equiv={"dut.step": "step dut.step first_sample"})
        self.refuses("cut", "Connected input clk is not the original free parent net",
                     equiv={"dut.clk": "dut.clk"})

    def test_provider_instance_and_port_guards_are_refused(self):
        for phase, instance, net in (("cut", "dut.b", "dut.binary_count"), ("group", "c", "gray_count")):
            self.refuses(phase, "Unexpected provider instance metadata",
                         modules={instance: "m2_shadow"})
            self.refuses(phase, "Unexpected provider instance metadata",
                         outputs={instance: "count spare"})
            self.refuses(phase, "Unexpected provider instance metadata",
                         inputs={instance: "clk rst"})
            self.refuses(phase, "Unexpected provider output width or alias",
                         widths={f"{instance}.count": "23"})
            self.refuses(phase, "Unexpected provider output width or alias",
                         widths={net: "1"})
            self.refuses(phase, "Unexpected provider output width or alias",
                         equiv={net: net})
            self.refuses(phase, "Unexpected provider output width or alias",
                         equiv={net: f"{net} {instance}.count step"})
            self.refuses(phase, "Unexpected provider output width or alias",
                         equiv={net: f"{net} {instance}.count first_sample"})
            self.refuses(phase, "Unexpected provider output width or alias",
                         directions={f"{instance}.count": "input"})

    def test_roster_and_assumption_inventories_are_validated(self):
        self.refuses("cut", "Unexpected native assertion inventory", asserts="")
        self.refuses("cut", "Unexpected native assertion inventory",
                     asserts=f"{TARGET} <embedded>::m2_cut_host.OTHER")
        self.refuses("cut", "Unexpected native assertion inventory",
                     asserts="<embedded>::m2_cut_host.dut.Q")
        self.refuses("cut", "Unexpected native assume inventory", assumes="<embedded>::DEPENDENCY_0")
        self.refuses("cut", "Unexpected native cover inventory", covers="<embedded>::GRAY_ANCHOR_x")
        self.refuses("group", "Unexpected native assertion inventory", asserts=TARGET)

    def test_clock_configuration_guards_are_refused(self):
        for phase in ("cut", "uncut", "group"):
            self.refuses(phase, "Unexpected native clock configuration", fastest="other_clk")
            self.refuses(phase, "Unexpected native clock configuration", task_clock="clk clk 1 1")

    def test_a_pre_existing_user_stopat_blocks_every_context(self):
        for phase in ("cut", "uncut", "group"):
            self.refuses(phase, "Unexpected initial native stopat", initial_user_stopats="dut.b")

    def test_an_unreviewed_all_stopat_entry_is_recorded_then_refused_in_python(self):
        """The loader records the raw inventory; the reviewed classification refuses it."""
        result, events, _ = self.run_stub("cut", all_stopats="clk dut.c.bit_index rst step tag")
        self.assertEqual(result.returncode, 0, result.stderr)
        precut = [event for event in events if event["event"] == "gray_precut"]
        self.assertEqual(len(precut), 1)
        self.assertEqual(precut[0]["all_stopats"], "clk dut.c.bit_index rst step tag")
        with self.assertRaises(ValueError) as caught:
            gray.parse_cut_boundary(events)
        self.assertIn("Unrecognized native stopat inventory entry: tag", str(caught.exception))

    def test_post_cut_inventory_and_clock_drift_are_refused(self):
        self.refuses("cut", "Unexpected effective task or environment cut", cut_applied=True,
                     applied_stopats="dut.b")
        self.refuses("cut", "Unexpected effective task or environment cut", cut_applied=True,
                     applied_stopats="dut.b dut.c dut.s")
        self.refuses("cut", "Unexpected effective task or environment cut", cut_applied=True,
                     applied_env_stopats="step")
        self.refuses("cut", "Native cut changed the clocking or the original assertion roster",
                     cut_applied=True,
                     clocks_after=gray.CLOCK_CONFIG_PREFIX + "{{clk clk 2 1}} none false")
        # A post-cut task clock rate is refused by the clock guard before the
        # pre/post comparison, so the recorded diagnostic is the clock one.
        self.refuses("cut", "Unexpected native clock configuration",
                     cut_applied=True, task_clock_after="clk clk 1 1")


if __name__ == "__main__":
    unittest.main()
