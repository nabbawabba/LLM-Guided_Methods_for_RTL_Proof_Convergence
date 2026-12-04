#!/usr/bin/env python3
"""B2 paired BH/M2 cell (PROTOCOL.md): shared first batch, 60 s retry, one child batch on a new CTI, then branches.

Local launcher:   python3 m2/b2_cell.py --host eda-2 --case bge --cell b2-bge

Reuse (imported unchanged): serv-role-study m2/role_pair.PairCell (shim pin, civ/tool/ssh patterns, branches,
branch finals, audits) -> fresh-m2 FreshM2Cell (frozen natural_modular, bounded) -> fresh FreshCell (frozen BH
prefix, helper phase) -> frozen-m2 formal_cell / launch_cell. New here: the B2 route and its budget rule.
Server tools: $WS/artifacts/mechanism-iteration-20261130/m2/tools/ = role-study tools + longc.py + b2_final.py.
"""

import argparse
import json
import math
from pathlib import Path, PurePosixPath
import re
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
ROLE = HERE.parent.parent / "serv-role-study-2026-11-29" / "m2"
sys.dont_write_bytecode = True
sys.path[:0] = [str(HERE), str(ROLE)]
import role_pair as rp  # noqa: E402

fb, fm, lc, fc = rp.fb, rp.fm, rp.lc, rp.fc
AREA = "artifacts/mechanism-iteration-20261130/m2"
TOOLS_DIR = "tools"
TOOLS = dict(rp.TOOLS, **{n: HERE / "tools" / n for n in ("longc.py", "b2_final.py")})
CELLS = HERE / "cells"
CELL_ID = re.compile(r"b2-(add|xori|srai|bge|jalr|sw)(-[a-z0-9]+)?")
RESERVE = 180.0                     # learning mark = t0 + 720: >= 150 s final + 30 s server reserve
GUARD = {"retry": 75.0, "child_setup": 20.0, "child_model_min": 60.0, "child_after_model": 120.0, "proof": 60.0}


