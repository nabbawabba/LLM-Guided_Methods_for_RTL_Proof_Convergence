#!/usr/bin/env python3
"""Stage AI reader (zero model, zero Jasper): the third draw of M1, BC and B0 on `rf_ram`, 1,800 s, nine cases.

  python3 -B stage-ai/tools/ai_show.py [--ssh-host eda-2] [--json] [CASE ...]   # table, per case and arm
  python3 -B stage-ai/tools/ai_show.py --audit rai-m1r-add-3                    # one finished BC/M1 cell: report + audit

BC / M1 (cells rai-<bc|m1r>-<case>-3): stage-o/tools/ro_show.py imported UNCHANGED (and through it Stage I's
ri_report.py / ri_show.py, lfi_attrib.py on the server), re-pointed process-locally at the Stage AI areas, exactly as
stage-u/tools/ru_show.py does for Stage U / Z. The first read of a finished cell writes stage-ai/reports/<cell>.json
(exclusive; this is the Stage O / U audit step: server extraction + lfi_attrib --jobs 8) and is reused afterwards.
Validity = ro_show's `technically_valid` (completed, lane released, every learning call at 8, final completed at 8 if
dispatched, lfi_attrib attributed). Times = credit offset_seconds on the case clock (learning stamp, or final dispatch
offset + the cut final's on_determined stamp). M1 also shows helper rounds used (learning rounds that ran a helper
step) and helpers proved (proved_local verdicts over all rounds).

B0 (stage-ai/b0-1800-r3): b0.json classification.targets.<t>.determined_seconds_from_anchor, the field Stage Z's
zb0_show.py reads. Valid = call.json rc 0, audit_rc 0, audit status admissible with classification_matches true,
8 jobs, worktree 55e06332 clean.

A cell that has not finished shows its state (absent / running) and no time. "—" = not credited inside 1,800 s.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

STAGE = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(STAGE.parent / "stage-o" / "tools"))
import ro_show  # noqa: E402

ri_report, ri_show = ro_show.ri_report, ro_show.ri_show
ro_show.STAGE = ri_report.STAGE = STAGE
ri_report.AREA = f"{ri_report.WS}/artifacts/boundary-rfram-20261201/stage-ai"
_facts = ro_show.facts
A = f"{ri_report.WS}/artifacts/boundary-rfram-20261201/stage-ai"
CASES = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
DRAW = 3
PIN_B0 = "55e063328659f0febdbf3eacd6c760fe1282d6b5"
TARGETS = {"o_rd_wdata_match": "rd", "o_pc_wdata_match": "pc"}


def cell_name(arm, case, draw=DRAW):
    return f"rai-{arm}-{case}-{draw}"


def local_state(cell):
    p = STAGE / "cells" / cell / "fresh.json"
    if not (STAGE / "cells" / cell).exists():
        return "absent", None
    if not p.is_file():
        return "running", None
    rec = json.loads(p.read_text())
    return ("finished" if rec.get("outcome") else "running"), rec


def helpers(cell):
    r = json.loads((STAGE / "reports" / f"{cell}.json").read_text())
    rounds = (r.get("server") or {}).get("rounds") or []
    used = sum(1 for rd in rounds if rd.get("helper"))
    proved = sum(1 for rd in rounds for v in ((rd.get("helper") or {}).get("proofs") or {}).values()
                 if v.get("verdict") == "proved_local")
    return used, proved


def incomplete(path):
    try:
        r = json.loads(path.read_text())
    except ValueError:
        return True
    return "error" in (r.get("server") or {}) or (r.get("attribution") or {}).get("attributed") is None


def facts(cell):
    """ro_show.facts (report + audit, cached), with the wrapper / ri_local identity read from the stage_ai block.
    A cached report written while ssh failed (server extraction error, or no attribution verdict) is moved aside to
    <cell>.json.incomplete-<epoch> and produced again."""
    path = STAGE / "reports" / f"{cell}.json"
    if path.is_file() and incomplete(path):
        path.rename(path.with_name(f"{cell}.json.incomplete-{int(time.time())}"))
    f = _facts(cell)
    sa = json.loads((STAGE / "cells" / cell / "fresh.json").read_text()).get("stage_ai") or {}
    f["validity"].update(wrapper=(sa.get("wrapper_sha256") or "")[:8], ri_local=(sa.get("ri_local_sha256") or "")[:8],
                         draw=sa.get("draw"))
    return f


NO_FINAL = ["0 final directories for this cell (need 1)"]


def valid_reading(cell, f):
    """ro_show's technically_valid; plus the Stage U / Z reading for a cell whose two originals both settled during
    learning, so no final was dispatched: lfi_attrib then flags '0 final directories', which is not a failure
    (ru-m1r-sb-1 and ru-m1r-sb-2 were counted valid this way). Returns True, False or 'valid (no final needed)'."""
    v = f["validity"]
    if v["technically_valid"]:
        return True
    r = json.loads((STAGE / "reports" / f"{cell}.json").read_text())
    fin, cr = r.get("final") or {}, r.get("credit") or {}
    if (not fin.get("launched") and v["outcome_completed"] and v["lane_released"] and v["learning_engine_jobs"] == [8]
            and v["attribution_problems"] == NO_FINAL
            and all((cr.get(t) or {}).get("credited") and (cr.get(t) or {}).get("stage") == "learning"
                    for t in ("rd", "pc"))):
        return "valid (no final needed)"
    return False


def local_row(arm, case):
    cell = cell_name(arm, case)
    state, rec = local_state(cell)
    row = {"arm": {"m1r": "M1", "bc": "BC"}[arm], "case": case, "cell": cell, "state": state, "rd": None, "pc": None,
           "valid": None, "host": (rec or {}).get("host")}
    if state != "finished":
        return row
    try:
        f = facts(cell)
    except Exception as exc:                                # report not producible yet (e.g. ssh failure)
        row["error"] = f"{type(exc).__name__}: {exc}"[:300]
        return row
    row.update(rd=f["credit_seconds"]["rd"], pc=f["credit_seconds"]["pc"], valid=valid_reading(cell, f),
               validity=f["validity"], contracts=f["contracts"]["count"], local_helpers=f["local_helpers"]["count"])
    if arm == "m1r":
        row["helper_rounds_used"], row["helpers_proved"] = helpers(cell)
    return row


def fetch_b0(host, cases):
    parts = []
    for c in cases:
        for name, path in (("b0", f"{A}/b0-1800-r3/serv_insn_{c}/b0.json"), ("call", f"{A}/b0-1800-r3-calls/{c}/call.json"),
                           ("started", f"{A}/b0-1800-r3-calls/{c}/call.started"),
                           ("audit", f"{A}/b0-1800-r3-calls/{c}/audit.out")):
            parts.append(f"echo '@@{c} {name}'; cat {path} 2>/dev/null; echo")
    r = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host, "; ".join(parts)],
                       capture_output=True, text=True, timeout=120)
    if "@@" not in r.stdout:
        raise SystemExit(f"ssh {host} failed: {r.stderr.strip()}")
    blobs, key = {}, None
    for line in r.stdout.splitlines():
        if line.startswith("@@"):
            key = tuple(line[2:].split())
            blobs[key] = []
        elif key:
            blobs[key].append(line)
    return {k: "\n".join(v).strip() for k, v in blobs.items()}


def loads(s):
    try:
        return json.loads(s) if s else None
    except ValueError:
        return None


def b0_row(blobs, c):
    b0, call = loads(blobs.get((c, "b0"))), loads(blobs.get((c, "call")))
    au = blobs.get((c, "audit")) or ""
    audit = loads(au.splitlines()[-1]) if au else None
    row = {"arm": "B0", "case": c, "state": "absent", "rd": None, "pc": None, "valid": None, "host": None}
    if blobs.get((c, "started")):
        row["state"] = "running"
        f = blobs[(c, "started")].split()
        row["host"] = f[1] if len(f) > 1 else None
    if call:
        row["state"] = "finished"
        row["host"] = call.get("host")
        row["validity"] = {k: call.get(k) for k in ("rc", "audit_rc", "engine_jobs", "worktree_head", "worktree_clean",
                                                    "draw", "start_utc", "end_utc", "load_start")}
        row["validity"].update(audit_status=(audit or {}).get("status"),
                               classification_matches=(audit or {}).get("classification_matches"))
        row["valid"] = bool(call.get("rc") == 0 and call.get("audit_rc") == 0 and call.get("engine_jobs") == 8
                            and call.get("worktree_head") == PIN_B0 and call.get("worktree_clean") == "yes"
                            and (audit or {}).get("status") == "admissible"
                            and (audit or {}).get("classification_matches") is True)
    if b0 and call:
        for full, t in (((b0.get("classification") or {}).get("targets")) or {}).items():
            short = TARGETS.get(full.split(".")[-1])
            if short and t.get("determined_seconds_from_anchor") is not None and t.get("label") in ("proven", "proved") \
                    and t["determined_seconds_from_anchor"] <= 1800:
                row[short] = round(t["determined_seconds_from_anchor"], 1)
            elif short:
                row.setdefault("labels", {})[short] = t.get("label")
    return row


def fmt(x):
    return "—" if x is None else f"{x:,.0f}"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cases", nargs="*", metavar="CASE")
    p.add_argument("--ssh-host", default="eda-2", help="host used to read the B0 records (read only)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--audit", metavar="CELL", help="produce (or reuse) the report + audit of one finished BC/M1 cell")
    a = p.parse_args(argv)
    if a.audit:
        if not a.audit.startswith("rai-"):
            p.error("--audit takes a Stage AI BC/M1 cell id (rai-...)")
        f = facts(a.audit)
        if a.audit.startswith("rai-m1r-"):
            f["helper_rounds_used"], f["helpers_proved"] = helpers(a.audit)
        f["valid_reading"] = valid_reading(a.audit, f)
        print(json.dumps(f, indent=1, default=str))
        return 0 if f["valid_reading"] else 1
    cases = a.cases or CASES
    if set(cases) - set(CASES):
        p.error(f"unknown case(s); choose from {CASES}")
    blobs = fetch_b0(a.ssh_host, cases)
    rows = []
    for c in cases:
        rows += [local_row("m1r", c), local_row("bc", c), b0_row(blobs, c)]
    if a.json:
        print(json.dumps({"draw": DRAW, "time": "seconds on the 1,800 s case clock (determination stamps)",
                          "rows": rows}, indent=1, default=str))
        return 0
    print("Stage AI, draw 3, rf_ram, 1,800 s. RD / PC = seconds on the case clock (determination stamps); "
          "— = not credited inside 1,800 s.")
    print(f"{'case':5} {'arm':3} {'state':9} {'RD':>6} {'PC':>6} {'valid':6} {'helper rounds':>13} "
          f"{'helpers proved':>14} host")
    for r in rows:
        fin = r["state"] == "finished"
        hr = str(r.get("helper_rounds_used", "")) if r["arm"] == "M1" and fin else ""
        hp = str(r.get("helpers_proved", "")) if r["arm"] == "M1" and fin else ""
        print(f"{r['case']:5} {r['arm']:3} {r['state']:9} {fmt(r['rd']) if fin else '':>6} {fmt(r['pc']) if fin else '':>6} "
              f"{('yes*' if isinstance(r['valid'], str) else str(r['valid'])) if fin else '':6} {hr:>13} {hp:>14} {(r.get('host') or '-').split('.')[0]}"
              + (f"  ERROR {r['error']}" if r.get("error") else ""))
    for arm in ("M1", "BC", "B0"):
        fins = [r for r in rows if r["arm"] == arm and r["state"] == "finished"]
        cred = sum((r["rd"] is not None) + (r["pc"] is not None) for r in fins if r["valid"])
        print(f"{arm}: finished {len(fins)} of {len(cases)}, valid {sum(1 for r in fins if r['valid'])}, "
              f"originals credited {cred} of {2 * len(cases)} (valid cells only)")
    if any(isinstance(r.get("valid"), str) for r in rows):
        print("yes* = valid, both originals settled during learning, no final needed (Stage U / Z reading)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
