#!/usr/bin/env python3
"""Fresh end-to-end BH cell (serv-proof-pilot step 3): frozen BH prefix, then ONE long final connected P.

Local launcher; one invocation = one cell, one host, one fresh candidate session:

  python3 fresh/fresh_bh.py --host eda-1 --case add --cell fresh-bh-add
  python3 fresh/fresh_bh.py --host eda-2 --case add --cell fresh-sst4-bh-add --sst-depth 4     (diagnostic)

It imports matched-serv-2026-11-29/frozen-m2/formal_cell.py (and through it launch_cell.py / audit_cell.py)
unchanged and subclasses FormalCell; it never edits a frozen, primary, extended or batch file. Local records:
fresh/cells/<cell>/. Server cells: $WS/artifacts/serv-proof-pilot-20261129/<cell>/. The server tool
tools/fresh/{final_solve.py,extend_solve.py,fixed_retry.py} must be staged first (preflight compares sha256).

Policy (all frozen defaults; only the final solve differs from primary BH):
  start, serv_global init --helper-objective strengthen [--sst-depth k], t0 (local monotonic, immediately before
  the P0 dispatch), P0 (60 s), SST on the frozen driving target (DRIVING_ORDER: RD first, else PC), bundle,
  request, ONE fresh-session H turn (<= 2 H, 300 s cap), gate, direct H proof of each eligible H (one at a time).
  Then, instead of the 60 s retry, ONE connected original solve on exactly the run's verified H (the clean empty
  set = plain P when the helper phase yields none), prove limit L = min(300, floor(remaining - 30 - server
  validation)). The helper phase must end by the pre-final mark t0 + 900 - FINAL_RESERVE (345 s): a step is
  not started after it, the model turn is capped by it, and whatever H are already proved are used.
  Honest outcomes: no_usable_cti, empty_batch / no_admitted_helper, no_blocked_helper, no_proved_helper,
  model_turn_failed, pre_final_budget_exhausted -> plain final; P0 violation / both proved / P0 problems -> no
  final; any transport or unexpected stage refusal -> the cell stops (invalid), never a final solve.
  Credit: frozen formal_cell.credit (first validated proof returned before 900 s); the final needs both the
  frozen audit_cell audit and final_solve.py audit. Nothing is killed; an overrun is recorded.
"""

import argparse
import json
import math
from pathlib import Path, PurePosixPath
import shlex
import sys
import time

HERE = Path(__file__).resolve().parent
MATCHED = HERE.parent.parent / "matched-serv-2026-11-29"
sys.dont_write_bytecode = True                         # never add __pycache__ to frozen-m2
sys.path.insert(0, str(MATCHED / "frozen-m2"))
import formal_cell as fc  # noqa: E402  (frozen; imports frozen launch_cell)

lc = fc.lc
CASES = {c: f"serv_insn_{c}" for c in ("add", "xori", "srai", "bge", "jalr", "sw")}
BUDGET, MAX_FINAL, SERVER_RESERVE, FINAL_OVERHEAD = 900.0, 300, 30.0, 15.0
FINAL_RESERVE = MAX_FINAL + SERVER_RESERVE + FINAL_OVERHEAD   # 345 s kept for the final solve
AREA = "artifacts/serv-proof-pilot-20261129"
TOOLS_DIR = "tools/fresh"
TOOLS = {"final_solve.py": HERE / "final_solve.py", "extend_solve.py": MATCHED / "extended" / "extend_solve.py",
         "fixed_retry.py": MATCHED / "review" / "fixed_retry.py"}
CELLS = HERE / "cells"
SST_DEPTHS = (2, 4)
NO_ADMITTED = "No admitted helper"


def final_estimate(remaining, reserve=SERVER_RESERVE):
    """Local estimate of the final prove limit (the server also subtracts its own validation time)."""
    if remaining is None or not math.isfinite(remaining):
        return None
    seconds = min(MAX_FINAL, math.floor(remaining - reserve))
    return seconds if seconds >= 1 else None


