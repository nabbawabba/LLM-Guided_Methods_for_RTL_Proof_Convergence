#!/usr/bin/env python3
"""Stage AN reader (client side, read only; zero Jasper, zero model).

  python3 -B stage-an/tools/an_show.py [--ssh-host eda-3] [--json] [--save stage-an/collect.json]

Runs `an_server.py collect` on the server and prints the Part C, Part B and Part A tables and the three registered
readings applied literally (stage-an/PROTOCOL.md).
"""
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
L = HERE.parent.parent
try:
    SITE_ROOT = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    SITE_ROOT = ""
if not SITE_ROOT.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
AN = SITE_ROOT + "/artifacts/boundary-rfram-20261201/stage-an"
CASES9 = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
C_CASES = ["add", "xori", "sw", "jalr", "andi"]
A_TARGETS = ["add", "xori", "sw", "jalr", "andi", "bge"]
OPEN_C = [("add", "RD"), ("add", "PC"), ("xori", "RD"), ("xori", "PC"), ("sw", "PC"), ("jalr", "RD"), ("andi", "PC")]
OPEN_A = OPEN_C + [("bge", "RD"), ("bge", "PC")]
OWN_A = {("xori", "RD"), ("xori", "PC"), ("andi", "PC")}  # draw-5 BH with own helpers (PROTOCOL.md)
# Full-design times (s, watcher; None = pending at the limit). Stage AM finals (900 s); bge: Stage AL A0 / B5 (300 s).
FULL = {("add", "S2"): (26.1, 26.1), ("add", "S6"): (11.5, 23.1), ("xori", "S2"): (25.1, 25.1),
        ("xori", "S6"): (11.0, 11.0), ("srai", "S2"): (590.8, 643.0), ("srai", "S6"): (148.5, 25.1),
        ("jalr", "S2"): (16.1, 16.1), ("jalr", "S6"): (13.6, 13.6), ("sw", "S2"): (9.5, None),
        ("sw", "S6"): (37.6, 142.4), ("andi", "S2"): (4.0, 4.0), ("andi", "S6"): (9.0, 21.6),
        ("sb", "S2"): (1.5, 124.4), ("sb", "S6"): (4.0, 21.6), ("slt", "S2"): (31.6, 31.6),
        ("slt", "S6"): (16.6, 11.0), ("bge", "S2"): (20.1, 20.1), ("bge", "S6"): (15.1, 15.1)}


def collect(host):
    env = dict(os.environ, PATH=str(L / "stage-z" / "bin") + ":" + os.environ.get("PATH", ""))
    out = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", host, "python3 -I %s/tools/an_server.py collect" % AN],
                         capture_output=True, text=True, timeout=600, env=env)
    return json.loads(out.stdout)


def val(r, k):
    """(text, seconds or None, proved?) for property k of a final run r."""
    if not r or r.get("state") != "ended":
        return (r or {}).get("state") or "-", None, False
    if not r.get("valid"):
        return "INVALID", None, False
    t = (r.get("times") or {}).get(k) or {}
    jt = (r.get("jasper_time") or {}).get(k)
    if t.get("status") == "proven":
        return "proved %.1f (%s)" % (t["s"], ("%.1f" % float(jt)) if jt not in (None, "") else "?"), t["s"], True
    return t.get("status", "-"), None, False


def later(a, b):
    """later of RD/PC: seconds, or None if either pending."""
    return None if a is None or b is None else max(a, b)


def classify(cut, full):
    if cut is None or full is None:
        return "pending on one side" if (cut is None) != (full is None) else "pending on both"
    if cut < 60 and full < 60:
        return "no practical difference"
    if cut <= full / 2 and full - cut >= 30:
        return "faster"
    if full <= cut / 2 and cut - full >= 30:
        return "slower"
    return "similar"


