#!/usr/bin/env python3
"""Stage Y: one native exercise of the repaired fork path, by REPLAY of the stored Stage M SW fork (rm-g-sw-1).

A replay of a stored fork with fixed inputs: not a fresh draw, no arm credit, never pooled (stage-y/PROTOCOL.md).

  python3 -B stage-y/tools/sy.py check                    # local only: bind, construct, print the restored state
  python3 -B stage-y/tools/sy.py tools-check --host eda-N # zero Jasper: server tools (namespace view) == bound tools
  python3 -B stage-y/tools/sy.py run    --host eda-N      # the fork step, both branches, finalize (Jasper; no model)
  python3 -B stage-y/tools/sy.py attrib --host eda-N      # zero Jasper: Stage P sp.py attrib path (ps.attrib)
  python3 -B stage-y/tools/sy.py report                   # local: Stage P sp.py report

What is reused UNCHANGED (loaded by path, bytes not modified): Stage P tools-global/sp.py (bind, SICell, report), and
through it the accepted controller chain (ps.PSCell = fresh-sibling FSCell fork hooks on the portable cell), the
Stage P server tools (repaired prem.py 4388b111). Process-local changes, all here:
  * root     one root `sw-y` whose config is the Stage M sw config (server_area stage-m/global/sw, cell rm-g-sw-1) so
             every server path equals the stored cell's; outputs under stage-y/roots/sw-y/client;
  * transport every server shell command (Cell.ssh, portable.ssh) runs as `bash <Y>/ns.sh <cmd>`: a private mount
             namespace in which the Stage M cell and tools paths are bind-mounted from the Stage Y fork-time copy and
             the repaired tools. Writes land only in stage-y/global/sw-y/. scp is refused;
  * no model  every model_turn in the MRO raises CellStop("stage_y_no_model_call"); args.claude -> a nonexistent path;
  * state    the stored Stage M record up to the fork (prefix keys only) and the controller attributes at the fork
             (parent_set, child_mode, witness_target, sessions, seq 50), clock t0 placed so that now() equals the
             stored decision time when FSCell.paired starts (case clock 1,800 s; reserve and learning mark as bound
             by sp.bind). Then exactly what B2Cell.prefix_and_route would do next: paired("child", ...), and what
             Cell.run does after: elapsed, finalize, save.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import time

HERE = Path(__file__).resolve().parent            # stage-y/tools
SY = HERE.parent                                   # stage-y
L = SY.parent                                      # boundary-rfram-2026-12-01
SP_FILE = L / "stage-p" / "tools-global" / "sp.py"
STORED = L / "stage-m" / "tools-global" / "roots" / "sw" / "client" / "cells" / "rm-g-sw-1"
STORED_CONFIG = L / "stage-m" / "tools-global" / "roots" / "sw" / "config.json"
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
NS = f"{FP}/artifacts/boundary-rfram-20261201/stage-y/global/sw-y/ns.sh"
ROOT, CELL, CASE = "sw-y", "rm-g-sw-1", "sw"
AREA = "artifacts/boundary-rfram-20261201/stage-m/global/sw"
ROSTER = {"cells": {ROOT: {"case": CASE, "cell": CELL, "server_area": AREA, "config": f"roots/{ROOT}/config.json",
                           "outputs": f"roots/{ROOT}/client"}}}
FORK_KEYS = ("audit_failures", "audit_ok", "native_calls", "elapsed_since_t0", "wall", "h_continuation", "outcome",
             "stop", "audit_error")
META_KEYS = ("stage_l", "prospective_siblings", "combined_width", "host", "server_cell", "cell", "sibling",
             "branches", "grants")
LABEL = "replay of a stored fork with fixed inputs, not a fresh draw, no arm credit, never pooled"
sys.dont_write_bytecode = True


def load_sp():
    spec = importlib.util.spec_from_file_location("sp", SP_FILE)
    sp = importlib.util.module_from_spec(spec)
    sys.modules["sp"] = sp
    spec.loader.exec_module(sp)
    return sp


def ns_wrap(shell):
    return f"bash {shlex.quote(NS)} {shlex.quote(shell)}"


def bind(host=None):
    sp = load_sp()
    sp.HERE = SY                                   # config / outputs relative to stage-y (this process only)
    sp.ROOT_NAMES = (ROOT,)
    cfgfile = SY / "roots" / ROOT / "config.json"
    if not cfgfile.exists():
        cfgfile.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(STORED_CONFIG, cfgfile)
    if cfgfile.read_bytes() != STORED_CONFIG.read_bytes():
        raise SystemExit("stage-y config is not the Stage M sw config")
    problems = sp.config_problems(ROSTER, ROOT) + sp.ctl.version_problems() + sp.prem_fix_problems()
    if problems:
        raise SystemExit(f"refused: {problems}")
    sp.roster_problems = lambda r: []              # the one-root Stage Y roster (checked above by config_problems)
    e, cfg, out, portable, Cell = sp.bind(ROOT, ROSTER, roots=SY / "roots", host=host)
    orig_pssh = portable.ssh
    portable.ssh = lambda h, command, stdin=None: orig_pssh(h, ns_wrap(command), stdin)
    return sp, e, cfg, out, portable, Cell


def construct(sp, cfg, out, portable, Cell):
    args = sp.build_args(portable, cfg, CASE, CELL, out)
    args.claude = "/nonexistent/stage-y-no-model-calls"
    c = Cell(args, CASE, cfg, out)
    lc = portable.lc

    def refuse_model(self, *a, **k):
        raise lc.CellStop("stage_y_no_model_call", note="Stage Y replays the fork step; no model call is allowed")
    for k in type(c).__mro__:
        if "model_turn" in vars(k):
            setattr(k, "model_turn", refuse_model)
    orig_ssh = c.ssh
    c.ssh = lambda label, shell, stdin=None, timeout=None, check=True: orig_ssh(label, ns_wrap(shell), stdin, timeout,
                                                                                check)

    def no_scp(*a, **k):
        raise lc.CellStop("stage_y_no_scp")
    c.fetch = c.stage_up = no_scp
    want_r, want_t = f"{FP}/{AREA}/{CELL}", f"{FP}/{AREA}/tools"
    if str(c.r) != want_r or str(c.tools) != want_t:
        raise SystemExit(f"cell paths {c.r} {c.tools} are not the stored cell's")
    return c


def restore(c, stored):
    rec = c.record
    keep_meta = {k: rec.get(k) for k in META_KEYS}
    port_cfg, port_sha = rec["portable"]["config"], rec["portable"]["bundle_manifest_sha256"]
    for k, v in stored.items():
        if k not in FORK_KEYS and k not in META_KEYS:
            rec[k] = json.loads(json.dumps(v))
    for k in FORK_KEYS:
        rec.pop(k, None)
    rec.update(keep_meta)
    rec["outcome"] = None
    rec["portable"]["config"], rec["portable"]["bundle_manifest_sha256"] = port_cfg, port_sha
    rec["pair"] = {k: stored["pair"][k] for k in ("target", "p0")}
    rec["stages"] = {k: v for k, v in stored["stages"].items() if not k.startswith(("final-", "cfinal-", "sib-",
                                                                                     "premises"))}
    for o in rec["observations"]:
        o["validated"] = None
        o.pop("rederived_native_time", None)
    rec["final"] = {"launched": False, "status": None}
    b2 = rec["b2"]
    c.parent_set = list(b2["batch1"]["certified"])
    c.child_mode = True
    c.witness_target = stored["pair"]["witness_target"]
    c.target = stored["pair"]["target"]
    c.session = stored["session_id"]
    c.case_session = stored["session_id"]
    c.child_session = b2["child"].get("session_id")
    c.seq = 50                                     # Stage M's next call was 051-premises
    child = b2["child"]
    entry = {"run": "child", "eligible": list(child["eligible"]), "common": list(child["certified"]),
             "pending": list(child["pending"])}
    rec["stage_y"] = {"label": LABEL, "stored_cell": str(STORED), "stored_server_cell": f"{FP}/{AREA}/{CELL}",
                      "server_copy": f"{FP}/artifacts/boundary-rfram-20261201/stage-y/global/sw-y/ry-g-sw-1",
                      "namespace": NS, "entry": entry,
                      "stored_decision_t": stored["sibling"]["decision_t"], "stored_fork_t": stored["pair"]["fork_t"],
                      "sy_sha256": sys.modules["sp"].sha(Path(__file__))}
    return entry


def copy_prefix_provenance(local):
    dst = local / "stage-m-prefix"
    dst.mkdir()
    for p in sorted(STORED.iterdir()):
        if p.name in ("cell.json", "audit.json", "attribution.json", "acceptance.json", "telemetry.jsonl") \
                or p.name.startswith("final-"):
            continue
        if p.name == "calls":
            (dst / "calls").mkdir()
            for f in sorted(p.iterdir()):
                if int(f.name[:3]) <= 50:
                    shutil.copy2(f, dst / "calls" / f.name)
        elif p.is_dir():
            shutil.copytree(p, dst / p.name)
        else:
            shutil.copy2(p, dst / p.name)


def run(host):
    sp, e, cfg, out, portable, Cell = bind(host)
    c = construct(sp, cfg, out, portable, Cell)
    stored = json.loads((STORED / "cell.json").read_bytes())
    c.local.mkdir(parents=True, exist_ok=False)
    copy_prefix_provenance(c.local)
    entry = restore(c, stored)
    lc = portable.lc
    print(json.dumps({"event": "start", "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "host": host,
                      "entry": entry}), flush=True)
    decision_t = stored["sibling"]["decision_t"]
    c.t0 = c.t0_shared = time.monotonic() - decision_t
    c.deadline = c.t0 + c.a.budget
    c.prefinal = c.deadline - portable.b2.RESERVE
    c.record["stage_y"]["replay_start_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    c.record["stage_y"]["virtual_t_at_entry"] = c.now()
    c.save()
    try:
        c.paired(entry["run"], entry["eligible"], entry["common"], entry["pending"])
    except lc.CellStop as stop:
        c.record["outcome"] = c.record["outcome"] or stop.outcome
        c.record["stop"] = dict(stop.details, outcome=stop.outcome)
    finally:
        c.record["elapsed_since_t0"] = c.now()
        c.finalize()
        c.record["stage_y"]["replay_end_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        c.save()
    r = c.record
    print(json.dumps({k: r.get(k) for k in ("cell", "outcome", "pair", "sibling", "h_continuation", "grants", "wall",
                                            "audit_ok", "audit_failures", "stop")}, indent=2, sort_keys=True,
                     default=str), flush=True)
    return 0


def check():
    sp, e, cfg, out, portable, Cell = bind(None)
    c = construct(sp, cfg, out, portable, Cell)
    stored = json.loads((STORED / "cell.json").read_bytes())
    entry = restore(c, stored)
    print(json.dumps({"mro": [k.__name__ for k in type(c).__mro__[:9]], "r": str(c.r), "tools": str(c.tools),
                      "local": str(c.local), "entry": entry, "parent_set": c.parent_set, "target": c.target,
                      "branch_args_bh": [str(x) for x in c.branch_args("bh", ["h_pc_shadow_sync",
                                                                            "h_pc_shadow_sync_serial",
                                                                            "h_ctrl_fetch_quiescent"], [])],
                      "b2_RESERVE": portable.b2.RESERVE, "fb_MAX_FINAL": portable.fb.MAX_FINAL,
                      "fb_BUDGET": portable.fb.BUDGET, "budget": c.a.budget, "claude": c.a.claude,
                      "record_keys": sorted(c.record), "stages": sorted(c.record["stages"]),
                      "tools_map": {n: sp.sha(p) for n, p in sorted(portable.tools(out).items())}},
                     indent=1, default=str))
    return 0


def tools_check(host):
    sp, e, cfg, out, portable, Cell = bind(host)
    local = {n: sp.sha(p) for n, p in portable.tools(out).items()}
    p = portable.ssh(host, f"cd {FP}/{AREA}/tools && sha256sum *")
    remote = {line.split()[1]: line.split()[0] for line in p.stdout.decode().splitlines() if line.strip()}
    diff = {n: (local.get(n), remote.get(n)) for n in sorted(set(local) | set(remote)) if local.get(n) != remote.get(n)}
    print(json.dumps({"rc": p.returncode, "n_local": len(local), "n_remote": len(remote), "diff": diff}, indent=1))
    return 0 if p.returncode == 0 and not diff else 2


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("cmd", choices=("check", "tools-check", "run", "attrib", "report"))
    p.add_argument("--host")
    a = p.parse_args(argv)
    if a.cmd in ("tools-check", "run", "attrib") and not a.host:
        p.error("--host is required")
    if a.cmd == "check":
        return check()
    if a.cmd == "tools-check":
        return tools_check(a.host)
    if a.cmd == "run":
        return run(a.host)
    sp, e, cfg, out, portable, Cell = bind(a.host)
    if a.cmd == "attrib":
        result = sp.ps.attrib(portable, cfg, out, CASE)
        print(json.dumps(result, indent=2, sort_keys=True, default=str))
        return 0 if result.get("ok") else 2
    result = sp.report(out, CELL)
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0 if result["technically_valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
