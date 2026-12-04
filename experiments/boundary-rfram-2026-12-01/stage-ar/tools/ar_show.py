#!/usr/bin/env python3
"""Stage AR reader (client side, read only; zero Jasper, zero model).

  python3 -B stage-ar/tools/ar_show.py [--ssh-host eda-3] [--json] [--save stage-ar/collect.json] [--md]

Runs `ar_server.py collect` on the server and applies the registered credit rule (stage-ar/PROTOCOL.md): a property
is credited to "BH + pool at T" at its own BH time if the target's own BH cell determined it at <= T; otherwise at
T + the pool session's elapsed seconds at its verdict if that is <= 1,800; otherwise not credited.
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
AR = SITE_ROOT + "/artifacts/boundary-rfram-20261201/stage-ar"
CASES9 = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
# BH alone, case-clock seconds inside 1,800 s (None = not credited). Draws 1/2: Table 1 of the report (Stage Z
# RESULTS Table 1, column BH); draw 5: stage-ae/RESULTS.md, column BH.
N = None
BH = {
    1: {"add": (479, 1675), "xori": (N, N), "srai": (557, 1353), "jalr": (N, 438), "sw": (68, 481), "bge": (N, N),
        "andi": (448, 889), "sb": (67, 487), "slt": (423, 848)},
    2: {"add": (427, 1549), "xori": (525, 1499), "srai": (579, 1368), "jalr": (N, 518), "sw": (68, 619),
        "bge": (N, N), "andi": (507, 940), "sb": (72, 258), "slt": (307, 773)},
    5: {"add": (N, N), "xori": (519, 938), "srai": (574, 1364), "jalr": (N, 435), "sw": (68, N), "bge": (N, N),
        "andi": (450, 877), "sb": (68, 525), "slt": (529, 916)},
}
EXPECT = "BH + pool at 600 s credits 16 of 18 in each draw (everything except BGE)"


def collect(host):
    env = dict(os.environ, PATH=str(L / "stage-z" / "bin") + ":" + os.environ.get("PATH", ""))
    out = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", host, "python3 -I %s/tools/ar_server.py collect" % AR],
                         capture_output=True, text=True, timeout=600, env=env)
    return json.loads(out.stdout)


def credit(d, T, case, k, r):
    """(seconds or None, how) for property k ('RD'/'PC') under the registered rule."""
    own = BH[d][case][0 if k == "RD" else 1]
    if own is not None and own <= T:
        return own, "own BH <= T"
    if not r or r.get("state") != "ended":
        return None, (r or {}).get("state", "not run")
    if not r.get("valid"):
        return None, "INVALID"
    res = (r.get("result") or {}).get(k) or {}
    if res.get("proved") and res.get("session_s") is not None:
        t = T + res["session_s"]
        return (round(t, 1), "pool") if t <= 1800 else (None, "pool verdict after 1,800 (%.1f)" % t)
    return None, "pool: %s" % res.get("status", "not proved")


def fmt(x):
    return "—" if x is None else ("%d" % x if float(x).is_integer() else "%.1f" % x)


def main():
    a = sys.argv[1:]
    host = a[a.index("--ssh-host") + 1] if "--ssh-host" in a[:-1] else "eda-3"
    d = collect(host)
    if "--save" in a[:-1]:
        Path(a[a.index("--save") + 1]).write_text(json.dumps(d, indent=1, sort_keys=True) + "\n")
    if "--json" in a:
        print(json.dumps(d, indent=1, sort_keys=True))
        return 0
    by = {r["id"]: r for r in d["runs"]}
    x = by.get("X-d5-T600-add")
    if x and x.get("state") == "ended":
        print("Rehearsal X-d5-T600-add (listed as a rehearsal): valid=%s accepted %d of %d, RD %s PC %s, startup %s s, "
              "pool phase %s s, notes %s" % (x.get("valid"), len(x.get("accepted") or []), x.get("pool_size"),
                                             (x.get("result") or {}).get("RD"), (x.get("result") or {}).get("PC"),
                                             x.get("startup_s"), x.get("pool_phase_s"), x.get("notes")))
        print()
    counts = {}
    for T in (600, 300):
        for dr in (1, 2, 5):
            print("Draw %d, T = %d s" % (dr, T))
            print("| case | prop | BH alone | BH + pool | how | pool offered / accepted | pool phase s | session s at verdict |")
            print("|---|---|---|---|---|---|---|---|")
            nb = npl = 0
            losses, gains = [], []
            for c in CASES9:
                r = by.get("P-d%d-T%d-%s" % (dr, T, c))
                for i, k in enumerate(("RD", "PC")):
                    b = BH[dr][c][i]
                    p, how = credit(dr, T, c, k, r)
                    nb += b is not None
                    npl += p is not None
                    if b is not None and p is None:
                        losses.append("%s %s (%s)" % (c.upper(), k, how))
                    if b is None and p is not None:
                        gains.append("%s %s" % (c.upper(), k))
                    res = ((r or {}).get("result") or {}).get(k) or {}
                    print("| %s | %s | %s | %s | %s | %s / %s | %s | %s |" % (
                        c.upper(), k, fmt(b), fmt(p), how, (r or {}).get("pool_size", "-"),
                        len((r or {}).get("accepted") or []) if (r or {}).get("state") == "ended" else "-",
                        fmt((r or {}).get("pool_phase_s")), fmt(res.get("session_s")) if res.get("proved") else
                        (res.get("status") or "-")))
            counts[(dr, T)] = (nb, npl, gains, losses)
            print("BH alone %d of 18; BH + pool %d of 18; gains %s; losses %s" % (nb, npl, gains, losses))
            print()
    print("Registered reading (600 s):")
    more2 = [dr for dr in (1, 2, 5) if counts[(dr, 600)][1] - counts[(dr, 600)][0] >= 2]
    within1 = [dr for dr in (1, 2, 5) if abs(counts[(dr, 600)][1] - counts[(dr, 600)][0]) <= 1]
    fewer = [dr for dr in (1, 2, 5) if counts[(dr, 600)][1] < counts[(dr, 600)][0]]
    for dr in (1, 2, 5):
        nb, npl, g, l = counts[(dr, 600)]
        print("- draw %d: BH alone %d, BH + pool %d (difference %+d)" % (dr, nb, npl, npl - nb))
    if len(more2) >= 2:
        print("- -> 'sharing proved helpers across instructions proves more inside the same budget than learning "
              "per instruction' (draws %s)" % more2)
    if fewer:
        print("- fewer than BH alone in draws %s: losses %s" % (fewer, {dr: counts[(dr, 600)][3] for dr in fewer}))
    if len(within1) >= 2:
        print("- -> 'no gain from sharing at this cut-off' (draws %s)" % within1)
    print("- every loss at 600 s: %s" % {dr: counts[(dr, 600)][3] for dr in (1, 2, 5)})
    print("Secondary (300 s), counts only: %s" % {dr: counts[(dr, 300)][:2] for dr in (1, 2, 5)})
    print("Expectation: %s; met in draws %s" % (EXPECT, [dr for dr in (1, 2, 5) if counts[(dr, 600)][1] == 16]))
    bad = [(r["id"], r["notes"]) for r in d["runs"] if r.get("state") == "ended" and not r.get("valid")]
    if bad:
        print("invalid runs: %s" % bad)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
