#!/usr/bin/env python3
"""Stage AG M3 side (the concurrently learned rf_ram contract, cut final) for add / sw / xori / bge, draws 6 and 7.
stage-p/tools/rp_con.py and rp_m2c2.py are imported UNCHANGED (sha256 pinned in stage-ag/tools/pins.json), in the
stage-u su_con.py / stage-ae ae_con.py pattern. In this process only:

  ids       rp-c- -> ag-c- (cell_id; its default draw 1 -> 6), rp-g- -> ag-g- (global_paths), rp-m2c- -> ag-m2c-
            (Waiter.__init__, final_check, audit), plan_check's expected rp-c-<case>-1 -> ag-c-<case>-6 (retag.py,
            counts checked);
  areas     local stage-ag/{con, m2c, tools-global}; server artifacts/boundary-rfram-20261201/stage-ag/con/{cells,
            finals-m2c, imports, tools}; DRAWS -> (6, 7); PROTOCOL -> Stage AG;
  records   learner record `stage_ag` block; the m2c record directory gets stage-ag.json beside waiter.json.
Unchanged by reference: learner = the stock BC contract loop through ri_local (pin 1b2a138, 1800/1300/25, 8 jobs,
turn cap 2, no final); the v2 real-time waiter (poll on the BH host); lfs_l.py cut final at 8 with the full
remaining clock; imports rule; alignment; credit; audit; rl_attrib.

Two fixes in the waiter (Waiter2AG), both observed in Stage AE:
  zero helpers   (ae-m2c-sw-5: "the BH final's request lists no direct_global certificate"). When the BH final's
                 request lists no direct_global certificate, the M3 final still runs: lfs_l.py cut with the learned
                 contract and NO --imports-spec (lfs_l.py refuses an imports spec without an imported helper; without
                 one it is the Stage I cut final exactly), --offset recorded on the command line. rp_con's
                 wait_and_launch is re-compiled from its own source with exactly its one `raise RuntimeError(...)`
                 for that case replaced by `return self.contract_only_final(...)`. The record says
                 imports.contract_only = true. The audit accepts exactly one problem for such a record, "the final
                 tool's --offset is not the recorded offset" (lfs_l.py writes the offset only in its imports block),
                 after checking the recorded command carries --offset <offset> and no --imports-spec.
  load guard     (ae-m2c-andi-5: "host load 34.39 >= 0.35 x 96", the final was dropped). If the dispatch-time load
                 probe of the M3 host fails, the waiter probes every other eda host except the BH final's host and
                 switches to the least-loaded one that passes (after confirming the final's files are visible there,
                 rp_m2c2.visible_cmd); if none passes it waits 15 s and probes again, at most 120 s in all (the case
                 clock keeps running: the offset is taken after the probe, as before). Every probe and switch is in
                 wait.jsonl and in the record's `load_guard`; `host` stays the claimed host, `final_host` is the host
                 that ran the final. Only when nothing passes within 120 s is the final refused, as before.

  python3 -B ag_con.py stage       --host eda-N
  python3 -B ag_con.py plan-check  --case add
  python3 -B ag_con.py preflight   --case add --draw 6 --host eda-N
  python3 -B ag_con.py learn       --case add --draw 6 --host eda-N          (MODEL CALLS: the BC contract learner)
  python3 -B ag_con.py m2c         --case add --draw 6 --host eda-M [--allow-same-host]   (no model; the M3 final)
  python3 -B ag_con.py final-check --case add --draw 6
  python3 -B ag_con.py audit       --case add --draw 6 [--host eda-N]
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shlex
import sys
import time

TOOLS = Path(__file__).resolve().parent                            # stage-ag/tools
STAGE = TOOLS.parent
L = STAGE.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOLS))
sys.path.insert(1, str(L / "stage-u" / "tools"))
sys.path.insert(2, str(L / "stage-p" / "tools"))
PINNED = ("stage-p/tools/rp_con.py", "stage-p/tools/rp_m2c2.py", "stage-u/tools/retag.py", "stage-i/tools/ri_local.py")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pin_problems(names=PINNED):
    pins = json.loads((TOOLS / "pins.json").read_text())
    return [f"{n}: sha256 {sha(L / n)[:16]} != pinned {pins.get(n, '')[:16]}" for n in names if sha(L / n) != pins.get(n)]


_p = pin_problems()
if _p:
    raise SystemExit(f"ag_con.py refused: {_p}")
import retag  # noqa: E402
import rp_con  # noqa: E402
import rp_m2c2  # noqa: E402

AREA = "artifacts/boundary-rfram-20261201/stage-ag/con"
PROTOCOL = "boundary-rfram-2026-12-01/stage-ag/PROTOCOL-DRAFT.md"
CASES = ("add", "sw", "xori", "bge")
DRAWS = (6, 7)
HOSTS = ("eda-1", "eda-2", "eda-3", "eda-4")
LOAD_WAIT, LOAD_STEP = 120.0, 15.0
OFFSET_PROBLEM = "the final tool's --offset is not the recorded offset"
RAISE = '        raise RuntimeError("the BH final\'s request lists no direct_global certificate")\n'
HOOK = ('        return self.contract_only_final(rec, spec, req, final_dir, F_seen, al, learned, prefix, cell, '
        'lp, probe)\n')
BOUND = {}


def ids(case, draw):
    return {"global": f"ag-g-{case}-{draw}", "learner": f"ag-c-{case}-{draw}", "m2c": f"ag-m2c-{case}-{draw}"}


class LearnDriverAG(rp_con.LearnDriver):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        self.record["stage_ag"] = {"protocol": PROTOCOL, "arm": "M3 learner (real time; the stock BC contract loop)",
                                   "wrapper_sha256": sha(__file__), "rp_con_sha256": sha(rp_con.__file__),
                                   "server_area": AREA, "draws": list(DRAWS),
                                   "note": "record.stage_m is rp_con's own block (its 'stage' field reads P)"}


class Waiter2AG(rp_m2c2.Waiter2):
    """The v2 waiter with the two Stage AG fixes (module docstring); everything else is rp_con / rp_m2c2."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.final_dir_seen, self.claimed_host = None, self.host
        self.guard = {"probes": [], "switched_to": None, "waited_seconds": 0.0}

    def log(self, **row):
        if row.get("event") == "claimed":
            with (self.rec_dir / "stage-ag.json").open("x") as f:
                f.write(json.dumps({"protocol": PROTOCOL, "wrapper_sha256": sha(__file__),
                                    "rp_con_sha256": sha(rp_con.__file__), "rp_m2c2_sha256": sha(rp_m2c2.__file__),
                                    "retag_sha256": sha(L / "stage-u" / "tools" / "retag.py"), "server_area": AREA,
                                    "ids": ids(self.case, self.draw),
                                    "fixes": ["contract-only M3 final when no helper is certified",
                                              "load guard: another host or a bounded wait instead of a dropped final"]},
                                   indent=1, sort_keys=True) + "\n")
        if row.get("event") == "F_seen":
            self.final_dir_seen = row.get("final_dir")
        super().log(**row)

    def wait_and_launch(self, rec):
        rec["load_guard"] = self.guard
        try:
            return WAIT_AND_LAUNCH(self, rec)
        finally:
            rec["final_host"] = self.host if (rec.get("final") or {}).get("launched") else None

    # --- fix 2: the load guard --------------------------------------------------------------------------------
    def remote_load(self):
        start, others = self.clock(), [h for h in HOSTS if h not in (self.claimed_host, self.bh_host())]
        while True:
            probe = rp_con.load_probe(self.host, self._remote)
            self.guard["probes"].append(dict(probe, host=self.host, t=self.clock() - start))
            if not probe["problems"]:
                self.guard["waited_seconds"] = self.clock() - start
                return probe
            alt = []
            for h in [x for x in others if x != self.host]:
                p = rp_con.load_probe(h, self._remote)
                self.guard["probes"].append(dict(p, host=h, t=self.clock() - start))
                if not p["problems"]:
                    alt.append((p["load1"] / p["cpus"], h, p))
            for _, h, p in sorted(alt):
                if self.visible_on(h):
                    self.log(event="host_switch", old=self.host, new=h, load=p, after=self.clock() - start)
                    self.guard["switched_to"] = h
                    self.host = h
                    self.guard["waited_seconds"] = self.clock() - start
                    return p
            if self.clock() - start + LOAD_STEP > LOAD_WAIT:
                self.log(event="load_guard_exhausted", probes=len(self.guard["probes"]))
                self.guard["waited_seconds"] = self.clock() - start
                return probe
            self.log(event="load_wait", host=self.host, load=probe.get("load1"), step=LOAD_STEP)
            self.sleep(LOAD_STEP)

    def visible_on(self, host):
        if not self.final_dir_seen:
            return False
        out = self._remote(host, rp_m2c2.visible_cmd(self.server_cell, self.final_dir_seen),
                           timeout=rp_m2c2.VISIBLE_WINDOW + 120)
        parts = (out.get("stdout") or "").split()
        ok = bool(parts) and parts[0] == "@@visible"
        self.log(event="final_host_visible", host=host, visible=ok)
        return ok

    # --- fix 1: zero certified helpers ---------------------------------------------------------------------------
    def areas(self):
        """(learner cell area, finals area): rp_con's, as the stock command uses them (the rehearsal overrides)."""
        return rp_con.AREA + "/cells", rp_con.FINALS_M2C

    def contract_only_final(self, rec, spec, req, final_dir, F_seen, al, learned, prefix, cell, lp, probe):
        q, fwl, ri = shlex.quote, rp_con.fwl, rp_con.ri
        rec["imports"] = {"verified": [], "refused": [], "contract_only": True, "spec": spec,
                          "not_imported": [{k: c.get(k) for k in ("assume", "candidate_id", "kind")}
                                           for c in req.get("certificates") or [] if c.get("kind") != "direct_global"],
                          "note": "the BH final's request lists no direct_global certificate: the M3 final runs with "
                                  "the learned contract only (no --imports-spec)"}
        wt = f"{fwl.WS}/{rp_con.PIN['worktree']}"
        limit, offset = al["limit"], al["offset"]
        cells, finals = self.areas()
        cmd = (f"cd {q(wt)} && source {q(fwl.WS + '/cadencerc')} >/dev/null 2>&1 && PYTHONDONTWRITEBYTECODE=1 "
               f"PYTHONPATH=.:src python3 -B {q(fwl.WS + '/' + rp_con.AREA + '/tools/lfs_l.py')} run {q(fwl.WS)} "
               f"{q(self.lcell)} --seconds {limit} --final cut --jobs {ri.JOBS} --cell-area {q(cells)} "
               f"--out-area {q(finals)} --worktree {q(rp_con.PIN['worktree'])} "
               f"--commit {rp_con.PIN['commit'][:7]} --offset {offset!r}")
        dispatch = self.clock() - self.g0
        rec["final"] = {"launched": True, "contract_only": True, "command": cmd, "limit": limit, "offset": offset,
                        "dispatch": dispatch, "dispatch_utc": rp_con.utc_now(), "imports_spec": None,
                        "out_dir": f"{fwl.WS}/{finals}/{self.lcell}-cut-{limit}s"}
        self.log(event="dispatch", offset=offset, dispatch=dispatch, limit=limit, contract_only=True)
        span = self.remote(self.host, cmd, timeout=limit + 2 * 120 + 300 + 180)
        report, label = rp_con.fl.classify_final({"timed_out": span["timed_out"], "returncode": span["returncode"]},
                                                 span["stdout"])
        rec["final"].update(end_utc=rp_con.utc_now(), end_case_clock=self.clock() - self.g0, label=label,
                            ssh_seconds=span["seconds"], returncode=span["returncode"], timed_out=span["timed_out"],
                            stderr_tail=span["stderr"][-2000:], report=report)
        cell, _ = self.global_state()
        rec["credit"] = rp_con.credit(rp_con.prefix_credit(cell, F_seen), learned, rp_con.final_credit(report, dispatch))
        rec["outcome"] = "completed"
        self.log(event="final_end", label=label, contract_only=True)


