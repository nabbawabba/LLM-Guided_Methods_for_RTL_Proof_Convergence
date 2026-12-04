#!/usr/bin/env python3
"""Stage AQ global cell aq-g-<case>-<d> (BH only): the Stage AG global cell at helper-round cap 4 with ONE labelled
change, every helper round asks for one fact per anomaly (R2: the request layer's anomaly listing, candidate cap 4 per
round), stage-aq/PROTOCOL.md. Case jalr is driven by RD, exactly as Stage AK (override of the table default pc).

stage-ag/tools/ag_g.py is imported UNCHANGED (sha256 pinned in stage-aq/tools/pins.json, the bytes every Stage AG /
AJ / AK cell ran) and its bind_ag() runs with the Stage AQ roots, server area, ids (tag aq-g-) and a cell wrapper. In
this process only:
  pin       ag_g.COMMIT / WORKTREE / PEER -> the Stage AQ commit (branch feat/rfram-helper-prompt-20261203: serv_global
            `init --anomaly-listing every_anomaly` on top of Stage AP's request-layer option), its worktree and a clean
            local clone stage-aq/client; read by bind_ag into sp.COMMIT / WORKTREE / PEER;
  R2        AQCell.stage appends `--anomaly-listing every_anomaly` to EVERY `civ.serv_global init` (root, stock child,
            capped batches) and stops the cell (aq_binding) unless the init's flow record carries it; AQCell.model_turn
            stops the cell before any model call unless the fetched request has max_candidates 4 and
            context.anomaly_listing;
  cap 4     portable.lc.MAX_H 2 -> 4 (the controller's per-round slice of gate-eligible helpers: fresh_bh helper_phase,
            b2 batch 1 and child, ag_g later batches; the role-study record field max_helpers);
  server    finals b2_final.py / pair_final.py -> bgcl8q.py and the fork's premise tool prem.py -> pscwq.py: both bind
            serv_global.MAX_HELPERS 2 -> 4 in their own process after checking that every run of the cell carries the
            anomaly listing (server/aqcap.py), then run bgcl8g.py / pscwu.py unchanged;
  driver    jalr roots only: role_pair.TARGET_MAP['jalr'] pc -> rd after su_g's frozen-table check (Stage AK's rule);
  roots     stage-aq/tools-global (roster, roots/<case>-<d>/config.json); server artifacts/.../stage-aq/global/<root>.
Everything else (rule, cap 4 rounds, child guard, repeated-CTI stop, 60 s retries, clock 1800 s, widths 8, attribution,
extension audit) is ag_g.py's.

  python3 -B aq_g.py <verify|check|stage|preflight|run|attrib|report> --root bge-11 [--host eda-N]
  python3 -B aq_g.py probe-g --root bge-11 --host eda-N        # zero Jasper: ag_g.probe_g + the two AQ entries
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import shlex
import subprocess
import sys

HERE = Path(__file__).resolve().parent                              # stage-aq/tools
STAGE = HERE.parent
L = STAGE.parent
sys.dont_write_bytecode = True
ROOTS = ("bge-11", "jalr-8", "bge-12", "jalr-9", "bge-13", "sw-8", "add-8")     # launch order
CASES = ("bge", "jalr", "sw", "add")
TAG = "aq-g-"
GT = STAGE / "tools-global"
AREA_PREFIX = "artifacts/boundary-rfram-20261201/stage-aq/global/"
PROTOCOL = "boundary-rfram-2026-12-01/stage-aq/PROTOCOL.md"
PIN = json.loads((HERE / "pin.json").read_text())                   # {commit, worktree}
COMMIT, WORKTREE = PIN["commit"], PIN["worktree"]
PEER = (STAGE / "client").resolve()
FLAG = "every_anomaly"
CAP_FROZEN, CAP = 2, 4
SERVER_AQ = {n: HERE / "server" / n for n in ("aqcap.py", "bgcl8q.py", "pscwq.py")}
FINAL_MAP_AQ = {"b2_final.py": "bgcl8q.py", "pair_final.py": "bgcl8q.py", "longc.py": "lccwu.py", "longh.py": "lccwu.py"}
PREM_FROM, PREM_TO = "pscwu.py", "pscwq.py"
DRIVER_OVERRIDE, TABLE_DEFAULT = {"jalr": "rd"}, {"jalr": "pc"}
DRIVER_LABEL = "rd (Stage AK override; table default pc)"
AG_PINNED = ("stage-ag/tools/ag_g.py", "stage-ag/tools/pins.json", "stage-ag/tools/server/bgcl8g.py",
             "stage-ag/tools/server/ag_attrib.py", "stage-ag/tools/server/agaudit_tail.py",
             "stage-u/tools-global/su_g.py", "stage-u/tools-global/server/pscwu.py")
STATE = {}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pin_problems(names=AG_PINNED):
    pins = json.loads((HERE / "pins.json").read_text())
    return [f"{n}: sha256 {sha(L / n)[:16]} != pinned {pins.get(n, '')[:16]}" for n in names if sha(L / n) != pins.get(n)]


def case_of(root):
    return root.rsplit("-", 1)[0]


def load_ag_g():
    p = pin_problems()
    if p:
        raise SystemExit(f"aq_g.py refused: {p}")
    spec = importlib.util.spec_from_file_location("ag_g", L / "stage-ag" / "tools" / "ag_g.py")
    ag_g = importlib.util.module_from_spec(spec)
    sys.modules["ag_g"] = ag_g
    spec.loader.exec_module(ag_g)
    ag_g.AG_GT, ag_g.AREA_PREFIX, ag_g.PROTOCOL = GT, AREA_PREFIX, PROTOCOL
    ag_g.COMMIT, ag_g.WORKTREE, ag_g.PEER = COMMIT, WORKTREE, PEER
    ag_g.CASES, ag_g.ROOT_NAMES = CASES, ROOTS
    return ag_g


def roster():
    base = json.loads((L / "stage-ag" / "tools-global" / "roots" / "bge-6" / "config.json").read_text())
    cells = {}
    for n in ROOTS:
        area = AREA_PREFIX + n
        cells[n] = {"case": case_of(n), "cell": f"{TAG}{n}", "config": f"roots/{n}/config.json",
                    "outputs": f"roots/{n}/client", "server_area": area}
        (GT / "roots" / n).mkdir(parents=True, exist_ok=True)
        cfg = GT / "roots" / n / "config.json"
        want = dict(base, server_area=area, commit=COMMIT, worktree=WORKTREE, peer=str(PEER))
        if not cfg.exists():
            cfg.write_text(json.dumps(want, indent=1) + "\n")
        elif json.loads(cfg.read_text()) != want:
            raise SystemExit(f"aq_g.py: {cfg} differs from the Stage AQ config")
    path = GT / "roster.json"
    doc = {"protocol": PROTOCOL, "label": "Stage AQ global flow (BH only): the Stage AG cell at cap 4 with the anomaly "
                                          "listing (R2) in every helper round; jalr driven by RD (Stage AK rule)",
           "anomaly_listing": FLAG, "cells": cells}
    if not path.exists():
        path.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    elif json.loads(path.read_text())["cells"] != cells:
        raise SystemExit("aq_g.py: stage-aq roster differs from the Stage AQ cell list")


def bind_portable(portable, PSCell, su_g, root):
    """In place, once per process, after su_g's frozen-table check: lc.MAX_H, prem tool map, jalr driver."""
    lc, rp = portable.lc, portable.rp
    if lc.MAX_H != CAP_FROZEN:
        raise SystemExit(f"aq_g.py: lc.MAX_H is {lc.MAX_H}, expected the frozen {CAP_FROZEN}")
    lc.MAX_H = CAP
    tm = su_g.prem_tool_map(PSCell)
    if tm.get("prem.py") != PREM_FROM:
        raise SystemExit(f"aq_g.py: tool_map prem.py is {tm.get('prem.py')!r}, not the Stage U {PREM_FROM}")
    tm["prem.py"] = PREM_TO
    if case_of(root) in DRIVER_OVERRIDE:
        for k, v in DRIVER_OVERRIDE.items():
            if rp.TARGET_MAP.get(k) != TABLE_DEFAULT[k]:
                raise SystemExit(f"aq_g.py: role_pair.TARGET_MAP[{k!r}] is {rp.TARGET_MAP.get(k)!r}, expected "
                                 f"{TABLE_DEFAULT[k]!r} before the override")
            rp.TARGET_MAP[k] = v
    STATE.update(bound=True, max_h=lc.MAX_H, tool_map=dict(tm), target_map=dict(rp.TARGET_MAP))


