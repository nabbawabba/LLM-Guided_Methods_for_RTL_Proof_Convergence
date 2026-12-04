#!/usr/bin/env python3
"""Stage U global cell ru-g-<case>-<d> (BH arm; shared prefix for M2-con), d = 1..2, NEW cases only (andi, sb, slt):
stage-p/tools-global/sp.py loaded UNCHANGED (sha256 checked), in the sp_d4.py pattern. In this process only:

  roots      sp.HERE / ROSTER / ROOTS -> stage-u/tools-global/{roster.json, roots/<case>-<d>}; sp.CASES, DRAWS,
             ROOT_NAMES -> the new cases x (1, 2); sp.AREA_PREFIX -> artifacts/boundary-rfram-20261201/stage-u/global/;
             sp.roster_problems re-tagged rp-g- -> ru-g- (retag.py: its own source, exactly that literal, once);
             the roots default of sp.bind / sp.dup_problems -> the Stage U roots
  case table client: portable.fb.CASES (fresh_bh) and portable.rp.TARGET_MAP (role_pair) gain andi -> serv_insn_andi
             / rd, sb -> serv_insn_sb / pc, slt -> serv_insn_slt / rd; portable.CASES is recomputed from TARGET_MAP
             (as at import); matched-global mg.CELL_ID (mg-<case>, used by build_args) admits the three. The six
             existing entries are checked unchanged. As slt-transfer slt_global.py / transfer-cases tx_global.py did.
             server: the staged entries bgcl8u.py / lccwu.py / pscwu.py first add the same three entries to
             final_solve.CASES and fixed_retry.CASES (server/ucase.py), then run the Stage P entry bgcl8.py /
             lccw.py / pscw.py (unchanged bytes, also staged) as __main__: sp.FINAL_MAP -> the u entries, and the
             fork tool map prem.py -> pscwu.py (ps.cell_class's tool_map dict, mutated in place after ps.load).
  marker     roots/<case>-<d>/su-wrapper.json (exclusive, first use): wrapper, sp.py, roster and server sha256.
Everything else is sp.py's (and below it the accepted chain): pin 1dd8587 + worktree stage-d-rfram-20261201, peer
stage-d/client, boundary rf_ram, clock 1800/1300/1800/25, widths, prem.py fix, gate, one draw per root.

  python3 -B su_g.py <verify|check|stage|preflight|run|attrib|report> --root andi-1 [--host eda-N]
  python3 -B su_g.py probe-u --root andi-1 --host eda-N      # zero Jasper: the u entries on the staged tools
"""
import importlib.util
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent                              # stage-u/tools-global
STAGE = HERE.parent
L = STAGE.parent
SP = L / "stage-p" / "tools-global" / "sp.py"
SP_SHA = "595cb7818df4848d60e6ef01ea49a5afbf453b90a7db9bcc1a91bff220702686"
sys.dont_write_bytecode = True
sys.path.insert(0, str(STAGE / "tools"))
import retag  # noqa: E402

_spec = importlib.util.spec_from_file_location("sp", SP)
sp = importlib.util.module_from_spec(_spec)
sys.modules["sp"] = sp
_spec.loader.exec_module(sp)

NEW_CASES = ("andi", "sb", "slt")
NEW = {"andi": ("serv_insn_andi", "rd"), "sb": ("serv_insn_sb", "pc"), "slt": ("serv_insn_slt", "rd")}
EXISTING_FB = {c: f"serv_insn_{c}" for c in ("add", "xori", "srai", "bge", "jalr", "sw")}
EXISTING_TM = {"add": "rd", "xori": "rd", "srai": "rd", "bge": "pc", "jalr": "pc", "sw": "pc"}
MG_CELL_ID = r"mg-(add|xori|srai|bge|jalr|sw)"
DRAWS = (1, 2)
AREA_PREFIX = "artifacts/boundary-rfram-20261201/stage-u/global/"
SERVER_U = {n: HERE / "server" / n for n in ("ucase.py", "bgcl8u.py", "lccwu.py", "pscwu.py")}
FINAL_MAP_U = {"b2_final.py": "bgcl8u.py", "pair_final.py": "bgcl8u.py", "longc.py": "lccwu.py", "longh.py": "lccwu.py"}
PREM_ENTRY_U = "pscwu.py"
STATE = {}


