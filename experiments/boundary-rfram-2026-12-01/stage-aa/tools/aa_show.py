"""Stage AA summary reader (client side, read only). No Jasper, no model.
Usage: python3 -I aa_show.py [--ssh-host eda-N] [--json] [--from <collect.json>]
Runs `aa_server.py collect` on the host (or reads a saved collect output) and prints the reading fixed in
PROTOCOL.md: per case-draw and original, final-only seconds on the cut (M2-con) versus connected (BH), stored and
repeat; class; |repeat - stored| per (helper set, location); the 10 % quoting rule; counts over case-draws.
"""
import json, os, subprocess, sys


def site_root():
    try:
        root = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
    except OSError:
        root = ""
    if not root.startswith("/"):
        raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
    return root


args = sys.argv[1:]
host = args[args.index("--ssh-host") + 1] if "--ssh-host" in args else "eda-1"
if "--from" in args:
    doc = json.load(open(args[args.index("--from") + 1]))
else:
    FP = site_root()
    AA = FP + "/artifacts/boundary-rfram-20261201/stage-aa"
    out = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", host,
                          "python3 -I %s/tools/aa_server.py collect --inv %s/inventory.json" % (AA, AA)],
                         capture_output=True, text=True, check=True).stdout
    doc = json.loads(out)

by = {}
for r in doc["rows"]:
    by.setdefault(r["case_draw"], {})[r["loc"]] = r
order = []
for r in doc["rows"]:
    if r["case_draw"] not in order:
        order.append(r["case_draw"])


def val(t, o):
    if t is None:
        return None
    return (t.get(o) or {}).get("s")   # None = pending (not determined before the run ended)


def agree(a, b):
    return a is not None and b is not None and abs(a - b) <= 0.10 * max(a, b)


def fmt(x):
    return "pend" if x is None else ("%.1f" % x)


rows, counts = [], {}
for cd in order:
    bh, cut = by[cd].get("bh"), by[cd].get("cut")
    done = all(x and x["state"] == "ended" for x in (bh, cut))
    valid = done and bh["valid"] and cut["valid"]
    for o in ("RD", "PC"):
        sb, sc = val(bh["stored"], o), val(cut["stored"], o)
        rb = val(bh["repeat"], o) if valid else None
        rc = val(cut["repeat"], o) if valid else None
        shown = {"bh": fmt(rb) if valid else "-", "cut": fmt(rc) if valid else "-"}
        if not done:
            cls = "not run yet (%s/%s)" % (bh["state"], cut["state"])
        elif not valid:
            cls = "invalid repeat: " + "; ".join(bh["notes"] + cut["notes"])
        elif None in (sb, sc, rb, rc):
            cls = "pending somewhere"
        elif sc < sb and rc < rb:
            cls = "cut faster in both"
        elif sb < sc and rb < rc:
            cls = "connected faster in both"
        else:
            cls = "mixed"
        noise = {"bh": abs(rb - sb) if None not in (rb, sb) else None,
                 "cut": abs(rc - sc) if None not in (rc, sc) else None}
        quote = {"bh": agree(sb, rb), "cut": agree(sc, rc)}
        if valid:
            counts.setdefault(o, {}).setdefault(cls, 0)
            counts[o][cls] += 1
        rows.append({"case_draw": cd, "original": o, "stored": {"bh": sb, "cut": sc}, "repeat": {"bh": rb, "cut": rc},
                     "class": cls, "_shown": shown, "noise_abs_s": noise, "quotable_10pct": quote,
                     "status": {"stored_bh": (bh["stored"].get(o) or {}).get("status"),
                                "stored_cut": (cut["stored"].get(o) or {}).get("status"),
                                "repeat_bh": ((bh["repeat"] or {}).get(o) or {}).get("status"),
                                "repeat_cut": ((cut["repeat"] or {}).get(o) or {}).get("status")}})

if "--json" in args:
    for r in rows:
        r.pop("_shown")
    print(json.dumps({"rows": rows, "counts_over_case_draws": counts,
                      "runs": [{k: r.get(k) for k in ("tag", "state", "valid", "notes", "call", "runner_outcome",
                                                     "width_readback", "jobs_evidence", "run_dir")} for r in doc["rows"]]},
                     indent=1, sort_keys=True))
    sys.exit(0)

print("Stage AA: final-only seconds from proof start to determination (no averaging across cases)")
print("%-8s %-3s | %9s %9s | %9s %9s | %-26s | %8s %8s | %s" % ("case", "org", "BH st", "cut st", "BH rep", "cut rep",
                                                               "class", "|dBH|", "|dcut|", "quotable (10 %)"))
for r in rows:
    q = ",".join(k for k in ("bh", "cut") if r["quotable_10pct"][k]) or "-"
    print("%-8s %-3s | %9s %9s | %9s %9s | %-26s | %8s %8s | %s" % (
        r["case_draw"], r["original"], fmt(r["stored"]["bh"]), fmt(r["stored"]["cut"]), r["_shown"]["bh"],
        r["_shown"]["cut"], r["class"][:26], fmt(r["noise_abs_s"]["bh"]) if r["noise_abs_s"]["bh"] is not None else "-",
        fmt(r["noise_abs_s"]["cut"]) if r["noise_abs_s"]["cut"] is not None else "-", q))
print("\nCounts over case-draws with a valid repeat pair:")
for o in ("RD", "PC"):
    print("  %s: %s" % (o, json.dumps(counts.get(o, {}), sort_keys=True)))
st = {}
for r in doc["rows"]:
    st[r["state"]] = st.get(r["state"], 0) + 1
print("\nRuns: %s; invalid: %s" % (json.dumps(st, sort_keys=True),
                                   [r["tag"] for r in doc["rows"] if r["valid"] is False]))
