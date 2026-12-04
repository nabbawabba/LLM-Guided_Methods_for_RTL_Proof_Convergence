#!/usr/bin/env python3
"""fresh-companion cell (PROTOCOL.md): the QB matched BH/M2 cell with two generic options, one case per invocation.

  python3 -B mechanism-iteration-2026-11-30/fresh-companion/cf_cell.py --host eda-3 --case xori --cell fc-xori-1

Base: native-budget/mg_cell_qb.QBCell (frozen MGCell + the phase-bound first Q=H limit), rebound to the clean unified
main 57128e7 (worktrees/fresh-companion-57128e7). Old modes (MGCell, QBCell) are unchanged; everything below is
this class and its two tool wrappers.

1. Remaining-target selection (stock priority). The job is started WITHOUT a driving pin, so the native
   default order (RD before PC) selects the SST target: the lead while it is pending, the companion once the lead is
   proved. The controller follows the same rule ONCE: if the lead is proved at P0, or at the one ordinary retry
   while its companion is genuinely pending there and the child-batch guard (200 s) fits, the cell's target becomes
   the companion and the same single child SST/turn is spent on it. A still-pending lead keeps the existing choice.
   No extra batch, turn or time. The switch is recorded in the cell and in <server cell>/target-switch.json
   (noclobber), which the tool wrappers read to check root and child witnesses against their own targets.
2. One timed grant per pending H, shared by both routes. At the fork (virtual F) with allowance A and n pending
   H, grant i ends at F + (i + 1)(A + 20). Its first native H query (BH direct, M2 first Q=H consumer, both at A)
   is dispatched only while at least A s of the grant remain; verified setup is debited once, from the 20 s.
   Later M2 steps and C turns keep the existing guards inside the same grant end. Nothing extends the grant,
   the 650 s mark or the final reserve.
"""

import argparse
import json
import math
from pathlib import Path, PurePosixPath
import re
import sys
import time

HERE = Path(__file__).resolve().parent
LANE = HERE.parent
sys.dont_write_bytecode = True
sys.path[:0] = [str(LANE / "matched-global" / "native-budget"), str(LANE / "matched-global")]
import mg_cell_qb as qb  # noqa: E402

mg = qb.mg
b2, rp, fb, lc = mg.b2, mg.rp, mg.fb, mg.lc
AREA = "artifacts/mechanism-iteration-20261130/fresh-companion"
WORKTREE, COMMIT = "worktrees/fresh-companion-57128e7", "57128e7"
PEER = HERE / "peer-57128e7"
CELLS = HERE / "cells"
CELL_ID = re.compile(r"fc-(xori|srai)-[0-9]+")
TOOLS = dict(b2.TOOLS, **{n: HERE / "tools" / n for n in ("lcgc.py", "bgfc.py")})
MAP = {"b2_final.py": "bgfc.py", "longc.py": "lcgc.py", "pair_final.py": "bgfc.py", "longh.py": "lcgc.py"}
COMPANION = {"rd": "pc", "pc": "rd"}
SWITCH_FILE = "target-switch.json"
CHILD_NEED = b2.GUARD["child_setup"] + b2.GUARD["child_model_min"] + b2.GUARD["child_after_model"]   # 200 s


def grant_end(fork, allowance, index):
    """Virtual end of the grant of the index-th pending H (gate order)."""
    return fork + (index + 1) * (allowance + mg.H_OVERHEAD)


def switch_decision(lead, outcomes):
    """The companion to switch to, or None: lead proved and its companion genuinely pending."""
    other = COMPANION[lead]
    if str(outcomes.get(lead) or "").startswith("proved") and outcomes.get(other) == "pending":
        return other
    return None


