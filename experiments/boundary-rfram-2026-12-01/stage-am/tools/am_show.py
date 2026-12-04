#!/usr/bin/env python3
"""Stage AM reader (client side, read only; zero Jasper, zero model).

  python3 -B stage-am/tools/am_show.py [--ssh-host eda-3] [--json] [--save stage-am/collect.json]

Runs `am_server.py collect` on the server and prints: (1) the re-certification table (case x helper: proved / cex /
undetermined / invalid / not run, with Jasper seconds), (2) the finals (case x set: helpers assumed of 2 or 6, RD and
PC with watcher seconds), (3) the jalr transplants, (4) the registered reading applied literally.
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
AM = SITE_ROOT + "/artifacts/boundary-rfram-20261201/stage-am"
CASES = ["add", "xori", "srai", "jalr", "sw", "andi", "sb", "slt"]
SETS = {"S2": [2, 5], "S6": [1, 2, 3, 4, 5, 6]}
OPEN = [("add", "RD"), ("add", "PC"), ("xori", "RD"), ("xori", "PC"), ("sw", "PC"), ("jalr", "RD"), ("andi", "PC")]
SHORT = {"proven": "proved", "cex": "cex", "undetermined": "undec", "invalid": "INVALID", None: "-"}


def collect(host):
    env = dict(os.environ, PATH=str(L / "stage-z" / "bin") + ":" + os.environ.get("PATH", ""))
    out = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", host, "python3 -I %s/tools/am_server.py collect" % AM],
                         capture_output=True, text=True, timeout=300, env=env)
    return json.loads(out.stdout)


def final_for(by, cert, case, s):
    """(run used, number of helpers assumed, note) for case and set s."""
    ok = {int(k) for k, v in cert[case].items() if v == "proven"}
    ks = [k for k in SETS[s] if k in ok]
    if any(v is None for v in cert[case].values()):
        return None, ks, "re-certification not finished"
    if not ks:
        return None, ks, "nothing re-certified: not run"
    if s == "S2" and ks == [k for k in SETS["S6"] if k in ok]:
        return by.get("F-%s-S6" % case), ks, "same set as S6"
    return by.get("F-%s-%s" % (case, s)), ks, ""


def prop(r, k):
    if not r or r.get("state") != "ended":
        return (r or {}).get("state") or "-", False
    if not r.get("valid"):
        return "INVALID", False
    t = (r.get("times") or {}).get(k) or {}
    if t.get("status") == "proven":
        return "proved %.1f s" % t["s"], True
    return t.get("status", "-"), False


def reading(d):
    by = {r["id"]: r for r in d["runs"]}
    cert = d["certified"]
    out = []
    gained = []
    for case, k in OPEN:
        got = [s for s in ("S2", "S6") if prop(final_for(by, cert, case, s)[0], k)[1]]
        if got:
            gained.append("%s %s (%s)" % (case.upper(), k, ",".join(got)))
    n = len(gained)
    verdict = ("helpers learned on one instruction transfer to others" if n >= 3 else
               "the BGE helpers are specific to BGE" if n == 0 else "partial transfer")
    out.append("open properties gained: %d of 7 %s -> '%s'" % (n, gained, verdict))
    nc = []
    for case in CASES:
        for k in ("RD", "PC"):
            if (case, k) in OPEN:
                continue
            if not any(prop(final_for(by, cert, case, s)[0], k)[1] for s in ("S2", "S6")):
                nc.append("%s %s" % (case.upper(), k))
    if nc:
        out.append("B0-proved properties pending with transferred helpers at 900 s (not comparable, shorter limit): %s"
                   % nc)
    jr = [j for j in ("J-6", "J-7") if prop(by.get(j), "RD")[1]]
    if cert["jalr"].get("5") != "proven" and cert["jalr"].get("5") is not None:
        out.append("jalr transplant not run: h_pc_aligned not re-certified on jalr; JALR RD stays unproved")
    elif jr:
        out.append("jalr transplant: RD proved in %s -> 'the alignment fact also closes JALR RD'" % jr)
    elif all((by.get(j) or {}).get("state") == "ended" for j in ("J-6", "J-7")):
        out.append("jalr transplant: RD proved in neither run -> JALR RD stays unproved")
    pair = [c for c in CASES if all(cert[c].get(str(k)) == "proven" for k in (2, 5))]
    out.append("pair re-certified in %d of 8 cases %s" % (len(pair), pair))
    return out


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
    print("Re-certification (60 s, 8 jobs; Jasper seconds)")
    print("%-5s" % "case" + "".join("%-15s" % ("c%d" % k) for k in range(1, 7)))
    for c in CASES:
        row = []
        for k in range(1, 7):
            r = by["R-%s-c%d" % (c, k)]
            hs = r.get("helper_status") or {}
            st = SHORT.get(d["certified"][c].get(str(k)), d["certified"][c].get(str(k)))
            row.append("%-15s" % ("%s %.1f" % (st, float(hs["time"])) if hs.get("time") and st != "INVALID"
                                  else (st if r["state"] == "ended" else r["state"])))
        print("%-5s" % c + "".join(row))
    print()
    print("Finals (900 s, 8 jobs; watcher seconds)")
    print("%-5s %-4s %-9s %-16s %-16s %s" % ("case", "set", "assumed", "RD", "PC", "run / note"))
    for c in CASES:
        for s in ("S2", "S6"):
            r, ks, note = final_for(by, d["certified"], c, s)
            print("%-5s %-4s %-9s %-16s %-16s %s %s" % (c, s, "%d of %d" % (len(ks), len(SETS[s])), prop(r, "RD")[0],
                                                     prop(r, "PC")[0], (r or {}).get("id", "-"), note))
    print()
    for j in ("J-6", "J-7"):
        r = by.get(j)
        print("%s (AK jalr-%s own 7 + h_pc_aligned): RD %s, PC %s" % (j, j[-1], prop(r, "RD")[0], prop(r, "PC")[0]))
    bad = [r["id"] for r in d["runs"] if r.get("state") == "ended" and not r.get("valid")]
    if bad:
        print("invalid runs: %s" % bad)
    print()
    for line in reading(d):
        print("- " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
