"""Offline tests for the consumer's boundary-interface trace export (interface-export94).

No Jasper. `ExportBlockTcl` runs the rendered export block in Python's embedded Tcl interpreter
(tkinter) with stub `visualize`/`prove`/`civ::*` procs, so the ordering and the add_sig failure
path are exercised as Tcl, not as text; it says nothing about the installed tool, and is skipped,
with the reason printed, where tkinter is absent. Native behaviour needs a fresh native run.
"""

from pathlib import Path
import tempfile
import unittest

from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
import test_serv_hierarchy as sh

try:
    import tkinter
    TCL = tkinter.Tcl()
except Exception as exc:   # no Tk/Tcl in this Python
    TCL, TCL_MISSING = None, f"embedded Tcl unavailable: {exc}"
else:
    TCL_MISSING = ""

JOB = Path("/nonexistent/job")
GOAL = {"property": "civ_q_fixture", "expression": "1'b1"}             # mechanism fixture only
LOCAL = ({"assume": "civ_lh_fixture", "expression": "1'b1"},)          # mechanism fixture only


def export_block(script):
    """From the prove through the per-target export loop (the report line excluded)."""
    lines = script.decode().splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("set civ_reason [prove "))
    end = next(i for i, line in enumerate(lines) if line.startswith("report -json"))
    return lines[start:end]


class InterfacePaths(unittest.TestCase):
    def test_all_non_clock_ports_inputs_and_outputs(self):
        for boundary, inputs, outputs in ((h.ALU, 10, 2), (h.DECODE, 2, 44)):
            paths = native.interface_paths(boundary)
            names = [p.rsplit(".", 1)[1] for p in paths]
            self.assertEqual(names, [p.name for p in boundary.ports if p.name != boundary.clock])
            self.assertNotIn(boundary.clock, names)
            self.assertEqual(len(paths), inputs + outputs, boundary.key)
            self.assertTrue(all(p.startswith(boundary.instance + ".") for p in paths))
            for port in boundary.inputs + boundary.outputs:
                if port.name != boundary.clock:
                    self.assertIn(f"{boundary.instance}.{port.name}", paths)


class Rendering(unittest.TestCase):
    def variants(self, boundary):
        return {"plain": native.consumer_script(JOB, boundary, []),
                "goal": native.consumer_script(JOB, boundary, [], GOAL),
                "local": native.consumer_script(JOB, boundary, [], None, LOCAL)}

    def test_every_consumer_variant_adds_the_interface_before_its_only_save(self):
        for boundary in (h.ALU, h.DECODE):
            for name, script in self.variants(boundary).items():
                text = script.decode()
                block = "\n".join(export_block(script))
                self.assertIn("set civ_interface {" + " ".join(native.interface_paths(boundary)) + "}", block)
                self.assertEqual(text.count("visualize -save"), 1, name)
                self.assertEqual(text.count("visualize -add_sig"), 1, name)
                self.assertNotIn("set_trace_optimization", text)
                order = [block.index(s) for s in ("visualize -violation", "visualize -add_sig $civ_s",
                                                  "visualize -save", "event h_trace property")]
                self.assertEqual(order, sorted(order), (boundary.key, name))
                self.assertIn("interface $civ_interface]", block)

    def test_shared_contexts_and_proof_are_unchanged(self):
        # The gate runs in consumer_context; the prove and the cut precede any export line.
        for boundary in (h.ALU, h.DECODE):
            context = "\n".join(native.consumer_context(JOB, boundary, []))
            self.assertNotIn("add_sig", context)
            self.assertNotIn("civ_interface", context)
            script = native.consumer_script(JOB, boundary, []).decode()
            self.assertTrue(script.startswith(context + "\n"))
            self.assertLess(script.index("set civ_reason [prove "), script.index("set civ_interface"))


