#!/usr/bin/env python3
"""Stage-3 BH global cell (RQ2, helper-round cap 4), every Jasper call at 8 engine jobs.

  a8q-g-<case>-<d>   add / xori / sw at d = 31, 32; bge at d = 31..35      (frozen driver table)
  a8k-g-jalr-<d>     jalr at d = 31, 32, driven by RD (Stage AK override; table default PC)

Composition (the old cells, unchanged in method; only widths and locations change):
  chain     the Stage U / P / AE tools as byte copies in stage-3/m/ (taken from stage-1's mirror, which equals the
            older sources; mirror3.py check), so they read and write only under stage-3/;
  all-8     stage-1's A8Cell hook and all-8 preflight: the functions a8_class and preflight8 are compiled from
            stage-1/tools/a8_g.py's OWN source (sha256-pinned in stage-3/tools/pins.json) in this module's namespace
            (start --engine-jobs 8; init / child-init --consumer-jobs 8 with flow.json checked; every stage with a
            native call must show engine_jobs 8, else the cell stops; preflight probes the core flags and the all-8
            server entries); server entries lccw8u.py / pscw8u.py / bgcl8a8u.py / a8w.py / retag.py are stage-1's
            files (pinned) staged beside the cell's tools;
  cap 4     stage-ag/tools/ag_g.py (stage-3 mirror copy, edited for width only; m-edits/): AGMixin over A8Cell,
            ag<n>-init with --consumer-jobs 8 (flow.json checked), ag<n>-sst / -gate / -retry and child-retry stop the
            cell unless their call shows engine_jobs 8; final entry bgcl8g.py (= Stage AG's, plus stage-1's
            long-continuation width binding); later retries re-derived by agaudit_tail.py at the declared width 8;
  jalr      stage-ak/tools/ak_g.py (stage-3 mirror copy, unchanged): override_table (role_pair.TARGET_MAP jalr pc ->
            rd, after su_g's frozen-table check) and the AKCell wrapper;
  roots     stage-3/tools-global/{q,k}/ (roster, roots/<case>-<d>); server artifacts/all8-rerun-20261207/stage-3/global/;
  pin       core b5c2476 (worktrees/all8-rerun-20261207), peer all8-rerun-2026-12-07/client;
  attrib    replaced by c4_check.py (stage-1's a8_audit over the whole unit plus the cap-4 records).

  python3 -B c4_g.py <verify|check|stage|preflight|run|report> --root add-31 [--host eda-N]
  python3 -B c4_g.py probe-g --root add-31 --host eda-N          # zero Jasper: Stage AG probe (su_g.probe_u + bgcl8g)
"""
import ast
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent                              # stage-3/tools
sys.path.insert(0, str(HERE))
import c4guard  # noqa: E402
c4guard.install()

STAGE3 = HERE.parent
ROOT = STAGE3.parent                                                # all8-rerun-2026-12-07
M = STAGE3 / "m"
L = M / "boundary-rfram-2026-12-01"
STAGE1_TOOLS = ROOT / "stage-1" / "tools"
A8_G = STAGE1_TOOLS / "a8_g.py"
AG_G = L / "stage-ag" / "tools" / "ag_g.py"
AK_G = L / "stage-ak" / "tools" / "ak_g.py"
GT = {"a8q": STAGE3 / "tools-global" / "q", "a8k": STAGE3 / "tools-global" / "k"}
AREA_PREFIX = "artifacts/all8-rerun-20261207/stage-3/global/"
UNITS = {"a8q": ("add-31", "add-32", "xori-31", "xori-32", "sw-31", "sw-32",
                 "bge-31", "bge-32", "bge-33", "bge-34", "bge-35"),
         "a8k": ("jalr-31", "jalr-32")}
CASES = ("add", "xori", "sw", "bge", "jalr")                         # read by stage-1's preflight8 (help lists them)
COMMIT = "b5c24768abec192d45da6302544593adfd7031ba"
WORKTREE = "worktrees/all8-rerun-20261207"
PEER = (ROOT / "client").resolve()
PROTOCOL = "all8-rerun-2026-12-07/stage-3/PROTOCOL.md"
WIDTH = 8
SERVER_A8 = {n: STAGE1_TOOLS / "server" / n for n in ("a8w.py", "retag.py", "lccw8u.py", "pscw8u.py", "bgcl8a8u.py",
                                                      "a8o.py", "lccw8v.py", "pscw8v.py", "bgcl8a8v.py")}
