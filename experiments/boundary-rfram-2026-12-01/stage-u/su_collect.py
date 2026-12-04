#!/usr/bin/env python3
"""Stage U compact collector (read only; zero Jasper, zero model). One block per new case (andi, sb, slt):

  python3 -B stage-u/su_collect.py [--ssh-host eda-N] [--json] [--pool]

  B0      stage-u/b0-<S>/serv_insn_<c>/b0.json on the server (needs --ssh-host), S = 1800 and 3600 nominal: per
          target the B0 entry's label and determination seconds from its anchor; credited = proven inside 1,800 s.
  BC/M1R  stage-u/cells/ru-<bc|m1r>-<c>-<d>/fresh.json credit (case clock); validity from stage-u/reports/<cell>.json
          when ru_show.py has written it, else marked '?'. M1 vs BC per original: earlier / later / same (<= 10 s) /
          one arm only / '-'.
  BH/M2c  stage-p/collect.py's row() (loaded unchanged; its three id literals re-tagged rp-g- / rp-m2c- -> ru-g- /
          ru-m2c- by retag.py; its GT / M2C / CON -> stage-u), so BH times use the same determination-stamp reading
          (--ssh-host) and M2-con times the audit (else '?').
  --pool  adds counts only (credited inside 1,800 s per arm and original, and the M1-vs-BC / M2c-vs-BH tallies) for
          the six existing cases beside the new cases alone and both together. Six: BC/M1R = the Stage I (ri-) and
          Stage O (ro-) fresh cells, a -2 replacing its -1 (the one technical repeat); BH/M2c = the Stage P rows present
          locally, a pair flagged invalid (xori-3) or a fork excluded from the counts and listed in rows_listed (the
          Stage M replayed draw is not included). New: ru- cells and ru-g / ru-m2c rows by the same rules. The operator
          may restate the denominators; this only counts.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

U = Path(__file__).resolve().parent
L = U.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(U / "tools"))
import retag  # noqa: E402

NEW = ("andi", "sb", "slt")
SIX = ("add", "xori", "srai", "jalr", "bge", "sw")
T = {"rd": "<embedded>::testbench.checker_inst.o_rd_wdata_match", "pc": "<embedded>::testbench.checker_inst.o_pc_wdata_match"}
TOTAL, SAME = 1800.0, 10.0


def load(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def _collect(gt, m2c, con, tag_g, tag_m):
    spec = importlib.util.spec_from_file_location(f"collect_{tag_g}", L / "stage-p" / "collect.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.GT, m.M2C, m.CON = gt, m2c, con
    if tag_g != "rp-g":
        m.row = retag.retag(m.row, [('f"rp-g-', f'f"{tag_g}-', 1), ('f"rp-m2c-', f'f"{tag_m}-', 3)])
    return m


def cmp(a, b, first="M1", second="BC"):
    """a (first arm) versus b (second arm): earlier / later / same within 10 s / '<arm> only' / '-'."""
    if a is None and b is None:
        return "-"
    if b is None:
        return f"{first} only"
    if a is None:
        return f"{second} only"
    return "same" if abs(a - b) <= SAME else ("earlier" if a < b else "later")


def site_root():
    try:
        root = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
    except OSError:
        root = ""
    if not root.startswith("/"):
        raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
    return root


def b0_rows(host):
    if not host:
        return {}
    FP = site_root()
    SA = FP + "/artifacts/boundary-rfram-20261201/stage-u"
    cmd = "; ".join(f"echo @@{s}/{c}; cat {SA}/b0-{s}/serv_insn_{c}/b0.json 2>/dev/null; echo"
                    for s in (1800, 3600) for c in NEW)
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", host, "ls -a " + SA + " >/dev/null 2>&1; " + cmd],
                       capture_output=True, text=True, timeout=120)
    out, key, buf = {}, None, []
    for line in p.stdout.splitlines() + ["@@end"]:
        if line.startswith("@@"):
            if key and "".join(buf).strip():
                try:
                    out[key] = json.loads("\n".join(buf))
                except ValueError:
                    out[key] = {"_unreadable": True}
            key, buf = line[2:], []
        else:
            buf.append(line)
    rows = {}
    for k, b in out.items():
        c = (b.get("classification") or {}) if isinstance(b, dict) else {}
        tg = {}
        for t, name in T.items():
            e = (c.get("targets") or {}).get(name) or {}
            s = e.get("determined_seconds_from_anchor")
            tg[t] = {"label": e.get("label"), "t": s,
                     "credited_1800": e.get("label") == "proven" and s is not None and s <= TOTAL}
        rows[k] = {"status": b.get("status"), "case_label": c.get("case_label"), "engine_jobs": c.get("engine_jobs"),
                   "problems": c.get("problems"), "targets": tg}
    return rows


def local_cell(stage, cell):
    rec = load(L / stage / "cells" / cell / "fresh.json")
    if rec is None:
        return None
    rep = load(L / stage / "reports" / f"{cell}.json")
    cred = rec.get("credit") or {}
    t = {x: ((cred.get(x) or {}).get("offset_seconds") if (cred.get(x) or {}).get("credited") else None)
         for x in ("rd", "pc")}
    return {"cell": cell, "outcome": rec.get("outcome"), "t": t, "audited": rep is not None,
            "report_outcome": (rep or {}).get("outcome"), "lane_released": (rep or {}).get("lane_released"),
            "attributed": ((rep or {}).get("attribution") or {}).get("attributed")}


def fmt(x, mark=""):
    return "pending" if x is None else f"{x:.0f}{mark}"


def tally(pairs):
    out = {}
    for v in pairs:
        out[v] = out.get(v, 0) + 1
    return out


m2 = _collect(U / "tools-global", U / "m2c" / "cells", U / "con" / "cells", "ru-g", "ru-m2c")


def collect(host):
    b0 = b0_rows(host)
    res = []
    for c in NEW:
        blk = {"case": c, "B0": {s: b0.get(f"{s}/{c}") for s in ("1800", "3600")}, "local": [], "global": []}
        for d in (1, 2):
            bc, m1 = local_cell("stage-u", f"ru-bc-{c}-{d}"), local_cell("stage-u", f"ru-m1r-{c}-{d}")
            if bc or m1:
                blk["local"].append({"draw": d, "BC": bc, "M1R": m1,
                                     "M1_vs_BC": {t: cmp((m1 or {}).get("t", {}).get(t), (bc or {}).get("t", {}).get(t))
                                                  for t in ("rd", "pc")}})
            r = m2.row(c, d, host)
            if r:
                blk["global"].append(r)
        res.append(blk)
    return res


def pool(host=None):
    """Counts only. Six existing cases: Stage O local cells (ro-*, reports) and Stage P rows (plain collect.py)."""
    p6 = _collect(L / "stage-p" / "tools-global", L / "stage-p" / "m2c" / "cells", L / "stage-p" / "con" / "cells",
                  "rp-g", "rp-m2c")

    def local_draws(stage, prefix, c, lab, draws):
        """The cells of one (stage, case, arm): a -2 supersedes its -1 (the one technical repeat); other draws kept."""
        got = {d: local_cell(stage, f"{prefix}-{lab}-{c}-{d}") for d in draws}
        if got.get(2):
            got.pop(1, None)
        return [x for x in got.values() if x]

    def counts(cases, locals_, rowfn, draws):
        n = {"BC": {"rd": 0, "pc": 0, "cells": 0}, "M1R": {"rd": 0, "pc": 0, "cells": 0},
             "BH": {"rd": 0, "pc": 0, "rows": 0}, "M2c": {"rd": 0, "pc": 0, "rows": 0}, "M1_vs_BC": [],
             "M2c_vs_BH": [], "rows_listed": []}
        for c in cases:
            for stage, prefix, ldraws in locals_:
                cells = {arm: local_draws(stage, prefix, c, lab, ldraws) for arm, lab in (("BC", "bc"), ("M1R", "m1r"))}
                for arm, xs in cells.items():
                    for x in xs:
                        n[arm]["cells"] += 1
                        for t in ("rd", "pc"):
                            n[arm][t] += x["t"][t] is not None
                for bc, m1 in zip(cells["BC"], cells["M1R"]):
                    n["M1_vs_BC"] += [cmp(m1["t"][t], bc["t"][t]) for t in ("rd", "pc")]
            for d in draws:
                r = rowfn(c, d, host)
                if r:
                    n["rows_listed"].append({"case": c, "draw": d, "valid": r["valid"], "pair_invalid": r["pair_invalid"],
                                             "repeat_of": r["repeat_of"], "fork": r["fork"]})
                    if r["pair_invalid"] or r["fork"]:
                        continue
                    n["BH"]["rows"] += 1
                    n["M2c"]["rows"] += 1
                    for t in ("rd", "pc"):
                        n["BH"][t] += r["BH"][t] is not None
                        n["M2c"][t] += r["M2c"][t] is not None
                    n["M2c_vs_BH"] += [r["vs"][t] for t in ("rd", "pc")]
        n["M1_vs_BC"], n["M2c_vs_BH"] = tally(n["M1_vs_BC"]), tally(n["M2c_vs_BH"])
        return n
    six = counts(SIX, (("stage-i", "ri", (1, 2)), ("stage-o", "ro", (1, 2))), p6.row, (1, 2, 3, 4))
    new = counts(NEW, (("stage-u", "ru", (1, 2)),), m2.row, (1, 2))
    both = {}
    for arm in ("BC", "M1R", "BH", "M2c"):
        both[arm] = {k: six[arm][k] + new[arm][k] for k in six[arm]}
    for k in ("M1_vs_BC", "M2c_vs_BH"):
        both[k] = {v: six[k].get(v, 0) + new[k].get(v, 0) for v in set(six[k]) | set(new[k])}
    return {"six_existing": six, "new_alone": new, "pooled_counts": both,
            "note": "counts only; per-original credit inside 1,800 s (local cells: recorded credit, audited or not); "
                    "forks and invalid pairs excluded from BH/M2c counts and listed in rows_listed"}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--ssh-host")
    p.add_argument("--json", action="store_true")
    p.add_argument("--pool", action="store_true")
    a = p.parse_args(argv)
    res = collect(a.ssh_host)
    out = {"new_cases": res}
    if a.pool:
        out["pool"] = pool(a.ssh_host)
    if a.json:
        print(json.dumps(out, indent=1, sort_keys=True, default=str))
        return 0
    for blk in res:
        print(f"== {blk['case']}")
        for s, b in blk["B0"].items():
            if b:
                tg = b["targets"]
                print(f"  B0 nominal {s}: RD {tg['rd']['label']} {fmt(tg['rd']['t'])}  PC {tg['pc']['label']} "
                      f"{fmt(tg['pc']['t'])}  (credited<=1800: RD {tg['rd']['credited_1800']}, PC {tg['pc']['credited_1800']})"
                      f"  status {b['status']}")
            else:
                print(f"  B0 nominal {s}: none" + ("" if a.ssh_host else " (needs --ssh-host)"))
        for r in blk["local"]:
            def one(x):
                if not x:
                    return "none"
                q = "" if x["audited"] else "?"
                return f"RD {fmt(x['t']['rd'], q)} PC {fmt(x['t']['pc'], q)} ({x['outcome']})"
            print(f"  d{r['draw']} BC  {one(r['BC'])}\n     M1R {one(r['M1R'])}   M1 vs BC: RD {r['M1_vs_BC']['rd']}, "
                  f"PC {r['M1_vs_BC']['pc']}")
        for r in blk["global"]:
            q = "" if r["M2c_source"] == "audit" else "?"
            print(f"  d{r['draw']} BH  RD {fmt(r['BH']['rd'], '' if r['BH_exact'].get('rd', True) else '~')} "
                  f"PC {fmt(r['BH']['pc'], '' if r['BH_exact'].get('pc', True) else '~')}   "
                  f"M2c RD {fmt(r['M2c']['rd'], q)} PC {fmt(r['M2c']['pc'], q)}   vs RD {r['vs']['rd']}, PC {r['vs']['pc']}"
                  f"   F {fmt(r['F'])} C {fmt(r['C'])} H {r['helpers']}  valid {r['valid']['global']},"
                  f"{r['valid']['m2c_audit']}  w {r['waiter'] or '-'}  {'FORK' if r['fork'] else ''}"
                  f"{' INVALID(' + r['pair_invalid'] + ')' if r['pair_invalid'] else ''}")
    if a.pool:
        print(json.dumps(out["pool"], indent=1, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
