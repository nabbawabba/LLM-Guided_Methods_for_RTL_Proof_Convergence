#!/usr/bin/env python3
"""mixed-target cell (PROTOCOL.md): ordinary vs least-served second turn, independent from-zero cells.

  python3 -B report-evaluation-2026-11-30/mixed-target/mt_cell.py --host eda-1 --case xori --arm ord --cell mt-xori-ord-1
  python3 -B report-evaluation-2026-11-30/mixed-target/mt_cell.py --host eda-1 --case xori --arm mix --cell mt-xori-mix-1

Base: fresh-companion cf_cell.CFCell, unchanged (stock unpinned start, first batch on the native default target,
60 s retry, ONE SST3 child batch resuming the case session, one timed grant per pending H shared by BH and M2,
connected final on RD + PC), rebound to the deployed pin = 57128e7 + apply_mixed_target.py (tools/deploy.json).

  arm ord  exactly CFCell: the child batch drives the native default target (RD while pending); the once-only
           switch to PC only when RD is proved at the retry with PC pending.
  arm mix  the same, except the ONE child batch is initialized with `serv_global init --child-target least_served`,
           and the controller follows the identical rule at the retry: the companion (served 0 times) whenever it is
           pending. The child target is the native re-derivation (child SST record), recorded in
           target-switch.json for the unchanged switch-aware tools. Rule identical for BH and M2 (decided before the
           fork); no extra turn, batch, time or hint.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
FP_LOCAL = HERE.parent.parent
sys.dont_write_bytecode = True
sys.path[:0] = [str(FP_LOCAL / "mechanism-iteration-2026-11-30" / "fresh-companion")]
import cf_cell as cf  # noqa: E402

mg, qb, b2, rp, fb, lc = cf.mg, cf.qb, cf.b2, cf.rp, cf.fb, cf.lc
AREA = "artifacts/report-evaluation-20261130/mixed-target"
CELLS = HERE / "cells"
DEPLOY = HERE / "tools" / "deploy.json"
DEPLOY_KEYS = {"base", "commit", "worktree", "peer", "serv_global_sha256"}
CELL_ID = re.compile(r"mt-(xori|srai)-(ord|mix)-[0-9]+")
ARMS = ("ord", "mix")
RULE = "least_served"
TOOLS = dict(cf.TOOLS, **{n: HERE / "tools" / n for n in ("lcmt.py", "bgmt.py", "deploy.json")})
MAP = {"b2_final.py": "bgmt.py", "longc.py": "lcmt.py", "pair_final.py": "bgmt.py", "longh.py": "lcmt.py"}


def deployment(path=DEPLOY):
    """The deployed pin (written by the operator after apply + commit); the local peer must carry the patch."""
    d = json.loads(Path(path).read_bytes())
    if set(d) != DEPLOY_KEYS or d["base"] != "57128e7" or not re.fullmatch(r"[0-9a-f]{7,40}", d["commit"]):
        raise SystemExit(f"{path}: exactly {sorted(DEPLOY_KEYS)}, base 57128e7, a commit sha")
    peer = (FP_LOCAL / d["peer"]).resolve()
    text = (peer / "src" / "civ" / "serv_global.py").read_bytes()
    if hashlib.sha256(text).hexdigest() != d["serv_global_sha256"] or b'CHILD_TARGET = "child_target_rule"' not in text:
        raise SystemExit("the local peer's serv_global.py is not the deployed patched file")
    return dict(d, peer=str(peer))


def least_served_decision(lead, outcomes):
    """At the retry (the root SST served `lead` once): the companion whenever it is pending."""
    other = cf.COMPANION[lead]
    return other if outcomes.get(other) == "pending" else None


class MTCell(cf.CFCell):
    def __init__(self, args, case, arm):
        if arm not in ARMS:
            raise SystemExit(f"arm must be one of {ARMS}")
        super().__init__(args, case)
        self.arm = arm
        self.tools = mg.PurePosixPath(args.fp) / AREA / "tools"
        self.record["role_study"]["source"] = {"worktree": args.worktree, "commit": args.commit,
                                               "driving": "stock default order (no job pin)",
                                               "child_target": RULE if arm == "mix" else "native default"}
        self.record["mixed_target"] = {
            "arm": arm, "protocol": "report-evaluation-2026-11-30/mixed-target/PROTOCOL.md",
            "rule": "least_served child (native --child-target least_served)" if arm == "mix" else "ordinary child",
            "child_init_flag": arm == "mix"}

    # --- tools: this lane's area, pin and wrappers ------------------------------------------------------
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

    # --- the second-turn target -------------------------------------------------------------------------
    def decide(self, at, outcomes):
        if self.arm != "mix" or at != "retry":
            return super().decide(at, outcomes)
        saved = cf.switch_decision                          # process-local, this call only
        cf.switch_decision = least_served_decision
        try:
            return super().decide(at, outcomes)
        finally:
            cf.switch_decision = saved

    def stage(self, label, module, args, timeout, stage_dir=None):
        if label == "child-init" and self.arm == "mix":
            args = list(args) + ["--child-target", RULE]
        out = super().stage(label, module, args, timeout, stage_dir)
        if label == "child-sst":
            self.record["mixed_target"]["child_sst_target"] = (out or {}).get("target")
        return out


def build_args(host, case, arm, cell, cells=None, deploy=None):
    m = CELL_ID.fullmatch(cell)
    if not m or m.group(1) != case or m.group(2) != arm:
        raise SystemExit("cell id must be mt-<xori|srai>-<ord|mix>-<n>, matching --case and --arm")
    d = deploy or deployment()
    a = mg.build_args(host, case, f"mg-{case}", str(cells or CELLS))
    a.cell, a.worktree, a.commit, a.peer, a.server_area = cell, d["worktree"], d["commit"], d["peer"], AREA
    return a


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--host", required=True)
    p.add_argument("--case", required=True, choices=("xori", "srai"))
    p.add_argument("--arm", required=True, choices=ARMS)
    p.add_argument("--cell", required=True)
    a = p.parse_args(argv)
    record = MTCell(build_args(a.host, a.case, a.arm, a.cell), a.case, a.arm).run()
    print(json.dumps({k: record.get(k) for k in ("cell", "case", "mixed_target", "outcome", "pair", "b2", "companion",
                                                  "grants", "h_continuation", "wall", "audit_ok", "audit_failures",
                                                  "stop")}, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
