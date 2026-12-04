#!/usr/bin/env python3
"""Seed file builder (zero Jasper, zero model): every certified contract of one stored Stage X cell, whole and
unedited, in the loop's order, as the seed file `serv_bc_loop init --seed-contracts` reads (schema
serv_bc_loop_seed/1, commit 2081ff8).

The contracts are re-derived on the host, never copied from saved claims: for each round of the source loop with a
provider phase, native.load_certified(job, [provider], boundary, ws, require_gate=True) from the source cell's OWN
pinned worktree (the pin in its local fresh.json), and each certified contract must be bound to its own round's
blocking gate (as serv_bc_loop and lfs_w8 require). A round whose provider proved nothing is skipped (recorded).
Order: rounds in order, then each provider's proved list in order. A seeded source loop is refused (a seed file holds
only contracts learned in its source cell). Each entry: name seed_<source id>, source_id (the contract's name in the
source loop), source_round, expression, optional shape, text_sha256 = sha256(expression).

Written twice, byte-identical: locally to stage-x/seeds/<cell>.json and on the server (read-only) to
<AREA>/seeds/<cell>.json, the path rx_seed.py renders on the init line. Neither is overwritten.

  python3 -B seed_builder.py build <cell> --host eda-X       # writes both copies (refuses if either exists)
  python3 -B seed_builder.py show <cell> --host eda-X        # re-derives and prints, writes nothing
  python3 -B seed_builder.py check <cell> --host eda-X       # re-derives and compares with both copies
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent
try:
    WS = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    WS = ""
if not WS.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
AREA = "artifacts/boundary-rfram-20261201/stage-x"
LOCAL_SEEDS = STAGE / "seeds"
SCHEMA = "serv_bc_loop_seed/1"

SERVER = r'''
import json, sys
from pathlib import Path
ws, cell, wt = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
sys.path.insert(0, wt + "/src")
from civ import serv_hierarchy_native as native
from civ.generation import json_bytes
loop = json.loads((cell / "loop" / "loop.json").read_bytes())
if loop.get("loop") != "serv_bc_loop" or Path(loop["job"]).resolve() != (cell / "job").resolve():
    raise SystemExit("not the serv_bc_loop of this cell")
if loop.get("seed") or loop.get("goal_binding"):
    raise SystemExit("a seeded or Q=H source loop is refused")
job = Path(loop["job"])
boundary = native.boundary_of(job)
rows, skipped = [], []
for k, entry in enumerate(loop.get("rounds") or [], 1):
    phase = entry.get("provider")
    if not phase:
        continue
    record = json.loads((Path(phase) / "record.json").read_bytes())
    ev = native.provider_evidence(job, phase, ws, record.get("call"))
    if not ev["proved"]:
        skipped.append({"round": k, "phase": phase, "reason": "no proved contract"})
        continue
    for c in native.load_certified(job, [phase], boundary, ws, require_gate=True):
        if c.get("gate_phase") != str(Path(entry["blocking"]).resolve()):
            raise SystemExit(f"{c['name']} is not bound to round {k}'s gate")
        rows.append({"source_id": c["name"], "source_round": k, "expression": c["expression"],
                     **({"shape": c["shape"]} if c.get("shape") is not None else {})})
last = [r["consumer"] for r in loop["rounds"] if r.get("consumer")][-1]
imports = [c["name"] for c in json.loads((Path(last) / "record.json").read_bytes()).get("contracts") or []]
print(json.dumps({"case_id": native.job_record(job)["case_id"], "boundary": boundary.key, "rows": rows,
                  "skipped": skipped, "last_consumer_imports": imports}))
'''


def sha(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(data):
    """civ.generation.json_bytes, byte for byte."""
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n").encode()


def source_pin(cell):
    rec = json.loads((STAGE / "cells" / cell / "fresh.json").read_text())
    if rec.get("outcome") != "completed":
        raise SystemExit(f"{cell} did not complete")
    return rec["stage_i"]["pin"]["worktree"]


def derive(cell, host):
    wt = f"{WS}/{source_pin(cell)}"
    done = subprocess.run(["ssh", "-o", "BatchMode=yes", host,
                           f"cd {shlex.quote(wt)} && PYTHONDONTWRITEBYTECODE=1 python3 -B - {shlex.quote(WS)} "
                           f"{shlex.quote(f'{WS}/{AREA}/cells/{cell}')} {shlex.quote(wt)}"],
                          input=SERVER, capture_output=True, text=True, timeout=600)
    if done.returncode:
        raise SystemExit(f"re-derivation on {host} failed: {done.stderr[-1500:]}")
    got = json.loads(done.stdout)
    contracts = [dict(r, name="seed_" + r["source_id"], text_sha256=sha(r["expression"].encode()))
                 for r in got["rows"]]
    data = {"schema": SCHEMA, "source_cell": cell, "source_case": got["case_id"], "source_boundary": got["boundary"],
            "contracts": contracts}
    info = {"skipped": got["skipped"], "pin": wt, "contracts": len(contracts),
            "last_consumer_imports_all": got["last_consumer_imports"] == [r["source_id"] for r in got["rows"]]}
    return data, info


def server_path(cell):
    return f"{WS}/{AREA}/seeds/{cell}.json"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("cmd", choices=("build", "show", "check"))
    p.add_argument("cell")
    p.add_argument("--host", required=True)
    a = p.parse_args(argv)
    data, info = derive(a.cell, a.host)
    payload = json_bytes(data)
    out = {"cell": a.cell, "sha256": sha(payload), "local": str(LOCAL_SEEDS / f"{a.cell}.json"),
           "server": server_path(a.cell), **info}
    if a.cmd == "show":
        out["seed"] = data
    elif a.cmd == "build":
        LOCAL_SEEDS.mkdir(exist_ok=True)
        with (LOCAL_SEEDS / f"{a.cell}.json").open("xb") as f:
            f.write(payload)
        q = shlex.quote(server_path(a.cell))
        done = subprocess.run(["ssh", "-o", "BatchMode=yes", a.host,
                               f"mkdir -p {shlex.quote(f'{WS}/{AREA}/seeds')} && set -o noclobber && cat > {q} "
                               f"&& chmod 0400 {q} && sha256sum {q}"], input=payload, capture_output=True, timeout=120)
        if done.returncode or done.stdout.split()[0].decode() != out["sha256"]:
            raise SystemExit(f"server copy failed: {done.stderr[-800:]!r}")
        out["written"] = True
    else:
        local = (LOCAL_SEEDS / f"{a.cell}.json").read_bytes()
        remote = subprocess.run(["ssh", "-o", "BatchMode=yes", a.host, f"sha256sum {shlex.quote(server_path(a.cell))}"],
                                capture_output=True, text=True, timeout=120).stdout.split()
        out["local_equal"] = local == payload
        out["server_equal"] = bool(remote) and remote[0] == out["sha256"]
    print(json.dumps(out, indent=1, sort_keys=True))
    return 0 if out.get("local_equal", True) and out.get("server_equal", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
