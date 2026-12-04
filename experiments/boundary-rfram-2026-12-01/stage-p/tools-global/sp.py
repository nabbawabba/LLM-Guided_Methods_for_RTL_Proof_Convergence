#!/usr/bin/env python3
"""Stage P global cell rp-g-<case>-<d> (d = 1..3): the Stage M sl.py with exactly three changes, (1) draw-numbered roots
`<case>-<d>` with their own server area stage-p/global/<case>-<d>, (2) the staged prem.py is the fresh-sibling accepted
copy with the one-line bound_premises fix (Stage P PROTOCOL.md, fork step; re-derived from the accepted bytes at every
bind, see prem_fix_problems), (3) protocol path. Everything below is the Stage M/L text.

Stage L global flow (../PROTOCOL.md): the Stage I global cell (si.py) with ONE change, the connected final uses the
full remaining clock: L = min(1800, floor(remaining - 25)) on the client and the server (no 600 s cap), plus read-only
per-target determination stamps (server/detstamp.py) so that credit time can be read at determination, not call end.
The BH arm of Stage L is this cell's final; the M2 arm is another tool started from the same prefix end F.

  python3 -B sl.py verify    --root add|xori|srai|jalr|bge|sw                 # zero cost
  python3 -B sl.py check     --root R                                         # local only
  python3 -B sl.py stage     --root R                                         # copy server tools; sha256 both ends
  python3 -B sl.py preflight --root R [--host eda-N]                          # zero Jasper, zero model
  python3 -B sl.py run       --root R --host eda-N                            # ONE draw, dispatched at most once
  python3 -B sl.py attrib    --root R                                         # zero Jasper (ps_attrib: screen/final 8)
  python3 -B sl.py report    --root R

The latest accepted global field flow (control-flow/ctl.py -> prospective-siblings/ps.py -> combined-width cw.py -> the
built portable bundle + fs_cell v2 + prem.py / fs_pure.py) imported UNCHANGED, with its accepted high-resource widths
(shared screen 8 via `--h-proof-jobs 8`, connected finals 8 + readback, everything else 2). In THIS process only:
  * pin          cw.PIN -> 1dd8587 (as Stage D); worktree worktrees/stage-d-rfram-20261201; peer stage-d/client
  * boundary     args.boundary -> rf_ram (as Stage D); stock M2 loop init gets --enable-prev (as Stage D)
  * clock        fb.BUDGET 900 -> 1800 (case clock, passed as --budget); b2.RESERVE 250 -> 500 (learning dispatch
                 cutoff t0 + 1300); mg.LEARNING_MARK 650 -> 1300 (record); fb.MAX_FINAL 300 -> 1800 (client final
                 estimate L = min(1800, floor(remaining - 25)), skipped if < 30). Reserve 25 s, allowance
                 A = min(300, floor((P - 20 n) / n)) (accepted cap 300, not Stage D's 82), grants, guards: unchanged
  * final cap    server: finals go to bgcl8.py (= Stage I bgci8.py + detstamp; sicap: extend_solve / final_solve
                 MAX_SECONDS 1800); the conditional final goes through the Stage L pscw.py (sicap 1800 + detstamp)
  * host         --host at preflight/run (config host is only the default); recorded in DISPATCHED.json
  * gate         preflight_ok + no cell + not dispatched (no rehearsal root; Stage D cells exercised the prefix)
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
RE = PROJECT / "report-evaluation-2026-11-30"
CW_DIR = RE / "combined-width"
CTL_FILE = CW_DIR / "control-flow" / "ctl.py"
BUNDLE = CW_DIR / "acceptance" / "bundle"
sys.dont_write_bytecode = True


def _load_ctl():
    spec = importlib.util.spec_from_file_location("sl_ctl", CTL_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ctl = _load_ctl()
ps = ctl.ps
cw, pp = ps.cw, ps.pp

COMMIT = "1dd8587e9efd861a165199cfa97f0b656181d0d5"
WORKTREE = "worktrees/stage-d-rfram-20261201"
AREA_PREFIX = "artifacts/boundary-rfram-20261201/stage-p/global/"
PEER = (HERE.parents[1] / "stage-d" / "client").resolve()
CLAUDE = os.environ.get("CIV_CLAUDE_BIN") or shutil.which("claude") or "claude"
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
BOUNDARY = "rf_ram"
CASES = ("add", "xori", "srai", "jalr", "bge", "sw")
DRAWS = (1, 2, 3)
ROOT_NAMES = tuple(f"{c}-{d}" for c in CASES for d in DRAWS)
CLOCK = {"budget": 1800.0, "learning_cutoff": 1300.0, "final_max": 1800, "final_reserve": 25.0, "allowance_cap": 300}
WIDTHS = {"p0": 2, "sst": 2, "gate": 2, "shared_screen": 8, "retry_60s": 2, "bh_continuation": 2, "m2_q_eq_h": 2,
          "m2_loop_other_phases": 2, "connected_final": 8, "conditional_final": 8}
ROSTER = HERE / "roster.json"
ROOTS = HERE / "roots"
SERVER = {"pscw.py": HERE / "server" / "pscw.py", "bgcl8.py": HERE / "server" / "bgcl8.py",
          "sicap.py": HERE / "server" / "sicap.py", "detstamp.py": HERE / "server" / "detstamp.py",
          "prem.py": HERE / "server" / "prem.py"}
PREM_ACCEPTED = PROJECT / "report-evaluation-2026-11-30" / "fresh-sibling" / "staging" / "prem.py"
PREM_FIX = ('    again = derive_premises(a, [c["candidate_id"] for c in saved["candidates"]])\n',
            '    again = derive_premises(a, [c["candidate_id"] for c in saved["derived"]["candidates"]])   # Stage P fix\n')
FINAL_MAP = {"b2_final.py": "bgcl8.py", "pair_final.py": "bgcl8.py", "longc.py": "lccw.py", "longh.py": "lccw.py"}
LOOP_INIT = re.compile(r"loop-init-.+")
HOST = re.compile(r"eda-[1-4]")
_BOUND = {}


def load_json(path):
    return json.loads(Path(path).read_bytes())


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def prem_fix_problems():
    """The staged prem.py must be the accepted fresh-sibling staging copy with exactly the one Stage P line replaced:
    premises.json is written as {"derived": {...}, "args": {...}} by `select`, so bound_premises must read the candidate
    list under "derived" (it read the top level: KeyError 'candidates', Stage M rm-g-sw-1)."""
    old = PREM_ACCEPTED.read_text()
    if old.count(PREM_FIX[0]) != 1:
        return ["the accepted prem.py does not hold the Stage P fix site exactly once"]
    if SERVER["prem.py"].read_text() != old.replace(PREM_FIX[0], PREM_FIX[1]):
        return ["server/prem.py is not the accepted prem.py with exactly the Stage P one-line fix"]
    return []


def roster_problems(r):
    p, cells = [], r.get("cells") or {}
    if set(cells) != set(ROOT_NAMES):
        return [f"roster roots {sorted(cells)} != {sorted(ROOT_NAMES)}"]
    for key in ("cell", "config", "outputs", "server_area"):
        vals = [cells[n].get(key) for n in ROOT_NAMES]
        if len(set(vals)) != len(vals):
            p.append(f"roster {key} is shared between roots")
    for n, e in cells.items():
        case, draw = n.rsplit("-", 1)
        want = {"case": case, "cell": f"rp-g-{case}-{draw}", "server_area": AREA_PREFIX + n,
                "config": f"roots/{n}/config.json", "outputs": f"roots/{n}/client"}
        p += [f"{n}: {k} {e.get(k)!r} != {v!r}" for k, v in want.items() if e.get(k) != v]
    return p


def config_problems(r, name):
    e = r["cells"][name]
    cfg = load_json(HERE / e["config"])
    want = {"server_area": e["server_area"], "commit": COMMIT, "worktree": WORKTREE, "peer": str(PEER),
            "claude": CLAUDE, "h_proof_jobs": 8, "fp": FP}
    return [f"{name}: config {k} {cfg.get(k)!r} != {v!r}" for k, v in want.items() if cfg.get(k) != v]


def dup_problems(r, name, cmd, roots=ROOTS):
    e, p = r["cells"][name], []
    for other in ROOT_NAMES:
        if other != name and (roots / other / "client" / "cells" / e["cell"]).exists():
            p.append(f"{e['cell']} exists under the {other} root")
    if cmd == "run":
        if (roots / name / "DISPATCHED.json").exists():
            p.append(f"{name} was already dispatched (DISPATCHED.json): at most once")
        if (roots / name / "client" / "cells" / e["cell"]).exists():
            p.append(f"{e['cell']} already exists: one draw, never rerolled")
    return p


def si_class(portable, PSCell):
    lc = portable.lc

    class SICell(PSCell):
        """PSCell (accepted) with the rf_ram job boundary, prev_v1 in M2's natural loop, and the Stage I clock."""

        def __init__(self, args, case, cfg, out):
            if getattr(args, "boundary", None) != BOUNDARY or float(args.budget) != CLOCK["budget"]:
                raise SystemExit(f"Stage L cells: --boundary {BOUNDARY}, --budget {CLOCK['budget']}")
            super().__init__(args, case, cfg, out)
            self.record["stage_l"] = {
                "protocol": "boundary-rfram-2026-12-01/stage-p/PROTOCOL.md", "stage_p_prem_fix": PREM_FIX[1].strip(),
                "boundary": BOUNDARY,
                "clock": dict(CLOCK), "widths": dict(WIDTHS), "m2_loop_init_extra": ["--enable-prev"],
                "tool_map": dict(portable.MAP), "pin": COMMIT, "host": cfg["host"],
                "bound": {"fb.BUDGET": portable.fb.BUDGET, "fb.MAX_FINAL": portable.fb.MAX_FINAL,
                          "b2.RESERVE": portable.b2.RESERVE, "mg.LEARNING_MARK": portable.mg.LEARNING_MARK,
                          "mg.H_MAX": portable.mg.H_MAX, "fb.SERVER_RESERVE": portable.fb.SERVER_RESERVE},
                "sha256": dict({"sl.py": sha(Path(__file__))}, **{n: sha(p) for n, p in SERVER.items()}),
                "credit_time": "first_defensible_t: controller-local monotonic seconds since t0 (taken just before "
                               "the P0 dispatch) at which the ssh call returning the first validated proof ended; "
                               "branch times are virtual (shared prefix F + branch elapsed). Not Jasper's time."}

        def stage(self, label, module, args, timeout, stage_dir=None):
            if LOOP_INIT.fullmatch(label):
                args = [str(a) for a in args]
                if "--enable-prev" in args or "--enable-capture" not in args:
                    raise lc.CellStop("stage_l_binding", label=label, args=args)
                args = args + ["--enable-prev"]
                self.record["stage_l"].setdefault("loop_inits", []).append({"label": label, "args": args})
            return PSCell.stage(self, label, module, args, timeout, stage_dir)

    return SICell


