#!/usr/bin/env python3
"""All-8 rerun, stage 1 (RQ1): the M3 side of a unit (learner a8-c-<case>-<d> and cut final a8-m2c-<case>-<d>), nine
cases, draws 21..23. The Stage AE M3 side (stage-ae/tools/ae_con.py over Stage P rp_con.py + rp_m2c2.py, Stage U
ru_local.widen, Stage I ri_local) WITHOUT the two Stage AE additions that RQ1 does not use (the rf_ram_if re-proof and
third final). The older tools run as byte copies in stage-1/m/ (pinned in stage-1/tools/pins.json). Already at 8 in
Stage AE and unchanged here: the learner (stock BC contract loop, pin 1b2a138, job --engine-jobs 8, 1800/1300/25,
turn cap 2, no final), the v2 real-time waiter, and the lfs_l.py cut final (--jobs 8, full remaining clock).

In this process only:
  ids       rp-c- -> a8-c- (cell_id, default draw 1 -> 21), rp-g- -> a8-g- (global_paths), rp-m2c- -> a8-m2c-
            (Waiter.__init__, final_check, audit), plan_check's rp-c-<case>-1 -> a8-c-<case>-21 (retag.py, counts
            checked)
  areas     local stage-1/{con, m2c, tools-global}; learner peer stage-1/client (clean clone of 1b2a138); server
            artifacts/all8-rerun-20261207/stage-1/con/{cells, finals-m2c, imports, tools}
  M3 cut final in every cell (the two cases the Stage AE tool skipped for a tool reason):
    no helper    when the BH final's request lists no direct_global certificate, the cut final runs with the learned
                 contracts and NO imported helper (lfs_l.py without --imports-spec; the imports record says so).
                 Stage AE raised a driver error instead (ae-m2c-sw-5).  [--no-helper-final run|skip, default run]
    load guard   when the final host is at or above 0.35 x cores, the other hosts (not the BH final's host) are
                 probed and the least-loaded one under the guard is used (files made visible there first). If none
                 is under the guard: refused as before (--load-fallback refuse, default) or launched on the
                 least-loaded host with the load recorded (--load-fallback launch).
            Both are rule decisions of the protocol (PROTOCOL.md, validity); every record says which path was taken.

  python3 -B a8_con.py stage       --host eda-N
  python3 -B a8_con.py plan-check  --case add
  python3 -B a8_con.py preflight   --case add --draw 21 --host eda-N
  python3 -B a8_con.py learn       --case add --draw 21 --host eda-N          (model calls: the BC contract learner)
  python3 -B a8_con.py m2c         --case add --draw 21 --host eda-M [--allow-same-host]
                                   [--no-helper-final run|skip] [--load-fallback refuse|launch]     (no model)
  python3 -B a8_con.py final-check --case add --draw 21
  python3 -B a8_con.py audit       --case add --draw 21 [--host eda-N]      (rp_con audit + the all-8 width audit)
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parent                            # stage-1/tools
sys.path.insert(0, str(TOOLS))
import a8guard  # noqa: E402
a8guard.install()

STAGE1 = TOOLS.parent
M = STAGE1 / "m"
L = M / "boundary-rfram-2026-12-01"
sys.dont_write_bytecode = True
sys.path.insert(1, str(L / "stage-u" / "tools"))
sys.path.insert(2, str(L / "stage-p" / "tools"))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


_pins = json.loads((TOOLS / "pins.json").read_text())["mirror"]
_bad = [n for n, v in _pins.items() if sha(M / n) != v]
if _bad:
    raise SystemExit(f"a8_con.py refused: mirrored files differ from pins.json: {_bad}")
import retag  # noqa: E402
import ru_local  # noqa: E402
import rp_con  # noqa: E402
import rp_m2c2  # noqa: E402
import a8_audit  # noqa: E402

AREA = "artifacts/all8-rerun-20261207/stage-1/con"
PROTOCOL = "all8-rerun-2026-12-07/stage-1/PROTOCOL.md"
CASES = ("add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt")
DRAWS = (21, 22, 23, 24)   # 21 void (tool fault, December 7); RQ1 uses 22, 23, 24
HOSTS = ("eda-1", "eda-2", "eda-3", "eda-4")
OPTIONS = {"no_helper_final": "run", "load_fallback": "refuse"}
BOUND = {}

NO_HELPER = [
    ('        if not spec["certificates"]:\n'
     '            raise RuntimeError("the BH final\'s request lists no direct_global certificate")\n'
     '        verified = verify_remote(spec, self.host, self.remote)\n',
     '        if not spec["certificates"]:\n'
     '            if A8_OPTIONS["no_helper_final"] != "run":\n'
     '                raise RuntimeError("the BH final\'s request lists no direct_global certificate")\n'
     '            verified = {"imported": [], "refused": None, "not_imported": None,\n'
     '                        "source": "none: the BH final certified no direct_global helper (all-8 M3 rule)"}\n'
     '        else:\n'
     '            verified = verify_remote(spec, self.host, self.remote)\n', 1),
    ('        if verified.get("refused") or not verified.get("imported"):\n',
     '        if verified.get("refused") or (spec["certificates"] and not verified.get("imported")):\n', 1),
    ('        up = self.remote(self.host, f"mkdir -p',
     '        up = {"returncode": 0} if not spec["certificates"] else self.remote(self.host, f"mkdir -p', 1),
    ('f"--imports-spec {q(imports)} --offset {offset!r}")',
     '+ (f"--imports-spec {q(imports)} " if spec["certificates"] else "") + f"--offset {offset!r}")', 1),
    ('"dispatch_utc": utc_now(), "imports_spec": imports,',
     '"dispatch_utc": utc_now(), "imports_spec": imports if spec["certificates"] else None,', 1),
]


def ids(case, draw):
    return {"global": f"a8-g-{case}-{draw}", "learner": f"a8-c-{case}-{draw}", "m2c": f"a8-m2c-{case}-{draw}"}


class LearnDriverA8(rp_con.LearnDriver):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        self.record["stage_all8"] = {"protocol": PROTOCOL, "arm": "M3 learner (real time), all-8 stage 1",
                                     "wrapper_sha256": sha(__file__), "rp_con_sha256": sha(rp_con.__file__),
                                     "server_area": AREA, "case_table_added": dict(ru_local.NEW),
                                     "note": "record.stage_m is rp_con's own block (its 'stage' field reads P)"}


class WaiterA8(rp_m2c2.Waiter2):
    """The v2 waiter (unchanged) with the two M3 final rules of this stage (module text)."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.final_dir_seen, self.load_rows = None, []

    def log(self, **row):
        if row.get("event") == "F_seen":
            self.final_dir_seen = row.get("final_dir")
        if row.get("event") == "claimed":
            with (self.rec_dir / "stage-all8.json").open("x") as f:
                f.write(json.dumps({"protocol": PROTOCOL, "wrapper_sha256": sha(__file__),
                                    "rp_con_sha256": sha(rp_con.__file__), "rp_m2c2_sha256": sha(rp_m2c2.__file__),
                                    "server_area": AREA, "options": dict(OPTIONS), "ids": ids(self.case, self.draw)},
                                   indent=1, sort_keys=True) + "\n")
        super().log(**row)

    def remote_load(self):
        probe = rp_con.load_probe(self.host, self._remote)
        self.load_rows.append(dict(probe, host=self.host))
        if not probe["problems"]:
            return probe
        bh = self.bh_host()
        others = []
        for h in HOSTS:
            if h == self.host or (h == bh and not self.allow_same):
                continue
            p = rp_con.load_probe(h, self._remote)
            self.load_rows.append(dict(p, host=h))
            others.append((p["load1"] / max(p["cpus"], 1), h, p))
        ok = sorted(x for x in others if not x[2]["problems"])
        pick = ok[0] if ok else (min(others) if others and OPTIONS["load_fallback"] == "launch" else None)
        if pick is None:
            self.log(event="load_guard", rows=self.load_rows, switched=None)
            return probe                                            # refused below, exactly as before
        _, host, p = pick
        if self.final_dir_seen:
            vis = self._remote(host, rp_m2c2.visible_cmd(self.server_cell, self.final_dir_seen),
                               timeout=rp_m2c2.VISIBLE_WINDOW + 120)
            parts = (vis.get("stdout") or "").split()
            if not parts or parts[0] != "@@visible":
                self.log(event="load_guard", rows=self.load_rows, switched=None, visible=False)
                return probe
        self.log(event="load_guard", rows=self.load_rows, switched={"from": self.host, "to": host},
                 fallback=bool(p["problems"]))
        self.host = host
        return dict(p, switched_from=self.load_rows[0]["host"], rows=self.load_rows,
                    problems=[], over_guard_launched=list(p["problems"]))


