"""Offline tests for the opt-in relevance variant of the divergence report (Stage X amendment): the cone query
parse, the relevance phase and its revalidation, the relevant-only tables and headline, the request context, text
and admission rule, and the loop setting. Every status comes from a test oracle, never from Jasper."""

import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

from civ import serv_bc_loop as bc
from civ import serv_hierarchy as h
from civ import serv_hierarchy_native as native
from civ import serv_hierarchy_request as bridge
from civ.generation import digest
import test_divergence_report as td
import test_serv_bc_loop as lt
import test_serv_hierarchy as sh
import test_serv_m1_native as m1n

B, D = td.B, h.DECODE
TARGETS = list(h.TARGETS.values())


def relevance_events(cones):
    """A relevance run's events on the decode fixture: the consumer context (no contract) and one cone row per
    original target (`cones`: target index -> Tcl list text, or an error message as ('error', text))."""
    events = [e for e in m1n.context_events() if e.get("event") != "proof_policy"]
    for t, cone in zip(TARGETS, cones):
        if isinstance(cone, tuple):
            events.append({"event": "h_relevance", "target": t, "status": "error", "stopats": "", "message": cone[1]})
        else:
            events.append({"event": "h_relevance", "target": t, "status": "ok", "stopats": cone, "message": ""})
    return events


class Parse(unittest.TestCase):
    def result(self, events):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        (Path(tmp.name) / "helper-native.json").write_text(json.dumps({"version": "2024.12"}))
        return {"events": events, "run_dir": tmp.name}

    def test_union_of_target_cones_bit_slices_and_order(self):
        p = D.instance
        found = native.relevance_from_result(D, self.result(relevance_events(
            [f"{p}.o_rd_op {{{p}.o_alu_rd_sel[2:1]}}", f"{p}.o_mem_cmd"])))
        self.assertEqual(found["relevant_outputs"], ["o_rd_op", "o_alu_rd_sel", "o_mem_cmd"])
        self.assertEqual(found["per_target"][TARGETS[0]], ["o_rd_op", "o_alu_rd_sel"])
        self.assertEqual(len(found["relevant_outputs"]) + len(found["out_of_cone_outputs"]), len(D.outputs))
        self.assertIn("get_design_info -property", found["method"])

    def test_refusals(self):
        p = D.instance
        for cones in ([f"{p}.o_rd_op", ("error", "ERROR")], [f"{p}.o_rd_op wrapper.other.x", ""], [f"{p}.o_rd_op"]):
            with self.subTest(cones=cones), self.assertRaises(ValueError):
                native.relevance_from_result(D, self.result(relevance_events(cones)))
        bad = relevance_events([f"{p}.o_rd_op", ""])
        bad = [dict(e, assumes=e["assumes"] + " <embedded>::civ_hc_x") if e["event"] == "h_assumes" else e
               for e in bad]
        with self.assertRaises(ValueError):
            native.relevance_from_result(D, self.result(bad))

    def test_script_is_the_consumer_context_plus_one_cone_query_per_target(self):
        ws = sh.Workspace(tempfile.mkdtemp())
        native.load_case(ws.job)
        script = native.relevance_script(ws.job, D).decode()
        self.assertIn("stopat ${civ_inst}.$civ_port", script)
        self.assertIn("get_design_info -property $civ_t -list stopat -silent", script)
        self.assertNotIn("prove", script.replace("proof", ""))
        self.assertNotIn("assume -name", script)