class CFCell(qb.QBCell):
    def __init__(self, args, case):
        super().__init__(args, case)
        self.tools = PurePosixPath(args.fp) / AREA / "tools"
        self.lead, self.switch, self.pending_order = self.target, None, []
        self.record["companion"] = {"lead": self.target, "switch": None, "decisions": []}
        self.record["grants"] = []
        self.record["role_study"].update(
            protocol="mechanism-iteration-2026-11-30/fresh-companion/PROTOCOL.md",
            source={"worktree": WORKTREE, "commit": COMMIT, "driving": "stock default order (no job pin)"},
            companion="lead proved at P0 or at the one retry, companion pending, child guard fits: the single child "
                      "batch drives the companion (once)",
            grant="grant i ends at F + (i+1)(A+20); a first native H query needs >= A s left (both routes)")

    # --- tools (own area, pin and wrappers) -------------------------------------------------------------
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

    # --- remaining-target selection ---------------------------------------------------------------------
    def decide(self, at, outcomes):
        row = {"at": at, "t": self.now(), "target_before": self.target, "outcomes": dict(outcomes)}
        self.record["companion"]["decisions"].append(row)
        to = None if self.switch else switch_decision(self.target, outcomes)
        if to is None:
            row["decision"] = "keep" if not self.switch else "keep (already switched once)"
            return
        if at == "retry" and not self.fits(CHILD_NEED):
            row.update(decision="skip: child guard does not fit", prefinal_left=self.prefinal_left())
            return
        self.switch = {"at": at, "from": self.target, "to": to, "t": self.now()}
        row["decision"] = f"switch {self.target}->{to}"
        self.record["companion"]["switch"] = dict(self.switch)
        q = rp.shlex.quote
        self.ssh("target-switch", f"set -o noclobber; printf '%s\\n' {q(json.dumps(self.switch, sort_keys=True))} "
                                  f"> {q(str(self.r / SWITCH_FILE))}")
        self.target = to
        self.save()

    def short_retry(self):
        out = super().short_retry()
        if out is not None:
            self.decide("retry", out.get("targets") or {})
        return out

    # --- stages -------------------------------------------------------------------------------------------
    def stage(self, label, module, args, timeout, stage_dir=None):
        if label == "start":                               # stock driving order: no job pin
            return b2.B2Cell.stage(self, label, module, args, timeout, stage_dir)
        if label == "p0":
            out = super().stage(label, module, args, timeout, stage_dir)
            self.decide("p0", {t: (r or {}).get("outcome") for t, r in ((out or {}).get("targets") or {}).items()})
            return out
        m = re.fullmatch(r"loop-init-(.+)", label)
        if m:
            index = self.pending_order.index(m.group(1))
            self.loop_end = self.t0 + grant_end(self.fork, self.h_allow, index)
            self.grant_row(m.group(1), "m2", index)
            return b2.B2Cell.stage(self, label, module, list(args) + ["--goal-query-seconds", str(self.h_allow)],
                                   timeout, stage_dir)
        m = re.fullmatch(r"loop-.+-step([0-9]+)", label)
        if m:
            contract = "--response" in [str(a) for a in args]
            need = mg.STEP_CONTRACT if contract else (self.h_allow if m.group(1) == "1" else mg.STEP_PLAIN)
            left = self.loop_left()
            if m.group(1) == "1" and not contract:
                self.record["grants"][-1].update(first_query_left=left, first_query_need=need,
                                                  first_query_dispatched=left >= need)
            if left < need:
                return self.guard_stop(label, need, left)
            out = b2.B2Cell.stage(self, label, module, args, timeout, stage_dir)
            if (out or {}).get("status") == "awaiting_response" and self.loop_left() < mg.C_TURN:
                self.record.setdefault("m2_guard_stops", []).append(
                    {"after": label, "need": mg.C_TURN, "left": self.loop_left(), "t": self.now(),
                     "note": "contract turn + its step do not fit the grant: CEGAR unaffordable"})
                return dict(out, status="guard_stop_before_c_turn")
            return out
        return super().stage(label, module, args, timeout, stage_dir)

    # --- one grant per pending H, both routes -----------------------------------------------------------
    def grant_row(self, cid, route, index):
        end = grant_end(self.fork, self.h_allow, index)
        row = {"route": route, "candidate": cid, "index": index, "allowance": self.h_allow, "fork_t": self.fork,
               "grant_end_t": end, "at_t": self.now(), "left_at_entry": end - self.now()}
        self.record["grants"].append(row)
        return row

    def paired(self, run, eligible, common, pending):
        self.pending_order = list(pending)
        return super().paired(run, eligible, common, pending)

    def bh_long(self, run, eligible, common, pending, base):
        b, proved = self.record["branches"]["bh"], []
        b["long_runs"] = {}
        for index, cid in enumerate(pending):
            grant = self.grant_row(cid, "bh", index)
            row = b["long_runs"][cid] = {"run": run, "seconds": self.h_allow, "decision_t": self.now()}
            left = self.t0 + grant["grant_end_t"] - time.monotonic()
            grant.update(first_query_left=left, first_query_need=self.h_allow, first_query_dispatched=left >= self.h_allow)
            if left < self.h_allow:
                row["status"] = "guard_skipped"
                continue
            rc, payload, started, end = self.tool_call(
                f"bh-long-{run}-{cid}", ["run", "--ws", self.fp, "--case", self.case_key, "--server-cell", self.r,
                                         "--driving", self.target, "--run", run, "--candidate", cid,
                                         "--seconds", self.h_allow], self.a.native_ssh_timeout, tool="longc.py")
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


def build_args(host, case, cell, cells=None):
    m = CELL_ID.fullmatch(cell)
    if not m or m.group(1) != case:
        raise SystemExit("cell id must be fc-<xori|srai>-<n>")
    a = mg.build_args(host, case, f"mg-{case}", str(cells or CELLS))
    a.cell, a.worktree, a.commit, a.peer, a.server_area = cell, WORKTREE, COMMIT, str(PEER), AREA
    return a


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--host", required=True)
    p.add_argument("--case", required=True, choices=("xori", "srai"))
    p.add_argument("--cell", required=True)
    a = p.parse_args(argv)
    record = CFCell(build_args(a.host, a.case, a.cell), a.case).run()
    print(json.dumps({k: record.get(k) for k in ("cell", "case", "outcome", "pair", "b2", "companion", "grants",
                                                  "h_continuation", "wall", "audit_ok", "audit_failures", "stop")},
                     indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
