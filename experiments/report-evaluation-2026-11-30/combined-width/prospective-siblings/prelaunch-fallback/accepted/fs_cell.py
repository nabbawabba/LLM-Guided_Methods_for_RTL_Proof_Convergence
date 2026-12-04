#!/usr/bin/env python3
"""fresh-sibling cell (DESIGN.md): the mt-srai-mix-1 fresh pair with certified siblings as premises on both routes.

  python3 -B report-evaluation-2026-11-30/fresh-sibling/fs_cell.py plan-check
  python3 -B report-evaluation-2026-11-30/fresh-sibling/fs_cell.py tools
  python3 -B report-evaluation-2026-11-30/fresh-sibling/fs_cell.py run --cell fs-srai-1 --host eda-1

Base, imported UNCHANGED: mixed-target mt_cell.MTCell, arm `mix` (least-served child, fixed two learning turns),
-> fresh-companion CFCell -> QBCell -> MGCell -> B2Cell, on the deployed pin of mixed-target/tools/deploy.json
(57128e7 + least-served child, d5e95b2, worktrees/mixed-target-child). The whole fresh prefix, the actual tool-free
Opus 5.5 case session, the 900 s clock, 650 s mark, allowance A, one timed grant per pending H, the shared BH/M2
prefix, every no-fork path, the stock fallback final and every audit are that code. Process-local changes, all here:
  * own area artifacts/report-evaluation-20261130/fresh-sibling, cells fs-<srai|sw>-1, wrappers lcfs/bgfs, prem.py;
  * at the fork (before the branches, charged to both): `prem.py select` derives the admissible certified premises S
    once. S non-empty: each pending H goes to `prem.py bh` (BH) and `prem.py m2` (M2) at the SAME cap A under the
    SAME S, each inside its grant; a branch with conditionally certified H runs `prem.py final` (S + those H),
    otherwise the stock final on S. S empty or select refused: the stock routes, unchanged (labelled, no reroll).
  * finalize: post-budget re-audit of every premise proof and conditional final (zero Jasper).
"""
import argparse
import json
from pathlib import Path
import re
import sys
import time

HERE = Path(__file__).resolve().parent
RE = HERE.parent
SERVER = HERE / "tools"
sys.dont_write_bytecode = True
sys.path[:0] = [str(RE / "mixed-target"), str(SERVER)]
import mt_cell as mt  # noqa: E402
import fs_pure as fsp  # noqa: E402

cf, mg, b2, rp, fb, lc = mt.cf, mt.mg, mt.b2, mt.rp, mt.fb, mt.lc
fc = rp.fc
AREA = "artifacts/report-evaluation-20261130/fresh-sibling"
CELLS = HERE / "cells"
COHORT = {"fs-srai-1": "srai", "fs-sw-1": "sw"}           # one fresh cell per case, fixed now; never rerolled
CELL_ID = re.compile(r"fs-(srai|sw)-1")
LEAD = "rd"                                                # the native default order's lead (unpinned start)
TOOLS = dict(mt.TOOLS, **{n: SERVER / n for n in ("lcfs.py", "bgfs.py", "prem.py", "fs_pure.py")})
MAP = {"b2_final.py": "bgfs.py", "longc.py": "lcfs.py", "pair_final.py": "bgfs.py", "longh.py": "lcfs.py"}

# v2 (combined-width/prospective-siblings/prelaunch-fallback): a refused conditional final is replaced by the stock
# final on S only when the server FinalSolve report itself proves the refusal happened before the prove limit was set
# and before any Jasper launch (launched exactly False, no native call, no limit, no prelaunch_validation_seconds,
# unchanged originals, clean unchanged source) AND at the conditional-certificate boundary. prem.py raises
# "conditional" (a conditional certificate does not re-derive), "premises" (premises.json does not re-derive) and
# "m2" (the retained cut query does not re-derive) only there. "exception" qualifies only when a conditional input
# that prem.py reads without its own refusal is positively observed absent. Everything else (transport, uncertain or
# post-launch refusal, existing output, setup or identity, no_room, malformed report) refuses cleanly. Fault-driven
# fallbacks carry a distinct label, so the prospective-siblings validator still reports them as technical faults.
PRELAUNCH_FALLBACK = {"conditional": "stock final on S",
                      "premises": "stock final on S (prelaunch revalidation fault)",
                      "m2": "stock final on S (prelaunch revalidation fault)"}