class B2Cell(rp.PairCell):
    def __init__(self, args, target):
        super().__init__(args, target, "map")
        self.tools = PurePosixPath(args.fp) / AREA / TOOLS_DIR
        self.parent_set, self.child_mode = [], False
        self.record["role_study"].update(policy="B2: one child batch on a new CTI after a certified first batch",
                                         learning_mark_seconds=self.a.budget - RESERVE, guards=GUARD,
                                         protocol="mechanism-iteration-2026-11-30/m2/PROTOCOL.md")
        self.record["b2"] = {"batch1": None, "retry": None, "child": None, "opportunity": None}

    # --- tools -----------------------------------------------------------------------------------------
    def check_tools(self):
        saved = dict(fb.TOOLS)
        fb.TOOLS.clear()
        fb.TOOLS.update(TOOLS)
        try:
            fb.FreshCell.check_tools(self)
        finally:
            fb.TOOLS.clear()
            fb.TOOLS.update(saved)

    def tool_call(self, label, args, timeout, tool="b2_final.py"):
        return super().tool_call(label, args, timeout, tool)

    def audit_call(self, label, args, tool):
        # PairCell.finalize names the role-study tools; B2 cells use their own (fix after the b2-xori audit refusal)
        return super().audit_call(label, args, {"pair_final.py": "b2_final.py", "longh.py": "longc.py"}.get(tool, tool))

    def stage(self, label, module, args, timeout, stage_dir=None):
        out = super().stage(label, module, args, timeout, stage_dir)
        if label == "child-sst" and (out or {}).get("target") != self.target:
            raise lc.CellStop("witness_target_mismatch", target=self.target, sst_target=(out or {}).get("target"))
        return out

    def fits(self, need):
        left = self.prefinal_left()
        return left is not None and left >= need

    # --- shared upstream ---------------------------------------------------------------------------------
    def prefix_and_route(self):
        R, ws, long_t, q = self.r, str(self.fp), self.a.native_ssh_timeout, rp.shlex.quote
        job, root = R / "job", R / "root"
        self.stage("start", "civ.serv_hierarchy_native",
                   ["start", "--case", self.a.case, "--boundary", self.a.boundary,
                    "--serv-cill-exp", self.fp / "references" / "cill-exp", "--job", job, "--workspace-root", ws], long_t)
        self.stage("init", "civ.serv_global",
                   ["init", "--job", job, "--workspace-root", ws, "--out", root, "--helper-objective", "strengthen"], long_t)
        pin = json.dumps({"target": self.target, "source": "map", "cell": self.a.cell}, sort_keys=True)
        self.ssh("pin", f"set -o noclobber; printf '%s\\n' {q(pin)} > {q(str(R / 'role-target.json'))}")
        self.t0 = self.t0_shared = time.monotonic()
        self.deadline = self.t0 + self.a.budget
        self.prefinal = self.deadline - RESERVE
        self.record["t0_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        p0 = self.stage("p0", "civ.serv_global", ["p0", "--out", root], long_t, root / "p0")
        self.note_targets("p0", p0)
        outcomes = {t: row.get("outcome") for t, row in (p0.get("targets") or {}).items()}
        self.record["pair"].update(target=self.target, p0=outcomes)
        if p0.get("problems"):
            raise lc.CellStop("p0_problems", problems=p0["problems"])
        if "original_violation" in outcomes.values():
            raise lc.CellStop("original_violation_in_p0", targets=outcomes)
        if "pending" not in outcomes.values():
            raise lc.CellStop("natural_completion_p0", targets=outcomes)
        if outcomes.get(self.target) != "pending":
            return self.shared([], f"target_not_pending:{outcomes.get(self.target)}")
        # batch 1 (frozen helper phase: SST2 on the pinned target, one H turn, gate, direct proofs)
        common = fb.FreshCell.helper_phase(self, job, root, [self.target])
        eligible = [c for c, x in (self.record.get("helpers") or {}).items() if x.get("eligible")][:lc.MAX_H]
        pending = [c for c in eligible if self.record["helpers"][c].get("direct") == "pending_global"]
        b1 = self.record["b2"]["batch1"] = {
            "outcome": self.record["helper_phase"].get("outcome"), "candidates": self.record["helper_phase"].get("candidates"),
            "eligible": eligible, "certified": list(common), "pending": pending, "session_id": self.session,
            "direct": {c: x.get("direct") for c, x in (self.record.get("helpers") or {}).items()}, "end_t": self.now()}
        self.parent_set = list(common)
        if pending:
            self.record["b2"]["opportunity"] = {"batch": 1, "pending": pending}
            return self.paired("root", eligible, common, pending)
        if not common:
            return self.shared([], f"no_certified_first_batch:{b1['outcome']}")
        retry = self.short_retry()
        if retry is None or (retry.get("targets") or {}).get(self.target) != "pending":
            return self.shared(common, f"no_child:{'retry_' + str((retry or {}).get('targets', {}).get(self.target)) if retry else self.record['b2']['retry'].get('status')}")
        child = self.child_batch()
        if child.get("pending"):
            self.record["b2"]["opportunity"] = {"batch": 2, "pending": child["pending"]}
            self.child_mode = True
            return self.paired("child", child["eligible"], child["certified"], child["pending"])
        self.child_mode = True
        return self.shared(common + child.get("certified", []), f"no_naturally_pending_h:child_{child.get('outcome')}")

    def short_retry(self):
        root = self.r / "root"
        if not self.fits(GUARD["retry"]):
            self.record["b2"]["retry"] = {"status": "skipped_time", "prefinal_left": self.prefinal_left()}
            return None
        try:
            out = self.stage("retry", "civ.serv_global", ["retry", "--out", root], self.a.native_ssh_timeout, root / "retry")
        except lc.CellStop as stop:
            if not stop.outcome.startswith("stage_refused"):
                raise
            self.record["b2"]["retry"] = {"status": stop.outcome, "stderr": (stop.details.get("stderr") or "")[-800:]}
            return None
        self.note_targets("retry", out)
        self.record["b2"]["retry"] = {"status": "finished", "run_id": (out or {}).get("run_id"),
                                      "targets": {t: r.get("outcome") for t, r in ((out or {}).get("targets") or {}).items()},
                                      "end_t": self.record["stages"]["retry"].get("end_t")}
        self.save()
        return {"targets": self.record["b2"]["retry"]["targets"]}

    def child_batch(self):
        """The one frozen child batch (new CTI under the certified batch-1 H), new private session."""
        R, ws, long_t = self.r, str(self.fp), self.a.native_ssh_timeout
        job, root, child = R / "job", R / "root", R / "child"
        info = self.record["b2"]["child"] = {"steps": [], "certified": [], "pending": [], "eligible": []}
        try:
            if not self.fits(GUARD["child_setup"] + GUARD["child_model_min"] + GUARD["child_after_model"]):
                info["outcome"] = "skipped_time"
                info["prefinal_left"] = self.prefinal_left()
                return info
            for label, module, args, sd in (
                    ("child-init", "civ.serv_global", ["init", "--job", job, "--workspace-root", ws, "--out", child,
                                                       "--parent", root, "--helper-objective", "strengthen"], None),
                    ("child-sst", "civ.serv_global", ["sst", "--out", child], child / "sst")):
                out = self.stage(label, module, args, long_t, sd)
                info["steps"].append(label)
            info["sst"] = {k: (out or {}).get(k) for k in ("verdict", "target", "run_id", "reason")}
            if (out or {}).get("verdict") != "cti":
                info["outcome"] = f"no_usable_cti:{(out or {}).get('verdict')}"
                return info
            self.stage("child-bundle", "civ.serv_global", ["bundle", "--out", child], long_t)
            self.stage("child-request", "civ.serv_helper_request",
                       ["build", "--bundle", child / "request-bundle.json", "--out", R / "child-request.json"], long_t)
            request = self.local / "h2-request.json"
            self.fetch("h2-request", R / "child-request.json", request)
            cap = math.floor(min(self.a.model_timeout, self.prefinal_left() - GUARD["child_after_model"]))
            if cap < GUARD["child_model_min"]:
                info.update(outcome="skipped_time:model", model_cap=cap)
                return info
            session, saved_cap = self.session, self.a.model_timeout
            self.session, self.a.model_timeout = str(uuid.uuid4()), float(cap)
            info.update(session_id=self.session, model_timeout_seconds=cap)
            try:
                response, art = self.model_turn("h2", request, "generate_helper", [self.target], 2, True)
            except lc.CellStop as stop:
                if stop.outcome != "model_turn_failed":
                    raise
                info.update(outcome="model_turn_failed", stop=stop.details)
                return info
            finally:
                self.child_session, self.session, self.a.model_timeout = self.session, session, saved_cap
            order = [c.get("id") for c in json.loads(response.read_text()).get("candidates") or []]
            info["candidates"] = order
            self.stage_up("h2-response", response, R / "child-response.json")
            self.stage_up("h2-model", art, R / "child-model")
            if not order:
                info["outcome"] = "empty_batch"
                return info
            try:
                gate = self.stage("child-gate", "civ.serv_global",
                                  ["gate", "--out", child, "--request", R / "child-request.json", "--response",
                                   R / "child-response.json", "--artifacts", R / "child-model", "--model", lc.MODEL,
                                   "--effort", lc.EFFORT, "--session-id", self.child_session], long_t, child / "gate")
            except lc.CellStop as stop:
                if stop.outcome == "stage_refused:child-gate" and fb.NO_ADMITTED in str(stop.details.get("stderr")):
                    info["outcome"] = "no_admitted_helper"
                    return info
                raise
            rows = (gate or {}).get("rows") or {}
            info["eligible"] = eligible = [i for i in order if (rows.get(i) or {}).get("eligible")][:lc.MAX_H]
            info["direct"] = {}
            for cid in eligible:
                if not self.fits(GUARD["proof"]):
                    info["direct"][cid] = "not_started_time"
                    continue
                proof = self.stage(f"child-h-proof-{cid}", "civ.serv_global",
                                   ["h-proof", "--out", child, "--candidate", cid], long_t, child / f"h-proof-{cid}")
                info["direct"][cid] = (proof or {}).get("verdict")
                self.save()
            info["certified"] = [c for c in eligible if info["direct"].get(c) == "proved_global"]
            info["pending"] = [c for c in eligible if info["direct"].get(c) == "pending_global"]
            info["outcome"] = ("pending_h" if info["pending"] else "certified" if info["certified"]
                               else "no_proved_helper")
            return info
        except lc.CellStop as stop:
            if not stop.outcome.startswith("stage_refused"):
                raise                                         # transport / witness mismatch: the cell stops
            info.update(outcome=stop.outcome, stderr=(stop.details.get("stderr") or "")[-800:])
            return info
        finally:
            info["end_t"] = self.now()
            self.save()

    # --- downstream ----------------------------------------------------------------------------------------
    def shared(self, final_set, reason):
        self.fork = self.now()
        self.record["pair"].update(classification="identical_downstream", reason=reason, common=list(final_set),
                                   fork_t=self.fork, witness_target=self.witness_target,
                                   note="no naturally pending H: both arms' downstream is the same final; run once")
        self.branch("shared", lambda: (list(final_set), []))

    def paired(self, run, eligible, common, pending):
        self.fork = self.now()
        self.record["pair"].update(classification="paired_conditional", batch_run=run, eligible=eligible,
                                   common=list(common), naturally_pending=pending, fork_t=self.fork,
                                   witness_target=self.witness_target,
                                   learning_window_seconds=self.prefinal - time.monotonic())
        base = list(self.parent_set) if run == "child" else []
        self.branch("bh", lambda: self.bh_long(run, eligible, common, pending, base))
        self.branch("m2", lambda: self.m2_modular(run, eligible, common, base))

    def branch(self, name, learn):
        b = self.record["branches"][name] = {"virtual_start_t": self.fork, "real_start_since_t0":
                                             time.monotonic() - self.t0_shared, "observations": []}
        self.t0 = time.monotonic() - self.fork
        self.deadline = self.t0 + self.a.budget
        self.prefinal = self.deadline - RESERVE
        self.save()
        chosen, extra = learn()
        self.branch_final(name, chosen, extra)
        b["virtual_end_t"] = self.now()
        self.save()

    def bh_long(self, run, eligible, common, pending, base):
        b, proved = self.record["branches"]["bh"], []
        b["long_runs"] = {}
        for i, cid in enumerate(pending):
            seconds = math.floor((self.prefinal_left() - rp.LONG_OVERHEAD) / (len(pending) - i))
            row = b["long_runs"][cid] = {"run": run, "seconds": seconds, "decision_t": self.now()}
            if seconds < rp.LONG_MIN:
                row["status"] = "window_not_beyond_60s"
                continue
            rc, payload, started, end = self.tool_call(
                f"bh-long-{run}-{cid}", ["run", "--ws", self.fp, "--case", self.case_key, "--server-cell", self.r,
                                         "--driving", self.target, "--run", run, "--candidate", cid, "--seconds", seconds],
                self.a.native_ssh_timeout, tool="longc.py")
            payload = payload or {}
            row.update(rc=rc, status=payload.get("status"), verdict=payload.get("verdict"), refusal=payload.get("refusal"),
                       run_id=payload.get("run_id"), native_time=payload.get("native_time"),
                       dispatch_t=started - self.t0, end_t=end - self.t0)
            if rc == 0 and row["status"] == "completed" and row["verdict"] == "proved_long":
                proved.append(cid)
            self.save()
        b["long_proved"] = proved
        chosen = base + [c for c in eligible if c in common or c in proved]
        flag = "--child-long" if run == "child" else "--long"
        return chosen, [x for c in proved for x in (flag, c)]

    def m2_modular(self, run, eligible, common, base):
        R = self.r
        helpers, session = self.record.get("helpers"), self.session
        if run == "child":       # the frozen route reads record["helpers"][id]["direct"] and resumes self.session
            child = self.record["b2"]["child"]
            self.record["helpers"] = {c: {"eligible": True, "direct": child["direct"].get(c)} for c in eligible}
            self.session = getattr(self, "child_session", session)
        try:
            self.modular_phase(eligible, R / "job", R / run)
        finally:
            if run == "child":
                self.record["helpers_child"], self.record["helpers"], self.session = self.record["helpers"], helpers, session
        b = self.record["branches"]["m2"]
        b["modular"] = {"run": run, "entry": self.record.get("modular_entry"), "phase": dict(self.record["modular_phase"]),
                        "certified": list(self.modular_certs), "loops": self.record.get("modular"),
                        "route_note": self.record.get("route_note")}
        chosen = base + [c for c in eligible if c in common or c in self.modular_certs]
        flag = "--child-modular" if run == "child" else "--modular"
        return chosen, [x for c in self.modular_certs if c in chosen for x in (flag, c)]

    def branch_args(self, name, chosen, extra):
        if not self.child_mode:
            return super().branch_args(name, chosen, extra)
        n = len(self.parent_set)
        parent, child = list(chosen[:n]), list(chosen[n:])
        args = ["--ws", self.fp, "--case", self.case_key, "--server-cell", self.r, "--driving", self.target,
                "--branch", name] + fb.FreshCell.expect_args(self, parent)
        return args + [x for c in child for x in ("--expect-child", c)] + list(extra)

    # --- after the budget ------------------------------------------------------------------------------------
    def finalize(self):
        super().finalize()
        if self.t0_shared is None:
            return
        for b in self.record["branches"].values():
            for cid, row in (b.get("long_runs") or {}).items():
                if row.get("status") is not None:
                    rc, got = self.audit_call(f"bh-long-audit-{row['run']}-{cid}",
                                              ["audit", "--ws", self.fp, "--case", self.case_key, "--server-cell", self.r,
                                               "--driving", self.target, "--run", row["run"], "--candidate", cid], "longc.py")
                    row.update(audit_status=(got or {}).get("status"), audit_verdict=(got or {}).get("verdict"))
        self.save()


def build_args(host, case, cell, cells=None, boundary="alu"):
    m = CELL_ID.fullmatch(cell)
    if not m or m.group(1) != case:
        raise SystemExit("cell id must be b2-<case>[-<tag>] for this --case")
    if boundary != "alu" and m.group(2) != f"-{boundary.replace('_', '')}":
        raise SystemExit("a non-ALU boundary cell id must end in -<boundary without underscores>, e.g. -rfram")
    return lc.parse(["--host", host, "--case", fb.CASES[case], "--arm", "M2", "--cell", cell, "--boundary", boundary,
                     "--budget", str(fb.BUDGET), "--model-timeout", str(fc.FORMAL_MODEL_SECONDS),
                     "--max-c-rounds", "2", "--max-modular-goals", str(lc.MAX_H),
                     "--cells", str(cells or CELLS), "--server-area", AREA])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--host", required=True)
    p.add_argument("--case", required=True, choices=sorted(rp.TARGET_MAP))
    p.add_argument("--cell", required=True)
    p.add_argument("--boundary", default="alu", choices=("alu", "rf_ram"),
                   help="the job boundary used only by the M2 Q=H consumer (fallback, PROTOCOL.md section 5)")
    a = p.parse_args(argv)
    record = B2Cell(build_args(a.host, a.case, a.cell, boundary=a.boundary), rp.TARGET_MAP[a.case]).run()
    print(json.dumps({k: record.get(k) for k in ("cell", "case", "outcome", "pair", "b2", "wall", "audit_ok",
                                                  "audit_failures", "stop")}, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
