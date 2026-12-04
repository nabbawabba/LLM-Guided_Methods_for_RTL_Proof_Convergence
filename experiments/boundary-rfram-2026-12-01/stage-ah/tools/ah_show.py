#!/usr/bin/env python3
"""Stage AH reader (client side). Builds the P1/P4/P5/P2/P3 tables and the registered classes and counts.
Usage: python3 -I stage-ah/tools/ah_show.py [--ssh-host eda-N | --from <saved ah collect json>] [--json]
P1, P2 from stage-aa/summary-final.json (stored / repeat); P3 from stage-ah/p3-ad-{primary,internal}.json (saved
Stage AD collect output; internal-naming group marked with *)."""
import json, os, subprocess, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # stage-ah
L = os.path.dirname(HERE)
SETS = ["add-1", "add-2", "add-3", "xori-2", "xori-4", "srai-1", "srai-2", "sw-1", "sw-2", "sw-3", "andi-1",
        "andi-2", "sb-1", "sb-2", "slt-1", "slt-2", "jalr-1", "jalr-2"]


def site_root():
    try:
        root = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
    except OSError:
        root = ""
    if not root.startswith("/"):
        raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
    return root


def ah_doc(argv):
    if "--from" in argv:
        return json.load(open(argv[argv.index("--from") + 1]))
    AH = site_root() + "/artifacts/boundary-rfram-20261201/stage-ah"
    h = argv[argv.index("--ssh-host") + 1] if "--ssh-host" in argv else "eda-1"
    env = dict(os.environ, PATH=os.path.join(L, "stage-z/bin") + ":" + os.environ.get("PATH", ""))
    out = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", h, "cd /; python3 -I %s/tools/ah_server.py collect" % AH],
                         capture_output=True, text=True, env=env).stdout
    return json.loads(out)


def val(status, s):
    return s if status == "proven" and s is not None else None   # None = pending (not determined)


def cls(x, refs):
    """faster than both / slower than both / within; None if x or a ref is pending."""
    if x is None or any(r is None for r in refs):
        return None
    if x < min(refs):
        return "faster than both"
    if x > max(refs):
        return "slower than both"
    return "within"


def fmt(v):
    if v is None:
        return "—"
    return "%.1f" % v if v < 100 else "{:,}".format(int(round(v)))


def control(argv):
    """Load control: stored P1 rerun vs both Stage AA P1 values, with the registered 250 s reading."""
    AH = site_root() + "/artifacts/boundary-rfram-20261201/stage-ah"
    aa = json.load(open(os.path.join(L, "stage-aa/summary-final.json")))
    env = dict(os.environ, PATH=os.path.join(L, "stage-z/bin") + ":" + os.environ.get("PATH", ""))
    h = argv[argv.index("--ssh-host") + 1] if "--ssh-host" in argv else "eda-1"
    d = json.loads(subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", h,
                                   "cd /; python3 -I %s/tools/ah_server.py collect-control" % AH],
                                  capture_output=True, text=True, env=env).stdout)
    ahb = json.load(open(os.path.join(HERE, "collect-final.json")))
    print("| Set | PC P1 stored / repeat | PC P1 rerun (control) | PC P4 | PC P5 | host, load at start | valid | reading |")
    print("|---|---|---|---|---|---|---|---|")
    for c in d["calls"]:
        sid = c["set_id"]
        r = next(x for x in aa["rows"] if x["case_draw"] == sid and x["original"] == "PC")
        p1 = [r["stored"]["bh"], r["repeat"]["bh"]]
        b = {x["pos"]: x for x in ahb["calls"] if x["set_id"] == sid}
        pv = lambda x: fmt(val(x["times"]["PC"]["status"], x["times"]["PC"]["s"])) if x and x.get("times") else "—"  # noqa
        x = val(c["times"]["PC"]["status"], c["times"]["PC"]["s"]) if c.get("times") else None
        if c["state"] != "ended":
            rd = c["state"]
        elif not c["valid"]:
            rd = "invalid: %s" % "; ".join(c["notes"])
        elif x is not None and all(abs(x - v) <= 250 for v in p1):
            rd = "within 250 s of both: slow-down of P4/P5 attributed to the added contract"
        elif x is None or all(x - v > 250 for v in p1):
            rd = "more than 250 s slower than both: confounded by host load"
        else:
            rd = "neither registered case (outside 250 s of one value, not slower than both by 250 s)"
        call = c.get("call") or {}
        print("| %s | %s / %s | %s | %s | %s | %s %s | %s | %s |" % (
            sid, fmt(p1[0]), fmt(p1[1]), fmt(x) if c["state"] == "ended" else c["state"], pv(b.get("p4")),
            pv(b.get("p5")), (call.get("host") or "")[:5], (call.get("load_start") or "").split(" ")[0],
            c["valid"], rd))