def build_args(portable, cfg, case, cell, out):
    a = portable.build_args(cfg, case, cell, out)
    a.boundary = BOUNDARY
    return a


def bind(name, roster=None, roots=ROOTS, host=None):
    r = roster or load_json(ROSTER)
    problems = roster_problems(r)
    if problems:
        raise SystemExit(f"roster refused: {problems}")
    e = r["cells"][name]
    if _BOUND and _BOUND.get("name") != name:
        raise SystemExit("one root per process")
    if not _BOUND:
        fix = prem_fix_problems()
        if fix:
            raise SystemExit(f"prem.py refused: {fix}")
        ps.ACCEPTED = dict(ps.ACCEPTED, **{"prem.py": SERVER["prem.py"]})   # this process only, after the re-derivation
        cw.PIN = COMMIT
        cw.MAP = dict(cw.MAP, **FINAL_MAP)
        ps.SERVER_FILES = dict(ps.SERVER_FILES, **SERVER)
        ps.FS_DIR = ctl.materialize(roots / name)
        ps.AREA = e["server_area"]
        ps.CELLS, ps.ORDER = {e["case"]: e["cell"]}, (e["case"],)
        portable, fs, PSCell = ps.load(BUNDLE)
        fb, b2, mg = portable.fb, portable.b2, portable.mg
        if (fb.BUDGET, fb.MAX_FINAL, b2.RESERVE, mg.LEARNING_MARK, mg.H_MAX, fb.SERVER_RESERVE) != (900.0, 300, 250.0,
                                                                                                    650.0, 300, 25.0):
            raise SystemExit("the accepted clock constants are not the expected frozen values")
        fb.BUDGET, fb.MAX_FINAL = CLOCK["budget"], CLOCK["final_max"]
        b2.RESERVE = CLOCK["budget"] - CLOCK["learning_cutoff"]
        mg.LEARNING_MARK = CLOCK["learning_cutoff"]
        if Path(fs.__file__).resolve() != (ps.FS_DIR / "fs_cell.py").resolve():
            raise SystemExit("the composed controller is not the v2 copy")
        _BOUND.update(name=name, portable=portable, fs=fs, PSCell=PSCell, Cell=si_class(portable, PSCell))
    portable = _BOUND["portable"]
    cfg = cw.check_config(portable.load_config(HERE / e["config"]))
    if host is not None:
        if not HOST.fullmatch(host):
            raise SystemExit("--host must be eda-1..eda-4")
        cfg["host"] = host
    if cfg["server_area"] != ps.AREA:
        raise SystemExit("config server_area is not the bound area")
    out = portable.outputs((HERE / e["outputs"]).resolve(), cfg)
    return e, cfg, out, portable, _BOUND["Cell"]