FAULT_FALLBACK = PRELAUNCH_FALLBACK["premises"]
CONFIRM_WHERE = "exception"


def prelaunch_refusal(rc, payload):
    """The refusal `where` of a conditional final proven to stop before its limit and launch, else None."""
    if rc != 2 or not isinstance(payload, dict) or payload.get("status") != "refused":
        return None
    refusal, timing = payload.get("refusal"), payload.get("timing")
    imm, src, after = payload.get("immutability"), payload.get("source"), payload.get("source_after")
    if (payload.get("launched") is not False or payload.get("native") is not None
            or payload.get("prove_limit_seconds") is not None
            or not isinstance(timing, dict) or "prelaunch_validation_seconds" in timing
            or not isinstance(refusal, dict) or not isinstance(imm, dict) or imm.get("unchanged") is not True
            or not isinstance(src, dict) or not isinstance(after, dict) or after.get("clean") is not True
            or not src.get("head") or after.get("head") != src.get("head")):
        return None
    where = refusal.get("where")
    return where if where in PRELAUNCH_FALLBACK or where == CONFIRM_WHERE else None


def conditional_inputs_absent(cell, name):
    """{path: present|absent} for the conditional inputs prem.py reads without its own refusal (premises.json, and for
    M2 its pointer files), from one clean shell answer; None when the answer is not clean (transport, rc, shape)."""
    q = rp.shlex.quote
    paths = [str(cell.r / "premises.json")]
    if name == "m2":
        paths += [str(cell.r / f"sib-m2-{cell.run_kind}-{c}.json") for c in cell.cond["m2"]]
    shell = "; ".join(f"if [ -e {q(p)} ]; then echo present; else echo absent; fi" for p in paths)
    try:
        proc = cell.ssh(f"cfinal-inputs-{name}", shell, timeout=60, check=False)[0]
    except lc.CellStop:
        return None
    lines = proc.stdout.decode(errors="replace").split()
    if proc.returncode != 0 or len(lines) != len(paths) or not set(lines) <= {"present", "absent"}:
        return None
    return dict(zip(paths, lines))


def build_args(host, cell):
    if not CELL_ID.fullmatch(cell) or cell not in COHORT:
        raise SystemExit(f"cell id must be one of {sorted(COHORT)}")
    case = COHORT[cell]
    d = mt.deployment()
    a = mg.build_args(host, case, f"mg-{case}", str(CELLS))
    a.cell, a.worktree, a.commit, a.peer, a.server_area = cell, d["worktree"], d["commit"], d["peer"], AREA
    return a


