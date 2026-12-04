#!/usr/bin/env python3
"""prospective-siblings (README.md): the accepted fresh-sibling decision on the combined resource profile, opt-in.

  python3 -B ps.py check     --bundle B --config C --outputs O
  python3 -B ps.py stage     --bundle B --config C --outputs O
  python3 -B ps.py preflight --bundle B --config C --outputs O     # zero Jasper, zero model
  python3 -B ps.py rehearse  --bundle B --config C --outputs O     # zero solver, zero write, the real cw-sw-1 fork
  python3 -B ps.py run       --bundle B --config C --outputs O --case sw      # then, only after a valid SW: --case xori
  python3 -B ps.py attrib    --bundle B --config C --outputs O --case sw
  python3 -B ps.py report    --bundle B --config C --outputs O --case sw

Composition, in THIS process only, of existing accepted code:
  * combined-width cw.load_bundle: the built portable bundle (frozen fresh-companion controller, pin 0edcca7, 8-job
    screen), fresh-width's generated fixed_retry, finals at 8 through bgcw8.py, BH continuation at 2 through lccw.py;
  * four more staged server files: fresh-sibling prem.py and fs_pure.py (byte-equal to the deployed staging copies),
    combined-width cw_attrib.py (unchanged) and this lane's server/pscw.py (binds prem.py to the bundle's lcpc);
  * one class PSCell(FSCell, CWCell). Its fork hooks (s_ids, paired, bh_long, m2_modular, branch_final, finalize) ARE
    fresh-sibling's FSCell functions (checked by identity); its transport, stages, target pin and tool check are the
    portable cell's; FSCell.__init__ (mixed-target arm, RD lead) and every MTCell method are bypassed.
"""
import argparse
import hashlib
import importlib.util
import inspect
import json
from pathlib import Path
import shlex
import subprocess
import sys
import sysconfig
import time

HERE = Path(__file__).resolve().parent
CW_DIR = HERE.parent
RE = CW_DIR.parent
FS_DIR = RE / "fresh-sibling"
sys.dont_write_bytecode = True
sys.path[:0] = [str(HERE), str(CW_DIR)]
import ps_pure as pp  # noqa: E402
import cw  # noqa: E402

AREA = "artifacts/report-evaluation-20261130/combined-width/prospective-siblings"
CELLS = {"sw": "ps-sw-1", "xori": "ps-xori-1"}            # the prior combined cohort's order; one draw each, never rerolled
ORDER = ("sw", "xori")
SERVER_FILES = {"prem.py": FS_DIR / "tools" / "prem.py", "fs_pure.py": FS_DIR / "tools" / "fs_pure.py",
                "cw_attrib.py": CW_DIR / "server" / "cw_attrib.py", "pscw.py": HERE / "server" / "pscw.py"}
ACCEPTED = {"prem.py": FS_DIR / "staging" / "prem.py", "fs_pure.py": FS_DIR / "staging" / "fs_pure.py"}
FS_PURE_SHA_PREFIX = "70ac2598"                           # the staged fs_pure.py the hard-fork sibling recipe pinned
REUSED = ("s_ids", "paired", "bh_long", "m2_modular", "branch_final", "finalize")
OVERRIDDEN = ("__init__", "check_tools", "tool_call", "audit_call", "decide", "stage")
TRUTH = {"gate": CW_DIR / "hard-fork" / "siblings" / "gate.json",
         "plan": CW_DIR / "hard-fork" / "siblings" / "width-two" / "native" / "plan.json",
         "cell": CW_DIR / "acceptance" / "client" / "cells" / "cw-sw-1" / "cell.json"}
EW = RE / "engine-width" / "ew.py"
ATTRIB = HERE / "server" / "ps_attrib.py"
WIDTHS = {"shared_direct_h_screen": 8, "bh_h_query_with_premises": 2, "m2_h_query_with_premises": 2,
          "stock_bh_continuation": 2, "stock_m2_loop": 2, "stock_final": 8, "conditional_final": 8, "other": 2}
STDLIB = [Path(sysconfig.get_paths()[k]).resolve() for k in ("stdlib", "platstdlib")]
_LOADED = {}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def accepted_problems():
    problems = [f"{n} differs from the deployed fresh-sibling staging copy" for n, p in ACCEPTED.items()
                if SERVER_FILES[n].read_bytes() != p.read_bytes()]
    if not sha(SERVER_FILES["fs_pure.py"]).startswith(FS_PURE_SHA_PREFIX):
        problems.append("fs_pure.py is not the staged copy the hard-fork recipe pinned")
    return problems


