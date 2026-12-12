#!/usr/bin/env python3
"""All-8 stage 1 NO-MODEL CELL REHEARSAL: the production a8-g cell (a8_g.py with the December 7 width fixes: v server
entries + a8o, audit width prefix, report rule), run end to end on a rehearsal root with stored helper responses.

  python3 -B a8_gr.py roster
  python3 -B a8_gr.py {check|stage|preflight|run|report|audit} --root <case>-91 [--host H]

Differences from an evaluation cell, all in this process or in commands this process sends:
  model turns   launch_cell.Cell.model_turn is replaced by a copy of a STORED response (tools-rehearsal/stored/
                <case>-<label>-response.json, read-only copies of draw-21 cells); no provider is started, no model call.
  provider      every server command of the cell gets tools-rehearsal stub dir on PYTHONPATH; its sitecustomize.py
                replaces serv_cti.provider_binding by a labelled stub (the stored response has no measured turn), in the
                gate and in every later re-derivation (final, long, audit).
  location      roots tools-rehearsal/roots/<case>-91, server area artifacts/all8-rerun-20261207/stage-1/rehearsal-cells/.
Everything else (P0, SST, gate, H proofs, retry, child batch, final at 8, audit, report) is the production code path.
Records are rehearsal evidence only, never evaluation results.
"""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import a8_g  # noqa: E402
import a8_gd  # noqa: E402

su_g, sp = a8_g.su_g, a8_g.sp
GR = a8_g.STAGE1 / "tools-rehearsal"
DRAWS = (91,)
ROOT_NAMES = tuple(f"{c}-{d}" for d in DRAWS for c in a8_g.CASES)
AREA_PREFIX = "artifacts/all8-rerun-20261207/stage-1/rehearsal-cells/"
STORED = GR / "stored"
TEMPLATE = a8_g.GT / "roots" / "add-21" / "config.json"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def stub_dir(cfg):
    return f"{cfg['fp']}/artifacts/all8-rerun-20261207/stage-1/rehearsal-tools/stub"


def write_roster():
    GR.mkdir(exist_ok=True)
    tmpl = json.loads(TEMPLATE.read_text())
    cells = {}
    for n in ROOT_NAMES:
        area = AREA_PREFIX + n
        cells[n] = {"case": n.rsplit("-", 1)[0], "cell": f"a8-g-{n}", "config": f"roots/{n}/config.json",
                    "outputs": f"roots/{n}/client", "server_area": area}
        cfg = GR / "roots" / n / "config.json"
        if not cfg.exists():
            cfg.parent.mkdir(parents=True, exist_ok=True)
            cfg.write_text(json.dumps(dict(tmpl, server_area=area), indent=1) + "\n")
    roster = {"cells": cells, "protocol": a8_g.PROTOCOL, "label": "All-8 stage 1 no-model cell rehearsal (a8_gr.py)"}
    (GR / "roster.json").write_text(json.dumps(roster, indent=1, sort_keys=True) + "\n")
    STORED.mkdir(exist_ok=True)
    src = a8_g.GT / "roots"
    for case, labels in (("jalr", ("h",)), ("add", ("h", "h2"))):
        for label in labels:
            dst = STORED / f"{case}-{label}-response.json"
            if not dst.exists():
                shutil.copyfile(src / f"{case}-21" / "client" / "cells" / f"a8-g-{case}-21" / f"{label}-response.json", dst)
    return {"roster": str(GR / "roster.json"), "stored": sorted(p.name for p in STORED.iterdir())}


def rehearsal_class(root):
    base_factory = a8_gd.a8d_class if root.startswith("slt-") else a8_g.a8_class

    def factory(portable, PSCell):
        Base = base_factory(portable, PSCell)
        lc = portable.lc

        class A8RCell(Base):
            def __init__(self, args, case, cfg, out):
                super().__init__(args, case, cfg, out)
                self._a8r_stub = stub_dir(cfg)
                self.record["all8"]["rehearsal"] = {
                    "tool": "a8_gr.py", "tool_sha256": sha(__file__), "model_turns": "stored responses (no model call)",
                    "provider_binding": f"stubbed via {self._a8r_stub}/sitecustomize.py", "stub_injections": 0,
                    "turns": []}

            def ssh(self, label, shell, stdin=None, timeout=None, check=True):
                n = shell.count("PYTHONPATH=.:src ")
                if n:
                    shell = shell.replace("PYTHONPATH=.:src ", f"PYTHONPATH=.:src:{self._a8r_stub} ")
                    self.record["all8"]["rehearsal"]["stub_injections"] += n
                return super().ssh(label, shell, stdin=stdin, timeout=timeout, check=check)

        def stored_turn(self, label, request_local, purpose, targets, iteration, new_session):
            src = STORED / f"{self.case_key}-{label}-response.json"
            started = time.monotonic()
            if not src.is_file():
                raise lc.CellStop("rehearsal_no_stored_turn", turn=label)
            art = self.local / f"{label}-model"
            art.mkdir(exist_ok=True)
            (art / "REHEARSAL.txt").write_text("no model call: stored response copied by a8_gr.py\n")
            response = self.local / f"{label}-response.json"
            shutil.copyfile(src, response)
            self.seq += 1
            self.record["all8"]["rehearsal"]["turns"].append({"label": label, "stored": src.name,
                                                               "sha256": sha(src)})
            end = time.monotonic()
            self.telemetry({"kind": "model", "label": label, "purpose": purpose, "rc": 0, "timeout": 0,
                            "wall": end - started, "session_mode": "rehearsal-stored"})
            self.after_step(f"model:{label}", end)
            return response, art
        lc.Cell.model_turn = stored_turn                 # this process only
        return A8RCell
    return factory


def bind(root):
    a8_g.GT, a8_g.AREA_PREFIX = GR, AREA_PREFIX
    a8_g.DRAWS, a8_g.ROOT_NAMES = DRAWS, ROOT_NAMES
    a8_g.bind_a8()
    sp.si_class = rehearsal_class(root)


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
