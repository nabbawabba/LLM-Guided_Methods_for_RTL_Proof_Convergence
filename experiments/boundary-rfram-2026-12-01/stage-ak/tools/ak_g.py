#!/usr/bin/env python3
"""Stage AK global cell ak-g-jalr-<d> (d = 6, 7): the Stage AG global cell at cap 4 with ONE labelled change, the
driving target of case jalr is RD instead of the table default PC (stage-ak/PROTOCOL-DRAFT.md).

stage-ag/tools/ag_g.py is imported UNCHANGED (sha256 pinned in stage-ak/tools/pins.json; the bytes every Stage AG / AJ
cell ran) and its bind_ag() runs with the Stage AK roots, server area, ids (tag ak-g-) and a cell wrapper. In this
process only:
  roots     stage-ak/tools-global (roster + roots/jalr-<d>/config.json = the Stage AG config with the Stage AK area);
            server area artifacts/boundary-rfram-20261201/stage-ak/global/jalr-<d>;
  driver    after su_g's own load hook has checked the frozen client case table (role_pair.TARGET_MAP jalr -> pc) and
            widened it, the table entry jalr is set to rd in this process (DRIVER_OVERRIDE). The cell takes its
            target from that table at construction (matched-global MGCell), so every native call is pinned to RD
            (`start --driving-property rd`, `--driving rd` on every tool, audit and final); the wrapper cell refuses
            to run unless its target is rd, and records `driver: rd (Stage AK override; table default pc)` in the
            cell record and in DISPATCHED.json;
  records   ag_g's PROTOCOL / AG_GT / AREA_PREFIX point at Stage AK.
Everything else (pin bd91ea3, rule, cap 4, clock, widths, final entry bgcl8g.py, attribution, extension audit) is
ag_g.py's. Native code needs no change: serv_hierarchy_native start accepts --driving-property rd|pc for any case.

  python3 -B ak_g.py <verify|check|stage|preflight|run|attrib|report> --root jalr-6 [--host eda-N]
  python3 -B ak_g.py probe-g --root jalr-6 --host eda-N
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent                              # stage-ak/tools
STAGE = HERE.parent
L = STAGE.parent
sys.dont_write_bytecode = True
CASE, DRAWS = "jalr", (6, 7)
ROOTS = tuple(f"{CASE}-{d}" for d in DRAWS)
TAG = "ak-g-"
GT = STAGE / "tools-global"
AREA_PREFIX = "artifacts/boundary-rfram-20261201/stage-ak/global/"
PROTOCOL = "boundary-rfram-2026-12-01/stage-ak/PROTOCOL-DRAFT.md"
DRIVER_OVERRIDE = {"jalr": "rd"}
TABLE_DEFAULT = {"jalr": "pc"}
LABEL = "rd (Stage AK override; table default pc)"
AG_PINNED = ("stage-ag/tools/ag_g.py", "stage-ag/tools/pins.json", "stage-ag/tools/server/bgcl8g.py",
             "stage-ag/tools/server/ag_attrib.py", "stage-ag/tools/server/agaudit_tail.py")
STATE = {}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pin_problems(names=AG_PINNED):
    pins = json.loads((HERE / "pins.json").read_text())
    return [f"{n}: sha256 {sha(L / n)[:16]} != pinned {pins.get(n, '')[:16]}" for n in names if sha(L / n) != pins.get(n)]


def load_ag_g():
    p = pin_problems()
    if p:
        raise SystemExit(f"ak_g.py refused: {p}")
    spec = importlib.util.spec_from_file_location("ag_g", L / "stage-ag" / "tools" / "ag_g.py")
    ag_g = importlib.util.module_from_spec(spec)
    sys.modules["ag_g"] = ag_g
    spec.loader.exec_module(ag_g)
    ag_g.AG_GT, ag_g.AREA_PREFIX, ag_g.PROTOCOL = GT, AREA_PREFIX, PROTOCOL
    ag_g.CASES, ag_g.DRAWS, ag_g.ROOT_NAMES = (CASE,), DRAWS, ROOTS
    return ag_g


def roster():
    base = json.loads((L / "stage-ag" / "tools-global" / "roots" / "bge-6" / "config.json").read_text())
    cells = {}
    for n in ROOTS:
        area = AREA_PREFIX + n
        cells[n] = {"case": CASE, "cell": f"{TAG}{n}", "config": f"roots/{n}/config.json",
                    "outputs": f"roots/{n}/client", "server_area": area}
        (GT / "roots" / n).mkdir(parents=True, exist_ok=True)
        cfg = GT / "roots" / n / "config.json"
        if not cfg.exists():
            cfg.write_text(json.dumps(dict(base, server_area=area), indent=1) + "\n")
    path = GT / "roster.json"
    if not path.exists():
        path.write_text(json.dumps({"protocol": PROTOCOL, "label": "Stage AK global flow: the Stage AG cell at cap 4 "
                                    "with jalr driven by RD (override; table default pc); ids ak-g-jalr-<d>",
                                    "driver": LABEL, "cells": cells}, indent=1, sort_keys=True) + "\n")
    elif json.loads(path.read_text())["cells"] != cells:
        raise SystemExit("ak_g.py: stage-ak roster differs from the Stage AK cell list")


def override_table(rp):
    """In place, once per process: role_pair.TARGET_MAP jalr pc -> rd (refuses any other starting value)."""
    for k, v in DRIVER_OVERRIDE.items():
        now = rp.TARGET_MAP.get(k)
        if now == v and STATE.get("applied"):
            continue
        if now != TABLE_DEFAULT[k]:
            raise SystemExit(f"ak_g.py: role_pair.TARGET_MAP[{k!r}] is {now!r}, expected the table default "
                             f"{TABLE_DEFAULT[k]!r} before the override")
        rp.TARGET_MAP[k] = v
    STATE.update(applied=True, table_after=dict(rp.TARGET_MAP))
    return STATE


def wrap(AGCell, portable):
    class AKCell(AGCell):
        def __init__(self, args, case, cfg, out):
            super().__init__(args, case, cfg, out)
            if case != CASE or self.target != DRIVER_OVERRIDE[CASE]:
                raise SystemExit(f"ak_g.py: cell target {self.target!r} for {case!r}; Stage AK runs jalr driven by rd")
            self.record["driver"] = LABEL
            self.record["stage_ak"] = {"protocol": PROTOCOL, "driver": LABEL, "target": self.target,
                                       "table_default": TABLE_DEFAULT, "override": DRIVER_OVERRIDE,
                                       "wrapper_sha256": sha(__file__),
                                       "how": "role_pair.TARGET_MAP['jalr'] set to 'rd' in this process after su_g's "
                                              "frozen-table check; the cell takes its target from the table"}
    return AKCell


def bind(ag_g):
    sp = ag_g.bind_ag(GT, AREA_PREFIX, (CASE,), DRAWS, TAG, wrap)
    load_u = sp.ps.load

    def load_ak(bundle):
        out = load_u(bundle)                       # su_g: frozen-table check + widening, once
        override_table(out[0].rp)
        return out
    sp.ps.load = load_ak
    claim_ag = sp.claim

    def claim_ak(root, record):
        record = dict(record, stage_ak={"protocol": PROTOCOL, "driver": LABEL, "wrapper_sha256": sha(__file__),
                                        "ag_g_sha256": sha(ag_g.__file__), "cells": list(ROOTS),
                                        "table_after_override": STATE.get("table_after")})
        claim_ag(root, record)
    sp.claim = claim_ak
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
            print(json.dumps({"refused": ["probe-g --root jalr-<d> --host eda-N"]}, indent=1))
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
