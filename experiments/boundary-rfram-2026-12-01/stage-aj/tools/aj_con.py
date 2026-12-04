#!/usr/bin/env python3
"""Stage AJ M3 side: the Stage AG learner (ag-c) and M3 waiter (ag-m2c), unchanged, on the Stage AJ cells
(bge draws 8, 9, 10; jalr draws 6, 7).

stage-ag/tools/ag_con.py is imported UNCHANGED (sha256 pinned in stage-aj/tools/pins.json; it pins rp_con / rp_m2c2 /
retag / ri_local itself). Before its bind() runs, in this process only, its module values are pointed at Stage AJ:
  local     stage-aj/{con, m2c, tools-global};  server  artifacts/boundary-rfram-20261201/stage-aj/con/{cells,
            finals-m2c, imports, tools};  PROTOCOL -> Stage AJ;  CASES (bge, jalr);  DRAWS (6..10), and only the five
            Stage AJ (case, draw) pairs are accepted;
  ids       unchanged Stage AG ids ag-c-<case>-<d> / ag-m2c-<case>-<d> / ag-g-<case>-<d>.
Learner (the stock BC contract loop, pin 1b2a138; its driver is ri_local.DRIVER: bge -> pc, jalr -> pc), the v2
real-time waiter, the two Stage AG waiter fixes, the cut final, the imports rule and the audit are ag_con's.

One addition, RECORD ONLY (Waiter2AJ.wait_and_launch; no change to what the final assumes): the m2c record gets
`helpers_passed` = for every certificate the BH final listed, whether the M3 cut final assumed it and how it was
certified (direct_global: its 60 s direct proof under the five E, re-verified on the M3 host by rl_imports; any
other kind: not passed, with the reason). Why the fork step's helper is NOT passed: the
existing import check (rl_imports.verify_all inside the staged cut-final tool) imports direct_global
certificates only.

  python3 -B aj_con.py stage       --host eda-N
  python3 -B aj_con.py preflight   --case bge --draw 8 --host eda-N
  python3 -B aj_con.py learn       --case bge --draw 8 --host eda-N      (MODEL CALLS: the BC contract learner)
  python3 -B aj_con.py m2c         --case bge --draw 8 --host eda-M      (no model; the M3 final)
  python3 -B aj_con.py final-check --case bge --draw 8
  python3 -B aj_con.py audit       --case bge --draw 8 [--host eda-N]
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent                              # stage-aj/tools
STAGE = HERE.parent
L = STAGE.parent
sys.dont_write_bytecode = True
CELLS = (("bge", 8), ("bge", 9), ("bge", 10), ("jalr", 6), ("jalr", 7))
AREA = "artifacts/boundary-rfram-20261201/stage-aj/con"
PROTOCOL = "boundary-rfram-2026-12-01/stage-aj/PROTOCOL-DRAFT.md"
PINNED = ("stage-ag/tools/ag_con.py", "stage-ag/tools/pins.json")
CERTIFIED_BY = {
    "direct_global": "direct 60 s global proof assuming only the five original E (direct_run_id), re-verified on the "
                     "M3 host by rl_imports.verify_all inside the cut-final tool",
}
NOT_PASSED = {
    "conditional_bh": "proved in the stock fork step on the full design under the certified helper(s) "
                      "(conditional_run_id); the existing import check (rl_imports.verify_all, staged with the cut "
                      "final) imports direct_global certificates only, so the M3 cut final does not assume it",
}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pin_problems(names=PINNED):
    pins = json.loads((HERE / "pins.json").read_text())
    return [f"{n}: sha256 {sha(L / n)[:16]} != pinned {pins.get(n, '')[:16]}" for n in names if sha(L / n) != pins.get(n)]


def helpers_passed(rec):
    """Pure: which of the BH final's certificates the M3 cut final assumed, and how each was certified."""
    imp = rec.get("imports") or {}
    spec = imp.get("spec") or {}
    certs = spec.get("certificates") or []
    verified = list(imp.get("verified") or [])          # rl_imports' names civ_ih_<k>, in the spec's order
    fin = rec.get("final") or {}
    imported = bool(fin.get("launched")) and not imp.get("contract_only") and not imp.get("refused") \
        and len(verified) == len(certs)
    passed, not_passed = [], []
    for i, c in enumerate(certs):
        row = {k: c.get(k) for k in ("assume", "candidate_id", "kind", "direct_run_id")}
        if imported:
            passed.append(dict(row, imported_as=verified[i],
                               certified_by=CERTIFIED_BY.get(c.get("kind"), c.get("kind"))))
        else:
            not_passed.append(dict(row, reason="the M3 final was not launched with an imports spec" if not
                                   fin.get("launched") or imp.get("contract_only") else
                                   "listed but not imported by rl_imports on the M3 host"))
    for c in imp.get("not_imported") or []:
        not_passed.append({"assume": c.get("assume"), "candidate_id": c.get("candidate_id"), "kind": c.get("kind"),
                           "reason": NOT_PASSED.get(c.get("kind"), "not a direct_global certificate: the existing "
                                                    "import check does not import it")})
    return {"passed": passed, "not_passed": not_passed, "contract_only": bool(imp.get("contract_only")),
            "final_launched": bool(fin.get("launched")),
            "rule": "unchanged from Stage AG: the cut final assumes the learned contract plus the BH final's "
                    "direct_global certificates that rl_imports re-verifies; nothing else"}


