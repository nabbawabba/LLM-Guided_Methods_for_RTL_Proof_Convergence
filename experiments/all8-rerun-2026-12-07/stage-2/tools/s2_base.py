#!/usr/bin/env python3
"""All-8 rerun stage 2: base cell class for schedule C (s2_cell.py). Client side; nothing happens at import.

A copy of Stage AT's controller (boundary-rfram-2026-12-01/stage-at/tools/at_cell.py, sha256 in pins.json; the
original is never imported or edited) with these changes only:
  * pin: commit b5c2476 (feat/all8-consumer-width-20261207), worktree worktrees/all8-rerun-20261207, peer
    all8-rerun-2026-12-07/client; server area artifacts/all8-rerun-20261207/stage-2 (s2_paths.guard);
  * flags(): `--consumer-jobs 8` beside `--h-proof-jobs 8`, so P0, SST, gate and retry run at 8 engine jobs;
  * stage(): width binding. A `serv_global init` must return consumer_jobs 8 and h_proof_jobs 8; every stage with a
    stage directory (P0, SST, gate, h-proof, retry) must have a call.json with engine_jobs 8. Otherwise the cell
    stops with outcome `width_binding` (the cell is then invalid).
The Stage AT docstring follows unchanged (it describes the AT cell; the schedule-C cell is s2_cell.py).

Stage AT cell controller ("BH-S+": keep learning after sharing). Client side; nothing happens at import.

One cell = target BGE, one draw's shared pool P(d, 600) (Stage AR), one prompt arm, on the full connected design
(no cut, no contract), 8 engine jobs for every helper proof and the final, the stock widths elsewhere. The session
clock starts at case-clock second 600 and has 1,200 s; everything, model turns included, counts.

  t0 -> recert   Stage AR's pool phase (at_server.py recert): each pool helper re-proved in stored order (60 s, under
                 the ones already accepted) and assumed if proved; the accepted list becomes the seed file
        init     serv_global init --seed-helpers <cell>/seeds.json --helper-objective strengthen --h-proof-jobs 8
                 [--anomaly-listing every_anomaly for arm ofa]  (pin 3844f11: the seed option; f3bb16a otherwise)
        rounds   the Stage AG / AQ global flow with the seeds assumed in every native stage: P0 (60 s), then helper
                 rounds up to the cap 4: SST CTI on the pinned driver (PC), bundle, request (stock bytes: the seeds
                 are not shown), model turn (h: new session; h2..h4: resume), gate, direct 60 s proofs at 8 jobs, the
                 60 s retry of a productive round below the cap. Round 2 is the stock child (SST depth 3) after a
                 productive round 1, else a capped round on the P0 basis; rounds 3, 4 are capped rounds on the latest
                 productive retry. Unproductive rounds do not end learning; a repeated CTI, a retry that leaves PC
                 not pending, the cap, or the child guard (200 s before the learning mark) end it. No fork: a
                 naturally pending helper is simply not certified (as Stage AG at rounds >= 3).
        final    at_server.py final: seeds + every certified helper assumed, RD and PC, limit floor(remaining - 25)
                 (skipped if < 30), determination stamps.
  Clock: learning mark at session 700 (= case 1,300, as BH); deadline session 1,200 (= case 1,800).
  Credit: 600 + session seconds at determination (P0 / retry: the ssh return; final: F + server stamp - tool start),
  if that is <= 1,800.

  python3 -B at_cell.py stage                                   # copy server tools; sha256 both ends (no Jasper)
  python3 -B at_cell.py preflight --cell at-std-d1 --host eda-N # zero Jasper, zero model
  python3 -B at_cell.py run --cell at-std-d1 --host eda-N       # ONE timed cell (makes model calls)
  python3 -B at_cell.py check --cell at-std-d1 [--ssh-host eda-N] # validity of a finished cell (no Jasper)
  rehearsal (no model call): run --cell X-<arm>-d<d>-<tag> --host eda-N --fixtures h=PATH,h2=PATH,... [--final-cap S]
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import shlex
import shutil
import subprocess
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent                 # all8-rerun-2026-12-07/stage-2/tools
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import s2_paths as P                                   # noqa: E402
STAGE = P.STAGE                                        # all8-rerun-2026-12-07/stage-2
L = P.OLD                                              # read only
FP = P.FP
AREA = P.SERVER_AREA[len(FP) + 1:]                     # artifacts/all8-rerun-20261207/stage-2
COMMIT = P.COMMIT
WORKTREE = P.WORKTREE
PEER = P.PEER
JOBS = P.JOBS
CLAUDE = os.environ.get("CIV_CLAUDE_BIN") or shutil.which("claude") or "claude"
MODEL, EFFORT = "claude-opus-5-5", "high"
CIV_TCL_SHA = P.CIV_TCL_SHA
SERVER_TOOLS = ("at_server.py", "helpers.json", "ar-pools.json")
CASE, CASE_ID, DRIVER, BOUNDARY = "bge", "serv_insn_bge", "pc", "rf_ram"
ARMS = ("std", "ofa")
DRAWS = (1, 2, 5)
POOL_SIZE = {1: 30, 2: 29, 5: 23}
T_SHARE = 600.0
SESSION = 1200.0                                       # 1,800 - 600
LEARNING_MARK = 700.0                                  # case 1,300
RESERVE = 25.0
FINAL_MIN = 30
CAP = 4
CHILD_DEPTH = 3
MODEL_TIMEOUT = 300.0
MIN_MODEL_SECONDS = 30.0
PROVIDER_GRACE = 90.0
GUARD = {"retry": 75.0, "child_setup": 20.0, "child_model_min": 60.0, "child_after_model": 120.0, "proof": 60.0}
CHILD_NEED = GUARD["child_setup"] + GUARD["child_model_min"] + GUARD["child_after_model"]   # 200 s
NO_ADMITTED = "No admitted helper"
NATIVE_SSH_TIMEOUT = 1800.0
SSH_OPTS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=30",
            "-o", "ServerAliveCountMax=6"]
sys.dont_write_bytecode = True


class CellStop(Exception):
    def __init__(self, outcome, **details):
        super().__init__(outcome)
        self.outcome, self.details = outcome, details


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sha256_tree(root):
    root = Path(root)
    return {str(p.relative_to(root)): sha256_file(p) for p in sorted(root.rglob("*")) if p.is_file()}


def cell_ids():
    return [f"at-{a}-d{d}" for d in DRAWS for a in ARMS]


def parse_cell(cell):
    """(arm, draw, rehearsal) of at-<arm>-d<d> or X-<arm>-d<d>[-tag]."""
    parts = cell.split("-")
    if parts[0] == "at" and len(parts) == 3 and cell in cell_ids():
        return parts[1], int(parts[2][1:]), False
    if parts[0] == "X" and len(parts) >= 3 and parts[1] in ARMS and parts[2][:1] == "d" and \
            parts[2][1:].isdigit() and int(parts[2][1:]) in DRAWS and set(cell) <= set(
            "abcdefghijklmnopqrstuvwxyzX0123456789-"):
        return parts[1], int(parts[2][1:]), True
    raise SystemExit(f"unknown cell {cell!r}: at-<std|ofa>-d<1|2|5> or a rehearsal X-<arm>-d<d>[-tag]")


def cti_identity(out):
    out = out or {}
    if out.get("verdict") != "cti" or out.get("operand_frames") is None:
        return None
    return {"target": out.get("target"), "length": (out.get("trace") or {}).get("length"),
            "frames": out.get("operand_frames")}


def cti_digest(ident):
    return None if ident is None else hashlib.sha256(json.dumps(ident, sort_keys=True).encode()).hexdigest()


class Cell:
    def __init__(self, cell, host, fixtures=None, final_cap=None):
        self.cell, self.host = cell, host
        self.arm, self.draw, self.rehearsal = parse_cell(cell)
        if self.rehearsal != bool(fixtures):
            raise SystemExit("a rehearsal cell (X-...) needs --fixtures and a registered cell must not have them")
        self.fixtures = fixtures or {}
        self.final_cap = final_cap
        self.max_h = 4 if self.arm == "ofa" else 2
        self.fp = PurePosixPath(FP)
        self.wt = self.fp / WORKTREE
        sub = "rehearsal/cells" if self.rehearsal else "cells"
        self.area = self.fp / AREA
        self.r = self.area / sub / cell
        self.local = STAGE / sub / cell
        self.tools = self.area / "tools"
        self.session = None
        self.seq = 0
        self.t0 = self.deadline = self.mark = None
        self.record = {"cell": cell, "stage": "AT", "arm": self.arm, "draw": self.draw, "case": CASE,
                       "driver": DRIVER, "host": host, "rehearsal": self.rehearsal, "pin": COMMIT,
                       "worktree": WORKTREE, "server_cell": str(self.r), "model": MODEL, "effort": EFFORT,
                       "clock": {"t_share": T_SHARE, "session": SESSION, "learning_mark": LEARNING_MARK,
                                 "reserve": RESERVE, "final_min": FINAL_MIN, "guards": GUARD, "cap": CAP,
                                 "model_timeout": MODEL_TIMEOUT},
                       "max_helpers_per_round": self.max_h, "stages": {}, "rounds": [], "credits": {},
                       "end": None, "outcome": None, "overruns": []}
        if self.rehearsal:
            self.record["rehearsal_note"] = ("REHEARSAL: no model call; stored responses replayed through synthetic "
                                             "provider artifacts; not evidence")
            self.record["fixtures"] = {k: str(v) for k, v in self.fixtures.items()}
            self.record["final_cap"] = final_cap

    # --- bookkeeping ----------------------------------------------------------------------------------------
    def now(self):
        return None if self.t0 is None else time.monotonic() - self.t0

    def remaining(self):
        return None if self.deadline is None else self.deadline - time.monotonic()

    def prefinal_left(self):
        return None if self.mark is None else self.mark - time.monotonic()

    def fits(self, need):
        left = self.prefinal_left()
        return left is not None and left >= need

    def telemetry(self, row):
        row = dict(row, seq=self.seq, t_rel=self.now(), utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   epoch=time.time())
        with (self.local / "telemetry.jsonl").open("a") as f:
            f.write(json.dumps(row, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def save(self):
        tmp = self.local / "cell.json.tmp"
        tmp.write_text(json.dumps(self.record, indent=1, sort_keys=True, default=str) + "\n")
        tmp.replace(self.local / "cell.json")

    def after(self, label, end):
        if self.deadline is not None and end > self.deadline:
            self.record["overruns"].append({"step": label, "over_seconds": end - self.deadline})

    # --- transport ------------------------------------------------------------------------------------------
    def ssh(self, label, shell, stdin=None, timeout=None, check=True):
        self.seq += 1
        argv = ["ssh", *SSH_OPTS, self.host, "bash -c " + shlex.quote(shell)]
        started = time.monotonic()
        try:
            proc = subprocess.run(argv, input=stdin, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            self.telemetry({"kind": "ssh", "label": label, "wall": time.monotonic() - started, "timed_out": True})
            raise CellStop("transport_uncertain", step=label)
        end = time.monotonic()
        self.telemetry({"kind": "ssh", "label": label, "wall": end - started, "rc": proc.returncode,
                        "stderr_tail": proc.stderr.decode(errors="replace")[-600:]})
        if check and proc.returncode != 0:
            raise CellStop("transport_failed", step=label, rc=proc.returncode,
                           stderr=proc.stderr.decode(errors="replace")[-2000:])
        return proc, started, end

    def remote(self, label, command, timeout=NATIVE_SSH_TIMEOUT):
        """One server command in the pinned worktree (cadencerc sourced); outputs kept in <cell>/.launcher."""
        base = f"{self.r}/.launcher/{self.seq + 1:03d}-{label}"
        q = shlex.quote
        shell = (f"cd {q(str(self.wt))} || exit 97; source {q(FP + '/cadencerc')} >/dev/null 2>&1; "
                 f"echo LOAD=$(cat /proc/loadavg); PYTHONPATH=.:src nohup {command} > {q(base + '.out')} "
                 f"2> {q(base + '.err')} < /dev/null; rc=$?; echo $rc > {q(base + '.rc')}; echo RC=$rc; "
                 f"cat {q(base + '.out')}; tail -c 4000 {q(base + '.err')} >&2")
        proc, started, end = self.ssh(label, shell, timeout=timeout, check=False)
        lines = proc.stdout.decode(errors="replace").split("\n", 2)
        load = lines[0][5:] if lines and lines[0].startswith("LOAD=") else None
        if len(lines) < 2 or not lines[1].startswith("RC="):
            raise CellStop("transport_uncertain", step=label, note="no remote return code")
        rc = int(lines[1][3:])
        out = lines[2] if len(lines) > 2 else ""
        payload = None
        for cand in (out, out.strip().splitlines()[-1] if out.strip() else ""):
            try:
                payload = json.loads(cand) if cand.strip() else None
                break
            except json.JSONDecodeError:
                continue
        (self.local / "calls").mkdir(exist_ok=True)
        (self.local / "calls" / f"{self.seq:03d}-{label}.out").write_text(out)
        (self.local / "calls" / f"{self.seq:03d}-{label}.err").write_bytes(proc.stderr)
        self.telemetry({"kind": "civ", "label": label, "command": command, "rc": rc, "load_before": load,
                        "wall": end - started, "start_t": None if self.t0 is None else started - self.t0})
        self.after(label, end)
        return rc, payload, proc.stderr.decode(errors="replace"), started, end

    def stage(self, label, module, args, stage_dir=None, timeout=NATIVE_SSH_TIMEOUT):
        command = f"python3 -B -m {module} " + " ".join(shlex.quote(str(a)) for a in args)
        rc, payload, err, started, end = self.remote(label, command, timeout)
        entry = {"rc": rc, "start_t": None if self.t0 is None else started - self.t0,
                 "end_t": None if self.t0 is None else end - self.t0,
                 "within_budget": None if self.deadline is None else end <= self.deadline}
        if stage_dir is not None:
            entry["call"] = self.stage_call(stage_dir)
        self.record["stages"][label] = entry
        self.save()
        self.width_binding(label, module, args, rc, payload, entry)
        if rc != 0:
            raise CellStop(f"stage_refused:{label}", stderr=err[-2000:])
        return payload

    def width_binding(self, label, module, args, rc, payload, entry):
        """All-8: init must pin consumer_jobs 8 and h_proof_jobs 8; every stage with a call.json must be at 8."""
        if module == "civ.serv_global" and args and str(args[0]) == "init" and rc == 0:
            got = {k: (payload or {}).get(k) for k in ("consumer_jobs", "h_proof_jobs")}
            entry["width"] = got
            if got != {"consumer_jobs": JOBS, "h_proof_jobs": JOBS}:
                self.save()
                raise CellStop("width_binding", label=label, flow=got)
        if "call" in entry:
            call = entry["call"] or {}
            if (rc == 0 or call) and call.get("engine_jobs") != JOBS:
                raise CellStop("width_binding", label=label, engine_jobs=call.get("engine_jobs"),
                               note="no call.json" if not call else None)

    def stage_call(self, stage_dir):
        proc, _, _ = self.ssh(f"call-{PurePosixPath(stage_dir).name}",
                              f"cat {shlex.quote(str(stage_dir))}/call.json 2>/dev/null || true")
        try:
            return json.loads(proc.stdout) if proc.stdout.strip() else None
        except json.JSONDecodeError:
            return None

    def fetch(self, label, remote_path, local_path):
        self.seq += 1
        started = time.monotonic()
        proc = subprocess.run(["scp", "-q", *SSH_OPTS, f"{self.host}:{remote_path}", str(local_path)],
                              capture_output=True)
        self.telemetry({"kind": "scp_get", "label": label, "rc": proc.returncode, "wall": time.monotonic() - started})
        if proc.returncode != 0:
            raise CellStop("transport_failed", step=label, stderr=proc.stderr.decode(errors="replace")[-2000:])

    def stage_up(self, label, local, remote_path):
        self.ssh(f"mkdir-{label}", f"mkdir -p {shlex.quote(str(PurePosixPath(remote_path).parent))}")
        self.seq += 1
        started = time.monotonic()
        proc = subprocess.run(["scp", "-q", "-r", *SSH_OPTS, str(local), f"{self.host}:{remote_path}"],
                              capture_output=True)
        self.telemetry({"kind": "scp_put", "label": label, "rc": proc.returncode, "wall": time.monotonic() - started})
        if proc.returncode != 0:
            raise CellStop("transport_failed", step=label, stderr=proc.stderr.decode(errors="replace")[-2000:])
        want = {"": sha256_file(local)} if Path(local).is_file() else sha256_tree(local)
        q = shlex.quote(str(remote_path))
        out = self.ssh(f"sha-{label}", f"if [ -f {q} ]; then sha256sum {q} | cut -d' ' -f1; else cd {q} && "
                                       f"find . -type f -print0 | xargs -0 sha256sum; fi")[0].stdout.decode()
        got = ({"": out.strip()} if Path(local).is_file() else
               {l.split(None, 1)[1].strip()[2:]: l.split(None, 1)[0] for l in out.splitlines() if l})
        if got != want:
            raise CellStop("staging_mismatch", step=label)

    # --- preflight (before the clock; zero Jasper, zero model) -------------------------------------------------
    def preflight(self):
        q = shlex.quote
        out = self.ssh("preflight-git", f"cd {q(str(self.wt))} && git rev-parse HEAD && git status --porcelain | wc -l "
                                        f"&& sha256sum support/civ.tcl | cut -c1-64")[0].stdout.decode().split()
        head, dirty, civ = (out + ["", "", ""])[:3]
        self.record["server_head"] = head
        if head != COMMIT or dirty != "0" or civ != CIV_TCL_SHA:
            raise CellStop("preflight_source_mismatch", head=head, porcelain=dirty, civ_tcl=civ)
        local = {k: v for k, v in sha256_tree(PEER).items() if k.startswith(("src/", "prompts/"))
                 and (k.endswith(".py") or k.startswith("prompts/")) and "__pycache__" not in k}
        listing = (f"cd {q(str(self.wt))} && find src prompts -type f \\( -path 'src/*.py' -o -path 'prompts/*' \\) "
                   f"-not -path '*__pycache__*' -print0 2>/dev/null | xargs -0 -r sha256sum")
        remote = {}
        for line in self.ssh("preflight-peer", listing)[0].stdout.decode().splitlines():
            d, name = line.split(None, 1)
            remote[name.strip()] = d
        if local != remote:
            raise CellStop("preflight_peer_mismatch", differing=sorted(set(local) ^ set(remote))[:20])
        self.record["peer_files_checked"] = len(local)
        want = {n: sha256_file(HERE / n) for n in SERVER_TOOLS}
        got = {}
        for line in self.ssh("preflight-tools", f"cd {q(str(self.tools))} && sha256sum {' '.join(SERVER_TOOLS)}"
                             )[0].stdout.decode().splitlines():
            d, name = line.split(None, 1)
            got[name.strip()] = d
        if got != want:
            raise CellStop("preflight_tools_mismatch", local=want, server=got)
        self.record["server_tools_sha256"] = want
        gate = self.ssh("preflight-gate", f"ls -A {q(FP + '/.jasper-run-slots')} | wc -l; cut -d' ' -f1 /proc/loadavg"
                        )[0].stdout.decode().split()
        self.record["preflight_gate"], self.record["preflight_load"] = int(gate[0]), float(gate[1])
        if not self.rehearsal and (int(gate[0]) > 7 or float(gate[1]) > 24.0):
            raise CellStop("preflight_resources", gate=int(gate[0]), load=float(gate[1]))
        pools = self.ssh("preflight-pools", f"cd {q(str(self.wt))} && PYTHONPATH=.:src python3 -B "
                                            f"{q(str(self.tools / 'at_server.py'))} check-pools")[0].stdout
        pools = json.loads(pools.decode().strip().splitlines()[-1])
        if not all(v["equal"] for v in pools.values()) or pools[f"d{self.draw}-T600"]["size"] != POOL_SIZE[self.draw]:
            raise CellStop("preflight_pool_mismatch", pools=pools)
        self.record["pool_size"] = POOL_SIZE[self.draw]
        out = self.ssh("preflight-fresh", f"mkdir -p {q(str(self.r.parent))} && mkdir {q(str(self.r))} && "
                       f"mkdir {q(str(self.r / '.launcher'))} && echo ok", check=False)[0]
        if out.returncode != 0 or out.stdout.strip() != b"ok":
            raise CellStop("preflight_server_cell_exists", server_cell=str(self.r))

    # --- model turn ---------------------------------------------------------------------------------------------
    def model_turn(self, label, request_local, n, new_session, timeout):
        self.telemetry({"kind": "model_start", "label": label, "timeout": timeout,
                        "session_mode": "new" if new_session else "resume"})
        if self.rehearsal:
            return self.replay_turn(label, request_local, new_session)
        art, acc = self.local / f"{label}-model", self.local / "accounting"
        argv = [sys.executable, "-m", "civ.measured_claude_provider", "--claude", CLAUDE, "--model", MODEL,
                "--effort", EFFORT, "--timeout", f"{timeout:.3f}",
                "--session-id" if new_session else "--resume", self.session,
                "--artifact-dir", str(art), "--accounting-dir", str(acc), "--execution-class", "uninterrupted_automatic",
                "--case-id", CASE_ID, "--arm", "BH", "--purpose", "generate_helper", "--group-id", self.cell,
                "--bound-request-sha256", sha256_file(request_local), "--iteration", str(n), "--target", DRIVER]
        env = dict(os.environ, PYTHONPATH=str(PEER / "src"))
        self.seq += 1
        started = time.monotonic()
        response = self.local / f"{label}-response.json"
        with open(request_local, "rb") as rin, open(response, "wb") as rout, \
                open(self.local / f"{label}-provider.stderr", "wb") as rerr:
            try:
                rc = subprocess.run(argv, stdin=rin, stdout=rout, stderr=rerr, env=env,
                                    timeout=timeout + PROVIDER_GRACE).returncode
            except subprocess.TimeoutExpired:
                rc = "local_hard_timeout"
        end = time.monotonic()
        self.telemetry({"kind": "model", "label": label, "rc": rc, "timeout": timeout, "wall": end - started,
                        "session_mode": "new" if new_session else "resume"})
        self.after(f"model:{label}", end)
        if rc != 0:
            raise CellStop("model_turn_failed", turn=label, rc=rc)
        return response, art

    def replay_turn(self, label, request_local, new_session):
        """Rehearsal only: a stored response, synthetic provider artifacts that pass the gate's binding check."""
        started = time.monotonic()
        mode = "new" if new_session else "resume"
        src = self.fixtures.get(label)
        tmpl_cell = Path(self.fixtures["template"])
        if src is not None:
            resp = Path(src).read_bytes()
        else:
            obj = json.loads((tmpl_cell / "h-response.json").read_text())
            obj["candidates"] = []
            resp = (json.dumps(obj, sort_keys=True) + "\n").encode()
        candidates = json.loads(resp)["candidates"]
        art = self.local / f"{label}-model"
        shutil.copytree(tmpl_cell / ("h-model" if new_session else "h2-model"), art)
        req = Path(request_local).read_bytes()
        (art / "request.json").write_bytes(req)
        (art / "normalized-response.json").write_bytes(resp)
        (art / "prompt.txt").write_bytes(b"REHEARSAL (stage-at/tools/at_cell.py): synthetic provider turn replaying "
                                         b"stored candidates; no model was called; not evidence.\n")
        sys.path.insert(0, str(PEER / "src"))
        try:
            from civ.generation import json_bytes
            from civ import serv_cti as cti
        finally:
            sys.path.remove(str(PEER / "src"))
        (art / "last-message.json").write_bytes(json_bytes({"candidates": candidates}))
        flag = "--session-id" if new_session else "--resume"
        for name in ("invocation.json", "launch.json", "completion.json"):
            rec = json.loads((art / name).read_text())
            rec["session_id"] = self.session
            if "session_mode" in rec:
                rec["session_mode"] = mode
            if "session_flag" in rec:
                rec["session_flag"] = flag
            if "command" in rec:
                for f in ("--session-id", "--resume"):
                    if f in rec["command"]:
                        i = rec["command"].index(f)
                        rec["command"][i:i + 2] = [flag, self.session]
            (art / name).write_bytes(json_bytes(rec))
        cti.provider_binding(art, req, resp, {"model": MODEL, "effort": EFFORT, "session_id": self.session})
        response = self.local / f"{label}-response.json"
        response.write_bytes(resp)
        end = time.monotonic()
        self.record.setdefault("rehearsal_turns", []).append(
            {"label": label, "source": str(src) if src else "empty (no fixture)", "session_mode": mode,
             "candidates": [c.get("id") for c in candidates], "binding_ok": True, "t": self.now()})
        self.telemetry({"kind": "model", "label": label, "rc": 0, "timeout": 0.0, "wall": end - started,
                        "session_mode": mode, "rehearsal": "replay, no model call"})
        return response, art

    # --- flow ---------------------------------------------------------------------------------------------------
    def flags(self):
        f = ["--helper-objective", "strengthen", "--h-proof-jobs", str(JOBS), "--consumer-jobs", str(JOBS),
             "--seed-helpers", self.r / "seeds.json"]
        return f + (["--anomaly-listing", "every_anomaly"] if self.arm == "ofa" else [])

    def credit(self, target, how, session_s, **extra):
        if session_s is None:
            return
        case = T_SHARE + session_s
        row = dict(extra, how=how, session_s=round(session_s, 3), case_s=round(case, 3), credited=case <= 1800.0)
        old = self.record["credits"].get(target)
        if old is None or (row["credited"] and (not old["credited"] or row["session_s"] < old["session_s"])):
            self.record["credits"][target] = row
        self.save()

    def note_targets(self, label, payload, end_t):
        for t, row in ((payload or {}).get("targets") or {}).items():
            if row.get("outcome") in ("proved", "proved_under_certified_h"):
                self.credit(t, label, end_t)

    def run(self):
        self.local.mkdir(parents=True, exist_ok=False)
        self.record["launched_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.save()
        try:
            self.preflight()
            self.save()
            self.flow()
        except CellStop as stop:
            self.record["outcome"] = self.record["outcome"] or stop.outcome
            self.record["stop"] = dict(stop.details, outcome=stop.outcome)
        finally:
            self.record["elapsed_session_s"] = self.now()
            self.record["ended_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            self.save()
        return self.record

    def flow(self):
        R, ws = self.r, FP
        job, root = R / "job", R / "root"
        self.stage("start", "civ.serv_hierarchy_native",
                   ["start", "--case", CASE_ID, "--boundary", BOUNDARY, "--serv-cill-exp", f"{FP}/references/cill-exp",
                    "--job", job, "--workspace-root", ws, "--driving-property", DRIVER])
        # ---- session clock: case second 600 ----
        self.t0 = time.monotonic()
        self.deadline, self.mark = self.t0 + SESSION, self.t0 + LEARNING_MARK
        self.record["t0_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.record["t0_epoch"] = time.time()
        self.save()
        q = shlex.quote
        rc, rec, err, _, end = self.remote(
            "recert", f"python3 -B {q(str(self.tools / 'at_server.py'))} recert --cell-dir {q(str(R))} "
                      f"--draw {self.draw} --label {q('stage-at-' + self.cell + '-recert')}")
        self.record["recert"] = {k: (rec or {}).get(k) for k in ("valid", "problems", "accepted", "dropped",
                                                                  "seeds_sha256", "run", "helpers")}
        self.record["recert"]["end_t"] = end - self.t0
        self.save()
        if rc != 0 or not (rec or {}).get("valid") or not (rec or {}).get("seeds_sha256"):
            raise CellStop("recert_invalid", rc=rc, problems=(rec or {}).get("problems"), stderr=err[-1500:])
        self.fetch("seeds", R / "seeds.json", self.local / "seeds.json")
        if sha256_file(self.local / "seeds.json") != rec["seeds_sha256"]:
            raise CellStop("seed_binding", note="fetched seeds.json differs")
        init = self.stage("init", "civ.serv_global",
                          ["init", "--job", job, "--workspace-root", ws, "--out", root, *self.flags()])
        if (init or {}).get("seed_helpers", {}).get("sha256") != rec["seeds_sha256"]:
            raise CellStop("seed_binding", flow=(init or {}).get("seed_helpers"))
        p0 = self.stage("p0", "civ.serv_global", ["p0", "--out", root], root / "p0")
        self.note_targets("p0", p0, self.record["stages"]["p0"]["end_t"])
        outcomes = {t: r.get("outcome") for t, r in ((p0 or {}).get("targets") or {}).items()}
        self.record["p0"] = {"outcomes": outcomes, "problems": (p0 or {}).get("problems")}
        if (p0 or {}).get("problems"):
            raise CellStop("p0_problems", problems=p0["problems"])
        if "original_violation" in outcomes.values():
            raise CellStop("original_violation_in_p0", targets=outcomes)
        if outcomes.get(DRIVER) == "pending":
            self.learn()
        else:
            self.end(f"target_not_pending:{outcomes.get(DRIVER)}")
        self.final()
        self.record["outcome"] = self.record["outcome"] or "finished"

    def end(self, why, **extra):
        self.record["end"] = dict(extra, reason=why, t=self.now())
        self.save()

    def learn(self):
        R = self.r
        b1 = self.batch(1, R / "root", None)
        prev = b1.get("cti")
        last_retry = None                                     # run dir of the latest productive retry
        certified = list(b1["certified"])
        if b1.get("stop"):
            return self.end(f"batch1:{b1['outcome']}")
        if certified:
            r = self.retry("retry", R / "root", b1)
            if r != "pending":
                return self.end(f"batch1_retry:{r}")
            last_retry = R / "root"
        n = 2
        while True:
            if n > CAP:
                return self.end("cap_reached")
            if not self.fits(CHILD_NEED):
                return self.end("window", prefinal_left=self.prefinal_left(), next_batch=n)
            child = n == 2 and last_retry is not None          # the stock child after a productive round 1
            info = self.batch(n, R / ("child" if child else f"batch{n}"), last_retry or R / "root",
                              capped=not child, prev=None if child else prev,
                              basis="p0" if last_retry is None else "retry")
            if info.get("cti") is not None:
                prev = info["cti"]
            out = info["outcome"]
            if out == "repeated_cti":
                return self.end("repeated_cti", batch=n)
            if out.startswith(("no_usable_cti", "skipped_time", "stage_refused")):
                return self.end(f"batch{n}:{out}")
            if info["certified"]:
                if n == CAP:
                    return self.end("cap_reached")
                label = "child-retry" if child else f"ag{n}-retry"
                r = self.retry(label, Path(info["run"]), info)
                if r != "pending":
                    return self.end(f"batch{n}_retry:{r}")
                last_retry = info["run"]
            n += 1

    def prefix(self, n, child):
        return "" if n == 1 else ("child-" if child else f"ag{n}-")

    def batch(self, n, d, parent, capped=False, prev=None, basis=None):
        """One helper round. Labels and server names follow Stages AG / AQ (root, child-*, ag<n>-*)."""
        R, ws, job = self.r, FP, self.r / "job"
        child = n == 2 and not capped
        p = self.prefix(n, child)
        name = {1: "", 2: "child-"}.get(n, f"batch{n}-") if not (n == 2 and capped) else "batch2-"
        info = {"batch": n, "run": str(d), "kind": "root" if n == 1 else ("child" if child else "capped"),
                "parent": None if parent is None else PurePosixPath(parent).name,
                "basis": basis,
                "requested": False, "candidates": None, "eligible": [], "direct": {}, "certified": [],
                "pending": [], "productive": False, "start_t": self.now()}
        self.record["rounds"].append(info)
        try:
            if n > 1:
                args = ["init", "--job", job, "--workspace-root", ws, "--out", d, "--parent", parent, *self.flags(),
                        "--sst-depth", str(CHILD_DEPTH)]
                if capped:
                    args += ["--h-batch-cap", str(CAP), "--batch", str(n)]
                self.stage(f"{p}init", "civ.serv_global", args)
            elif not self.fits(0):
                info["outcome"], info["stop"] = "pre_final_budget_exhausted", True
                return info
            sst = self.stage(f"{p}sst", "civ.serv_global", ["sst", "--out", d], d / "sst")
            ident = cti_identity(sst)
            info["cti"], info["cti_sha256"] = ident, cti_digest(ident)
            info["sst"] = {k: (sst or {}).get(k) for k in ("verdict", "target", "run_id", "reason")}
            info["sst"]["length"] = ((sst or {}).get("trace") or {}).get("length")
            if (sst or {}).get("target") not in (None, DRIVER):
                raise CellStop("witness_target_mismatch", sst_target=(sst or {}).get("target"))
            if ident is None:
                info["outcome"], info["stop"] = f"no_usable_cti:{(sst or {}).get('verdict')}", True
                return info
            if n > 1 and not child:                           # Stage AG: the stock child is not checked
                info["repeated_cti_check"] = {"previous_sha256": cti_digest(prev), "same": ident == prev}
                if ident == prev:
                    info["outcome"] = "repeated_cti"
                    return info
            self.stage(f"{p}bundle", "civ.serv_global", ["bundle", "--out", d])
            req_remote = R / f"{name}request.json"
            self.stage(f"{p}request", "civ.serv_helper_request",
                       ["build", "--bundle", d / "request-bundle.json", "--out", req_remote])
            label = "h" if n == 1 else f"h{n}"
            request = self.local / f"{label}-request.json"
            self.fetch(f"{label}-request", req_remote, request)
            info["request"] = self.request_facts(request)
            if n == 1:
                cap = min(MODEL_TIMEOUT, self.prefinal_left())
                if cap < MIN_MODEL_SECONDS:
                    info["outcome"], info["stop"] = "pre_final_budget_exhausted", True
                    return info
                self.session = str(uuid.uuid4())
                new = True
            else:
                cap = math.floor(min(MODEL_TIMEOUT, self.prefinal_left() - GUARD["child_after_model"]))
                if cap < GUARD["child_model_min"]:
                    info["outcome"] = "skipped_time:model"
                    return info
                new = self.session is None
                if new:
                    self.session = str(uuid.uuid4())
            info.update(requested=True, model_timeout_seconds=cap, session_mode="new" if new else "resume",
                        session_id=self.session)
            self.record["session_id"] = self.session
            info["request_t"] = self.now()                    # the request goes out now (session seconds)
            try:
                response, art = self.model_turn(label, request, n, new, float(cap))
            except CellStop as stop:
                if stop.outcome != "model_turn_failed":
                    raise
                info.update(outcome="model_turn_failed", stop_details=stop.details)
                return info
            order = [c.get("id") for c in json.loads(response.read_text()).get("candidates") or []]
            info["candidates"] = order
            info["candidate_expressions"] = {c.get("id"): c.get("expression") for c in
                                             json.loads(response.read_text()).get("candidates") or []}
            resp_remote, model_remote = R / f"{name}response.json", R / f"{name}model"
            self.stage_up(f"{label}-response", response, resp_remote)
            self.stage_up(f"{label}-model", art, model_remote)
            if not order:
                info["outcome"] = "empty_batch"
                return info
            try:
                gate = self.stage(f"{p}gate", "civ.serv_global",
                                  ["gate", "--out", d, "--request", req_remote, "--response", resp_remote,
                                   "--artifacts", model_remote, "--model", MODEL, "--effort", EFFORT,
                                   "--session-id", self.session], d / "gate")
            except CellStop as stop:
                if stop.outcome == f"stage_refused:{p}gate" and NO_ADMITTED in str(stop.details.get("stderr")):
                    info["outcome"] = "no_admitted_helper"
                    return info
                raise
            rows = (gate or {}).get("rows") or {}
            info["gate"] = {i: (rows.get(i) or {}).get("gate_verdict") for i in order}
            info["eligible"] = eligible = [i for i in order if (rows.get(i) or {}).get("eligible")][:self.max_h]
            for cid in eligible:
                if not self.fits(GUARD["proof"]):
                    info["direct"][cid] = "not_started_time"
                    continue
                proof = self.stage(f"{p}h-proof-{cid}", "civ.serv_global", ["h-proof", "--out", d, "--candidate", cid],
                                   d / f"h-proof-{cid}")
                info["direct"][cid] = (proof or {}).get("verdict")
                call = (self.record["stages"][f"{p}h-proof-{cid}"].get("call") or {})
                if call.get("engine_jobs") != 8:
                    raise CellStop("width_binding", label=f"{p}h-proof-{cid}", engine_jobs=call.get("engine_jobs"))
                self.save()
            info["certified"] = [c for c in eligible if info["direct"].get(c) == "proved_global"]
            info["pending"] = [c for c in eligible if info["direct"].get(c) == "pending_global"]
            info["productive"] = bool(info["certified"])
            info["outcome"] = ("certified" if info["certified"] else
                               "pending_h_not_certified" if info["pending"] else
                               "no_blocked_helper" if not eligible else "no_proved_helper")
            return info
        except CellStop as stop:
            if not stop.outcome.startswith("stage_refused"):
                raise
            info.update(outcome=stop.outcome, stderr=(stop.details.get("stderr") or "")[-800:])
            if n == 1:
                info["stop"] = True
            return info
        finally:
            info["end_t"] = self.now()
            self.save()

    def request_facts(self, path):
        data = json.loads(Path(path).read_text())
        ctx = data.get("context") or {}
        text = Path(path).read_text()
        seeds = json.loads((self.local / "seeds.json").read_text())["helpers"] if (self.local / "seeds.json").is_file() \
            else []
        return {"sha256": sha256_file(path), "max_candidates": data.get("max_candidates"),
                "anomaly_listing": "anomaly_listing" in ctx, "prior_attempts": len(ctx.get("prior_attempts") or []),
                "seed_expressions_in_request": sum(1 for s in seeds if s["expression"] in text)}

    def retry(self, label, d, info):
        if not self.fits(GUARD["retry"]):
            info["retry"] = {"status": "skipped_time", "prefinal_left": self.prefinal_left()}
            self.save()
            return "skipped_time"
        try:
            out = self.stage(label, "civ.serv_global", ["retry", "--out", d], d / "retry")
        except CellStop as stop:
            if not stop.outcome.startswith("stage_refused"):
                raise
            info["retry"] = {"status": stop.outcome, "stderr": (stop.details.get("stderr") or "")[-800:]}
            self.save()
            return stop.outcome
        end_t = self.record["stages"][label]["end_t"]
        self.note_targets(label, out, end_t)
        targets = {t: r.get("outcome") for t, r in ((out or {}).get("targets") or {}).items()}
        info["retry"] = {"status": "finished", "label": label, "run_id": (out or {}).get("run_id"),
                         "targets": targets, "end_t": end_t, "problems": (out or {}).get("problems")}
        self.save()
        return targets.get(DRIVER)

    def final(self):
        open_targets = [t for t in ("rd", "pc") if not (self.record["credits"].get(t) or {}).get("credited")]
        fin = self.record["final"] = {"open_before": open_targets}
        if not open_targets:
            fin["status"] = "not_needed"
            return self.save()
        certs = [f"{r['run']}:{c}" for r in self.record["rounds"] for c in r["certified"]]
        fin["certified"] = certs
        remaining = self.remaining()
        if self.final_cap is not None:
            fin["rehearsal_full_remaining"] = remaining
            remaining = min(remaining, self.final_cap)
        if remaining - RESERVE < FINAL_MIN:
            fin["status"] = "skipped_time"
            fin["remaining"] = remaining
            return self.save()
        q = shlex.quote
        F = self.now()
        cmd = (f"python3 -B {q(str(self.tools / 'at_server.py'))} final --cell-dir {q(str(self.r))} "
               f"--remaining {remaining:.3f} --reserve {RESERVE} --label {q('stage-at-' + self.cell + '-final')} "
               + " ".join(f"--cert {q(c)}" for c in certs))
        rc, res, err, _, end = self.remote("final", cmd, timeout=remaining + 900)
        fin.update(status="ran", rc=rc, dispatch_t=F, end_t=end - self.t0, remaining_given=remaining,
                   valid=(res or {}).get("valid"), problems=(res or {}).get("problems"),
                   prove_time_limit=(res or {}).get("prove_time_limit"), status_by_target=(res or {}).get("status"),
                   jasper_time=(res or {}).get("jasper_time"), determined=(res or {}).get("determined"),
                   run=(res or {}).get("run"), learned=((res or {}).get("plan") or {}).get("learned"),
                   stderr=err[-1500:] if rc else None)
        for k, t in (("RD", "rd"), ("PC", "pc")):
            det = ((res or {}).get("determined") or {}).get(k) or {}
            if (res or {}).get("valid") and ((res or {}).get("status") or {}).get(k) == "proven" and \
                    det.get("status") == "proven":
                self.credit(t, "final", F + det["since_tool_start_s"], stamp_epoch=det["epoch"])
        self.save()


# --- commands ---------------------------------------------------------------------------------------------------
# The Stage AT commands (stage, preflight, run, check of at-<arm>-d<d> cells) are not carried over: this module is only
# the base class of s2_cell.py. Running it directly refuses.

if __name__ == "__main__":
    raise SystemExit("s2_base.py is a library (base class of s2_cell.py); use s2_cell.py or s2_launch.py")
