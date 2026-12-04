#!/usr/bin/env python3
"""Stage AR: gather the certified global helpers of the three BH draws and their certification times (client side,
read only; zero Jasper, zero model).

  python3 -B stage-ar/tools/ar_gather.py [--ssh-host eda-3] > stage-ar/helpers.json

For each draw (1, 2, 5) and case, the BH global cell is:
  draw 1 / 2: Stage P `rp-g-<case>-<d>` (add, xori, srai, jalr, sw, bge); Stage U / Z `ru-g-<case>-<d>` (andi, sb, slt)
  draw 5:     Stage AE `ae-g-<case>-5`
Certified helpers = the `direct_global` certificates of the cell's `final-shared/request.json`, in stored order; the
assume line is taken byte for byte from `final-shared/solve/script.tcl` and checked against the certificate.
Certification time = `t_rel` of the cell controller's telemetry record (kind `ssh`) whose label is
`h-proof-<candidate_id>` (root batch) or `child-h-proof-<candidate_id>` (child batch): the case-clock second (t0 just
before the P0 dispatch) at which the ssh call that ran the helper's direct proof returned. That is the same clock and
the same "ssh returned" convention as the BH credit times (first_defensible_t).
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
A = SITE_ROOT + "/artifacts/boundary-rfram-20261201"
CASES9 = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]


def cell(d, c):
    if d == 5:
        return "stage-ae", "ae-g-%s-5" % c
    if c in ("andi", "sb", "slt"):
        return "stage-u", "ru-g-%s-%d" % (c, d)
    return "stage-p", "rp-g-%s-%d" % (c, d)


def server_dirs():
    return {"%d/%s" % (d, c): "%s/%s/global/%s-%d/%s" % (A, cell(d, c)[0], c, d, cell(d, c)[1])
            for d in (1, 2, 5) for c in CASES9}


REMOTE = r'''
import json, sys
dirs = json.loads(sys.argv[1]); out = {}
for k, p in dirs.items():
    r = json.load(open(p + "/final-shared/request.json"))
    lines = [l for l in open(p + "/final-shared/solve/script.tcl").read().splitlines(True)
             if l.startswith("assume -name civ_gh_cert_")]
    out[k] = {"certificates": r["certificates"], "lines": lines}
print(json.dumps(out))
'''


def main():
    a = sys.argv[1:]
    host = a[a.index("--ssh-host") + 1] if "--ssh-host" in a[:-1] else "eda-3"
    env = dict(os.environ, PATH=str(L / "stage-z" / "bin") + ":" + os.environ.get("PATH", ""))
    dirs = server_dirs()
    o = subprocess.run(["ssh", "-o", "BatchMode=yes", host, "python3 -I - '%s'" % json.dumps(dirs)], input=REMOTE,
                       capture_output=True, text=True, timeout=300, env=env)
    srv = json.loads(o.stdout)
    out = {"cells": {}, "helpers": []}
    for d in (1, 2, 5):
        for c in CASES9:
            stage, cid = cell(d, c)
            tel = L / stage / "tools-global" / "roots" / ("%s-%d" % (c, d)) / "client" / "cells" / cid / "telemetry.jsonl"
            rows = [json.loads(x) for x in tel.read_text().splitlines() if x.strip()]
            ssh = [r for r in rows if r.get("kind") == "ssh"]
            s = srv["%d/%s" % (d, c)]
            byname = {l.split()[2]: l for l in s["lines"]}
            out["cells"]["%d/%s" % (d, c)] = {"cell": cid, "server": dirs["%d/%s" % (d, c)], "telemetry": str(tel),
                                              "certificates": len(s["certificates"])}
            for cert in s["certificates"]:
                if cert.get("kind") != "direct_global":
                    raise SystemExit("%s: certificate kind %s" % (cid, cert.get("kind")))
                line = byname[cert["assume"]]
                if line.split(" ", 3)[3] != "{%s}\n" % cert["expression"]:
                    raise SystemExit("%s %s: script line differs from certificate" % (cid, cert["assume"]))
                lab = ("child-h-proof-" if cert.get("batch") == "child" else "h-proof-") + cert["candidate_id"]
                hit = [r for r in ssh if r.get("label") == lab and r.get("rc") == 0]
                if len(hit) != 1:
                    raise SystemExit("%s: %d telemetry records for %s" % (cid, len(hit), lab))
                out["helpers"].append({"draw": d, "case": c, "cell": cid, "assume": cert["assume"],
                                       "n": int(cert["assume"].rsplit("_", 1)[1]), "candidate_id": cert["candidate_id"],
                                       "batch": cert.get("batch", "root"), "t_cert": round(hit[0]["t_rel"], 2),
                                       "stamp": "telemetry ssh %s t_rel" % lab, "expression": cert["expression"],
                                       "line": line})
    print(json.dumps(out, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