def load_ag_con():
    p = pin_problems()
    if p:
        raise SystemExit(f"aj_con.py refused: {p}")
    spec = importlib.util.spec_from_file_location("ag_con", L / "stage-ag" / "tools" / "ag_con.py")
    ag_con = importlib.util.module_from_spec(spec)
    sys.modules["ag_con"] = ag_con
    spec.loader.exec_module(ag_con)                    # its own pin check of rp_con / rp_m2c2 / retag / ri_local
    ag_con.STAGE, ag_con.AREA, ag_con.PROTOCOL = STAGE, AREA, PROTOCOL
    ag_con.CASES = tuple(sorted({c for c, _ in CELLS}))
    ag_con.DRAWS = tuple(sorted({d for _, d in CELLS}))
    ag_con.bind()
    rp = ag_con.rp_con
    if (rp.CON, rp.M2C, rp.GT, rp.AREA, rp.PROTOCOL) != (STAGE / "con", STAGE / "m2c", STAGE / "tools-global", AREA,
                                                         PROTOCOL):
        raise SystemExit("aj_con.py: binding did not take")

    class Waiter2AJ(ag_con.Waiter2AG):
        def wait_and_launch(self, rec):
            try:
                return super().wait_and_launch(rec)
            finally:
                rec["helpers_passed"] = helpers_passed(rec)
                rec["stage_aj"] = {"protocol": PROTOCOL, "wrapper_sha256": sha(__file__),
                                   "ag_con_sha256": sha(ag_con.__file__)}

    def m2c(case, draw, host, allow_same_host=False):
        rp.rebind()
        rp.fwl.fwpin.require()
        if None in {rp.sha(x) for x in rp.STAGED.values()}:
            raise SystemExit("staged tool missing")
        return Waiter2AJ(case, draw, host, allow_same_host).run()
    ag_con.m2c = m2c
    ag_con.Waiter2AJ = Waiter2AJ
    return ag_con


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    if "--case" in argv[:-1] and "--draw" in argv[:-1]:
        c, d = argv[argv.index("--case") + 1], argv[argv.index("--draw") + 1]
        if (c, int(d) if d.isdigit() else d) not in CELLS:
            print(json.dumps({"refused": [f"({c}, {d}) is not a Stage AJ cell {list(CELLS)}"]}, indent=1))
            return 2
    ag_con = load_ag_con()
    return ag_con.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