def main(argv):
    if "--control" in argv:
        return control(argv)
    aa = json.load(open(os.path.join(L, "stage-aa/summary-final.json")))
    p3 = {}
    for g, mark in (("primary", ""), ("internal", "*")):
        for s in json.load(open(os.path.join(HERE, "p3-ad-%s.json" % g)))["sets"]:
            if s["result"]:
                p3[s["set_id"]] = ({k: val(v["status"], v["s"]) for k, v in s["result"]["times"].items()}, mark)
    d = ah_doc(argv)
    ah = {}
    invalid = []
    for c in d["calls"]:
        if c["state"] == "ended" and c["valid"]:
            ah[(c["set_id"], c["pos"])] = {k: val(v["status"], v["s"]) for k, v in c["times"].items()}
            ah[(c["set_id"], c["pos"], "meta")] = c
        elif c["state"] == "ended":
            invalid.append((c["tag"], c["notes"]))
    na4 = set(x["set_id"] for x in d["excluded"] if x["position"] == "p4")
    out = {"tables": {}, "counts": {}, "status_changes": [], "invalid": invalid, "not_run": []}
    for o in ("PC", "RD"):
        rows = []
        cnt = {k: {} for k in ("P4 vs P1", "P5 vs P1", "P4 vs P2", "P5 vs P2")}
        for sid in SETS:
            r = next(x for x in aa["rows"] if x["case_draw"] == sid and x["original"] == o)
            st = r["status"]
            p1 = [val(st["stored_bh"], r["stored"]["bh"]), val(st["repeat_bh"], r["repeat"]["bh"])]
            p2 = [val(st["stored_cut"], r["stored"]["cut"]), val(st["repeat_cut"], r["repeat"]["cut"])]
            p4 = ah.get((sid, "p4"), {}).get(o, "n/a" if sid in na4 else "not run")
            p5 = ah.get((sid, "p5"), {}).get(o, "not run")
            p3v, mark = p3.get(sid, ({}, ""))
            row = {"set": sid, "P1": p1, "P4": p4, "P5": p5, "P2": p2, "P3": p3v.get(o), "P3_group_mark": mark}
            for pos, x in (("P4", p4), ("P5", p5)):
                if isinstance(x, str):
                    if x == "not run" and (sid, pos) not in out["not_run"]:
                        out["not_run"].append((sid, pos))
                    for ref in ("P1", "P2"):
                        cnt["%s vs %s" % (pos, ref)][sid] = x
                    continue
                proved1 = [v is not None for v in p1]
                if all(proved1) and x is None or (not any(proved1) and x is not None):
                    out["status_changes"].append({"set": sid, "original": o, "position": pos, "P1": p1, "value": x})
                for ref, refs in (("P1", p1), ("P2", p2)):
                    c = cls(x, refs)
                    row["%s vs %s" % (pos, ref)] = c
                    cnt["%s vs %s" % (pos, ref)][sid] = c or "pending"
            rows.append(row)
        out["tables"][o] = rows
        out["counts"][o] = {k: {c: sorted(s for s, v in m.items() if v == c) for c in sorted(set(m.values()))}
                            for k, m in cnt.items()}
    if "--json" in argv:
        print(json.dumps(out, indent=1))
        return
    for o in ("PC", "RD"):
        print("\n## %s\n" % o)
        print("| Set | P1 ×2 | P4 | P5 | P2 ×2 | P3 | P4 vs P1 | P5 vs P1 | P4 vs P2 | P5 vs P2 |")
        print("|---|---|---|---|---|---|---|---|---|---|")
        for r in out["tables"][o]:
            f = lambda x: x if isinstance(x, str) else fmt(x)  # noqa: E731
            print("| %s | %s / %s | %s | %s | %s / %s | %s%s | %s | %s | %s | %s |" % (
                r["set"], fmt(r["P1"][0]), fmt(r["P1"][1]), f(r["P4"]), f(r["P5"]), fmt(r["P2"][0]), fmt(r["P2"][1]),
                fmt(r["P3"]), r["P3_group_mark"], r.get("P4 vs P1", "n/a" if r["P4"] == "n/a" else "—"),
                r.get("P5 vs P1", "—"), r.get("P4 vs P2", "n/a" if r["P4"] == "n/a" else "—"), r.get("P5 vs P2", "—")))
        print()
        for k, m in out["counts"][o].items():
            print("- %s: %s" % (k, "; ".join("%s %d (%s)" % (c, len(s), ", ".join(s)) for c, s in m.items())))
    print("\nstatus changes:", out["status_changes"])
    print("invalid:", out["invalid"])
    print("not run:", out["not_run"])


if __name__ == "__main__":
    main(sys.argv[1:])
