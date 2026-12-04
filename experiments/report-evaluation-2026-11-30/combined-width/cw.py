#!/usr/bin/env python3
"""combined-width (README.md): ONE from-zero case clock with the two recommended width knobs together.

  shared global direct H screen (root + child)   8   portable bundle, config h_proof_jobs 8 (`init --h-proof-jobs 8`)
  connected original final (any branch)          8   fresh-width generated fixed_retry, FINAL_JOBS 8 + readback (bgcw8.py)
  every other stage                               2   P0, SST, gates, retry, BH continuation, M2 Q=H (stock allowances)

  python3 -B cw.py check     --bundle B --config C --outputs O
  python3 -B cw.py stage     --bundle B --config C --outputs O
  python3 -B cw.py preflight --bundle B --config C --outputs O
  python3 -B cw.py run       --bundle B --config C --outputs O --case sw       # then, only after a valid SW: --case xori
  python3 -B cw.py attrib    --bundle B --config C --outputs O --case sw

Reuse: the BUILT portable bundle (B, outside Git; its MANIFEST is checked on every command and nothing is written
into it) and fresh-width's generated fixed_retry.py + fwwidth.py (checked to be make_tools.generate() of the
bundle's own frozen fixed_retry.py). In THIS process only: portable.tools gains bgcw8.py, lccw.py, fwwidth.py and swaps
fixed_retry.py for the generated copy (no other entry changes); portable.MAP routes finals to bgcw8.py and the BH
continuation to lccw.py. Learning, prompts, sessions, clocks (900/650/300), targets and audits are the bundle's own.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import sys
import time

HERE = Path(__file__).resolve().parent
FRESH = HERE.parent / "fresh-width"
PIN = "0edcca71adaeff5c4da0318c8eaef92ba72911c5"
WIDTH = 8
CELLS = {"sw": "cw-sw-1", "xori": "cw-xori-1"}               # one draw each, in this order, never rerolled
ORDER = ("sw", "xori")
NATURAL_STOPS = {"natural_completion_p0", "p0_no_ordinary_pending", "budget_exhausted"}
NEW_TOOLS = {"bgcw8.py": HERE / "server" / "bgcw8.py", "lccw.py": HERE / "server" / "lccw.py",
             "fwwidth.py": FRESH / "tools" / "fwwidth.py", "fixed_retry.py": FRESH / "tools" / "fixed_retry.py"}
MAP = {"b2_final.py": "bgcw8.py", "pair_final.py": "bgcw8.py", "longc.py": "lccw.py", "longh.py": "lccw.py"}
FIXED_RETRY = "matched-serv-2026-11-29/review/fixed_retry.py"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def generated_fixed_retry(frozen_source):
    """fresh-width's make_tools.generate() applied to the bundle's own frozen fixed_retry.py."""
    sys.path.insert(0, str(FRESH))
    import make_tools
    return make_tools.generate(Path(frozen_source).read_text())


def combine(orig_tools, frozen_source):
    """The tools function with exactly fixed_retry.py swapped and three tools added; refuses anything else."""
    if NEW_TOOLS["fixed_retry.py"].read_text() != generated_fixed_retry(frozen_source):
        raise SystemExit("fresh-width tools/fixed_retry.py is not make_tools.generate() of the bundle's fixed_retry.py")

    def tools(out):
        t = orig_tools(out)
        if set(NEW_TOOLS) & set(t) != {"fixed_retry.py"}:
            raise SystemExit(f"unexpected portable tool set: {sorted(set(NEW_TOOLS) & set(t))}")
        return dict(t, **NEW_TOOLS)
    return tools


def load_bundle(bundle):
    bundle = Path(bundle).resolve()
    sys.path.insert(0, str(bundle))
    import portable
    if Path(portable.__file__).resolve().parent != bundle:
        raise SystemExit(f"portable.py imported from {portable.__file__}, not {bundle}")
    problems = portable.manifest_problems()
    if problems:
        raise SystemExit(f"bundle manifest check failed: {problems[:10]}")
    portable.tools = combine(portable.tools, portable.FROZEN / FIXED_RETRY)     # this process only
    portable.MAP = dict(MAP)
    return portable


def check_config(cfg):
    if cfg["h_proof_jobs"] != WIDTH or cfg["commit"] != PIN:
        raise SystemExit(f"combined-width needs h_proof_jobs {WIDTH} and commit {PIN}")
    return cfg


def infrastructure(cell_dir):
    """Reasons a finished cell is NOT a valid technical completion (empty: valid, whatever its outcome)."""
    d = Path(cell_dir)
    rec = json.loads((d / "cell.json").read_text()) if (d / "cell.json").is_file() else None
    att = json.loads((d / "attribution.json").read_text()) if (d / "attribution.json").is_file() else None
    if rec is None:
        return ["no local cell record"]
    reasons = []
    stop = (rec.get("stop") or {}).get("outcome")
    if stop and stop not in NATURAL_STOPS:
        reasons.append(f"stopped: {stop}")
    if rec.get("audit_ok") is not True:
        reasons.append("primary audit not ok")
    for name, b in (rec.get("branches") or {}).items():
        fin = b.get("final") or {}
        if fin.get("launched") and fin.get("audit_ok") is not True:
            reasons.append(f"final-{name} audit not ok")
    if not att or att.get("ok") is not True:
        reasons.append("width attribution missing or failed")
    return reasons


def acceptance(attribution):
    """What the published acceptance may say about one cell: structural validity and, separately, whether both
    8-job knobs were genuinely exercised (>= 1 clean completed screen AND >= 1 clean completed final). A valid cell
    without both (no screen reached, no final launched, a final skipped for time) is reported as valid but not
    exercised; it is never rerolled and never counted as an 8+8 acceptance."""
    ex = (attribution or {}).get("exercised") or {}
    valid = (attribution or {}).get("ok") is True
    screens, finals = ex.get("genuine_screen_runs", 0), ex.get("genuine_final_runs", 0)
    both = valid and ex.get("exercised_both") is True and screens >= 1 and finals >= 1
    return {"structurally_valid": valid, "genuine_screen_runs": screens, "genuine_final_runs": finals,
            "exercised_both": both,
            "reading": "8+8 pair exercised" if both else ("valid, both knobs not exercised" if valid else "not valid")}


def cell_class(portable):
    class CWCell(portable.PortableCell):
        def __init__(self, args, case, cfg, out):
            super().__init__(args, case, cfg, out)
            self.record["combined_width"] = {
                "screen_jobs": WIDTH, "final_jobs": WIDTH, "other_jobs": 2, "pin": PIN,
                "final_tool": "bgcw8.py", "continuation_tool": "lccw.py",
                "tools_sha256": {n: sha(p) for n, p in sorted(NEW_TOOLS.items())},
                "label": "acceptance of the two width knobs together on one from-zero clock; one draw; "
                         "not a causal comparison with any other draw"}
    return CWCell


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("cmd", choices=("check", "stage", "preflight", "run", "attrib"))
    p.add_argument("--bundle", required=True, type=Path)
    p.add_argument("--config", required=True, type=Path)
    p.add_argument("--outputs", required=True, type=Path)
    p.add_argument("--case", choices=ORDER)
    a = p.parse_args(argv)
    portable = load_bundle(a.bundle)
    cfg = check_config(portable.load_config(a.config))
    out = portable.outputs(a.outputs, cfg)
    Cell = cell_class(portable)
    q = shlex.quote
    if a.cmd == "check":
        c = Cell(portable.build_args(cfg, "sw", "plan-only", out), "sw", cfg, out)
        result = {"bundle_manifest_sha256": portable.manifest_sha(), "tools_dir": str(c.tools),
                  "tools": {n: sha(x) for n, x in sorted(portable.tools(out).items())}, "map": portable.MAP,
                  "cells": CELLS, "combined_width": c.record["combined_width"]}
    elif a.cmd == "stage":
        result = portable.stage(cfg, out)
    elif a.cmd == "preflight":
        args = portable.build_args(cfg, "sw", "plan-only", out)
        args.cell = "preflight-" + time.strftime("%Y%m%dt%H%M%S", time.gmtime())
        c = Cell(args, "sw", cfg, out)
        rec = c.zero_preflight()                      # the bundle's own zero-Jasper preflight (+ lcpc/bgpc --help)
        if rec.get("outcome") == "preflight_ok":
            for tool in ("lccw.py", "bgcw8.py"):     # this study's wrappers import the whole chain on the checkout
                rc, _, err, _, _ = c.remote(f"help-{tool}", f"python3 -B {q(str(c.tools / tool))} --help", 120)
                if rc != 0:
                    rec.update(outcome="preflight_helper_failed", stop={"tool": tool, "stderr": err[-1500:]})
                    break
            c.save()
        result = {k: rec.get(k) for k in ("cell", "server_cell", "outcome", "stop", "server_head", "capabilities",
                                          "portable", "combined_width")}
    elif a.cmd == "run":
        if not a.case:
            raise SystemExit("run needs --case")
        earlier = ORDER[:ORDER.index(a.case)]
        bad = {e: infrastructure(out / "cells" / CELLS[e]) for e in earlier}
        if any(bad.values()):
            raise SystemExit(f"{a.case} runs only after a valid technical completion of {earlier}: {bad}")
        if (out / "cells" / CELLS[a.case]).exists():
            raise SystemExit(f"{CELLS[a.case]} exists: one draw per case, never rerolled")
        record = Cell(portable.build_args(cfg, a.case, CELLS[a.case], out), a.case, cfg, out).run()
        result = {k: record.get(k) for k in ("cell", "case", "combined_width", "outcome", "pair", "b2",
                                              "h_continuation", "wall", "audit_ok", "audit_failures", "stop")}
    else:
        if not a.case:
            raise SystemExit("attrib needs --case")
        d = out / "cells" / CELLS[a.case]
        rec = json.loads((d / "cell.json").read_text())
        target = d / "attribution.json"
        if target.exists():
            raise SystemExit(f"{target} exists: attribution is kept, not redone")
        script = (HERE / "server" / "cw_attrib.py").read_bytes()
        wt, tools = f"{cfg['fp']}/{cfg['worktree']}", f"{cfg['fp']}/{cfg['server_area']}/tools"
        proc = portable.ssh(cfg["host"], f"cd {q(wt)} && source {q(cfg['fp'] + '/cadencerc')} >/dev/null 2>&1; "
                                         f"PYTHONPATH=.:src python3 -B - --ws {q(cfg['fp'])} "
                                         f"--server-cell {q(rec['server_cell'])} --tools {q(tools)}", stdin=script)
        try:
            result = json.loads(proc.stdout)
        except ValueError:
            result = {"ok": False, "problems": [f"unreadable attribution (rc {proc.returncode})"],
                      "stderr": proc.stderr.decode(errors="replace")[-2000:]}
        result["attrib_sha256"] = hashlib.sha256(script).hexdigest()
        result["acceptance"] = acceptance(result)
        with open(target, "x") as f:
            f.write(json.dumps(result, indent=1, sort_keys=True) + "\n")
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0 if a.cmd != "attrib" or result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