def stdlib(mod):
    f = getattr(mod, "__file__", None)
    return f is None or any(Path(f).resolve().is_relative_to(p) for p in STDLIB)


def import_fresh_sibling(portable):
    """fresh-sibling fs_cell.py by path, AFTER the bundle chain: its `import cf_cell` must be the bundle's frozen copy."""
    path, before = list(sys.path), set(sys.modules)
    spec = importlib.util.spec_from_file_location("ps_fs_cell", FS_DIR / "fs_cell.py")
    fs = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(fs)
    finally:
        sys.path[:] = path                                  # fs_cell's own path inserts never leak past this import
    new = sorted(m for m in set(sys.modules) - before if not stdlib(sys.modules[m]))
    if not set(new) <= {"mt_cell", "fs_pure"}:
        raise SystemExit(f"importing fresh-sibling loaded {new}: another controller chain would mix in")
    if not (fs.mt.cf is portable.cf and fs.lc is portable.lc and fs.fb is portable.fb and fs.rp is portable.rp):
        raise SystemExit("fresh-sibling's controller chain is not the bundle's frozen chain")
    return fs


def composition_problems(Cell, fs, CW, portable):
    problems = []
    want = (Cell, fs.FSCell, fs.mt.MTCell, CW, portable.PortableCell, portable.cf.CFCell)
    if Cell.__mro__[:6] != want:
        problems.append(f"MRO {[c.__name__ for c in Cell.__mro__[:6]]}")
    for n in REUSED:
        if n in vars(Cell) or getattr(Cell, n) is not vars(fs.FSCell).get(n):
            problems.append(f"{n} is not fresh-sibling's own FSCell hook")
    defined = {n for C in (fs.FSCell, fs.mt.MTCell) for n, v in vars(C).items() if inspect.isfunction(v)}
    if defined != set(REUSED) | set(OVERRIDDEN):
        problems.append(f"fresh-sibling / mixed-target now define {sorted(defined)}")
    problems += [f"{n} is not bypassed" for n in OVERRIDDEN if n not in vars(Cell)]
    if {n for n, v in vars(CW).items() if inspect.isfunction(v)} != {"__init__"}:
        problems.append("combined-width's cell class gained methods")
    return problems


def cell_class(portable, fs):
    CW = cw.cell_class(portable)
    PC, rp = portable.PortableCell, portable.rp
    tool_map = dict(portable.MAP, **{"prem.py": "pscw.py"})

    class PSCell(fs.FSCell, CW):
        """FSCell's fork hooks on the combined-width portable cell."""

        def __init__(self, args, case, cfg, out):
            CW.__init__(self, args, case, cfg, out)        # portable: pinned TARGET_MAP target, 8-job screen
            self.sibling, self.treat, self.cond = {"status": None}, False, {"bh": [], "m2": []}
            self.record["sibling"] = self.sibling
            self.record["prospective_siblings"] = {
                "protocol": "report-evaluation-2026-11-30/combined-width/prospective-siblings/README.md",
                "widths": dict(WIDTHS), "tool_map": dict(tool_map), "reused_fresh_sibling_hooks": list(REUSED),
                "sha256": dict({"fs_cell.py": sha(FS_DIR / "fs_cell.py")},
                               **{n: sha(p) for n, p in SERVER_FILES.items()}),
                "label": "prospective use of the certified-sibling premise rule on one from-zero 900 s clock; one draw; "
                         "not a superiority trial; saved-state results keep their own denominators"}

        def check_tools(self):
            return PC.check_tools(self)

        def tool_call(self, label, args, timeout, tool="b2_final.py"):
            return rp.PairCell.tool_call(self, label, args, timeout, tool_map.get(tool, tool))

        def audit_call(self, label, args, tool):
            return rp.PairCell.audit_call(self, label, args, tool_map.get(tool, tool))

        def decide(self, at, outcomes):
            return PC.decide(self, at, outcomes)

        def stage(self, label, module, args, timeout, stage_dir=None):
            return PC.stage(self, label, module, args, timeout, stage_dir)

    problems = composition_problems(PSCell, fs, CW, portable)
    if problems:
        raise SystemExit(f"composition refused: {problems}")
    return PSCell


