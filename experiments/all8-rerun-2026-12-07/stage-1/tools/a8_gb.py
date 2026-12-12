#!/usr/bin/env python3
"""All-8 stage 1, BH-only draws 25, 26, 27: the same a8-g global cell, launched without an M3 learner or cut final.

  python3 -B a8_gb.py roster                               # write tools-global/roster-bh.json + roots/<case>-<d>/config.json
  python3 -B a8_gb.py {verify|check|stage|preflight|run|report|audit} --root <case>-<d> [--host H]

The cell, mirror, pins, server entries, widths (8 everywhere), server area prefix, cell id (a8-g-<case>-<d>) and
local layout (tools-global/roots/<case>-<d>/client/cells/a8-g-<case>-<d>) are exactly a8_g.py's, so the stage-2
gather reads these cells like the RQ1 draws. Only the draw set differs, and its roster is a separate file
(tools-global/roster-bh.json), so the RQ1 roster (tools-global/roster.json) is never touched. SLT roots use the
registered driving rule (a8_gd.py's class: unpinned job, RD drives while pending, PC drives when RD is proved in
P0); every other root is a8_g.py's pinned cell. Each DISPATCHED.json says series "bh-only".
"""
import hashlib
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import a8_g  # noqa: E402
import a8_gd  # noqa: E402

su_g, sp = a8_g.su_g, a8_g.sp
GT = a8_g.GT
DRAWS = (25, 26, 27)   # moved from 24-26 on December 7 (draw 21 void; RQ1 uses 22-24)
ROOT_NAMES = tuple(f"{c}-{d}" for d in DRAWS for c in a8_g.CASES)
ROSTER_BH = GT / "roster-bh.json"
TEMPLATE = GT / "roots" / "add-21" / "config.json"
SERIES = {"series": "bh-only", "draws": list(DRAWS),
          "note": "same a8-g global cell; no M3 learner and no cut final are launched for these draws"}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def write_roster():
    """Create roster-bh.json and the 27 root configs (never overwrites an existing file)."""
    tmpl = json.loads(TEMPLATE.read_text())
    cells, made = {}, []
    for n in ROOT_NAMES:
        case = n.rsplit("-", 1)[0]
        area = a8_g.AREA_PREFIX + n
        cells[n] = {"case": case, "cell": f"a8-g-{n}", "config": f"roots/{n}/config.json",
                    "outputs": f"roots/{n}/client", "server_area": area}
        cfg = GT / "roots" / n / "config.json"
        if not cfg.exists():
            cfg.parent.mkdir(parents=True, exist_ok=True)
            with cfg.open("x") as f:
                f.write(json.dumps(dict(tmpl, server_area=area), indent=1) + "\n")
            made.append(n)
    roster = {"cells": cells, "protocol": a8_g.PROTOCOL,
              "label": ("All-8 rerun stage 1, BH-only draws 25-27: the a8-g global cell only (no M3 learner, no cut "
                        "final), nine cases: a8-g-<case>-<d>; every Jasper call at 8 engine jobs; host chosen at "
                        "launch; SLT with the registered driving rule (a8_gd.py)")}
    if ROSTER_BH.exists():
        if json.loads(ROSTER_BH.read_text()) != roster:
            raise SystemExit("roster-bh.json exists and differs")
    else:
        with ROSTER_BH.open("x") as f:
            f.write(json.dumps(roster, indent=1, sort_keys=True) + "\n")
    return {"roster": str(ROSTER_BH), "configs_written": made}


def cell_class(root):
    return a8_gd.a8d_class if root.startswith("slt-") else a8_g.a8_class


def bind(root):
    a8_g.DRAWS, a8_g.ROOT_NAMES = DRAWS, ROOT_NAMES       # read by bind_a8 (sp.DRAWS / sp.ROOT_NAMES / claim)
    a8_g.bind_a8()
    sp.ROSTER = ROSTER_BH                                 # RQ1 roster untouched
    sp.si_class = cell_class(root)
    claim8 = sp.claim

    def claim_bh(r, record):
        claim8(r, dict(record, stage_all8_series=dict(SERIES, wrapper_sha256=sha(__file__))))
    sp.claim = claim_bh


def marker(root):
    m = GT / "roots" / root / "a8-wrapper.json"
    if not m.exists():
        with m.open("x") as f:
            f.write(json.dumps({"wrapper": "all8-rerun-2026-12-07/stage-1/tools/a8_gb.py", "wrapper_sha256": sha(__file__),
                                "a8_g_sha256": sha(a8_g.__file__), "a8_gd_sha256": sha(a8_gd.__file__),
                                "pins_sha256": sha(HERE / "pins.json"), "roster_sha256": sha(ROSTER_BH),
                                "series": SERIES, "client_tables": su_g.STATE.get("tables"),
                                "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                               indent=1, sort_keys=True) + "\n")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["roster"]:
        print(json.dumps(write_roster(), indent=1))
        return 0
    if not argv or argv[0] not in ("verify", "check", "stage", "preflight", "run", "report", "audit", "attrib"):
        raise SystemExit(__doc__)
    p = su_g.problems()
    if p:
        print(json.dumps({"refused": p}, indent=1))
        return 2
    root = argv[argv.index("--root") + 1] if "--root" in argv[:-1] else None
    if root not in ROOT_NAMES or not ROSTER_BH.exists():
        print(json.dumps({"refused": [f"--root must be one of {list(ROOT_NAMES)} (and roster-bh.json written)"]}, indent=1))
        return 2
    bind(root)
    if argv[0] in ("audit", "attrib"):
        import a8_audit
        host = argv[argv.index("--host") + 1] if "--host" in argv[:-1] else "eda-2"
        e = sp.load_json(ROSTER_BH)["cells"][root]
        cfg = sp.load_json(GT / e["config"])
        out = a8_audit.audit([f"{cfg['fp']}/{e['server_area']}/{e['cell']}"], host)
        local = GT / "roots" / root / "client" / "cells" / e["cell"]
        if local.is_dir() and not (local / "audit-all8.json").exists():
            (local / "audit-all8.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
        print(json.dumps({k: out[k] for k in ("ok", "counts", "problems")}, indent=1, sort_keys=True))
        return 0 if out["ok"] else 2
    rc = sp.main(argv)
    if su_g.STATE and argv[0] in ("check", "stage", "preflight"):
        marker(root)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
