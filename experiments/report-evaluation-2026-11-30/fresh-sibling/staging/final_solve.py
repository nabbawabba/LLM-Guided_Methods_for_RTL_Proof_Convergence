#!/usr/bin/env python3
"""Fresh end-to-end BH: ONE final connected original-property solve on THIS run's verified H (or none).

Server tool. Staged unchanged, with extend_solve.py and fixed_retry.py beside it (imported, not copied), in
$WS/artifacts/serv-proof-pilot-20261129/tools/fresh/, and called by fresh_bh.py from the frozen worktree:

  cd $WS/worktrees/flow-integration125 && source $WS/cadencerc >/dev/null 2>&1
  PYTHONPATH=.:src python3 $T/final_solve.py run   --ws $WS --case add --server-cell <cell> --remaining <s> \
      (--expect <candidate> ... | --expect-none)
  PYTHONPATH=.:src python3 $T/final_solve.py audit --ws $WS --case add --server-cell <cell> (--expect ... | --expect-none)
  PYTHONPATH=.:src python3 $T/final_solve.py plan  --ws $WS --case add --server-cell <cell> [--remaining <s>]

The helper set is derived here, never passed in: every gate-ELIGIBLE helper of <cell>/root, in gate order, whose
direct proof re-derives `proved_global` under the ordinary 60 s policy with no route; each one is re-certified as
serv_global.certificate("direct_global", root, id, key) through serv_global.verify_certificate. No gate stage
(no CTI, empty batch, no admitted H, model failure) is the clean empty set: a plain connected solve. `--expect`
only cross-checks the caller's view (fail closed on any difference).

Script: p_script(job, helpers) (for the empty set: exactly the retained P0 bytes) with ONLY its 60 s
`set_prove_time_limit` replaced by L = min(300, floor(remaining - own elapsed - 30)) (extend_solve.swap/limit_for).
No 60 s retry is run. The solve and its verification are fixed_retry.Diagnostic.launch/verify (run binding,
serv.init, 2P/5E + exactly these H, one policy record at L, one connected record per target, same Jasper version
as P0; the original root tree and the P0/H-proof run records hash identically before and after).
Exit 0 completed / audit_ok / plan_ok, 2 refused, 3 no_room.
"""

import argparse
import json
from pathlib import Path
import sys
import time

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_DIR))                                    # server: the three staged files side by side
_MATCHED = _DIR.parent.parent / "matched-serv-2026-11-29"        # local tests: the existing source files
sys.path += [str(_MATCHED / "extended"), str(_MATCHED / "review")]
import extend_solve as es  # noqa: E402  (imports fixed_retry)
fr = es.fr

CASES = {c: f"serv_insn_{c}" for c in ("add", "xori", "srai", "bge", "jalr", "sw")}
fr.CASES = dict(fr.CASES, **CASES)        # this process only: fixed_retry's report needs a case id for six cases
AREA = "artifacts/serv-proof-pilot-20261129"
MAX_SECONDS, RESERVE_SECONDS, WATCHDOG_MARGIN = es.MAX_SECONDS, es.RESERVE_SECONDS, es.WATCHDOG_MARGIN
EXIT = {"completed": 0, "plan_ok": 0, "audit_ok": 0, "no_room": 3}


def select(rows, order, directs, max_helpers):
    """Gate-eligible ids, in gate order, whose direct proof is an ordinary natural `proved_global` (pure)."""
    out = []
    for cid in order:
        d = directs.get(cid) or {}
        if ((rows.get(cid) or {}).get("eligible") and d.get("verdict") == "proved_global" and not d.get("route")
                and (d.get("policy") or {}).get("prove_seconds") == fr.ORIGINAL_SECONDS):
            out.append(cid)
    return out[:max_helpers]


