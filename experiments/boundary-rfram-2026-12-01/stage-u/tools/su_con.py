#!/usr/bin/env python3
"""Stage U M2-con arm for the NEW cases (andi, sb, slt), draws 1..2: stage-p/tools/rp_con.py (learner, final-check,
audit, stage, plan-check, preflight) and stage-p/tools/rp_m2c2.py (the v2 real-time waiter) imported UNCHANGED (sha256
checked), in the rp_d4.py pattern. In this process only:

  case table  ri_local.DRIVER (the module rp_con imports) gains andi -> rd, sb -> pc, slt -> rd (ru_local.widen);
  ids         rp-c- -> ru-c- (cell_id), rp-g- -> ru-g- (global_paths), rp-m2c- -> ru-m2c- (Waiter.__init__,
              final_check, audit), rp-c- -> ru-c- (plan_check's expected id): each re-compiled from its own source
              with exactly those literals replaced (retag.py; counts checked); everything else in them is unchanged;
  areas       local: rp_con.CON -> stage-u/con, M2C -> stage-u/m2c, GT -> stage-u/tools-global (the su_g.py roster
              and roots); server: AREA (and PIN["area"]) -> artifacts/boundary-rfram-20261201/stage-u/con
              ({cells, finals-m2c, imports, tools}); FINALS_M2C follows; DRAWS -> (1, 2); PROTOCOL -> Stage U;
  records     the learner record gets a `stage_u` block (LearnDriver subclass); the m2c record directory gets
              stage-u.json (wrapper / rp_con / rp_m2c2 / retag sha256, case table) beside the v2 waiter.json.
Unchanged by reference: learner = the stock BC contract loop through ri_local (pin 1b2a138, worktree
rfram-stagem-1b2a138, client stage-p/client, 1800/1300/25, 8 jobs, turn cap 2, no final), lfs_l.py cut final at 8
with the full remaining clock, imports rule, alignment, credit, audit and rl_attrib.

  python3 -B su_con.py stage       --host eda-N
  python3 -B su_con.py plan-check  --case andi
  python3 -B su_con.py preflight   --case andi --draw 1 --host eda-N
  python3 -B su_con.py learn       --case andi --draw 1 --host eda-N
  python3 -B su_con.py m2c         --case andi --draw 1 --host eda-M [--allow-same-host]   (v2 waiter)
  python3 -B su_con.py final-check --case andi --draw 1
  python3 -B su_con.py audit       --case andi --draw 1 [--host eda-N]
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parent                            # stage-u/tools
STAGE = TOOLS.parent
P_TOOLS = STAGE.parent / "stage-p" / "tools"
sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOLS))
sys.path.insert(1, str(P_TOOLS))
import retag  # noqa: E402
import ru_local  # noqa: E402  (its widen(): the one case-table definition shared with BC / M1R)
import rp_con  # noqa: E402
import rp_m2c2  # noqa: E402

RP_CON_SHA = "f05fcabe"            # sha256 prefixes (unchanged shas); full values below
RP_M2C2_SHA = "895913c5"
AREA = "artifacts/boundary-rfram-20261201/stage-u/con"
PROTOCOL = "boundary-rfram-2026-12-01/stage-u/PROTOCOL.md"
NEW = tuple(ru_local.NEW)
DRAWS = (1, 2)
BOUND = {}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class LearnDriverU(rp_con.LearnDriver):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        self.record["stage_u"] = {"protocol": PROTOCOL, "arm": "M2-con learner (real time)",
                                  "wrapper_sha256": sha(__file__), "rp_con_sha256": sha(rp_con.__file__),
                                  "server_area": AREA, "case_table_added": dict(ru_local.NEW),
                                  "note": "record.stage_m is rp_con's own block (its 'stage' field reads P)"}


class Waiter2U(rp_m2c2.Waiter2):
    def log(self, **row):
        if row.get("event") == "claimed":
            with (self.rec_dir / "stage-u.json").open("x") as f:
                f.write(json.dumps({"protocol": PROTOCOL, "wrapper_sha256": sha(__file__),
                                    "rp_con_sha256": sha(rp_con.__file__), "rp_m2c2_sha256": sha(rp_m2c2.__file__),
                                    "retag_sha256": sha(TOOLS / "retag.py"), "server_area": AREA,
                                    "case_table_added": dict(ru_local.NEW)}, indent=1, sort_keys=True) + "\n")
        super().log(**row)


def bind():
    if BOUND:
        return
    if not (sha(rp_con.__file__).startswith(RP_CON_SHA) and sha(rp_m2c2.__file__).startswith(RP_M2C2_SHA)):
        raise SystemExit("rp_con.py / rp_m2c2.py are not the audited Stage P bytes")
    ru_local.widen()
    rp_con.CON, rp_con.M2C, rp_con.GT = STAGE / "con", STAGE / "m2c", STAGE / "tools-global"
    rp_con.AREA = AREA
    rp_con.PIN = dict(rp_con.PIN, area=AREA)
    rp_con.FINALS_M2C = AREA + "/finals-m2c"
    rp_con.DRAWS = DRAWS
    rp_con.PROTOCOL = PROTOCOL
    rp_con.LearnDriver = LearnDriverU
    rp_con.cell_id = retag.retag(rp_con.cell_id, [('rp-c-', 'ru-c-', 2)])
    rp_con.global_paths = retag.retag(rp_con.global_paths, [('f"rp-g-', 'f"ru-g-', 1)])
    rp_con.final_check = retag.retag(rp_con.final_check, [('f"rp-m2c-', 'f"ru-m2c-', 2)])
    rp_con.audit = retag.retag(rp_con.audit, [('f"rp-m2c-', 'f"ru-m2c-', 1)])
    rp_con.plan_check = retag.retag(rp_con.plan_check, [('f"rp-c-', 'f"ru-c-', 1)])
    rp_con.Waiter.__init__ = retag.retag(rp_con.Waiter.__init__, [('f"rp-m2c-', 'f"ru-m2c-', 1)])
    BOUND["ok"] = True


def m2c(case, draw, host, allow_same_host=False):
    rp_con.rebind()
    rp_con.fwl.fwpin.require()
    if None in {rp_con.sha(p) for p in rp_con.STAGED.values()}:
        raise SystemExit("staged tool missing")
    return Waiter2U(case, draw, host, allow_same_host).run()


def main(argv=None):
    bind()
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stage")
    s.add_argument("--host", required=True)
    for name in ("plan-check", "preflight", "learn", "m2c", "final-check", "audit"):
        s = sub.add_parser(name)
        s.add_argument("--case", required=True, choices=sorted(NEW))
        if name != "plan-check":
            s.add_argument("--draw", type=int, required=True, choices=DRAWS)
        if name in ("preflight", "learn", "m2c"):
            s.add_argument("--host", required=True)
        if name == "audit":
            s.add_argument("--host", default="eda-2", help="any host (shared storage); zero Jasper")
        if name == "m2c":
            s.add_argument("--allow-same-host", action="store_true")
    a = p.parse_args(argv)
    if a.cmd == "stage":
        rp_con.rebind()
        out = rp_con.stage(a.host)
    elif a.cmd == "plan-check":
        out = rp_con.plan_check(a.case)
    elif a.cmd == "preflight":
        out = rp_con.preflight(a.case, a.host, a.draw)
    elif a.cmd == "learn":
        out = rp_con.learn(a.case, a.host, a.draw)
    elif a.cmd == "m2c":
        out = m2c(a.case, a.draw, a.host, a.allow_same_host)
    elif a.cmd == "final-check":
        out = rp_con.final_check(a.case, a.draw)
    else:
        out = rp_con.audit(a.case, a.draw, a.host)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    if a.cmd in ("learn", "m2c"):
        return 3 if out.get("refused") else 0
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
