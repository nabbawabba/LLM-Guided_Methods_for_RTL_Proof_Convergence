#!/usr/bin/env python3
"""Stage P compact collector (read only; zero Jasper, zero model). One line per case-draw that has a global cell:

  python3 -B stage-p/collect.py [--ssh-host eda-N] [--json]

F (BH final dispatch on the case clock), C (contract certified), helpers certified/pending, BH RD/PC, M2-con RD/PC,
M2-con versus BH per original (earlier / later / same within 10 s; '-' when neither credits it), validity, fork flag,
and M2-con's extra cost (learner session = C s; cut-final session = dispatch -> end). BH times: the global cell's
credit, with a final's call-end time replaced by its per-target determination stamp (readcell.py, needs --ssh-host;
otherwise call end, marked '~'). M2-con times: the audit's recomputed credit (m2c audit.json), else the m2c record
(marked '?'). A fork is printed but must be reported separately (PROTOCOL.md), never pooled.
Amendment 2026-12-02: `late` = F_seen - F_file, where F_file = the writer-side mtime of the BH final's request.json /
base-script.tcl (the later one) on the case clock (from the v2 waiter's F_file log row, else `stat` over --ssh-host);
`w` = the waiter version (v1 = rp_con.py, v2 = rp_m2c2.py, waiter.json present). Affected draws are not adjusted.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
GT = HERE / "tools-global"
M2C = HERE / "m2c" / "cells"
CON = HERE / "con" / "cells"
CASES = ("add", "xori", "srai", "jalr", "bge", "sw")
SAME = 10.0
_spec = importlib.util.spec_from_file_location("p_readcell", GT / "readcell.py")
readcell = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(readcell)


def load(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def bh_times(cell, host):
    arms = ((cell.get("pair") or {}).get("arms") or {}).get("bh") or {}
    cred = {t: dict(v) for t, v in (arms.get("credited") or {}).items()}
    branch, fin = readcell.final_branch(cell)
    exact = {t: not str(v.get("stage", "")).startswith(("final", "cfinal")) for t, v in cred.items()}
    if host and branch and fin.get("dispatch_t") is not None:
        _, rows = readcell.stamps_rows(host, cell["server_cell"], f"final-{branch}", False)
        if rows:
            det, _ = readcell.determination(rows, fin["dispatch_t"])
            for t, v in cred.items():
                if str(v.get("stage", "")).startswith("final") and (det.get(t) or {}).get("verdict") == "proven":
                    v["t"], exact[t] = det[t]["case_clock_determined"], True
    return {t: (v.get("t") if v.get("t") is not None and v["t"] <= 1800 else None) for t, v in cred.items()}, exact


def cmp(a, b):
    if a is None and b is None:
        return "-"
    if b is None:
        return "M2c only"
    if a is None:
        return "BH only"
    return "same" if abs(a - b) <= SAME else ("earlier" if a < b else "later")


def f_file(m2c_dir, server_cell, final_dir, g0, host):
    for line in (m2c_dir / "wait.jsonl").read_text().splitlines() if (m2c_dir / "wait.jsonl").is_file() else []:
        r = json.loads(line)
        if r.get("event") == "F_file" and r.get("F_file") is not None:
            return r["F_file"]
    if not (host and final_dir and g0 is not None):
        return None
    d = shlex.quote(f"{server_cell}/{final_dir}")
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", host, f"ls -a {d} >/dev/null; date -r {d}/request.json +%s.%N; "
                        f"date -r {d}/base-script.tcl +%s.%N"], capture_output=True, text=True)
    try:
        return max(float(x) for x in p.stdout.split()) - g0
    except ValueError:
        return None


DRAWS_SHOWN = (1, 2, 3, 4)   # draw 4 exists only as xori-4 (technical repeat); absent roots are skipped


def row(case, draw, host):
    gdir = GT / "roots" / f"{case}-{draw}" / "client" / "cells" / f"rp-g-{case}-{draw}"
    cell = load(gdir / "cell.json")
    if cell is None:
        return None
    acc = load(gdir / "acceptance.json") or {}
    pair = cell.get("pair") or {}
    branch, fin = readcell.final_branch(cell)
    fork = pair.get("classification") == "paired_conditional"
    bh, bh_exact = bh_times(cell, host) if "elapsed_since_t0" in cell else ({}, {})
    m2c = load(M2C / f"rp-m2c-{case}-{draw}" / "m2c.json") or {}
    aud = load(M2C / f"rp-m2c-{case}-{draw}" / "audit.json")
    cred = ((aud or {}).get("recomputed") or {}).get("credit") or m2c.get("credit") or {}
    m = {t: (cred.get(t) or {}).get("offset_seconds") if (cred.get(t) or {}).get("credited") else None
         for t in ("rd", "pc")}
    al = m2c.get("alignment") or {}
    f2 = m2c.get("final") or {}
    pending = pair.get("naturally_pending") or []
    mdir = M2C / f"rp-m2c-{case}-{draw}"
    seen = m2c.get("seen") or {}
    g0 = readcell_epoch(cell.get("t0_utc"))
    ff = f_file(mdir, cell.get("server_cell"), seen.get("final_dir"), g0, host)
    out = {"case": case, "draw": draw, "F": fin.get("dispatch_t"), "C": al.get("C"),
           "helpers": f"{len(fin.get('certificates') or [])}/{len(pending)}", "fork": fork,
           "waiter": "v2" if (mdir / "waiter.json").is_file() else ("v1" if m2c else None),
           "F_file": ff, "F_seen": seen.get("F"),
           "late": (seen["F"] - ff) if ff is not None and seen.get("F") is not None else None,
           "BH": {t: bh.get(t) for t in ("rd", "pc")}, "BH_exact": bh_exact, "M2c": m,
           "M2c_source": "audit" if aud else ("record" if m2c else "none"),
           "vs": {t: cmp(m[t], bh.get(t)) for t in ("rd", "pc")},
           "valid": {"global": acc.get("technically_valid"), "m2c_audit": (aud or {}).get("ok"),
                     "m2c_outcome": m2c.get("outcome"), "m2c_final": f2.get("label") or f2.get("reason")},
           "cost": {"learner_session_s": al.get("C"),
                    "cut_final_session_s": (f2.get("end_case_clock") - f2["dispatch"]) if f2.get("launched")
                    and f2.get("end_case_clock") is not None else None,
                    "wait_after_max_F_C": al.get("wait_after_max_F_C"), "same_host": m2c.get("same_host")}}
    lab = str(out["valid"]["m2c_final"] or "")
    # Amendment 2026-12-02 03:00: an M2-con cut final lost to transport (ssh exit 255) makes the pair technically
    # invalid (no credit for either side of that pair); xori-4 is the single registered technical repeat of xori-3.
    out["pair_invalid"] = "transport" if lab.startswith("final_infrastructure_failure") else None
    out["repeat_of"] = "xori-3" if (case, draw) == ("xori", 4) else None
    return out


def readcell_epoch(utc):
    if not utc:
        return None
    import calendar
    import time
    return calendar.timegm(time.strptime(utc.rstrip("Z"), "%Y-%m-%dT%H:%M:%S"))


def fmt(x, exact=True):
    return "pending" if x is None else f"{x:.0f}" + ("" if exact else "~")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--ssh-host")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    rows = [r for c in CASES for d in DRAWS_SHOWN for r in [row(c, d, a.ssh_host)] if r]
    if a.json:
        print(json.dumps(rows, indent=1, sort_keys=True, default=str))
        return 0
    print("case-d   F     C     H(c/p) BH RD/PC        M2c RD/PC      vs RD / PC          valid(g,audit)  fork  cost(C, cut, wait)  w  late  pair")
    for r in rows:
        q = "" if r["M2c_source"] == "audit" else "?"
        print(f"{r['case']}-{r['draw']:<3} {fmt(r['F']):>5} {fmt(r['C']):>5} {r['helpers']:>6} "
              f"{fmt(r['BH']['rd'], r['BH_exact'].get('rd', True))}/{fmt(r['BH']['pc'], r['BH_exact'].get('pc', True)):<14}"
              f"{fmt(r['M2c']['rd'])}/{fmt(r['M2c']['pc'])}{q:<8} {r['vs']['rd']:>8} / {r['vs']['pc']:<9} "
              f"{r['valid']['global']},{r['valid']['m2c_audit']}  {'FORK' if r['fork'] else '-':<5} "
              f"{fmt(r['cost']['learner_session_s'])}, {fmt(r['cost']['cut_final_session_s'])}, "
              f"{fmt(r['cost']['wait_after_max_F_C'])}  {r['waiter'] or '-'}  "
              f"{'-' if r['late'] is None else format(r['late'], '.1f')}  "
              f"{('INVALID(' + r['pair_invalid'] + ')') if r['pair_invalid'] else ('repeat of ' + r['repeat_of'] if r['repeat_of'] else '-')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
