#!/usr/bin/env python3
"""matched-global cell with the phase-bound first Q=H limit (REPLICATION-PLAN.md; NOT run before review).

MGCell (../mg_cell.py, unchanged) on the feature pin feat/q-native-budget aaf5eb6, with one change to the M2 branch:
the natural Q=H loop is initialized with `--goal-query-seconds A`, the branch allowance already given to BH's direct
proof, so the first abstract consumer runs natively at A (watchdog A + 90). Its step therefore needs A + 20 s of the
A + 20 s window. Any C round afterwards gets only what is left of that same window (the existing guards: contract
step 240 s, C turn 270 s); nothing extends the window.
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent))
import mg_cell as mg  # noqa: E402

lc, rp, fb = mg.lc, mg.rp, mg.fb
WORKTREE, COMMIT = "worktrees/q-native-budget", "aaf5eb6"
AREA = mg.AREA + "/native-budget"
PEER = HERE / "peer-aaf5eb6"
CELL_ID = re.compile(r"qb-(add|xori|srai|bge|jalr|sw)-[0-9]+")
TOOLS = dict(mg.b2.TOOLS, **{n: HERE / "tools" / n for n in ("lcgq.py", "bgfq.py")})
MAP = {"b2_final.py": "bgfq.py", "longc.py": "lcgq.py", "pair_final.py": "bgfq.py", "longh.py": "lcgq.py"}


class QBCell(mg.MGCell):
    def __init__(self, args, case):
        super().__init__(args, case)
        self.tools = mg.PurePosixPath(args.fp) / AREA / "tools"
        self.record["role_study"].update(
            protocol="mechanism-iteration-2026-11-30/matched-global/native-budget/REPLICATION-PLAN.md (+ AMENDMENT)",
            source={"worktree": WORKTREE, "commit": COMMIT, "driving": "native --driving-property"},
            m2_first_query="serv_bc_loop init --goal-query-seconds A (phase-bound native limit A, watchdog A + 90)")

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

    def stage(self, label, module, args, timeout, stage_dir=None):
        if re.fullmatch(r"loop-init-.+", label):
            args = list(args) + ["--goal-query-seconds", str(self.h_allow)]
        elif re.fullmatch(r"loop-.+-step1", label) and "--response" not in [str(a) for a in args]:
            if self.loop_left() < self.h_allow + mg.H_OVERHEAD - 1.0:   # the first query needs its whole window
                return self.guard_stop(label, self.h_allow + mg.H_OVERHEAD, self.loop_left())
        return super().stage(label, module, args, timeout, stage_dir)


def build_args(host, case, cell, cells=None):
    m = CELL_ID.fullmatch(cell)
    if not m or m.group(1) != case:
        raise SystemExit("cell id must be qb-<case>-<n>")
    a = mg.build_args(host, case, f"mg-{case}", cells or str(HERE / "cells"))
    a.cell, a.worktree, a.commit, a.peer = cell, WORKTREE, COMMIT, str(PEER)
    a.server_area = AREA
    return a


def main(argv=None):
    import argparse, json
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--host", required=True)
    p.add_argument("--case", required=True, choices=("sw", "bge"))
    p.add_argument("--cell", required=True)
    a = p.parse_args(argv)
    record = QBCell(build_args(a.host, a.case, a.cell), a.case).run()
    print(json.dumps({k: record.get(k) for k in ("cell", "case", "outcome", "pair", "b2", "h_continuation", "wall",
                                                  "audit_ok", "audit_failures", "stop")}, indent=2, sort_keys=True,
                     default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