class FinalSolve(fr.Diagnostic):
    def __init__(self, args):
        super().__init__(argparse.Namespace(ws=args.ws, case=args.case, condition="certified",
                                            plan=args.mode != "run", watchdog=None))
        self.mode, self.remaining, self.reserve, self.expect = args.mode, args.remaining, args.reserve, args.expect
        self.server_cell = Path(args.server_cell).resolve()
        if args.mode != "plan" and not self.server_cell.is_relative_to(self.ws / AREA):
            raise SystemExit(f"run/audit: --server-cell must be under {self.ws / AREA} (plan may read any root)")
        self.cell = self.server_cell / "root"          # hashed before/after by Diagnostic.close
        self.out = self.server_cell / "final"
        self.report.update({"diagnostic": "fresh end-to-end BH final connected solve", "mode": args.mode,
                            "server_cell": str(self.server_cell), "original_cell": str(self.cell),
                            "out": str(self.out), "remaining_seconds": args.remaining, "reserve_seconds": args.reserve,
                            "max_seconds": MAX_SECONDS, "prove_limit_seconds": None, "watchdog_seconds": None,
                            "expect": args.expect, "no_short_retry": True,
                            "tools": {n: {"path": str(Path(m.__file__).resolve()),
                                          "sha256": fr.sha_bytes(Path(m.__file__).read_bytes())}
                                      for n, m in (("final_solve.py", sys.modules[__name__]),
                                                   ("extend_solve.py", es), ("fixed_retry.py", fr))}})

    def originals(self):
        sg = fr.sg
        self.root, self.api = self.cell, sg.request_api()
        record, self.job = sg.checked(self.root, self.api)
        if Path(record["workspace"]) != self.ws or "parent" in record:
            raise fr.Refused("original", "not a root run in this workspace")
        if fr.native.job_record(self.job)["case_id"] != CASES[self.a.case]:
            raise fr.Refused("original", "job case differs")
        if record.get("helper_objective") != "strengthen":
            raise fr.Refused("original", f"helper objective {record.get('helper_objective')!r} is not strengthen")
        self.workspace = record["workspace"]
        state = sg.p0_state(self.root, self.job)
        targets, self.version, p0_run = self.original_stage("p0", ())
        if state["run_id"] != p0_run["run_id"] or state["problems"]:
            raise fr.Refused("original:p0", "p0_state disagrees with the native re-read")
        outcomes = {t: r["outcome"] for t, r in targets.items()}
        if any(o in ("original_violation", "error") for o in outcomes.values()) or "pending" not in outcomes.values():
            raise fr.Refused("original:p0", f"no final solve: P0 outcomes {outcomes}")
        self.run_dirs = [Path(p0_run["run_dir"])]
        helpers, provenance = [], []
        if (self.root / "gate" / "call.json").is_file():
            gate = sg.gate_state(self.root, self.job, record, self.api)
            if gate["problems"]:
                raise fr.Refused("original:gate", f"gate does not re-derive cleanly: {gate['problems']}")
            order = [x["id"] for x in gate["helpers"]]
            revalidated = {cid: sg.revalidate_helper(self.job, self.workspace, str(self.root), cid, self.api)
                           for cid in order if gate["rows"][cid]["eligible"]}
            chosen = select(gate["rows"], order, {c: r["direct"] for c, r in revalidated.items()}, sg.MAX_HELPERS)
            for i, cid in enumerate(chosen, 1):
                key = revalidated[cid]["helper_key"]
                cert = sg.certificate("direct_global", str(self.root), cid, key)
                identity = sg.verify_certificate(self.job, self.workspace, cert, self.api)
                direct = revalidated[cid]["direct"]
                helpers.append({"assume": f"civ_gh_cert_{i}", "expression": identity["expression"],
                                "helper_key": key, "kind": "direct_global"})
                provenance.append({"assume": f"civ_gh_cert_{i}", "candidate_id": cid, "kind": "direct_global",
                                   "helper_key": key, "expression": identity["expression"],
                                   "certificate_sha256": fr.sha_bytes(fr.json_bytes(cert)),
                                   "direct_run_id": direct.get("run_id")})
                self.run_dirs.append(self.ws / "artifacts" / "runs" / str(direct.get("run_id")))
            self.report["gate"] = {"run_id": gate["run_id"], "order": order,
                                   "eligible": [c for c in order if gate["rows"][c]["eligible"]],
                                   "direct": {c: (r["direct"] or {}).get("verdict") for c, r in revalidated.items()}}
        else:
            self.report["gate"] = None
        if self.expect is not None and [p["candidate_id"] for p in provenance] != list(self.expect):
            raise fr.Refused("original:helpers", f"derived set {[p['candidate_id'] for p in provenance]} != "
                                                 f"caller's {list(self.expect)}")
        self.helpers = helpers
        self.report["original"] = {"global_run_dir": str(self.root), "jasper_version": self.version,
                                   "prove_limit_seconds": fr.ORIGINAL_SECONDS,
                                   "p0": {"run_id": p0_run["run_id"], "targets": outcomes},
                                   "certificates": provenance, "condition": "certified" if helpers else "plain"}

    def derive(self):
        sg = fr.sg
        original = sg.p_script(self.job, self.helpers)
        if not self.helpers and (self.root / "p0" / "script.tcl").read_bytes() != original:
            raise fr.Refused("script", "the plain script is not the retained P0 script")
        self.script, diff = es.swap(original, fr.SECONDS, fr.native.policy_line)
        if sg.PROVE_LIMIT.findall(self.script.decode()) != [str(fr.SECONDS)]:
            raise fr.Refused("script", "derived script does not carry exactly the limit L")
        self.original_script = original
        self.label = sg.label(self.job, "fresh_final")
        self.report["script"] = {"base": "p0 (retained bytes)" if not self.helpers else "p_script(job, verified H)",
                                 "base_sha256": fr.digest(original), "sha256": fr.digest(self.script),
                                 "diff": diff, "label": self.label}

    def set_limit(self, seconds):
        fr.SECONDS = seconds                            # read by Diagnostic.launch/verify (policy record at L)
        self.a.watchdog = float(seconds + WATCHDOG_MARGIN)
        self.report.update(prove_limit_seconds=seconds, watchdog_seconds=self.a.watchdog)

    def execute(self):
        before, made_out, stage = None, False, self.out / "solve"
        try:
            if self.mode == "run":
                if self.out.exists():
                    raise fr.Refused("output", "a final solve already exists for this cell; it runs at most once")
                self.out.mkdir()
                made_out = True
            elif self.mode == "audit" and not (stage / "call.json").is_file():
                raise fr.Refused("audit", "no retained final solve")
            self.imports()
            if not (self.cell / "flow.json").is_file():
                raise fr.Refused("original", f"no global run under {self.cell}")
            before = {"cell": fr.tree_digest(self.cell), "runs": []}
            self.originals()
            if self.mode == "audit":
                limits = fr.sg.PROVE_LIMIT.findall((stage / "script.tcl").read_text())
                if len(limits) != 1 or not es.MIN_SECONDS <= int(limits[0]) <= MAX_SECONDS:
                    raise fr.Refused("audit", f"retained final limit {limits} outside 1..{MAX_SECONDS}")
                seconds = int(limits[0])
                call = json.loads((stage / "call.json").read_bytes())
                self.run_dirs += [stage, Path(call["run_dir"])]
            else:
                remaining = self.remaining if self.mode == "run" else (self.remaining or MAX_SECONDS + self.reserve)
                seconds = es.limit_for(remaining, time.monotonic() - self.started, self.reserve)
            before["runs"] = [fr.tree_digest(d, True) for d in self.run_dirs]
            if seconds is None:
                self.report["status"] = "no_room"
                self.report["no_room"] = {"remaining": self.remaining, "elapsed": time.monotonic() - self.started}
            else:
                self.set_limit(seconds)
                self.derive()
                self.report["timing"] = {"prelaunch_validation_seconds": time.monotonic() - self.started}
                if self.mode == "plan":
                    self.report["status"] = "plan_ok"
                elif self.mode == "audit":
                    if (stage / "script.tcl").read_bytes() != self.script:
                        raise fr.Refused("audit", "retained final script differs from the re-derived one")
                    self.report["native"] = {"call": call}
                    self.verify(stage)
                    self.report["status"] = "audit_ok"
                else:
                    fr.native.write_new(self.out / "request.json", fr.json_bytes({
                        "remaining_seconds_at_ssh": self.remaining, "reserve_seconds": self.reserve,
                        "elapsed_before_limit": self.report["timing"]["prelaunch_validation_seconds"],
                        "prove_limit_seconds": seconds, "watchdog_seconds": self.a.watchdog,
                        "certificates": self.report["original"]["certificates"]}))
                    fr.native.write_new(self.out / "base-script.tcl", self.original_script)
                    t = time.monotonic()
                    self.launch()
                    self.report["timing"]["native_call_wall_seconds"] = time.monotonic() - t
                    self.verify(stage)
                    self.report["status"] = "completed"
        except fr.Refused as exc:
            self.report["status"], self.report["refusal"] = "refused", {"where": exc.where, "reason": exc.reason}
        except Exception as exc:    # any frozen-code refusal or I/O error is a recorded refusal, never retried
            self.report["status"] = "refused"
            self.report["refusal"] = {"where": "exception", "reason": f"{type(exc).__name__}: {exc}"}
        finally:
            self.close(before)
            data = (json.dumps(self.report, indent=2, sort_keys=True, default=str) + "\n").encode()
            if made_out:
                with (self.out / "result.json").open("xb") as f:
                    f.write(data)
            sys.stdout.write(data.decode())
        return EXIT.get(self.report["status"], 2)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("mode", choices=("run", "audit", "plan"))
    p.add_argument("--ws", required=True)
    p.add_argument("--case", required=True, choices=sorted(CASES))
    p.add_argument("--server-cell", required=True)
    p.add_argument("--remaining", type=float, help="seconds left in the cell's 900 s budget when the ssh call started")
    p.add_argument("--reserve", type=float, default=RESERVE_SECONDS)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--expect", action="append", default=[], help="caller's certified id (gate order; repeatable)")
    g.add_argument("--expect-none", action="store_true", help="caller expects the clean empty set (plain)")
    args = p.parse_args(argv)
    if args.mode != "plan" and not (args.expect or args.expect_none):
        p.error("run/audit need --expect ... or --expect-none")
    if args.mode == "run" and args.remaining is None:
        p.error("run needs --remaining")
    if args.reserve < RESERVE_SECONDS:
        p.error(f"--reserve is at least {RESERVE_SECONDS} s")
    if args.mode == "plan" and not (args.expect or args.expect_none):
        args.expect = None                                        # plan: report the derived set, no cross-check
    return FinalSolve(args).execute()


if __name__ == "__main__":
    raise SystemExit(main())
