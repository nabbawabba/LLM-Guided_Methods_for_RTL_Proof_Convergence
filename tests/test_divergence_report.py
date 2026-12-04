"""Offline tests for the opt-in divergence report (Stage X): the probe procedure, its Tcl rendering (run in a
stub tclsh when one is installed), the native record and revalidation on runner-shaped fixture runs, the request
context and text, the optional admission rule, and the loop wiring with FakeOps.

Every status here comes from a test oracle, never from Jasper; nothing is evidence about a design.
"""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from civ import blocking as blk
from civ import generation
from civ import serv_bc_loop as bc
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
from civ import serv_hierarchy_request as bridge
from civ.generation import digest, json_bytes
import test_serv_bc_loop as lt
import test_serv_hierarchy as sh

REPO = Path(__file__).resolve().parents[1]
B = h.BOUNDARIES["rf_ram_if"]
R = h.BOUNDARIES["rf_ram"]
TCLSH = shutil.which("tclsh")


def if_witness(frames=6, ready_from=1):
    """A synthetic rf_ram_if witness: reset at frame 0, o_ready 1 from `ready_from`, one partly unknown input."""
    signals = tuple(blk.Signal(f"{B.instance}.{p.name}", p.width, p.lsb) for p in B.ports if p.name != B.clock)
    rows = []
    for j in range(frames):
        row = {f"{B.instance}.{p.name}": "0" * p.width for p in B.ports if p.name != B.clock}
        row[f"{B.instance}.i_rst"] = "1" if j == 0 else "0"
        row[f"{B.instance}.o_ready"] = "1" if j >= ready_from else "0"
        row[f"{B.instance}.i_rreg0"] = "0x0101" if j == 2 else "000000"
        row[f"{B.instance}.o_raddr"] = None if j == 3 else "0" * 10
        rows.append(row)
    anchors = tuple("reset" if j == 0 else "!reset" for j in range(frames))
    return blk.Witness("initialized_cex", signals, tuple(rows), anchors, "check")


def oracle_model(tables, first, blamed, joint=False, inputs_bad=False, allowed=None, unknown=(), horizons=None):
    """observe() of a toy 'real module': every prefix shorter than `first` is possible; at `first` the outputs in
    `blamed` are impossible alone (or only jointly), all else possible; `allowed` maps port -> possible labels;
    `horizons` maps a port ('' for the inputs alone) to its own first infeasible frame (default: `first` for an
    output blamed alone, never for the rest)."""
    seen = []
    horizons = dict({p: first for p in blamed if not joint}, **(horizons or {}))

    def observe(name, stage, t, port, value):
        seen.append(name)
        if name in unknown:
            return "unknown"
        if stage == "search":
            return "covered" if first is None or t < first else "unreachable"
        if stage == "inputs":
            return "unreachable" if inputs_bad else "covered"
        if stage == "alone":
            return "unreachable" if port in blamed and not joint else "covered"
        if stage == "leave":
            return "covered" if port in blamed else "unreachable"
        if stage == "value":
            return "covered" if value in (allowed or {}).get(port, ()) else "unreachable"
        if stage == "horizon":
            h = horizons.get(port)
            return "covered" if h is None or t < h else "unreachable"
        raise AssertionError(stage)
    return observe, seen


class Tables(unittest.TestCase):
    def test_behind_cut_keeps_paths_and_anchors_and_pins_known_bits_only(self):
        tables = native.divergence_tables(if_witness(), B, native.BEHIND_CUT)
        self.assertEqual((tables["n"], tables["ports"]), (6, [p.name for p in B.outputs]))
        self.assertTrue(tables["full"][0].startswith("(reset && "))
        self.assertIn(f"{B.instance}.i_rst == 1'b1", tables["full"][0])
        self.assertIn(f"{B.instance}.o_ready == 1'b1", tables["full"][1])
        # partly unknown input: per known bit, declared msb first; x bits omitted
        self.assertIn(f"{B.instance}.i_rreg0[5] == 1'b0", tables["inputs"][2])
        self.assertIn(f"{B.instance}.i_rreg0[2] == 1'b1", tables["inputs"][2])
        self.assertNotIn(f"{B.instance}.i_rreg0[4]", tables["inputs"][2])
        # an unknown output is never pinned
        self.assertEqual(tables["outputs"]["o_raddr"][3], "")
        self.assertNotIn("o_raddr", tables["full"][3])
        self.assertEqual(tables["outputs"]["o_ready"][1], f"({B.instance}.o_ready == 1'b1)")
        self.assertNotIn("o_ready", tables["inputs"][1])
        # value probes only for narrow outputs
        self.assertEqual([label for label, _ in tables["values"]["o_ready"]], ["0", "1"])
        self.assertEqual([label for label, _ in tables["values"]["o_wdata"]], ["00", "01", "10", "11"])
        self.assertNotIn("o_raddr", tables["values"])

    def test_module_scope_uses_bare_names_and_no_reset(self):
        signals = tuple(blk.Signal(f"{R.instance}.{p.name}", p.width, p.lsb) for p in R.ports if p.name != R.clock)
        rows = tuple({f"{R.instance}.{p.name}": "0" * p.width for p in R.ports if p.name != R.clock}
                     for _ in range(3))
        witness = blk.Witness("initialized_cex", signals, rows, ("reset", "!reset", "!reset"), "check")
        tables = native.divergence_tables(witness, R, "module")
        self.assertEqual(tables["ports"], ["o_rdata"])
        self.assertNotIn("reset", tables["full"][0])
        self.assertNotIn(R.instance, "".join(tables["full"]))
        self.assertIn("o_rdata == 2'b00", tables["full"][1])

    def test_lines_are_brace_safe(self):
        lines = native.divergence_lines(native.divergence_tables(if_witness(), B, native.BEHIND_CUT))
        text = "\n".join(lines)
        self.assertIn("set_prove_time_limit 20s", text)
        self.assertIn("civ::prove $name divergence -time_limit 20s", text)
        self.assertEqual(text.count("{"), text.count("}"))


