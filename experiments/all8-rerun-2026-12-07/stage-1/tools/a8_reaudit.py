#!/usr/bin/env python3
"""Read-only re-audit of stored a8-g server cells with the frozen audit_cell.py, with and without the all-8 width
prefix (a8_g.AUDIT_WIDTH_PREFIX). Writes only stage-1/rehearsal-audits/<cell>-{stock,fixed}.json; never writes into a root.

  python3 -B a8_reaudit.py --host eda-2 --root jalr-21 --target pc [--root ... --target ...]
"""
import argparse
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import a8_g  # noqa: E402

M = a8_g.M
AUDIT = M / "report-evaluation-2026-11-30/combined-width/acceptance/bundle/frozen/matched-serv-2026-11-29/frozen-m2/audit_cell.py"
SHIM = M / "report-evaluation-2026-11-30/combined-width/acceptance/bundle/frozen/serv-role-study-2026-11-29/m2/shim.py"
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
OUT = a8_g.STAGE1 / "rehearsal-audits"


def prefix(target):
    ns = {}
    exec(compile(SHIM.read_text(), str(SHIM), "exec"), ns)
    return ns["prefix"](target)


def run(host, cell, script):
    q = shlex.quote
    shell = (f"cd {q(FP + '/' + a8_g.WORKTREE)} || exit 97; source {q(FP + '/cadencerc')} >/dev/null 2>&1; "
             f"PYTHONPATH=.:src python3 - {q(cell)}")
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=30", host, "bash -c " + q(shell)],
                       input=script, capture_output=True, timeout=900)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {"rc": p.returncode, "stderr": p.stderr.decode(errors="replace")[-2000:]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="eda-2")
    ap.add_argument("--root", action="append", required=True)
    ap.add_argument("--target", action="append", required=True)
    a = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    rows = {}
    for root, target in zip(a.root, a.target):
        cell = f"{FP}/artifacts/all8-rerun-20261207/stage-1/global/{root}/a8-g-{root}"
        for mode, pre in (("stock", prefix(target)), ("fixed", prefix(target) + a8_g.AUDIT_WIDTH_PREFIX)):
            got = run(a.host, cell, pre.encode() + AUDIT.read_bytes())
            (OUT / f"a8-g-{root}-{mode}.json").write_text(json.dumps(got, indent=1, sort_keys=True) + "\n")
            rows[f"{root}:{mode}"] = {"audit_ok": got.get("audit_ok"), "failures": got.get("failures"),
                                      "retry": {k: (got.get("stages") or {}).get("retry", {}).get(k)
                                                for k in ("problems", "targets", "stored_agrees")}}
    print(json.dumps(rows, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
