#!/usr/bin/env python3
"""control-flow cohort (PROTOCOL.md): BGE and JALR, one case per independent root, on the prospective-siblings
combined profile with the accepted fs_cell v2 pre-launch fallback.

  python3 -B ctl.py verify    --case bge|jalr --bundle B     # zero cost: roster, configs, v2 bytes, no duplicate
  python3 -B ctl.py check|stage|preflight|rehearse --case C --bundle B
  python3 -B ctl.py run|attrib|report              --case C --bundle B

Everything is the unchanged prospective-siblings ps.py (and through it combined-width, the portable bundle, prem.py,
fs_pure.py, pscw.py, cw_attrib.py). In THIS process only, ps.py is rebound to:
  * ps.CELLS / ps.ORDER  -> {case: roster cell}, (case,)     the new registered roster, one case per root, no order
  * ps.AREA              -> the roster server area of that case (its own tools/, preflight and cell directories)
  * ps.FS_DIR            -> <root>/v2/fresh-sibling, holding a byte copy of prelaunch-fallback/accepted/fs_cell.py
                            (sha = receipt patched_sha256; re-derived from the unchanged original by apply.py), with
                            tools/ and ../mixed-target symlinked to the real, unchanged directories
--config and --outputs are fixed by roster.json. `run` writes <root>/DISPATCHED.json exclusively after the existing
ps.run_gate passes, so a case is dispatched at most once even if its run later stops.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import time

HERE = Path(__file__).resolve().parent
CW = HERE.parent
RE = CW.parent
PS_DIR = CW / "prospective-siblings"
PF = PS_DIR / "prelaunch-fallback"
sys.dont_write_bytecode = True
sys.path.insert(0, str(PS_DIR))
import ps  # noqa: E402  (unchanged; imports combined-width cw.py and ps_pure)

ROSTER = HERE / "roster.json"
ROOTS = HERE / "roots"
ORIGINAL = RE / "fresh-sibling" / "fs_cell.py"
V2 = PF / "accepted" / "fs_cell.py"
RECEIPT = PF / "accepted" / "receipt.json"
CASES = ("bge", "jalr")
PS_CMDS = ("check", "stage", "preflight", "rehearse", "run", "attrib", "report")
CASE_CMDS = ("run", "attrib", "report")
AREA_PREFIX = "artifacts/report-evaluation-20261130/combined-width/control-flow/"
WORKTREE = "worktrees/portable-flows-0edcca7"
PRIOR_CELLS = (CW / "acceptance" / "client" / "cells", PS_DIR / "acceptance" / "client" / "cells")


def load_json(path):
    return json.loads(Path(path).read_bytes())


def roster_problems(r):
    cases, p = r.get("cases") or {}, []
    if set(cases) != set(CASES):
        return [f"roster cases {sorted(cases)} != {list(CASES)}"]
    for key in ("cell", "config", "outputs", "server_area"):
        vals = [cases[c].get(key) for c in CASES]
        if len(set(vals)) != len(vals):
            p.append(f"roster {key} is shared between cases: {vals}")
    for c, e in cases.items():
        if e.get("cell") != f"ctl-{c}-1":
            p.append(f"{c}: cell {e.get('cell')!r} is not ctl-{c}-1")
        if e.get("target") != "pc":
            p.append(f"{c}: target {e.get('target')!r} (the role map pins pc)")
        if e.get("server_area") != AREA_PREFIX + c:
            p.append(f"{c}: server area {e.get('server_area')!r}")
        if e.get("config") != f"roots/{c}/config.json" or e.get("outputs") != f"roots/{c}/client":
            p.append(f"{c}: config/outputs not under roots/{c}/")
    return p


def config_problems(r):
    p, hosts = [], {}
    for c, e in (r.get("cases") or {}).items():
        cfg = load_json(HERE / e["config"])
        hosts[c] = cfg.get("host")
        want = {"server_area": e["server_area"], "commit": ps.cw.PIN, "h_proof_jobs": 8, "worktree": WORKTREE}
        p += [f"{c}: config {k} {cfg.get(k)!r} != {v!r}" for k, v in want.items() if cfg.get(k) != v]
    if len(set(hosts.values())) != len(hosts):
        p.append(f"the two roots share a host: {hosts}")
    return p


def version_problems():
    """v2 is the accepted, receipt-bound re-derivation of the unchanged original (no new controller code)."""
    receipt, p = load_json(RECEIPT), []
    if ps.sha(ORIGINAL) != receipt["base_sha256"]:
        p.append("fresh-sibling/fs_cell.py is not the receipt's base (the original changed)")
    if ps.sha(V2) != receipt["patched_sha256"]:
        p.append("accepted/fs_cell.py is not the receipt's patched source")
    spec = importlib.util.spec_from_file_location("ctl_psfb_apply", PF / "apply.py")
    apply = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(apply)
    if apply.patch_text(ORIGINAL.read_bytes().decode()).encode() != V2.read_bytes():
        p.append("apply.py does not re-derive accepted/fs_cell.py from the original")
    return p


def dup_problems(r, case, cmd, roots=ROOTS):
    e, p = r["cases"][case], []
    cell = e["cell"]
    for other in CASES:
        if other != case and (roots / other / "client" / "cells" / cell).exists():
            p.append(f"{cell} exists under the {other} root")
    for d in PRIOR_CELLS:
        if d.is_dir() and any(x.name.startswith("ctl-") for x in d.iterdir()):
            p.append(f"a ctl-* cell exists in an earlier cohort root {d}")
    if cmd == "run":
        if (roots / case / "DISPATCHED.json").exists():
            p.append(f"{case} was already dispatched (DISPATCHED.json): at most once")
        if (roots / case / "client" / "cells" / cell).exists():
            p.append(f"{cell} already exists: one draw, never rerolled")
    return p


def materialize(root):
    """<root>/v2/fresh-sibling: the accepted v2 bytes plus symlinks; created once, verified every time."""
    d = Path(root) / "v2"
    fsd = d / "fresh-sibling"
    if not fsd.exists():
        fsd.mkdir(parents=True)
        with open(fsd / "fs_cell.py", "xb") as f:
            f.write(V2.read_bytes())
        os.symlink(RE / "fresh-sibling" / "tools", fsd / "tools")
        os.symlink(RE / "mixed-target", d / "mixed-target")
    if ((fsd / "fs_cell.py").read_bytes() != V2.read_bytes()
            or (fsd / "tools").resolve() != (RE / "fresh-sibling" / "tools").resolve()
            or (d / "mixed-target").resolve() != (RE / "mixed-target").resolve()):
        raise SystemExit(f"{d} is not the accepted v2 composition directory")
    return fsd


def bind(case, bundle, roots=ROOTS, roster=None):
    """Rebind ps.py for one case and load the bundle with the v2 controller; returns (entry, outputs, loaded)."""
    r = roster or load_json(ROSTER)
    e = r["cases"][case]
    ps.FS_DIR = materialize(roots / case)
    ps.AREA = e["server_area"]
    ps.CELLS, ps.ORDER = {case: e["cell"]}, (case,)
    loaded = ps.load(bundle)
    portable, fs, _ = loaded
    if portable.rp.TARGET_MAP[case] != e["target"]:
        raise SystemExit(f"role map pins {portable.rp.TARGET_MAP[case]} for {case}, roster says {e['target']}")
    if Path(fs.__file__).resolve() != (ps.FS_DIR / "fs_cell.py").resolve():
        raise SystemExit("the composed controller is not the v2 copy")
    return e, (roots / case / "client").resolve(), loaded


def claim(root, record):
    with open(Path(root) / "DISPATCHED.json", "x") as f:
        f.write(json.dumps(record, indent=1, sort_keys=True) + "\n")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("cmd", choices=("verify",) + PS_CMDS)
    p.add_argument("--case", required=True, choices=CASES)
    p.add_argument("--bundle", required=True, type=Path)
    a = p.parse_args(argv)
    r = load_json(ROSTER)
    problems = roster_problems(r) + config_problems(r) + version_problems() + dup_problems(r, a.case, a.cmd)
    if problems:
        print(json.dumps({"case": a.case, "cmd": a.cmd, "refused": problems}, indent=1))
        return 2
    if a.cmd == "verify":
        print(json.dumps({"case": a.case, "ok": True, "cell": r["cases"][a.case]["cell"],
                          "v2_sha256": ps.sha(V2), "original_sha256": ps.sha(ORIGINAL)}, indent=1))
        return 0
    e, out, (portable, fs, Cell) = bind(a.case, a.bundle)
    cfg = HERE / e["config"]
    if a.cmd == "run":
        gate = ps.run_gate(out, a.case)                     # the existing gate: passing rehearsal + preflight, no cell
        if gate:
            print(json.dumps({"case": a.case, "refused": gate}, indent=1))
            return 2
        claim(ROOTS / a.case, {"case": a.case, "cell": e["cell"], "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                               "config_sha256": ps.sha(cfg), "fs_cell_sha256": ps.sha(ps.FS_DIR / "fs_cell.py"),
                               "bundle_manifest_sha256": portable.manifest_sha(), "server_area": e["server_area"]})
    out.mkdir(parents=True, exist_ok=True)
    return ps.main([a.cmd, "--bundle", str(a.bundle), "--config", str(cfg), "--outputs", str(out)]
                   + (["--case", a.case] if a.cmd in CASE_CMDS else []))


if __name__ == "__main__":
    raise SystemExit(main())