def audit_record_ag(rec, cell, fresh, guard, total=rp_con.TOTAL, reserve=rp_con.RESERVE):
    """rp_con.audit_record, plus: a contract-only record may lack the imports offset, nothing else."""
    out, problems = AUDIT_RECORD(rec, cell, fresh, guard, total, reserve)
    fin, imp = rec.get("final") or {}, rec.get("imports") or {}
    if imp.get("contract_only") and fin.get("launched") and OFFSET_PROBLEM in problems:
        cmd, rep = str(fin.get("command") or ""), fin.get("report") if isinstance(fin.get("report"), dict) else {}
        if "--imports-spec" not in cmd and cmd.endswith(f" --offset {fin.get('offset')!r}") and "imports" not in rep:
            problems = [p for p in problems if p != OFFSET_PROBLEM]
            out["contract_only_accepted"] = OFFSET_PROBLEM + " (no imports block without imported helpers)"
    return out, problems


WAIT_AND_LAUNCH = AUDIT_RECORD = None


def bind():
    global WAIT_AND_LAUNCH, AUDIT_RECORD
    if BOUND:
        return
    rp_con.CON, rp_con.M2C, rp_con.GT = STAGE / "con", STAGE / "m2c", STAGE / "tools-global"
    rp_con.AREA = AREA
    rp_con.PIN = dict(rp_con.PIN, area=AREA)
    rp_con.FINALS_M2C = AREA + "/finals-m2c"
    rp_con.DRAWS = DRAWS
    rp_con.PROTOCOL = PROTOCOL
    rp_con.LearnDriver = LearnDriverAG
    rp_con.cell_id = retag.retag(rp_con.cell_id, [('rp-c-', 'ag-c-', 2), ('draw=1):', 'draw=6):', 1)])
    rp_con.global_paths = retag.retag(rp_con.global_paths, [('f"rp-g-', 'f"ag-g-', 1)])
    rp_con.final_check = retag.retag(rp_con.final_check, [('f"rp-m2c-', 'f"ag-m2c-', 2)])
    rp_con.audit = retag.retag(rp_con.audit, [('f"rp-m2c-', 'f"ag-m2c-', 1)])
    rp_con.plan_check = retag.retag(rp_con.plan_check, [('f"rp-c-{case}-1"', 'f"ag-c-{case}-6"', 1)])
    rp_con.Waiter.__init__ = retag.retag(rp_con.Waiter.__init__, [('f"rp-m2c-', 'f"ag-m2c-', 1)])
    WAIT_AND_LAUNCH = retag.retag(rp_con.Waiter.wait_and_launch, [(RAISE, HOOK, 1)])
    AUDIT_RECORD = rp_con.audit_record
    rp_con.audit_record = audit_record_ag
    if not set(CASES) <= set(rp_con.ri.DRIVER):
        raise SystemExit(f"case table {sorted(rp_con.ri.DRIVER)} lacks {CASES}")
    BOUND["ok"] = True


def m2c(case, draw, host, allow_same_host=False):
    rp_con.rebind()
    rp_con.fwl.fwpin.require()
    if None in {rp_con.sha(p) for p in rp_con.STAGED.values()}:
        raise SystemExit("staged tool missing")
    return Waiter2AG(case, draw, host, allow_same_host).run()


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
