#!/usr/bin/env python3
"""Paired BH/M2 role study, one case per invocation: ONE shared fresh generation, then BH vs M2 downstream.

Local launcher:   python3 m2/role_pair.py --host eda-1 --case bge --cell pair-bge

Reuse (nothing copied except the one civ/helper_key/tool command lines that must call shim.py):
  serv-proof-pilot fresh-m2/fresh_m2.FreshM2Cell -> fresh/fresh_bh.FreshCell -> frozen-m2 formal_cell/launch_cell.

Shared upstream (one clock, t0 = local monotonic immediately before the P0 dispatch, frozen rule):
  start, serv_global init --helper-objective strengthen (SST2, cap 2, the BH/M2 default request), P0, SST2 on the
  PINNED target (TARGET_MAP, e.g. BGE PC; every frozen CLI runs under shim.py --driving <t>, and the native SST
  record must name that target), bundle, request, ONE fresh-session Opus H turn, gate (witness), direct proof of
  each eligible H. Common certified H = eligible, direct proved_global. Fork F = time of the last shared step.
Branches (each its own virtual 900 s clock that INCLUDES the shared upstream F, i.e. a conditional paired
  experiment: both arms are charged the identical upstream; each branch starts at virtual F; pre-final mark at
  virtual 555 s = 900 - 345; final L = min(300, floor(remaining - 30 - server validation)) on the same 2P):
  bh  for each naturally direct-pending H: ONE longer direct proof (longh.py), limit = its share of the window to the
      mark; final on common + long-proved H.
  m2  the frozen natural Q=H route (launch_cell.natural_modular via FreshM2Cell.modular_phase, bounded by the mark):
      final on common + modular-certified H.
  No naturally pending H (no witness, empty batch, nothing eligible, all proved/refuted): the downstream of both
  arms is the identical final on the common set: it runs ONCE (branch `shared`) and is reported for both.
No forced entry, no reroll, no second model generation; the M2 C turns are the frozen route's own (same session).
Branches run sequentially (bh then m2) on the same host; real time is recorded beside the virtual clocks.
"""

import argparse
import json
import math
from pathlib import Path, PurePosixPath
import re
import shlex
import sys
import time

HERE = Path(__file__).resolve().parent
PILOT = HERE.parent.parent / "serv-proof-pilot-2026-11-29"
sys.dont_write_bytecode = True
sys.path[:0] = [str(HERE), str(PILOT / "fresh-m2")]
import shim  # noqa: E402  (local: only its stdin prefix)
import fresh_m2 as fm  # noqa: E402

fb, lc, fc = fm.fb, fm.lc, fm.fc
AREA = "artifacts/serv-role-study-20261129"
TOOLS_DIR = "tools/m2"
TOOLS = dict(fm.TOOLS, **{n: HERE / n for n in ("shim.py", "longh.py", "pair_final.py")})
TARGET_MAP = {"add": "rd", "xori": "rd", "srai": "rd", "bge": "pc", "jalr": "pc", "sw": "pc"}
CELLS = HERE / "cells"
CELL_ID = re.compile(r"pair-(add|xori|srai|bge|jalr|sw)(-[a-z0-9]+)?")
LONG_OVERHEAD, LONG_MIN = 20.0, 61          # per long proof: Jasper load/export + ssh; it must exceed the 60 s one