def load(bundle):
    """(portable, fs_cell, PSCell); once per process."""
    key = str(Path(bundle).resolve())
    if key in _LOADED:
        return _LOADED[key]
    if _LOADED:
        raise SystemExit("one bundle per process")
    problems = accepted_problems()
    if problems:
        raise SystemExit(f"server files refused: {problems}")
    portable = cw.load_bundle(bundle)
    base = portable.tools

    def tools(out):
        t = base(out)
        if set(SERVER_FILES) & set(t):
            raise SystemExit(f"unexpected portable tool set: {sorted(set(SERVER_FILES) & set(t))}")
        return dict(t, **SERVER_FILES)
    portable.tools = tools                                  # this process only
    fs = import_fresh_sibling(portable)
    _LOADED[key] = (portable, fs, cell_class(portable, fs))
    return _LOADED[key]


def config_problems(cfg):
    return [] if cfg["server_area"] == AREA else [f"server_area must be {AREA} (this lane's own area)"]


# --- server commands --------------------------------------------------------------------------------------------

def server_cmd(cfg, tool, args):
    q = shlex.quote
    return (f"cd {q(cfg['fp'] + '/' + cfg['worktree'])} && source {q(cfg['fp'] + '/cadencerc')} >/dev/null 2>&1; "
            f"PYTHONPATH=.:src python3 -B {q(cfg['fp'] + '/' + cfg['server_area'] + '/tools/' + tool)} "
            + " ".join(q(str(a)) for a in args))


def remote_tree(portable, cfg, cell):
    p = portable.ssh(cfg["host"], f"cd {shlex.quote(cell)} && find . -type f -print0 | LC_ALL=C sort -z | "
                                  f"xargs -0 sha256sum | sha256sum | cut -d' ' -f1")
    return p.stdout.decode().strip() if p.returncode == 0 else None


def load_ew():
    spec = importlib.util.spec_from_file_location("ps_ew", EW)
    ew = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ew)
    return ew


def rehearse(portable, cfg, out):
    """Zero solver and zero write on the real cw-sw-1 fork: select + both renders at 2 / 82 s, bound to gate.json and
    to the logged width-two scripts; the archived cell is hashed before and after."""
    gate, plan, record = (json.loads(TRUTH[k].read_bytes()) for k in ("gate", "plan", "cell"))
    if gate["pin"] != cfg["commit"] or gate["hf_binding"]["source_worktree"] != cfg["worktree"]:
        raise SystemExit("the rehearsal must use the fork's own pin and worktree (no source mixing)")
    if plan["widths"] != [2]:
        raise SystemExit("the width-two plan is not a 2-job plan")
    if portable.manifest_sha() != (record.get("portable") or {}).get("bundle_manifest_sha256"):
        raise SystemExit("--bundle is not the built bundle the saved fork ran with")
    binding = pp.rehearsal_binding(gate, record, cfg["fp"])
    if binding["problems"]:
        raise SystemExit(f"rehearsal binding refused: {binding['problems']}")
    d = out / "rehearsal"
    d.mkdir(exist_ok=False)                                 # one rehearsal per outputs directory
    before = remote_tree(portable, cfg, gate["server_cell"])
    calls = {}
    for verb in ("select", "bh", "m2"):
        extra = [] if verb == "select" else ["--render-only", "--seconds", str(plan["limit"])]
        started = time.monotonic()
        p = portable.ssh(cfg["host"], server_cmd(cfg, "pscw.py", [verb] + binding["args"] + extra))
        wall = time.monotonic() - started
        try:
            payload = json.loads(p.stdout)
        except ValueError:
            payload = None
        calls[verb] = {"rc": p.returncode, "wall": wall, "payload": payload,
                       "stderr": p.stderr.decode(errors="replace")[-2000:]}
        (d / f"{verb}.json").write_text(json.dumps(calls[verb], indent=1, sort_keys=True, default=str) + "\n")
    after = remote_tree(portable, cfg, gate["server_cell"])
    ew, renders = load_ew(), {}
    for workload, verb in (("MH", "bh"), ("MQ", "m2")):
        logged = plan["sources"][workload]["modified"]["2"]
        local = d / f"{workload}-j2.tcl"
        rc = subprocess.run(["scp", "-s", "-q", "-o", "BatchMode=yes", f"{cfg['host']}:{logged['path']}",
                             str(local)]).returncode
        reference = local.read_bytes() if rc == 0 and local.is_file() else b""
        renders[workload] = pp.check_render(calls[verb]["payload"], reference, logged["sha256"], ew.modify, 2,
                                            plan["limit"])
    report = pp.rehearsal_report(calls, pp.check_select(calls["select"]["payload"], gate, plan), renders, before, after)
    report.update(renders=renders, binding=binding, host=cfg["host"], utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  sha256=dict({k: sha(p) for k, p in TRUTH.items()}, ew=sha(EW),
                              **{n: sha(p) for n, p in SERVER_FILES.items()}))
    with open(d / "rehearsal.json", "x") as f:
        f.write(json.dumps(report, indent=1, sort_keys=True, default=str) + "\n")
    return report


