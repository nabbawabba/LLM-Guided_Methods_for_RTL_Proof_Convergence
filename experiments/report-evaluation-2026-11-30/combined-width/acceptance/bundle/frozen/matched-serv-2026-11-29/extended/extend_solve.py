#!/usr/bin/env python3
"""EXTENDED-POLICY.md: ONE appended connected original-property solve on THIS run's verified retry certificates.

Server-side tool. Staged unchanged, together with review/fixed_retry.py (imported here, not copied), in
$WS/artifacts/matched-serv-extended-20261129/tools/, and called by extended/ext_cell.py from the frozen worktree:

  cd $WS/worktrees/flow-integration125 && source $WS/cadencerc >/dev/null 2>&1
  PYTHONPATH=.:src python3 $TOOLS/extend_solve.py run   --ws $WS --case sw --server-cell <cell> --remaining <s>
  PYTHONPATH=.:src python3 $TOOLS/extend_solve.py audit --ws $WS --case sw --server-cell <cell>
  PYTHONPATH=.:src python3 $TOOLS/extend_solve.py plan  --ws $WS --case sw --server-cell <cell> [--remaining <s>]

run    the re-derivation below, then prove limit L = min(300, floor(remaining - own elapsed - reserve)); L < 1 is
       status no_room (no Jasper, exit 3). Otherwise one native solve in <cell>/extend/solve (fresh directory).
audit  read-only: the same re-derivation, L read back from the retained script, the retained run re-verified.
plan   read-only: re-derivation and the derived script only; zero Jasper, nothing written. It may be pointed at
       any completed root with a pending retry (e.g. a primary formal-m2 cell) as a zero-Jasper smoke check.

Re-derivation (generic: no candidate list; direct and modular certificates alike), fail closed:
  serv_global.checked on <cell>/root (code identity, prepared job, guard; root run only); the retry's recorded
  certificates, in recorded order, each through serv_global.verify_certificate (modular ones through
  verify_modular), none with a forced or short-budget route, every binding in this root; the helper list
  (civ_gh_cert_i, expressions, keys, kinds) equal to the recorded one; retry script == p_script(job, helpers);
  the retry run re-read clean with its rosters, outcomes and version; at least one original target pending and
  none violated. The extension script is the retry script with ONLY its 60 s `set_prove_time_limit` replaced by
  L. After the solve, fixed_retry.Diagnostic.verify (run binding, serv.init, 2P/5E + exactly these H, one
  policy record at L, one connected record per target, same Jasper version). Exit 0 ok, 2 refused, 3 no_room.
"""

import argparse
import json
import math
from pathlib import Path
import sys
import time

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_DIR))                      # server: the staged fixed_retry.py beside this file
sys.path.append(str(_DIR.parent / "review"))       # local tests only: matched-serv-2026-11-29/review
import fixed_retry as fr  # noqa: E402

MAX_SECONDS = 300
RESERVE_SECONDS = 30.0
MIN_SECONDS = 1
WATCHDOG_MARGIN = 120          # runner watchdog = L + this (load, export, report); must exceed L
MODES = ("run", "audit", "plan")
EXIT = {"completed": 0, "plan_ok": 0, "audit_ok": 0, "no_room": 3}


def limit_for(remaining, elapsed, reserve=RESERVE_SECONDS):
    """Prove limit for a solve dispatched now: min(300, floor(remaining - elapsed - reserve)), or None (no room)."""
    if remaining is None or not math.isfinite(remaining) or not math.isfinite(elapsed):
        return None
    seconds = min(MAX_SECONDS, math.floor(remaining - elapsed - reserve))
    return seconds if seconds >= MIN_SECONDS else None


def swap(original, seconds, policy_line):
    """The original script with only its consumer prove-limit line set to `seconds`; refused otherwise."""
    old = "\n".join(policy_line("consumer", fr.ORIGINAL_SECONDS)) + "\n"
    new = "\n".join(policy_line("consumer", seconds)) + "\n"
    text = original.decode()
    if text.count(old) != 1 or text.count("set_prove_time_limit ") != 1:
        raise fr.Refused("script", "the consumer policy block is not unique in the retry script")
    script = text.replace(old, new)
    a, b = text.split("\n"), script.split("\n")
    diff = [{"line": i + 1, "before": x, "after": y} for i, (x, y) in enumerate(zip(a, b)) if x != y]
    expected = [] if seconds == fr.ORIGINAL_SECONDS else [
        (f"set_prove_time_limit {fr.ORIGINAL_SECONDS}s", f"set_prove_time_limit {seconds}s")]
    if len(a) != len(b) or [(d["before"], d["after"]) for d in diff] != expected:
        raise fr.Refused("script", f"policy substitution is not the single prove-limit line: {diff}")
    return script.encode(), diff


