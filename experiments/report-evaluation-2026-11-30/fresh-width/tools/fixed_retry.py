#!/usr/bin/env python3
"""Fixed-helper 300 s final-solve diagnostic (RETRY-DIAGNOSTIC.md): ONE connected native solve per invocation.

Run on the EDA server from the frozen worktree; four independent invocations, in parallel. Copy this file
to a directory OUTSIDE the worktree that has no `civ/` folder (e.g. $WS/research-notes/diagnostic/):

  WS=$CIV_SITE_ROOT
  cd $WS/worktrees/flow-integration125 && source $WS/cadencerc >/dev/null 2>&1
  PYTHONPATH=.:src python3 $DIR/fixed_retry.py $WS add plain      [--plan]
  PYTHONPATH=.:src python3 $DIR/fixed_retry.py $WS add certified  [--plan]
  PYTHONPATH=.:src python3 $DIR/fixed_retry.py $WS sw  plain      [--plan]
  PYTHONPATH=.:src python3 $DIR/fixed_retry.py $WS sw  certified  [--plan]

--plan  every check and the derived script; zero Jasper, nothing written (JSON on stdout only).
Output  $WS/artifacts/matched-serv-diagnostic-20261129/<case>-<condition>/ (fresh): result.json,
        original-<stage>-script.tcl (re-derived original bytes), solve/{script.tcl,call.json,launch.marker}.
Exit    0 = plan ok / solve completed and fully re-verified (any verdict); 2 = refused (JSON says where).

What it does (fails closed at every step):
  1. Source: cwd is the worktree, HEAD caa0b0d, `git status --porcelain` empty, civ imported from it.
  2. Original first-pass formal-m2-<case> root: serv_global.checked (code identity, prepared job, guard);
     P0 re-derived with serv_global.p0_state and a native re-read; the retry re-derived from its own
     certificates in their recorded order through serv_global.verify_certificate (never the cached
     summary). The helper list (assume names civ_gh_cert_i, expressions, keys, kinds) must equal the
     recorded one, both stage scripts must equal p_script(job[, helpers]), and both native runs must
     re-read clean with 2P/5E (+ exactly the H assumes for the retry) and their recorded outcomes.
  3. Script: plain = p_script(job) (the P0 bytes), certified = p_script(job, helpers) (the retry bytes);
     the ONE native.policy_line("consumer", 60) block is replaced by policy_line("consumer", 300) and the
     line diff must be exactly `set_prove_time_limit 60s` -> `set_prove_time_limit 300s`.
  4. One runner.run, jobs 2, watchdog --watchdog (default 420 s). cti.launch is mirrored line for line
     rather than called, because its watchdog is fixed at the 150 s consumer value (it would end a 300 s
     prove); `limit=` there only records a limit.
  5. Re-read: run bound to script/label/jobs/watchdog, clean, serv.init context, connected 2P/5E rosters
     (plus exactly the H assumes when certified, none otherwise), no cut (the connected tail errors on
     any stopat), one proof_policy at 300 s engine auto, exactly one connected native record per original
     target, Jasper version equal to the original stages'.
  6. The original cell tree (hashed before any re-derivation) and the original P0/retry run records hash
     identically afterwards; the worktree is still clean at the same HEAD after the call.
No new production feature; no frozen source or original experiment tree is written.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

COMMIT = "caa0b0d"
WORKTREE = "worktrees/flow-integration125"
ORIGINAL_AREA = "artifacts/matched-serv-20261129"
OUT_AREA = "artifacts/matched-serv-diagnostic-20261129"
CASES = {"add": "serv_insn_add", "sw": "serv_insn_sw"}
# The first-pass formal-m2 retry certificates (local cells/formal-m2-*/cell.json retry_certificates.direct).
EXPECTED_CERTIFIED = {"add": {"h_rvfi_valid_core_idle", "h_rvfi_valid_decode_matches_insn"},
                      "sw": {"h_pc_shadow_sync"}}
CONDITIONS = ("plain", "certified")
ORIGINAL_SECONDS, SECONDS = 60, 300
# fresh-width lane (report-evaluation-2026-11-30/fresh-width): the final solve's engine jobs and the runner's
# opt-in width readback. These defaults reproduce the original tool; only bgfw<W>.py changes them.
FINAL_JOBS, WIDTH_READBACK = 2, False


class Refused(Exception):
    def __init__(self, where, reason):
        super().__init__(f"{where}: {reason}")
        self.where, self.reason = where, str(reason)


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def tree_digest(root, top_level_only=False):
    """sha256 over (relative path, content or link target) of every file (run dirs: top-level files only)."""
    root, files = Path(root), {}
    paths = sorted(root.iterdir()) if top_level_only else sorted(root.rglob("*"))
    for p in paths:
        if p.is_symlink():
            files[str(p.relative_to(root))] = "link:" + os.readlink(p)
        elif p.is_file():
            files[str(p.relative_to(root))] = sha_bytes(p.read_bytes())
    return {"sha256": sha_bytes(json.dumps(files, sort_keys=True).encode()), "files": len(files)}


def git_state(wt):
    head = subprocess.run(["git", "-C", str(wt), "rev-parse", "HEAD"], capture_output=True, text=True)
    status = subprocess.run(["git", "-C", str(wt), "status", "--porcelain"], capture_output=True, text=True)
    if head.returncode or status.returncode:
        raise Refused("source", "git rev-parse/status failed")
    return {"head": head.stdout.strip(), "clean": status.stdout == "",
            "porcelain_lines": len(status.stdout.splitlines())}


def first_event(row):
    return (row.get("native_events") or [{}])[0]


class Diagnostic:
    def __init__(self, args):
        self.a = args
        self.ws = Path(args.ws).resolve()
        self.wt = (self.ws / WORKTREE).resolve()
        self.cell = self.ws / ORIGINAL_AREA / f"formal-m2-{args.case}"
        self.out = self.ws / OUT_AREA / f"{args.case}-{args.condition}"
        self.certified = args.condition == "certified"
        self.started = time.monotonic()
        self.run_dirs = []
        self.report = {"diagnostic": "RETRY-DIAGNOSTIC.md fixed-helper final solve", "case": args.case,
                       "case_id": CASES[args.case], "condition": args.condition,
                       "mode": "plan" if args.plan else "run", "prove_limit_seconds": SECONDS,
                       "watchdog_seconds": args.watchdog, "engine_jobs": FINAL_JOBS, "original_cell": str(self.cell),
                       "out": str(self.out), "launched": False, "status": None}

    # --- 1. source and imports -----------------------------------------------------------------
    def imports(self):
        if Path.cwd().resolve() != self.wt:
            raise Refused("source", f"run from {self.wt} with PYTHONPATH=.:src, not {Path.cwd()}")
        state = git_state(self.wt)
        if not state["head"].startswith(COMMIT) or not state["clean"]:
            raise Refused("source", f"worktree is not clean {COMMIT}: {state}")
        self.report["source"] = state
        global sg, cti, native, h, serv_helper, runner, helper_flow, digest, json_bytes
        from civ import serv_global as sg, serv_cti as cti, serv_hierarchy_native as native
        from civ import serv_hierarchy as h, serv_helper, runner, helper_flow
        from civ.generation import digest, json_bytes
        here = Path(sg.__file__).resolve()
        if not here.is_relative_to(self.wt / "src"):
            raise Refused("source", f"civ imported from {here}, not the frozen worktree")
        if cti.LIMIT != ORIGINAL_SECONDS or cti.BUDGET["engine_jobs"] != 2:
            raise Refused("source", f"unexpected consumer policy {cti.BUDGET}")
        if not (self.ws / "cadencerc").is_file():
            raise Refused("source", f"no course setup {self.ws / 'cadencerc'}")
        state["civ"] = str(here.parent)

    # --- 2. the original first-pass formal-m2 run, re-derived -----------------------------------
    def original_stage(self, stage, helpers):
        """Re-read one original stage natively; returns (re-derived targets, Jasper version, native result)."""
        stage_dir = self.root / stage
        cls = json.loads((stage_dir / "classification.json").read_bytes())
        if cti.sha(stage_dir / "script.tcl") != digest(sg.p_script(self.job, helpers)):
            raise Refused(f"original:{stage}", "script bytes differ from p_script re-derived now")
        result, manifest = cti.reread(stage_dir)
        problems, version = sg.connected_checks(result, manifest, stage_dir / "script.tcl", sg.label(self.job, stage))
        events = result.get("events") or []
        if helpers:
            problems += cti.roster_problems(events, list(h.TARGETS.values()),
                                            list(h.ASSUMPTIONS) + [cti.embedded(x["assume"]) for x in helpers])
        if problems:
            raise Refused(f"original:{stage}", f"native run does not re-derive cleanly: {problems}")
        targets = sg.target_outcomes(events, problems, "proved_under_certified_h" if helpers else "proved")
        recorded = {t: r.get("outcome") for t, r in (cls.get("targets") or {}).items()}
        again = {t: r["outcome"] for t, r in targets.items()}
        if (recorded != again or cls.get("run_id") != result["run_id"] or cls.get("problems")
                or cls.get("jasper_version") != version):
            raise Refused(f"original:{stage}", f"recorded {recorded}/{cls.get('run_id')} vs re-derived "
                                               f"{again}/{result['run_id']}")
        return targets, version, result

    def originals(self):
        self.root = self.cell / "root"
        self.api = sg.request_api()
        record, self.job = sg.checked(self.root, self.api)
        if Path(record["workspace"]) != self.ws:
            raise Refused("original", f"workspace {record['workspace']} is not {self.ws}")
        if "parent" in record or native.job_record(self.job)["case_id"] != CASES[self.a.case]:
            raise Refused("original", "not the root run of this case")
        self.workspace = record["workspace"]
        state = sg.p0_state(self.root, self.job)            # P0 script bytes, run, rosters, policy, version
        p0_targets, p0_version, p0_run = self.original_stage("p0", ())
        if state["run_id"] != p0_run["run_id"] or state["problems"]:
            raise Refused("original:p0", "p0_state disagrees with the native re-read")
        retry_cls = json.loads((self.root / "retry" / "classification.json").read_bytes())
        certs = retry_cls.get("certificates")
        if not isinstance(certs, list) or not 1 <= len(certs) <= sg.MAX_HELPERS or retry_cls.get("route"):
            raise Refused("original:retry", f"certificate list malformed or routed: {retry_cls.get('route')}")
        helpers, provenance = [], []
        for i, cert in enumerate(certs, 1):                 # exact recorded order; re-derived, never trusted
            binding = cert.get("binding") or {}
            if cert.get("kind") != "direct_global" or cert.get("route") or binding.get("route"):
                raise Refused("original:retry", f"certificate {i} is not a natural direct_global certificate")
            identity = sg.verify_certificate(self.job, self.workspace, cert, self.api)
            direct = sg.revalidate_helper(self.job, self.workspace, binding["global_run_dir"],
                                          binding["candidate_id"], self.api)["direct"] or {}
            if (direct.get("verdict") != "proved_global" or direct.get("route")
                    or (direct.get("policy") or {}).get("prove_seconds") != ORIGINAL_SECONDS):
                raise Refused("original:retry", f"certificate {i} has no natural 60 s direct proof")
            helpers.append({"assume": f"civ_gh_cert_{i}", "expression": identity["expression"],
                            "helper_key": cert["helper_key"], "kind": cert["kind"]})
            provenance.append({"assume": f"civ_gh_cert_{i}", "candidate_id": binding["candidate_id"],
                               "global_run_dir": binding["global_run_dir"], "helper_key": cert["helper_key"],
                               "expression": identity["expression"], "direct_verdict": direct.get("verdict"),
                               "direct_run_id": direct.get("run_id")})
        if helpers != retry_cls.get("helpers"):
            raise Refused("original:retry", "re-derived helper list differs from the recorded retry helpers")
        ids = [p["candidate_id"] for p in provenance]
        if set(ids) != EXPECTED_CERTIFIED[self.a.case] or len(ids) != len(set(ids)):
            raise Refused("original:retry", f"certified set {ids} is not the first-pass formal-m2 set")
        if any(Path(p["global_run_dir"]).resolve() != self.root.resolve() for p in provenance):
            raise Refused("original:retry", "a certificate comes from another run")
        retry_targets, retry_version, retry_run = self.original_stage("retry", helpers)
        if p0_version != retry_version:
            raise Refused("original", f"P0 and retry Jasper versions differ: {p0_version} / {retry_version}")
        self.helpers = helpers if self.certified else []
        self.version = p0_version
        self.run_dirs = [Path(p0_run["run_dir"]), Path(retry_run["run_dir"])]

        def brief(targets, run):
            return {"run_id": run["run_id"],
                    "targets": {t: {"outcome": r["outcome"], "status": r["status"],
                                    "native_time": first_event(r).get("time")} for t, r in targets.items()}}
        self.report["original"] = {
            "global_run_dir": str(self.root), "jasper_version": p0_version, "prove_limit_seconds": ORIGINAL_SECONDS,
            "p0": brief(p0_targets, p0_run), "retry": brief(retry_targets, retry_run), "certificates": provenance,
            "assumed_in_this_condition": [p["assume"] for p in provenance] if self.certified else []}

    # --- 3. the 300 s script -----------------------------------------------------------------------
    def derive(self):
        original = sg.p_script(self.job, self.helpers)
        stage = "retry" if self.certified else "p0"
        if (self.root / stage / "script.tcl").read_bytes() != original:
            raise Refused("script", f"re-derived original differs from the {stage} stage bytes")
        old = "\n".join(native.policy_line("consumer", ORIGINAL_SECONDS)) + "\n"
        new = "\n".join(native.policy_line("consumer", SECONDS)) + "\n"
        text = original.decode()
        if text.count(old) != 1 or len(sg.PROVE_LIMIT.findall(text)) != 1:
            raise Refused("script", "the consumer policy block is not unique in the original script")
        script = text.replace(old, new).encode()
        a, b = text.split("\n"), script.decode().split("\n")
        diff = [{"line": i + 1, "before": x, "after": y} for i, (x, y) in enumerate(zip(a, b)) if x != y]
        if (len(a) != len(b) or len(diff) != 1
                or diff[0]["before"] != f"set_prove_time_limit {ORIGINAL_SECONDS}s"
                or diff[0]["after"] != f"set_prove_time_limit {SECONDS}s"
                or sg.PROVE_LIMIT.findall(script.decode()) != [str(SECONDS)]):
            raise Refused("script", f"policy substitution is not the single prove-limit line: {diff}")
        self.original_script, self.script, self.stage_name = original, script, stage
        self.label = sg.label(self.job, f"diag300_{self.a.condition}")
        self.report["script"] = {"original_stage": stage, "original_sha256": digest(original),
                                 "sha256": digest(script), "diff": diff, "lines": len(b), "label": self.label}

    # --- 4. one native solve (cti.launch, with an explicit watchdog) --------------------------------
    def launch(self):
        stage_dir = self.out / "solve"
        stage_dir.mkdir()
        native.write_new(stage_dir / "script.tcl", self.script)
        fd = os.open(stage_dir / "launch.marker", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        self.report["launched"] = True
        result = runner.run(stage_dir / "script.tcl", self.label, timeout=self.a.watchdog,
                            jobs=FINAL_JOBS, workspace_root=str(self.ws),
                            queue_timeout=native.QUEUE_TIMEOUT_SECONDS,
                            **({"width_readback": True} if WIDTH_READBACK else {}))
        manifest_path = Path(result["run_dir"]) / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes()) if manifest_path.is_file() else {}
        call = {"run_id": result["run_id"], "run_dir": result["run_dir"], "label": manifest.get("label"),
                "outcome": result["outcome"], "returncode": result["returncode"], "error": result.get("error"),
                "elapsed_seconds_including_queue": result["elapsed_seconds"],
                "queue_seconds": manifest.get("queue_seconds"), "drain_seconds": result.get("drain_seconds"),
                "engine_jobs": manifest.get("engine_jobs"), "watchdog_seconds": manifest.get("watchdog_seconds"),
                "prove_limit_seconds": SECONDS, "script_sha256": manifest.get("script_sha256"),
                "sources_changed": result.get("sources_changed"), "clean": helper_flow.clean_result(result)}
        native.write_new(stage_dir / "call.json", json_bytes(call))
        self.report["native"] = {"call": call, "hostname": manifest.get("hostname")}
        return stage_dir

    # --- 5. re-read and verify ---------------------------------------------------------------------
    def verify(self, stage_dir):
        try:
            result, manifest = cti.reread(stage_dir)
        except (cti.Refused, OSError, ValueError, KeyError) as exc:
            raise Refused("verify", f"run cannot be re-read clean: {exc}")
        problems = []
        if (manifest.get("run_id") != result.get("run_id") or manifest.get("label") != self.label
                or Path(str(manifest.get("script", ""))).resolve() != (stage_dir / "script.tcl").resolve()
                or manifest.get("script_sha256") != digest(self.script) or manifest.get("engine_jobs") != FINAL_JOBS
                or float(manifest.get("watchdog_seconds", -1)) != float(self.a.watchdog)):
            problems.append(f"run manifest is not bound to this script, label, jobs {FINAL_JOBS} and watchdog")
        if WIDTH_READBACK:      # fresh-width lane: launch.tcl, Jasper readback and jg.log agree with FINAL_JOBS
            import fwwidth
            self.report["width"] = fwwidth.evidence(str(manifest.get("run_dir", "")), FINAL_JOBS)
            problems += self.report["width"]["problems"]
        events = result.get("events") or []
        for name, check in (("serv_context", lambda: serv_helper.check_native(result, native.descriptor(), "global")),
                            ("rosters", lambda: h.check_rosters(events, "connected"))):
            try:
                check()
            except (OSError, ValueError, KeyError) as exc:
                problems.append(f"{name}: {exc}")
        if not native.policy_ok(result, "consumer", SECONDS):
            problems.append(f"native proof policy is not one consumer record at {SECONDS} s, engine auto")
        if any(e.get("event") in ("tool_error", "h_trace_error") for e in events):
            problems.append("native tool or trace-export error event")
        assumes = list(h.ASSUMPTIONS) + [cti.embedded(x["assume"]) for x in self.helpers]
        if self.helpers:
            problems += cti.roster_problems(events, list(h.TARGETS.values()), assumes)
        elif any(e.get("event") == "cti_rosters" for e in events):
            problems.append("a plain solve carries an assumed-helper roster")
        rows = [e for e in events if e.get("event") == "property"]
        if (sorted(e.get("property") for e in rows) != sorted(h.TARGETS.values())
                or any(e.get("query_kind") != sg.P_KIND for e in rows)):
            problems.append("native property records are not exactly one connected record per original target")
        try:
            version = native.jasper_version(result)
        except (OSError, ValueError, KeyError) as exc:
            version = None
            problems.append(f"jasper version: {exc}")
        if version != self.version:
            problems.append(f"Jasper version {version!r} differs from the original {self.version!r}")
        targets = sg.target_outcomes(events, problems, "proved_under_certified_h" if self.helpers else "proved")
        policy = [e for e in events if e.get("event") == "proof_policy"]
        self.report["native"].update({
            "run_id": result["run_id"], "jasper_version": version, "problems": problems,
            "proof_policy": [{k: e.get(k) for k in ("purpose", "prove_time_limit", "engine_mode")} for e in policy],
            "rosters": {"asserts": 2, "assumes": len(assumes), "helper_assumes": [x["assume"] for x in self.helpers]}})
        self.report["targets"] = {t: {"property": r["property"], "status": r["status"], "outcome": r["outcome"],
                                      "native_problem": r["native_problem"],
                                      **{k: first_event(r).get(k) for k in ("raw_reason", "time", "engine",
                                                                            "trace_length")}}
                                  for t, r in targets.items()}
        self.report["whole_case_proved"] = not problems and all(
            r["outcome"] in ("proved", "proved_under_certified_h") for r in targets.values())
        if problems:
            raise Refused("verify", f"native run does not verify: {problems}")

    # --- driver ------------------------------------------------------------------------------------
    def run(self):
        before, made_out = None, False
        try:
            if self.out.exists():
                raise Refused("output", "output directory exists; every diagnostic solve runs once")
            if not self.a.plan:
                self.out.parent.mkdir(parents=True, exist_ok=True)
                try:
                    self.out.mkdir()
                except FileExistsError:
                    raise Refused("output", "output directory appeared concurrently; not reused")
                made_out = True
            self.imports()
            if not (self.cell / "root" / "flow.json").is_file():
                raise Refused("original", f"no original global run under {self.cell}")
            before = {"cell": tree_digest(self.cell), "runs": []}     # before any re-derivation reads it
            self.originals()
            before["runs"] = [tree_digest(d, True) for d in self.run_dirs]
            self.derive()
            self.report["timing"] = {"prelaunch_validation_seconds": time.monotonic() - self.started}
            if self.a.plan:
                self.report["status"] = "plan_ok"
            else:
                native.write_new(self.out / f"original-{self.stage_name}-script.tcl", self.original_script)
                t = time.monotonic()
                stage_dir = self.launch()
                self.report["timing"]["native_call_wall_seconds"] = time.monotonic() - t
                self.verify(stage_dir)
                self.report["status"] = "completed"
        except Refused as exc:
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
        return 0 if self.report["status"] in ("completed", "plan_ok") else 2

    def close(self, before):
        def refuse(where, reason):
            if self.report["status"] != "refused":
                self.report["status"], self.report["refusal"] = "refused", {"where": where, "reason": reason}
        if before is not None:
            after = {"cell": tree_digest(self.cell), "runs": [tree_digest(d, True) for d in self.run_dirs]}
            if len(after["runs"]) != len(before["runs"]):
                after["runs"] = before["runs"] = []                 # originals() did not finish
            self.report["immutability"] = {"before": before, "after": after, "unchanged": before == after}
            if before != after:
                refuse("immutability", "an original tree or run record changed")
        if "source" in self.report:
            try:
                end = git_state(self.wt)
            except Refused as exc:
                end = {"error": exc.reason}
            self.report["source_after"] = end
            if not end.get("clean") or end.get("head") != self.report["source"]["head"]:
                refuse("source", "worktree changed during the call")
        self.report["timing"] = dict(self.report.get("timing") or {}, total_seconds=time.monotonic() - self.started)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("ws", help="the server workspace root (final_project)")
    p.add_argument("case", choices=sorted(CASES))
    p.add_argument("condition", choices=CONDITIONS)
    p.add_argument("--plan", action="store_true", help="validate and derive only: zero Jasper, nothing written")
    p.add_argument("--watchdog", type=float, default=420.0, help="whole-call runner watchdog (>= 360 s)")
    args = p.parse_args(argv)
    if not args.watchdog >= SECONDS + 60:
        p.error(f"--watchdog must be at least {SECONDS + 60} s")
    return Diagnostic(args).run()


if __name__ == "__main__":
    raise SystemExit(main())
