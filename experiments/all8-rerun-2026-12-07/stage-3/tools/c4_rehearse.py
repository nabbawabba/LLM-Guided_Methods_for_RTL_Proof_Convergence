#!/usr/bin/env python3
"""Stage-3 no-model rehearsal: NOT evidence for any arm. It runs one cap-4 BH global cell through real Jasper on the
new roots with every non-LLM step at 8 engine jobs, so the width, the rounds, the multi-level final and the extension
audit can be checked natively.

The cell a8r-g-bge-92 (bge-90 and bge-91 were stopped by defects since fixed; see LOG.md) is the stage-3 global cell exactly (c4_g.bind: stage-1 A8Cell + Stage AG AGMixin, cap 4, pin
b5c2476, clock 1800 / 1300 / 25), in its own roots (stage-3/rehearsal/tools-global) and server area
(artifacts/all8-rerun-20261207/stage-3/rehearsal/global/), with the two process-local changes of Stage AG's own
rehearsal (the mirrored stage-ag/tools/ag_rehearse.py, loaded unchanged; its paths to stored data re-pointed at the
original read-only folders):
  * model    the H turn h<n> replays a STORED candidate response of an earlier fresh BGE cell (schedule bge-95 of
             Stage AG: rp-g-bge-1 h, h2; ae-g-bge-5 h; rp-g-bge-2 h2), with synthetic provider artifacts that pass the
             gate's provider binding; no model is called;
  * final    the shared final gets at most 150 s of remaining clock instead of the full remaining clock.
At most one Jasper session of ours runs at a time (the cell's stages are sequential; the shared gate is respected).

  python3 -B c4_rehearse.py stage     --root bge-92
  python3 -B c4_rehearse.py preflight --root bge-92 --host eda-N
  python3 -B c4_rehearse.py run       --root bge-92 --host eda-N
  python3 -B c4_rehearse.py report    --root bge-92
  python3 -B c4_rehearse.py audit     --root bge-92 [--host eda-N]   # stage-1 a8_audit + c4_check record checks
"""
import importlib.util
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import c4_g  # noqa: E402  (installs the stage-3 guard, loads the chain)
import c4_check  # noqa: E402

STAGE3 = HERE.parent
PROJECT = STAGE3.parent.parent
OLD = PROJECT / "boundary-rfram-2026-12-01"                          # stored inputs: read only
REH = STAGE3 / "rehearsal"
GT = REH / "tools-global"
AREA_PREFIX = "artifacts/all8-rerun-20261207/stage-3/rehearsal/global/"
NAMES, TAG = ("bge-90", "bge-91", "bge-92", "jalr-94", "jalr-95"), "a8r-g-"   # jalr-94: staged with superseded tools, not run   # bge-90: cut by a guard bug (22:51); bge-91: final refused at the P0 re-read (width 2 expected); bge-92: rerun with the final bound to the root width
AG_REH = c4_g.L / "stage-ag" / "tools" / "ag_rehearse.py"
ROOT_ARG = {}


def load_ag_rehearse():
    spec = importlib.util.spec_from_file_location("ag_rehearse_c4", AG_REH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)                                      # `import ag_g` resolves to c4_g's ag_g
    if m.ag_g is not c4_g.ag_g:
        raise SystemExit("c4_rehearse: ag_rehearse did not bind to the stage-3 ag_g")
    ae5 = OLD / "stage-ae" / "tools-global" / "roots" / "xori-5" / "client" / "cells" / "ae-g-xori-5"
    rp = OLD / "stage-p" / "tools-global" / "roots"
    m.L, m.AE5, m.RP = OLD, ae5, rp
    m.TEMPLATE = {"new": ae5 / "h-model", "resume": ae5 / "h2-model"}
    m.SCHEDULE = {"h": rp / "bge-1" / "client" / "cells" / "rp-g-bge-1" / "h-response.json",
                  "h2": rp / "bge-1" / "client" / "cells" / "rp-g-bge-1" / "h2-response.json",
                  "h3": OLD / "stage-ae" / "tools-global" / "roots" / "bge-5" / "client" / "cells" / "ae-g-bge-5" /
                  "h-response.json",
                  "h4": rp / "bge-2" / "client" / "cells" / "rp-g-bge-2" / "h2-response.json"}
    m.NOTE = (b"REHEARSAL (all8-rerun-2026-12-07/stage-3/tools/c4_rehearse.py): synthetic provider turn replaying "
              b"stored candidates; no model was called; not evidence.\n")
    if ROOT_ARG.get("root") in ("jalr-94", "jalr-95"):
        # root-retry rehearsal (coordinator request 2026-12-07): batch 1 replays the stored response of stage-1's
        # a8-g-jalr-21 (two helpers certified in batch 1, root retry ran), a byte copy kept under stage-3/rehearsal/
        # inputs/ (sha256 a5da9546...); PC is the table driver, as in a8-g-jalr-21. No later entry: an empty batch.
        m.L = PROJECT                                               # (only for the relative paths in the record)
        m.SCHEDULE = {"h": REH / "inputs" / "stage1-a8-g-jalr-21-h-response.json"}
    missing = [str(p) for p in list(m.SCHEDULE.values()) + list(m.TEMPLATE.values()) if not p.exists()]
    if missing:
        raise SystemExit(f"c4_rehearse: stored inputs missing {missing}")
    return m


def audit(root, host):
    e = json.loads((GT / "roster.json").read_text())["cells"][root]
    server = f"{c4_check.FP}/{e['server_area']}/{e['cell']}"
    rec_path = GT / "roots" / root / "client" / "cells" / e["cell"] / "cell.json"
    rec = json.loads(rec_path.read_text())
    a = c4_check.load_a8_audit().audit([server], host)
    flows = [r["file"] for r in a.get("records") or [] if r.get("file", "").endswith("/flow.json")]
    p, summary = c4_check.record_problems(rec, flows)
    out = {"root": root, "ok": bool(a.get("ok")) and not p, "server_problems": a.get("problems"),
           "record_problems": p, "server_counts": a.get("counts"), "record_summary": summary,
           "runs": [{k: r.get(k) for k in ("run_id", "label", "engine_jobs", "readback", "job_phase", "jg_log")}
                    for r in a.get("runs") or []],
           "flows": [r for r in a.get("records") or []],
           "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    d = REH / "audits"
    d.mkdir(parents=True, exist_ok=True)
    with (d / f"{root}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json").open("x") as f:
        f.write(json.dumps(dict(out, server_audit=a), indent=1, sort_keys=True) + "\n")
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    root = argv[argv.index("--root") + 1] if "--root" in argv[:-1] else None
    if root not in NAMES:
        print(json.dumps({"refused": [f"--root must be one of {list(NAMES)}"]}))
        return 2
    if argv[0] == "audit":
        host = argv[argv.index("--host") + 1] if "--host" in argv[:-1] else "eda-2"
        out = audit(root, host)
        print(json.dumps(out, indent=1, sort_keys=True, default=str))
        return 0 if out["ok"] else 2
    ROOT_ARG["root"] = root
    reh = load_ag_rehearse()
    sp = c4_g.bind("a8q", GT, AREA_PREFIX, NAMES, TAG, reh.wrap)
    if argv[0] == "probe-g":
        host = argv[argv.index("--host") + 1] if "--host" in argv[:-1] else "eda-2"
        out = c4_g.ag_g.probe_g(root, host)
        print(json.dumps(out, indent=1, sort_keys=True))
        return 0 if out["ok"] else 2
    return sp.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