# stage-1's v entries (fix of December 7, 23:2x PST): a8o.bind binds fixed_retry.Diagnostic.original_stage (the root
# P0 / retry re-read inside every final, the BH continuation and the premise verbs) to the root's declared consumer
# width. The branch final stays bgcl8g.py (Stage AG levels), which applies the same a8o.bind.
FINAL_MAP_A8 = {"b2_final.py": "bgcl8g.py", "pair_final.py": "bgcl8g.py", "longc.py": "lccw8v.py",
                "longh.py": "lccw8v.py"}
PREM_ENTRY_A8 = "pscw8v.py"
A8_FUNCS = ("a8_class", "preflight8")
A8_CONSTS = ("AUDIT_WIDTH_PREFIX",)            # read by a8_class.primary_audit (root retry audit at 8)
sys.dont_write_bytecode = True


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def kind_of(root):
    for k, names in UNITS.items():
        if root in names:
            return k
    return None


def pin_problems():
    """stage-1 files this tool compiles or stages, and the mirrored stage-ag / stage-ak files it loads."""
    pins = json.loads((HERE / "pins.json").read_text())
    p = [f"{n}: sha256 {sha(ROOT / n)[:16]} != pinned {v[:16]}" for n, v in pins["stage1"].items()
         if not (ROOT / n).is_file() or sha(ROOT / n) != v]
    p += [f"m/{n}: sha256 {sha(M / n)[:16]} != pinned {v[:16]}" for n, v in pins["mirror"].items()
          if not (M / n).is_file() or sha(M / n) != v]
    return p


def stage1_functions(path=A8_G, names=A8_FUNCS + A8_CONSTS):
    """{name: source} of the top-level functions `names` in stage-1's a8_g.py (exact text, no change)."""
    text = Path(path).read_text()
    tree = ast.parse(text)
    out = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            out[node.name] = ast.get_source_segment(text, node)
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id in A8_CONSTS and node.targets[0].id in names:
            out[node.targets[0].id] = ast.get_source_segment(text, node)
    missing = [n for n in names if n not in out]
    if missing:
        raise SystemExit(f"c4_g.py: stage-1 a8_g.py lacks {missing}")
    return out


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


_p = pin_problems()
if _p:
    raise SystemExit(f"c4_g.py refused: {_p}")
ag_g = load_module("ag_g", AG_G)
su_g = ag_g.load()                                                  # su_g (and sp) from the stage-3 mirror, pins checked
sp, retag = su_g.sp, su_g.retag
ak_g = load_module("ak_g", AK_G)                                    # definitions only (override_table, wrap)
_SI_CLASS = ag_g._LOADED["si_class"]                                # sp.si_class, the original
_PREFLIGHT = sp.preflight
for _n, _src in stage1_functions().items():                         # stage-1's own text, compiled here
    exec(compile(_src, f"<stage-1 a8_g.py {_n}, compiled in c4_g>", "exec"), globals())
STATE = {}


def roster(kind, gt=None, names=None, tag=None, area_prefix=AREA_PREFIX):
    """roster.json + roots/<n>/config.json for one id family (written once; a later different list is refused)."""
    gt, names, tag = gt or GT[kind], names or UNITS[kind], tag or f"{kind}-g-"
    base = json.loads((ROOT / "stage-1" / "tools-global" / "roots" / "add-21" / "config.json").read_text())
    cells = {}
    for n in names:
        case = n.rsplit("-", 1)[0]
        area = area_prefix + n
        cells[n] = {"case": case, "cell": f"{tag}{n}", "config": f"roots/{n}/config.json",
                    "outputs": f"roots/{n}/client", "server_area": area}
        (gt / "roots" / n).mkdir(parents=True, exist_ok=True)
        cfg = gt / "roots" / n / "config.json"
        want = dict(base, server_area=area, commit=COMMIT, worktree=WORKTREE, peer=str(PEER), h_proof_jobs=WIDTH)
        if not cfg.exists():
            cfg.write_text(json.dumps(want, indent=1) + "\n")
        elif json.loads(cfg.read_text()) != want:
            raise SystemExit(f"c4_g.py: {cfg} differs from the stage-3 config")
    path = gt / "roster.json"
    body = {"protocol": PROTOCOL, "label": f"stage-3 cap-4 global cells {tag}<case>-<d> (all-8)", "cells": cells}
    if kind == "a8k":
        body["driver"] = ak_g.LABEL
    old = json.loads(path.read_text())["cells"] if path.exists() else None
    if old is not None and any(cells.get(k) != v for k, v in old.items()):   # appending a new id is allowed;
        raise SystemExit(f"c4_g.py: {path} differs from the stage-3 cell list")  # changing / dropping one is not
    if old != cells:
        path.write_text(json.dumps(body, indent=1, sort_keys=True) + "\n")