def preflight(portable, Cell, cfg, out):
    """The bundle's zero-Jasper preflight, the combined-width helpers' --help, then pscw.py probe in both widths."""
    args = portable.build_args(cfg, "sw", "plan-only", out)
    args.cell = "preflight-" + time.strftime("%Y%m%dt%H%M%S", time.gmtime())
    c = Cell(args, "sw", cfg, out)
    rec, probes, q = c.zero_preflight(), {}, shlex.quote
    if rec.get("outcome") == "preflight_ok":
        for tool in ("lccw.py", "bgcw8.py"):
            rc, _, err, _, _ = c.remote(f"help-{tool}", f"python3 -B {q(str(c.tools / tool))} --help", 120)
            if rc != 0:
                rec.update(outcome="preflight_helper_failed", stop={"tool": tool, "stderr": err[-1500:]})
                break
        else:
            for mode in ("h", "final"):
                rc, payload, err, _, _ = c.remote(f"probe-{mode}", f"python3 -B {q(str(c.tools / 'pscw.py'))} probe "
                                                                   f"--ws {q(cfg['fp'])} --mode {mode}", 300)
                probes[mode] = {"rc": rc, "payload": payload, "stderr": err[-1500:]}
            if not all(p["rc"] == 0 and (p["payload"] or {}).get("ok") is True for p in probes.values()):
                rec.update(outcome="preflight_probe_failed")
        c.record["prospective_siblings"]["probes"] = probes
        c.save()
    result = {k: rec.get(k) for k in ("cell", "server_cell", "outcome", "stop", "server_head", "capabilities", "portable",
                                      "combined_width", "prospective_siblings")}
    with open(out / f"{args.cell}.json", "x") as f:
        f.write(json.dumps(result, indent=1, sort_keys=True, default=str) + "\n")
    return result


def validity(cell_dir):
    """Reasons a finished cell is NOT a valid technical completion (empty: valid, whatever its outcome)."""
    reasons = cw.infrastructure(cell_dir)
    path = Path(cell_dir) / "cell.json"
    if path.is_file():
        reasons += pp.sibling_problems(json.loads(path.read_bytes()))
    return reasons


def run_gate(out, case):
    problems = []
    r = out / "rehearsal" / "rehearsal.json"
    if not r.is_file() or json.loads(r.read_bytes()).get("gate") != "pass":
        problems.append("no passing zero-solver rehearsal (rehearsal/rehearsal.json gate 'pass')")
    pre = sorted(out.glob("preflight-*.json"))
    if not pre or json.loads(pre[-1].read_bytes()).get("outcome") != "preflight_ok":
        problems.append("the latest preflight is not preflight_ok")
    for earlier in ORDER[:ORDER.index(case)]:
        bad = validity(out / "cells" / CELLS[earlier])
        if bad:
            problems.append(f"{CELLS[earlier]} is not a valid technical completion: {bad}")
    if (out / "cells" / CELLS[case]).exists():
        problems.append(f"{CELLS[case]} exists: one draw per case, never rerolled")
    return problems