def sha(p):
    return sp.sha(Path(p))


def widen_client(portable):
    """The client case tables (in place), once; refuses if the six existing entries are not the frozen ones."""
    fb, rp, mg = portable.fb, portable.rp, portable.mg
    if {k: fb.CASES.get(k) for k in EXISTING_FB} != EXISTING_FB or \
            {k: rp.TARGET_MAP.get(k) for k in EXISTING_TM} != EXISTING_TM or mg.CELL_ID.pattern != MG_CELL_ID:
        raise SystemExit("client case tables are not the frozen ones")
    for c, (cid, target) in NEW.items():
        if fb.CASES.get(c, cid) != cid or rp.TARGET_MAP.get(c, target) != target:
            raise SystemExit(f"client case tables already map {c} differently")
        fb.CASES[c], rp.TARGET_MAP[c] = cid, target
    portable.CASES = tuple(sorted(rp.TARGET_MAP))
    mg.CELL_ID = re.compile(r"mg-(add|xori|srai|bge|jalr|sw|andi|sb|slt)")
    return {"fb.CASES": dict(fb.CASES), "rp.TARGET_MAP": dict(rp.TARGET_MAP), "portable.CASES": list(portable.CASES),
            "mg.CELL_ID": mg.CELL_ID.pattern}


def prem_tool_map(PSCell):
    """The dict ps.cell_class closed over for PSCell.tool_call / audit_call (one object, shared by both)."""
    maps = [c.cell_contents for f in (PSCell.tool_call, PSCell.audit_call) for c in (f.__closure__ or ())
            if isinstance(c.cell_contents, dict) and "prem.py" in c.cell_contents]
    if len(maps) != 2 or maps[0] is not maps[1]:
        raise SystemExit("ps.cell_class tool_map not found exactly once")
    return maps[0]


def bind_u():
    sp.HERE, sp.ROSTER, sp.ROOTS = HERE, HERE / "roster.json", HERE / "roots"
    sp.CASES, sp.DRAWS = NEW_CASES, DRAWS
    sp.ROOT_NAMES = tuple(f"{c}-{d}" for c in NEW_CASES for d in DRAWS)
    sp.AREA_PREFIX = AREA_PREFIX
    sp.roster_problems = retag.retag(sp.roster_problems, [('f"rp-g-', 'f"ru-g-', 1)])
    sp.bind.__defaults__ = (None, sp.ROOTS, None)
    sp.dup_problems.__defaults__ = (sp.ROOTS,)
    sp.FINAL_MAP = dict(FINAL_MAP_U)
    sp.SERVER = dict(sp.SERVER, **SERVER_U)
    load = sp.ps.load

    def load_u(bundle):
        out = load(bundle)
        if not STATE:
            portable, fs, PSCell = out
            STATE["tables"] = widen_client(portable)
            tm = prem_tool_map(PSCell)
            if tm.get("prem.py") != "pscw.py":
                raise SystemExit("tool_map prem.py is not the Stage P pscw.py")
            tm["prem.py"] = PREM_ENTRY_U
            STATE["tool_map"] = dict(tm)
        return out
    sp.ps.load = load_u
    claim = sp.claim

    def claim_u(root, record):
        """sp.claim (DISPATCHED.json, exclusive) with a stage_u block; then the marker, before the cell runs."""
        record = dict(record, stage_u={"wrapper_sha256": sha(Path(__file__)), "sp_sha256": sha(SP),
                                       "server_sha256": {n: sha(x) for n, x in SERVER_U.items()},
                                       "client_tables": STATE.get("tables"), "prem_tool_map": STATE.get("tool_map")})
        claim(root, record)
        marker(Path(root).name)
    sp.claim = claim_u


