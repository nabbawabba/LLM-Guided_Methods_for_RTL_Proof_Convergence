#!/usr/bin/env python3
"""Stage AS reader (client side, read only; zero Jasper, zero model).

  python3 -B stage-as/tools/as_show.py --ssh-host eda-3 [--json]

Runs `as_server.py collect` on the host and prints one table per part. Part A seconds: watcher (verdict seen -
IPF036 seen, Stage AN reading), then the determination stamp after prove start, then Jasper's own time in brackets.
Parts B and C: determination stamp - prove start (elapsed of the final; the watcher sidecar stops at the first helper
proof in a chained session), Jasper's own time in brackets; the session seconds (from the moment the gate slot is held,
including start-up and re-certification) are also given.
"""
import json, os, subprocess, sys
from pathlib import Path

L = Path(__file__).resolve().parent.parent.parent
try:
    SITE_ROOT = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    SITE_ROOT = ""
if not SITE_ROOT.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
AS = SITE_ROOT + "/artifacts/boundary-rfram-20261201/stage-as"


def fetch(host):
    env = dict(os.environ, PATH=str(L / "stage-z" / "bin") + ":" + os.environ.get("PATH", ""))
    o = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", host, "cd /; python3 -I %s/tools/as_server.py collect" % AS],
                       capture_output=True, text=True, timeout=300, env=env, stdin=subprocess.DEVNULL)
    return json.loads(o.stdout)


def v(x, part):
    if not x or x.get("status") is None:
        return "-"
    if not x.get("proved"):
        return "pending" if x.get("status") in ("undetermined", "unknown") else str(x.get("status"))
    j = x.get("jasper_s")
    j = "%.1f" % float(j) if j not in (None, "") else "-"
    if part == "A" and x.get("watch_s") is not None:
        return "proved %.1f (%s) [stamp %.1f]" % (x["watch_s"], j, x.get("final_s", float("nan")))
    return "proved %.1f (%s)" % (x.get("final_s", float("nan")), j)


def main():
    a = sys.argv[1:]
    host = a[a.index("--ssh-host") + 1] if "--ssh-host" in a[:-1] else "eda-3"
    d = fetch(host)
    if "--json" in a:
        print(json.dumps(d, indent=1, sort_keys=True))
        return 0
    runs = d["runs"]
    print("%-9s %-6s %-6s %-9s %-34s %-34s %-9s %-8s %s" % ("run", "state", "valid", "offered", "RD", "PC",
                                                             "accepted", "pool s", "host gate load"))
    for r in runs:
        off = len(r.get("pre_names") or []) + (r.get("pool_size") or 0)
        acc = "-"
        if r.get("state") == "ended" and "helpers" in r:
            acc = "%d+%d/%d" % (len(r.get("pre_names") or []), len(r.get("accepted") or []), r.get("pool_size") or 0)
        res = r.get("result") or {}
        c = r.get("call") or {}
        print("%-9s %-6s %-6s %-9s %-34s %-34s %-9s %-8s %s" % (
            r["id"], r["state"], r.get("valid"), off, v(res.get("RD"), r.get("part")), v(res.get("PC"), r.get("part")),
            acc, r.get("pool_phase_s", "-"), "%s %s %s" % (c.get("host", "-"), c.get("gate_start", "-"),
                                                           (c.get("load_start") or "-").split(" ")[0])))
        if r.get("notes"):
            print("          notes: %s" % r["notes"])
        if r.get("dropped"):
            print("          not re-certified: %s" % r["dropped"])
    print("accepted = pre-assumed + re-certified / offered for re-certification")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
