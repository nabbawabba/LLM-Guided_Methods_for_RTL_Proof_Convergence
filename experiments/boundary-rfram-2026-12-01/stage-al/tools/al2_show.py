#!/usr/bin/env python3
"""Stage AL Part 2 reader (client side, read only; zero Jasper, zero model).

  python3 -B stage-al/tools/al2_show.py [--ssh-host eda-3] [--json] [--save stage-al/collect-part2.json]

Runs `al2_server.py collect` on the server and prints one row per run (draw, transplant or control, validity, RD / PC
with watcher seconds and Jasper's time, host / gate), then the Part 2 registered reading applied literally.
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
AL = SITE_ROOT + "/artifacts/boundary-rfram-20261201/stage-al"
PAIRS = {"bge-6": ("B6", "B1"), "bge-8": ("B7", "B2"), "bge-9": ("B8", "B3"), "bge-10": ("B9", "B4")}


def collect(host):
    env = dict(os.environ, PATH=str(L / "stage-z" / "bin") + ":" + os.environ.get("PATH", ""))
    out = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", host, "python3 -I %s/tools/al2_server.py collect" % AL],
                         capture_output=True, text=True, timeout=120, env=env)
    return json.loads(out.stdout)


def proved(c, k):
    return bool(c.get("valid")) and ((c.get("times") or {}).get(k) or {}).get("status") == "proven"


def both(c):
    return proved(c, "RD") and proved(c, "PC")


def pending(c):
    return bool(c.get("valid")) and not proved(c, "RD") and not proved(c, "PC")


def reading(calls):
    by = {c["id"]: c for c in calls}
    out = []
    left = [i for i in by if by[i]["state"] != "ended"]
    if left:
        out.append("not all runs ended: %s" % left)
    bad = [i for i in by if by[i]["state"] == "ended" and not by[i].get("valid")]
    if bad:
        out.append("invalid runs: %s" % bad)
    k = 0
    for draw, (ctl, tr) in PAIRS.items():
        c, t = by[ctl], by[tr]
        if c["state"] != "ended" or t["state"] != "ended":
            continue
        if both(c):
            out.append("%s: control %s proves both at 300 s / 8 jobs: a limit effect of the 60 s two-job retry and the "
                       "cell's final, not a missing fact" % (draw, ctl))
        elif not both(c) and both(t):
            k += 1
            out.append("%s: control %s pending, transplant %s proves both: the alignment fact is what this draw was "
                       "missing" % (draw, ctl, tr))
        elif not both(t):
            out.append("%s: transplant %s does not prove both: this draw also lacks something else" % (draw, tr))
    out.append("k = %d of 4" % k)
    if by["B5"]["state"] == "ended":
        out.append("B5 (h_counter_fetch_idle + h_pc_aligned only): %s" %
                   ("proves both: the two necessary helpers alone suffice" if both(by["B5"])
                    else "does not prove both: the two necessary helpers alone do not suffice at 300 s"))
    return out


def cell(c, k):
    t = (c.get("times") or {}).get(k) or {}
    j = (c.get("jasper_time") or {}).get(k)
    if t.get("status") == "proven":
        return "proved %.1f s (J %.1f)" % (t["s"], float(j)) if j else "proved %.1f s" % t["s"]
    return t.get("status", "-") if c["state"] == "ended" else c["state"]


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
    print("%-3s %-7s %-11s %-3s %-6s %-22s %-22s %s" % ("run", "draw", "kind", "n", "valid", "RD", "PC", "host / gate"))
    for c in sorted(d["calls"], key=lambda c: c["id"]):
        kind = "pair" if c["draw"] == "pair" else ("transplant" if c["transplant"] else "control")
        print("%-3s %-7s %-11s %-3d %-6s %-22s %-22s %s" % (
            c["id"], c["draw"], kind, len(c["kept"]), c.get("valid"), cell(c, "RD"), cell(c, "PC"),
            ((c.get("call") or {}).get("host") or "-").split(".")[0] + " / " + str((c.get("call") or {}).get("gate_start"))))
        if c.get("notes"):
            print("    notes: %s" % c["notes"])
    print()
    for line in reading(d["calls"]):
        print("- " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