class Walk(unittest.TestCase):
    def tables(self, n=40):
        return native.divergence_tables(if_witness(frames=n), B, native.BEHIND_CUT)

    def test_single_output_first_frame_and_values(self):
        tables = self.tables()
        observe, seen = oracle_model(tables, 17, ["o_ready"], allowed={"o_ready": ["0"]})
        report = native.divergence_walk(tables, observe)
        self.assertEqual((report["verdict"], report["first_infeasible_frame"], report["last_feasible_frame"]),
                         ("diverges", 17, 16))
        self.assertEqual((report["blame"], report["blamed_outputs"]), ("single", ["o_ready"]))
        self.assertEqual(report["allowed_values"], {"o_ready": {"0": "possible", "1": "impossible"}})
        self.assertEqual(report["at_frame"]["o_ready"]["alone"], "impossible")
        self.assertEqual(report["at_frame"]["o_rdata0"]["alone"], "possible")
        searches = [s for s in seen if s.startswith("CIV_DV_T")]
        self.assertEqual(searches[0], "CIV_DV_T39")
        self.assertLessEqual(len(searches), 7)          # binary search, not a scan
        self.assertNotIn("CIV_DV_L17_o_ready", seen)     # no leave-one-out when one output is impossible alone

    def test_horizons_per_output(self):
        tables = self.tables(16)
        observe, seen = oracle_model(tables, 0, ["o_raddr"], horizons={"o_ready": 5, "": 12, "o_wen": None})
        report = native.divergence_walk(tables, observe)
        hz = {k: (v["state"], v["last_feasible_frame"], v["first_infeasible_frame"])
              for k, v in report["horizons"].items()}
        self.assertEqual(hz["o_raddr"], ("ok", None, 0))
        self.assertEqual(hz["o_ready"], ("ok", 4, 5))
        self.assertEqual(hz["inputs_only"], ("ok", 11, 12))
        self.assertEqual(hz["o_wen"], ("ok", 15, None))
        self.assertEqual(list(report["horizons"])[0], "inputs_only")
        self.assertLessEqual(len([s for s in seen if s.startswith("CIV_DV_H") and s.endswith("_o_ready")]), 5)
        unknown = native.divergence_walk(tables, oracle_model(tables, 3, ["o_ready"],
                                                              unknown={"CIV_DV_H9_o_ready"})[0])
        self.assertEqual(unknown["horizons"]["o_ready"]["first_infeasible_frame"], None)
        self.assertNotIn("infeasible_by_frame", unknown["horizons"]["o_ready"])
        self.assertEqual(unknown["horizons"]["o_ready"]["state"], "unknown")
        none = native.divergence_walk(tables, oracle_model(tables, None, [])[0])
        self.assertEqual(none["horizons"], {})

    def test_every_first_frame_is_found_exactly(self):
        for n in (1, 2, 3, 7, 16):
            for first in range(n):
                with self.subTest(n=n, first=first):
                    tables = self.tables(n)
                    report = native.divergence_walk(tables, oracle_model(tables, first, ["o_rdata1"])[0])
                    self.assertEqual(report["first_infeasible_frame"], first)

    def test_joint_inputs_none_and_undetermined(self):
        tables = self.tables(8)
        joint = native.divergence_walk(tables, oracle_model(tables, 3, ["o_ready", "o_ren"], joint=True)[0])
        self.assertEqual((joint["blame"], joint["blamed_outputs"]), ("joint", ["o_ready", "o_ren"]))
        self.assertEqual(joint["at_frame"]["o_ready"]["without_it_the_rest"], "possible")
        inputs = native.divergence_walk(tables, oracle_model(tables, 3, [], inputs_bad=True)[0])
        self.assertEqual((inputs["verdict"], inputs["blamed_outputs"]), ("inputs_infeasible", []))
        none = native.divergence_walk(tables, oracle_model(tables, None, [])[0])
        self.assertEqual((none["verdict"], none["first_infeasible_frame"], len(none["probes"])),
                         ("no_divergence_in_scope", None, 1))
        unknown = native.divergence_walk(tables, oracle_model(tables, 5, ["o_ready"], unknown={"CIV_DV_T3"})[0])
        self.assertEqual((unknown["verdict"], unknown["last_feasible_frame"], unknown["first_infeasible_frame"],
                          unknown["infeasible_by_frame"]), ("undetermined", None, None, 7))
        blame_unknown = native.divergence_walk(tables, oracle_model(tables, 5, ["o_ready"],
                                                                    unknown={"CIV_DV_I5"})[0])
        self.assertEqual((blame_unknown["verdict"], blame_unknown["blame"], blame_unknown["blamed_outputs"]),
                         ("diverges", "undetermined", []))
        unlocal = native.divergence_walk(tables, oracle_model(tables, 5, [], joint=True)[0])
        self.assertEqual((unlocal["blame"], unlocal["blamed_outputs"]), ("joint_unlocalized", []))