class PairCell(fm.FreshM2Cell):
    def __init__(self, args, target, target_source="map"):
        super().__init__(args)
        self.target, self.t0_shared, self.fork, self.witness_target = target, None, None, None
        self.after_budget = False
        self.tools = PurePosixPath(args.fp) / AREA / TOOLS_DIR
        self.record["role_study"] = {"target": target, "target_source": target_source, "target_map": TARGET_MAP,
                                     "sst_depth": 2, "max_helpers": lc.MAX_H, "engine_jobs": 2,
                                     "helper_objective": "strengthen", "branch_order": ["bh", "m2"],
                                     "clock": "virtual per branch = shared upstream F + own elapsed; F charged to both"}
        self.record["pair"], self.record["branches"] = {}, {}

    # --- the pinned target on every frozen call ----------------------------------------------------------
    def check_tools(self):
        saved = dict(fb.TOOLS)
        fb.TOOLS.clear()
        fb.TOOLS.update(TOOLS)
        try:
            fb.FreshCell.check_tools(self)
        finally:
            fb.TOOLS.clear()
            fb.TOOLS.update(saved)

    def remote(self, label, command, timeout):
        """The frozen launch_cell.civ shell pattern around an arbitrary python3 command line."""
        base = f"{self.r}/.launcher/{self.seq + 1:03d}-{label}"
        q = shlex.quote
        shell = (f"cd {q(str(self.wt))} || exit 97; source {q(str(self.fp / 'cadencerc'))} >/dev/null 2>&1; "
                 f"echo LOAD=$(cat /proc/loadavg); PYTHONPATH=.:src nohup {command} "
                 f"> {q(base + '.out')} 2> {q(base + '.err')} < /dev/null; rc=$?; echo $rc > {q(base + '.rc')}; "
                 f"echo RC=$rc; cat {q(base + '.out')}; cat {q(base + '.err')} >&2")
        proc, started, end = self.ssh(label, shell, timeout=timeout, check=False)
        lines = proc.stdout.decode(errors="replace").split("\n", 2)
        if len(lines) < 2 or not lines[1].startswith("RC="):
            raise lc.CellStop("transport_uncertain", step=label, note="no remote return code; remote state unknown")
        rc, out = int(lines[1][3:]), (lines[2] if len(lines) > 2 else "")
        try:
            payload = json.loads(out) if out.strip() else None
        except json.JSONDecodeError:
            payload = None
        (self.local / "calls").mkdir(exist_ok=True)
        (self.local / "calls" / f"{self.seq:03d}-{label}.out").write_text(out)
        (self.local / "calls" / f"{self.seq:03d}-{label}.err").write_bytes(proc.stderr)
        self.telemetry({"kind": "civ", "label": label, "command": command, "rc": rc,
                        "load_before": lines[0][5:] if lines[0].startswith("LOAD=") else None, "wall": end - started})
        if not self.after_budget:                            # post-budget audits are outside every clock
            self.after_step(label, end)
        return rc, payload, proc.stderr.decode(errors="replace"), started, end

    def civ(self, label, module, args, timeout):
        q = shlex.quote
        command = (f"python3 -B {q(str(self.tools / 'shim.py'))} --driving {self.target} {module} "
                   + " ".join(q(str(a)) for a in args))
        rc, payload, err, _, end = self.remote(label, command, timeout)
        return rc, payload, err, end

    def tool_call(self, label, args, timeout, tool="pair_final.py"):
        q = shlex.quote
        rc, payload, _, started, end = self.remote(
            label, f"python3 -B {q(str(self.tools / tool))} " + " ".join(q(str(a)) for a in args), timeout)
        return rc, payload, started, end

    def helper_key(self, job, root, cid):
        script = (shim.prefix(self.target) + "import json,sys\nfrom civ import serv_global as g\n"
                  "r=g.revalidate_helper(sys.argv[1],sys.argv[2],sys.argv[3],sys.argv[4])\n"
                  "print(json.dumps({'helper_key':r['helper_key'],'direct':(r['direct'] or {}).get('verdict')}))\n")
        q = shlex.quote
        out = self.ssh(f"key-{cid}", f"cd {q(str(self.wt))} && source {q(str(self.fp / 'cadencerc'))} >/dev/null 2>&1; "
                       f"PYTHONPATH=.:src python3 - {q(str(job))} {q(str(self.fp))} {q(str(root))} {q(cid)}",
                       stdin=script.encode(), timeout=self.a.native_ssh_timeout)[0]
        return json.loads(out.stdout)

    def stage(self, label, module, args, timeout, stage_dir=None):
        out = super().stage(label, module, args, timeout, stage_dir)
        if label == "sst":                                   # enforce the target in the actual native witness
            self.witness_target = (out or {}).get("target")
            if self.witness_target != self.target:
                raise lc.CellStop("witness_target_mismatch", target=self.target, sst_target=self.witness_target)
        return out

    # --- shared upstream and the fork ----------------------------------------------------------------
    def prefix_and_route(self):
        R, ws, long_t, q = self.r, str(self.fp), self.a.native_ssh_timeout, shlex.quote
        job, root = R / "job", R / "root"
        self.stage("start", "civ.serv_hierarchy_native",
                   ["start", "--case", self.a.case, "--boundary", self.a.boundary,
                    "--serv-cill-exp", self.fp / "references" / "cill-exp", "--job", job, "--workspace-root", ws], long_t)
        self.stage("init", "civ.serv_global",
                   ["init", "--job", job, "--workspace-root", ws, "--out", root, "--helper-objective", "strengthen"], long_t)
        pin = json.dumps({"target": self.target, "source": self.record["role_study"]["target_source"],
                          "cell": self.a.cell}, sort_keys=True)
        self.ssh("pin", f"set -o noclobber; printf '%s\\n' {q(pin)} > {q(str(R / 'role-target.json'))}")
        self.t0 = self.t0_shared = time.monotonic()
        self.deadline = self.t0 + self.a.budget
        self.prefinal = self.deadline - fb.FINAL_RESERVE
        self.record["t0_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        p0 = self.stage("p0", "civ.serv_global", ["p0", "--out", root], long_t, root / "p0")
        self.note_targets("p0", p0)
        outcomes = {t: row.get("outcome") for t, row in (p0.get("targets") or {}).items()}
        pair = self.record["pair"]
        pair.update(target=self.target, p0=outcomes)
        if p0.get("problems"):
            raise lc.CellStop("p0_problems", problems=p0["problems"])
        if "original_violation" in outcomes.values():
            raise lc.CellStop("original_violation_in_p0", targets=outcomes)
        if "pending" not in outcomes.values():
            raise lc.CellStop("natural_completion_p0" if all(o == "proved" for o in outcomes.values())
                              else "p0_no_ordinary_pending", targets=outcomes)
        if outcomes.get(self.target) != "pending":           # explicit: no generation on a closed target
            return self.downstream([], [], [], f"target_not_pending:{outcomes.get(self.target)}")
        common = fb.FreshCell.helper_phase(self, job, root, [self.target])
        eligible = [c for c, x in (self.record.get("helpers") or {}).items() if x.get("eligible")][:lc.MAX_H]
        pending = [c for c in eligible if self.record["helpers"][c].get("direct") == "pending_global"]
        reason = None if pending else ("no_naturally_pending_h" if eligible
                                       else f"no_eligible_h:{self.record['helper_phase'].get('outcome')}")
        self.downstream(eligible, common, pending, reason)

    def downstream(self, eligible, common, pending, identical_reason):
        self.fork = self.now()
        self.record["pair"].update(witness_target=self.witness_target, helper_phase=self.record["helper_phase"].get(
            "outcome"), eligible=eligible, common=list(common), naturally_pending=pending, fork_t=self.fork,
            learning_window_seconds=self.prefinal - time.monotonic())
        if identical_reason is not None:
            self.record["pair"].update(classification="identical_downstream", reason=identical_reason,
                                       note="both arms' downstream is the same final on the common set; run once")
            self.branch("shared", lambda: (list(common), []))
            return
        self.record["pair"]["classification"] = "paired_conditional"
        self.branch("bh", lambda: self.bh_learning(eligible, common, pending))
        self.branch("m2", lambda: self.m2_learning(eligible, common))

    def branch(self, name, learn):
        b = self.record["branches"][name] = {"virtual_start_t": self.fork, "real_start_utc": time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "real_start_since_t0": time.monotonic() - self.t0_shared,
            "observations": []}
        self.t0 = time.monotonic() - self.fork                # virtual: the shared upstream is charged again
        self.deadline = self.t0 + self.a.budget
        self.prefinal = self.deadline - fb.FINAL_RESERVE
        self.save()
        chosen, extra = learn()
        self.branch_final(name, chosen, extra)
        b["virtual_end_t"] = self.now()
        self.save()

    def bh_learning(self, eligible, common, pending):
        b, proved = self.record["branches"]["bh"], []
        b["long"] = {}
        for i, cid in enumerate(pending):
            seconds = math.floor((self.prefinal_left() - LONG_OVERHEAD) / (len(pending) - i))
            row = b["long"][cid] = {"seconds": seconds, "decision_t": self.now()}
            if seconds < LONG_MIN:
                row["status"] = "window_not_beyond_60s"
                continue
            rc, payload, started, end = self.tool_call(
                f"bh-long-{cid}", ["run", "--ws", self.fp, "--case", self.case_key, "--server-cell", self.r,
                                   "--driving", self.target, "--candidate", cid, "--seconds", seconds],
                self.a.native_ssh_timeout, tool="longh.py")
            payload = payload or {}
            row.update(rc=rc, status=payload.get("status"), verdict=payload.get("verdict"), refusal=payload.get("refusal"),
                       run_id=payload.get("run_id"), native_time=payload.get("native_time"),
                       dispatch_t=started - self.t0, end_t=end - self.t0, launched=bool((payload.get("native") or {})))
            entry = {"rc": rc, "end_t": end - self.t0, "within_budget": end <= self.deadline}
            try:
                entry["call"] = self.stage_call(self.r / f"long-{cid}" / "solve")
            except lc.CellStop as stop:
                entry["call_error"] = stop.outcome
            self.record["stages"][f"bh-long-{cid}"] = entry
            if rc == 0 and row["status"] == "completed" and row["verdict"] == "proved_long":
                proved.append(cid)
            self.save()
        b["long_proved"] = proved
        return [c for c in eligible if c in common or c in proved], [x for c in proved for x in ("--long", c)]

    def m2_learning(self, eligible, common):
        self.modular_phase(eligible, self.r / "job", self.r / "root")      # frozen natural route, bounded
        b = self.record["branches"]["m2"]
        b["modular"] = {"entry": self.record.get("modular_entry"), "phase": dict(self.record["modular_phase"]),
                        "certified": list(self.modular_certs), "route_note": self.record.get("route_note")}
        chosen = [c for c in eligible if c in common or c in self.modular_certs]
        return chosen, [x for c in self.modular_certs if c in chosen for x in ("--modular", c)]

    def branch_args(self, name, chosen, extra):
        return (["--ws", self.fp, "--case", self.case_key, "--server-cell", self.r, "--driving", self.target,
                 "--branch", name] + fb.FreshCell.expect_args(self, chosen) + list(extra))

    def branch_final(self, name, chosen, extra):
        b = self.record["branches"][name]
        fin = b["final"] = {"status": None, "launched": False, "condition": "certified" if chosen else "plain",
                            "expected": list(chosen), "extra": list(extra), "decision_t": self.now()}
        left = self.remaining()
        fin.update(remaining_at_decision=left, local_limit_estimate=fb.final_estimate(left))
        if fin["local_limit_estimate"] is None:
            fin.update(status="insufficient_time", reason=f"{left:.1f} s left; reserve {fb.SERVER_RESERVE} s")
            return
        args = ["run"] + self.branch_args(name, chosen, extra) + ["--remaining", f"{self.remaining():.3f}",
                                                                  "--reserve", str(fb.SERVER_RESERVE)]
        fin["launched"] = None
        self.save()
        try:
            rc, payload, started, end = self.tool_call(f"final-{name}", args, self.a.native_ssh_timeout)
        except lc.CellStop as stop:
            fin.update(status=stop.outcome, stop=stop.details)
            return
        entry = {"rc": rc, "dispatch_t": started - self.t0, "end_t": end - self.t0, "within_budget": end <= self.deadline}
        try:
            entry["call"] = self.stage_call(self.r / f"final-{name}" / "solve")
        except lc.CellStop as stop:
            entry["call_error"] = stop.outcome
        self.record["stages"][f"final-{name}"] = entry
        (self.local / f"final-{name}.json").write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        payload = payload or {}
        status, certs = payload.get("status"), (payload.get("original") or {}).get("certificates") or []
        fin.update(rc=rc, server_status=status, launched=bool(payload.get("launched")), refusal=payload.get("refusal"),
                   prove_limit_seconds=payload.get("prove_limit_seconds"), dispatch_t=entry["dispatch_t"],
                   end_t=entry["end_t"], within_budget=entry["within_budget"], timing=payload.get("timing"),
                   native=payload.get("native"), certificates=certs, witness_target=payload.get("witness_target"))
        if status == "no_room":
            fin.update(status="insufficient_time", reason="server: no room after validation")
        elif status != "completed" or rc != 0:
            fin["status"] = "refused"
        elif [c.get("candidate_id") for c in certs] != list(chosen):
            fin.update(status="refused", reason=f"server certificates {certs} are not this branch's set {chosen}")
        else:
            fin["status"] = "completed"
            for t, row in sorted((payload.get("targets") or {}).items()):
                b["observations"].append({"target": t, "stage": f"final-{name}", "outcome": row.get("outcome"),
                                          "completed_t": entry["end_t"], "within_budget": entry["within_budget"],
                                          "run_id": (payload.get("native") or {}).get("run_id"),
                                          "native_time": [row.get("time")], "validated": None})
        b["targets"] = fc.credit(self.record["observations"] + b["observations"])

    # --- after every budget (outside all clocks) ----------------------------------------------------------
    def primary_audit(self):
        """The frozen audit_cell.py over root/ and loop-*/, under this cell's target pin."""
        q = shlex.quote
        script = shim.prefix(self.target).encode() + (fc.HERE / "audit_cell.py").read_bytes()
        proc = self.ssh("audit", f"cd {q(str(self.wt))} || exit 97; source {q(str(self.fp / 'cadencerc'))} >/dev/null 2>&1; "
                        f"PYTHONPATH=.:src python3 - {q(str(self.r))}", stdin=script, timeout=self.a.native_ssh_timeout,
                        check=False)[0]
        if proc.returncode != 0:
            raise lc.CellStop("audit_failed", rc=proc.returncode, stderr=proc.stderr.decode(errors="replace")[-2000:])
        return json.loads(proc.stdout)

    def audit_call(self, label, args, tool):
        """A read-only server audit; a transport failure is a failed audit (no credit), never a crash."""
        try:
            rc, got, _, _ = self.tool_call(label, args, self.a.native_ssh_timeout, tool=tool)
            return rc, got
        except lc.CellStop as stop:
            return None, {"status": stop.outcome}

    def finalize(self):
        if self.t0_shared is None:
            return
        real = time.monotonic() - self.t0_shared
        self.t0, self.deadline, self.after_budget = self.t0_shared, self.t0_shared + self.a.budget, True
        audit = None
        try:
            audit = self.primary_audit()
        except Exception as exc:                     # an unreadable audit is a failed audit: no credit
            self.record["audit_error"] = getattr(exc, "outcome", f"{type(exc).__name__}: {exc}")
        (self.local / "audit.json").write_text(json.dumps(audit, indent=2, sort_keys=True) + "\n")
        self.record.update(audit_ok=bool(audit and audit.get("audit_ok")), audit_failures=(audit or {}).get("failures"),
                           native_calls=(audit or {}).get("runs"))
        fc.validate(self.record["observations"], audit)
        self.record["targets"] = fc.credit(self.record["observations"])
        for name, b in self.record["branches"].items():
            for cid, row in (b.get("long") or {}).items():
                if row.get("status") is not None:
                    rc, got = self.audit_call(f"bh-long-audit-{cid}", ["audit", "--ws", self.fp, "--case", self.case_key,
                                                                       "--server-cell", self.r, "--driving", self.target,
                                                                       "--candidate", cid], "longh.py")
                    row.update(audit_status=(got or {}).get("status"), audit_verdict=(got or {}).get("verdict"))
            fin = b.get("final") or {}
            if fin.get("launched") is not False:
                rc, got = self.audit_call(f"final-{name}-audit", ["audit"] + self.branch_args(
                    name, fin.get("expected") or [], fin.get("extra") or []), "pair_final.py")
                (self.local / f"final-{name}-audit.json").write_text(json.dumps(got, indent=2, sort_keys=True) + "\n")
                ok = rc == 0 and (got or {}).get("status") == "audit_ok" and self.record["audit_ok"]
                fin.update(audit_ok=ok, audit_status=(got or {}).get("status"))
                for o in b["observations"]:
                    again = ((got or {}).get("targets") or {}).get(o["target"]) or {}
                    o["validated"] = ok and ((got or {}).get("native") or {}).get("run_id") == o["run_id"] \
                        and again.get("outcome") == o["outcome"]
                    o["rederived_native_time"] = [again.get("time")]
            b["targets"] = fc.credit(self.record["observations"] + b["observations"])
            b["credited"] = {t: {"stage": r.get("stage"), "t": r.get("first_defensible_t")}
                             for t, r in b["targets"].items() if r.get("credited")}
            b["full_case_credited"] = set(b["targets"]) == {"rd", "pc"} and all(
                r.get("credited") for r in b["targets"].values())
        arms = {"bh": "shared" if "shared" in self.record["branches"] else "bh",
                "m2": "shared" if "shared" in self.record["branches"] else "m2"}
        self.record["pair"]["arms"] = {arm: {"branch": src, **{k: (self.record["branches"].get(src) or {}).get(k)
                                                               for k in ("credited", "full_case_credited")}}
                                       for arm, src in arms.items()}
        self.record["wall"] = {"real_seconds_since_t0": real, "shared_upstream_t": self.fork,
                               "branch_virtual_end_t": {n: b.get("virtual_end_t") for n, b in self.record["branches"].items()}}
        self.record["elapsed_since_t0"] = real
        if self.record.get("outcome") is None:
            self.record["outcome"] = "pair_" + self.record["pair"].get("classification", "unfinished")


def build_args(host, case, cell, cells=None):
    m = CELL_ID.fullmatch(cell)
    if not m or m.group(1) != case:
        raise SystemExit("cell id must be pair-<case>[-<tag>] for this --case")
    return lc.parse(["--host", host, "--case", fb.CASES[case], "--arm", "M2", "--cell", cell,
                     "--budget", str(fb.BUDGET), "--model-timeout", str(fc.FORMAL_MODEL_SECONDS),
                     "--max-c-rounds", "2", "--max-modular-goals", str(lc.MAX_H),
                     "--cells", str(cells or CELLS), "--server-area", AREA])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--host", required=True)
    p.add_argument("--case", required=True, choices=sorted(TARGET_MAP))
    p.add_argument("--cell", required=True, help="pair-<case> (a tag suffix only for a logged repair, never a reroll)")
    p.add_argument("--target", choices=("rd", "pc"), help="override TARGET_MAP (recorded as an override)")
    a = p.parse_args(argv)
    target = a.target or TARGET_MAP[a.case]
    cell = PairCell(build_args(a.host, a.case, a.cell), target, "override" if a.target else "map")
    record = cell.run()
    print(json.dumps({k: record.get(k) for k in ("cell", "case", "outcome", "pair", "wall", "audit_ok", "audit_failures",
                                                  "stop")}, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
