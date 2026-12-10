#!/usr/bin/env python3
"""All-8 stage 1, BH-only SLT cells with the driving rule AND a child round that keeps the switched target
(fix of December 8 after slt-25's witness_target_mismatch).

  python3 -B a8_gs.py roster                                  # roster-bh-slt.json + configs of slt-26, slt-27, slt-28
  python3 -B a8_gs.py supersede --root slt-26|slt-27          # move a NEVER-RUN root staged on the old core aside
  python3 -B a8_gs.py {check|stage|preflight|run|report|audit} --root slt-26|slt-27|slt-28 [--host H]

Cause (records of slt-25, core b5c2476): after the switch (RD proved in P0, PC pending: PC drives) the root round
left BOTH targets pending in the 60 s retry (rd and pc "pending"). A child batch's driving target is decided by the
core, server side: serv_global.retry_basis -> driving_of(job, retry outcomes), i.e. the first pending target of the
job's driving order. The a8_gd job is unpinned (stock order rd, pc), so the child drove RD; B2Cell.stage then
stopped the cell at child-sst (witness_target_mismatch, target pc, sst_target rd). target-switch.json is read only
by the final tools, never by the core verbs.

Fix: core e2aa201 (branch feat/all8-drive-past-p0-20261208, worktree worktrees/all8-rerun-20261208-drive), opt-in
`init --parent ... --drive-past-p0-proved`: the child skips targets the root P0 proved (re-derived), pinned in the
child's flow.json and parent binding. This tool is a8_gb.py's BH-only SLT cell (a8_gd.py's driving rule) bound to
that core, plus ONE change: child-init gets --drive-past-p0-proved only when the rule switched the target at P0,
and the returned flow must show the flag and the parent target equal to the cell's target. A cell that did not
switch (RD pending in P0) runs exactly the a8_gd cell. Draws 22-25 used a8_g / a8_gd on b5c2476 and are unchanged.

Roots: slt-26 and slt-27 (BH-only draws 26, 27; staged on b5c2476 but never run: `supersede` moves those stagings
aside, then they are staged again here) and slt-28, the registered repeat of slt-25 (registration-slt-28.json).
Layout, cell ids (a8-g-slt-<d>) and server areas are a8_g's, so the stage-2 gather reads them like the other draws.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import a8_g  # noqa: E402
import a8_gd  # noqa: E402

su_g, sp = a8_g.su_g, a8_g.sp
GT = a8_g.GT
COMMIT = "e2aa201e5f4b7c6a0d7be43b3c9ee75ca2cfc842"
WORKTREE = "worktrees/all8-rerun-20261208-drive"
PEER = (a8_g.ROOT / "client-drive").resolve()
FLAG = "--drive-past-p0-proved"
KEY = "drive_past_p0_proved"
DRAWS = (26, 27, 28)
ROOT_NAMES = tuple(f"slt-{d}" for d in DRAWS)
ROSTER_S = GT / "roster-bh-slt.json"
REGISTRATION = GT / "registration-slt-28.json"
SUPERSEDED = GT / "superseded-20261208"
SERVER_SUPERSEDED = "artifacts/all8-rerun-20261207/stage-1/global-superseded-20261208/"
TEMPLATE = GT / "roots" / "add-21" / "config.json"
SERIES = {"series": "bh-only", "draws": list(DRAWS), "core": COMMIT,
          "note": "same a8-g global cell, SLT driving rule (a8_gd.py) with the child round kept on the switched target"}
REG = {"root": "slt-28", "repeats": "slt-25", "series": "bh-only",
       "reason": ("slt-25 stopped at child-sst with witness_target_mismatch (target pc, sst_target rd): a tool fault "
                  "(the core chose the child's driving target from the retry outcomes, ignoring the P0 switch); "
                  "repeated once with the next free draw id, on core e2aa201 (--drive-past-p0-proved)"),
       "slt_25_record": "tools-global/roots/slt-25/client/cells/a8-g-slt-25/cell.json (kept, not used)"}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def write_roster():
    """roster-bh-slt.json, the three configs (bound to the drive core) and the slt-28 registration; never overwrites."""
    tmpl = json.loads(TEMPLATE.read_text())
    cells, made, kept = {}, [], []
    for n in ROOT_NAMES:
        area = a8_g.AREA_PREFIX + n
        cells[n] = {"case": "slt", "cell": f"a8-g-{n}", "config": f"roots/{n}/config.json",
                    "outputs": f"roots/{n}/client", "server_area": area}
        cfg = GT / "roots" / n / "config.json"
        want = dict(tmpl, server_area=area, commit=COMMIT, worktree=WORKTREE, peer=str(PEER))
        if cfg.exists():
            kept.append(n if json.loads(cfg.read_text()) == want else f"{n} (config on another core: supersede first)")
            continue
        cfg.parent.mkdir(parents=True, exist_ok=True)
        with cfg.open("x") as f:
            f.write(json.dumps(want, indent=1) + "\n")
        made.append(n)
    roster = {"cells": cells, "protocol": a8_g.PROTOCOL,
              "label": ("All-8 rerun stage 1, BH-only SLT draws 26, 27 and 28 (28 = registered repeat of slt-25): "
                        "the a8-g global cell with the SLT driving rule, core e2aa201 (--drive-past-p0-proved)")}
    for path, data in ((ROSTER_S, roster), (REGISTRATION, REG)):
        if path.exists():
            if json.loads(path.read_text()) != data:
                raise SystemExit(f"{path.name} exists and differs")
        else:
            with path.open("x") as f:
                f.write(json.dumps(data, indent=1, sort_keys=True) + "\n")
    return {"roster": str(ROSTER_S), "registration": str(REGISTRATION), "configs_written": made, "configs_kept": kept}


def supersede(root, host="eda-1"):
    """Move a never-run root (slt-26 / slt-27, staged on b5c2476) aside, locally and on the server. Refuses a root with
    a DISPATCHED.json, a cell directory, or a server cell directory; moves, never deletes."""
    if root not in ("slt-26", "slt-27"):
        raise SystemExit("supersede takes slt-26 or slt-27 only")
    local = GT / "roots" / root
    cfg = json.loads((local / "config.json").read_text())
    if cfg.get("commit") == COMMIT:
        return {"root": root, "superseded": False, "why": "already bound to the drive core"}
    if (local / "DISPATCHED.json").exists() or (local / "client" / "cells" / f"a8-g-{root}").exists():
        raise SystemExit(f"{root} has run (DISPATCHED.json or its cell directory): it is a record, never superseded")
    area = f"{cfg['fp']}/{cfg['server_area']}"
    dest = f"{cfg['fp']}/{SERVER_SUPERSEDED}{root}"
    q = __import__("shlex").quote
    script = (f"set -e; test ! -e {q(area + '/a8-g-' + root)}; test ! -e {q(dest)}; mkdir -p {q(str(Path(dest).parent))}; "
              f"if test -e {q(area)}; then mv {q(area)} {q(dest)}; echo moved; else echo absent; fi")
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=30", host,
                        "bash -c " + q(script)], capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise SystemExit(f"server move refused (rc {r.returncode}): {r.stderr[-500:]}")
    SUPERSEDED.mkdir(exist_ok=True)
    local.rename(SUPERSEDED / root)
    note = {"root": root, "from_local": str(local), "to_local": str(SUPERSEDED / root), "server_from": area,
            "server_to": dest, "server": r.stdout.strip(), "why": "staged on core b5c2476, never run; re-staged on "
            f"{COMMIT[:7]} by a8_gs.py", "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    (SUPERSEDED / f"{root}.json").write_text(json.dumps(note, indent=1, sort_keys=True) + "\n")
    return note


def a8s_class(portable, PSCell):
    A8DCell = a8_gd.a8d_class(portable, PSCell)
    lc = portable.lc

    class A8SCell(A8DCell):
        def __init__(self, args, case, cfg, out):
            super().__init__(args, case, cfg, out)
            self.record["all8"]["driving_rule"]["child"] = {"flag": FLAG, "tool_sha256": sha(__file__), "used": None}

        def stage(self, label, module, args, timeout, stage_dir=None):
            if label != "child-init":
                return super().stage(label, module, args, timeout, stage_dir)
            row = self.record["all8"]["driving_rule"]
            switched = row.get("drove") is not None and row.get("drove") != row.get("pin")
            args = [str(a) for a in args]
            if FLAG in args:
                raise lc.CellStop("driving_binding", label=label, args=args)
            out = super().stage(label, module, args + [FLAG] if switched else args, timeout, stage_dir)
            flow = out if isinstance(out, dict) else {}
            got = {"used": switched, "flow_key": flow.get(KEY), "parent_target": (flow.get("parent") or {}).get("target"),
                   "skipped": (flow.get("parent") or {}).get(KEY)}
            row["child"].update(got)
            self.save()
            if switched and (flow.get(KEY) is not True or got["parent_target"] != self.target):
                raise lc.CellStop("driving_binding", label=label, child=got, target=self.target)
            if not switched and KEY in flow:
                raise lc.CellStop("driving_binding", label=label, child=got)
            return out

    return A8SCell


def preflight_s(inner):
    def preflight(portable, Cell, cfg, out, case):
        result = inner(portable, Cell, cfg, out, case)
        q = __import__("shlex").quote
        pre = (f"cd {q(cfg['fp'] + '/' + cfg['worktree'])} && git rev-parse HEAD && "
               f"PYTHONPATH=.:src python3 -B -c {q('from civ import serv_global as g; print(g.DRIVE_PAST_P0_KEY)')}")
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=30",
                            cfg["host"], "bash -c " + q(pre)], capture_output=True, text=True, timeout=300)
        lines = r.stdout.split()
        ok = r.returncode == 0 and lines[:2] == [COMMIT, KEY]
        result["drive_preflight"] = {"rc": r.returncode, "stdout": r.stdout[-500:], "stderr": r.stderr[-500:], "ok": ok}
        if not ok and result.get("outcome") == "preflight_ok":
            result["outcome"] = "preflight_drive_failed"
        pre_file = sorted(out.glob("preflight-*.json"))[-1]
        data = json.loads(pre_file.read_text())
        data.update(drive_preflight=result["drive_preflight"], outcome=result["outcome"])
        pre_file.write_text(json.dumps(data, indent=1, sort_keys=True, default=str) + "\n")
        return result
    return preflight


def bind(root):
    a8_g.COMMIT, a8_g.WORKTREE, a8_g.PEER = COMMIT, WORKTREE, PEER
    a8_g.DRAWS, a8_g.ROOT_NAMES = DRAWS, ROOT_NAMES
    a8_g.bind_a8()
    sp.ROSTER = ROSTER_S
    sp.si_class = a8s_class
    sp.preflight = preflight_s(sp.preflight)
    claim8 = sp.claim

    def claim_s(r, record):
        extra = dict(SERIES, wrapper_sha256=sha(__file__))
        if root == "slt-28":
            extra["registration"] = dict(REG, sha256=sha(REGISTRATION))
        claim8(r, dict(record, stage_all8_series=extra))
    sp.claim = claim_s


def marker(root):
    m = GT / "roots" / root / "a8-wrapper.json"
    if not m.exists():
        with m.open("x") as f:
            f.write(json.dumps({"wrapper": "all8-rerun-2026-12-07/stage-1/tools/a8_gs.py", "wrapper_sha256": sha(__file__),
                                "a8_g_sha256": sha(a8_g.__file__), "a8_gd_sha256": sha(a8_gd.__file__),
                                "pins_sha256": sha(HERE / "pins.json"), "roster_sha256": sha(ROSTER_S), "core": COMMIT,
                                "worktree": WORKTREE, "series": SERIES, "client_tables": su_g.STATE.get("tables"),
                                "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                               indent=1, sort_keys=True) + "\n")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["roster"]:
        print(json.dumps(write_roster(), indent=1))
        return 0
    root = argv[argv.index("--root") + 1] if "--root" in argv[:-1] else None
    if argv[:1] == ["supersede"]:
        print(json.dumps(supersede(root), indent=1))
        return 0
    if not argv or argv[0] not in ("check", "stage", "preflight", "run", "report", "audit"):
        raise SystemExit(__doc__)
    p = su_g.problems()
    if p:
        print(json.dumps({"refused": p}, indent=1))
        return 2
    if root not in ROOT_NAMES or not ROSTER_S.exists():
        print(json.dumps({"refused": [f"--root must be one of {list(ROOT_NAMES)} (and roster-bh-slt.json written)"]},
                         indent=1))
        return 2
    bind(root)
    if argv[0] == "audit":
        import a8_audit
        host = argv[argv.index("--host") + 1] if "--host" in argv[:-1] else "eda-2"
        e = sp.load_json(ROSTER_S)["cells"][root]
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
