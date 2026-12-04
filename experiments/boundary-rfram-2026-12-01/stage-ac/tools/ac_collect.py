#!/usr/bin/env python3
"""Stage AC reader (zero Jasper, zero model): pulls every pairs/*/result.json and the stored diagonal over ssh and
prints the matrix and the per-source / per-target counts as Markdown (or --json).

    python3 ac_collect.py [--host eda-3] [--json]
"""
import json
import subprocess
import sys

SERVER = r'''
import json, glob, os
from pathlib import Path
try:
    SITE_ROOT = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    SITE_ROOT = ""
if not SITE_ROOT.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
A = Path(SITE_ROOT + "/artifacts/boundary-rfram-20261201")
out = {"pairs": {}, "diag": {}}
for f in sorted(glob.glob(str(A / "stage-ac/pairs/*/result.json"))):
    r = json.loads(Path(f).read_text())
    out["pairs"][Path(f).parent.name] = r
for f in sorted(glob.glob(str(A / "stage-ac/pairs/*/error.txt"))):
    out["pairs"].setdefault(Path(f).parent.name, {})["error"] = Path(f).read_text()
for c in ("add", "xori", "srai", "jalr", "sw", "bge"):
    s = json.loads((A / "stage-ac/sets" / f"{c}.json").read_text())
    names = sorted(s["names"])
    job = A / "stage-x/cells" / f"rx-bc-{c}-rcasf-n10-1" / "job"
    rows = []
    for d in sorted(job.glob("phases/consumer-*")):
        rec = json.loads((d / "record.json").read_text())
        if sorted(x["name"] for x in rec.get("contracts", [])) == names:
            rows.append({"phase": d.name, "cut_valid": rec.get("cut_valid"),
                         "targets": {t: v.get("verdict") for t, v in rec.get("targets", {}).items()}})
    out["diag"][c] = {"n": s["n"], "consumers_with_whole_set": rows}
print(json.dumps(out, default=str))
'''

SRC = ["add", "xori", "jalr", "sw", "bge", "srai"]
TGT = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
STORED = TGT[:6]
SHORT = {"proved": "proved", "pending": "pending", "abstract_cex_unresolved": "cex", None: "—"}


def fetch(host):
    done = subprocess.run(["ssh", "-o", "BatchMode=yes", host, "python3", "-B", "-"], input=SERVER,
                          capture_output=True, text=True, timeout=300)
    if done.returncode:
        raise SystemExit(done.stderr[-800:])
    return json.loads(done.stdout)


def outcome(t):
    v = SHORT.get(t.get("verdict"), t.get("verdict"))
    if v == "cex":
        rep = (t.get("replay") or {}).get("verdict")
        cls = (t.get("cex_class") or {}).get("class")
        v = f"cex ({'spurious' if rep == 'spurious_for_this_projection' else rep}; {cls})"
    return v


def cell_row(data, s, t):
    if s == t:
        d = data["diag"].get(s)
        if not d:
            return None
        rows = d["consumers_with_whole_set"]
        last = rows[-1] if rows else None
        if not last:
            return {"cert": "own", "rd": "—", "pc": "—", "clean": None, "diag": True}
        tv = last["targets"]
        clean = last["cut_valid"] and all(v != "abstract_cex_unresolved" for v in tv.values())
        return {"cert": f"own ({d['n']})", "rd": SHORT.get(tv.get("rd")), "pc": SHORT.get(tv.get("pc")),
                "clean": clean, "diag": True, "phase": last["phase"]}
    r = data["pairs"].get(f"{s}-on-{t}")
    if not r or "recert" not in r:
        return {"cert": "not run" if not r else "error", "rd": "", "pc": "", "clean": None,
                "error": (r or {}).get("error")}
    rc = r["recert"]
    cert = f"{rc['proved']}/{r['n']}" + ("" if rc["valid"] else " (invalid)")
    if not rc["all_proved"]:
        bad = [k for k, v in rc["laws"].items() if v["verdict"] != "proved"]
        return {"cert": cert, "rd": "skipped", "pc": "skipped", "clean": None, "failing": bad,
                "failing_verdicts": {k: rc["laws"][k]["verdict"] for k in bad}}
    c = r.get("consumer")
    if not c:
        return {"cert": cert, "rd": "?", "pc": "?", "clean": None}
    return {"cert": cert, "rd": outcome(c["targets"]["rd"]), "pc": outcome(c["targets"]["pc"]),
            "clean": r.get("clean"), "cut_valid": c.get("cut_valid")}


def main(argv):
    host = argv[argv.index("--host") + 1] if "--host" in argv else "eda-3"
    data = fetch(host)
    m = {(s, t): cell_row(data, s, t) for s in SRC for t in TGT}
    if "--json" in argv:
        print(json.dumps({"matrix": {f"{s}-on-{t}": v for (s, t), v in m.items()}, "raw": data}, indent=1,
                         default=str))
        return
    yn = {True: "yes", False: "no", None: "—"}
    print("| Source set | Target | Re-certified | RD | PC | Clean |")
    print("|---|---|---|---|---|---|")
    for s in SRC:
        for t in TGT:
            v = m[(s, t)]
            if v is None:
                continue
            print(f"| {s.upper()} | {t.upper()}{' (own, stored)' if v.get('diag') else ''} | {v['cert']} | "
                  f"{v['rd']} | {v['pc']} | {yn[v['clean']]} |")
    print()
    print("| Source set | Laws | Fully re-certified (foreign targets) | Clean, stored-cell targets (own counted) | "
          "Clean, new targets | Viable by the rule |")
    print("|---|---|---|---|---|---|")
    for s in SRC:
        foreign = [t for t in TGT if t != s]
        cert = sum(1 for t in foreign if m[(s, t)] and m[(s, t)]["cert"].split("/")[0] == m[(s, t)]["cert"].split(
            "/")[-1].split(" ")[0])
        ran = sum(1 for t in foreign if m[(s, t)] and "/" in m[(s, t)]["cert"])
        clean_st = sum(1 for t in STORED if m[(s, t)] and m[(s, t)]["clean"])
        clean_new = sum(1 for t in TGT[6:] if m[(s, t)] and m[(s, t)]["clean"])
        allcert_st = all(m[(s, t)] and (m[(s, t)].get("diag") or m[(s, t)]["cert"].startswith(
            f"{m[(s, t)]['cert'].split('/')[-1]}/")) for t in STORED)
        n = data["diag"][s]["n"]
        print(f"| {s.upper()}{' (not converged)' if s == 'srai' else ''} | {n} | {cert} of {ran} run | "
              f"{clean_st} of 6 | {clean_new} of 3 | {'yes' if clean_st >= 5 and allcert_st else 'no'} |")
    print()
    print("| Target | Foreign sources giving a clean cut | Which |")
    print("|---|---|---|")
    for t in TGT:
        which = [s.upper() for s in SRC if s != t and m[(s, t)] and m[(s, t)]["clean"]]
        print(f"| {t.upper()} | {len(which)} of {len([s for s in SRC if s != t])} | {', '.join(which) or '—'} |")
    fails = {f"{s}-on-{t}": v.get("failing_verdicts") for (s, t), v in m.items() if v and v.get("failing")}
    if fails:
        print("\nLaws not re-certified:", json.dumps(fails, indent=1))
    errs = {f"{s}-on-{t}": v.get("error") for (s, t), v in m.items() if v and v.get("error")}
    if errs:
        print("\nErrors:", json.dumps(errs, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
