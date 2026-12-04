#!/usr/bin/env python3
"""Fresh end-to-end M2 cell: the fresh BH driver plus the frozen natural Q=H route, then ONE long final P.

Local launcher; one invocation = one cell, one host, one fresh candidate session:

  python3 fresh-m2/fresh_m2.py --host eda-1 --case add --cell fresh-m2-add

Reuse, no copy of any controller: fresh/fresh_bh.FreshCell (P0 -> SST2 -> one H turn <= 2 H -> gate -> direct
proofs -> final solve -> audits), whose base is the unchanged frozen-m2 FormalCell; the M2 step is the frozen
launch_cell.Cell.natural_modular (exact natural entry: eligible H whose direct proof is natively
`pending_global`, gate order, <= 2 loops, serv_bc_loop <= 2 C rounds with capture, C turns resume the same
session, `verify-modular` must return the same key; never --forced-development or trigger control).

Time: one clock (frozen t0 before P0, deadline t0 + 900). ALL learning, the modular loops included, ends by the
pre-final mark t0 + 900 - 345: while natural_modular runs, the frozen deadline field is set to that mark, so its
own require_time / model cap stop new steps and turns there; afterwards the real deadline is restored, pre-final
overruns are kept apart from real (900 s) overruns and stage `within_budget` is re-stated against 900 s. A step
already running at the mark is not interrupted (L then shrinks). Nothing is counted twice: every interval lies on
the one t0 clock.

Final: fresh-m2/final_m2.py (fresh/final_solve.py + modular) on the run's own verified H = direct proved_global
plus modular-certified, gate order; the clean empty set is the plain P. Route status: record["route"].
Server tools: $WS/artifacts/serv-proof-pilot-20261129/tools/fresh-m2/{final_m2.py,final_solve.py,
extend_solve.py,fixed_retry.py} (preflight compares sha256 with the local files).
"""

import argparse
import json
from pathlib import Path
import shlex
import sys

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "fresh"))
import fresh_bh as fb  # noqa: E402  (imports the frozen formal_cell / launch_cell)

lc, fc = fb.lc, fb.fc
TOOL = "final_m2.py"
TOOLS_DIR = "tools/fresh-m2"
TOOLS = dict(fb.TOOLS, **{TOOL: HERE / TOOL})
CELLS = HERE / "cells"
LEARNING_STOPS = ("budget_exhausted", "model_turn_failed")   # honest ends of the bounded modular learning