class TablesAndHeadline(unittest.TestCase):
    def test_only_relevant_outputs_are_pinned(self):
        tables = native.divergence_tables(td.if_witness(), B, native.BEHIND_CUT, ["o_ready", "o_rdata0", "o_rdata1"])
        self.assertEqual(tables["ports"], ["o_ready", "o_rdata0", "o_rdata1"])
        self.assertNotIn("o_waddr", "".join(tables["full"]))
        self.assertNotIn("o_waddr", tables["values"])
        full = native.divergence_tables(td.if_witness(), B, native.BEHIND_CUT)
        self.assertEqual(native.divergence_tables(td.if_witness(), B, native.BEHIND_CUT, None), full)

    def test_headline_is_the_earliest_relevant_horizon(self):
        tables = native.divergence_tables(td.if_witness(frames=12), B, native.BEHIND_CUT,
                                          ["o_ready", "o_rdata0", "o_rdata1"])
        observe, _ = td.oracle_model(tables, 1, ["o_ready"], horizons={"o_rdata0": 1, "o_rdata1": 6, "": None})
        report = native.divergence_walk(tables, observe)
        self.assertEqual(native.divergence_headline(report), {"frame": 1, "outputs": ["o_ready", "o_rdata0"],
                                                             "complete": True})
        self.assertEqual(sorted(p for p in report["horizons"] if p != "inputs_only"),
                         ["o_rdata0", "o_rdata1", "o_ready"])
        unknown = native.divergence_walk(tables, td.oracle_model(tables, 3, ["o_ready"],
                                                                 unknown={"CIV_DV_H7_o_rdata1"})[0])
        self.assertFalse(native.divergence_headline(unknown)["complete"])
        none = native.divergence_walk(tables, td.oracle_model(tables, None, [])[0])
        self.assertEqual(native.divergence_headline(none), {"frame": None, "outputs": [], "complete": False})


