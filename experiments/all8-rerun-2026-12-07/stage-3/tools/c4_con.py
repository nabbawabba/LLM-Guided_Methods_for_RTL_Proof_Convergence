#!/usr/bin/env python3
"""Stage-3 M3 side of a unit (RQ2, helper-round cap 4): the contract learner <k>-c-<case>-<d> and the M3 waiter / cut
final <k>-m2c-<case>-<d>, with k = a8q (add / xori / sw at d = 31, 32; bge at d = 31..35) or a8k (jalr at d = 31, 32,
learner driven by RD).

stage-ag/tools/ag_con.py (stage-3 mirror copy, unchanged bytes; it pins and imports the mirrored rp_con / rp_m2c2 /
retag / ri_local itself) is loaded and bound exactly as Stage AG / AK bound it, with in this process only:
  areas     local stage-3/{con, m2c}; BH roots stage-3/tools-global/{q|k}; learner peer stage-3/client (a clean
            clone of 1b2a138, the learner pin, as before); server artifacts/all8-rerun-20261207/stage-3/con/{cells,
            finals-m2c, imports, tools};
  ids       ag_con's own retag replacements with 'ag-' -> '<k>-' and draw 6 -> 31 in the replacement text (as Stage AK's
            RetagAK did with 'ak-'); ag_con.ids;
  jalr      ri_local.DRIVER['jalr'] pc -> rd (asserted pc first; Stage AK), so the learner starts with
            --driving-property rd; every learner and waiter record says so;
  records   learner record `stage_3` block; m2c record `helpers_passed` (Stage AJ's pure function, from the mirrored
            stage-aj/tools/aj_con.py) and `stage_3` block.
Unchanged (already at 8 in the stored series): the learner (stock BC contract loop, pin 1b2a138, start --engine-jobs 8,
1800 / 1300 / 25, turn cap 2, no final); the v2 real-time waiter with the two Stage AG fixes (contract-only final,
load guard with another host or a bounded 120 s wait); lfs_l.py cut final at --jobs 8 with the full remaining clock;
imports rule; credit; audit.

  python3 -B c4_con.py stage       --host eda-N
  python3 -B c4_con.py plan-check  --case add
  python3 -B c4_con.py preflight   --case add --draw 31 --host eda-N
  python3 -B c4_con.py learn       --case add --draw 31 --host eda-N          (MODEL CALLS: the BC contract learner)
  python3 -B c4_con.py m2c         --case add --draw 31 --host eda-M [--allow-same-host]   (no model; the M3 final)
  python3 -B c4_con.py final-check --case add --draw 31
  python3 -B c4_con.py audit       --case add --draw 31 [--host eda-N]
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent                              # stage-3/tools
sys.path.insert(0, str(HERE))
import c4guard  # noqa: E402
c4guard.install()

STAGE3 = HERE.parent
M = STAGE3 / "m"
L = M / "boundary-rfram-2026-12-01"
AG_CON = L / "stage-ag" / "tools" / "ag_con.py"
AJ_CON = L / "stage-aj" / "tools" / "aj_con.py"
AREA = "artifacts/all8-rerun-20261207/stage-3/con"
PROTOCOL = "all8-rerun-2026-12-07/stage-3/PROTOCOL.md"
UNITS = {("add", 31): "a8q", ("add", 32): "a8q", ("xori", 31): "a8q", ("xori", 32): "a8q", ("sw", 31): "a8q",
         ("sw", 32): "a8q", ("bge", 31): "a8q", ("bge", 32): "a8q", ("bge", 33): "a8q", ("bge", 34): "a8q",
         ("bge", 35): "a8q", ("jalr", 31): "a8k", ("jalr", 32): "a8k"}
GT = {"a8q": STAGE3 / "tools-global" / "q", "a8k": STAGE3 / "tools-global" / "k"}
DRIVER_OVERRIDE, TABLE_DEFAULT = {"jalr": "rd"}, {"jalr": "pc"}
LABEL = "rd (Stage AK override; table default pc)"
STATE = {}
sys.dont_write_bytecode = True


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pin_problems():
    pins = json.loads((HERE / "pins.json").read_text())["mirror"]
    return [f"m/{n}" for n in (str(AG_CON.relative_to(M)), str(AJ_CON.relative_to(M)))
            if sha(M / n) != pins.get(n)]


def ids(case, draw):
    k = UNITS[(case, draw)]
    return {"global": f"{k}-g-{case}-{draw}", "learner": f"{k}-c-{case}-{draw}", "m2c": f"{k}-m2c-{case}-{draw}"}


def reps_for(kind):
    """ag_con's retag replacements -> stage-3: 'ag-' ids -> '<kind>-', draw 6 -> 31 (old text and counts unchanged)."""
    def f(reps):
        out = []
        for old, new, n in reps:
            new2 = new.replace("ag-", f"{kind}-").replace("draw=6):", "draw=31):").replace("{case}-6\"", "{case}-31\"")
            out.append((old, new2, n))
        return out
    return f


