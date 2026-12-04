"""Stage U server case table (this process only): the three new instruction cases are added to the two case tables
the frozen final / long / extend tools read, final_solve.CASES and fixed_retry.CASES, exactly as the earlier
transfer-case wrappers did (transfer-cases lcgx.py v2, slt-transfer lcsx.py). The six existing entries are checked
unchanged; nothing else is touched. Imported first by bgcl8u.py / lccwu.py / pscwu.py, which then run the Stage P
entry (bgcl8.py / lccw.py / pscw.py, unchanged bytes) as __main__ in the same process. It imports only the portable
lcpc chain (area and pin from the staged portable.json, which every Stage P entry imports first anyway): never prem,
lcfs or bgfc, so pscw.py's binding checks see exactly what they saw in Stage P."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
if str(_DIR) not in sys.path:
    sys.path.insert(0, str(_DIR))
EXISTING = {c: f"serv_insn_{c}" for c in ("add", "xori", "srai", "bge", "jalr", "sw")}
NEW = {c: f"serv_insn_{c}" for c in ("andi", "sb", "slt")}


def apply():
    if any(m in sys.modules for m in ("lcfs", "prem", "bgfc")):
        raise SystemExit("ucase: prem / lcfs / bgfc already imported (ucase must run first)")
    import lcpc
    fr, fsv = lcpc.longc.fr, lcpc.longc.longh.fsv
    import final_solve
    import fixed_retry
    if final_solve is not fsv or fixed_retry is not fr or fsv.fr is not fr:
        raise SystemExit("ucase: final_solve / fixed_retry are not the lcpc chain's modules")
    for name, table in (("final_solve.CASES", fsv.CASES), ("fixed_retry.CASES", fr.CASES)):
        if {k: table.get(k) for k in EXISTING} != EXISTING:
            raise SystemExit(f"ucase: {name} does not hold the six frozen entries")
        for k, v in NEW.items():
            if table.get(k, v) != v:
                raise SystemExit(f"ucase: {name} already maps {k} to {table[k]!r}")
            table[k] = v
    return {"final_solve.CASES": sorted(fsv.CASES), "fixed_retry.CASES": sorted(fr.CASES)}


def run_entry(name):
    """apply(), then run the unchanged Stage P entry <name> beside this file as __main__ (its SystemExit is the exit)."""
    import runpy
    apply()
    path = _DIR / name
    sys.argv[0] = str(path)
    runpy.run_path(str(path), run_name="__main__")