class FSCell(mt.MTCell):
    def __init__(self, args, case):
        super().__init__(args, case, "mix")
        self.tools = mg.PurePosixPath(args.fp) / AREA / "tools"
        # mt-srai-mix-1 policy for both cases: the unpinned job follows the native default order (RD lead), and the
        # existing once-only CFCell rule moves the cell to PC when RD is proved at P0 (every prior SW draw). TARGET_MAP's
        # SW driver (PC) would contradict the unpinned native witness whenever RD is still pending at P0.
        self.target = self.lead = LEAD
        self.record["companion"]["lead"] = LEAD
        self.sibling, self.treat, self.cond = {"status": None}, False, {"bh": [], "m2": []}
        self.record["sibling"] = self.sibling
        self.record["role_study"].update(
            protocol="report-evaluation-2026-11-30/fresh-sibling/DESIGN.md",
            sibling="certified siblings available at the decision as premises of every naturally pending H, on BOTH "
                    "routes at the same cap A; conditional final only after re-derivation; else stock routes")

    # --- tools --------------------------------------------------------------------------------------------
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
        return rp.PairCell.tool_call(self, label, args, timeout, MAP.get(tool, tool))

    def audit_call(self, label, args, tool):
        return rp.PairCell.audit_call(self, label, args, MAP.get(tool, tool))

    # --- the decision: premises, once, before the branches -------------------------------------------------
    def s_ids(self, run, eligible, common):
        base = list(self.parent_set) if run == "child" else []
        return base + [c for c in eligible if c in common]

    def paired(self, run, eligible, common, pending):
        self.run_kind = run
        s = self.s_ids(run, eligible, common)
        self.sibling.update(run=run, pending=list(pending), s_certified=s, decision_t=self.now())
        if not s:
            self.sibling.update(status="no_certified_sibling", note="stock routes")
        else:
            args = (["select"] + self.branch_args("bh", s, []) + ["--run", run]
                    + [x for c in pending for x in ("--candidate", c)])
            try:
                rc, payload, started, end = self.tool_call("premises", args, self.a.native_ssh_timeout, tool="prem.py")
            except lc.CellStop as stop:
                rc, payload, started, end = None, {"status": stop.outcome}, None, None
            payload = payload or {}
            self.sibling.update(rc=rc, status=payload.get("status"), refusal=payload.get("refusal"),
                                admissible=payload.get("admissible"), excluded=payload.get("excluded"),
                                select_wall=None if end is None else end - started)
            self.treat = rc == 0 and payload.get("status") == "selected" and bool(payload.get("admissible"))
        self.sibling["treated"] = self.treat
        self.save()
        return super().paired(run, eligible, common, pending)

    # --- BH: direct H under the premises, inside each grant -----------------------------------------------
    def bh_long(self, run, eligible, common, pending, base):
        if not self.treat:
            return super().bh_long(run, eligible, common, pending, base)
        b = self.record["branches"]["bh"]
        b["premise_runs"] = {}
        for index, cid in enumerate(pending):
            grant = self.grant_row(cid, "bh", index)
            row = b["premise_runs"][cid] = {"run": run, "seconds": self.h_allow, "decision_t": self.now()}
            left = self.t0 + grant["grant_end_t"] - time.monotonic()
            grant.update(first_query_left=left, first_query_need=self.h_allow, first_query_dispatched=left >= self.h_allow)
            if left < self.h_allow:
                row["status"] = "guard_skipped"
                continue
            rc, payload, started, end = self.tool_call(
                f"sib-bh-{run}-{cid}", ["bh"] + self.branch_args("bh", self.s_ids(run, eligible, common), [])
                + ["--run", run, "--candidate", cid, "--seconds", self.h_allow], self.a.native_ssh_timeout, tool="prem.py")
            payload = payload or {}
            row.update(rc=rc, status=payload.get("status"), verdict=payload.get("verdict"), refusal=payload.get("refusal"),
                       run_id=payload.get("run_id"), native=payload.get("native"), problems=payload.get("problems"),
                       dispatch_t=started - self.t0, end_t=end - self.t0)
            if rc == 0 and row["status"] == "completed" and row["verdict"] == "proved_under_premises":
                self.cond["bh"].append(cid)
            self.save()
        b["conditional"] = list(self.cond["bh"])
        return self.s_ids(run, eligible, common), []

    # --- M2: cut Q=H under the premises, inside each grant ------------------------------------------------
    def m2_modular(self, run, eligible, common, base):
        if not self.treat:
            return super().m2_modular(run, eligible, common, base)
        b = self.record["branches"]["m2"]
        b["premise_runs"] = {}
        for index, cid in enumerate(self.pending_order):
            grant = self.grant_row(cid, "m2", index)
            row = b["premise_runs"][cid] = {"run": run, "seconds": self.h_allow, "decision_t": self.now()}
            left = self.t0 + grant["grant_end_t"] - time.monotonic()
            grant.update(first_query_left=left, first_query_need=self.h_allow, first_query_dispatched=left >= self.h_allow)
            if left < self.h_allow:
                row["status"] = "guard_skipped"
                continue
            rc, payload, started, end = self.tool_call(
                f"sib-m2-{run}-{cid}", ["m2"] + self.branch_args("m2", self.s_ids(run, eligible, common), [])
                + ["--run", run, "--candidate", cid, "--seconds", self.h_allow], self.a.native_ssh_timeout, tool="prem.py")
            payload = payload or {}
            row.update(rc=rc, status=payload.get("status"), verdict=payload.get("verdict"), refusal=payload.get("refusal"),
                       run_id=payload.get("run_id"), native=payload.get("native"), problems=payload.get("problems"),
                       phase=payload.get("phase"), dispatch_t=started - self.t0, end_t=end - self.t0)
            if rc == 0 and row["status"] == "completed" and row["verdict"] == "proved_cut_under_premises":
                self.cond["m2"].append(cid)
            self.save()
        b["conditional"] = list(self.cond["m2"])
        return self.s_ids(run, eligible, common), []

    # --- finals: conditional (S + conditionally certified H) or the stock final on S ----------------------
    def branch_final(self, name, chosen, extra):
        if name not in ("bh", "m2") or not self.cond.get(name):
            return super().branch_final(name, chosen, extra)
        b = self.record["branches"][name]
        if "cfinal" in b:                                        # v2: one conditional final per branch, never re-sent
            b["cfinal"].setdefault("duplicate_invocations", []).append(self.now())
            self.save()
            return
        fin = b["cfinal"] = {"status": None, "launched": False, "expected": list(chosen), "candidates": list(self.cond[name]),
                             "decision_t": self.now()}
        b["final"] = {"status": "replaced_by_conditional_final", "launched": False}
        left = self.remaining()
        fin.update(remaining_at_decision=left, local_limit_estimate=fb.final_estimate(left))
        if fin["local_limit_estimate"] is None:
            fin.update(status="insufficient_time")
            return
        args = (["final"] + self.branch_args(name, chosen, []) + ["--run", self.run_kind]
                + [x for c in self.cond[name] for x in ("--candidate", c)]
                + ["--remaining", f"{self.remaining():.3f}", "--reserve", str(fb.SERVER_RESERVE)])
        fin["args"] = [str(x) for x in args[1:]]
        fin["launched"] = None                                   # v2: unknown until the server answers
        self.save()
        try:
            rc, payload, started, end = self.tool_call(f"cfinal-{name}", args, self.a.native_ssh_timeout, tool="prem.py")
        except lc.CellStop as stop:
            fin.update(status=stop.outcome)                      # v2: launch uncertain; never a fallback
            return
        raw, payload = payload, (payload if isinstance(payload, dict) else {})
        launched = payload.get("launched")
        fin.update(rc=rc, server_status=payload.get("status"), refusal=payload.get("refusal"),
                   server_launched=launched, launched=launched if isinstance(launched, bool) else None,
                   prove_limit_seconds=payload.get("prove_limit_seconds"), dispatch_t=started - self.t0,
                   end_t=end - self.t0, within_budget=end <= self.deadline, native=payload.get("native"),
                   conditional=payload.get("conditional"), roster=(payload.get("original") or {}).get("certificates"))
        if payload.get("status") != "completed" or rc != 0:
            if payload.get("status") == "no_room" and launched is False:
                fin.update(status="insufficient_time", reason="server: no room after validation")
                return
            fin["status"] = "refused"
            where = prelaunch_refusal(rc, raw)
            label = PRELAUNCH_FALLBACK.get(where)
            if where == CONFIRM_WHERE:
                seen = None if fb.final_estimate(self.remaining()) is None else conditional_inputs_absent(self, name)
                fin["conditional_inputs"] = seen
                label = FAULT_FALLBACK if seen and "absent" in seen.values() else None
            fin.update(prelaunch_where=where, fallback=label)
            if label is None or b["final"] != {"status": "replaced_by_conditional_final", "launched": False}:
                fin["fallback"] = None
                self.save()
                return
            self.save()
            return super().branch_final(name, chosen, [])        # once, on S only; the stock tool revalidates S
        fin.update(status="completed", launched=True)
        for t, row in sorted((payload.get("targets") or {}).items()):
            b["observations"].append({"target": t, "stage": f"cfinal-{name}", "outcome": row.get("outcome"),
                                      "completed_t": end - self.t0, "within_budget": end <= self.deadline,
                                      "run_id": (payload.get("native") or {}).get("run_id"),
                                      "native_time": [row.get("time")], "validated": None})
        b["targets"] = fc.credit(self.record["observations"] + b["observations"])

    # --- after every budget (outside all clocks) ---------------------------------------------------------
    def finalize(self):
        super().finalize()
        if self.t0_shared is None:
            return
        run = getattr(self, "run_kind", None)
        for name in ("bh", "m2"):
            b = self.record["branches"].get(name) or {}
            for cid, row in (b.get("premise_runs") or {}).items():
                if row.get("status") in ("completed",):
                    rc, got = self.audit_call(f"sib-{name}-audit-{cid}", [f"{name}-audit"] + self.branch_args(
                        name, self.sibling.get("s_certified") or [], []) + ["--run", row["run"], "--candidate", cid],
                        "prem.py")
                    row.update(audit_status=(got or {}).get("status"), audit_verdict=(got or {}).get("verdict"))
            fin = b.get("cfinal") or {}
            if fin.get("launched") is not False and fin.get("args"):     # v2: an uncertain launch is audited too
                rc, got = self.audit_call(f"cfinal-{name}-audit", ["final-audit"] + fin["args"], "prem.py")
                got = got or {}
                ok = rc == 0 and got.get("status") == "audit_ok" and self.record.get("audit_ok") \
                    and (got.get("native") or {}).get("run_id") == (fin.get("native") or {}).get("run_id")
                fin.update(audit_ok=ok, audit_status=got.get("status"))
                for o in b.get("observations") or []:
                    if o["stage"] == f"cfinal-{name}":
                        again = (got.get("targets") or {}).get(o["target"]) or {}
                        o["validated"] = ok and again.get("outcome") == o["outcome"]
                        o["rederived_native_time"] = [again.get("time")]
            if b:
                b["targets"] = fc.credit(self.record["observations"] + (b.get("observations") or []))
                b["credited"] = {t: {"stage": r.get("stage"), "t": r.get("first_defensible_t")}
                                 for t, r in b["targets"].items() if r.get("credited")}
                b["full_case_credited"] = set(b["targets"]) == {"rd", "pc"} and all(
                    r.get("credited") for r in b["targets"].values())
        if self.treat:
            att = {}
            for cid in self.sibling.get("pending") or []:
                proved = {n: ((self.record["branches"].get(n) or {}).get("premise_runs") or {}).get(cid, {}).get(
                    "audit_verdict") for n in ("bh", "m2")}
                att[cid] = fsp.attribution(None if proved["bh"] is None else proved["bh"] == "proved_under_premises",
                                           None if proved["m2"] is None else proved["m2"] == "proved_cut_under_premises")
            self.sibling["attribution"] = att
        arms = {a: "shared" if "shared" in self.record["branches"] else a for a in ("bh", "m2")}
        self.record["pair"]["arms"] = {a: {"branch": s, **{k: (self.record["branches"].get(s) or {}).get(k)
                                                            for k in ("credited", "full_case_credited")}}
                                       for a, s in arms.items()}
        self.save()