def main():
    a = sys.argv[1:]
    if a[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    host = a[a.index("--ssh-host") + 1] if "--ssh-host" in a[:-1] else "eda-3"
    d = collect(host)
    if "--save" in a[:-1]:
        Path(a[a.index("--save") + 1]).write_text(json.dumps(d, indent=1, sort_keys=True) + "\n")
    if "--json" in a:
        print(json.dumps(d, indent=1, sort_keys=True))
        return 0
    by = {r["id"]: r for r in d["runs"]}

    print("Part C (full design, one helper alone, 300 s; watcher s, Jasper s in brackets)")
    cnt = {"c2": 0, "c5": 0}
    for c in C_CASES:
        for k in ("c2", "c5"):
            r = by.get("C-%s-%s" % (c, k))
            rd, pc = val(r, "RD"), val(r, "PC")
            print("  %-5s %-3s RD %-22s PC %-22s %s" % (c, k, rd[0], pc[0], ((r or {}).get("call") or {}).get("host", "")))
            for (cc, p) in OPEN_C:
                if cc == c and (rd if p == "RD" else pc)[2]:
                    cnt[k] += 1
    print("  open properties proved: h_pc_aligned alone %d of 7, h_counter_fetch_idle alone %d of 7" % (cnt["c5"], cnt["c2"]))
    if cnt["c5"] >= 5:
        v = "the alignment fact alone carries the transfer"
    elif cnt["c5"] <= 2 and cnt["c2"] <= 2:
        v = "the transfer needs the two facts together, as in BGE"
    else:
        v = "mixed (counts above)"
    print("  reading C -> '%s'" % v)
    print()

    print("Part B (Cut 1 model, 900 s) vs full design (Stage AM 900 s; bge Stage AL 300 s); later of RD and PC")
    cls = {}
    for c in CASES9:
        for s in ("S2", "S6"):
            r = by.get("B-%s-%s" % (c, s))
            rd, pc = val(r, "RD"), val(r, "PC")
            cut = later(rd[1], pc[1])
            full = later(*FULL[(c, s)])
            k = classify(cut, full)
            cls[(c, s)] = k
            print("  %-5s %-3s cut RD %-22s PC %-22s | later cut %-7s full %-7s -> %s  cf=%s" % (
                c, s, rd[0], pc[0], "%.1f" % cut if cut is not None else "pend", "%.1f" % full if full is not None
                else "pend", k, (r or {}).get("cf_seconds")))
    n = {x: sum(1 for v in cls.values() if v == x) for x in set(cls.values())}
    print("  counts: %s" % n)
    if n.get("no practical difference", 0) >= 12:
        print("  reading B -> 'with strong helpers the cut no longer matters for the final proof'")
    elif n.get("faster", 0) >= 6:
        print("  reading B -> 'the cut still speeds the final proof with strong helpers'")
    else:
        print("  reading B -> counts reported (no registered sentence triggered)")
    swpc = val(by.get("B-sw-S2"), "PC")
    print("  SW PC with S2 on the cut model: %s" % swpc[0])
    print()

    print("Part A (leave-one-out pool of draw-5 helpers)")
    pools = d.get("pools", {})
    pc_count, gains, losses = 0, [], []
    for t in A_TARGETS:
        rows = [r for r in d["runs"] if r.get("target") == t and r.get("kind") == "recert"]
        st = {}
        for r in rows:
            hs = r.get("helper_status") or {}
            st[r["id"]] = ("INVALID" if r.get("state") == "ended" and not r.get("valid") else
                           hs.get("status") if r.get("state") == "ended" else r.get("state"))
        ok = [r for r in rows if st[r["id"]] == "proven"]
        bad = [(r["helper"], st[r["id"]]) for r in rows if st[r["id"]] not in ("proven", "built", "running", "none")]
        size = len(pools.get(t, {}).get("pool", []))
        f = by.get("A-%s-F" % t)
        rd, pc = val(f, "RD"), val(f, "PC")
        print("  %-5s re-certified %d of %d; dropped %s" % (t, len(ok), size, bad))
        if size and len(ok) < size / 2.0:
            print("        fewer than half of the pool re-certified in %s" % t)
        print("        final 1,800 s: RD %s, PC %s" % (rd[0], pc[0]))
        for (cc, p) in OPEN_A:
            if cc != t:
                continue
            got = (rd if p == "RD" else pc)[2]
            pc_count += got
            if got and (cc, p) not in OWN_A:
                gains.append("%s %s" % (cc.upper(), p))
            if not got and (cc, p) in OWN_A:
                losses.append("%s %s" % (cc.upper(), p))
    own = len(OWN_A)
    if pc_count >= own - 1:
        v = ("the helpers of an ordinary draw are design facts that serve other instructions about as well as their "
             "own; reuse across instructions is general")
    elif pc_count <= own / 2.0:
        v = "ordinary helpers are specific to their instruction; the Stage AM transfer is special to the alignment pair"
    else:
        v = "partial transfer"
    print("  pool count %d of 9, own count %d; gains %s; losses %s" % (pc_count, own, gains, losses))
    print("  reading A -> '%s'" % v)
    bad = [r["id"] for r in d["runs"] if r.get("state") == "ended" and not r.get("valid")]
    if bad:
        print()
        print("invalid runs: %s" % [(i, by[i]["notes"]) for i in bad])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