class Extension(fr.Diagnostic):
    def __init__(self, args):
        super().__init__(argparse.Namespace(ws=args.ws, case=args.case, condition="certified",
                                            plan=args.mode != "run", watchdog=None))
        self.mode, self.remaining, self.reserve = args.mode, args.remaining, args.reserve
        self.server_cell = Path(args.server_cell).resolve()
        self.cell = self.server_cell / "root"          # hashed before/after by Diagnostic.close
        self.out = self.server_cell / "extend"
        self.report.update({"diagnostic": "EXTENDED-POLICY.md appended connected solve", "mode": args.mode,
                            "server_cell": str(self.server_cell), "original_cell": str(self.cell),
                            "out": str(self.out), "remaining_seconds": args.remaining, "reserve_seconds": args.reserve,
                            "max_seconds": MAX_SECONDS, "prove_limit_seconds": None, "watchdog_seconds": None,
                            "fixed_retry": {"path": str(Path(fr.__file__).resolve()),
                                            "sha256": fr.sha_bytes(Path(fr.__file__).read_bytes())}})

    def originals(self):
        sg, native = fr.sg, fr.native
        self.root = self.cell
        self.api = sg.request_api()
        record, self.job = sg.checked(self.root, self.api)
        if Path(record["workspace"]) != self.ws or "parent" in record:
            raise fr.Refused("original", "not a root run in this workspace")
        if native.job_record(self.job)["case_id"] != fr.CASES[self.a.case]:
            raise fr.Refused("original", "job case differs")
        self.workspace = record["workspace"]
        retry_cls = json.loads((self.root / "retry" / "classification.json").read_bytes())
        certs = retry_cls.get("certificates")
        if not isinstance(certs, list) or not 1 <= len(certs) <= sg.MAX_HELPERS or retry_cls.get("route"):
            raise fr.Refused("original:retry", f"no verified certificate list, or a routed retry: {retry_cls.get('route')}")
        helpers, provenance = [], []
        for i, cert in enumerate(certs, 1):            # exact recorded order; re-derived, never trusted
            binding = cert.get("binding") or {}
            if cert.get("route") or binding.get("route"):
                raise fr.Refused("original:retry", f"certificate {i} carries a forced or short-budget route")
            if Path(str(binding.get("global_run_dir", ""))).resolve() != self.root.resolve():
                raise fr.Refused("original:retry", f"certificate {i} is not bound to this run")
            identity = sg.verify_certificate(self.job, self.workspace, cert, self.api)
            entry = {"assume": f"civ_gh_cert_{i}", "kind": cert.get("kind"), "candidate_id": binding.get("candidate_id"),
                     "helper_key": cert["helper_key"], "expression": identity["expression"],
                     "certificate_sha256": fr.sha_bytes(fr.json_bytes(cert))}
            if cert.get("kind") == "direct_global":
                direct = sg.revalidate_helper(self.job, self.workspace, binding["global_run_dir"],
                                              binding["candidate_id"], self.api)["direct"] or {}
                if (direct.get("verdict") != "proved_global" or direct.get("route")
                        or (direct.get("policy") or {}).get("prove_seconds") != fr.ORIGINAL_SECONDS):
                    raise fr.Refused("original:retry", f"certificate {i} has no ordinary 60 s direct proof")
                entry["direct_run_id"] = direct.get("run_id")
            helpers.append({"assume": entry["assume"], "expression": identity["expression"],
                            "helper_key": cert["helper_key"], "kind": cert["kind"]})
            provenance.append(entry)
        if helpers != retry_cls.get("helpers") or len({x["helper_key"] for x in helpers}) != len(helpers):
            raise fr.Refused("original:retry", "re-derived helper list differs from the recorded retry helpers")
        targets, version, run = self.original_stage("retry", helpers)
        outcomes = {t: r["outcome"] for t, r in targets.items()}
        if any(o in ("original_violation", "error") for o in outcomes.values()) or "pending" not in outcomes.values():
            raise fr.Refused("original:retry", f"no extension: retry outcomes {outcomes}")
        self.helpers, self.version, self.run_dirs = helpers, version, [Path(run["run_dir"])]
        self.report["original"] = {
            "global_run_dir": str(self.root), "jasper_version": version, "prove_limit_seconds": fr.ORIGINAL_SECONDS,
            "retry": {"run_id": run["run_id"],
                      "targets": {t: {"outcome": r["outcome"], "status": r["status"],
                                      "native_time": fr.first_event(r).get("time")} for t, r in targets.items()}},
            "certificates": provenance}

    def set_limit(self, seconds):
        fr.SECONDS = seconds                            # read by Diagnostic.verify (policy record at L)
        self.a.watchdog = float(seconds + WATCHDOG_MARGIN)
        self.report.update(prove_limit_seconds=seconds, watchdog_seconds=self.a.watchdog)

    def derive(self):
        sg = fr.sg
        original = sg.p_script(self.job, self.helpers)
        if (self.root / "retry" / "script.tcl").read_bytes() != original:
            raise fr.Refused("script", "re-derived retry script differs from the retained retry script")
        self.script, diff = swap(original, fr.SECONDS, fr.native.policy_line)
        if sg.PROVE_LIMIT.findall(self.script.decode()) != [str(fr.SECONDS)]:
            raise fr.Refused("script", "derived script does not carry exactly the limit L")
        self.original_script, self.stage_name = original, "retry"
        self.label = sg.label(self.job, "extend")
        self.report["script"] = {"original_stage": "retry", "original_sha256": fr.digest(original),
                                 "sha256": fr.digest(self.script), "diff": diff, "label": self.label}

    def execute(self):
        before, made_out, stage = None, False, self.out / "solve"
        try:
            if self.mode == "run":
                if self.out.exists():
                    raise fr.Refused("output", "an extension already exists for this cell; it runs at most once")
                self.out.mkdir()
                made_out = True
            elif self.mode == "audit" and not (stage / "call.json").is_file():
                raise fr.Refused("audit", "no retained extension solve")
            self.imports()
            if not (self.cell / "flow.json").is_file():
                raise fr.Refused("original", f"no global run under {self.cell}")
            before = {"cell": fr.tree_digest(self.cell), "runs": []}
            self.originals()
            if self.mode == "audit":
                limits = fr.sg.PROVE_LIMIT.findall((stage / "script.tcl").read_text())
                if len(limits) != 1 or not MIN_SECONDS <= int(limits[0]) <= MAX_SECONDS:
                    raise fr.Refused("audit", f"retained extension limit {limits} outside 1..{MAX_SECONDS}")
                seconds = int(limits[0])
                call = json.loads((stage / "call.json").read_bytes())
                self.run_dirs += [stage, Path(call["run_dir"])]
            else:
                remaining = self.remaining if self.mode == "run" else (self.remaining or MAX_SECONDS + self.reserve)
                seconds = limit_for(remaining, time.monotonic() - self.started, self.reserve)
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
                        raise fr.Refused("audit", "retained extension script differs from the re-derived one")
                    self.report["native"] = {"call": call}
                    self.verify(stage)
                    self.report["status"] = "audit_ok"
                else:
                    fr.native.write_new(self.out / "request.json", fr.json_bytes({
                        "remaining_seconds_at_ssh": self.remaining, "reserve_seconds": self.reserve,
                        "elapsed_before_limit": self.report["timing"]["prelaunch_validation_seconds"],
                        "prove_limit_seconds": seconds, "watchdog_seconds": self.a.watchdog}))
                    fr.native.write_new(self.out / "original-retry-script.tcl", self.original_script)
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
            data = (json.dumps(self.report, indent=2, sort_keys=True) + "\n").encode()
            if made_out:
                with (self.out / "result.json").open("xb") as f:
                    f.write(data)
            sys.stdout.write(data.decode())
        return EXIT.get(self.report["status"], 2)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("mode", choices=MODES)
    p.add_argument("--ws", required=True, help="the server workspace root (final_project)")
    p.add_argument("--case", required=True, choices=sorted(fr.CASES))
    p.add_argument("--server-cell", required=True, help="the cell directory holding root/ (this run)")
    p.add_argument("--remaining", type=float, help="seconds left in the cell's budget when the ssh call started")
    p.add_argument("--reserve", type=float, default=RESERVE_SECONDS)
    args = p.parse_args(argv)
    if args.mode == "run" and args.remaining is None:
        p.error("run needs --remaining")
    if args.reserve < RESERVE_SECONDS:
        p.error(f"--reserve is at least {RESERVE_SECONDS} s")
    return Extension(args).execute()


if __name__ == "__main__":
    raise SystemExit(main())
