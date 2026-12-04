#!/usr/bin/env python3
"""Stage AK M3 side: the Stage AG learner and M3 waiter, unchanged, for case jalr draws 6 and 7 with the learner's
driving target RD instead of the table default PC (stage-ak/PROTOCOL-DRAFT.md).

stage-ag/tools/ag_con.py is imported UNCHANGED (sha256 pinned in stage-ak/tools/pins.json; it pins rp_con / rp_m2c2 /
retag / ri_local itself). In this process only, before its bind() runs:
  local     stage-ak/{con, m2c, tools-global};  server  artifacts/boundary-rfram-20261201/stage-ak/con/{cells,
            finals-m2c, imports, tools};  PROTOCOL -> Stage AK;  CASES (jalr,);  DRAWS (6, 7);
  ids       ak-c-jalr-<d> (learner), ak-g-jalr-<d> (global cell it reads), ak-m2c-jalr-<d> (M3 final): ag_con's own
            retag replacements with 'ag-' -> 'ak-' in the replacement text (RetagAK below), and ag_con.ids;
  driver    ri_local.DRIVER['jalr'] pc -> rd (asserted pc first). ri.bind() copies DRIVER into fwl.CASES on every
            rebind, so the learner's `start` gets `--driving-property rd`, and preflight / learn build
            fwl.Driver(..., 'rd'). The learner record and the m2c record carry
            `driver: rd (Stage AK override; table default pc)`.
The m2c record also gets the record-only `helpers_passed` field (pure function imported from the pinned
stage-aj/tools/aj_con.py; no change to what the cut final assumes).

  python3 -B ak_con.py stage       --host eda-N
  python3 -B ak_con.py preflight   --case jalr --draw 6 --host eda-N
  python3 -B ak_con.py learn       --case jalr --draw 6 --host eda-N    (MODEL CALLS: the BC contract learner)
  python3 -B ak_con.py m2c         --case jalr --draw 6 --host eda-M    (no model; the M3 final)
  python3 -B ak_con.py final-check --case jalr --draw 6
  python3 -B ak_con.py audit       --case jalr --draw 6 [--host eda-N]
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent                              # stage-ak/tools
STAGE = HERE.parent
L = STAGE.parent
sys.dont_write_bytecode = True
CELLS = (("jalr", 6), ("jalr", 7))
AREA = "artifacts/boundary-rfram-20261201/stage-ak/con"
PROTOCOL = "boundary-rfram-2026-12-01/stage-ak/PROTOCOL-DRAFT.md"
PINNED = ("stage-ag/tools/ag_con.py", "stage-ag/tools/pins.json", "stage-aj/tools/aj_con.py")
DRIVER_OVERRIDE = {"jalr": "rd"}
TABLE_DEFAULT = {"jalr": "pc"}
LABEL = "rd (Stage AK override; table default pc)"
STATE = {}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pin_problems(names=PINNED):
    pins = json.loads((HERE / "pins.json").read_text())
    return [f"{n}: sha256 {sha(L / n)[:16]} != pinned {pins.get(n, '')[:16]}" for n in names if sha(L / n) != pins.get(n)]


def ids(case, draw):
    return {"global": f"ak-g-{case}-{draw}", "learner": f"ak-c-{case}-{draw}", "m2c": f"ak-m2c-{case}-{draw}"}


def ak_reps(reps):
    """ag_con's retag replacements with its 'ag-' ids renamed 'ak-' (old text and counts unchanged)."""
    return [(old, new.replace("ag-", "ak-"), n) for old, new, n in reps]


class RetagAK:
    """Stands in for the retag module inside ag_con.bind(): same retag, Stage AK ids."""

    def __init__(self, real):
        self.real, self.calls = real, []

    def retag(self, func, reps):
        reps2 = ak_reps(reps)
        self.calls.append({"func": func.__qualname__, "replacements": reps2})
        return self.real.retag(func, reps2)

    def __getattr__(self, name):
        return getattr(self.real, name)


def override_driver(ri):
    for k, v in DRIVER_OVERRIDE.items():
        if ri.DRIVER.get(k) == v and STATE.get("applied"):
            continue
        if ri.DRIVER.get(k) != TABLE_DEFAULT[k]:
            raise SystemExit(f"ak_con.py: ri_local.DRIVER[{k!r}] is {ri.DRIVER.get(k)!r}, expected the table default "
                             f"{TABLE_DEFAULT[k]!r} before the override")
        ri.DRIVER[k] = v
    STATE.update(applied=True, driver_after=dict(ri.DRIVER))


