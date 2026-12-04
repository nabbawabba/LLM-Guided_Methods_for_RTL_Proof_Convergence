#!/usr/bin/env python3
"""Stage AL reader (client side, read only; zero Jasper, zero model).

  python3 -B stage-al/tools/al_show.py [--ssh-host eda-3] [--json] [--save stage-al/collect.json]

Runs `al_server.py collect` on the server (shared storage) and prints one row per run: helpers kept, validity, RD and
PC status with watcher seconds (verdict seen - IPF036 seen) and Jasper's own time, host and gate. Then the registered
reading applied literally (stage-al/PROTOCOL.md).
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
SHORT = {"h_retire_frame": "c1", "h_counter_fetch_idle": "c2", "h_decode_tracks_rvfi_insn": "c3",
         "h_pc_shift_alignment": "c4", "h_pc_aligned": "c5", "h_pc_aligned_shift": "c6"}


def collect(host):
    env = dict(os.environ, PATH=str(L / "stage-z" / "bin") + ":" + os.environ.get("PATH", ""))
    out = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", host, "python3 -I %s/tools/al_server.py collect" % AL],
                         capture_output=True, text=True, timeout=120, env=env)
    return json.loads(out.stdout)


def proved(c, k):
    return bool(c.get("valid")) and ((c.get("times") or {}).get(k) or {}).get("status") == "proven"


def both(c):
    return proved(c, "RD") and proved(c, "PC")


def reading(calls):
    by = {c["id"]: c for c in calls}
    lines = []
    if any(by[i]["state"] != "ended" for i in by):
        lines.append("not all runs ended: %s" % [i for i in by if by[i]["state"] != "ended"])
    a0 = by["A0"]
    if a0["state"] == "ended" and not both(a0):
        return lines + ["A0 did not reproduce the stored result (both proved): the stage is invalid; nothing is concluded."]
    lines.append("A0 reproduces the stored result: RD and PC proved.")
    nec = []
    for k in range(1, 7):
        c = by["A%d" % k]
        if c["state"] == "ended":
            if not c.get("valid"):
                lines.append("A%d invalid: %s" % (k, c.get("notes")))
            elif not both(c):
                nec.append(c["left_out"][0])
    lines.append("necessary at 300 s (A1..A6 leave RD or PC pending): %s" % (nec or "none"))
    if both(by["A8"]) or both(by["A7"]):
        lines.append("the alignment fact alone suffices (A8 %s, A7 %s)" % (both(by["A8"]), both(by["A7"])))
    if both(by["A9"]):
        lines.append("A9 proves both at 300 s: the round-3 helpers only made the proof faster")
    return lines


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
    print("%-4s %-18s %-6s %-22s %-22s %s" % ("run", "kept", "valid", "RD", "PC", "host / gate"))
    for c in d["calls"]:
        kept = ",".join(SHORT[h] for h in c["kept"])
        print("%-4s %-18s %-6s %-22s %-22s %s" % (c["id"], kept, c.get("valid"), cell(c, "RD"), cell(c, "PC"),
                                                  ((c.get("call") or {}).get("host") or "-").split(".")[0] + " / " +
                                                  str((c.get("call") or {}).get("gate_start"))))
        if c.get("notes"):
            print("     notes: %s" % c["notes"])
    print()
    for line in reading(d["calls"]):
        print("- " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