STUB = r"""
proc set_proofgrid_max_jobs {n} {}
proc set_proofgrid_max_local_jobs {n} {}
proc set_prove_time_limit {s} { set ::limit $s }
proc get_prove_time_limit {} { return $::limit }
proc get_engine_mode {} { return auto }
proc cover {flag name text} { civ::emit [dict create event cover_text name $name text $text] }
proc prove {flag name args} { return [dict get $::oracle $name] }
proc get_property_info {name} {
    set s [dict get $::oracle $name]
    return [dict create status $s validity_status $s helper 0 sst 0 target_bound 0 time 0.01]
}
"""


@unittest.skipUnless(TCLSH, "tclsh is not installed")
class TclProcedure(unittest.TestCase):
    """The rendered Tcl procedure, run in tclsh with stub tool commands, must probe exactly what divergence_walk
    asks for, with the texts it implies, and the run's events must revalidate through divergence_events."""

    def run_tcl(self, tables, statuses):
        with tempfile.TemporaryDirectory() as tmp:
            oracle = " ".join(f"{name} {status}" for name, status in statuses.items())
            script = "\n".join([(REPO / "support" / "civ.tcl").read_text(), STUB, f"set ::oracle [dict create {oracle}]",
                                *native.divergence_lines(tables)]) + "\n"
            (Path(tmp) / "run.tcl").write_text(script)
            done = subprocess.run([TCLSH, "run.tcl"], cwd=tmp, capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            return [json.loads(line) for line in (Path(tmp) / "events.jsonl").read_text().splitlines()]

    def all_names(self, tables):
        names = []
        for t in range(tables["n"]):
            names += [f"CIV_DV_T{t}", f"CIV_DV_I{t}", f"CIV_DV_HI{t}"]
            for p in tables["ports"]:
                names += [f"CIV_DV_O{t}_{p}", f"CIV_DV_L{t}_{p}", f"CIV_DV_H{t}_{p}"]
                names += [f"CIV_DV_V{t}_{p}_{label}" for label, _ in tables["values"].get(p, [])]
        return names

    def check(self, tables, model):
        observe, _ = model
        expected = native.divergence_walk(tables, observe)
        # every probe the walk made gets its oracle status; any other name is never asked
        oracle = {p["name"]: p["status"] for p in expected["probes"]}
        for name in self.all_names(tables):
            oracle.setdefault(name, "covered")
        events = self.run_tcl(tables, oracle)
        texts = {e["name"]: e["text"] for e in events if e["event"] == "cover_text"}
        records = [dict(e, event="property") for e in events if e.get("event") == "property"]
        observe2, done = native.divergence_events(events, tables)
        report = native.divergence_walk(tables, observe2)
        done()
        self.assertEqual(report, expected)
        search = [e for e in events if e["event"] == "h_div_search"]
        self.assertEqual(len(search), 1)
        self.assertEqual(len(records), len(expected["probes"]))
        prefix = lambda t: "".join(f"{tables['full'][j]} ##1 " for j in range(t))
        for probe in expected["probes"]:
            t, port = probe["frame"], probe["port"]
            body = {"search": tables["full"][t], "inputs": tables["inputs"][t]}.get(probe["stage"])
            if probe["stage"] == "alone":
                body = f"({tables['inputs'][t]} && {tables['outputs'][port][t]})"
            elif probe["stage"] == "leave":
                rest = [tables["outputs"][q][t] for q in tables["ports"] if q != port and tables["outputs"][q][t]]
                body = "(" + " && ".join([tables["inputs"][t]] + rest) + ")"
            elif probe["stage"] == "value":
                body = f"({tables['inputs'][t]} && {dict(tables['values'][port])[probe['value']]})"
            elif probe["stage"] == "horizon":
                seq = [f"({tables['inputs'][k]} && {tables['outputs'][port][k]})"
                       if port and tables["outputs"][port][k] else tables["inputs"][k] for k in range(t + 1)]
                self.assertEqual(texts[probe["name"]], " ##1 ".join(seq), probe["name"])
                continue
            self.assertEqual(texts[probe["name"]], prefix(t) + body, probe["name"])
        horizon = [(e["port"], e["state"], e["lo"], e["hi"]) for e in events if e["event"] == "h_div_horizon"]
        self.assertEqual(horizon, [h["_record"] for h in expected["horizons"].values()])
        return report

    def test_single_joint_none_inputs_unknown(self):
        tables = native.divergence_tables(if_witness(frames=9), B, native.BEHIND_CUT)
        cases = [oracle_model(tables, 4, ["o_ready"], allowed={"o_ready": ["0"]}),
                 oracle_model(tables, 4, ["o_ready", "o_rdata0"], joint=True, allowed={"o_rdata0": ["0", "1"]}),
                 oracle_model(tables, None, []), oracle_model(tables, 0, [], inputs_bad=True),
                 oracle_model(tables, 6, ["o_wdata"], unknown={"CIV_DV_T5"}),
                 oracle_model(tables, 8, ["o_wdata"], allowed={"o_wdata": ["01"]}),
                 oracle_model(tables, 0, ["o_raddr"], horizons={"o_ready": 3, "": 7}),
                 oracle_model(tables, 2, ["o_ready"], unknown={"CIV_DV_H5_o_ready"})]
        verdicts = [self.check(tables, model)["verdict"] for model in cases]
        self.assertEqual(verdicts, ["diverges", "diverges", "no_divergence_in_scope", "inputs_infeasible",
                                    "undetermined", "diverges", "diverges", "diverges"])

    def test_no_tcl_clock(self):
        # Jasper replaces Tcl `clock` with its design-clock command; the deadline reads GNU date instead.
        lines = native.divergence_lines(native.divergence_tables(if_witness(frames=5), B, native.BEHIND_CUT))
        self.assertFalse([line for line in lines if "clock seconds" in line or "[clock " in line])
        self.assertIn("proc civ_dv_now {} {return [exec date +%s]}", lines)

    def test_deadline_skips_are_replayed(self):
        tables = native.divergence_tables(if_witness(frames=5), B, native.BEHIND_CUT)
        lines = native.divergence_lines(tables)
        lines = [line.replace(f"+ {native.DIVERGENCE_PROBE_SECONDS}", "- 5") for line in lines]
        with mock.patch.object(native, "divergence_lines", return_value=lines):
            events = self.run_tcl(tables, {n: "covered" for n in self.all_names(tables)})
        self.assertTrue(all(e["event"] != "cover_text" for e in events))
        observe, done = native.divergence_events(events, tables)
        report = native.divergence_walk(tables, observe)
        done()
        self.assertEqual((report["verdict"], report["search_state"]), ("undetermined", "skipped"))


def swap_last_probes(events):
    index = [i for i, e in enumerate(events) if e["event"] == "h_div_probe"]
    events = list(events)
    events[index[-2]], events[index[-1]] = events[index[-1]], events[index[-2]]
    return events


class NativeRecord(unittest.TestCase):
    """divergence / revalidate_divergence on the runtime decode fixtures (module scope), with
    runner.run replaced by a run that follows the procedure against a toy oracle."""

    def setUp(self):
        self.fx = sh.BlockingGate("test_gate_fails_closed")
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.ws = self.fx.ws
        self.first, self.blamed, self.mutate = 1, ["o_rd_op"], None
        run = mock.patch.object(native.runner, "run", self.fake_run)
        run.start()
        self.addCleanup(run.stop)
        native.clear_revalidation_cache()

    def fake_run(self, path, label, timeout, jobs, workspace_root, queue_timeout):
        bundle = native.divergence_inputs(self.ws.job, self.ws.workspace, self.fx.consumer_dir, self.fx.replay_dir)
        self.assertEqual(Path(path).read_bytes(), bundle["script"])
        observe, _ = oracle_model(bundle["tables"], self.first, self.blamed, allowed={"o_rd_op": ["0"]})
        events = sh.provider_context_events() + [sh.policy("divergence", 20)]

        def emit(name, stage, t, port, value):
            status = observe(name, stage, t, port, value)
            events.append({"event": "h_div_probe", "name": name, "stage": stage, "t": str(t), "port": port,
                           "value": value})
            events.append(sh.result_event(f"<embedded>::{name}", native.DIVERGENCE_KIND, status))
            return status
        report = native.divergence_walk(bundle["tables"], emit)
        lo = report["last_feasible_frame"]
        horizons = [{"event": "h_div_horizon", "port": h["_record"][0], "state": h["_record"][1],
                     "lo": h["_record"][2], "hi": h["_record"][3]} for h in report["horizons"].values()]
        events.append({"event": "h_div_search", "state": report["search_state"], "lo": str(-1 if lo is None else lo),
                       "hi": str(report["first_infeasible_frame"] if report["first_infeasible_frame"] is not None
                                 else bundle["tables"]["n"])})
        events += horizons
        if self.mutate:
            events = self.mutate(events)
        self.runs_dir = Path(workspace_root) / "artifacts" / "runs" / "run-diverge-1"
        run_dir = self.runs_dir
        run_dir.mkdir(parents=True)
        script = Path(path).read_bytes()
        (run_dir / "manifest.json").write_text(json.dumps({
            "run_id": "run-diverge-1", "label": label, "script": str(Path(path).resolve()),
            "script_sha256": digest(script), "engine_jobs": jobs, "watchdog_seconds": timeout}))
        result = {"run_id": "run-diverge-1", "run_dir": str(run_dir), "outcome": "completed", "returncode": 0,
                  "error": None, "events": events, "sources_changed": False, "artifact_errors": [],
                  "retained_slot": None, "elapsed_seconds": 3.5}
        (run_dir / "result.json").write_text(json.dumps(result))
        sh.Workspace.write_events(run_dir, events)
        (run_dir / "helper-native.json").write_text(json.dumps({"version": "2024.12"}))
        return result

    def test_record_and_revalidation(self):
        directory, record = native.divergence(self.ws.job, self.ws.workspace, self.fx.consumer_dir,
                                              self.fx.replay_dir)
        self.assertTrue(record["usable"], record["problems"])
        self.assertTrue(directory.name.startswith("diverge-"))
        report = record["report"]
        self.assertEqual((report["scope"], report["verdict"], report["first_infeasible_frame"], report["blamed_outputs"]),
                         ("module", "diverges", 1, ["o_rd_op"]))
        self.assertEqual(report["allowed_values"], {"o_rd_op": {"0": "possible", "1": "impossible"}})
        # the decode witness pins frame 1's partly unknown o_alu_rd_sel by its known bits only
        script = (directory / "script.tcl").read_text()
        self.assertIn("o_alu_rd_sel[1] == 1'b0", script)
        self.assertNotIn("o_alu_rd_sel[2] ==", script)
        self.assertNotIn("reset", script.split("set civ_dv_full")[1].split("\n")[0])
        self.assertIn("civ_h_bits after", script)
        found = native.revalidate_divergence(self.ws.job, directory, self.ws.workspace)
        self.assertEqual((found["usable"], found["report"]), (True, report))
        self.assertEqual(found["consumer_run_id"], json.loads((self.fx.consumer_dir / "record.json").read_text())
                         ["call"]["run_id"])
        mentions = native.divergence_mentions(h.DECODE, [{"name": "a", "expression": "o_rd_op == 1'b0"},
                                                         {"name": "b", "expression": "o_mem_cmd == 1'b0"}],
                                              report["blamed_outputs"])
        self.assertEqual(mentions, {"a": True, "b": False})

    def test_out_of_order_or_extra_probes_make_the_record_unusable(self):
        for name, change in (
                ("swapped", swap_last_probes),
                ("horizon", lambda ev: [dict(e, hi="0") if e["event"] == "h_div_horizon" else e for e in ev]),
                ("extra record", lambda ev: ev + [sh.result_event("<embedded>::CIV_DV_X", "divergence", "covered")]),
                ("other kind", lambda ev: ev + [sh.result_event("<embedded>::civ_hs_level", "provider_smoke")]),
                ("search", lambda ev: [dict(e, hi="0") if e["event"] == "h_div_search" else e for e in ev]),
                ("policy", lambda ev: [e for e in ev if e["event"] != "proof_policy"] + [sh.policy("divergence", 60)])):
            with self.subTest(case=name):
                self.mutate = change
                if hasattr(self, "runs_dir"):
                    shutil.rmtree(self.runs_dir)
                directory, record = native.divergence(self.ws.job, self.ws.workspace, self.fx.consumer_dir,
                                                      self.fx.replay_dir)
                self.assertFalse(record["usable"])
                self.assertIsNone(record["report"])
                found = native.revalidate_divergence(self.ws.job, directory, self.ws.workspace)
                self.assertEqual((found["usable"], found["report"]), (False, None))

    def test_record_claim_differing_from_the_run_is_refused(self):
        directory, _ = native.divergence(self.ws.job, self.ws.workspace, self.fx.consumer_dir, self.fx.replay_dir)
        sh.edit_json(directory / "record.json", lambda r: r["report"].update(blamed_outputs=["o_mem_cmd"]))
        with self.assertRaisesRegex(native.Refused, "differ"):
            native.revalidate_divergence(self.ws.job, directory, self.ws.workspace)

    def test_only_a_spurious_replay(self):
        replay = self.fx.replay(self.fx.consumer_dir, status="covered")
        with self.assertRaisesRegex(native.Refused, "only a spurious CEX"):
            native.divergence_inputs(self.ws.job, self.ws.workspace, self.fx.consumer_dir, replay)


class Request(unittest.TestCase):
    def job(self, root):
        job = {"dir": Path(root).resolve(), "record": {"case_id": "serv_insn_add"}, "boundary": B}
        (job["dir"] / "phases").mkdir(parents=True)
        return job

    def phase(self, job, report, usable=True, consumer="c", replay="r", name="diverge-0123456789ab"):
        path = job["dir"] / "phases" / name
        path.mkdir()
        (path / "record.json").write_text(json.dumps({
            "phase": "diverge", "case_id": "serv_insn_add", "boundary": B.key, "usable": usable,
            "consumer_phase": str(job["dir"] / consumer), "replay_phase": str(job["dir"] / replay),
            "call": {"run_id": "run-d"}, "report": report}))
        return path

    def seen(self, job):
        return {"dirs": {"consumer": str(job["dir"] / "c"), "replay": str(job["dir"] / "r")}}

    def report(self, **changes):
        body = {"verdict": "diverges", "scope": "behind_cut", "frames": 14, "last_feasible_frame": 1,
                "first_infeasible_frame": 2, "blame": "single", "blamed_outputs": ["o_ready"],
                "at_frame": {"o_ready": {"witness_value": "1", "alone": "impossible"}},
                "allowed_values": {"o_ready": {"0": "possible", "1": "impossible"}},
                "horizons": {"inputs_only": {"state": "ok", "last_feasible_frame": 13, "first_infeasible_frame": None},
                             "o_ready": {"state": "ok", "last_feasible_frame": 1, "first_infeasible_frame": 2}},
                "probes": []}
        body.update(changes)
        return body

    def test_context_text_and_admission_rule(self):
        with tempfile.TemporaryDirectory() as root:
            job = self.job(root)
            path = self.phase(job, self.report())
            context = bridge.divergence_context(job, self.seen(job), path, "all")
            self.assertEqual((context["first_infeasible_frame"], context["blamed_outputs"], context["scope"]),
                             (2, ["o_ready"], "behind_cut"))
            self.assertNotIn("admission", context)
            self.assertNotIn("probes", context)
            self.assertIn("wrapper.uut.cpu", context["scope_meaning"])
            text = bridge.divergence_text(context)
            self.assertIn("context.divergence.blamed_outputs", text)
            self.assertIn("context.divergence.horizons gives", text)
            self.assertNotIn("{horizons}", text)
            self.assertEqual(context["horizons"]["o_ready"]["first_infeasible_frame"], 2)
            bare = bridge.divergence_context(job, self.seen(job), self.phase(job, self.report(horizons={}),
                                                                                name="diverge-0123456789ac"), "all")
            self.assertNotIn("horizons gives", bridge.divergence_text(bare))
            self.assertNotIn("{horizons}", bridge.divergence_text(bare))
            self.assertNotIn("Only candidates", text)
            ruled = bridge.divergence_context(job, self.seen(job), path, "blamed_output_required")
            self.assertEqual(ruled["admission"], "blamed_output_required")
            self.assertIn("Only candidates that reference", bridge.divergence_text(ruled))
            with self.assertRaises(bridge.Refused):
                bridge.divergence_context(job, {"dirs": {"consumer": "x", "replay": "y"}}, path, "all")
            with self.assertRaises(bridge.Refused):
                bridge.divergence_context(job, self.seen(job), path, "some")

    def test_other_verdicts_and_unusable(self):
        cases = {"none": self.report(verdict="no_divergence_in_scope", first_infeasible_frame=None, blame=None,
                                     blamed_outputs=[]),
                 "joint": self.report(blame="joint", blamed_outputs=["o_ready", "o_ren"]),
                 "inputs": self.report(verdict="inputs_infeasible", blame="inputs", blamed_outputs=[]),
                 "undetermined": self.report(verdict="undetermined", first_infeasible_frame=None, blame=None,
                                             blamed_outputs=[], infeasible_by_frame=7)}
        for key, body in cases.items():
            with self.subTest(case=key), tempfile.TemporaryDirectory() as root:
                job = self.job(root)
                context = bridge.divergence_context(job, self.seen(job), self.phase(job, body),
                                                    "blamed_output_required")
                ruled = key == "joint"
                self.assertEqual(bridge.divergence_text(context),
                                 bridge.DIVERGENCE_TEXT[key].replace("{horizons}", bridge.DIVERGENCE_HORIZON_TEXT)
                             + (bridge.DIVERGENCE_ADMISSION_TEXT if ruled else ""))
                self.assertEqual("admission" in context, ruled)
        with tempfile.TemporaryDirectory() as root:
            job = self.job(root)
            context = bridge.divergence_context(job, self.seen(job), self.phase(job, None, usable=False), "all")
            self.assertEqual((context["available"], bridge.divergence_text(context)), (False, ""))
        with tempfile.TemporaryDirectory() as root:
            job = self.job(root)
            with self.assertRaisesRegex(bridge.Refused, "not a cut output"):
                bridge.divergence_context(job, self.seen(job), self.phase(job, self.report(blamed_outputs=["i_rst"])),
                                          "all")

    def test_text_is_generic(self):
        text = (" ".join(bridge.DIVERGENCE_TEXT.values()) + bridge.DIVERGENCE_ADMISSION_TEXT + bridge.DIVERGENCE_MEANING
                + bridge.DIVERGENCE_HORIZON_TEXT)
        for word in ("ready", "rdata", "rreq", "x0", "o_", "i_", "rf_ram", "serial", "$past", "hist_v1"):
            self.assertNotIn(word, text)


class Admission(unittest.TestCase):
    """bridge.convert applies the opt-in rule from the request's own context, so the gate re-derives it."""

    def convert(self, divergence):
        fx = sh.BlockingGate("test_gate_fails_closed")
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        signals = [{"name": n, "width": w, "signedness": "unsigned", "kind": f"cut_instance_{d}",
                    "cut_boundary_net": f"{h.DECODE.instance}.{n}", "cut_instance": h.DECODE.instance}
                   for n, w, d in (("i_wb_en", 1, "input"), ("o_rd_op", 1, "output"), ("o_mem_cmd", 1, "output"))]
        context = {k: {} for k in ("sources", "environment", "clock", "reset", "trace", "bindings")}
        context.update(bridge={"name": bridge.BRIDGE}, case={"case_id": "serv_insn_add", "boundary": "decode"},
                       target={"choice": "rd"}, contract_dialect=generation.VECTOR_DIALECT,
                       contract_interface={"namespace": generation.VECTOR_NAMESPACE,
                                           "elaborated_group_top": "serv_decode", "cut_host_top": "testbench",
                                           "signals": signals}, contract_shapes=["single_cycle"])
        if divergence is not None:
            context["divergence"] = divergence
        context["context_sha256"] = digest(json_bytes(context))
        request = generation.GenerationRequest.create(instructions="test", context=context, max_candidates=3,
                                                      task=generation.CONTRACT_CANDIDATES)
        root = Path(fx.tmp.name)
        (root / "req.json").write_bytes(request.payload)
        (root / "resp.json").write_bytes(json_bytes({"candidates": [
            {"id": "c_a", "expression": "o_rd_op == 1'b0", "rationale": "test", "signals": ["o_rd_op"]},
            {"id": "c_b", "expression": "o_mem_cmd == 1'b0", "rationale": "test", "signals": ["o_mem_cmd"]}]}))
        return bridge.convert(root / "req.json", root / "resp.json", "test-origin", digest(request.payload))

    def test_rule_filters_only_when_present(self):
        status, out = self.convert(None)
        self.assertEqual((status, len(out["contracts"])), ("contracts", 2))
        status, out = self.convert({"blamed_outputs": ["o_rd_op"], "verdict": "diverges"})
        self.assertEqual(len(out["contracts"]), 2)
        status, out = self.convert({"blamed_outputs": ["o_rd_op"], "admission": "blamed_output_required"})
        self.assertEqual([c["expression"] for c in out["contracts"]], ["o_rd_op == 1'b0"])
        self.assertIn("divergence admission rule", out["not_imported"][0]["reason"])
        status, out = self.convert({"blamed_outputs": ["o_ready"], "admission": "blamed_output_required"})
        self.assertEqual((status, out["contracts"]), ("none_admitted", []))
        with self.assertRaises(bridge.Refused):
            self.convert({"blamed_outputs": ["o_rd_op"], "admission": "other"})


class DivergenceOps(lt.FakeOps):
    def __init__(self, *args, verdicts=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.reports = list(verdicts)

    def divergence(self, job, ws, consumer, replay):
        self.calls.append(("divergence", str(consumer), str(replay)))
        report = self.reports.pop(0)
        return self._phase("diverge", {"phase": "diverge"}, report=report, consumer=str(consumer),
                           replay=str(replay)), {}

    def revalidate_divergence(self, job, phase, ws):
        data = self.data[str(phase)]
        return {"usable": data["report"] is not None, "report": data["report"], "run_id": lt.run_id(phase),
                "consumer_phase": data["consumer"], "replay_phase": data["replay"],
                "consumer_run_id": lt.run_id(data["consumer"]), "replay_run_id": lt.run_id(data["replay"])}

    def divergence_mentions(self, job, contracts, blamed):
        return {c["name"]: c["expression"].startswith(tuple(blamed)) if blamed else False for c in contracts}

    def request(self, job, consumer, replay, feedback, max_candidates, shapes, divergence=None,
                divergence_admission=None):
        self.calls.append(("request", str(replay), list(feedback), max_candidates, shapes, str(divergence),
                           divergence_admission))
        return json.dumps({"replay": str(replay), "n": len(self.calls)}).encode()


BLAME = {"verdict": "diverges", "first_infeasible_frame": 1, "blame": "single", "blamed_outputs": ["o_ready"]}


class LoopWiring(lt.LoopCase):
    def test_default_loop_never_asks_for_a_report(self):
        ops = lt.FakeOps(self.root, [lt.both(lt.CEX)], [lt.SP] * 2)
        loop = self.loop(ops)
        loop.step()
        self.assertNotIn("divergence", self.index())
        self.assertNotIn("divergence", self.index()["rounds"][0])

    def test_report_before_request_reused_with_its_context_and_mentions_recorded(self):
        ops = DivergenceOps(self.root, [lt.both(lt.CEX), lt.both(lt.CEX)], [lt.SP] * 4, proves=[["c1"]],
                            gate={"c1": "blocked", "c2": "not_blocked"}, verdicts=[BLAME, None])
        loop = self.loop(ops, divergence={"admission": "blamed_output_required"})
        first = loop.step()
        self.assertEqual(first["status"], "awaiting_response")
        r1 = loop.data["rounds"][0]
        self.assertEqual([c[0] for c in ops.calls if c[0] in ("divergence", "request")], ["divergence", "request"])
        request = [c for c in ops.calls if c[0] == "request"][0]
        self.assertEqual((request[5], request[6]), (r1["divergence"], "blamed_output_required"))
        self.assertEqual(r1["request"]["divergence"], r1["divergence"])
        self.assertEqual(r1["divergence_summary"]["blamed_outputs"], ["o_ready"])
        second = self.answer(loop, first, ("c1", "o_ready == 1'b0"), ("c2", "o_ren == 1'b0"))
        self.assertEqual(second["status"], "awaiting_response")
        self.assertEqual(loop.data["rounds"][0]["divergence_mentions"], {"c1": True})
        r2 = loop.data["rounds"][1]
        self.assertNotEqual(r2["divergence"], r1["divergence"])          # new consumer -> new report
        self.assertEqual(r2["divergence_summary"]["usable"], False)        # unusable report carried, not guessed
        self.assertEqual(second["divergence"], {"admission": "blamed_output_required"})
        self.assertIn("divergence", [c["kind"] for c in second["native_calls"]])

    def test_nonblocking_round_reuses_the_report(self):
        ops = DivergenceOps(self.root, [lt.both(lt.CEX)], [lt.SP] * 2, gate={"c1": "not_blocked"},
                            verdicts=[BLAME])
        loop = self.loop(ops, divergence={"admission": "all"})
        second = self.answer(loop, loop.step(), ("c1", "o_ready == 1'b0"))
        self.assertEqual((second["status"], second["round"]), ("awaiting_response", 2))
        r1, r2 = loop.data["rounds"]
        self.assertEqual(r2["divergence"], r1["divergence"])
        self.assertEqual(ops.count("divergence"), 1)
        self.assertEqual(sum(1 for c in second["native_calls"] if c["kind"] == "divergence"), 1)

    def test_settings_and_tampering(self):
        ops = DivergenceOps(self.root, [lt.both(lt.CEX)], [lt.SP] * 2, verdicts=[BLAME])
        for bad in ({}, {"admission": "x"}, {"admission": "all", "extra": 1}):
            with self.subTest(bad=bad), self.assertRaises(bc.LoopRefused):
                bc.Loop(self.root / f"bad{len(bad)}", ops).init(ops.job, divergence=bad)
        loop = self.loop(ops, divergence={"admission": "all"})
        loop.step()
        data = self.index()
        data["rounds"][0]["divergence_summary"]["blamed_outputs"] = ["o_ren"]
        self.rewrite(data)
        with self.assertRaisesRegex(bc.LoopRefused, "re-derivation"):
            bc.Loop(self.root / "loop", ops).step()

    def test_cli_flags(self):
        ops = DivergenceOps(self.root, [lt.both(lt.CEX)], [lt.SP] * 2, verdicts=[BLAME])
        with mock.patch("builtins.print"), mock.patch("sys.stderr"):
            with self.assertRaises(SystemExit):
                bc.main(["init", "--loop", str(self.root / "l0"), "--job", str(ops.job), "--divergence-admission"],
                        ops=ops)
            bc.main(["init", "--loop", str(self.root / "l1"), "--job", str(ops.job), "--divergence-report"], ops=ops)
            bc.main(["init", "--loop", str(self.root / "l2"), "--job", str(ops.job), "--divergence-report",
                     "--divergence-admission"], ops=ops)
            bc.main(["init", "--loop", str(self.root / "l3"), "--job", str(ops.job)], ops=ops)
        read = lambda name: json.loads((self.root / name / bc.FILE).read_text())
        self.assertEqual(read("l1")["divergence"], {"admission": "all"})
        self.assertEqual(read("l2")["divergence"], {"admission": "blamed_output_required"})
        self.assertNotIn("divergence", read("l3"))

    def test_native_ops_argument_contracts(self):
        calls = []

        def build_request(job_dir, consumer_dir, replay_dir, signals=(), feedback_dirs=(), max_candidates=3,
                          shapes=(), gate=False, consumer_context=False, divergence=None, divergence_admission=None):
            calls.append((gate, consumer_context, divergence, divergence_admission))
            return mock.Mock(payload=b"{}")
        ops = bc.NativeOps(mock.Mock(), mock.Mock(build_request=build_request))
        ops.request("j", "c", "r", [], 3, ())
        ops.request("j", "c", "r", [], 3, (), divergence="d", divergence_admission="all")
        ops.request("j", "c", "r", [], 3, (), consumer_context=True, divergence="d", divergence_admission="all")
        self.assertEqual(calls, [(True, False, None, None), (True, False, "d", "all"), (True, True, "d", "all")])

        def old(job_dir, consumer_dir, replay_dir, signals=(), feedback_dirs=(), max_candidates=3, shapes=(),
                gate=False):
            return mock.Mock(payload=b"{}")
        with self.assertRaises(bc.RuntimeUnavailable):
            bc.NativeOps(mock.Mock(), mock.Mock(build_request=old)).request("j", "c", "r", [], 3, (), divergence="d",
                                                                            divergence_admission="all")


if __name__ == "__main__":
    unittest.main()