def plan_check():
    d = mt.deployment()
    a = build_args("eda-x", "fs-srai-1")
    out = {"deploy": d, "cohort": {c: {"case": k, "driver_map": rp.TARGET_MAP.get(k), "case_id": fb.CASES.get(k)}
                                   for c, k in COHORT.items()},
           "clock": {"budget": fb.BUDGET, "learning_mark": mg.LEARNING_MARK, "final_reserve": fb.SERVER_RESERVE},
           "args": {k: getattr(a, k, None) for k in ("case", "arm", "cell", "boundary", "budget", "model_timeout",
                                                     "server_area", "worktree", "commit", "peer")},
           "tools": {n: lc.sha256_file(p) for n, p in sorted(TOOLS.items())}}
    out["ok"] = (out["clock"] == {"budget": 900.0, "learning_mark": 650.0, "final_reserve": 25.0}
                 and all(v["case_id"] for v in out["cohort"].values()))
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan-check")
    sub.add_parser("tools")
    r = sub.add_parser("run")
    r.add_argument("--cell", required=True, choices=sorted(COHORT))
    r.add_argument("--host", required=True)
    a = p.parse_args(argv)
    if a.cmd == "plan-check":
        out = plan_check()
        print(json.dumps(out, indent=1, sort_keys=True, default=str))
        return 0 if out["ok"] else 2
    if a.cmd == "tools":
        print("\n".join(f"{n}\t{p}" for n, p in sorted(TOOLS.items())))
        return 0
    record = FSCell(build_args(a.host, a.cell), COHORT[a.cell]).run()
    print(json.dumps({k: record.get(k) for k in ("cell", "case", "outcome", "pair", "sibling", "grants", "wall",
                                                  "audit_ok", "stop")}, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
