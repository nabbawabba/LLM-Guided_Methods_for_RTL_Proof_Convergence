#!/usr/bin/env python3
"""Stage AJ global cell ag-g-<case>-<d>: the Stage AG global cell (BH arm; shared prefix for the M3 cut final) at
cap 4, unchanged, on new cells: bge draws 8, 9, 10 and jalr draws 6, 7 (stage-aj/PROTOCOL-DRAFT.md).

stage-ag/tools/ag_g.py is imported UNCHANGED (sha256 pinned in stage-aj/tools/pins.json; these are the bytes every
Stage AG cell ran) and its own bind_ag() runs with the Stage AJ roots, server area and roster. In this process only:
  roots     stage-aj/tools-global (roster + roots/<case>-<d>/config.json); server area
            artifacts/boundary-rfram-20261201/stage-aj/global/<case>-<d>;
  roots set sp.ROOT_NAMES = the five Stage AJ roots (not cases x draws);
  ids       unchanged Stage AG ids ag-g-<case>-<d> (no Stage AG cell has these case/draw pairs);
  records   ag_g's PROTOCOL / AG_GT / AREA_PREFIX module values point at Stage AJ (the record `ag.protocol` and the
            DISPATCHED `stage_ag` block then name the Stage AJ protocol); DISPATCHED.json also gets a `stage_aj` block.
Everything else (pin bd91ea3, rule, cap 4, clock, widths, final entry bgcl8g.py, attribution, extension audit) is
ag_g.py's.

  python3 -B aj_g.py <verify|check|stage|preflight|run|attrib|report> --root bge-8 [--host eda-N]
  python3 -B aj_g.py probe-g --root bge-8 --host eda-N
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent                              # stage-aj/tools
STAGE = HERE.parent
L = STAGE.parent
sys.dont_write_bytecode = True
CELLS = (("bge", 8), ("bge", 9), ("bge", 10), ("jalr", 6), ("jalr", 7))
ROOTS = tuple(f"{c}-{d}" for c, d in CELLS)
CASES, DRAWS = ("bge", "jalr"), (6, 7, 8, 9, 10)
GT = STAGE / "tools-global"
AREA_PREFIX = "artifacts/boundary-rfram-20261201/stage-aj/global/"
PROTOCOL = "boundary-rfram-2026-12-01/stage-aj/PROTOCOL-DRAFT.md"
AG_PINNED = ("stage-ag/tools/ag_g.py", "stage-ag/tools/pins.json", "stage-ag/tools/server/bgcl8g.py",
             "stage-ag/tools/server/ag_attrib.py", "stage-ag/tools/server/agaudit_tail.py")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pin_problems(names=AG_PINNED):
    pins = json.loads((HERE / "pins.json").read_text())
    return [f"{n}: sha256 {sha(L / n)[:16]} != pinned {pins.get(n, '')[:16]}" for n in names if sha(L / n) != pins.get(n)]


def load_ag_g():
    p = pin_problems()
    if p:
        raise SystemExit(f"aj_g.py refused: {p}")
    spec = importlib.util.spec_from_file_location("ag_g", L / "stage-ag" / "tools" / "ag_g.py")
    ag_g = importlib.util.module_from_spec(spec)
    sys.modules["ag_g"] = ag_g
    spec.loader.exec_module(ag_g)
    ag_g.AG_GT, ag_g.AREA_PREFIX, ag_g.PROTOCOL = GT, AREA_PREFIX, PROTOCOL
    ag_g.CASES, ag_g.DRAWS, ag_g.ROOT_NAMES = CASES, DRAWS, ROOTS
    return ag_g


def roster():
    """Write the Stage AJ roster and root configs once (the Stage AG config with the Stage AJ server area)."""
    base = json.loads((L / "stage-ag" / "tools-global" / "roots" / "bge-6" / "config.json").read_text())
    cells = {}
    for c, d in CELLS:
        n = f"{c}-{d}"
        area = AREA_PREFIX + n
        cells[n] = {"case": c, "cell": f"ag-g-{n}", "config": f"roots/{n}/config.json", "outputs": f"roots/{n}/client",
                    "server_area": area}
        (GT / "roots" / n).mkdir(parents=True, exist_ok=True)
        cfg = GT / "roots" / n / "config.json"
        if not cfg.exists():
            cfg.write_text(json.dumps(dict(base, server_area=area), indent=1) + "\n")
    path = GT / "roster.json"
    if not path.exists():
        path.write_text(json.dumps({"protocol": PROTOCOL, "label": "Stage AJ global flow (the Stage AG cell at cap 4, "
                                    "unchanged): bge draws 8-10, jalr draws 6-7; ids ag-g-<case>-<d>",
                                    "cells": cells}, indent=1, sort_keys=True) + "\n")
    elif json.loads(path.read_text())["cells"] != cells:
        raise SystemExit("aj_g.py: stage-aj roster differs from the Stage AJ cell list")


def bind(ag_g):
    sp = ag_g.bind_ag(GT, AREA_PREFIX, CASES, DRAWS, "ag-g-")
    sp.ROOT_NAMES = ROOTS
    claim_ag = sp.claim

    def claim_aj(root, record):
        record = dict(record, stage_aj={"protocol": PROTOCOL, "wrapper_sha256": sha(__file__),
                                        "ag_g_sha256": sha(ag_g.__file__), "cells": list(ROOTS),
                                        "note": "the Stage AG cell unchanged (cap 4, pin bd91ea3) on new draws"})
        claim_ag(root, record)
    sp.claim = claim_aj
    return sp


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] in (["-h"], ["--help"]) or not argv:
        print(__doc__)
        return 0
    roster()
    ag_g = load_ag_g()
    su_g = ag_g.load()
    p = su_g.problems()
    if p:
        print(json.dumps({"refused": p}, indent=1))
        return 2
    sp = bind(ag_g)
    root = argv[argv.index("--root") + 1] if "--root" in argv[:-1] else None
    if root not in ROOTS:
        print(json.dumps({"refused": [f"--root must be one of {list(ROOTS)}"]}, indent=1))
        return 2
    if argv[0] == "probe-g":
        host = argv[argv.index("--host") + 1] if "--host" in argv[:-1] else None
        if not host:
            print(json.dumps({"refused": ["probe-g --root <case>-<d> --host eda-N"]}, indent=1))
            return 2
        out = ag_g.probe_g(root, host)
        print(json.dumps(out, indent=1, sort_keys=True))
        return 0 if out["ok"] else 2
    rc = sp.main(argv)
    if su_g.STATE and argv[0] in ("check", "stage", "preflight"):
        ag_g.marker(root)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