def bind():
    if BOUND:
        return
    ru_local.widen()
    rp_con.STAGE = STAGE1                                           # learner peer: stage-1/client (1b2a138)
    rp_con.CON, rp_con.M2C, rp_con.GT = STAGE1 / "con", STAGE1 / "m2c", STAGE1 / "tools-global"
    rp_con.AREA = AREA
    rp_con.PIN = dict(rp_con.PIN, area=AREA)
    rp_con.FINALS_M2C = AREA + "/finals-m2c"
    rp_con.DRAWS = DRAWS
    rp_con.PROTOCOL = PROTOCOL
    rp_con.LearnDriver = LearnDriverA8
    rp_con.A8_OPTIONS = OPTIONS
    rp_con.cell_id = retag.retag(rp_con.cell_id, [('rp-c-', 'a8-c-', 2), ('draw=1):', 'draw=21):', 1)])
    rp_con.global_paths = retag.retag(rp_con.global_paths, [('f"rp-g-', 'f"a8-g-', 1)])
    rp_con.final_check = retag.retag(rp_con.final_check, [('f"rp-m2c-', 'f"a8-m2c-', 2)])
    rp_con.audit = retag.retag(rp_con.audit, [('f"rp-m2c-', 'f"a8-m2c-', 1)])
    rp_con.plan_check = retag.retag(rp_con.plan_check, [('f"rp-c-{case}-1"', 'f"a8-c-{case}-21"', 1)])
    rp_con.Waiter.__init__ = retag.retag(rp_con.Waiter.__init__, [('f"rp-m2c-', 'f"a8-m2c-', 1)])
    # NO_HELPER is written at the method's file indentation; retag sees the dedented source (4 spaces less)
    dedent = [("\n".join(x[4:] if x.startswith("    ") else x for x in a.split("\n")),
               "\n".join(x[4:] if x.startswith("    ") else x for x in b.split("\n")), n) for a, b, n in NO_HELPER]
    rp_con.Waiter.wait_and_launch = retag.retag(rp_con.Waiter.wait_and_launch, dedent)
    if set(rp_con.ri.DRIVER) != set(CASES):
        raise SystemExit(f"case table {sorted(rp_con.ri.DRIVER)} is not the nine cases")
    BOUND["ok"] = True


