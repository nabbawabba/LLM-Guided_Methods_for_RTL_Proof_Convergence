#!/usr/bin/env python3
"""Stage 4 reader (zero model, zero Jasper): draws 41 / 42 / 43 of M1, BC and B0 on `rf_ram`, 1,800 s, nine cases.
Stage AI's ai_show.py re-pointed at the stage-4 roots.

  python3 -B tools/s4_show.py [--draw 41 ...] [--ssh-host eda-2] [--json] [CASE ...]   # table per draw, case and arm
  python3 -B tools/s4_show.py --audit a8-m1r-add-41                                    # one finished BC/M1 cell

BC / M1 (cells a8-<bc|m1r>-<case>-<draw>): ro_show.py, ri_report.py and ri_show.py are byte-identical copies beside
this file (Stage O / Stage I), re-pointed process-locally at the stage-4 areas exactly as ai_show.py did for Stage AI.
The first read of a finished cell writes stage-4/reports/<cell>.json (exclusive; the Stage O / U / AI audit step:
server extraction + lfi_attrib --jobs 8) and is reused afterwards. Validity here = ro_show's `technically_valid`, or
the Stage U / Z / AI "valid (no final needed)" reading; the stage-4 width and settings check is s4_check.py.
B0 (stage-4 b0-1800-d<draw>): b0.json classification.targets.<t>.determined_seconds_from_anchor, as ai_show.py.
"—" = not credited inside 1,800 s.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOLS))
import ri_report  # noqa: E402   (copies beside this file)
import ro_show  # noqa: E402

FP = ri_report.WS
AREA_ABS = f"{FP}/artifacts/all8-rerun-20261207/stage-4"
ri_show = ro_show.ri_show
ro_show.STAGE = ri_report.STAGE = STAGE
ri_report.AREA = AREA_ABS
_facts = ro_show.facts
A = AREA_ABS
CASES = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
DRAWS = (41, 42, 43)
PIN_B0 = "55e063328659f0febdbf3eacd6c760fe1282d6b5"
TARGETS = {"o_rd_wdata_match": "rd", "o_pc_wdata_match": "pc"}


def cell_name(arm, case, draw):
    return f"a8-{arm}-{case}-{draw}"


def b0_dirs(draw):
    tag = "rehearsal-b0-60" if draw == 0 else f"b0-1800-d{draw}"
    return f"{A}/{tag}", f"{A}/{tag}-calls"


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
    """ro_show.facts (report + audit, cached). A cached report written while ssh failed is moved aside to
    <cell>.json.incomplete-<epoch> and produced again (as ai_show.py)."""
    path = STAGE / "reports" / f"{cell}.json"
    if path.is_file() and incomplete(path):
        path.rename(path.with_name(f"{cell}.json.incomplete-{int(time.time())}"))
    f = _facts(cell)
    s4 = json.loads((STAGE / "cells" / cell / "fresh.json").read_text()).get("stage_4") or {}
    f["validity"].update(wrapper=(s4.get("wrapper_sha256") or "")[:8], ri_local=(s4.get("ri_local_sha256") or "")[:8],
                         draw=s4.get("draw"))
    return f


NO_FINAL = ["0 final directories for this cell (need 1)"]


def valid_reading(cell, f):
    """As ai_show.valid_reading: True, False or 'valid (no final needed)'."""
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


def local_row(arm, case, draw):
    cell = cell_name(arm, case, draw)
    state, rec = local_state(cell)
    row = {"arm": {"m1r": "M1", "bc": "BC"}[arm], "case": case, "draw": draw, "cell": cell, "state": state,
           "rd": None, "pc": None, "valid": None, "host": (rec or {}).get("host")}
    if state != "finished":
        return row
    try:
        f = facts(cell)
    except Exception as exc:                                # report not producible yet (e.g. ssh failure)
        row["error"] = f"{type(exc).__name__}: {exc}"[:300]
        return row
    row.update(rd=f["credit_seconds"]["rd"], pc=f["credit_seconds"]["pc"], valid=valid_reading(cell, f),
               validity=f["validity"], contracts=f["contracts"]["count"], local_helpers=f["local_helpers"]["count"])
    chk = STAGE / "checks" / f"{cell}.json"
    if chk.is_file():
        row["s4_check"] = json.loads(chk.read_text()).get("valid")
    if arm == "m1r":
        row["helper_rounds_used"], row["helpers_proved"] = helpers(cell)
    return row


def fetch_b0(host, pairs):
    parts = []
    for d, c in pairs:
        out, calls = b0_dirs(d)
        for name, path in (("b0", f"{out}/serv_insn_{c}/b0.json"), ("call", f"{calls}/{c}/call.json"),
                           ("started", f"{calls}/{c}/call.started"), ("audit", f"{calls}/{c}/audit.out")):
            parts.append(f"echo; echo '@@{d} {c} {name}'; cat {path} 2>/dev/null; echo")
    r = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host, "; ".join(parts)],
                       capture_output=True, text=True, timeout=180)
    if "@@" not in r.stdout:
        raise SystemExit(f"ssh {host} failed: {r.stderr.strip()}")
    return parse_blobs(r.stdout)


def parse_blobs(text):
    """'@@<draw> <case> <name>' markers (each emitted after a newline, so a file without a final newline cannot glue
    to the next marker) -> {(draw, case, name): text}."""
    blobs, key = {}, None
    for line in text.splitlines():
        if line.startswith("@@"):
            f = line[2:].split()
            key = (int(f[0]), f[1], f[2])
            blobs[key] = []
        elif key:
            blobs[key].append(line)
    return {k: "\n".join(v).strip() for k, v in blobs.items()}


def loads(s):
    try:
        return json.loads(s) if s else None
    except ValueError:
        return None


def b0_row(blobs, d, c, seconds=1800):
    b0, call = loads(blobs.get((d, c, "b0"))), loads(blobs.get((d, c, "call")))
    au = blobs.get((d, c, "audit")) or ""
    audit = loads(au.splitlines()[-1]) if au else None
    row = {"arm": "B0", "case": c, "draw": d, "cell": f"a8-b0-{c}-{d}", "state": "absent", "rd": None, "pc": None,
           "valid": None, "host": None}
    if blobs.get((d, c, "started")):
        row["state"] = "running"
        f = blobs[(d, c, "started")].split()
        row["host"] = f[1] if len(f) > 1 else None
    if call:
        row["state"] = "finished"
        row["host"] = call.get("host")
        row["validity"] = {k: call.get(k) for k in ("rc", "audit_rc", "engine_jobs", "worktree_head", "worktree_clean",
                                                    "draw", "start_utc", "end_utc", "load_start")}
        row["validity"].update(audit_status=(audit or {}).get("status"),
                               classification_matches=(audit or {}).get("classification_matches"),
                               classification_engine_jobs=((b0 or {}).get("classification") or {}).get("engine_jobs"))
        row["valid"] = bool(call.get("rc") == 0 and call.get("audit_rc") == 0 and call.get("engine_jobs") == 8
                            and call.get("draw") == d
                            and call.get("worktree_head") == PIN_B0 and call.get("worktree_clean") == "yes"
                            and (audit or {}).get("status") == "admissible"
                            and (audit or {}).get("classification_matches") is True
                            and ((b0 or {}).get("classification") or {}).get("engine_jobs") == 8)
    if b0 and call:
        for full, t in (((b0.get("classification") or {}).get("targets")) or {}).items():
            short = TARGETS.get(full.split(".")[-1])
            if short and t.get("determined_seconds_from_anchor") is not None and t.get("label") in ("proven", "proved") \
                    and t["determined_seconds_from_anchor"] <= seconds:
                row[short] = round(t["determined_seconds_from_anchor"], 1)
            elif short:
                row.setdefault("labels", {})[short] = t.get("label")
        row["run_id"] = (b0.get("run") or {}).get("run_id")
    return row


def fmt(x):
    return "—" if x is None else f"{x:,.0f}"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cases", nargs="*", metavar="CASE")
    p.add_argument("--draw", type=int, action="append", choices=DRAWS)
    p.add_argument("--ssh-host", default="eda-2", help="host used to read the B0 records (read only)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--audit", metavar="CELL", help="produce (or reuse) the report + audit of one finished BC/M1 cell")
    a = p.parse_args(argv)
    if a.audit:
        if not a.audit.startswith(("a8-bc-", "a8-m1r-")):
            p.error("--audit takes a stage-4 BC/M1 cell id (a8-bc-... / a8-m1r-...)")
        f = facts(a.audit)
        if a.audit.startswith("a8-m1r-"):
            f["helper_rounds_used"], f["helpers_proved"] = helpers(a.audit)
        f["valid_reading"] = valid_reading(a.audit, f)
        print(json.dumps(f, indent=1, default=str))
        return 0 if f["valid_reading"] else 1
    cases, draws = a.cases or CASES, a.draw or list(DRAWS)
    if set(cases) - set(CASES):
        p.error(f"unknown case(s); choose from {CASES}")
    blobs = fetch_b0(a.ssh_host, [(d, c) for d in draws for c in cases])
    rows = []
    for d in draws:
        for c in cases:
            rows += [local_row("m1r", c, d), local_row("bc", c, d), b0_row(blobs, d, c)]
    if a.json:
        print(json.dumps({"draws": draws, "time": "seconds on the 1,800 s case clock (determination stamps)",
                          "rows": rows}, indent=1, default=str))
        return 0
    print("Stage 4 (all-8 rerun), rf_ram, 1,800 s. RD / PC = seconds on the case clock (determination stamps); "
          "— = not credited inside 1,800 s.")
    for d in draws:
        print(f"\ndraw {d}")
        print(f"{'case':5} {'arm':3} {'state':9} {'RD':>6} {'PC':>6} {'valid':6} {'s4chk':6} {'helper rounds':>13} "
              f"{'helpers proved':>14} host")
        for r in [r for r in rows if r["draw"] == d]:
            fin = r["state"] == "finished"
            hr = str(r.get("helper_rounds_used", "")) if r["arm"] == "M1" and fin else ""
            hp = str(r.get("helpers_proved", "")) if r["arm"] == "M1" and fin else ""
            print(f"{r['case']:5} {r['arm']:3} {r['state']:9} {fmt(r['rd']) if fin else '':>6} "
                  f"{fmt(r['pc']) if fin else '':>6} "
                  f"{('yes*' if isinstance(r['valid'], str) else str(r['valid'])) if fin else '':6} "
                  f"{str(r.get('s4_check', '')) if fin else '':6} {hr:>13} {hp:>14} {(r.get('host') or '-').split('.')[0]}"
                  + (f"  ERROR {r['error']}" if r.get("error") else ""))
        for arm in ("M1", "BC", "B0"):
            fins = [r for r in rows if r["draw"] == d and r["arm"] == arm and r["state"] == "finished"]
            cred = sum((r["rd"] is not None) + (r["pc"] is not None) for r in fins if r["valid"])
            print(f"{arm}: finished {len(fins)} of {len(cases)}, valid {sum(1 for r in fins if r['valid'])}, "
                  f"originals credited {cred} of {2 * len(cases)} (valid cells only)")
    if any(isinstance(r.get("valid"), str) for r in rows):
        print("yes* = valid, both originals settled during learning, no final needed (Stage U / Z / AI reading)")
    print("s4chk = stage-4 width + settings check (tools/s4_check.py); blank until checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
