#!/usr/bin/env python3
"""Launch ONE matched SERV cell (arm BH or M2) on one EDA host, sequentially, under one wall budget.

External launcher only. It drives the frozen civ pipelines on the server (`serv_hierarchy_native`,
`serv_global`, `serv_helper_request`, `serv_bc_loop`) over ssh and runs every model turn locally through
the existing measured provider (`civ.measured_claude_provider`) of the identical local peer. It edits no
source, no frozen tree and no Git state, and it never kills a remote process.

Arms (both share the identical global prefix; see README.md):
  BH  init(strengthen, SST2) -> p0 -> sst -> bundle -> request -> ONE fresh H turn (<= 2 H) -> gate
      -> h-proof per eligible H, one at a time -> once-only retry under the direct certificates.
  M2  the same prefix and direct proofs; then, for each eligible H whose direct proof is natively
      `pending_global`, the existing NATURAL Q=H loop (`serv_bc_loop init --goal-*`, no forced or
      trigger-control flag, default <= 2 C rounds) on the job's boundary; the loop itself classifies scope
      and eligibility before any native call. A `h_certified_by_decomposition` certificate is verified
      (`verify-modular`) and the once-only retry then assumes exactly the modular certificates plus the
      direct `proved_global` ones. No pending H -> M2 records `no_natural_modular_entry` and runs the same
      direct retry as BH (that is the natural outcome, labelled, not a silent conversion).

Clock: t0 is taken immediately before the first native solve (P0). Everything after it counts against
the budget: native calls, ssh/scp transport, model turns, local bookkeeping. A step is started only while
time remains; a native step already running is never interrupted (its overrun is recorded). Model turns
get min(--model-timeout, remaining) seconds. Targets count as proved within budget only if the stage that
proved them ended before the deadline and the read-only `summary` re-derivation agrees.

No experiment is run by writing this file; the operator launches it.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shlex
import shutil
import subprocess
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
MATCHED = HERE.parent                                      # <final project>/matched-serv-2026-11-29
DEFAULTS = {
    "fp": "",
    "worktree": "worktrees/flow-integration125",
    "commit": "caa0b0d",
    "server_area": "artifacts/matched-serv-20261129",
    "peer": str(MATCHED / "peer"),
    "cells": str(MATCHED / "cells"),
    "claude": os.environ.get("CIV_CLAUDE_BIN") or shutil.which("claude") or "claude",
}
ARMS = ("BH", "M2")
MODEL, EFFORT, ORIGIN = "claude-opus-5-5", "high", "claude-cli:claude-opus-5-5"
NATURAL_CERTIFIED = "h_certified_by_decomposition"
INELIGIBLE = ("unresolved_h_scope", "unresolved_q_eq_h_ineligible")
MAX_H = 2                       # serv_global.MAX_HELPERS; also the request's candidate bound
MAX_LOOP_STEPS = 16             # far above <= 2 C rounds; a bound against a runaway controller
CELL_ID_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789-_")


class CellStop(Exception):
    """A recorded end of the cell (refusal, budget, transport); never retried by this launcher."""

    def __init__(self, outcome, **details):
        super().__init__(outcome)
        self.outcome, self.details = outcome, details


def site_root():
    try:
        root = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
    except OSError:
        root = ""
    if not root.startswith("/"):
        raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
    return root


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sha256_tree(root):
    root = Path(root)
    return {str(p.relative_to(root)): sha256_file(p) for p in sorted(root.rglob("*")) if p.is_file()}


class Cell:
    def __init__(self, args):
        self.a = args
        args.fp = args.fp or site_root()
        self.fp = PurePosixPath(args.fp)
        self.wt = self.fp / args.worktree
        self.r = self.fp / args.server_area / args.cell
        self.local = Path(args.cells).resolve() / args.cell
        self.peer = Path(args.peer).resolve()
        self.session = str(uuid.uuid4())
        self.seq = 0
        self.t0 = None
        self.deadline = None
        self.record = {"cell": args.cell, "host": args.host, "case": args.case, "arm": args.arm,
                       "boundary": args.boundary, "budget_seconds": args.budget, "session_id": self.session,
                       "model": MODEL, "effort": EFFORT, "helper_objective": args.helper_objective,
                       "server_cell": str(self.r), "worktree": str(self.wt), "expected_commit": args.commit,
                       "stages": {}, "helpers": {}, "modular": {}, "targets": {}, "overruns": [],
                       "outcome": None}

    # --- bookkeeping ---------------------------------------------------------------------------
    def now(self):
        return None if self.t0 is None else time.monotonic() - self.t0

    def remaining(self):
        return None if self.deadline is None else self.deadline - time.monotonic()

    def telemetry(self, row):
        row = dict(row, seq=self.seq, t_rel=self.now(), utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        with (self.local / "telemetry.jsonl").open("a") as f:
            f.write(json.dumps(row, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def save(self):
        tmp = self.local / "cell.json.tmp"
        tmp.write_text(json.dumps(self.record, indent=2, sort_keys=True) + "\n")
        tmp.replace(self.local / "cell.json")

    def require_time(self, what):
        left = self.remaining()
        if left is not None and left <= 0:
            raise CellStop("budget_exhausted", before=what, over_seconds=-left)
        return left

    def after_step(self, label, end_mono):
        if self.deadline is not None and end_mono > self.deadline:
            over = end_mono - self.deadline
            self.record["overruns"].append({"step": label, "over_seconds": over})
            self.telemetry({"kind": "overrun", "label": label, "over_seconds": over})

    # --- transport -----------------------------------------------------------------------------
    def ssh(self, label, shell, stdin=None, timeout=None, check=True):
        """One ssh call; bash on the server. Local timeout ends only the local client, never remote work."""
        self.seq += 1
        argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", self.a.host, "bash -c " + shlex.quote(shell)]
        started = time.monotonic()
        try:
            proc = subprocess.run(argv, input=stdin, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            self.telemetry({"kind": "ssh", "label": label, "wall": time.monotonic() - started, "timed_out": True})
            raise CellStop("transport_uncertain", step=label,
                           note="local ssh client timed out; remote work (if any) was left running, not killed")
        end = time.monotonic()
        self.telemetry({"kind": "ssh", "label": label, "wall": end - started, "rc": proc.returncode,
                        "stdout_bytes": len(proc.stdout), "stderr_tail": proc.stderr.decode(errors="replace")[-800:]})
        if check and proc.returncode != 0:
            raise CellStop("transport_failed", step=label, rc=proc.returncode,
                           stderr=proc.stderr.decode(errors="replace")[-2000:])
        return proc, started, end

    def civ(self, label, module, args, timeout):
        """One frozen civ CLI call on the server; outputs kept in <cell>/.launcher, rc and load recorded."""
        base = f"{self.r}/.launcher/{self.seq + 1:03d}-{label}"   # ssh() below takes this sequence number
        q = shlex.quote
        shell = (f"cd {q(str(self.wt))} || exit 97; source {q(str(self.fp / 'cadencerc'))} >/dev/null 2>&1; "
                 f"echo LOAD=$(cat /proc/loadavg); "
                 f"PYTHONPATH=.:src nohup python3 -m {module} {' '.join(q(str(a)) for a in args)} "
                 f"> {q(base + '.out')} 2> {q(base + '.err')} < /dev/null; rc=$?; echo $rc > {q(base + '.rc')}; "
                 f"echo RC=$rc; cat {q(base + '.out')}; cat {q(base + '.err')} >&2")
        proc, started, end = self.ssh(label, shell, timeout=timeout, check=False)
        text = proc.stdout.decode(errors="replace")
        lines = text.split("\n", 2)
        load = lines[0][5:] if lines and lines[0].startswith("LOAD=") else None
        rc_line = lines[1] if len(lines) > 1 else ""
        if not rc_line.startswith("RC="):
            raise CellStop("transport_uncertain", step=label, note="no remote return code; remote state unknown")
        rc = int(rc_line[3:])
        out = lines[2] if len(lines) > 2 else ""
        payload = None
        try:
            payload = json.loads(out) if out.strip() else None
        except json.JSONDecodeError:
            payload = None
        (self.local / "calls").mkdir(exist_ok=True)
        (self.local / "calls" / f"{self.seq:03d}-{label}.out").write_text(out)
        (self.local / "calls" / f"{self.seq:03d}-{label}.err").write_bytes(proc.stderr)
        self.telemetry({"kind": "civ", "label": label, "module": module, "args": [str(a) for a in args],
                        "rc": rc, "load_before": load, "wall": end - started})
        self.after_step(label, end)
        return rc, payload, proc.stderr.decode(errors="replace"), end

    def stage_call(self, stage_dir):
        """The stage's own call.json (run_id, elapsed incl. queue, jobs, watchdog), if the stage launched."""
        proc, _, _ = self.ssh(f"call-{PurePosixPath(stage_dir).name}",
                              f"cat {shlex.quote(str(stage_dir))}/call.json 2>/dev/null || true")
        try:
            return json.loads(proc.stdout) if proc.stdout.strip() else None
        except json.JSONDecodeError:
            return None

    def fetch(self, label, remote_path, local_path):
        self.seq += 1
        started = time.monotonic()
        proc = subprocess.run(["scp", "-q", "-o", "BatchMode=yes", f"{self.a.host}:{remote_path}", str(local_path)],
                              capture_output=True)
        self.telemetry({"kind": "scp_get", "label": label, "rc": proc.returncode, "wall": time.monotonic() - started})
        if proc.returncode != 0:
            raise CellStop("transport_failed", step=label, stderr=proc.stderr.decode(errors="replace")[-2000:])

    def stage_up(self, label, local_dir, remote_dir):
        """Copy a local file/dir to the server unchanged and compare sha256 on both ends."""
        self.ssh(f"mkdir-{label}", f"mkdir -p {shlex.quote(str(PurePosixPath(remote_dir).parent))}")
        self.seq += 1
        started = time.monotonic()
        proc = subprocess.run(["scp", "-q", "-r", "-o", "BatchMode=yes", str(local_dir), f"{self.a.host}:{remote_dir}"],
                              capture_output=True)
        self.telemetry({"kind": "scp_put", "label": label, "rc": proc.returncode, "wall": time.monotonic() - started})
        if proc.returncode != 0:
            raise CellStop("transport_failed", step=label, stderr=proc.stderr.decode(errors="replace")[-2000:])
        local = ({"": sha256_file(local_dir)} if Path(local_dir).is_file() else sha256_tree(local_dir))
        q = shlex.quote(str(remote_dir))
        listing = (f"if [ -f {q} ]; then sha256sum {q} | cut -d' ' -f1; else cd {q} && "
                   f"find . -type f -print0 | xargs -0 sha256sum; fi")
        out = self.ssh(f"sha-{label}", listing)[0].stdout.decode()
        if Path(local_dir).is_file():
            remote = {"": out.strip()}
        else:
            remote = {line.split(None, 1)[1].strip()[2:]: line.split(None, 1)[0] for line in out.splitlines() if line}
        if remote != local:
            raise CellStop("staging_mismatch", step=label, local=len(local), remote=len(remote))

    # --- preflight (before the clock) ----------------------------------------------------------
    def preflight(self):
        q = shlex.quote
        out = self.ssh("preflight-git", f"cd {q(str(self.wt))} && git rev-parse HEAD && git status --porcelain | wc -l")[0]
        head, dirty = (out.stdout.decode().split() + ["", ""])[:2]
        self.record["server_head"] = head
        if not head.startswith(self.a.commit) or dirty != "0":
            raise CellStop("preflight_source_mismatch", head=head, porcelain_lines=dirty)
        # The identical local peer: every .py under src/ and every prompts/ file.
        local = {k: v for k, v in sha256_tree(self.peer).items() if k.startswith(("src/", "prompts/"))
                 and (k.endswith(".py") or k.startswith("prompts/")) and "__pycache__" not in k}
        listing = (f"cd {q(str(self.wt))} && find src prompts -type f \\( -path 'src/*.py' -o -path 'prompts/*' \\) "
                   f"-not -path '*__pycache__*' -print0 2>/dev/null | xargs -0 -r sha256sum")
        remote = {}
        for line in self.ssh("preflight-peer", listing)[0].stdout.decode().splitlines():
            digest, name = line.split(None, 1)
            remote[name.strip()] = digest
        if local != remote:
            differ = sorted(set(local) ^ set(remote)) + sorted(k for k in set(local) & set(remote) if local[k] != remote[k])
            raise CellStop("preflight_peer_mismatch", differing=differ[:40], local=len(local), remote=len(remote))
        self.record["peer_files_checked"] = len(local)
        # The exact entry points this arm needs; a missing one refuses the cell (never a silent BH).
        probe = f"""
import json, inspect
from civ import serv_global as g, serv_hierarchy as h, serv_hierarchy_native as n, serv_bc_loop as bc
need = {{
 "serv_global verbs": all(callable(getattr(g, f, None)) for f in ("init","p0","sst","bundle","gate","h_proof","retry","summary","revalidate_helper","certificate","verify_certificate")),
 "helper objective {self.a.helper_objective}": "{self.a.helper_objective}" in getattr(g, "HELPER_OBJECTIVES", ()),
 "boundary {self.a.boundary}": "{self.a.boundary}" in h.BOUNDARIES,
}}
if "{self.a.arm}" == "M2":
    src = inspect.getsource(bc)
    need["natural Q=H goal binding (helper_goal, GoalIneligible)"] = callable(getattr(n, "helper_goal", None)) and isinstance(getattr(n, "GoalIneligible", None), type)
    need["verify_modular"] = callable(getattr(n, "verify_modular", None))
    need["loop natural outcome {NATURAL_CERTIFIED}"] = "{NATURAL_CERTIFIED}" in src
    need["loop init --goal-run-dir"] = "--goal-run-dir" in src
print(json.dumps(need))
"""
        out = self.ssh("preflight-capability", f"cd {q(str(self.wt))} && PYTHONPATH=.:src python3 -", stdin=probe.encode())[0]
        need = json.loads(out.stdout)
        self.record["capabilities"] = need
        missing = [k for k, ok in need.items() if not ok]
        if missing:
            raise CellStop("preflight_capability_missing", missing=missing,
                           note="this source lacks what the arm needs; the cell is not run (M2 is never run as BH)")
        out = self.ssh("preflight-fresh", f"mkdir -p {q(str(self.r.parent))} && mkdir {q(str(self.r))} && "
                       f"mkdir {q(str(self.r / '.launcher'))} && echo ok", check=False)[0]
        if out.returncode != 0 or out.stdout.strip() != b"ok":
            raise CellStop("preflight_server_cell_exists", server_cell=str(self.r))

    # --- model turn (local, measured) ----------------------------------------------------------
    def model_turn(self, label, request_local, purpose, targets, iteration, new_session):
        left = self.require_time(f"model:{label}")
        timeout = min(self.a.model_timeout, left)
        if timeout < self.a.min_model_seconds:
            raise CellStop("budget_exhausted", before=f"model:{label}", remaining=left)
        art, acc = self.local / f"{label}-model", self.local / "accounting"
        argv = [sys.executable, "-m", "civ.measured_claude_provider", "--claude", self.a.claude, "--model", MODEL,
                "--effort", EFFORT, "--timeout", f"{timeout:.3f}",
                "--session-id" if new_session else "--resume", self.session,
                "--artifact-dir", str(art), "--accounting-dir", str(acc), "--execution-class", self.a.execution_class,
                "--case-id", self.a.case, "--arm", self.a.arm, "--purpose", purpose, "--group-id", self.a.cell,
                "--bound-request-sha256", sha256_file(request_local), "--iteration", str(iteration)]
        for t in targets:
            argv += ["--target", t]
        env = dict(os.environ, PYTHONPATH=str(self.peer / "src"))
        self.seq += 1
        started = time.monotonic()
        response = self.local / f"{label}-response.json"
        with open(request_local, "rb") as rin, open(response, "wb") as rout, \
                open(self.local / f"{label}-provider.stderr", "wb") as rerr:
            try:
                proc = subprocess.run(argv, stdin=rin, stdout=rout, stderr=rerr, env=env,
                                      timeout=timeout + self.a.provider_grace)
                rc = proc.returncode
            except subprocess.TimeoutExpired:
                rc = "local_hard_timeout"
        end = time.monotonic()
        self.telemetry({"kind": "model", "label": label, "purpose": purpose, "rc": rc, "timeout": timeout,
                        "wall": end - started, "session_mode": "new" if new_session else "resume"})
        self.after_step(f"model:{label}", end)
        if rc != 0:
            raise CellStop("model_turn_failed", turn=label, rc=rc,
                           note="a failed or timed-out turn is a recorded outcome, never retried")
        return response, art

    # --- arms ----------------------------------------------------------------------------------
    def run(self):
        self.local.mkdir(parents=True, exist_ok=False)
        (self.local / "session.txt").write_text(self.session + "\n")
        self.save()
        try:
            self.preflight()
            self.save()
            self.prefix_and_route()
        except CellStop as stop:
            self.record["outcome"] = self.record["outcome"] or stop.outcome
            self.record["stop"] = dict(stop.details, outcome=stop.outcome)
        finally:
            self.record["elapsed_since_t0"] = self.now()
            self.finalize()
            self.save()
        return self.record

    def stage(self, label, module, args, timeout, stage_dir=None):
        self.require_time(label)
        rc, payload, err, end = self.civ(label, module, args, timeout)
        entry = {"rc": rc, "end_t": end - self.t0 if self.t0 else None,
                 "within_budget": None if self.deadline is None else end <= self.deadline}
        if stage_dir is not None:
            entry["call"] = self.stage_call(stage_dir)
        self.record["stages"][label] = entry
        self.save()
        if rc != 0:
            raise CellStop(f"stage_refused:{label}", stderr=err[-2000:])
        return payload

    def prefix_and_route(self):
        R, ws = self.r, str(self.fp)
        job, root = R / "job", R / "root"
        long_t = self.a.native_ssh_timeout
        self.stage("start", "civ.serv_hierarchy_native",
                   ["start", "--case", self.a.case, "--boundary", self.a.boundary,
                    "--serv-cill-exp", self.fp / "references" / "cill-exp", "--job", job, "--workspace-root", ws], long_t)
        init = ["init", "--job", job, "--workspace-root", ws, "--out", root]
        if self.a.helper_objective != "default":
            init += ["--helper-objective", self.a.helper_objective]
        self.stage("init", "civ.serv_global", init, long_t)
        # ---- clock starts at the first native solve ----
        self.t0 = time.monotonic()
        self.deadline = self.t0 + self.a.budget
        self.record["t0_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        p0 = self.stage("p0", "civ.serv_global", ["p0", "--out", root], long_t, root / "p0")
        self.note_targets("p0", p0)
        outcomes = {t: row.get("outcome") for t, row in (p0.get("targets") or {}).items()}
        if p0.get("problems"):
            raise CellStop("p0_problems", problems=p0["problems"])
        if "original_violation" in outcomes.values():
            raise CellStop("original_violation_in_p0", targets=outcomes)
        pending = [t for t, o in outcomes.items() if o == "pending"]
        if not pending:
            raise CellStop("natural_completion_p0" if all(o == "proved" for o in outcomes.values())
                           else "p0_no_ordinary_pending", targets=outcomes)
        sst = self.stage("sst", "civ.serv_global", ["sst", "--out", root], long_t, root / "sst")
        if (sst or {}).get("verdict") != "cti":
            raise CellStop("no_usable_cti", verdict=(sst or {}).get("verdict"))
        self.stage("bundle", "civ.serv_global", ["bundle", "--out", root], long_t)
        self.stage("request", "civ.serv_helper_request",
                   ["build", "--bundle", root / "request-bundle.json", "--out", R / "request.json"], long_t)
        request = self.local / "h-request.json"
        self.fetch("h-request", R / "request.json", request)
        response, art = self.model_turn("h", request, "generate_helper", pending, 1, True)
        self.stage_up("h-response", response, R / "response.json")
        self.stage_up("h-model", art, R / "model")
        gate = self.stage("gate", "civ.serv_global",
                          ["gate", "--out", root, "--request", R / "request.json", "--response", R / "response.json",
                           "--artifacts", R / "model", "--model", MODEL, "--effort", EFFORT,
                           "--session-id", self.session], long_t, root / "gate")
        order = [c.get("id") for c in json.loads(response.read_text()).get("candidates") or []]
        rows = (gate or {}).get("rows") or {}
        eligible = [i for i in order if (rows.get(i) or {}).get("eligible")][:MAX_H]
        self.record["helpers"] = {i: {"eligible": bool((rows.get(i) or {}).get("eligible"))} for i in order}
        for cid in eligible:                                    # one Jasper call at a time per cell
            proof = self.stage(f"h-proof-{cid}", "civ.serv_global", ["h-proof", "--out", root, "--candidate", cid],
                               long_t, root / f"h-proof-{cid}")
            self.record["helpers"][cid]["direct"] = (proof or {}).get("verdict")
            self.save()
        modular = {}
        if self.a.arm == "M2":
            modular = self.natural_modular(eligible, job, root)
        self.retry(eligible, modular, root)

    def helper_key(self, job, root, cid):
        script = ("import json,sys\nfrom civ import serv_global as g\n"
                  "r=g.revalidate_helper(sys.argv[1],sys.argv[2],sys.argv[3],sys.argv[4])\n"
                  "print(json.dumps({'helper_key':r['helper_key'],'direct':(r['direct'] or {}).get('verdict')}))\n")
        q = shlex.quote
        out = self.ssh(f"key-{cid}", f"cd {q(str(self.wt))} && source {q(str(self.fp / 'cadencerc'))} >/dev/null 2>&1; "
                       f"PYTHONPATH=.:src python3 - {q(str(job))} {q(str(self.fp))} {q(str(root))} {q(cid)}",
                       stdin=script.encode(), timeout=self.a.native_ssh_timeout)[0]
        return json.loads(out.stdout)

    def natural_modular(self, eligible, job, root):
        """The existing natural Q=H loop for every eligible, natively pending H (exact routing, never forced)."""
        pending = [c for c in eligible if self.record["helpers"][c].get("direct") == "pending_global"]
        self.record["modular_entry"] = pending
        certs = {}
        if not pending:
            self.record["route_note"] = "no_natural_modular_entry: no eligible H is natively pending_global"
            return certs
        for cid in pending[: self.a.max_modular_goals]:
            self.require_time(f"loop:{cid}")
            key = self.helper_key(job, root, cid)
            loop = self.r / f"loop-{cid}"
            init = ["init", "--loop", loop, "--job", job, "--workspace-root", self.fp, "--goal-run-dir", root,
                    "--goal-candidate", cid, "--goal-key", key["helper_key"], "--max-c-rounds", str(self.a.max_c_rounds)]
            if self.a.enable_capture:
                init.append("--enable-capture")
            self.stage(f"loop-init-{cid}", "civ.serv_bc_loop", init, self.a.native_ssh_timeout)
            info = {"helper_key": key["helper_key"], "steps": [], "c_turns": 0}
            self.record["modular"][cid] = info
            response = None
            for step in range(1, MAX_LOOP_STEPS + 1):
                args = ["step", "--loop", loop, "--workspace-root", self.fp]
                if response is not None:
                    args += response
                out = self.stage(f"loop-{cid}-step{step}", "civ.serv_bc_loop", args, self.a.loop_ssh_timeout) or {}
                info["steps"].append({k: out.get(k) for k in ("status", "outcome", "round", "kind", "native_calls",
                                                              "external_call_seconds", "targets")})
                self.save()
                status = out.get("status")
                if status == "finished":
                    info["outcome"] = out.get("outcome")
                    if out.get("outcome") == NATURAL_CERTIFIED and out.get("certificate"):
                        cert_local = self.local / f"cert-modular-{cid}.json"
                        cert_local.write_text(json.dumps(out["certificate"], indent=2, sort_keys=True) + "\n")
                        cert_remote = self.r / f"cert-modular-{cid}.json"
                        self.stage_up(f"cert-{cid}", cert_local, cert_remote)
                        verified = self.stage(f"verify-modular-{cid}", "civ.serv_hierarchy_native",
                                              ["verify-modular", "--job", job, "--cert", cert_remote,
                                               "--workspace-root", self.fp], self.a.native_ssh_timeout) or {}
                        if verified.get("verified") and verified.get("helper_key") == key["helper_key"]:
                            certs[cid] = cert_remote
                            info["certified"] = True
                    break
                if status != "awaiting_response" or out.get("kind") != "contract":
                    info["outcome"] = f"loop_stopped:{status}:{out.get('stage') or out.get('kind')}"
                    break
                k = out.get("round")
                req_local = self.local / f"c{k}-{cid}-request.json"
                self.fetch(f"c{k}-{cid}-request", out["request_path"], req_local)
                if sha256_file(req_local) != out.get("request_sha256"):
                    raise CellStop("request_hash_mismatch", loop=cid, round=k)
                resp, art = self.model_turn(f"c{k}-{cid}", req_local, "generate_contract", [], k, False)
                info["c_turns"] += 1
                remote = self.r / f"c{k}-{cid}"
                self.stage_up(f"c{k}-{cid}-response", resp, remote / "response.json")
                self.stage_up(f"c{k}-{cid}-model", art, remote / "model")
                response = ["--response", remote / "response.json", "--request-sha256", out["request_sha256"],
                            "--response-origin", ORIGIN, "--artifacts", remote / "model"]
            else:
                info["outcome"] = "launcher_step_bound"
        return certs

    def retry(self, eligible, modular, root):
        """The once-only retry: modular certificates plus every direct proved_global eligible H; nothing else."""
        direct = [c for c in eligible if self.record["helpers"][c].get("direct") == "proved_global"]
        if not direct and not modular:
            raise CellStop("no_certified_helper", note="no H is certified; no global H is imported, retry not launched")
        args = ["retry", "--out", root]
        if modular:   # explicit list, gate order; otherwise the default (this run's direct certificates)
            for cid in eligible:
                if cid in modular:
                    args += ["--certificate", modular[cid]]
                elif cid in direct:
                    key = self.helper_key(self.r / "job", root, cid)["helper_key"]
                    path = self.r / f"cert-direct-{cid}.json"
                    cert = {"kind": "direct_global", "helper_key": key,
                            "binding": {"global_run_dir": str(root), "candidate_id": cid, "helper_key": key}}
                    local = self.local / f"cert-direct-{cid}.json"
                    local.write_text(json.dumps(cert, indent=2, sort_keys=True) + "\n")
                    self.stage_up(f"cert-direct-{cid}", local, path)
                    args += ["--certificate", path]
        self.record["retry_certificates"] = {"modular": sorted(modular), "direct": direct}
        out = self.stage("retry", "civ.serv_global", args, self.a.native_ssh_timeout, root / "retry")
        self.note_targets("retry", out)
        self.record["whole_case_proved"] = (out or {}).get("whole_case_proved")
        self.record["outcome"] = "retry_finished"

    def note_targets(self, stage, payload):
        entry = self.record["stages"].get(stage) or {}
        for t, row in ((payload or {}).get("targets") or {}).items():
            proved = row.get("outcome") in ("proved", "proved_under_certified_h")
            times = [e.get("time") for e in row.get("native_events") or [] if isinstance(e, dict)]
            if proved or t not in self.record["targets"]:
                self.record["targets"][t] = {"outcome": row.get("outcome"), "stage": stage,
                                             "completed_t": entry.get("end_t"), "within_budget": entry.get("within_budget"),
                                             "native_time": times, "validated": None}

    def finalize(self):
        """Read-only after the budget: summary re-derivation must agree with the recorded stage outcomes."""
        if self.t0 is None:
            return
        try:
            rc, summary, _, _ = self.civ("summary", "civ.serv_global", ["summary", "--out", self.r / "root"],
                                         self.a.native_ssh_timeout)
        except CellStop as stop:
            self.record["summary_error"] = stop.outcome
            return
        (self.local / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
        for t, row in self.record["targets"].items():
            stage = (summary or {}).get(row["stage"]) or {}
            again = ((stage.get("targets") or {}).get(t) or {}).get("outcome")
            row["validated"] = rc == 0 and again == row["outcome"] and not stage.get("problems")
            row["proved_within_budget"] = (row["outcome"] in ("proved", "proved_under_certified_h")
                                           and bool(row["within_budget"]) and row["validated"])


def parse(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--host", required=True, help="ssh alias of the EDA host, e.g. eda-3")
    p.add_argument("--case", required=True, help="prepared case id, e.g. serv_insn_sw")
    p.add_argument("--arm", required=True, choices=ARMS)
    p.add_argument("--cell", required=True, help="new unique cell id (lower-case, digits, - and _)")
    p.add_argument("--budget", required=True, type=float, help="common wall budget in seconds, from the first native solve")
    p.add_argument("--boundary", default="alu", help="job boundary used only by the Q=H consumer (default alu)")
    p.add_argument("--helper-objective", default="strengthen")
    p.add_argument("--max-c-rounds", type=int, default=2)
    p.add_argument("--max-modular-goals", type=int, default=MAX_H, help="natural Q=H loops, in gate order (<= 2 H)")
    p.add_argument("--no-capture", dest="enable_capture", action="store_false",
                   help="loop without --enable-capture (default: hold_v1 + capture_v1, as plans 104/109)")
    p.add_argument("--model-timeout", type=float, default=600.0)
    p.add_argument("--min-model-seconds", type=float, default=30.0)
    p.add_argument("--provider-grace", type=float, default=90.0)
    p.add_argument("--execution-class", default="uninterrupted_automatic",
                   choices=("uninterrupted_automatic", "attended_manual", "development_control"))
    p.add_argument("--native-ssh-timeout", type=float, default=1800.0,
                   help="local client bound per single-native-call ssh (remote work is never killed)")
    p.add_argument("--loop-ssh-timeout", type=float, default=5400.0, help="local client bound per loop step")
    p.add_argument("--fp", default=DEFAULTS["fp"])
    p.add_argument("--worktree", default=DEFAULTS["worktree"])
    p.add_argument("--commit", default=DEFAULTS["commit"])
    p.add_argument("--server-area", default=DEFAULTS["server_area"])
    p.add_argument("--peer", default=DEFAULTS["peer"])
    p.add_argument("--cells", default=DEFAULTS["cells"])
    p.add_argument("--claude", default=DEFAULTS["claude"])
    args = p.parse_args(argv)
    if not args.cell or set(args.cell) - CELL_ID_CHARS:
        p.error("cell id: lower-case letters, digits, '-' and '_' only")
    if args.budget <= 0 or args.max_c_rounds not in (1, 2) or not 0 <= args.max_modular_goals <= MAX_H:
        p.error("budget > 0, --max-c-rounds 1..2, --max-modular-goals 0..2")
    return args


def main(argv=None):
    record = Cell(parse(argv)).run()
    print(json.dumps({k: record.get(k) for k in ("cell", "arm", "case", "outcome", "whole_case_proved", "targets",
                                                  "overruns", "elapsed_since_t0", "stop")}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