class FreshCell(fc.FormalCell):
    def __init__(self, args, sst_depth=2):
        super().__init__(args)
        self.case_key = {v: k for k, v in CASES.items()}[args.case]
        self.sst_depth = sst_depth
        self.tools = PurePosixPath(args.fp) / AREA / TOOLS_DIR
        self.prefinal = None
        self.record["fresh_policy"] = {"document": "serv-proof-pilot-2026-11-29/PROTOCOL.md step 3",
                                       "budget_seconds": args.budget, "sst_depth": sst_depth, "max_helpers": lc.MAX_H,
                                       "engine_jobs": 2, "final_max_seconds": MAX_FINAL,
                                       "server_reserve_seconds": SERVER_RESERVE, "final_reserve_seconds": FINAL_RESERVE,
                                       "short_retry": "not run (the final connected solve replaces it)",
                                       "clock": "local monotonic t0 immediately before the P0 dispatch"}
        self.record["helper_phase"] = {"outcome": None}
        self.record["final"] = {"status": None, "launched": False}

    # --- preflight: staged tools and SST depth support, before the server cell is created -------------
    def preflight(self):
        self.check_tools()
        self.check_depth()
        super().preflight()

    def check_tools(self):
        local = {n: lc.sha256_file(p) for n, p in TOOLS.items()}
        q = shlex.quote
        proc = self.ssh("preflight-tools", f"cd {q(str(self.tools))} && sha256sum " + " ".join(sorted(TOOLS)),
                        check=False)[0]
        remote = {}
        for line in proc.stdout.decode(errors="replace").splitlines():
            parts = line.split()
            if len(parts) == 2:
                remote[parts[1]] = parts[0]
        self.record["fresh_policy"]["tools"] = {"dir": str(self.tools), "sha256": local}
        if proc.returncode != 0 or remote != local:
            raise lc.CellStop("preflight_tool_mismatch", local=local, remote=remote)

    def check_depth(self):
        probe = ("import inspect, json\nfrom civ import serv_cti as c, serv_global as g\n"
                 "print(json.dumps({'depths': list(c.SST_DEPTHS), 'default': c.SST_DEPTH,"
                 " 'init_param': 'sst_depth' in inspect.signature(g.init).parameters,"
                 " 'cli_flag': '--sst-depth' in inspect.getsource(g.main)}))\n")
        q = shlex.quote
        proc = self.ssh("preflight-sst-depth", f"cd {q(str(self.wt))} && PYTHONPATH=.:src python3 -",
                        stdin=probe.encode(), check=False)[0]
        try:
            got = json.loads(proc.stdout)
        except ValueError:
            got = None
        self.record["fresh_policy"]["sst_depth_support"] = got
        ok = bool(got) and got.get("default") == 2 and self.sst_depth in (got.get("depths") or []) \
            and (self.sst_depth == 2 or (got.get("init_param") and got.get("cli_flag")))
        if not ok:
            raise lc.CellStop("preflight_sst_depth_unsupported", requested=self.sst_depth, server=got)

    # --- the route ------------------------------------------------------------------------------------
    def prefinal_left(self):
        return None if self.prefinal is None else self.prefinal - time.monotonic()

    def prefix_and_route(self):
        R, ws, long_t = self.r, str(self.fp), self.a.native_ssh_timeout
        job, root = R / "job", R / "root"
        self.stage("start", "civ.serv_hierarchy_native",
                   ["start", "--case", self.a.case, "--boundary", self.a.boundary,
                    "--serv-cill-exp", self.fp / "references" / "cill-exp", "--job", job, "--workspace-root", ws], long_t)
        init = ["init", "--job", job, "--workspace-root", ws, "--out", root, "--helper-objective", "strengthen"]
        if self.sst_depth != 2:
            init += ["--sst-depth", str(self.sst_depth)]
        self.stage("init", "civ.serv_global", init, long_t)
        # ---- clock starts at the first native solve (same t0 rule as the frozen formal cells) ----
        self.t0 = time.monotonic()
        self.deadline = self.t0 + self.a.budget
        self.prefinal = self.deadline - FINAL_RESERVE
        self.record["t0_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        p0 = self.stage("p0", "civ.serv_global", ["p0", "--out", root], long_t, root / "p0")
        self.note_targets("p0", p0)
        outcomes = {t: row.get("outcome") for t, row in (p0.get("targets") or {}).items()}
        if p0.get("problems"):
            raise lc.CellStop("p0_problems", problems=p0["problems"])
        if "original_violation" in outcomes.values():
            raise lc.CellStop("original_violation_in_p0", targets=outcomes)
        pending = [t for t, o in outcomes.items() if o == "pending"]
        if not pending:
            raise lc.CellStop("natural_completion_p0" if all(o == "proved" for o in outcomes.values())
                              else "p0_no_ordinary_pending", targets=outcomes)
        proved = self.helper_phase(job, root, pending)
        self.final_solve(proved)

    def done(self, outcome, proved=(), **details):
        self.record["helper_phase"].update(outcome=outcome, proved=list(proved), ended_t=self.now(), **details)
        self.save()
        return list(proved)

    def room(self, what):
        left = self.prefinal_left()
        if left is not None and left <= 0:
            self.record["helper_phase"]["skipped_before"] = what
            return False
        return True

    def helper_phase(self, job, root, pending):
        R, long_t = self.r, self.a.native_ssh_timeout
        if not self.room("sst"):
            return self.done("pre_final_budget_exhausted")
        sst = self.stage("sst", "civ.serv_global", ["sst", "--out", root], long_t, root / "sst")
        if (sst or {}).get("verdict") != "cti":
            return self.done("no_usable_cti", verdict=(sst or {}).get("verdict"))
        for label, module, args in (("bundle", "civ.serv_global", ["bundle", "--out", root]),
                                    ("request", "civ.serv_helper_request",
                                     ["build", "--bundle", root / "request-bundle.json", "--out", R / "request.json"])):
            if not self.room(label):
                return self.done("pre_final_budget_exhausted")
            self.stage(label, module, args, long_t)
        request = self.local / "h-request.json"
        self.fetch("h-request", R / "request.json", request)
        left = self.prefinal_left()
        if left < self.a.min_model_seconds:
            return self.done("pre_final_budget_exhausted", before="model", prefinal_left=left)
        cap, self.a.model_timeout = self.a.model_timeout, min(self.a.model_timeout, left)
        try:
            response, art = self.model_turn("h", request, "generate_helper", pending, 1, True)
        except lc.CellStop as stop:
            if stop.outcome != "model_turn_failed":
                raise
            return self.done("model_turn_failed", **stop.details)
        finally:
            self.record["helper_phase"]["model_timeout_seconds"] = self.a.model_timeout
            self.a.model_timeout = cap
        order = [c.get("id") for c in json.loads(response.read_text()).get("candidates") or []]
        self.record["helper_phase"]["candidates"] = order
        self.stage_up("h-response", response, R / "response.json")
        self.stage_up("h-model", art, R / "model")
        if not order:
            return self.done("empty_batch")
        if not self.room("gate"):
            return self.done("pre_final_budget_exhausted")
        try:
            gate = self.stage("gate", "civ.serv_global",
                              ["gate", "--out", root, "--request", R / "request.json", "--response", R / "response.json",
                               "--artifacts", R / "model", "--model", lc.MODEL, "--effort", lc.EFFORT,
                               "--session-id", self.session], long_t, root / "gate")
        except lc.CellStop as stop:
            if stop.outcome == "stage_refused:gate" and NO_ADMITTED in str(stop.details.get("stderr")):
                return self.done("no_admitted_helper")
            raise
        rows = (gate or {}).get("rows") or {}
        eligible = [i for i in order if (rows.get(i) or {}).get("eligible")][:lc.MAX_H]
        self.record["helpers"] = {i: {"eligible": bool((rows.get(i) or {}).get("eligible"))} for i in order}
        if not eligible:
            return self.done("no_blocked_helper")
        for cid in eligible:                                    # one Jasper call at a time
            if not self.room(f"h-proof-{cid}"):
                break
            proof = self.stage(f"h-proof-{cid}", "civ.serv_global", ["h-proof", "--out", root, "--candidate", cid],
                               long_t, root / f"h-proof-{cid}")
            self.record["helpers"][cid]["direct"] = (proof or {}).get("verdict")
            self.save()
        proved = [c for c in eligible if self.record["helpers"][c].get("direct") == "proved_global"]
        if self.record["helper_phase"].get("skipped_before"):
            return self.done("pre_final_budget_exhausted", proved)
        return self.done("certified" if proved else "no_proved_helper", proved)

    # --- the final connected solve ----------------------------------------------------------------------
    def tool_call(self, label, args, timeout):
        """One final_solve.py call on the server (the frozen `civ` pattern, a staged file instead of -m)."""
        base = f"{self.r}/.launcher/{self.seq + 1:03d}-{label}"
        q = shlex.quote
        shell = (f"cd {q(str(self.wt))} || exit 97; source {q(str(self.fp / 'cadencerc'))} >/dev/null 2>&1; "
                 f"echo LOAD=$(cat /proc/loadavg); "
                 f"PYTHONPATH=.:src nohup python3 -B {q(str(self.tools / 'final_solve.py'))} "
                 f"{' '.join(q(str(a)) for a in args)} > {q(base + '.out')} 2> {q(base + '.err')} < /dev/null; "
                 f"rc=$?; echo $rc > {q(base + '.rc')}; echo RC=$rc; cat {q(base + '.out')}; cat {q(base + '.err')} >&2")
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
        self.telemetry({"kind": "tool", "label": label, "args": [str(a) for a in args], "rc": rc,
                        "load_before": lines[0][5:] if lines[0].startswith("LOAD=") else None, "wall": end - started})
        self.after_step(label, end)
        return rc, payload, started, end

    def expect_args(self, proved):
        return [x for c in proved for x in ("--expect", c)] if proved else ["--expect-none"]

    def final_solve(self, proved):
        fin = self.record["final"]
        fin.update(condition="certified" if proved else "plain", expected=list(proved), decision_t=self.now())
        left = self.remaining()
        estimate = final_estimate(left)
        fin.update(remaining_at_decision=left, local_limit_estimate=estimate)
        if estimate is None:
            fin.update(status="insufficient_time", reason=f"{left:.1f} s left; reserve {SERVER_RESERVE} s")
            self.save()
            return
        args = ["run", "--ws", self.fp, "--case", self.case_key, "--server-cell", self.r,
                "--remaining", f"{self.remaining():.3f}", "--reserve", str(SERVER_RESERVE)] + self.expect_args(proved)
        fin["launched"] = None                                     # unknown until the tool answers
        self.save()
        try:
            rc, payload, started, end = self.tool_call("final", args, self.a.native_ssh_timeout)
        except lc.CellStop as stop:
            fin.update(status=stop.outcome, stop=stop.details)     # remote state unknown; the audit decides
            self.save()
            return
        entry = {"rc": rc, "dispatch_t": started - self.t0, "end_t": end - self.t0, "within_budget": end <= self.deadline}
        try:
            entry["call"] = self.stage_call(self.r / "final" / "solve")
        except lc.CellStop as stop:
            entry["call_error"] = stop.outcome
        self.record["stages"]["final"] = entry
        (self.local / "final.json").write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        payload = payload or {}
        status = payload.get("status")
        certs = (payload.get("original") or {}).get("certificates") or []
        fin.update(rc=rc, server_status=status, launched=bool(payload.get("launched")), refusal=payload.get("refusal"),
                   prove_limit_seconds=payload.get("prove_limit_seconds"), watchdog_seconds=payload.get("watchdog_seconds"),
                   dispatch_t=entry["dispatch_t"], end_t=entry["end_t"], within_budget=entry["within_budget"],
                   timing=payload.get("timing"), native=payload.get("native"), script=payload.get("script"),
                   certificates=certs, gate=payload.get("gate"), whole_case_proved=payload.get("whole_case_proved"))
        if status == "no_room":
            fin.update(status="insufficient_time", reason="server: no room after validation")
        elif status != "completed" or rc != 0:
            fin["status"] = "refused"
        elif [c.get("candidate_id") for c in certs] != list(proved):
            fin.update(status="refused", reason=f"server certificates {certs} are not this cell's proved H {proved}")
        else:
            fin["status"] = "completed"
            for t, row in sorted((payload.get("targets") or {}).items()):
                self.record["observations"].append({
                    "target": t, "stage": "final", "outcome": row.get("outcome"), "completed_t": entry["end_t"],
                    "within_budget": entry["within_budget"], "run_id": (payload.get("native") or {}).get("run_id"),
                    "native_time": [row.get("time")], "validated": None})
            self.record["targets"] = fc.credit(self.record["observations"])   # provisional until the audits
        self.save()

    # --- after the budget -------------------------------------------------------------------------------
    def finalize(self):
        super().finalize()                              # frozen audit_cell over root/ (P0, SST, gate, H proofs)
        if self.t0 is None:
            return
        fin = self.record["final"]
        if fin.get("status") is None:
            fin.update(status="not_reached", reason=f"the cell ended with {self.record.get('outcome')}")
        if fin.get("launched") is not False:
            self.audit_final(fin)
        if self.record.get("outcome") is None:          # the route reached the final decision without a stop
            self.record["outcome"] = "final_finished" if fin.get("status") == "completed" else f"final_{fin['status']}"
        targets = self.record.get("targets") or {}
        self.record["full_case_credited"] = set(targets) == {"rd", "pc"} and all(t.get("credited") for t in targets.values())
        self.record["credited_stage"] = {t: row.get("stage") for t, row in targets.items() if row.get("credited")}

    def audit_final(self, fin):
        audit, rc = None, None
        try:
            rc, audit, _, _ = self.tool_call("final-audit", ["audit", "--ws", self.fp, "--case", self.case_key,
                                                             "--server-cell", self.r] + self.expect_args(fin.get("expected")),
                                             self.a.native_ssh_timeout)
        except lc.CellStop as stop:
            fin["audit_error"] = stop.outcome
        (self.local / "final-audit.json").write_text(json.dumps(audit, indent=2, sort_keys=True) + "\n")
        native = (audit or {}).get("native") or {}
        ok = rc == 0 and (audit or {}).get("status") == "audit_ok" and bool(self.record.get("audit_ok"))
        fin["audit_ok"], fin["audit_status"] = ok, (audit or {}).get("status")
        for o in self.record["observations"]:
            if o["stage"] != "final":
                continue
            again = ((audit or {}).get("targets") or {}).get(o["target"]) or {}
            o["validated"] = ok and native.get("run_id") == o["run_id"] and again.get("outcome") == o["outcome"]
            o["rederived_native_time"] = [again.get("time")]
        self.record["targets"] = fc.credit(self.record["observations"])
        if ok and native.get("run_id"):
            call = native.get("call") or {}
            self.record.setdefault("native_calls", {})[native["run_id"]] = dict(
                {k: call.get(k) for k in ("outcome", "returncode", "error", "elapsed_seconds_including_queue",
                                          "queue_seconds", "drain_seconds", "engine_jobs", "watchdog_seconds",
                                          "prove_limit_seconds", "label")}, stage="final")
            missing = sorted(set(self.record.get("native_records_missing") or []) - {native["run_id"]})
            self.record["native_records_missing"] = missing
            self.record["native_records_complete"] = bool(self.record["native_calls"]) and not missing


def build_args(host, case, cell, cells=None):
    if not cell.startswith(("fresh-", "freshrep-")):
        raise SystemExit("cell id must start with fresh- or freshrep- (pilot cells are separately named)")
    return lc.parse(["--host", host, "--case", CASES[case], "--arm", "BH", "--cell", cell, "--budget", str(BUDGET),
                     "--model-timeout", str(fc.FORMAL_MODEL_SECONDS), "--cells", str(cells or CELLS),
                     "--server-area", AREA])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--host", required=True)
    p.add_argument("--case", required=True, choices=sorted(CASES))
    p.add_argument("--cell", required=True, help="new id: fresh-[sst4-]bh-<case> or freshrep-[sst4-]bh-<case>")
    p.add_argument("--sst-depth", type=int, default=2, choices=SST_DEPTHS,
                   help="2 = the frozen default; 4 = the independent SST4 diagnostic")
    a = p.parse_args(argv)
    if (a.sst_depth == 4) != ("sst4" in a.cell):
        raise SystemExit("an --sst-depth 4 cell id must contain 'sst4' and a default cell must not")
    record = FreshCell(build_args(a.host, a.case, a.cell), a.sst_depth).run()
    print(json.dumps({k: record.get(k) for k in ("cell", "case", "outcome", "helper_phase", "final", "targets",
                                                  "full_case_credited", "credited_stage", "audit_ok", "audit_failures",
                                                  "native_records_complete", "overruns", "elapsed_since_t0", "stop")},
                     indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
