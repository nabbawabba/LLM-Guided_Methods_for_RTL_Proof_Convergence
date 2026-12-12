#!/usr/bin/env python3
"""NO-MODEL rehearsal of a8_gs.py (SLT driving rule + child round kept on the switched target, core e2aa201).

  python3 -B a8_gsr.py roster
  python3 -B a8_gsr.py {check|stage|preflight|run|report|audit} --root slt-92 [--host H]

The production a8_gs cell on rehearsal root slt-92 (tools-rehearsal-drive/, server area
artifacts/all8-rerun-20261207/stage-1/rehearsal-cells/slt-92), with a8_gr.py's rehearsal layer: model turns are
copies of STORED responses (slt-h = slt-25's batch-1 response; slt-h2 = the same file, used only if the child round
reaches its model turn), the provider binding is stubbed, everything else (P0, switch, SST, gate, H proof, retry,
child init with --drive-past-p0-proved, child SST and its witness check, final at 8, audit) is the production path.
Records are rehearsal evidence only.
"""
import json
from pathlib import Path
import shutil
import sys
import types

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import a8_g  # noqa: E402
import a8_gr  # noqa: E402
import a8_gs  # noqa: E402

su_g, sp = a8_g.su_g, a8_g.sp
GR = a8_g.STAGE1 / "tools-rehearsal-drive"
DRAWS = (92,)
ROOT_NAMES = ("slt-92",)
AREA_PREFIX = "artifacts/all8-rerun-20261207/stage-1/rehearsal-cells/"
SRC = a8_g.GT / "roots" / "slt-25" / "client" / "cells" / "a8-g-slt-25" / "h-response.json"


def write_roster():
    GR.mkdir(exist_ok=True)
    tmpl = json.loads(a8_gs.TEMPLATE.read_text())
    n = ROOT_NAMES[0]
    area = AREA_PREFIX + n
    cells = {n: {"case": "slt", "cell": f"a8-g-{n}", "config": f"roots/{n}/config.json", "outputs": f"roots/{n}/client",
                 "server_area": area}}
    cfg = GR / "roots" / n / "config.json"
    if not cfg.exists():
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(json.dumps(dict(tmpl, server_area=area, commit=a8_gs.COMMIT, worktree=a8_gs.WORKTREE,
                                       peer=str(a8_gs.PEER)), indent=1) + "\n")
    (GR / "roster.json").write_text(json.dumps({"cells": cells, "protocol": a8_g.PROTOCOL,
                                                "label": "a8_gs no-model rehearsal (a8_gsr.py)"},
                                               indent=1, sort_keys=True) + "\n")
    stored = GR / "stored"
    stored.mkdir(exist_ok=True)
    for label in ("h", "h2"):
        dst = stored / f"slt-{label}-response.json"
        if not dst.exists():
            shutil.copyfile(SRC, dst)
    return {"roster": str(GR / "roster.json"), "stored": sorted(p.name for p in stored.iterdir())}


def bind(root):
    a8_g.COMMIT, a8_g.WORKTREE, a8_g.PEER = a8_gs.COMMIT, a8_gs.WORKTREE, a8_gs.PEER
    a8_g.GT, a8_g.AREA_PREFIX = GR, AREA_PREFIX
    a8_g.DRAWS, a8_g.ROOT_NAMES = DRAWS, ROOT_NAMES
    a8_g.bind_a8()
    a8_gr.STORED = GR / "stored"
    a8_gr.a8_gd = types.SimpleNamespace(a8d_class=a8_gs.a8s_class)   # the rehearsal layer on top of the a8_gs cell
    sp.si_class = a8_gr.rehearsal_class(root)
    sp.preflight = a8_gs.preflight_s(sp.preflight)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["roster"]:
        print(json.dumps(write_roster(), indent=1))
        return 0
    if not argv or argv[0] not in ("check", "stage", "preflight", "run", "report", "audit"):
        raise SystemExit(__doc__)
    p = su_g.problems()
    if p:
        print(json.dumps({"refused": p}, indent=1))
        return 2
    root = argv[argv.index("--root") + 1] if "--root" in argv[:-1] else None
    if root not in ROOT_NAMES:
        print(json.dumps({"refused": [f"--root must be one of {list(ROOT_NAMES)}"]}, indent=1))
        return 2
    bind(root)
    if argv[0] == "audit":
        import a8_audit
        host = argv[argv.index("--host") + 1] if "--host" in argv[:-1] else "eda-2"
        e = sp.load_json(GR / "roster.json")["cells"][root]
        cfg = sp.load_json(GR / e["config"])
        out = a8_audit.audit([f"{cfg['fp']}/{e['server_area']}/{e['cell']}"], host)
        local = GR / "roots" / root / "client" / "cells" / e["cell"]
        if local.is_dir() and not (local / "audit-all8.json").exists():
            (local / "audit-all8.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
        print(json.dumps({k: out[k] for k in ("ok", "counts", "problems")}, indent=1, sort_keys=True))
        return 0 if out["ok"] else 2
    return sp.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