def wrap(AGCell, portable):
    lc = portable.lc

    class AQCell(AGCell):
        def __init__(self, args, case, cfg, out):
            super().__init__(args, case, cfg, out)
            want = DRIVER_OVERRIDE.get(case, portable.rp.TARGET_MAP.get(case))
            if self.target != want or lc.MAX_H != CAP:
                raise SystemExit(f"aq_g.py: target {self.target!r} (want {want!r}) or lc.MAX_H {lc.MAX_H}")
            if case in DRIVER_OVERRIDE:
                self.record["driver"] = DRIVER_LABEL
            self.record["stage_aq"] = {"protocol": PROTOCOL, "anomaly_listing": FLAG, "candidate_cap": CAP,
                                       "lc_MAX_H": lc.MAX_H, "pin": {"commit": COMMIT, "worktree": WORKTREE},
                                       "driver": DRIVER_LABEL if case in DRIVER_OVERRIDE else "table default",
                                       "target": self.target, "final_map": dict(FINAL_MAP_AQ),
                                       "prem_tool": PREM_TO, "wrapper_sha256": sha(__file__),
                                       "server_sha256": {n: sha(p) for n, p in SERVER_AQ.items()},
                                       "inits": [], "requests": []}
            self.record["stage_l"]["sha256"].update({n: sha(p) for n, p in SERVER_AQ.items()})

        def stage(self, label, module, args, timeout, stage_dir=None):
            init = module == "civ.serv_global" and args and str(args[0]) == "init"
            if init:
                args = [str(a) for a in args]
                if "--anomaly-listing" in args:
                    raise lc.CellStop("aq_binding", label=label, args=args)
                args = args + ["--anomaly-listing", FLAG]
            out = super().stage(label, module, args, timeout, stage_dir)
            if init:
                got = (out or {}).get("anomaly_listing") if isinstance(out, dict) else None
                self.record["stage_aq"]["inits"].append({"label": label, "anomaly_listing": got})
                self.save()
                if got != FLAG:
                    raise lc.CellStop("aq_binding", label=label, anomaly_listing=got)
            return out

        def model_turn(self, label, request_local, purpose, targets, iteration, new_session):
            try:
                req = json.loads(Path(request_local).read_bytes())
                ok = req.get("max_candidates") == CAP and "anomaly_listing" in (req.get("context") or {})
            except (OSError, ValueError):
                req, ok = {}, False
            self.record["stage_aq"]["requests"].append({"label": label, "max_candidates": req.get("max_candidates"),
                                                        "anomaly_listing": ok, "sha256": sha(request_local)
                                                        if Path(request_local).is_file() else None})
            self.save()
            if not ok:                                              # before any model call
                raise lc.CellStop("aq_binding", label=label, max_candidates=req.get("max_candidates"))
            return super().model_turn(label, request_local, purpose, targets, iteration, new_session)
    return AQCell


