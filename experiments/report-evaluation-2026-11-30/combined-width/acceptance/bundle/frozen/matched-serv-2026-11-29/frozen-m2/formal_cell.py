#!/usr/bin/env python3
"""Formal matched SERV cells: `launch_cell.Cell` (unchanged, live for calibration) with three revisions.

1. **Target credit keeps every stage.** Each stage that reports original targets (P0, retry) appends one
   observation per target; nothing is overwritten. A target's credit is its FIRST proved observation whose
   stage ended before the deadline AND that the independent audit re-derives. A later or late retry never
   replaces a valid on-time P0 proof, and a late proof never receives in-budget credit.
2. **Validation is the independent audit** (`audit_cell.py`, run read-only on the server after the budget),
   not `serv_global summary`, which only returns the stored classifications. Credit requires `audit_ok` and the
   audit's re-derived outcome for that stage and target. Fail closed: any audit error or disagreement
   removes credit.
3. **Formal defaults:** the model turn maximum is 300 s (still capped by the remaining budget), and the audit's
   one native record per Jasper call is copied into `cell.json` with a completeness check against every
   stage `call.json` and loop native call.

Subcommands:
  run    one formal cell (same arguments as launch_cell.py; --model-timeout defaults to 300)
  audit  the read-only audit of any existing cell, calibration or formal (--host, --cell)
"""

import argparse
import json
from pathlib import Path
import shlex
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import launch_cell as lc   # noqa: E402  (unchanged module; only subclassed here)

PROVED = ("proved", "proved_under_certified_h")
FORMAL_MODEL_SECONDS = 300.0


def credit(observations):
    """Per target: the first validated, on-time proof; else the last observation, uncredited."""
    targets = {}
    for t in sorted({o["target"] for o in observations}):
        rows = [o for o in observations if o["target"] == t]
        good = [o for o in rows if o["outcome"] in PROVED and o.get("within_budget") and o.get("validated")]
        if good:
            first = min(good, key=lambda o: o["completed_t"])
            targets[t] = dict(first, credited=True, first_defensible_t=first["completed_t"])
        else:
            last = rows[-1]
            targets[t] = dict(last, credited=False, first_defensible_t=None,
                              reason=("proved after the deadline" if last["outcome"] in PROVED and not last.get("within_budget")
                                      else "not validated by the audit" if last["outcome"] in PROVED
                                      else f"not proved ({last['outcome']})"))
    return targets


def validate(observations, audit):
    """Mark each observation validated iff the audit passed and re-derives the same outcome for its stage."""
    ok = bool(audit and audit.get("audit_ok"))
    for o in observations:
        again = (((audit or {}).get("stages") or {}).get(o["stage"]) or {}).get("targets") or {}
        o["validated"] = ok and (again.get(o["target"]) or {}).get("outcome") == o["outcome"]
        o["rederived_native_time"] = (again.get(o["target"]) or {}).get("native_time")
    return observations


class FormalCell(lc.Cell):
    def __init__(self, args):
        super().__init__(args)
        self.record["observations"] = []
        self.record["formal"] = {"model_timeout": args.model_timeout, "credit": "first validated on-time proof"}

    def note_targets(self, stage, payload):
        entry = self.record["stages"].get(stage) or {}
        for t, row in ((payload or {}).get("targets") or {}).items():
            self.record["observations"].append({
                "target": t, "stage": stage, "outcome": row.get("outcome"), "completed_t": entry.get("end_t"),
                "within_budget": entry.get("within_budget"), "run_id": (payload or {}).get("run_id"),
                "native_time": [e.get("time") for e in row.get("native_events") or [] if isinstance(e, dict)],
                "validated": None})
        self.record["targets"] = credit(self.record["observations"])   # provisional until the audit

    def finalize(self):
        if self.t0 is None:
            return
        audit = None
        try:
            audit = run_audit(self, self.r)
        except lc.CellStop as stop:
            self.record["audit_error"] = stop.outcome
        except Exception as exc:   # an unreadable audit is a failed audit: no credit, record still saved
            self.record["audit_error"] = f"{type(exc).__name__}: {exc}"
        (self.local / "audit.json").write_text(json.dumps(audit, indent=2, sort_keys=True) + "\n")
        self.record["audit_ok"] = bool(audit and audit.get("audit_ok"))
        self.record["audit_failures"] = (audit or {}).get("failures")
        validate(self.record["observations"], audit)
        self.record["targets"] = credit(self.record["observations"])
        runs = (audit or {}).get("runs") or {}
        expected = {(e.get("call") or {}).get("run_id") for e in self.record["stages"].values()} - {None}
        for info in (self.record.get("modular") or {}).values():
            for step in info.get("steps") or []:
                expected |= {c.get("run_id") for c in step.get("native_calls") or [] if c.get("run_id")}
        self.record["native_calls"] = runs
        self.record["native_records_complete"] = bool(runs) and expected <= set(runs)
        self.record["native_records_missing"] = sorted(expected - set(runs))