def attrib(portable, cfg, out, case):
    d = out / "cells" / CELLS[case]
    rec, target = json.loads((d / "cell.json").read_bytes()), d / "attribution.json"
    if target.exists():
        raise SystemExit(f"{target} exists: attribution is kept, not redone")
    if rec.get("server_cell") != f"{cfg['fp']}/{cfg['server_area']}/{CELLS[case]}":
        raise SystemExit("the local record's server cell is not this configuration's")
    q, program = shlex.quote, ATTRIB.read_bytes()
    proc = portable.ssh(cfg["host"], f"cd {q(cfg['fp'] + '/' + cfg['worktree'])} && source {q(cfg['fp'] + '/cadencerc')} "
                                     f">/dev/null 2>&1; PYTHONPATH=.:src python3 -B - --ws {q(cfg['fp'])} --server-cell "
                                     f"{q(rec['server_cell'])} --tools {q(cfg['fp'] + '/' + cfg['server_area'] + '/tools')}",
                        stdin=program)
    try:
        result = json.loads(proc.stdout)
    except ValueError:
        result = {"ok": False, "problems": [f"unreadable attribution (rc {proc.returncode})"],
                  "stderr": proc.stderr.decode(errors="replace")[-2000:]}
    result.update(attrib_sha256=hashlib.sha256(program).hexdigest(), cw_attrib_sha256=sha(SERVER_FILES["cw_attrib.py"]))
    result["acceptance"] = cw.acceptance(result)
    with open(target, "x") as f:
        f.write(json.dumps(result, indent=1, sort_keys=True) + "\n")
    return result


def report(out, case):
    d = out / "cells" / CELLS[case]
    rec = json.loads((d / "cell.json").read_bytes())
    att = json.loads((d / "attribution.json").read_bytes()) if (d / "attribution.json").is_file() else None
    reasons = validity(d)
    result = {"cell": CELLS[case], "technically_valid": not reasons, "reasons": reasons,
              "width": cw.acceptance(att), "reading": pp.reading(rec, att),
              "model_accounting": sorted(p.name for p in (d / "accounting" / "tasks").glob("*.json")
                                         if not p.name.endswith(".start.json"))
              if (d / "accounting" / "tasks").is_dir() else []}
    with open(d / "acceptance.json", "x") as f:
        f.write(json.dumps(result, indent=1, sort_keys=True, default=str) + "\n")
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("cmd", choices=("check", "stage", "preflight", "rehearse", "run", "attrib", "report"))
    p.add_argument("--bundle", required=True, type=Path)
    p.add_argument("--config", required=True, type=Path)
    p.add_argument("--outputs", required=True, type=Path)
    p.add_argument("--case", choices=ORDER)
    a = p.parse_args(argv)
    portable, fs, Cell = load(a.bundle)
    cfg = cw.check_config(portable.load_config(a.config))
    if config_problems(cfg):
        raise SystemExit(config_problems(cfg))
    out = portable.outputs(a.outputs, cfg)
    if a.cmd in ("run", "attrib", "report") and not a.case:
        raise SystemExit(f"{a.cmd} needs --case")
    if a.cmd == "check":
        c = Cell(portable.build_args(cfg, "sw", "plan-only", out), "sw", cfg, out)
        result = {"bundle_manifest_sha256": portable.manifest_sha(), "tools_dir": str(c.tools),
                  "tools": {n: sha(x) for n, x in sorted(portable.tools(out).items())},
                  "mro": [k.__name__ for k in Cell.__mro__[:8]], "cells": CELLS,
                  "prospective_siblings": c.record["prospective_siblings"], "combined_width": c.record["combined_width"]}
    elif a.cmd == "stage":
        result = portable.stage(cfg, out)
    elif a.cmd == "preflight":
        result = preflight(portable, Cell, cfg, out)
    elif a.cmd == "rehearse":
        result = rehearse(portable, cfg, out)
    elif a.cmd == "run":
        problems = run_gate(out, a.case)
        if problems:
            raise SystemExit(f"{a.case} is not launched: {problems}")
        record = Cell(portable.build_args(cfg, a.case, CELLS[a.case], out), a.case, cfg, out).run()
        result = {k: record.get(k) for k in ("cell", "case", "outcome", "pair", "sibling", "h_continuation", "grants",
                                              "wall", "audit_ok", "audit_failures", "stop")}
    elif a.cmd == "attrib":
        result = attrib(portable, cfg, out, a.case)
    else:
        result = report(out, a.case)
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    if a.cmd == "rehearse":
        return 0 if result["gate"] == "pass" else 2
    if a.cmd == "preflight":
        return 0 if result["outcome"] == "preflight_ok" else 2
    if a.cmd == "attrib":
        return 0 if result.get("ok") else 2
    if a.cmd == "report":
        return 0 if result["technically_valid"] else 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