def bind(ag_g, root):
    sp = ag_g.bind_ag(GT, AREA_PREFIX, CASES, (8, 9, 11, 12, 13), TAG, wrap)
    su_g = ag_g.load()
    sp.ROOT_NAMES = ROOTS                                           # exactly the seven roots (not the product)
    sp.FINAL_MAP = dict(FINAL_MAP_AQ)
    sp.SERVER = dict(sp.SERVER, **SERVER_AQ)
    load_ag = sp.ps.load

    def load_aq(bundle):
        out = load_ag(bundle)                                       # su_g: frozen-table check + widening, once
        if not STATE.get("bound"):
            bind_portable(out[0], out[2], su_g, root)
        return out
    sp.ps.load = load_aq
    claim_ag = sp.claim

    def claim_aq(r, record):
        record = dict(record, stage_aq={"protocol": PROTOCOL, "anomaly_listing": FLAG, "candidate_cap": CAP,
                                        "wrapper_sha256": sha(__file__), "ag_g_sha256": sha(ag_g.__file__),
                                        "pin": {"commit": COMMIT, "worktree": WORKTREE}, "state": dict(STATE),
                                        "server_sha256": {n: sha(p) for n, p in SERVER_AQ.items()}})
        claim_ag(r, record)
    sp.claim = claim_aq
    return sp