class RetagShim:
    """Stands in for the retag module inside ag_con.bind(): same retag, stage-3 ids."""

    def __init__(self, real, kind):
        self.real, self.kind, self.calls = real, kind, []

    def retag(self, func, reps):
        reps2 = reps_for(self.kind)(reps)
        self.calls.append({"func": func.__qualname__, "replacements": reps2})
        return self.real.retag(func, reps2)

    def __getattr__(self, name):
        return getattr(self.real, name)


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def load(kind):
    p = pin_problems()
    if p:
        raise SystemExit(f"c4_con.py refused: mirrored files differ from stage-3 pins.json: {p}")
    ag_con = load_module("ag_con", AG_CON)                          # its own pin check of rp_con / rp_m2c2 / ...
    aj = load_module("aj_con_pinned", AJ_CON)                       # defines helpers_passed; loads nothing at import
    rp = ag_con.rp_con
    if kind == "a8k":
        for k, v in DRIVER_OVERRIDE.items():
            if rp.ri.DRIVER.get(k) != TABLE_DEFAULT[k]:
                raise SystemExit(f"c4_con.py: ri_local.DRIVER[{k!r}] is {rp.ri.DRIVER.get(k)!r}, expected "
                                 f"{TABLE_DEFAULT[k]!r} before the override")
            rp.ri.DRIVER[k] = v
        STATE["driver_after"] = dict(rp.ri.DRIVER)
    ag_con.STAGE, ag_con.AREA, ag_con.PROTOCOL = STAGE3, AREA, PROTOCOL
    ag_con.CASES = tuple(sorted({c for (c, _), k in UNITS.items() if k == kind}))
    ag_con.DRAWS = tuple(sorted({d for (_, d), k in UNITS.items() if k == kind}))
    ag_con.ids = ids
    shim = RetagShim(ag_con.retag, kind)
    ag_con.retag = shim
    block = {"protocol": PROTOCOL, "kind": kind, "wrapper_sha256": sha(__file__), "ag_con_sha256": sha(AG_CON),
             "server_area": AREA, "driver": LABEL if kind == "a8k" else "table",
             "width": "learner, cut final and every other call of this side at 8 (as in the stored series)"}

    class LearnDriverC4(ag_con.LearnDriverAG):
        def __init__(self, a, lc, label, width, driver):
            super().__init__(a, lc, label, width, driver)
            if kind == "a8k" and driver != DRIVER_OVERRIDE["jalr"]:
                raise SystemExit(f"c4_con.py: learner driver {driver!r}; a8k runs jalr driven by rd")
            self.record["stage_3"] = dict(block, arm="M3 learner", target=driver)
            if kind == "a8k":
                self.record["driver"] = LABEL
    ag_con.LearnDriverAG = LearnDriverC4                            # bind() assigns rp_con.LearnDriver = LearnDriverAG
    ag_con.bind()
    ag_con.retag = shim.real
    rp.GT = GT[kind]                                                # the BH cell this M3 side reads
    rp.STAGE = STAGE3                                               # learner peer stage-3/client (1b2a138)
    if (rp.CON, rp.M2C, rp.AREA, rp.PROTOCOL, rp.FINALS_M2C) != (STAGE3 / "con", STAGE3 / "m2c", AREA, PROTOCOL,
                                                                  AREA + "/finals-m2c"):
        raise SystemExit("c4_con.py: binding did not take")
    probe = next(iter((c, d) for (c, d), k in UNITS.items() if k == kind))
    if rp.LearnDriver is not LearnDriverC4 or rp.cell_id("BC", probe[0], 8, probe[1]) != ids(*probe)["learner"]:
        raise SystemExit("c4_con.py: stage-3 ids / learner record did not take")
    rp.rebind()
    if kind == "a8k" and rp.fwl.CASES.get("jalr") != "rd":
        raise SystemExit("c4_con.py: driver override did not reach fwl.CASES")

    class Waiter2C4(ag_con.Waiter2AG):
        def wait_and_launch(self, rec):
            try:
                return super().wait_and_launch(rec)
            finally:
                rec["helpers_passed"] = aj.helpers_passed(rec)
                rec["stage_3"] = dict(block, arm="M3 final", aj_con_sha256=sha(AJ_CON))
                if kind == "a8k":
                    rec["driver"] = LABEL

    def m2c(case, draw, host, allow_same_host=False):
        rp.rebind()
        rp.fwl.fwpin.require()
        if None in {rp.sha(x) for x in rp.STAGED.values()}:
            raise SystemExit("staged tool missing")
        return Waiter2C4(case, draw, host, allow_same_host).run()
    ag_con.m2c = m2c
    STATE.update(kind=kind, retag_calls=shim.calls)
    return ag_con


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    kind = "a8q"
    if "--case" in argv[:-1]:
        c = argv[argv.index("--case") + 1]
        d = argv[argv.index("--draw") + 1] if "--draw" in argv[:-1] else None
        if d is not None and (c, int(d) if d.isdigit() else d) not in UNITS:
            print(json.dumps({"refused": [f"({c}, {d}) is not a stage-3 unit {sorted(UNITS)}"]}, indent=1))
            return 2
        kind = "a8k" if c == "jalr" else "a8q"
    ag_con = load(kind)
    return ag_con.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