class NativeRelevance(td.NativeRecord):
    """The relevance phase, then a divergence call restricted to the relevant outputs, on the decode fixtures."""

    def setUp(self):
        super().setUp()
        p = D.instance
        self.cones = [f"{p}.o_rd_op {{{p}.o_alu_rd_sel[2:1]}}", f"{p}.o_rd_op"]
        self.labels = []

    def fake_run(self, path, label, timeout, jobs, workspace_root, queue_timeout):
        self.labels.append(label)
        if not label.endswith("-relevance"):
            return self.diverge_run(path, label, timeout, jobs, workspace_root, queue_timeout)
        self.assertEqual(Path(path).read_bytes(), native.relevance_script(self.ws.job, D))
        events = relevance_events(self.cones)
        return self.write_run("run-relevance-1", path, label, timeout, jobs, workspace_root, events)

    def write_run(self, run_id, path, label, timeout, jobs, workspace_root, events):
        run_dir = Path(workspace_root) / "artifacts" / "runs" / run_id
        run_dir.mkdir(parents=True)
        script = Path(path).read_bytes()
        (run_dir / "manifest.json").write_text(json.dumps({
            "run_id": run_id, "label": label, "script": str(Path(path).resolve()),
            "script_sha256": digest(script), "engine_jobs": jobs, "watchdog_seconds": timeout}))
        result = {"run_id": run_id, "run_dir": str(run_dir), "outcome": "completed", "returncode": 0,
                  "error": None, "events": events, "sources_changed": False, "artifact_errors": [],
                  "retained_slot": None, "elapsed_seconds": 2.5}
        (run_dir / "result.json").write_text(json.dumps(result))
        sh.Workspace.write_events(run_dir, events)
        (run_dir / "helper-native.json").write_text(json.dumps({"version": "2024.12"}))
        return result

    def diverge_run(self, path, label, timeout, jobs, workspace_root, queue_timeout):
        rel = sorted(Path(self.ws.job).glob("phases/relevance-*"))
        bundle = native.divergence_inputs(self.ws.job, self.ws.workspace, self.fx.consumer_dir, self.fx.replay_dir,
                                          rel[0] if rel else None)
        self.assertEqual(Path(path).read_bytes(), bundle["script"])
        observe, _ = td.oracle_model(bundle["tables"], self.first, self.blamed, allowed={"o_rd_op": ["0"]})
        events = sh.provider_context_events() + [sh.policy("divergence", 20)]

        def emit(name, stage, t, port, value):
            status = observe(name, stage, t, port, value)
            events.append({"event": "h_div_probe", "name": name, "stage": stage, "t": str(t), "port": port,
                           "value": value})
            events.append(sh.result_event(f"<embedded>::{name}", native.DIVERGENCE_KIND, status))
            return status
        report = native.divergence_walk(bundle["tables"], emit)
        lo = report["last_feasible_frame"]
        events.append({"event": "h_div_search", "state": report["search_state"], "lo": str(-1 if lo is None else lo),
                       "hi": str(report["first_infeasible_frame"] if report["first_infeasible_frame"] is not None
                                 else bundle["tables"]["n"])})
        events += [{"event": "h_div_horizon", "port": x["_record"][0], "state": x["_record"][1],
                    "lo": x["_record"][2], "hi": x["_record"][3]} for x in report["horizons"].values()]
        if self.mutate:
            events = self.mutate(events)
        self.runs_dir = Path(workspace_root) / "artifacts" / "runs" / "run-diverge-1"
        return self.write_run("run-diverge-1", path, label, timeout, jobs, workspace_root, events)

    def test_relevance_then_restricted_report_and_revalidation(self):
        directory, record = native.divergence(self.ws.job, self.ws.workspace, self.fx.consumer_dir,
                                              self.fx.replay_dir, relevance=True)
        self.assertTrue(record["usable"], record["problems"])
        self.assertEqual([x.rsplit("-", 1)[-1] for x in self.labels], ["relevance", "diverge"])
        report = record["report"]
        self.assertEqual(report["relevance"]["relevant_outputs"], ["o_rd_op", "o_alu_rd_sel"])
        self.assertTrue(report["relevance"]["available"])
        self.assertEqual(report["relevance"]["coupled_by_contracts"], {})
        self.assertEqual(sorted(p for p in report["horizons"] if p != "inputs_only"), ["o_alu_rd_sel", "o_rd_op"])
        self.assertEqual(report["headline"], {"frame": 1, "outputs": ["o_rd_op"], "complete": True})
        script = (directory / "script.tcl").read_text().split("set civ_dv_full")[1].split("\n")[0]
        self.assertNotIn("o_mem_cmd", script)
        found = native.revalidate_divergence(self.ws.job, directory, self.ws.workspace)
        self.assertEqual((found["usable"], found["report"]), (True, report))
        self.assertTrue(record["relevance_phase"].split("/")[-1].startswith("relevance-"))
        # a second call reuses the job's relevance phase
        shutil.rmtree(self.runs_dir)
        native.divergence(self.ws.job, self.ws.workspace, self.fx.consumer_dir, self.fx.replay_dir, relevance=True)
        self.assertEqual([x.rsplit("-", 1)[-1] for x in self.labels], ["relevance", "diverge", "diverge"])

    def test_unusable_relevance_treats_every_output_as_relevant(self):
        self.cones = [("error", "ERROR (ESW053)"), ""]
        directory, record = native.divergence(self.ws.job, self.ws.workspace, self.fx.consumer_dir,
                                              self.fx.replay_dir, relevance=True)
        self.assertTrue(record["usable"], record["problems"])
        rel = record["report"]["relevance"]
        self.assertFalse(rel["available"])
        self.assertEqual(rel["relevant_outputs"], [p.name for p in D.outputs])

    def test_default_call_makes_no_relevance_phase(self):
        directory, record = native.divergence(self.ws.job, self.ws.workspace, self.fx.consumer_dir,
                                              self.fx.replay_dir)
        self.assertNotIn("relevance", record["report"])
        self.assertNotIn("relevance_phase", record)
        self.assertEqual(list(Path(self.ws.job).glob("phases/relevance-*")), [])