def probe_q(root, host):
    """Zero Jasper, zero model: the two AQ entries on the staged tools (aqcap binding, then the frozen entry)."""
    e = json.loads((GT / "roster.json").read_text())["cells"][root]
    cfg = json.loads((GT / e["config"]).read_text())
    q = shlex.quote
    tools = f"{cfg['fp']}/{cfg['server_area']}/tools"
    pre = f"cd {q(cfg['fp'] + '/' + cfg['worktree'])} && source {q(cfg['fp'] + '/cadencerc')} >/dev/null 2>&1; PYTHONPATH=.:src "
    cmds = {"bgcl8q_help": pre + f"python3 -B {q(tools + '/bgcl8q.py')} --help",
            "pscwq_probe_h": pre + f"python3 -B {q(tools + '/pscwq.py')} probe --ws {q(cfg['fp'])} --mode h",
            "pscwq_probe_final": pre + f"python3 -B {q(tools + '/pscwq.py')} probe --ws {q(cfg['fp'])} --mode final"}
    out = {"root": root, "host": host, "calls": {}}
    for k, c in cmds.items():
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host, "bash -c " + q(c)],
                           capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
        out["calls"][k] = {"rc": r.returncode, "stdout": r.stdout[-2500:], "stderr": r.stderr[-1500:]}
    bound = all('"aqcap": "bound"' in out["calls"][k]["stderr"] and '"serv_global.MAX_HELPERS": 4' in
                out["calls"][k]["stderr"] for k in cmds)
    out["aqcap_bound"] = bound
    out["ok"] = bound and all(v["rc"] == 0 for v in out["calls"].values()) and \
        "--expect-child" in out["calls"]["bgcl8q_help"]["stdout"] and \
        all('"ok": true' in out["calls"][k]["stdout"] for k in ("pscwq_probe_h", "pscwq_probe_final"))
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] in (["-h"], ["--help"]) or not argv:
        print(__doc__)
        return 0
    root = argv[argv.index("--root") + 1] if "--root" in argv[:-1] else None
    if root not in ROOTS:
        print(json.dumps({"refused": [f"--root must be one of {list(ROOTS)}"]}, indent=1))
        return 2
    missing = [n for n, p in SERVER_AQ.items() if not p.is_file()]
    if missing or not (PEER / "src" / "civ" / "measured_claude_provider.py").is_file():
        print(json.dumps({"refused": [f"missing {missing} or peer {PEER}"]}, indent=1))
        return 2
    roster()
    ag_g = load_ag_g()
    su_g = ag_g.load()
    p = su_g.problems()
    if p:
        print(json.dumps({"refused": p}, indent=1))
        return 2
    sp = bind(ag_g, root)
    if argv[0] in ("probe-g", "probe-q"):
        host = argv[argv.index("--host") + 1] if "--host" in argv[:-1] else None
        if not host:
            print(json.dumps({"refused": [f"{argv[0]} --root <case>-<d> --host eda-N"]}, indent=1))
            return 2
        out = ag_g.probe_g(root, host) if argv[0] == "probe-g" else probe_q(root, host)
        print(json.dumps(out, indent=1, sort_keys=True))
        return 0 if out["ok"] else 2
    rc = sp.main(argv)
    if su_g.STATE and argv[0] in ("check", "stage", "preflight"):
        ag_g.marker(root)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
