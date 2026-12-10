#!/usr/bin/env python3
"""Which stored runs are the B0 / BC / M1 columns of Table 1 (report-2026-12-03/REPORT.md)? Zero model, zero Jasper.

  python3 -B tools/table1_sources.py [--ssh-host eda-2] [--no-ssh]

For every case and property, the three values of the B0, BC and M1 columns of Table 1 are compared, as a multiset of
whole seconds ("—" = not credited), with the credited times of the candidate records:
  BC / M1: the local cell records (cells/<cell>/fresh.json credit, case-clock seconds) of Stage I (ri-*) and Stage O
           (ro-*) for add xori srai jalr sw bge, Stage U / Z (ru-*-1, ru-*-2) for andi sb slt, Stage AI (rai-*-3);
  B0:      the b0.json determination stamps (classification.targets.*.determined_seconds_from_anchor <= 1800) of the
           nominal-1,800 s calls Stage G1 (b0-1800-calls; add xori srai jalr sw bge) or Stage U (b0-1800-calls; andi sb
           slt), Stage Z (b0-1800-r2-calls) or Stage T (calls/xori-1800-rep), and Stage AI (b0-1800-r3-calls), read
           over ssh (read only).
Writes preflight/table1-sources.json; prints one line per column and case.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent
W = STAGE.parent.parent
L = W / "boundary-rfram-2026-12-01"
REPORT = W.parent / "report" / "REPORT.md"
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
AR = FP + "/artifacts/boundary-rfram-20261201"
CASES = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
OLD6 = CASES[:6]


def table1():
    rows, on = {}, False
    for line in REPORT.read_text().splitlines():
        if line.startswith("**Table 1."):
            on = True
        elif on and line.startswith("| ") and not line.startswith("| Case") and not line.startswith("| **"):
            f = [x.strip() for x in line.strip("|").split("|")]
            if len(f) == 7 and f[0].lower() in CASES:
                for col, val in zip(("B0", "BC", "M1"), f[2:5]):
                    rows[(col, f[0].lower(), f[1].lower())] = sorted(
                        (None if v.strip() in ("—", "n.a.") else int(v.replace(",", "")) for v in val.split("/")),
                        key=lambda x: (x is None, x or 0))
        elif on and line.startswith("Reading rule"):
            break
    return rows


def local_cells(arm, case):
    pats = ([L / "stage-i/cells", "ri"], [L / "stage-o/cells", "ro"]) if case in OLD6 else ([L / "stage-u/cells", "ru"],)
    out = []
    for folder, prefix in list(pats) + [(L / "stage-ai/cells", "rai")]:
        for p in sorted(folder.glob(f"{prefix}-{arm}-{case}-*/fresh.json")):
            rec = json.loads(p.read_text())
            cr = rec.get("credit") or {}
            out.append({"cell": rec["cell"], "outcome": rec.get("outcome"),
                        **{t: (round(cr[t]["offset_seconds"]) if (cr.get(t) or {}).get("credited") else None)
                           for t in ("rd", "pc")}})
    return out


def b0_records(host):
    paths = {}
    for c in CASES:
        first = f"{AR}/stage-g1/b0-1800-calls/{c}" if c in OLD6 else f"{AR}/stage-u/b0-1800-calls/{c}"
        paths[c] = [("first", first), ("second", f"{AR}/stage-z/b0-1800-r2-calls/{c}"),
                    ("second-T", f"{AR}/stage-t/calls/{c}-1800-rep"), ("third", f"{AR}/stage-ai/b0-1800-r3-calls/{c}")]
    code = r'''
import json, re, sys
out = {}
for c, items in json.loads(sys.argv[1]).items():
    for name, d in items:
        try:
            call = json.load(open(d + "/call.json"))
        except Exception:
            continue
        m = re.search(r"--out (\S+) ", call.get("command", ""))
        try:
            b0 = json.load(open(m.group(1) + "/b0.json"))
        except Exception:
            b0 = {}
        t = {}
        for full, v in ((b0.get("classification") or {}).get("targets") or {}).items():
            k = {"o_rd_wdata_match": "rd", "o_pc_wdata_match": "pc"}.get(full.split(".")[-1])
            s = v.get("determined_seconds_from_anchor")
            t[k] = round(s) if k and s is not None and v.get("label") in ("proven", "proved") and s <= 1800 else None
        out.setdefault(c, []).append({"run": name, "dir": d, "seconds": call.get("nominal_seconds"),
                                      "jobs": call.get("engine_jobs"), "head": (call.get("worktree_head") or "")[:8],
                                      "rc": call.get("rc"), "audit_rc": call.get("audit_rc"), **t})
print(json.dumps(out))
'''
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host, "python3 - " +
                        "'" + json.dumps(paths) + "'"], input=code, capture_output=True, text=True, timeout=180)
    return json.loads(r.stdout)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--ssh-host", default="eda-2")
    p.add_argument("--no-ssh", action="store_true")
    a = p.parse_args()
    t1 = table1()
    out = {"report": str(REPORT.relative_to(W.parent)), "columns": {}, "all_match": True}
    b0 = {} if a.no_ssh else b0_records(a.ssh_host)
    for case in CASES:
        for col, arm in (("BC", "bc"), ("M1", "m1r"), ("B0", None)):
            recs = local_cells(arm, case) if arm else b0.get(case, [])
            if col == "B0" and a.no_ssh:
                continue
            for t in ("rd", "pc"):
                want = t1[(col, case, t)]
                got = sorted((r[t] for r in recs), key=lambda x: (x is None, x or 0))
                w2 = sorted(want, key=lambda x: (x is None, x or 0))
                # whole seconds; the report rounded from 0.1 s values, so a 1 s difference is rounding, not a mismatch
                match = len(w2) == len(got) and all((x is None and y is None) or (x is not None and y is not None and
                                                                                  abs(x - y) <= 1) for x, y in zip(w2, got))
                out["columns"][f"{col} {case} {t}"] = {"table1": want, "records": got, "match": match,
                                                       "sources": [r.get("cell") or r.get("run") for r in recs]}
                out["all_match"] = out["all_match"] and match
            out["columns"][f"{col} {case} sources"] = recs
    (STAGE / "preflight").mkdir(exist_ok=True)
    (STAGE / "preflight" / "table1-sources.json").write_text(json.dumps(out, indent=1) + "\n")
    for k, v in out["columns"].items():
        if k.endswith("sources"):
            continue
        print(("ok  " if v["match"] else "DIFF"), k, "table", v["table1"], "records", v["records"], v["sources"])
    print("ALL MATCH" if out["all_match"] else "SOME DIFFER")
    return 0 if out["all_match"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
