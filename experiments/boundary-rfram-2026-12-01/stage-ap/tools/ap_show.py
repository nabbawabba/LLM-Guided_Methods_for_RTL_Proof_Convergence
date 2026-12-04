#!/usr/bin/env python3
"""Stage AP reader (server side, Python 3.9; no model, no Jasper). Reads $AP/results.json (ap_server.py admit),
$AP/regen.json and, when present, $AP/p3.json, and prints per round and variant: the number of candidates, their ids
(phrases), whether any constrains the PC's low bits (and whether it blocks the stored CTI), then the registered counts.

  python3 -I ap_show.py [--json]
Run from the client: ssh eda-3 "python3 -I $AP/tools/ap_show.py"
"""
import json, os, sys
from pathlib import Path


def site_root():
    try:
        root = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
    except OSError:
        root = ""
    if not root.startswith("/"):
        raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
    return root


AP = Path(os.environ["AP_ROOT"] if "AP_ROOT" in os.environ
         else site_root() + "/artifacts/boundary-rfram-20261201/stage-ap")


def load(name):
    p = AP / name
    return json.loads(p.read_text()) if p.is_file() else None


def main(argv):
    res, regen, p3 = load("results.json") or [], load("regen.json") or [], load("p3.json")
    print("%-14s %-8s %-9s %3s  %-6s %-6s  %s" % ("round", "variant", "outcome", "n", "pc-low", "blocks", "candidates"))
    for r in res:
        cands = r.get("candidates", [])
        print("%-14s %-8s %-9s %3s  %-6s %-6s  %s" % (
            r["rid"], r["variant"], str(r.get("outcome"))[:9], r.get("n_candidates", "-"),
            "yes" if r.get("pc_low_bit_candidate") else "no", "yes" if r.get("pc_low_bit_blocking") else "no",
            "; ".join("%s%s%s" % (c["id"], "" if c["verdict"] == "admitted_for_gate" else " [%s]" % c["verdict"],
                                   " <PC-LOW %s, blocks=%s>" % (",".join(c["pc_low_bit_forms"]), c["blocks_cti"])
                                   if c["pc_low_bit"] else "") for c in cands)))
        if len(r.get("attempts", [])) > 1:
            print("%-14s %-8s   attempts: %s" % ("", "", r.get("status")))
    summary = {}
    for part, variants in ((1, ("control", "r2")), (2, ("r1", "r1r2"))):
        for v in variants:
            rows = [r for r in res if r["part"] == part and r["variant"] == v]
            summary["part%d_%s" % (part, v)] = {
                "rounds": len(rows), "with_response": sum(r.get("outcome") != "no_response" for r in rows),
                "rounds_with_pc_low_bit_candidate": sum(bool(r.get("pc_low_bit_candidate")) for r in rows),
                "rounds_with_blocking_pc_low_bit_candidate": sum(bool(r.get("pc_low_bit_blocking")) for r in rows),
                "repeated_calls": [r["rid"] for r in rows if len(r.get("attempts", [])) > 1]}
    summary["part2_regenerated_ctis"] = {"checked": sum(x.get("state") == "checked" for x in regen),
                                         "equal_on_common_signals": sum(bool(x.get("cti_equal_on_common"))
                                                                        for x in regen),
                                         "pc_misaligned": sum(bool(x.get("pc_misaligned")) for x in regen),
                                         "per_round": {x["rid"]: x.get("pc_low_prefix") for x in regen}}
    if p3:
        per = {}
        for row in p3:
            for rid, variant, cid in row["sources"]:
                k = per.setdefault(variant, {"proposed": 0, "usable": 0, "refuted": 0, "undecided": 0, "other": 0})
                k["proposed"] += 1
                o = row.get("outcome")
                k["usable" if o == "proved" else o if o in ("refuted", "undecided") else "other"] += 1
        summary["part3_by_variant"] = per
        summary["part3_runs"] = [(x["id"], x["cell"], x.get("outcome"), x.get("time_s"), x["expression"][:120])
                                 for x in p3]
    print(json.dumps(summary, indent=1))
    if "--json" in argv:
        print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