def load_aj_con():
    spec = importlib.util.spec_from_file_location("aj_con_pinned", L / "stage-aj" / "tools" / "aj_con.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)                          # defines helpers_passed; loads nothing else at import
    return m


def stage_ak_block(ag_con, **extra):
    return dict({"protocol": PROTOCOL, "driver": LABEL, "table_default": TABLE_DEFAULT, "override": DRIVER_OVERRIDE,
                 "wrapper_sha256": sha(__file__), "ag_con_sha256": sha(ag_con.__file__),
                 "how": "ri_local.DRIVER['jalr'] set to 'rd' in this process; ri.bind copies it into fwl.CASES, "
                        "so the learner starts with --driving-property rd"}, **extra)


def load_ag_con():
    p = pin_problems()
    if p:
        raise SystemExit(f"ak_con.py refused: {p}")
    spec = importlib.util.spec_from_file_location("ag_con", L / "stage-ag" / "tools" / "ag_con.py")
    ag_con = importlib.util.module_from_spec(spec)
    sys.modules["ag_con"] = ag_con
    spec.loader.exec_module(ag_con)                    # its own pin check of rp_con / rp_m2c2 / retag / ri_local
    aj = load_aj_con()
    rp = ag_con.rp_con
    override_driver(rp.ri)
    ag_con.STAGE, ag_con.AREA, ag_con.PROTOCOL = STAGE, AREA, PROTOCOL
    ag_con.CASES = ("jalr",)
    ag_con.DRAWS = (6, 7)
    ag_con.ids = ids
    shim = RetagAK(ag_con.retag)
    ag_con.retag = shim

    class LearnDriverAK(ag_con.LearnDriverAG):
        def __init__(self, a, lc, label, width, driver):
            super().__init__(a, lc, label, width, driver)
            if driver != DRIVER_OVERRIDE["jalr"]:
                raise SystemExit(f"ak_con.py: learner driver {driver!r}; Stage AK runs jalr driven by rd")
            self.record["driver"] = LABEL
            self.record["stage_ak"] = stage_ak_block(ag_con, arm="M3 learner", target=driver)
    ag_con.LearnDriverAG = LearnDriverAK                # bind() assigns rp_con.LearnDriver = LearnDriverAG (global)
    ag_con.bind()
    ag_con.retag = shim.real
    if (rp.CON, rp.M2C, rp.GT, rp.AREA, rp.PROTOCOL) != (STAGE / "con", STAGE / "m2c", STAGE / "tools-global", AREA,
                                                         PROTOCOL):
        raise SystemExit("ak_con.py: binding did not take")
    if rp.LearnDriver is not LearnDriverAK or rp.cell_id("BC", "jalr", 8, 6) != "ak-c-jalr-6":
        raise SystemExit("ak_con.py: Stage AK ids / learner record did not take")
    rp.rebind()
    if rp.fwl.CASES.get("jalr") != "rd":
        raise SystemExit("ak_con.py: driver override did not reach fwl.CASES")

    class Waiter2AK(ag_con.Waiter2AG):
        def wait_and_launch(self, rec):
            try:
                return super().wait_and_launch(rec)
            finally:
                rec["helpers_passed"] = aj.helpers_passed(rec)
                rec["driver"] = LABEL
                rec["stage_ak"] = stage_ak_block(ag_con, arm="M3 final", aj_con_sha256=sha(aj.__file__))

    def m2c(case, draw, host, allow_same_host=False):
        rp.rebind()
        rp.fwl.fwpin.require()
        if None in {rp.sha(x) for x in rp.STAGED.values()}:
            raise SystemExit("staged tool missing")
        return Waiter2AK(case, draw, host, allow_same_host).run()
    ag_con.m2c = m2c
    ag_con.Waiter2AK = Waiter2AK
    ag_con.RETAG_AK = shim.calls
    return ag_con


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    if "--case" in argv[:-1]:
        c = argv[argv.index("--case") + 1]
        d = argv[argv.index("--draw") + 1] if "--draw" in argv[:-1] else "6"
        if (c, int(d) if d.isdigit() else d) not in CELLS:
            print(json.dumps({"refused": [f"({c}, {d}) is not a Stage AK cell {list(CELLS)}"]}, indent=1))
            return 2
    ag_con = load_ag_con()
    return ag_con.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