def probe_u(root, host):
    """Zero Jasper, zero model, on the staged tools of this root: ucase.apply() in a fresh process, then each u entry
    through ucase: bgcl8u.py and lccwu.py --help (argparse lists the --case choices) and pscwu.py probe --mode h|final
    (pscw.py's own binding checks with ucase imported first)."""
    import shlex
    import subprocess
    e = sp.load_json(sp.ROSTER)["cells"][root]
    cfg = sp.load_json(HERE / e["config"])
    q = shlex.quote
    tools = f"{cfg['fp']}/{cfg['server_area']}/tools"
    pre = f"cd {q(cfg['fp'] + '/' + cfg['worktree'])} && source {q(cfg['fp'] + '/cadencerc')} >/dev/null 2>&1; PYTHONPATH=.:src "
    cmds = {"ucase": pre + f"python3 -B -c {q('import sys; sys.path.insert(0, sys.argv[1]); import ucase, json; print(json.dumps(ucase.apply()))')} {q(tools)}",
            "bgcl8u_help": pre + f"python3 -B {q(tools + '/bgcl8u.py')} --help",
            "lccwu_help": pre + f"python3 -B {q(tools + '/lccwu.py')} --help",
            "pscwu_probe_h": pre + f"python3 -B {q(tools + '/pscwu.py')} probe --ws {q(cfg['fp'])} --mode h",
            "pscwu_probe_final": pre + f"python3 -B {q(tools + '/pscwu.py')} probe --ws {q(cfg['fp'])} --mode final"}
    out = {}
    for k, c in cmds.items():
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host, "bash -c " + q(c)],
                           capture_output=True, text=True, timeout=600)
        out[k] = {"rc": r.returncode, "stdout": r.stdout[-3000:], "stderr": r.stderr[-1500:]}
    new_ok = all(c in out["ucase"]["stdout"] for c in NEW_CASES)
    helps = all(all(c in out[k]["stdout"] for c in NEW_CASES) for k in ("bgcl8u_help", "lccwu_help"))
    probes = all(out[k]["rc"] == 0 and '"ok": true' in out[k]["stdout"] for k in ("pscwu_probe_h", "pscwu_probe_final"))
    return {"root": root, "host": host, "calls": out, "ucase_tables_widened": new_ok,
            "help_lists_new_cases": helps, "pscwu_probes_ok": probes,
            "ok": out["ucase"]["rc"] == 0 and new_ok and helps and probes}


def problems():
    p = []
    if sha(SP) != SP_SHA:
        p.append("stage-p sp.py is not the audited bytes")
    missing = [n for n, x in SERVER_U.items() if not Path(x).is_file()]
    if missing:
        p.append(f"missing server files {missing}")
    return p


def marker(root):
    m = HERE / "roots" / root / "su-wrapper.json"
    if not m.exists():
        with m.open("x") as f:
            f.write(json.dumps({"wrapper": "su_g.py", "wrapper_sha256": sha(Path(__file__)), "sp_sha256": sha(SP),
                                "retag_sha256": sha(STAGE / "tools" / "retag.py"),
                                "roster_sha256": sha(HERE / "roster.json"),
                                "server_sha256": {n: sha(x) for n, x in SERVER_U.items()},
                                "client_tables": STATE.get("tables"), "prem_tool_map": STATE.get("tool_map")},
                               indent=1, sort_keys=True) + "\n")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    p = problems()
    if p:
        print(json.dumps({"refused": p}, indent=1))
        return 2
    bind_u()
    root = argv[argv.index("--root") + 1] if "--root" in argv[:-1] else None
    if argv and argv[0] == "probe-u":
        host = argv[argv.index("--host") + 1] if "--host" in argv[:-1] else None
        if root not in sp.ROOT_NAMES or not host:
            print(json.dumps({"refused": ["probe-u --root <new case>-<d> --host eda-N"]}, indent=1))
            return 2
        out = probe_u(root, host)
        print(json.dumps(out, indent=1, sort_keys=True))
        return 0 if out["ok"] else 2
    rc = sp.main(argv)
    if root in sp.ROOT_NAMES and STATE and argv and argv[0] in ("check", "stage", "preflight"):
        marker(root)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