@unittest.skipUnless(TCL is not None, TCL_MISSING)
class ExportBlockTcl(unittest.TestCase):
    STUBS = """
namespace eval civ {}
set ::calls {}; set ::emitted {}
proc prove {args} { return determined }
proc civ::record {args} {}
proc civ::emit {d} { lappend ::emitted $d }
proc get_property_info {args} { if {[lindex $args 1] eq {status}} { return cex }; return 7 }
proc visualize {args} {
    lappend ::calls $args
    if {[lindex $args 0] eq {-add_sig} && [lindex $args 1] eq $::fail} { error "stub add_sig failure" }
}
"""

    def run_block(self, boundary, fail=""):
        interp = tkinter.Tcl()
        interp.eval(self.STUBS)
        interp.eval(f"set ::fail {{{fail}}}; set original_targets {{P_rd P_pc}}")
        interp.eval("\n".join(export_block(native.consumer_script(JOB, boundary, []))))
        calls = [tuple(map(str, interp.splitlist(c))) for c in interp.splitlist(interp.eval("set ::calls"))]
        def text(value):   # tkinter returns list-typed Tcl values as tuples
            return " ".join(map(str, value)) if isinstance(value, tuple) else str(value)
        events = [{str(k): text(interp.call("dict", "get", d, k)) for k in interp.splitlist(interp.call("dict", "keys", d))}
                  for d in interp.splitlist(interp.eval("set ::emitted"))]
        return calls, events

    def test_success_adds_every_port_in_order_then_saves_once_per_trace(self):
        for boundary in (h.ALU, h.DECODE):
            paths = native.interface_paths(boundary)
            calls, events = self.run_block(boundary)
            for k, prop in enumerate(("P_rd", "P_pc")):
                expected = ([("-violation", "-property", prop, "-trace_id", "7")]
                            + [("-add_sig", p) for p in paths]
                            + [("-save", "-vcd", f"civ-trace-{k}.vcd", "-force")])
                width = len(expected)
                self.assertEqual(calls[k * width:(k + 1) * width], expected, boundary.key)
            traces = [e for e in events if e["event"] == "h_trace"]
            self.assertEqual([e["property"] for e in traces], ["P_rd", "P_pc"])
            for e in traces:
                self.assertEqual(tuple(e["interface"].split()), paths)
            self.assertFalse([e for e in events if e["event"] == "h_trace_error"])

    def test_add_sig_failure_skips_the_save_and_reports_a_trace_error(self):
        paths = native.interface_paths(h.ALU)
        calls, events = self.run_block(h.ALU, fail=paths[2])
        self.assertFalse([c for c in calls if c[0] == "-save"])
        self.assertFalse([e for e in events if e["event"] == "h_trace"])
        errors = [e for e in events if e["event"] == "h_trace_error"]
        self.assertEqual([e["property"] for e in errors], ["P_rd", "P_pc"])
        self.assertIn("stub add_sig failure", errors[0]["message"])


class FailedExportEvidence(unittest.TestCase):
    """The existing fail-closed path: an abstract CEX without its h_trace carries no trace."""

    def test_trace_error_leaves_the_cex_without_a_trace(self):
        with tempfile.TemporaryDirectory() as root:
            ws = sh.Workspace(root)
            D = h.DECODE
            events = [sh.SERV_CONTEXT, *sh.cut_events(),
                      {"event": "h_query", "id": "module", "status": "ok", "raw": "serv_decode"},
                      {"event": "h_query", "id": "clk_equiv", "status": "ok", "raw": "clock wrapper.clock"},
                      *({"event": "h_connected_parameter", "name": n, "value": v} for n, v in D.parameters),
                      *sh.init_events(D.instance + "."), {"event": "h_assumes", "assumes": " ".join(h.ASSUMPTIONS)},
                      sh.policy("consumer", 60)]
            events += [sh.result_event(t, "abstract_consumer", "cex", trace_length="4", trace_id="1")
                       for t in h.TARGETS.values()]
            events += [{"event": "h_trace_error", "property": t, "message": "stub add_sig failure"}
                       for t in h.TARGETS.values()]
            phase_dir, call = ws.run("consumer", native.consumer_script(ws.job, D, []), events)
            evidence = native.consumer_evidence(ws.job, phase_dir, ws.workspace, call, [])
            for target in evidence["targets"].values():
                self.assertEqual(target["verdict"], "abstract_cex_unresolved")
                self.assertIsNone(target["trace"])


if __name__ == "__main__":
    unittest.main()