def marker(root):
    kind = kind_of(root) or STATE.get("kind")
    gt = STATE.get("gt") or GT[kind]
    m = gt / "roots" / root / "c4-wrapper.json"
    if not m.exists():
        with m.open("x") as f:
            f.write(json.dumps({"wrapper": "all8-rerun-2026-12-07/stage-3/tools/c4_g.py", "wrapper_sha256": sha(__file__),
                                "pins_sha256": sha(HERE / "pins.json"), "ag_g_sha256": sha(AG_G),
                                "ak_g_sha256": sha(AK_G), "a8_g_sha256": sha(A8_G),
                                "roster_sha256": sha(gt / "roster.json"),
                                "server_sha256": {n: sha(x) for n, x in {**su_g.SERVER_U, **ag_g.SERVER_AG}.items()},
                                "client_tables": su_g.STATE.get("tables"), "prem_tool_map": su_g.STATE.get("tool_map"),
                                "driver_override": ak_g.STATE.get("table_after") if kind == "a8k" else None,
                                "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                               indent=1, sort_keys=True) + "\n")


def bind(kind, gt=None, area_prefix=AREA_PREFIX, names=None, tag=None, extra_wrap=None):
    """Stage AG's bind_ag over stage-1's all-8 cell, with stage-3 roots / ids / pin; jalr: Stage AK's override.
    The rehearsal (c4_rehearse.py) passes its own roots, area, names, id tag and a cell wrapper (extra_wrap)."""
    gt, names, tag = gt or GT[kind], names or UNITS[kind], tag or f"{kind}-g-"
    cases = tuple(dict.fromkeys(n.rsplit("-", 1)[0] for n in names))
    draws = tuple(sorted({int(n.rsplit("-", 1)[1]) for n in names}))
    roster(kind, gt, names, tag, area_prefix)
    # module values the Stage AG code reads at call time (records, pins, binding)
    ag_g.AG_GT, ag_g.AREA_PREFIX, ag_g.PROTOCOL = gt, area_prefix, PROTOCOL
    ag_g.CASES, ag_g.DRAWS, ag_g.ROOT_NAMES = cases, draws, names
    ag_g.COMMIT, ag_g.WORKTREE, ag_g.PEER = COMMIT, WORKTREE, PEER
    ag_g.FINAL_MAP_AG = dict(FINAL_MAP_A8)
    ag_g._LOADED["si_class"] = a8_class                             # noqa: F821  (stage-1's, compiled above)
    # stage-1's server map before su_g.bind_u (run inside bind_ag)
    su_g.SERVER_U = dict(su_g.SERVER_U, **SERVER_A8)
    su_g.FINAL_MAP_U = dict(FINAL_MAP_A8)
    su_g.PREM_ENTRY_U = PREM_ENTRY_A8
    wrap = ak_g.wrap if kind == "a8k" else None
    if kind == "a8k":
        ak_g.PROTOCOL = PROTOCOL
    if extra_wrap is not None:
        inner = wrap
        wrap = (lambda C, pt: extra_wrap(inner(C, pt), pt)) if inner else extra_wrap
    sp_ = ag_g.bind_ag(gt, area_prefix, cases, draws, tag, wrap)
    sp_.ROOT_NAMES = names                                         # the listed roots only (not cases x draws)
    sp_.WIDTHS = {k: WIDTH for k in sp_.WIDTHS}
    sp_.ps.WIDTHS = {k: WIDTH for k in sp_.ps.WIDTHS}
    sp_.preflight = preflight8                                      # noqa: F821
    su_g.marker = marker
    claim_ag = sp_.claim

    def claim_c4(root, record):
        record = dict(record, stage_3={"protocol": PROTOCOL, "wrapper_sha256": sha(__file__), "kind": kind,
                                       "units": list(names), "commit": COMMIT, "width": WIDTH, "cap": ag_g.CAP,
                                       "a8_g_sha256": sha(A8_G), "ag_g_sha256": sha(AG_G),
                                       "driver": ak_g.LABEL if kind == "a8k" else "table"})
        claim_ag(root, record)
    sp_.claim = claim_c4
    if kind == "a8k":
        load_u = sp_.ps.load

        def load_k(bundle):
            out = load_u(bundle)                                    # su_g: frozen-table check + widening, once
            ak_g.override_table(out[0].rp)
            return out
        sp_.ps.load = load_k
        claim_k = sp_.claim

        def claim_kk(root, record):
            claim_k(root, dict(record, stage_ak={"driver": ak_g.LABEL, "table_after_override":
                                                 ak_g.STATE.get("table_after"), "ak_g_sha256": sha(AK_G)}))
        sp_.claim = claim_kk
    if sp_.FINAL_MAP != FINAL_MAP_A8 or sp_.SERVER.get("lccw8v.py") is None or sp_.SERVER.get("a8o.py") is None or sp_.SERVER.get("bgcl8g.py") is None \
            or sp_.HERE != gt or sp_.AREA_PREFIX != area_prefix or sp_.COMMIT != COMMIT:
        raise SystemExit("c4_g.py: binding did not take")
    # sp.report -> cw.infrastructure requires attribution.json (the combined-width attribution, whose width rule is
    # 8 screen + 8 final + 2 elsewhere and is not run here); the stage-3 width audit audit-c4.json (stage-1 a8_audit
    # over the server cell + c4_check.record_problems, written by `report` before the stock report) takes its place
    # with the same ok rule, as stage-1's a8_g.py does with audit-all8.json.
    if not getattr(sp_.cw, "_c4_infra", False):
        sp_.cw.infrastructure = su_g.retag.retag(sp_.cw.infrastructure, [
            ('"attribution.json"', '"audit-c4.json"', 2),
            ("width attribution missing or failed", "stage-3 width audit (audit-c4.json) missing or failed", 1)])
        sp_.cw._c4_infra = True
    STATE.update(kind=kind, gt=gt, bound=True)
    return sp_


def width_audit(root, gt=None, host=None):
    """Write <local cell>/audit-c4.json once (read-only on the server: stage-1 a8_audit over the BH server cell, plus
    c4_check.record_problems on the local cell.json). Zero model, zero Jasper. Returns the written or existing body."""
    import c4_check
    kind = kind_of(root) or "a8q"
    gt = gt or GT[kind]
    e = sp.load_json(gt / "roster.json")["cells"][root]
    cfg = sp.load_json(gt / e["config"])
    local = gt / "roots" / root / "client" / "cells" / e["cell"]
    target = local / "audit-c4.json"
    if target.exists():
        return json.loads(target.read_text())
    if not (local / "cell.json").is_file():
        return None
    rec = json.loads((local / "cell.json").read_text())
    host = host or rec.get("host") or cfg.get("host")
    server = f"{cfg['fp']}/{e['server_area']}/{e['cell']}"
    a = c4_check.load_a8_audit().audit([server], host)
    flows = [r["file"] for r in a.get("records") or [] if str(r.get("file", "")).endswith("/flow.json")]
    problems, summary = c4_check.record_problems(rec, flows)
    body = {"ok": bool(a.get("ok")) and not problems, "server_ok": a.get("ok"), "server_problems": a.get("problems"),
            "record_problems": problems, "record_summary": summary, "server_counts": a.get("counts"),
            "server_cell": server, "host": host, "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "rule": "stage-3 width validity (every Jasper call of the BH cell at 8 engine jobs); replaces the "
                    "combined-width attribution.json in the report's technical-validity rule"}
    with target.open("x") as f:
        f.write(json.dumps(dict(body, server_audit=a), indent=1, sort_keys=True, default=str) + "\n")
    return body


def server_cell(root):
    kind = kind_of(root)
    e = sp.load_json(GT[kind] / "roster.json")["cells"][root]
    cfg = sp.load_json(GT[kind] / e["config"])
    return f"{cfg['fp']}/{e['server_area']}/{e['cell']}", cfg


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    root = argv[argv.index("--root") + 1] if "--root" in argv[:-1] else None
    kind = kind_of(root)
    if kind is None:
        print(json.dumps({"refused": [f"--root must be one of {[n for v in UNITS.values() for n in v]}"]}, indent=1))
        return 2
    p = su_g.problems() + [f"missing {n}" for n, x in dict(ag_g.SERVER_AG, attrib=ag_g.ATTRIB_AG,
                                                           tail=ag_g.AUDIT_TAIL, **SERVER_A8).items()
                           if not Path(x).is_file()]
    if p:
        print(json.dumps({"refused": p}, indent=1))
        return 2
    if argv[0] in ("attrib", "audit"):
        print(json.dumps({"refused": ["width validity is c4_check.py <unit> (stage-1 a8_audit over the whole unit)"]}))
        return 2
    sp_ = bind(kind)
    if argv[0] == "probe-g":
        host = argv[argv.index("--host") + 1] if "--host" in argv[:-1] else None
        if not host:
            print(json.dumps({"refused": ["probe-g --root <case>-<d> --host eda-N"]}, indent=1))
            return 2
        out = ag_g.probe_g(root, host)
        print(json.dumps(out, indent=1, sort_keys=True))
        return 0 if out["ok"] else 2
    if argv[0] == "report":
        host = argv[argv.index("--host") + 1] if "--host" in argv[:-1] else None
        width_audit(root, host=host)
        argv = [x for i, x in enumerate(argv) if x != "--host" and (i == 0 or argv[i - 1] != "--host")]
    rc = sp_.main(argv)
    if su_g.STATE and argv[0] in ("check", "stage", "preflight"):
        marker(root)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
