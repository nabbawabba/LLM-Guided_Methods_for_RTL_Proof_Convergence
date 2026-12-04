#!/usr/bin/env python3
"""Stage AE global cell ae-g-<case>-5 (BH arm; shared prefix for M2-con and for the rf_ram_if third final), all nine
cases, draw 5 only. stage-u/tools-global/su_g.py is imported UNCHANGED (sha256 checked; it loads stage-p sp.py
unchanged, sha256 checked by su_g itself) and its bind_u() runs as in Stage U. Then, in this process only:

  roots    su_g.HERE -> stage-ae/tools-global (so sp.HERE / ROSTER / ROOTS and the bind / dup defaults point at the
           Stage AE roster and roots); su_g.AREA_PREFIX -> artifacts/boundary-rfram-20261201/stage-ae/global/;
  cases    sp.CASES -> the nine cases, sp.DRAWS -> (5,), sp.ROOT_NAMES -> <case>-5;
  ids      sp.roster_problems re-tagged from its ORIGINAL source rp-g- -> ae-g- (retag.py, exactly one literal);
  marker   roots/<case>-5/ae-wrapper.json (exclusive) instead of su-wrapper.json; DISPATCHED.json gets a stage_ae
           block beside su_g's stage_u block.
The client and server case tables are su_g's: the three Stage U entries are added, the six existing entries are
checked unchanged. For the six older cases this routes the finals through the Stage U entries bgcl8u / lccwu / pscwu,
which only add the three table entries and then run the Stage P entries (unchanged bytes) as __main__ (disclosed in
PROTOCOL-DRAFT.md). Everything else is sp.py's: pin 1dd8587, worktree stage-d-rfram-20261201, peer stage-d/client,
boundary rf_ram, clock 1800 / 1300 / 1800 / 25, widths, prem.py fix, gate, one draw per root.

  python3 -B ae_g.py <verify|check|stage|preflight|run|attrib|report> --root add-5 [--host eda-N]
  python3 -B ae_g.py probe-u --root add-5 --host eda-N     # zero Jasper (su_g.probe_u on the staged tools)
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent                              # stage-ae/tools
STAGE = HERE.parent                                                 # stage-ae
L = STAGE.parent
SU_G = L / "stage-u" / "tools-global" / "su_g.py"
AE_GT = STAGE / "tools-global"
AREA_PREFIX = "artifacts/boundary-rfram-20261201/stage-ae/global/"
CASES = ("add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt")
DRAW = 5
PROTOCOL = "boundary-rfram-2026-12-01/stage-ae/PROTOCOL-DRAFT.md"
sys.dont_write_bytecode = True


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pinned():
    """Imported files and their pinned sha256 (stage-ae/tools/pins.json, written once)."""
    return json.loads((HERE / "pins.json").read_text())


def pin_problems(names):
    pins = pinned()
    return [f"{n}: sha256 {sha(L / n)[:16]} != pinned {pins.get(n, '')[:16]}" for n in names if sha(L / n) != pins.get(n)]


_p = pin_problems(["stage-u/tools-global/su_g.py", "stage-u/tools/retag.py", "stage-p/tools-global/sp.py"])
if _p:
    raise SystemExit(f"ae_g.py refused: {_p}")
_spec = importlib.util.spec_from_file_location("su_g", SU_G)
su_g = importlib.util.module_from_spec(_spec)
sys.modules["su_g"] = su_g
_spec.loader.exec_module(su_g)
sp, retag = su_g.sp, su_g.retag
_ROSTER_PROBLEMS = sp.roster_problems                               # the original (un-retagged) function
_SU_MARKER = su_g.marker
ROOT_NAMES = tuple(f"{c}-{DRAW}" for c in CASES)


def marker(root):
    m = AE_GT / "roots" / root / "ae-wrapper.json"
    if not m.exists():
        with m.open("x") as f:
            f.write(json.dumps({"wrapper": "stage-ae/tools/ae_g.py", "wrapper_sha256": sha(__file__),
                                "su_g_sha256": sha(SU_G), "sp_sha256": sha(su_g.SP),
                                "retag_sha256": sha(L / "stage-u" / "tools" / "retag.py"),
                                "roster_sha256": sha(AE_GT / "roster.json"),
                                "server_sha256": {n: sha(x) for n, x in su_g.SERVER_U.items()},
                                "client_tables": su_g.STATE.get("tables"), "prem_tool_map": su_g.STATE.get("tool_map"),
                                "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                               indent=1, sort_keys=True) + "\n")


def bind_ae():
    su_g.HERE = AE_GT
    su_g.AREA_PREFIX = AREA_PREFIX
    su_g.bind_u()                                                   # Stage U binding, unchanged
    sp.CASES, sp.DRAWS, sp.ROOT_NAMES = CASES, (DRAW,), ROOT_NAMES
    sp.roster_problems = retag.retag(_ROSTER_PROBLEMS, [('f"rp-g-', 'f"ae-g-', 1)])
    su_g.marker = marker
    claim_u = sp.claim

    def claim_ae(root, record):
        record = dict(record, stage_ae={"protocol": PROTOCOL, "wrapper_sha256": sha(__file__),
                                        "su_g_sha256": sha(SU_G), "draw": DRAW, "cases": list(CASES)})
        claim_u(root, record)
    sp.claim = claim_ae
    if (sp.HERE, sp.ROSTER, sp.ROOTS) != (AE_GT, AE_GT / "roster.json", AE_GT / "roots") or \
            sp.AREA_PREFIX != AREA_PREFIX or sp.bind.__defaults__[1] != AE_GT / "roots":
        raise SystemExit("ae_g.py: binding did not take")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    p = su_g.problems()
    if p:
        print(json.dumps({"refused": p}, indent=1))
        return 2
    bind_ae()
    root = argv[argv.index("--root") + 1] if "--root" in argv[:-1] else None
    if root not in ROOT_NAMES:
        print(json.dumps({"refused": [f"--root must be one of {list(ROOT_NAMES)}"]}, indent=1))
        return 2
    if argv and argv[0] == "probe-u":
        host = argv[argv.index("--host") + 1] if "--host" in argv[:-1] else None
        if not host:
            print(json.dumps({"refused": ["probe-u --root <case>-5 --host eda-N"]}, indent=1))
            return 2
        out = su_g.probe_u(root, host)
        print(json.dumps(out, indent=1, sort_keys=True))
        return 0 if out["ok"] else 2
    rc = sp.main(argv)
    if su_g.STATE and argv and argv[0] in ("check", "stage", "preflight"):
        marker(root)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