def preflight(portable, Cell, cfg, out, case):
    args = build_args(portable, cfg, case, "plan-only", out)
    args.cell = "preflight-" + time.strftime("%Y%m%dt%H%M%S", time.gmtime())
    c = Cell(args, case, cfg, out)
    rec, probes, q = c.zero_preflight(), {}, ps.shlex.quote
    if rec.get("outcome") == "preflight_ok":
        for tool in ("lccw.py", "bgcl8.py"):
            rc, _, err, _, _ = c.remote(f"help-{tool}", f"python3 -B {q(str(c.tools / tool))} --help", 120)
            if rc != 0:
                rec.update(outcome="preflight_helper_failed", stop={"tool": tool, "stderr": err[-1500:]})
                break
        else:
            for mode in ("h", "final"):
                rc, payload, err, _, _ = c.remote(f"probe-{mode}", f"python3 -B {q(str(c.tools / 'pscw.py'))} probe "
                                                                   f"--ws {q(cfg['fp'])} --mode {mode}", 300)
                probes[mode] = {"rc": rc, "payload": payload, "stderr": err[-1500:]}
            want = {"h": (2, False, [300, 300]), "final": (8, True, [1800, 1800])}
            bad = [m for m, p in probes.items() if not (p["rc"] == 0 and (p["payload"] or {}).get("ok") is True and (
                (p["payload"] or {}).get("final_jobs"), (p["payload"] or {}).get("width_readback"),
                (p["payload"] or {}).get("final_cap")) == want[m])]
            if bad:
                rec.update(outcome="preflight_probe_failed", stop={"probes": bad})
        c.record["stage_l"]["probes"] = probes
        c.save()
    result = {k: rec.get(k) for k in ("cell", "server_cell", "outcome", "stop", "server_head", "capabilities",
                                      "portable", "prospective_siblings", "combined_width", "stage_l", "boundary",
                                      "budget_seconds")}
    with open(out / f"{args.cell}.json", "x") as f:
        f.write(json.dumps(result, indent=1, sort_keys=True, default=str) + "\n")
    return result


