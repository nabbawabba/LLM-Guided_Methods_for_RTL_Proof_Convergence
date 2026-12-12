#!/usr/bin/env python3
"""All-8 stage 1 global cell with the registered driving rule (PROTOCOL.md, rule decision 3), for RD-pinned roots.

  python3 -B a8_gd.py {check|preflight|run} --root slt-<d> [--host H]

Same cell as a8_g.py (imported unchanged: same mirror, pins, server entries, widths, area and roster), with two
changes, both on top of a8_g.A8Cell and only in this process:
  start   the job is started WITHOUT --driving-property, so the native driving order is the stock (rd, pc): RD drives
          while it is pending; PC can drive only when RD is not pending. --engine-jobs 8 is added and checked as in
          a8_g; the job record must carry no driving pin.
  P0      after P0 the fresh-companion switch decision (cf_cell.CFCell.decide, unchanged) is applied ONCE: if RD (the
          pin) is proved in P0 and PC is pending, the cell's target becomes PC and <cell>/target-switch.json is
          written (noclobber); the server tools already honour it (lcgc / bgfc switch-aware pin readers). At the retry
          the a8_g behaviour is kept (no switch), so after P0 only RD-pinned behaviour remains: a child batch runs
          only while the cell's target is pending, exactly as with the pinned job.
Outcomes: RD pending in P0 -> RD drives (as pinned). RD proved, PC pending -> PC drives. Both proved -> the cell ends
at P0 (natural_completion_p0) with both P0 observations credited. The cell record carries all8.driving_rule
{pin, job_pin, p0, drove, why}.
Only RD-pinned cases: a PC-pinned job cannot fall back to RD through the stock order (it is RD first), so this tool
refuses any root whose pin is not RD. Audit and report use a8_g.py unchanged.
"""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import a8_g  # noqa: E402  (installs the guard, checks the mirror pins, loads su_g; no launch on import)

su_g, sp = a8_g.su_g, a8_g.sp
WIDTH = a8_g.WIDTH
RULE = ("pinned target kept; if the pinned target is proved in P0 and the other is pending, the other drives "
        "(PROTOCOL.md rule decision 3)")
ROOTS = tuple(r for r in a8_g.ROOT_NAMES if r.split("-")[0] in ("add", "xori", "srai", "andi", "slt"))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def why_of(outcomes, pin, drove):
    other = "pc" if pin == "rd" else "rd"
    o_pin, o_other = outcomes.get(pin), outcomes.get(other)
    if drove != pin:
        return f"{pin} {o_pin} in P0 and {other} {o_other}: {other} drives (rule)"
    if o_pin == "pending":
        return f"{pin} pending in P0: {pin} drives (pin)"
    if "pending" not in outcomes.values():
        return f"no target pending in P0 ({pin} {o_pin}, {other} {o_other}): no learning"
    return f"{pin} {o_pin} and {other} {o_other} in P0: no switch"


def a8d_class(portable, PSCell):
    A8Cell = a8_g.a8_class(portable, PSCell)
    b2, cf, lc = portable.b2, portable.cf, portable.lc

    class A8DCell(A8Cell):
        def __init__(self, args, case, cfg, out):
            super().__init__(args, case, cfg, out)
            if self.target != "rd":
                raise SystemExit(f"a8_gd.py: the driving rule tool takes RD-pinned roots only, not {self.target}")
            self.record["all8"]["driving_rule"] = {"rule": RULE, "pin": self.target, "job_pin": None, "p0": None,
                                                   "drove": None, "why": None, "tool_sha256": sha(__file__)}
            self.record["role_study"]["source"]["driving"] = "unpinned job, stock order (rd, pc): a8_gd.py driving rule"
            self.record["companion"]["switch_rule"] = ("unpinned job (stock rd, pc); one switch rd->pc at P0 only "
                                                       "when rd is proved and pc pending; no switch at the retry")

        def stage(self, label, module, args, timeout, stage_dir=None):
            if label != "start":
                return super().stage(label, module, args, timeout, stage_dir)
            args = [str(a) for a in args]
            if "--engine-jobs" in args or "--driving-property" in args:
                raise lc.CellStop("width_binding", label=label, args=args)
            # SICell and PSCell add nothing at start; PortableCell would add the pin. Go straight to B2Cell (as
            # the fresh-companion CFCell does for its stock order), with the all-8 job width.
            out = b2.B2Cell.stage(self, label, module, args + ["--engine-jobs", str(WIDTH)], timeout, stage_dir)
            job = out if isinstance(out, dict) else {}
            self.record["all8"]["job"] = {"engine_jobs": job.get("engine_jobs"),
                                          "driving_property": job.get("driving_property")}
            self.record["all8"]["driving_rule"]["job_pin"] = job.get("driving_property")
            if job.get("engine_jobs") != WIDTH:
                raise lc.CellStop("width_binding", label=label, job_width=job.get("engine_jobs"), expected=WIDTH)
            if "driving_property" in job:
                raise lc.CellStop("driving_binding", label=label, job_pin=job.get("driving_property"))
            self.save()
            return out

        def decide(self, at, outcomes):
            if at != "p0":
                return super().decide(at, outcomes)        # PortableCell: keep, recorded
            cf.CFCell.decide(self, at, outcomes)           # the unchanged one-switch rule (lead proved, other pending)
            row = self.record["all8"]["driving_rule"]
            row.update(p0=dict(outcomes), drove=self.target, why=why_of(outcomes, row["pin"], self.target))
            self.save()

    return A8DCell


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("check", "preflight", "run"):
        raise SystemExit(__doc__)
    p = su_g.problems()
    if p:
        print(json.dumps({"refused": p}, indent=1))
        return 2
    root = argv[argv.index("--root") + 1] if "--root" in argv[:-1] else None
    if root not in ROOTS:
        print(json.dumps({"refused": [f"--root must be one of {list(ROOTS)}"]}, indent=1))
        return 2
    a8_g.bind_a8()
    sp.si_class = a8d_class
    rc = sp.main(argv)
    if su_g.STATE and argv[0] in ("check", "preflight"):
        a8_g.marker(root)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