class Request(td.Request):
    def rel_report(self, **changes):
        body = self.report(
            relevance={"available": True, "relevant_outputs": ["o_ready", "o_rdata0", "o_rdata1"],
                       "out_of_cone_outputs": ["o_waddr", "o_wdata", "o_wen", "o_raddr", "o_ren"],
                       "per_target": {}, "coupled_by_contracts": {"o_raddr": ["c1"]}, "method": "m"},
            headline={"frame": 1, "outputs": ["o_ready"], "complete": True})
        body.update(changes)
        return body

    def test_relevance_context_text_and_rule(self):
        with tempfile.TemporaryDirectory() as root:
            job = self.job(root)
            path = self.phase(job, self.rel_report())
            context = bridge.divergence_context(job, self.seen(job), path, "all")
            self.assertEqual(context["relevance"]["relevant_outputs"], ["o_ready", "o_rdata0", "o_rdata1"])
            self.assertEqual(context["headline"]["frame"], 1)
            text = bridge.divergence_text(context)
            self.assertTrue(text.startswith(bridge.RELEVANCE_LEAD))
            self.assertIn("cannot remove the cause of this counterexample", text)
            self.assertIn("context.divergence.headline", text)
            self.assertNotIn("Only candidates", text)
            ruled = bridge.divergence_context(job, self.seen(job), path, "relevant_output_required")
            self.assertEqual(ruled["admission"], "relevant_output_required")
            self.assertTrue(bridge.divergence_text(ruled).endswith(bridge.RELEVANCE_ADMISSION_TEXT))
            plain = self.phase(job, self.report(), name="diverge-0123456789ad")
            with self.assertRaises(bridge.Refused):
                bridge.divergence_context(job, self.seen(job), plain, "relevant_output_required")
            bad = self.phase(job, self.rel_report(relevance={"relevant_outputs": ["o_x"]}),
                             name="diverge-0123456789ae")
            with self.assertRaises(bridge.Refused):
                bridge.divergence_context(job, self.seen(job), bad, "all")
            off = self.phase(job, self.rel_report(relevance=dict(self.rel_report()["relevance"], available=False,
                                                                  note="n")), name="diverge-0123456789af")
            text = bridge.divergence_text(bridge.divergence_context(job, self.seen(job), off,
                                                                    "relevant_output_required"))
            self.assertTrue(text.startswith(bridge.RELEVANCE_UNAVAILABLE_LEAD))
            self.assertNotIn("Only candidates", text)

    def test_relevance_text_is_generic(self):
        text = (bridge.RELEVANCE_LEAD + bridge.RELEVANCE_UNAVAILABLE_LEAD + " ".join(bridge.RELEVANCE_TEXT.values())
                + bridge.RELEVANCE_ADMISSION_TEXT + bridge.RELEVANCE_MEANING)
        for word in ("ready", "rdata", "rreq", "x0", "o_", "i_", "rf_ram", "serial", "$past", "hist_v1", "addr"):
            self.assertNotIn(word, text)


class Admission(td.Admission):
    def test_relevance_rule_filters_by_relevant_outputs(self):
        status, out = self.convert({"admission": "relevant_output_required", "blamed_outputs": [],
                                    "relevance": {"relevant_outputs": ["o_rd_op"]}})
        self.assertEqual([c["expression"] for c in out["contracts"]], ["o_rd_op == 1'b0"])
        self.assertIn("relevance admission rule", out["not_imported"][0]["reason"])
        status, out = self.convert({"blamed_outputs": ["o_rd_op"], "relevance": {"relevant_outputs": []}})
        self.assertEqual(len(out["contracts"]), 2)


class LoopSetting(lt.LoopCase):
    def test_setting_cli_and_ops(self):
        for good in ({"admission": "all", "relevance": True},
                     {"admission": "relevant_output_required", "relevance": True},
                     {"admission": "all"}, {"admission": "blamed_output_required"}):
            self.assertEqual(bc.check_divergence(good), good)
        for bad in ({"admission": "blamed_output_required", "relevance": True},
                    {"admission": "relevant_output_required"}, {"admission": "all", "relevance": False}):
            with self.subTest(bad=bad), self.assertRaises(bc.LoopRefused):
                bc.check_divergence(bad)
        calls = []

        class Native:
            def divergence(self, job, ws, consumer, replay, relevance=False):
                calls.append(relevance)
                return "d", {}
        ops = bc.NativeOps.__new__(bc.NativeOps)
        ops.native = Native()
        ops.divergence("j", "w", "c", "r")
        ops.divergence("j", "w", "c", "r", relevance=True)
        self.assertEqual(calls, [False, True])