def run_gate(out, cell):
    problems = []
    pre = sorted(out.glob("preflight-*.json"))
    if not pre or load_json(pre[-1]).get("outcome") != "preflight_ok":
        problems.append("the latest preflight of this root is not preflight_ok")
    if (out / "cells" / cell).exists():
        problems.append(f"{cell} exists: one draw per case, never rerolled")
    return problems


def claim(root, record):
    with open(Path(root) / "DISPATCHED.json", "x") as f:
        f.write(json.dumps(record, indent=1, sort_keys=True) + "\n")


def report(out, cell):
    d = out / "cells" / cell
    rec = load_json(d / "cell.json")
    att = load_json(d / "attribution.json") if (d / "attribution.json").is_file() else None
    reasons = cw.infrastructure(d) + pp.sibling_problems(rec)
    result = {"cell": cell, "technically_valid": not reasons, "reasons": reasons, "width": cw.acceptance(att),
              "reading": pp.reading(rec, att), "stage_l": rec.get("stage_l"),
              "credited_900": {a: {t: v for t, v in ((x or {}).get("credited") or {}).items()
                                   if (v or {}).get("t") is not None and v["t"] <= 900.0}
                               for a, x in ((rec.get("pair") or {}).get("arms") or {}).items()},
              "model_accounting": sorted(p.name for p in (d / "accounting" / "tasks").glob("*.json")
                                         if not p.name.endswith(".start.json"))
              if (d / "accounting" / "tasks").is_dir() else []}
    with open(d / "acceptance.json", "x") as f:
        f.write(json.dumps(result, indent=1, sort_keys=True, default=str) + "\n")
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("cmd", choices=("verify", "check", "stage", "preflight", "run", "attrib", "report"))
    p.add_argument("--root", required=True, choices=ROOT_NAMES)
    p.add_argument("--host")
    a = p.parse_args(argv)
    if a.cmd == "run" and not a.host:
        p.error("run needs --host (chosen at launch)")
    r = load_json(ROSTER)
    rp = roster_problems(r)
    problems = rp + ([] if rp else config_problems(r, a.root) + dup_problems(r, a.root, a.cmd)) + ctl.version_problems() \
        + prem_fix_problems()
    if problems:
        print(json.dumps({"root": a.root, "cmd": a.cmd, "refused": problems}, indent=1))
        return 2
    e = r["cells"][a.root]
    if a.cmd == "verify":
        print(json.dumps({"root": a.root, "ok": True, "cell": e["cell"], "commit": COMMIT,
                          "v2_sha256": ps.sha(ctl.V2), "server_sha256": {n: sha(x) for n, x in SERVER.items()}}, indent=1))
        return 0
    e, cfg, out, portable, Cell = bind(a.root, r, host=a.host)
    case, cell = e["case"], e["cell"]
    if a.cmd == "check":
        c = Cell(build_args(portable, cfg, case, "plan-only", out), case, cfg, out)
        result = {"bundle_manifest_sha256": portable.manifest_sha(), "tools_dir": str(c.tools),
                  "tools": {n: sha(x) for n, x in sorted(portable.tools(out).items())}, "map": portable.MAP,
                  "mro": [k.__name__ for k in Cell.__mro__[:8]], "cell": cell, "case": case, "target": c.target,
                  "boundary": c.a.boundary, "budget": c.a.budget, "jobs_flag": c.jobs, "stage_l": c.record["stage_l"],
                  "combined_width": c.record["combined_width"], "final_estimate_at_500_left": portable.fb.final_estimate(500.0),
                  "final_estimate_at_1000_left": portable.fb.final_estimate(1000.0)}
    elif a.cmd == "stage":
        result = portable.stage(cfg, out)
    elif a.cmd == "preflight":
        result = preflight(portable, Cell, cfg, out, case)
    elif a.cmd == "run":
        gate = run_gate(out, cell)
        if gate:
            print(json.dumps({"root": a.root, "refused": gate}, indent=1))
            return 2
        claim(ROOTS / a.root, {"root": a.root, "cell": cell, "host": cfg["host"],
                               "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                               "config_sha256": sha(HERE / e["config"]), "fs_cell_sha256": sha(ps.FS_DIR / "fs_cell.py"),
                               "bundle_manifest_sha256": portable.manifest_sha(), "server_area": e["server_area"],
                               "sl_sha256": sha(Path(__file__)), "server_sha256": {n: sha(x) for n, x in SERVER.items()}})
        record = Cell(build_args(portable, cfg, case, cell, out), case, cfg, out).run()
        result = {k: record.get(k) for k in ("cell", "case", "boundary", "outcome", "pair", "sibling", "h_continuation",
                                              "grants", "wall", "audit_ok", "audit_failures", "stop")}
    elif a.cmd == "attrib":
        result = ps.attrib(portable, cfg, out, case)
    else:
        result = report(out, cell)
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    if a.cmd == "preflight":
        return 0 if result["outcome"] == "preflight_ok" else 2
    if a.cmd == "attrib":
        return 0 if result.get("ok") else 2
    if a.cmd == "report":
        return 0 if result["technically_valid"] else 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