def m2c(case, draw, host, allow_same_host=False):
    rp_con.rebind()
    rp_con.fwl.fwpin.require()
    if None in {rp_con.sha(p) for p in rp_con.STAGED.values()}:
        raise SystemExit("staged tool missing")
    return WaiterA8(case, draw, host, allow_same_host).run()


def audit(case, draw, host):
    out = rp_con.audit(case, draw, host)
    i = ids(case, draw)
    ws = rp_con.fwl.WS
    dirs = [f"{ws}/{AREA}/cells/{i['learner']}"]
    rec = rp_con.read_json(STAGE1 / "m2c" / "cells" / i["m2c"] / "m2c.json") or {}
    out_dir = (rec.get("final") or {}).get("out_dir")
    if out_dir:
        dirs.append(out_dir)
    width = a8_audit.audit(dirs, host)
    out["all8_width_audit"] = {k: width.get(k) for k in ("ok", "counts", "problems", "audited")}
    out["ok"] = bool(out.get("ok")) and bool(width.get("ok"))
    return out


def main(argv=None):
    bind()
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stage")
    s.add_argument("--host", required=True)
    for name in ("plan-check", "preflight", "learn", "m2c", "final-check", "audit"):
        s = sub.add_parser(name)
        s.add_argument("--case", required=True, choices=sorted(CASES))
        if name != "plan-check":
            s.add_argument("--draw", type=int, required=True, choices=DRAWS)
        if name in ("preflight", "learn", "m2c"):
            s.add_argument("--host", required=True)
        if name == "audit":
            s.add_argument("--host", default="eda-2", help="any host (shared storage); zero Jasper")
        if name == "m2c":
            s.add_argument("--allow-same-host", action="store_true")
            s.add_argument("--no-helper-final", choices=("run", "skip"), default="run")
            s.add_argument("--load-fallback", choices=("refuse", "launch"), default="refuse")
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
        OPTIONS.update(no_helper_final=a.no_helper_final, load_fallback=a.load_fallback)
        out = m2c(a.case, a.draw, a.host, a.allow_same_host)
    elif a.cmd == "final-check":
        out = rp_con.final_check(a.case, a.draw)
    else:
        out = audit(a.case, a.draw, a.host)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    if a.cmd in ("learn", "m2c"):
        return 3 if out.get("refused") else 0
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
