#!/usr/bin/env python3
"""Stage AD collector (client side, read only). No Jasper, no model.
Usage: python3 -I ad_show.py [--ssh-host eda-N] [--group primary|internal|both] [--json] [--save PREFIX]
       python3 -I ad_show.py --from-primary <collect.json> [--from-internal <collect.json>]
Runs `ad_server.py collect --group G` on the host and prints one table PER GROUP (never pooled):
  primary  = helper sets whose helpers do not name rf_ram_if internals (registered Stage AD group);
  internal = internal-naming group (helpers name rf_ram_if.rgnt / rreq_r; not a pure rf_ram_if cut).
Per helper set and original (RD, PC): first valid run on the rf_ram_if cut and, beside it, the repeat (second valid
run, call id ...-a2 normally): status (proved / pending / cex = abstract counterexample) and seconds from prove_start
to the determination stamp; Stage AA's four values (connected stored / repeat, rf_ram cut stored / repeat; '—' =
pending at the stored limit); the stored dispatch offset of the draw's M2-con final; offset + first-run seconds.
Stage AA values come from stage-aa/summary-final.json (local, read only)."""
import json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
L = os.path.dirname(os.path.dirname(HERE))
args = sys.argv[1:]
opt = lambda k, d=None: args[args.index(k) + 1] if k in args else d
host = opt("--ssh-host", "eda-1")
want = opt("--group", "both")
groups = ["primary", "internal"] if want == "both" else [want]
TITLE = {"primary": "Primary group (helpers do not name rf_ram_if internals)",
         "internal": "Internal-naming group (helpers name rf_ram_if internals; NOT a pure rf_ram_if cut; separate)"}

aa = {}
for r in json.load(open(os.path.join(L, "stage-aa", "summary-final.json")))["rows"]:
    aa[(r["case_draw"], r["original"])] = r


def site_root():
    try:
        root = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
    except OSError:
        root = ""
    if not root.startswith("/"):
        raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
    return root


def get(g):
    if opt("--from-" + g):
        return json.load(open(opt("--from-" + g)))
    FP = site_root()
    AD = FP + "/artifacts/boundary-rfram-20261201/stage-ad"
    out = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", host,
                          "cd /; python3 -I %s/tools/ad_server.py collect --group %s" % (AD, g)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def f(x):
    if x is None:
        return "—"
    return "%.1f" % x if x < 100 else "%d" % round(x)


def stat(res, o):
    if not res:
        return None, None
    v = (res["times"] or {}).get(o) or {}
    st = v.get("status", "pending")
    return {"proven": "proved", "cex": "cex", "pending": "pending"}.get(st, st), v.get("s")


def rows_of(doc):
    rows = []
    for s in doc["sets"]:
        res = s.get("results") or ([s["result"]] if s.get("result") else [])
        live = [c["tag"] for c in s["attempts"] if c["state"] == "running"]
        for o in ("RD", "PC"):
            a = aa.get((s["set_id"], o), {})
            runs = []
            for r in res[:2]:
                st, sec = stat(r, o)
                runs.append({"tag": r["tag"], "status": st, "s": sec, "host": (r.get("call") or {}).get("host")})
            st1, s1 = (runs[0]["status"], runs[0]["s"]) if runs else (None, None)
            rows.append({"set_id": s["set_id"], "original": o, "state": s["state"], "runs": runs, "live": live,
                         "limit_s": s["limit_s"], "offset_s": s["offset_s"],
                         "composed_s": (s["offset_s"] + s1) if (s1 is not None and st1 == "proved") else None,
                         "aa_connected": [(a.get("stored") or {}).get("bh"), (a.get("repeat") or {}).get("bh")],
                         "aa_rf_ram_cut": [(a.get("stored") or {}).get("cut"), (a.get("repeat") or {}).get("cut")],
                         "invalid": [(c["tag"], c["notes"]) for c in s["attempts"] if c.get("valid") is False]})
    return rows


def cell(r, i):
    if len(r["runs"]) > i:
        x = r["runs"][i]
        return "%s %s" % (x["status"], f(x["s"])) if x["status"] != "pending" else "pending"
    if r["live"] and len(r["runs"]) == i:
        return "running"
    return "not run" if i == 0 else "—"


out = {}
for g in groups:
    doc = get(g)
    if opt("--save"):
        json.dump(doc, open("%s-%s.json" % (opt("--save"), g), "w"), indent=1, sort_keys=True)
    rows = rows_of(doc)
    out[g] = {"rows": rows, "excluded": doc["excluded"]}
    if "--json" in args:
        continue
    print("\n### %s\n" % TITLE[g])
    print("| Helper set | Orig. | rf_ram_if cut, run 1 (s) | rf_ram_if cut, repeat (s) | connected (AA ×2) | "
          "rf_ram cut (AA ×2) | M2-con offset | offset + run 1 | limit |")
    print("|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        print("| %s | %s | %s | %s | %s / %s | %s / %s | %d | %s | %d |" % (
            r["set_id"], r["original"], cell(r, 0), cell(r, 1), f(r["aa_connected"][0]), f(r["aa_connected"][1]),
            f(r["aa_rf_ram_cut"][0]), f(r["aa_rf_ram_cut"][1]), round(r["offset_s"]), f(r["composed_s"]), r["limit_s"]))
    for r in rows:
        if r["original"] == "RD":
            for tag, n in r["invalid"]:
                print("invalid attempt %s: %s" % (tag, "; ".join(n)))
    if g == "primary":
        print("excluded from this group: " + ", ".join(x["set_id"] for x in doc["excluded"]))
if "--json" in args:
    print(json.dumps(out, indent=1))
