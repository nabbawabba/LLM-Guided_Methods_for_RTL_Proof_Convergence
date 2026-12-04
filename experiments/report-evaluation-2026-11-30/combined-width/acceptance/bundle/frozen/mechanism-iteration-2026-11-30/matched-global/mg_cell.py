#!/usr/bin/env python3
"""Prospective six-case serial BH/M2 reference cell (PROTOCOL.md), one case per invocation.

  python3 -B mechanism-iteration-2026-11-30/matched-global/mg_cell.py --host eda-3 --case jalr --cell mg-jalr

Reuse: the verified from-zero controller m2/b2_cell.B2Cell (-> role_pair.PairCell -> fresh_m2 -> fresh_bh -> frozen
launch_cell), with the m2-serv-return residual rule (ONE SST3 child batch) and gate fallback, rebound to the clean
stock pin 2def058 (worktrees/matched-global-2def058). Changes, all in this file and the two tool wrappers:
  1. source: --worktree/--commit/--peer/--server-area of this lane; every civ CLI runs unshimmed (`python3 -B -m`);
     the driving target is pinned natively (`start --driving-property`), replacing the caa0b0d runtime shim, which
     is a no-op on 2def058; stdin prefixes are empty; no admitfix (2def058 contains per-candidate containment).
  2. clock: learning mark t0 + 650 (RESERVE 250); final L = min(300, floor(remaining - 25)), skipped if < 30.
  3. one case session: the child H turn resumes the case's own session (C turns already do).
  4. symmetric H continuation at the first naturally pending eligible H: allowance A = min(300, floor((P - 20 n)/n))
     from the fork (P = seconds to the mark, n pending H), fixed for both branches; if A < 61 neither branch
     continues (identical shared final). BH: one direct proof of A s per pending H; M2: the stock natural Q=H loop per
     pending H inside its own A + 20 s window (a plain step needs 80 s left, a contract step 240 s, a C turn 270 s).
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
sys.path[:0] = [str(HERE / "tools"), str(LANE / "m2")]
import b2_cell as b2  # noqa: E402

rp, fb, lc, fc = b2.rp, b2.fb, b2.lc, b2.fc
AREA = "artifacts/mechanism-iteration-20261130/matched-global"
WORKTREE, COMMIT = "worktrees/matched-global-2def058", "2def058"
PEER = HERE / "peer-2def058"
CELLS = HERE / "cells"
CELL_ID = re.compile(r"mg-(add|xori|srai|bge|jalr|sw)")
TOOLS = dict(b2.TOOLS, **{n: HERE / "tools" / n for n in ("lcg.py", "bgf.py")})
MAP = {"b2_final.py": "bgf.py", "longc.py": "lcg.py", "pair_final.py": "bgf.py", "longh.py": "lcg.py"}
LEARNING_MARK, FINAL_RESERVE, FINAL_MIN = 650.0, 25.0, 30
CHILD_DEPTH = 3
H_OVERHEAD, H_MIN, H_MAX = 20.0, 61, 300                 # per H continuation: dispatch/load/return; beyond the 60 s
STEP_PLAIN, STEP_CONTRACT, C_TURN = 80.0, 240.0, 270.0   # M2 loop guards inside its window

# clock policy, process-local: the B2 mark and the final reserve/limit rule
b2.RESERVE = 900.0 - LEARNING_MARK
fb.SERVER_RESERVE = FINAL_RESERVE


def final_estimate(remaining, reserve=FINAL_RESERVE):
    if remaining is None or not math.isfinite(remaining):
        return None
    seconds = min(fb.MAX_FINAL, math.floor(remaining - reserve))
    return seconds if seconds >= FINAL_MIN else None


fb.final_estimate = final_estimate


def allowance(prefinal_left, n):
    """The one H-continuation allowance per pending H for both branches (None: neither continues)."""
    if n < 1 or prefinal_left is None:
        return None
    a = min(H_MAX, math.floor((prefinal_left - H_OVERHEAD * n) / n))
    return a if a >= H_MIN else None


class MGCell(b2.B2Cell):
    def __init__(self, args, case):
        self.case_short = case
        super().__init__(args, rp.TARGET_MAP[case])
        self.tools = PurePosixPath(args.fp) / AREA / "tools"
        self.case_session, self.h_allow, self.loop_end = None, None, None
        self.record["role_study"].update(
            policy="matched-global: first batch -> 60 s retry under its certified H -> ONE SST3 child batch; "
                   "symmetric BH/M2 continuation only on a naturally pending eligible H",
            learning_mark_seconds=LEARNING_MARK, final_rule="L = min(300, floor(remaining - 25)), skipped if < 30",
            child_sst_depth=CHILD_DEPTH, session="one case session (child H and C turns resume it)",
            h_continuation={"allowance": "min(300, floor((P - 20 n) / n)); skip both if < 61",
                            "m2_guards": {"plain_step": STEP_PLAIN, "contract_step": STEP_CONTRACT, "c_turn": C_TURN}},
            source={"worktree": WORKTREE, "commit": COMMIT, "driving": "native --driving-property"},
            protocol="mechanism-iteration-2026-11-30/matched-global/PROTOCOL.md")
        self.record["h_continuation"] = None

    # --- source and transport ----------------------------------------------------------------------
    def check_tools(self):
        saved = dict(fb.TOOLS)
        fb.TOOLS.clear()
        fb.TOOLS.update(TOOLS)
        try:
            fb.FreshCell.check_tools(self)
        finally:
            fb.TOOLS.clear()
            fb.TOOLS.update(saved)

    def civ(self, label, module, args, timeout):
        q = rp.shlex.quote
        rc, payload, err, _, end = self.remote(label, f"python3 -B -m {module} " + " ".join(q(str(a)) for a in args),
                                               timeout)
        return rc, payload, err, end

    def tool_call(self, label, args, timeout, tool="b2_final.py"):
        return rp.PairCell.tool_call(self, label, args, timeout, MAP.get(tool, tool))

    def audit_call(self, label, args, tool):
        return rp.PairCell.audit_call(self, label, args, MAP.get(tool, tool))

    def _unprefixed(self, call):
        saved = rp.shim.prefix
        rp.shim.prefix = lambda target: ""               # 2def058: the job pin is native; no runtime patch
        try:
            return call()
        finally:
            rp.shim.prefix = saved

    def helper_key(self, job, root, cid):
        return self._unprefixed(lambda: rp.PairCell.helper_key(self, job, root, cid))

    def primary_audit(self):
        return self._unprefixed(lambda: rp.PairCell.primary_audit(self))

    # --- stages: native pin, SST3 child, M2 loop guards ------------------------------------------------
    def stage(self, label, module, args, timeout, stage_dir=None):
        if label == "start":
            args = list(args) + ["--driving-property", self.target]
        elif label == "child-init":
            args = list(args) + ["--sst-depth", str(CHILD_DEPTH)]
        elif re.fullmatch(r"loop-init-.+", label):
            # the same dispatch condition as a BH long proof: a full A + 20 s window must fit before the mark
            if self.prefinal_left() < self.h_allow + H_OVERHEAD:
                self.loop_end = time.monotonic()           # its first step then stops at the guard
                self.record.setdefault("m2_guard_stops", []).append(
                    {"at": label, "note": "window A + 20 s does not fit before the mark (BH: guard_skipped)",
                     "left": self.prefinal_left(), "t": self.now()})
            else:
                self.loop_end = time.monotonic() + self.h_allow + H_OVERHEAD
        elif re.fullmatch(r"loop-.+-step[0-9]+", label):
            need = STEP_CONTRACT if "--response" in [str(a) for a in args] else STEP_PLAIN
            left = self.loop_left()
            if left < need:
                return self.guard_stop(label, need, left)
            out = super().stage(label, module, args, timeout, stage_dir)
            if (out or {}).get("status") == "awaiting_response" and self.loop_left() < C_TURN:
                self.record.setdefault("m2_guard_stops", []).append(
                    {"after": label, "need": C_TURN, "left": self.loop_left(), "t": self.now(),
                     "note": "contract turn + its step do not fit the loop window: CEGAR unaffordable"})
                return dict(out, status="guard_stop_before_c_turn")
            return out
        return super().stage(label, module, args, timeout, stage_dir)

    def loop_left(self):
        return min(self.loop_end - time.monotonic(), self.prefinal_left())

    def guard_stop(self, label, need, left):
        self.record.setdefault("m2_guard_stops", []).append({"before": label, "need": need, "left": left,
                                                              "t": self.now()})
        return {"status": "guard_stop", "stage": label}

    def model_turn(self, label, request_local, purpose, targets, iteration, new_session):
        if label == "h2":                                 # the child H turn resumes the case session
            self.session, new_session = self.case_session, False
        elif re.fullmatch(r"c[0-9]+-.+", label) and self.loop_end is not None:
            saved = self.a.model_timeout
            self.a.model_timeout = min(saved, max(self.a.min_model_seconds, self.loop_left() - STEP_CONTRACT))
            try:
                return super().model_turn(label, request_local, purpose, targets, iteration, new_session)
            finally:
                self.a.model_timeout = saved
        out = super().model_turn(label, request_local, purpose, targets, iteration, new_session)
        if label == "h":
            self.case_session = self.session
        return out

    # --- the fork ---------------------------------------------------------------------------------------
    def prefix_and_route(self):
        try:
            super().prefix_and_route()
        except lc.CellStop as stop:                        # F5 rule: a refused first-batch gate -> connected P fallback
            if stop.outcome != "stage_refused:gate" or self.fork is not None:
                raise
            self.record["b2"]["batch1_gate_refusal"] = {"stderr": (stop.details.get("stderr") or "")[-1500:],
                                                        "t": self.now()}
            self.parent_set = []
            self.shared([], "fallback_after_first_batch_gate_refusal")

    def paired(self, run, eligible, common, pending):
        left = self.prefinal_left()
        self.h_allow = allowance(left, len(pending))
        self.record["h_continuation"] = {"run": run, "pending": list(pending), "prefinal_left": left,
                                         "allowance": self.h_allow, "decision_t": self.now()}
        if self.h_allow is None:                           # neither branch can extend beyond the 60 s proof
            base = list(self.parent_set) if run == "child" else []
            self.record["h_continuation"]["outcome"] = "both_skipped_window_not_beyond_60s"
            return self.shared(base + list(common), f"h_window_not_beyond_60s:{run}")
        return super().paired(run, eligible, common, pending)

    def bh_long(self, run, eligible, common, pending, base):
        b, proved = self.record["branches"]["bh"], []
        b["long_runs"] = {}
        for cid in pending:
            row = b["long_runs"][cid] = {"run": run, "seconds": self.h_allow, "decision_t": self.now()}
            if self.prefinal_left() < self.h_allow + H_OVERHEAD:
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

    def m2_modular(self, run, eligible, common, base):
        try:
            return super().m2_modular(run, eligible, common, base)
        finally:
            self.loop_end = None


def build_args(host, case, cell, cells=None):
    m = CELL_ID.fullmatch(cell)
    if not m or m.group(1) != case:
        raise SystemExit("cell id must be mg-<case>")
    return lc.parse(["--host", host, "--case", fb.CASES[case], "--arm", "M2", "--cell", cell, "--boundary", "alu",
                     "--budget", str(fb.BUDGET), "--model-timeout", str(fc.FORMAL_MODEL_SECONDS),
                     "--max-c-rounds", "2", "--max-modular-goals", str(lc.MAX_H), "--cells", str(cells or CELLS),
                     "--server-area", AREA, "--worktree", WORKTREE, "--commit", COMMIT, "--peer", str(PEER)])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--host", required=True)
    p.add_argument("--case", required=True, choices=sorted(rp.TARGET_MAP))
    p.add_argument("--cell", required=True)
    a = p.parse_args(argv)
    record = MGCell(build_args(a.host, a.case, a.cell), a.case).run()
    print(json.dumps({k: record.get(k) for k in ("cell", "case", "outcome", "pair", "b2", "h_continuation", "wall",
                                                  "audit_ok", "audit_failures", "stop")}, indent=2, sort_keys=True,
                     default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