class RelevanceOps(td.DivergenceOps):
    def divergence(self, job, ws, consumer, replay, relevance=False):
        self.calls.append(("divergence", str(consumer), str(replay), relevance))
        report = self.reports.pop(0)
        return self._phase("diverge", {"phase": "diverge"}, report=report, consumer=str(consumer),
                           replay=str(replay)), {}


REL = dict(td.BLAME, relevance={"relevant_outputs": ["o_ready", "o_rdata0"], "available": True},
           headline={"frame": 1, "outputs": ["o_ready"], "complete": True})


class LoopRelevance(lt.LoopCase):
    def test_relevance_round(self):
        ops = RelevanceOps(self.root, [lt.both(lt.CEX), lt.both(lt.CEX)], [lt.SP] * 4, proves=[["c1"]],
                           gate={"c1": "blocked"}, verdicts=[REL, REL])
        loop = self.loop(ops, divergence={"admission": "relevant_output_required", "relevance": True})
        first = loop.step()
        self.assertEqual(first["status"], "awaiting_response")
        self.assertEqual([c[3] for c in ops.calls if c[0] == "divergence"], [True])
        request = [c for c in ops.calls if c[0] == "request"][0]
        self.assertEqual(request[6], "relevant_output_required")
        summary = loop.data["rounds"][0]["divergence_summary"]
        self.assertEqual((summary["headline"]["frame"], summary["relevant_outputs"]), (1, ["o_ready", "o_rdata0"]))
        second = self.answer(loop, first, ("c1", "o_ready == 1'b0"))
        self.assertEqual(loop.data["rounds"][0]["relevance_mentions"], {"c1": True})
        self.assertIn("relevance_mentions", second["rounds"][0])

    def test_report_must_match_the_setting(self):
        ops = RelevanceOps(self.root, [lt.both(lt.CEX)], [lt.SP] * 2, verdicts=[td.BLAME])
        loop = self.loop(ops, divergence={"admission": "all", "relevance": True})
        with self.assertRaises(bc.LoopRefused):
            loop.step()
        ops2 = RelevanceOps(self.root / "b", [lt.both(lt.CEX)], [lt.SP] * 2, verdicts=[REL])
        loop2 = bc.Loop(self.root / "b-loop", ops2)
        loop2.init(ops2.job, divergence={"admission": "all"})
        with self.assertRaises(bc.LoopRefused):
            loop2.step()

    def test_cli_flags(self):
        ops = RelevanceOps(self.root, [lt.both(lt.CEX)], [lt.SP] * 2, verdicts=[REL])
        good = ((["--divergence-report", "--divergence-relevance"], {"admission": "all", "relevance": True}),
                (["--divergence-report", "--divergence-relevance", "--relevance-admission"],
                 {"admission": "relevant_output_required", "relevance": True}))
        bad = (["--divergence-relevance"], ["--divergence-report", "--relevance-admission"],
               ["--divergence-report", "--divergence-relevance", "--relevance-admission", "--divergence-admission"])
        with mock.patch("builtins.print"), mock.patch("sys.stderr"):
            for k, (argv, want) in enumerate(good):
                bc.main(["init", "--loop", str(self.root / f"g{k}"), "--job", str(ops.job), *argv], ops=ops)
                self.assertEqual(json.loads((self.root / f"g{k}" / bc.FILE).read_text())["divergence"], want)
            for k, argv in enumerate(bad):
                with self.subTest(argv=argv), self.assertRaises(SystemExit):
                    bc.main(["init", "--loop", str(self.root / f"b{k}"), "--job", str(ops.job), *argv], ops=ops)


# Inherited fixtures only: the parents' own tests run once, in test_divergence_report.
for _cls, _base in ((NativeRelevance, td.NativeRecord), (Request, td.Request), (Admission, td.Admission)):
    for _name in dir(_base):
        if _name.startswith("test_") and _name not in _cls.__dict__:
            setattr(_cls, _name, None)
del _cls, _base, _name


if __name__ == "__main__":
    unittest.main()