class FreshM2Cell(fb.FreshCell):
    def __init__(self, args):
        super().__init__(args, sst_depth=2)
        self.tools = fb.PurePosixPath(args.fp) / fb.AREA / TOOLS_DIR
        self.modular_certs = []
        self.record["fresh_policy"].update(arm="M2", modular="frozen launch_cell.natural_modular (natural only)",
                                           max_modular_goals=args.max_modular_goals, max_c_rounds=args.max_c_rounds,
                                           capture=args.enable_capture)
        self.record["modular_phase"] = {"outcome": None}
        self.record["route"] = {}

    def check_tools(self):                       # fresh_bh's check over this tool set and directory
        saved = dict(fb.TOOLS)
        fb.TOOLS.clear()
        fb.TOOLS.update(TOOLS)
        try:
            super().check_tools()
        finally:
            fb.TOOLS.clear()
            fb.TOOLS.update(saved)

    def tool_call(self, label, args, timeout):
        """fresh_bh's tool call, with final_m2.py as the staged entry point."""
        base = f"{self.r}/.launcher/{self.seq + 1:03d}-{label}"
        q = shlex.quote
        shell = (f"cd {q(str(self.wt))} || exit 97; source {q(str(self.fp / 'cadencerc'))} >/dev/null 2>&1; "
                 f"echo LOAD=$(cat /proc/loadavg); "
                 f"PYTHONPATH=.:src nohup python3 -B {q(str(self.tools / TOOL))} "
                 f"{' '.join(q(str(a)) for a in args)} > {q(base + '.out')} 2> {q(base + '.err')} < /dev/null; "
                 f"rc=$?; echo $rc > {q(base + '.rc')}; echo RC=$rc; cat {q(base + '.out')}; cat {q(base + '.err')} >&2")
        proc, started, end = self.ssh(label, shell, timeout=timeout, check=False)
        lines = proc.stdout.decode(errors="replace").split("\n", 2)
        if len(lines) < 2 or not lines[1].startswith("RC="):
            raise lc.CellStop("transport_uncertain", step=label, note="no remote return code; remote state unknown")
        rc, out = int(lines[1][3:]), (lines[2] if len(lines) > 2 else "")
        try:
            payload = json.loads(out) if out.strip() else None
        except json.JSONDecodeError:
            payload = None
        (self.local / "calls").mkdir(exist_ok=True)
        (self.local / "calls" / f"{self.seq:03d}-{label}.out").write_text(out)
        (self.local / "calls" / f"{self.seq:03d}-{label}.err").write_bytes(proc.stderr)
        self.telemetry({"kind": "tool", "label": label, "args": [str(a) for a in args], "rc": rc,
                        "load_before": lines[0][5:] if lines[0].startswith("LOAD=") else None, "wall": end - started})
        self.after_step(label, end)
        return rc, payload, started, end

    def expect_args(self, proved):
        return super().expect_args(proved) + [x for c in proved if c in self.modular_certs for x in ("--modular", c)]

    # --- the route: BH helper phase, then the frozen natural modular step, all before the pre-final mark ---
    def helper_phase(self, job, root, pending):
        direct = super().helper_phase(job, root, pending)
        eligible = [c for c, h in (self.record.get("helpers") or {}).items() if h.get("eligible")][:lc.MAX_H]
        self.modular_phase(eligible, job, root)
        chosen = [c for c in eligible if c in direct or c in self.modular_certs]
        self.record["route"] = {"helper_phase": self.record["helper_phase"].get("outcome"), "eligible": eligible,
                                "direct_proved": list(direct), "modular_entry": self.record.get("modular_entry"),
                                "modular_outcome": self.record["modular_phase"]["outcome"],
                                "modular_certified": list(self.modular_certs), "final_set": chosen,
                                "final_condition": "certified" if chosen else "plain"}
        self.save()
        return chosen

    def modular_phase(self, eligible, job, root):
        m = self.record["modular_phase"]
        if self.prefinal_left() is not None and self.prefinal_left() <= 0 and any(
                (self.record["helpers"][c].get("direct") == "pending_global") for c in eligible):
            m.update(outcome="pre_final_budget_exhausted", before="modular")
            return
        real, first_overrun, labels = self.deadline, len(self.record["overruns"]), set(self.record["stages"])
        self.deadline = self.prefinal                       # bounded learning: the frozen checks stop at the mark
        try:
            self.natural_modular(eligible, job, root)
            m["outcome"] = ("no_natural_modular_entry" if not self.record.get("modular_entry") else "loops_finished")
        except lc.CellStop as stop:
            if stop.outcome not in LEARNING_STOPS:
                raise
            m.update(outcome="pre_final_budget_exhausted" if stop.outcome == "budget_exhausted" else stop.outcome,
                     stop=dict(stop.details, outcome=stop.outcome))
        finally:
            self.deadline = real
            moved = self.record["overruns"][first_overrun:]
            del self.record["overruns"][first_overrun:]
            m["prefinal_overruns"] = moved
            for row in moved:                               # a real overrun is one past t0 + 900 itself
                if row["over_seconds"] > fb.FINAL_RESERVE:
                    self.record["overruns"].append(dict(row, over_seconds=row["over_seconds"] - fb.FINAL_RESERVE))
            for label in set(self.record["stages"]) - labels:
                entry = self.record["stages"][label]
                if entry.get("end_t") is not None:
                    entry["within_budget"] = entry["end_t"] <= self.a.budget
            m["ended_t"] = self.now()
            self.save()
        # only certificates the frozen route itself accepted (verify-modular returned the same key)
        self.modular_certs = [c for c in eligible if (self.record.get("modular", {}).get(c) or {}).get("certified")]
        m["certified"] = list(self.modular_certs)


def build_args(host, case, cell, cells=None):
    if not cell.startswith(("fresh-m2-", "freshrep-m2-")):
        raise SystemExit("cell id must be fresh-m2-<case> or freshrep-m2-<case>")
    return lc.parse(["--host", host, "--case", fb.CASES[case], "--arm", "M2", "--cell", cell,
                     "--budget", str(fb.BUDGET), "--model-timeout", str(fc.FORMAL_MODEL_SECONDS),
                     "--max-c-rounds", "2", "--max-modular-goals", str(lc.MAX_H),
                     "--cells", str(cells or CELLS), "--server-area", fb.AREA])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--host", required=True)
    p.add_argument("--case", required=True, choices=sorted(fb.CASES))
    p.add_argument("--cell", required=True, help="new id: fresh-m2-<case> or freshrep-m2-<case>")
    a = p.parse_args(argv)
    record = FreshM2Cell(build_args(a.host, a.case, a.cell)).run()
    print(json.dumps({k: record.get(k) for k in ("cell", "case", "outcome", "route", "helper_phase", "modular_phase",
                                                  "final", "targets", "full_case_credited", "credited_stage", "audit_ok",
                                                  "audit_failures", "native_records_complete", "overruns",
                                                  "elapsed_since_t0", "stop")}, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