def run_audit(cell, server_cell):
    """Send audit_cell.py over stdin to the frozen worktree on the cell's host; outside the budget."""
    q = shlex.quote
    shell = (f"cd {q(str(cell.wt))} || exit 97; source {q(str(cell.fp / 'cadencerc'))} >/dev/null 2>&1; "
             f"PYTHONPATH=.:src python3 - {q(str(server_cell))}")
    proc = cell.ssh("audit", shell, stdin=(HERE / "audit_cell.py").read_bytes(),
                    timeout=cell.a.native_ssh_timeout, check=False)[0]
    if proc.returncode != 0:
        raise lc.CellStop("audit_failed", rc=proc.returncode, stderr=proc.stderr.decode(errors="replace")[-2000:])
    return json.loads(proc.stdout)


class _AuditOnly(lc.Cell):
    """Just enough of a Cell to reach the server for an audit of an existing cell (no run, no clock)."""

    def __init__(self, args):
        super().__init__(args)
        self.local = Path(args.out).resolve()
        self.local.mkdir(parents=True, exist_ok=True)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["audit"]:
        p = argparse.ArgumentParser(description="read-only audit of an existing cell")
        p.add_argument("--host", required=True)
        p.add_argument("--cell", required=True)
        p.add_argument("--out", help="local directory for audit.json (default cells/<cell>/audit-<n>)")
        p.add_argument("--fp", default=lc.DEFAULTS["fp"])
        p.add_argument("--worktree", default=lc.DEFAULTS["worktree"])
        p.add_argument("--server-area", default=lc.DEFAULTS["server_area"])
        a = p.parse_args(argv[1:])
        base = Path(lc.DEFAULTS["cells"]) / a.cell
        if a.out is None:
            n = 1
            while (base / f"audit-{n}").exists():
                n += 1
            a.out = str(base / f"audit-{n}")
        cell_args = lc.parse(["--host", a.host, "--case", "audit", "--arm", "BH", "--cell", a.cell, "--budget", "1",
                              "--fp", a.fp, "--worktree", a.worktree, "--server-area", a.server_area])
        cell_args.out, cell_args.native_ssh_timeout = a.out, 3600.0
        cell = _AuditOnly(cell_args)
        report = run_audit(cell, cell.r)
        (cell.local / "audit.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        print(json.dumps({"cell": a.cell, "audit_ok": report.get("audit_ok"), "failures": report.get("failures"),
                          "out": str(cell.local / "audit.json")}, indent=2))
        return 0 if report.get("audit_ok") else 2
    if argv[:1] == ["run"]:
        argv = argv[1:]
    if not any(x == "--model-timeout" or x.startswith("--model-timeout=") for x in argv):
        argv += ["--model-timeout", str(FORMAL_MODEL_SECONDS)]
    record = FormalCell(lc.parse(argv)).run()
    print(json.dumps({k: record.get(k) for k in ("cell", "arm", "case", "outcome", "whole_case_proved", "targets",
                                                  "audit_ok", "audit_failures", "native_records_complete",
                                                  "overruns", "elapsed_since_t0", "stop")}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
