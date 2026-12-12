#!/usr/bin/env python3
"""Stage-3 width validity of one unit (zero model, zero Jasper; read-only on the server). A unit is valid only with
ok: true. Fails loudly (exit 2, `problems` listed) if ANY Jasper call of the unit is recorded at a width other than 8.

  python3 -B c4_check.py UNIT [--host eda-N]          # e.g. add-31, jalr-32
  python3 -B c4_check.py --pure-test FILE             # local record checks only, on a given cell.json (tests)

Server side: stage-1's a8_audit.audit (stage-1/tools/a8_audit.py, sha256-pinned in pins.json; imported, not copied)
over the BH server cell (root/, child/, every batch<n>/, job/, finals, long-* / sib-* fork directories), the M3
learner cell and the M3 cut final directory: every native run at 8 (manifest; readback where declared, required
outside job phases), every flow.json with consumer_jobs 8 and h_proof_jobs 8, every job.json with engine_jobs 8.
Local side (the cell records):
  * every stage of the BH cell record whose call carries engine_jobs shows 8 (p0 / sst / gate / retry of the root,
    child and every later batch, helper proofs, finals, continuations), and at least one such stage exists;
  * stage-1's all8 block: start's job width 8, init / child-init consumer_jobs 8 and h_proof_jobs 8;
  * Stage AG block: every ag<n>-init flow with consumer_jobs 8 and h_proof_jobs 8; ag.widths (stage-3's own record of
    later sst / gate / retry and child-retry) all 8; every later batch run named in ag.batches that reached its SST
    has its flow.json among the records the server audit read;
  * the cell did not stop on width_binding;
  * the M3 final, when launched, ran with `--jobs 8`.
Writes stage-3/checks/<unit>-<UTC stamp>.json.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import c4guard  # noqa: E402
c4guard.install()

STAGE3 = HERE.parent
ROOT = STAGE3.parent
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
A8_AUDIT = ROOT / "stage-1" / "tools" / "a8_audit.py"
WIDTH = 8
KIND = {"jalr-31": "a8k", "jalr-32": "a8k"}
UNITS = ("add-31", "xori-31", "sw-31", "bge-31", "jalr-31", "add-32", "xori-32", "sw-32", "bge-32", "jalr-32",
         "bge-33", "bge-34", "bge-35")
CON_AREA = "artifacts/all8-rerun-20261207/stage-3/con"
AG_INIT = re.compile(r"ag([2-6])-init")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def kind(unit):
    return KIND.get(unit, "a8q")


def ids(unit):
    k = kind(unit)
    return {"global": f"{k}-g-{unit}", "learner": f"{k}-c-{unit}", "m2c": f"{k}-m2c-{unit}"}


def load_a8_audit():
    pins = json.loads((HERE / "pins.json").read_text())["stage1"]
    want = pins.get("stage-1/tools/a8_audit.py")
    if sha(A8_AUDIT) != want:
        raise SystemExit("c4_check.py refused: stage-1 a8_audit.py is not the pinned bytes")
    spec = importlib.util.spec_from_file_location("a8_audit", A8_AUDIT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)                                      # definitions only (no __main__)
    return m


def record_problems(rec, audited_flows=None, m2c=None):
    """Pure: the local-record checks of the module docstring. audited_flows: the flow.json paths the server audit
    read (None: that cross-check is skipped). Returns (problems, summary)."""
    p, seen = [], {}
    for label, st in (rec.get("stages") or {}).items():
        call = (st or {}).get("call") if isinstance(st, dict) else None
        if isinstance(call, dict) and "engine_jobs" in call:
            seen[label] = call.get("engine_jobs")
            if call.get("engine_jobs") != WIDTH:
                p.append(f"stage {label}: engine_jobs {call.get('engine_jobs')!r} != {WIDTH}")
    if not seen:
        p.append("no stage with a recorded native call")
    a8 = rec.get("all8") or {}
    if (a8.get("job") or {}).get("engine_jobs") != WIDTH:
        p.append(f"all8.job engine_jobs {(a8.get('job') or {}).get('engine_jobs')!r} != {WIDTH}")
    inits = a8.get("init") or {}
    if "init" not in inits:
        p.append("all8.init has no root init")
    for label, v in inits.items():
        if (v or {}).get("consumer_jobs") != WIDTH or (v or {}).get("h_proof_jobs") != WIDTH:
            p.append(f"all8.init {label}: {v}")
    ag = rec.get("ag") or {}
    for label, v in ((rec.get("portable") or {}).get("init") or {}).items():
        if AG_INIT.fullmatch(label) and ((v or {}).get("consumer_jobs") != WIDTH or
                                         (v or {}).get("h_proof_jobs") != WIDTH):
            p.append(f"{label}: flow widths {v}")
    for label, w in (ag.get("widths") or {}).items():
        if w != WIDTH:
            p.append(f"ag.widths {label}: {w!r} != {WIDTH}")
    later = [b for b in ag.get("batches") or [] if str(b.get("run", "")).startswith("batch")]
    for b in later:
        steps = b.get("steps") or []
        if f"ag{b['batch']}-init" in steps and audited_flows is not None:
            if not any(f.endswith(f"/{b['run']}/flow.json") for f in audited_flows):
                p.append(f"{b['run']}: flow.json not among the audited records")
        if f"ag{b['batch']}-sst" in steps and f"ag{b['batch']}-sst" not in seen:
            p.append(f"{b['run']}: SST call not recorded")
    for label, st in (rec.get("stages") or {}).items():   # a final that was dispatched but made no native call
        if label.startswith("final-") and isinstance(st, dict) and not st.get("call"):  # (e.g. refused at re-read)
            p.append(f"stage {label}: no native call (rc {st.get('rc')!r}); the final did not run")
    if rec.get("audit_ok") is not True and "audit_ok" in rec:   # the cell's own independent audit (credit gate)
        p.append(f"cell audit not ok: {rec.get('audit_failures')}")
    stop = rec.get("stop") or {}
    if "width" in json.dumps(stop):
        p.append(f"cell stopped: {stop}")
    if m2c is not None:
        fin = m2c.get("final") or {}
        if fin.get("launched") and f"--jobs {WIDTH} " not in str(fin.get("command", "")) + " ":
            p.append("M3 final command does not carry --jobs 8")
    summary = {"stages_with_calls": len(seen), "by_width": {w: sum(1 for x in seen.values() if str(x) == w)
                                                             for w in sorted(set(map(str, seen.values())))},
               "later_batches": [b.get("run") for b in later]}
    return p, summary


def paths(unit):
    k, i = kind(unit), ids(unit)
    gt = STAGE3 / "tools-global" / ("k" if k == "a8k" else "q")
    roster = json.loads((gt / "roster.json").read_text())["cells"][unit]
    cell_json = gt / "roots" / unit / "client" / "cells" / i["global"] / "cell.json"
    m2c_json = STAGE3 / "m2c" / "cells" / i["m2c"] / "m2c.json"
    return {"server_bh": f"{FP}/{roster['server_area']}/{i['global']}",
            "server_learner": f"{FP}/{CON_AREA}/cells/{i['learner']}",
            "cell_json": cell_json, "m2c_json": m2c_json}


def check(unit, host):
    pt = paths(unit)
    problems = []
    rec = json.loads(pt["cell_json"].read_text()) if pt["cell_json"].is_file() else None
    m2c = json.loads(pt["m2c_json"].read_text()) if pt["m2c_json"].is_file() else None
    if rec is None:
        problems.append(f"no BH cell record {pt['cell_json']}")
    dirs = [pt["server_bh"], pt["server_learner"]]
    out_dir = ((m2c or {}).get("final") or {}).get("out_dir")
    if out_dir:
        dirs.append(out_dir)
    elif (m2c or {}).get("final", {}).get("launched"):
        problems.append("M3 final launched but no out_dir recorded")
    audit = load_a8_audit().audit(dirs, host)
    problems += [f"server: {x}" for x in audit.get("problems") or []]
    flows = [r["file"] for r in audit.get("records") or [] if r.get("file", "").endswith("/flow.json")]
    summary = {}
    if rec is not None:
        p, summary = record_problems(rec, flows, m2c)
        problems += [f"record: {x}" for x in p]
    out = {"unit": unit, "ids": ids(unit), "ok": not problems, "problems": problems, "audited": dirs,
           "server_counts": audit.get("counts"), "record_summary": summary, "host": host,
           "a8_audit_sha256": sha(A8_AUDIT), "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    d = STAGE3 / "checks"
    d.mkdir(exist_ok=True)
    with (d / f"{unit}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json").open("x") as f:
        f.write(json.dumps(dict(out, server_audit=audit), indent=1, sort_keys=True) + "\n")
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "--pure-test":
        p, s = record_problems(json.loads(Path(argv[1]).read_text()))
        print(json.dumps({"ok": not p, "problems": p, "summary": s}, indent=1))
        return 0 if not p else 2
    unit = argv[0]
    if unit not in UNITS:
        print(json.dumps({"refused": [f"unit must be one of {list(UNITS)}"]}))
        return 2
    host = argv[argv.index("--host") + 1] if "--host" in argv[:-1] else "eda-2"
    out = check(unit, host)
    print(json.dumps(out, indent=1, sort_keys=True))
    return 0 if out["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
