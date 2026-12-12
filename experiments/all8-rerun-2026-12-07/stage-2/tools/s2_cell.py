#!/usr/bin/env python3
"""All-8 rerun stage 2: BH-S+ schedule-C cell controller (client side). Nothing happens at import.

A copy of Stage AW's controller (boundary-rfram-2026-12-01/stage-aw/tools/aw_cell.py, sha256 in pins.json; the
original is never imported or edited). Changes, all of width or location; the schedule is unchanged:
  * base class s2_base.Cell (Stage AT's, re-pinned to b5c2476 / worktrees/all8-rerun-20261207, init with
    `--consumer-jobs 8 --h-proof-jobs 8`, width binding on every stage); `start` with `--engine-jobs 8`;
  * server tools s2_server.py / s2_at_server.py / s2_runner.py (every runner call at 8 engine jobs with the native
    width readback), staged to artifacts/all8-rerun-20261207/stage-2/tools; cells under .../stage-2/p2/cells (local
    all8-rerun-2026-12-07/stage-2/p2/cells); runner labels a8s2-<cell>-<step>;
  * registered cell ids s2c-d<draw>-<case> (T 600, one lane), s2c-d<draw>-t450-<case>, suffix -l2 for two lanes;
    draws 21-26 only, pool files from stage-2/pools (s2_gather.py); rehearsal ids X-... take any pool file.
The Stage AW docstring follows (names of the old files are the old ones; read them as the s2_ copies).

Stage AW cell controller: BH-S+ schedule C, any of the nine instructions (client side). Nothing happens at import.

A copy of Stage AT2's controller (stage-at2/tools/at2_cell.py: preflight, recert, credit, record) on Stage AT's base
class (stage-at/tools/at_cell.py, imported, never modified; sha256 pinned in stage-aw/tools/pins.json), with schedule C:

  t0 = case second 600 -> recert   Stage AR's pool phase (aw_server.py recert = AT2's, unchanged)
     -> track F    one Jasper session, RD and PC under the pool, limit floor(remaining - 25 - setup), detached on the
                   server (setsid nohup), polled every 10 s (aw_server.py peek: cf_determined stamps, live); credit
                   600 + F dispatch + server stamp - tool start (the AT2 final rule). Never cut short, except that it
                   is stopped (aw_server.py stop: STOP file + SIGTERM to the runner) once every property has a credit.
     -> track L    starts only if a property is open 60 s after F was dispatched (checked by one fresh peek). If the
                   frozen driver is already proved and only the other property is open, L does not start (recorded:
                   l.reason = driver_proved_by_F). Otherwise TWO LANES, A and B, each a stock serv_global chain of its
                   own (root init --seed-helpers + P0, then round 2 the stock child after a productive retry, else
                   capped rounds on the lane's own basis; repeated-CTI check per lane; candidate cap 2 per answer;
                   round cap 4; learning mark session 1,000; Stage AG window rule). Per round:
                     1. each live lane prepares (init, SST, bundle, request), one Jasper step at a time;
                     2. both model turns run IN PARALLEL, two independent client sessions (lane A: new at its round 1,
                        then resumes its own session; lane B likewise; never shared), each with the stock cap
                        (round 1: min(300, left to the mark); later: min(300, left - 120), >= 60);
                        a lane whose turn times out or fails does not fail the round;
                     3. merge in lane order A then B: a lane-B candidate whose expression equals a lane-A candidate of
                        the same round is dropped before its proof (recorded duplicate_of). Each lane's answer goes
                        through that lane's own gate (the gate binds one provider turn to one request), so at most
                        2 + 2 = 4 candidates reach the gates and the 60 s direct proofs at 8 jobs;
                     4. each lane that certified runs its stock 60 s retry (its chain needs it as the next basis);
                        then, if both lanes hold certified helpers and no retry has closed the cell, a UNION retry
                        (aw_server.py final --fixed-limit 60, 8 jobs: seeds + every certified helper of both lanes).
                   A retry that proves every open property ends the cell (F is stopped). If F determines everything
                   first, L stops at the next safe point: between two steps; a running model turn is abandoned
                   (its seconds recorded). Learning ends by the stock rules per lane (repeated CTI, retry leaves the
                   driver not pending, cap, unusable CTI) and globally by the window rule.
     -> track F2   when learning ends without closing and at least one helper was certified: seeds + every certified
                   helper of both lanes, limit floor(remaining - 25 - setup), beside F (F has only the pool). The
                   earliest determination of any track is credited; credits[t].how names the track / step.
  Peak Jasper sessions per cell: 2 (F plus one L step, or F plus F2). The preflight refuses above 8 in the shared gate.

  --lanes 1 (Job 9; the phase-2 default): track L is ONE stock lane (lane A's names: root, h, retry, child / batchN,
  h2 / hN). Its turn runs alone; its gate, direct proofs and stock retry run as soon as the turn returns; there is no
  merge and no union retry. F to the end and F2 at the end are unchanged. --lanes 2 is the two-lane design above.
  --T 450|600 (Job 9): the meeting time. Pool key d<draw>-T<T>; session clock starts at case second T; session budget
  1,800 - T; learning mark at case second 1,600 (session 1,600 - T); credit case second = T + session seconds. The
  last final (F, F2) keeps the rule above (full remaining limit). Default 600 (the clock Stage AW ran with).

  python3 -B s2_cell.py stage --host eda-N                         # copy server tools; sha256 both ends
  python3 -B s2_cell.py run --cell s2c-d22-bge --case bge --pool-key d22-T600 --pools P --helpers H --host eda-N \
        [--lanes 1|2] [--T 600|450]
  rehearsal (no model call), --cell X-...:
        --fixtures template=CELLDIR[,h=RESP,hb=RESP,dry=RESP,...] --final-cap S [--no-f] [--l-dry] [--turn-delay S]
        [--stop-f-at S]
"""
import argparse
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid

HERE = Path(__file__).resolve().parent                 # all8-rerun-2026-12-07/stage-2/tools
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import s2_paths as SP                                  # noqa: E402
STAGE = SP.STAGE                                       # all8-rerun-2026-12-07/stage-2
L = SP.OLD                                             # read only
AREA = SP.SERVER_AREA[len(SP.FP) + 1:] + "/p2"         # artifacts/all8-rerun-20261207/stage-2/p2
TOOLS_AREA = SP.SERVER_TOOLS
SERVER_TOOLS = ("s2_server.py", "s2_at_server.py", "s2_runner.py")
DRIVERS = dict(SP.DRIVERS)                             # the frozen table (Stage AE / AG start commands)
POLICY = {"version": "C", "session_s": 1200.0, "learning_mark_s": 1000.0, "arm": "std", "max_candidates": 2,
          "round_cap": 4, "lanes": 2, "l_start_after_f_s": 60.0, "poll_s": 10.0, "union_retry_limit_s": 60,
          "peak_jasper_sessions": 2, "preflight_gate_max": 8}
LANES = ("A", "B")
TS = (450, 600)
CELL_RE = re.compile(r"^(s2c|X)-[a-z0-9]+(-[a-z0-9]+)*$")
sys.dont_write_bytecode = True


class LStop(Exception):
    """Track L stops at a safe point because every property already has a credit."""


def _v1():
    import s2_base
    return s2_base


def lane_names(lane, n, child):
    """(run dir, server request-file prefix, stage-label prefix, model-turn label) of lane `lane`, round n."""
    sfx, pre = ("", "") if lane == "A" else ("b", "b-")
    if n == 1:
        return "root" + sfx, pre, pre, "h" + sfx
    if child:
        return "child" + sfx, pre + "child-", pre + "child-", "h2" + sfx
    return "batch%d%s" % (n, sfx), pre + "batch%d-" % n, pre + "ag%d-" % n, "h%d%s" % (n, sfx)


def merge(answers):
    """Lane order A then B; a later candidate whose expression equals an earlier one is a duplicate.
    answers: [(lane, [candidate dict])] -> (kept [(lane, id)], duplicates {lane/id: lane/id})."""
    seen, kept, dup = {}, [], {}
    for lane, cands in answers:
        for c in cands:
            e = c.get("expression")
            if e in seen:
                dup["%s/%s" % (lane, c.get("id"))] = seen[e]
                continue
            seen[e] = "%s/%s" % (lane, c.get("id"))
            kept.append((lane, c.get("id")))
    return kept, dup


def make_cell(cell, host, case, key, pools, helpers, fixtures=None, final_cap=None, no_f=False, l_dry=False,
              turn_delay=0.0, stop_f_at=None, f_delay=0.0, lanes=2, T=600):
    v1 = _v1()
    if lanes not in (1, 2):
        raise SystemExit("--lanes must be 1 or 2")
    if T not in TS:
        raise SystemExit("--T must be one of %s" % (TS,))
    use_lanes = LANES[:lanes]
    policy = dict(POLICY, lanes=lanes, T=T, session_s=1800.0 - T, learning_mark_s=1600.0 - T,
                  learning_mark_case_s=1600.0)
    if lanes == 1:
        policy.update(union_retry_limit_s=None, note="one stock lane: no merge, no union retry")
    if not CELL_RE.match(cell):
        raise SystemExit("cell id must be s2c-... (registered) or X-... (rehearsal)")
    if case not in DRIVERS:
        raise SystemExit("case must be one of %s" % sorted(DRIVERS))
    rehearsal = cell.startswith("X-")
    if rehearsal != bool(fixtures) or rehearsal != (final_cap is not None):
        raise SystemExit("a rehearsal cell (X-...) needs --fixtures and --final-cap; a registered cell has neither")
    if not rehearsal and (no_f or l_dry or turn_delay or stop_f_at is not None or f_delay):
        raise SystemExit("--no-f, --l-dry, --turn-delay, --stop-f-at and --f-delay are rehearsal options")
    m = re.fullmatch(r"d(\d+)-T%d" % T, key or "")
    if m is None:
        raise SystemExit("pool key must be d<draw>-T%d (--T %d)" % (T, T))
    d = int(m.group(1))
    if not rehearsal:
        if d not in SP.DRAWS:
            raise SystemExit("a registered cell takes a stage-1 draw %s, not %d" % (SP.DRAWS, d))
        for f in (pools, helpers):
            if Path(f).resolve().parent != (STAGE / "pools").resolve():
                raise SystemExit("a registered cell reads its pool from stage-2/pools (s2_gather.py), not %s" % f)
        want = SP.c_cell_id(d, case, T, lanes)
        if cell != want:
            raise SystemExit("registered cell id for draw %d, %s, T %d, %d lane(s) is %s" % (d, case, T, lanes, want))
    v1.CASE, v1.CASE_ID, v1.DRIVER = case, "serv_insn_" + case, DRIVERS[case]
    v1.T_SHARE, v1.SESSION, v1.LEARNING_MARK = float(T), policy["session_s"], policy["learning_mark_s"]

    class CellC(v1.Cell):
        def __init__(self):
            self.cell, self.host = cell, host
            self.arm, self.draw, self.rehearsal = "std", d, rehearsal
            self.fixtures = fixtures or {}
            self.final_cap = final_cap
            self.max_h = 2
            self.fp = PurePosixPath(v1.FP)
            self.wt = self.fp / v1.WORKTREE
            sub = "rehearsal/cells" if rehearsal else "cells"
            self.area = self.fp / AREA
            self.r = PurePosixPath(SP.guard(self.area / sub / cell))
            self.local = STAGE / "p2" / sub / cell
            self.tools = PurePosixPath(TOOLS_AREA)
            self.session = None
            self.seq = 0
            self.t0 = self.deadline = self.mark = None
            self.pools, self.helpers, self.key = Path(pools), Path(helpers), key
            self.lock = threading.RLock()
            self.closed = threading.Event()
            self.watchers = {}
            self.opts = {"no_f": no_f, "l_dry": l_dry, "turn_delay": float(turn_delay or 0.0), "stop_f_at": stop_f_at,
                         "f_delay": float(f_delay or 0.0)}
            self.lanes_used = use_lanes
            self.record = {"cell": cell, "stage": "A8-S2", "engine_jobs_required": SP.JOBS, "policy": policy, "arm": "std", "draw": d, "case": case,
                           "driver": DRIVERS[case], "pool_key": key, "pools_file": str(pools),
                           "helpers_file": str(helpers), "pools_sha256": v1.sha256_file(pools),
                           "helpers_sha256": v1.sha256_file(helpers), "host": host, "rehearsal": rehearsal,
                           "pin": v1.COMMIT, "worktree": v1.WORKTREE, "server_cell": str(self.r), "model": v1.MODEL,
                           "effort": v1.EFFORT,
                           "clock": {"t_share": v1.T_SHARE, "session": v1.SESSION, "learning_mark": v1.LEARNING_MARK,
                                     "reserve": v1.RESERVE, "final_min": v1.FINAL_MIN, "guards": v1.GUARD,
                                     "cap": v1.CAP, "model_timeout": v1.MODEL_TIMEOUT},
                           "max_helpers_per_round": 2, "stages": {}, "rounds": [], "credits": {}, "tracks": {},
                           "lanes": {x: {"session_id": None, "end": None, "certified": []} for x in use_lanes},
                           "l": {"started": False}, "turns": [], "union_retries": [], "end": None,
                           "outcome": None, "overruns": []}
            if rehearsal:
                self.record["rehearsal_note"] = ("REHEARSAL: no model call; stored responses replayed through "
                                                 "synthetic provider artifacts; not evidence")
                self.record["fixtures"] = {k: str(v) for k, v in self.fixtures.items()}
                self.record["final_cap"] = final_cap
                self.record["rehearsal_options"] = self.opts

        # ---- thread-safe bookkeeping -----------------------------------------------------------------------
        def telemetry(self, row):
            with self.lock:
                v1.Cell.telemetry(self, row)

        def save(self):
            with self.lock:
                for _ in range(5):
                    try:
                        v1.Cell.save(self)
                        return
                    except RuntimeError:                  # a dict changed size while the other thread wrote it
                        time.sleep(0.05)
                v1.Cell.save(self)

        def credit(self, target, how, session_s, **extra):
            with self.lock:
                v1.Cell.credit(self, target, how, session_s, **extra)
                c = self.record["credits"]
                if all((c.get(t) or {}).get("credited") for t in ("rd", "pc")) and not self.closed.is_set():
                    self.record["closed"] = {"t": self.now(), "by": {t: c[t]["how"] for t in ("rd", "pc")}}
                    self.closed.set()
                    self.save()

        def open_targets(self):
            with self.lock:
                return [t for t in ("rd", "pc") if not (self.record["credits"].get(t) or {}).get("credited")]

        def raw_ssh(self, shell, timeout=60):
            """A transport call that does not touch the step sequence (the track watchers use it)."""
            try:
                p = subprocess.run(["ssh", *v1.SSH_OPTS, self.host, "bash -c " + shlex.quote(shell)],
                                   capture_output=True, timeout=timeout)
                return p.returncode, p.stdout.decode(errors="replace"), p.stderr.decode(errors="replace")
            except subprocess.TimeoutExpired:
                return None, "", "timeout"

        # ---- preflight (AT2's, two sessions of room) ----------------------------------------------------------
        def preflight(self):
            q = shlex.quote
            out = self.ssh("preflight-git", f"cd {q(str(self.wt))} && git rev-parse HEAD && git status --porcelain | "
                                            f"wc -l && sha256sum support/civ.tcl | cut -c1-64")[0].stdout.decode().split()
            head, dirty, civ = (out + ["", "", ""])[:3]
            self.record["server_head"] = head
            if head != v1.COMMIT or dirty != "0" or civ != v1.CIV_TCL_SHA:
                raise v1.CellStop("preflight_source_mismatch", head=head, porcelain=dirty, civ_tcl=civ)
            local = {k: v for k, v in v1.sha256_tree(v1.PEER).items() if k.startswith(("src/", "prompts/"))
                     and (k.endswith(".py") or k.startswith("prompts/")) and "__pycache__" not in k}
            listing = (f"cd {q(str(self.wt))} && find src prompts -type f \\( -path 'src/*.py' -o -path 'prompts/*' \\) "
                       f"-not -path '*__pycache__*' -print0 2>/dev/null | xargs -0 -r sha256sum")
            remote = {}
            for line in self.ssh("preflight-peer", listing)[0].stdout.decode().splitlines():
                dg, name = line.split(None, 1)
                remote[name.strip()] = dg
            if local != remote:
                raise v1.CellStop("preflight_peer_mismatch", differing=sorted(set(local) ^ set(remote))[:20])
            self.record["peer_files_checked"] = len(local)
            want = {n: v1.sha256_file(HERE / n) for n in SERVER_TOOLS}
            got = {}
            for line in self.ssh("preflight-tools", f"cd {q(str(self.tools))} && sha256sum {' '.join(SERVER_TOOLS)}"
                                 )[0].stdout.decode().splitlines():
                dg, name = line.split(None, 1)
                got[name.strip()] = dg
            if got != want:
                raise v1.CellStop("preflight_tools_mismatch", local=want, server=got)
            self.record["server_tools_sha256"] = want
            gate = self.ssh("preflight-gate", f"ls -A {q(v1.FP + '/.jasper-run-slots')} | wc -l; cut -d' ' -f1 "
                                              f"/proc/loadavg")[0].stdout.decode().split()
            self.record["preflight_gate"], self.record["preflight_load"] = int(gate[0]), float(gate[1])
            if int(gate[0]) > POLICY["preflight_gate_max"] or (not self.rehearsal and float(gate[1]) > 24.0):
                raise v1.CellStop("preflight_resources", gate=int(gate[0]), load=float(gate[1]))
            out = self.ssh("preflight-fresh", f"mkdir -p {q(str(self.r.parent))} && mkdir {q(str(self.r))} && "
                           f"mkdir {q(str(self.r / '.launcher'))} && echo ok", check=False)[0]
            if out.returncode != 0 or out.stdout.strip() != b"ok":
                raise v1.CellStop("preflight_server_cell_exists", server_cell=str(self.r))
            self.stage_up("pools", self.pools, self.r / "pool" / "pools.json")
            self.stage_up("helpers", self.helpers, self.r / "pool" / "helpers.json")
            res = self.ssh("preflight-pool", f"cd {q(str(self.wt))} && PYTHONPATH=.:src python3 -B "
                           f"{q(str(self.tools / 's2_server.py'))} resolve --pools {q(str(self.r / 'pool/pools.json'))} "
                           f"--helpers {q(str(self.r / 'pool/helpers.json'))} --key {q(self.key)}", check=False)[0]
            try:
                pool = json.loads(res.stdout.decode().strip().splitlines()[-1])
            except (ValueError, IndexError):
                raise v1.CellStop("preflight_pool_unresolved", stderr=res.stderr.decode(errors="replace")[-800:])
            self.record["pool_size"] = pool["size"]
            self.record["pool"] = pool["pool"]

        # ---- the schedule ------------------------------------------------------------------------------------
        def run(self):
            try:
                return v1.Cell.run(self)
            finally:
                self.stop_tracks("controller_exit")          # never leave a track running behind a dead controller
                self.join_watchers(120)
                self.save()

        def flow(self):
            R, ws, q = self.r, v1.FP, shlex.quote
            job = R / "job"
            self.stage("start", "civ.serv_hierarchy_native",
                       ["start", "--case", v1.CASE_ID, "--boundary", v1.BOUNDARY, "--serv-cill-exp",
                        f"{v1.FP}/references/cill-exp", "--job", job, "--workspace-root", ws,
                        "--driving-property", v1.DRIVER, "--engine-jobs", str(SP.JOBS)])
            self.t0 = time.monotonic()                            # ---- case second 600 ----
            self.deadline, self.mark = self.t0 + v1.SESSION, self.t0 + v1.LEARNING_MARK
            self.record["t0_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            self.record["t0_epoch"] = time.time()
            self.save()
            rc, rec, err, _, end = self.remote(
                "recert", f"python3 -B {q(str(self.tools / 's2_server.py'))} recert --cell-dir {q(str(R))} "
                          f"--key {q(self.key)} --case {q(v1.CASE)} --label {q(SP.LABEL + '-' + self.cell + '-recert')}")
            self.record["recert"] = {k: (rec or {}).get(k) for k in ("valid", "problems", "accepted", "dropped",
                                                                      "seeds_sha256", "run", "helpers")}
            self.record["recert"]["end_t"] = end - self.t0
            self.save()
            if rc != 0 or not (rec or {}).get("valid") or not (rec or {}).get("seeds_sha256"):
                raise v1.CellStop("recert_invalid", rc=rc, problems=(rec or {}).get("problems"), stderr=err[-1500:])
            self.fetch("seeds", R / "seeds.json", self.local / "seeds.json")
            if v1.sha256_file(self.local / "seeds.json") != rec["seeds_sha256"]:
                raise v1.CellStop("seed_binding", note="fetched seeds.json differs")
            self.seeds_sha = rec["seeds_sha256"]
            # ---- track F ----
            if self.opts["no_f"]:
                self.record["tracks"]["F"] = {"state": "not_run", "note": "rehearsal --no-f: F not launched"}
                l_at = self.now()
            else:
                self.track_start("F", [])
                l_at = self.record["tracks"]["F"]["dispatch_t"] + POLICY["l_start_after_f_s"]
            while self.now() < l_at and not self.closed.is_set():
                self.maybe_rehearsal_stop()
                time.sleep(0.5)
            if "F" in self.watchers:
                self.track_poll("F")                              # one fresh read at +60 s
            lrec = self.record["l"]
            lrec["decision_t"] = self.now()
            open_t = self.open_targets()
            lrec["open_at_decision"] = open_t
            if self.closed.is_set() or not open_t:
                lrec["reason"] = "closed_by_F_before_L"
            elif v1.DRIVER not in open_t:
                lrec["reason"] = "driver_proved_by_F"          # only the other property open: no round possible
            else:
                lrec.update(started=True, start_t=self.now())
                self.save()
                try:
                    if self.opts["l_dry"]:
                        self.dry_learn()
                    else:
                        self.learn_c()
                except LStop:
                    lrec["stopped_at_safe_point"] = {"t": self.now(), "reason": "every property credited"}
                    if not self.record.get("end"):
                        self.end("closed_during_learning")
                lrec["end_t"] = self.now()
            self.save()
            # ---- track F2 ----
            if not self.closed.is_set() and lrec.get("started"):
                certs = self.all_certs()
                if not certs:
                    self.record["tracks"]["F2"] = {"state": "not_run", "reason": "no certified helper"}
                else:
                    self.track_start("F2", certs)
            self.wait_tracks()
            self.record["outcome"] = self.record["outcome"] or "finished"

        def maybe_rehearsal_stop(self):
            s = self.opts.get("stop_f_at")
            if s is not None and self.now() >= float(s) and not self.record.get("rehearsal_stop_done"):
                self.record["rehearsal_stop_done"] = self.now()
                self.stop_tracks("rehearsal --stop-f-at")

        # ---- tracks -------------------------------------------------------------------------------------------
        def track_label(self, name):
            return "%s-%s-%s" % (SP.LABEL, self.cell, name)

        def track_start(self, name, certs):
            q = shlex.quote
            rem = self.remaining()
            tr = {"name": name, "certified": certs, "state": "skipped"}
            self.record["tracks"][name] = tr
            if self.final_cap is not None:
                tr["rehearsal_full_remaining"] = rem
                rem = min(rem, self.final_cap)
            if rem - v1.RESERVE < v1.FINAL_MIN:
                tr.update(state="skipped_time", remaining=rem)
                return self.save()
            R = self.r
            cmd = (f"python3 -B {q(str(self.tools / 's2_server.py'))} final --cell-dir {q(str(R))} "
                   f"--out-name {name} --remaining {rem:.3f} --reserve {v1.RESERVE} --label {q(self.track_label(name))} "
                   + " ".join(f"--cert {q(c)}" for c in certs))
            if name == "F" and self.opts.get("f_delay"):        # rehearsal only: F's tool starts later
                tr["rehearsal_f_delay_s"] = self.opts["f_delay"]
                cmd = "bash -c " + q("sleep %.1f; exec %s" % (self.opts["f_delay"], cmd))
            shell = (f"cd {q(str(self.wt))} || exit 97; source {q(v1.FP + '/cadencerc')} >/dev/null 2>&1; "
                     f"PYTHONPATH=.:src setsid nohup {cmd} > {q(str(R / '.launcher' / ('track-' + name + '.out')))} "
                     f"2> {q(str(R / '.launcher' / ('track-' + name + '.err')))} < /dev/null & echo PID=$!")
            F = self.now()
            proc, _, end = self.ssh(f"track-{name}-launch", shell)
            pid = proc.stdout.decode().strip().rsplit("PID=", 1)[-1]
            tr.update(state="running", dispatch_t=F, launched_t=end - self.t0, remaining_given=rem,
                      label=self.track_label(name), out=str(R / name), server_pid=pid, polls=0, poll_errors=0,
                      determined={}, peak_note="one Jasper session")
            self.save()
            w = threading.Thread(target=self.track_watch, args=(name,), daemon=True)
            self.watchers[name] = w
            w.start()

        def track_poll(self, name):
            """One read of a track (peek); credits every newly proven property; returns the peek document."""
            q = shlex.quote
            tr = self.record["tracks"][name]
            rc, so, se = self.raw_ssh(f"cd {q(str(self.wt))} && PYTHONPATH=.:src python3 -B "
                                      f"{q(str(self.tools / 's2_server.py'))} peek --cell-dir {q(str(self.r))} "
                                      f"--out-name {name} --label {q(self.track_label(name))}")
            try:
                doc = json.loads(so.strip().splitlines()[-1])
            except (ValueError, IndexError):
                with self.lock:
                    tr["poll_errors"] += 1
                return None
            with self.lock:
                tr["polls"] += 1
                if doc.get("tool_start_epoch"):
                    tr["tool_start_epoch"] = doc["tool_start_epoch"]
                if doc.get("run_dir"):
                    tr["run_dir"] = doc["run_dir"]
                for k, t in (("RD", "rd"), ("PC", "pc")):
                    det = (doc.get("determined") or {}).get(k)
                    if det and k not in tr["determined"]:
                        tr["determined"][k] = dict(det, seen_t=self.now())
                        self.telemetry({"kind": "track_determined", "track": name, "target": t,
                                        "status": det.get("status"), "since_tool_start_s": det.get("since_tool_start_s")})
                        if det.get("status") == "proven":
                            self.credit(t, name, tr["dispatch_t"] + tr.get("rehearsal_f_delay_s", 0.0) + det["since_tool_start_s"], stamp_epoch=det["epoch"],
                                        live=True)
            return doc

        def track_watch(self, name):
            tr = self.record["tracks"][name]
            while True:
                time.sleep(POLICY["poll_s"] if tr["polls"] else 3.0)
                doc = self.track_poll(name)
                if doc is None:
                    if tr["poll_errors"] > 60:
                        with self.lock:
                            tr["state"] = "watch_lost"
                            self.save()
                        return
                    continue
                if doc.get("result"):
                    self.track_result(name)
                    return
                if self.now() > v1.SESSION + 900:
                    with self.lock:
                        tr["state"] = "watch_timeout"
                        self.save()
                    return

        def track_result(self, name):
            q = shlex.quote
            tr = self.record["tracks"][name]
            rc, so, se = self.raw_ssh(f"cat {q(str(self.r / name / 'result.json'))}")
            try:
                res = json.loads(so)
            except ValueError:
                with self.lock:
                    tr["state"] = "result_unreadable"
                    self.save()
                return
            (self.local / "tracks").mkdir(exist_ok=True)
            (self.local / "tracks" / f"{name}-result.json").write_text(so)
            with self.lock:
                tr.update(state="ended", end_t=self.now(), valid=res.get("valid"), problems=res.get("problems"),
                          stopped=res.get("stopped"), not_launched=res.get("not_launched"),
                          prove_time_limit=res.get("prove_time_limit"), status_by_target=res.get("status"),
                          jasper_time=res.get("jasper_time"), result_determined=res.get("determined"),
                          run=res.get("run"), learned=[x.get("spec") for x in (res.get("plan") or {}).get("learned", [])],
                          tool_end_epoch=res.get("tool_end_epoch"))
                for k, t in (("RD", "rd"), ("PC", "pc")):
                    det = (res.get("determined") or {}).get(k) or {}
                    if res.get("valid") and (res.get("status") or {}).get(k) == "proven" and det.get("status") == "proven":
                        self.credit(t, name, tr["dispatch_t"] + tr.get("rehearsal_f_delay_s", 0.0) + det["since_tool_start_s"], stamp_epoch=det["epoch"])
                self.save()

        def stop_tracks(self, why):
            q = shlex.quote
            for name, tr in list(self.record.get("tracks", {}).items()):
                if tr.get("state") != "running":
                    continue
                rc, so, se = self.raw_ssh(f"cd {q(str(self.wt))} && python3 -B {q(str(self.tools / 's2_server.py'))} "
                                          f"stop --cell-dir {q(str(self.r))} --out-name {name}")
                with self.lock:
                    tr.setdefault("stop_requests", []).append({"t": self.now(), "why": why, "rc": rc,
                                                               "reply": so.strip()[-400:]})
                    self.telemetry({"kind": "track_stop", "track": name, "why": why, "rc": rc})
                    self.save()
                # the runner may not have written its pid yet: one more signal shortly after
                time.sleep(3)
                self.raw_ssh(f"cd {q(str(self.wt))} && python3 -B {q(str(self.tools / 's2_server.py'))} "
                             f"stop --cell-dir {q(str(self.r))} --out-name {name}")

        def join_watchers(self, limit):
            t_end = time.monotonic() + limit
            for w in list(self.watchers.values()):
                w.join(max(0.0, t_end - time.monotonic()))

        def wait_tracks(self):
            stopped = False
            while any(w.is_alive() for w in self.watchers.values()):
                self.maybe_rehearsal_stop()
                if self.closed.is_set() and not stopped:
                    stopped = True
                    self.stop_tracks("every property credited")
                time.sleep(1.0)
            self.save()

        # ---- track L: two lanes ---------------------------------------------------------------------------------
        def stage(self, label, module, args, stage_dir=None, timeout=v1.NATIVE_SSH_TIMEOUT):
            if self.closed.is_set():                            # the safe point: between two steps
                raise LStop(label)
            return v1.Cell.stage(self, label, module, args, stage_dir, timeout)

        def all_certs(self):
            return ["%s:%s" % (run, cid) for x in self.lanes_used for run, cid, _ in self.record["lanes"][x]["certified"]]

        def learn_c(self):
            R, ws = self.r, v1.FP
            job = R / "job"
            LN = self.lanes_used
            lanes = {x: {"alive": True, "prev": None, "last_retry": None, "session": None} for x in LN}
            for x in LN:                                          # roots: init with the seeds, the stock P0
                root, _, pre, _ = lane_names(x, 1, False)
                init = self.stage(f"{pre}init", "civ.serv_global",
                                  ["init", "--job", job, "--workspace-root", ws, "--out", R / root, *self.flags()])
                if (init or {}).get("seed_helpers", {}).get("sha256") != self.seeds_sha:
                    raise v1.CellStop("seed_binding", flow=(init or {}).get("seed_helpers"))
                p0 = self.stage(f"{pre}p0", "civ.serv_global", ["p0", "--out", R / root], R / root / "p0")
                self.note_targets(f"{pre}p0", p0, self.record["stages"][f"{pre}p0"]["end_t"])
                outcomes = {t: r.get("outcome") for t, r in ((p0 or {}).get("targets") or {}).items()}
                self.record["lanes"][x]["p0"] = {"outcomes": outcomes, "problems": (p0 or {}).get("problems")}
                if (p0 or {}).get("problems"):
                    raise v1.CellStop("p0_problems", lane=x, problems=p0["problems"])
                if "original_violation" in outcomes.values():
                    raise v1.CellStop("original_violation_in_p0", lane=x, targets=outcomes)
                if outcomes.get(v1.DRIVER) != "pending":
                    lanes[x]["alive"] = False
                    self.record["lanes"][x]["end"] = f"target_not_pending:{outcomes.get(v1.DRIVER)}"
                self.save()
            n = 1
            while True:
                live = [x for x in LN if lanes[x]["alive"]]
                if not live:
                    return self.end("lanes_ended", lanes={x: self.record["lanes"][x]["end"] for x in LN})
                if n > v1.CAP:
                    return self.end("cap_reached")
                if n > 1 and not self.fits(v1.CHILD_NEED):
                    return self.end("window", prefinal_left=self.prefinal_left(), next_batch=n)
                infos = {x: self.prep(x, n, lanes[x]) for x in live}
                asking = [x for x in live if infos[x].get("request_local")]
                for x in live:
                    if infos[x].get("lane_end"):
                        lanes[x]["alive"] = False
                        self.record["lanes"][x]["end"] = infos[x]["lane_end"]
                if asking:
                    if n == 1:
                        cap = min(v1.MODEL_TIMEOUT, self.prefinal_left())
                        ok = cap >= v1.MIN_MODEL_SECONDS
                    else:
                        cap = math.floor(min(v1.MODEL_TIMEOUT, self.prefinal_left() - v1.GUARD["child_after_model"]))
                        ok = cap >= v1.GUARD["child_model_min"]
                    if not ok:
                        for x in asking:
                            infos[x]["outcome"] = "skipped_time:model"
                            self.finish_info(infos[x])
                        return self.end("window", prefinal_left=self.prefinal_left(), next_batch=n, at="model")
                    self.turns(n, {x: infos[x] for x in asking}, lanes, float(cap))
                    answers = [(x, infos[x].get("candidate_list") or []) for x in asking]
                    kept, dup = merge(answers)
                    self.record["rounds_merge"] = self.record.get("rounds_merge", []) + [
                        {"batch": n, "kept": ["%s/%s" % k for k in kept], "duplicates": dup,
                         "to_gates": len(kept) + len(dup)}]
                    for x in asking:
                        self.post(x, n, infos[x], dup)
                # retries: each lane that certified (stock), then the union
                for x in live:
                    info = infos[x]
                    if not info.get("certified"):
                        if info.get("outcome") == "repeated_cti" or str(info.get("outcome", "")).startswith(
                                ("no_usable_cti", "skipped_time", "stage_refused")) or info.get("stop"):
                            lanes[x]["alive"] = False
                            self.record["lanes"][x]["end"] = self.record["lanes"][x]["end"] or \
                                f"batch{n}:{info.get('outcome')}"
                        continue
                    if n == v1.CAP:
                        lanes[x]["alive"] = False
                        self.record["lanes"][x]["end"] = "cap_reached"
                        continue
                    child = info["kind"] == "child"
                    _, _, pre, _ = lane_names(x, n, child)
                    label = f"{pre}retry"
                    r = self.retry(label, Path(info["run"]), info)
                    if not self.open_targets():
                        return self.end(f"{label}:closed")
                    if r != "pending":
                        lanes[x]["alive"] = False
                        self.record["lanes"][x]["end"] = f"batch{n}_retry:{r}"
                    else:
                        lanes[x]["last_retry"] = info["run"]
                if len(LN) > 1 and n < v1.CAP and all(self.record["lanes"][x]["certified"] for x in LN) and \
                        any(infos[x].get("certified") for x in live):
                    self.union_retry(n)
                    if not self.open_targets():
                        return self.end(f"uretry{n}:closed")
                n += 1

        def prep(self, x, n, lane):
            """init (n > 1), SST, repeated-CTI check, bundle, request; the stock batch() up to the model turn."""
            R, ws, job = self.r, v1.FP, self.r / "job"
            parent = lane["last_retry"] or (None if n == 1 else str(R / lane_names(x, 1, False)[0]))
            child = n == 2 and lane["last_retry"] is not None
            capped = n > 1 and not child
            dname, rname, pre, tlabel = lane_names(x, n, child)
            d = R / dname
            info = {"lane": x, "batch": n, "run": str(d), "kind": "root" if n == 1 else ("child" if child else "capped"),
                    "parent": None if parent is None else PurePosixPath(parent).name,
                    "basis": None if n == 1 else ("retry" if lane["last_retry"] else "p0"),
                    "requested": False, "candidates": None, "eligible": [], "direct": {}, "certified": [],
                    "pending": [], "productive": False, "start_t": self.now(), "turn_label": tlabel}
            self.record["rounds"].append(info)
            try:
                if n > 1:
                    args = ["init", "--job", job, "--workspace-root", ws, "--out", d, "--parent", parent, *self.flags(),
                            "--sst-depth", str(v1.CHILD_DEPTH)]
                    if capped:
                        args += ["--h-batch-cap", str(v1.CAP), "--batch", str(n)]
                    self.stage(f"{pre}init", "civ.serv_global", args)
                elif not self.fits(0):
                    info.update(outcome="pre_final_budget_exhausted", stop=True, lane_end="batch1:pre_final_budget")
                    return self.finish_info(info)
                sst = self.stage(f"{pre}sst", "civ.serv_global", ["sst", "--out", d], d / "sst")
                ident = v1.cti_identity(sst)
                info["cti"], info["cti_sha256"] = ident, v1.cti_digest(ident)
                info["sst"] = {k: (sst or {}).get(k) for k in ("verdict", "target", "run_id", "reason")}
                info["sst"]["length"] = ((sst or {}).get("trace") or {}).get("length")
                if (sst or {}).get("target") not in (None, v1.DRIVER):
                    raise v1.CellStop("witness_target_mismatch", lane=x, sst_target=(sst or {}).get("target"))
                if ident is None:
                    info.update(outcome=f"no_usable_cti:{(sst or {}).get('verdict')}", stop=True,
                                lane_end=f"batch{n}:no_usable_cti")
                    return self.finish_info(info)
                prev = lane["prev"]
                lane["prev"] = ident
                if n > 1 and not child:
                    info["repeated_cti_check"] = {"previous_sha256": v1.cti_digest(prev), "same": ident == prev}
                    if ident == prev:
                        info.update(outcome="repeated_cti", lane_end="repeated_cti")
                        return self.finish_info(info)
                self.stage(f"{pre}bundle", "civ.serv_global", ["bundle", "--out", d])
                req_remote = R / f"{rname}request.json"
                self.stage(f"{pre}request", "civ.serv_helper_request",
                           ["build", "--bundle", d / "request-bundle.json", "--out", req_remote])
                request = self.local / f"{tlabel}-request.json"
                self.fetch(f"{tlabel}-request", req_remote, request)
                info["request"] = self.request_facts(request)
                info["request_local"], info["request_remote"] = str(request), str(req_remote)
                return info
            except v1.CellStop as stop:
                if not stop.outcome.startswith("stage_refused"):
                    raise
                info.update(outcome=stop.outcome, stderr=(stop.details.get("stderr") or "")[-800:],
                            lane_end=f"batch{n}:{stop.outcome}")
                return self.finish_info(info)

        def finish_info(self, info):
            info["end_t"] = self.now()
            self.save()
            return info

        def turns(self, n, infos, lanes, cap):
            """Both lanes' model turns at once; each lane its own client session."""
            for x, info in infos.items():
                new = lanes[x]["session"] is None
                if new:
                    lanes[x]["session"] = str(uuid.uuid4())
                self.record["lanes"][x]["session_id"] = lanes[x]["session"]
                info.update(requested=True, model_timeout_seconds=cap, session_mode="new" if new else "resume",
                            session_id=lanes[x]["session"], request_t=self.now())
            self.save()
            results = {}

            def one(x):
                info = infos[x]
                results[x] = self.lane_turn(x, info["turn_label"], Path(info["request_local"]), n,
                                            lanes[x]["session"], info["session_mode"] == "new", cap)
            th = [threading.Thread(target=one, args=(x,), daemon=True) for x in infos]
            for t in th:
                t.start()
            for t in th:
                t.join()
            for x, info in infos.items():
                res = results.get(x) or {"rc": "thread_error", "wall": None}
                turn = {"lane": x, "batch": n, "label": info["turn_label"], "session_id": lanes[x]["session"],
                        "session_mode": info["session_mode"], "cap_s": cap, "rc": res["rc"], "wall_s": res["wall"],
                        "answered": res["rc"] == 0, "request_t": info["request_t"]}
                self.record["turns"].append(turn)
                info["turn"] = turn
                if res["rc"] == 0:
                    cands = json.loads(Path(res["response"]).read_text()).get("candidates") or []
                    info["candidate_list"] = cands
                    info["candidates"] = [c.get("id") for c in cands]
                    info["candidate_expressions"] = {c.get("id"): c.get("expression") for c in cands}
                    info["response_local"], info["art_local"] = str(res["response"]), str(res["art"])
                else:
                    info.update(outcome="model_turn_failed" if res["rc"] != "abandoned" else "model_turn_abandoned",
                                stop_details={"rc": res["rc"], "turn": info["turn_label"]})
            self.save()
            if any(r.get("rc") == "abandoned" for r in results.values()):
                raise LStop("model turn abandoned")

        def post(self, x, n, info, dup):
            """Upload the answer, the lane's gate, direct proofs (exact duplicates of lane A skipped)."""
            R = self.r
            try:
                if info.get("outcome") in ("model_turn_failed", "model_turn_abandoned"):
                    return
                child = info["kind"] == "child"
                dname, rname, pre, tlabel = lane_names(x, n, child)
                d = R / dname
                resp_remote, model_remote = R / f"{rname}response.json", R / f"{rname}model"
                self.stage_up(f"{tlabel}-response", Path(info["response_local"]), resp_remote)
                self.stage_up(f"{tlabel}-model", Path(info["art_local"]), model_remote)
                order = info["candidates"] or []
                if not order:
                    info["outcome"] = "empty_batch"
                    return
                try:
                    gate = self.stage(f"{pre}gate", "civ.serv_global",
                                      ["gate", "--out", d, "--request", info["request_remote"], "--response", resp_remote,
                                       "--artifacts", model_remote, "--model", v1.MODEL, "--effort", v1.EFFORT,
                                       "--session-id", info["session_id"]], d / "gate")
                except v1.CellStop as stop:
                    if stop.outcome == f"stage_refused:{pre}gate" and v1.NO_ADMITTED in str(stop.details.get("stderr")):
                        info["outcome"] = "no_admitted_helper"
                        return
                    raise
                rows = (gate or {}).get("rows") or {}
                info["gate"] = {i: (rows.get(i) or {}).get("gate_verdict") for i in order}
                info["eligible"] = eligible = [i for i in order if (rows.get(i) or {}).get("eligible")][:self.max_h]
                info["duplicates"] = {i: dup["%s/%s" % (x, i)] for i in order if "%s/%s" % (x, i) in dup}
                for cid in eligible:
                    if "%s/%s" % (x, cid) in dup:
                        info["direct"][cid] = "duplicate_not_proved"
                        continue
                    if not self.fits(v1.GUARD["proof"]):
                        info["direct"][cid] = "not_started_time"
                        continue
                    proof = self.stage(f"{pre}h-proof-{cid}", "civ.serv_global",
                                       ["h-proof", "--out", d, "--candidate", cid], d / f"h-proof-{cid}")
                    info["direct"][cid] = (proof or {}).get("verdict")
                    call = (self.record["stages"][f"{pre}h-proof-{cid}"].get("call") or {})
                    if call.get("engine_jobs") != 8:
                        raise v1.CellStop("width_binding", label=f"{pre}h-proof-{cid}", engine_jobs=call.get("engine_jobs"))
                    self.save()
                info["certified"] = [c for c in eligible if info["direct"].get(c) == "proved_global"]
                info["pending"] = [c for c in eligible if info["direct"].get(c) == "pending_global"]
                info["productive"] = bool(info["certified"])
                for c in info["certified"]:
                    self.record["lanes"][x]["certified"].append(
                        [info["run"], c, (info.get("candidate_expressions") or {}).get(c)])
                info["outcome"] = ("certified" if info["certified"] else
                                   "pending_h_not_certified" if info["pending"] else
                                   "no_blocked_helper" if not eligible else "no_proved_helper")
            except v1.CellStop as stop:
                if not stop.outcome.startswith("stage_refused"):
                    raise
                info.update(outcome=stop.outcome, stderr=(stop.details.get("stderr") or "")[-800:])
            finally:
                self.finish_info(info)

        def union_retry(self, n):
            q = shlex.quote
            certs = self.all_certs()
            row = {"batch": n, "certified": certs, "start_t": self.now()}
            self.record["union_retries"].append(row)
            if not self.fits(v1.GUARD["retry"]):
                row["status"] = "skipped_time"
                return self.save()
            if self.closed.is_set():
                raise LStop("uretry")
            name = f"uretry{n}"
            F = self.now()
            cmd = (f"python3 -B {q(str(self.tools / 's2_server.py'))} final --cell-dir {q(str(self.r))} "
                   f"--out-name {name} --fixed-limit {POLICY['union_retry_limit_s']} "
                   f"--label {q(self.track_label(name))} " + " ".join(f"--cert {q(c)}" for c in certs))
            rc, res, err, _, end = self.remote(name, cmd, timeout=POLICY["union_retry_limit_s"] + 900)
            row.update(status="ran", rc=rc, dispatch_t=F, end_t=end - self.t0, valid=(res or {}).get("valid"),
                       problems=(res or {}).get("problems"), status_by_target=(res or {}).get("status"),
                       jasper_time=(res or {}).get("jasper_time"), determined=(res or {}).get("determined"),
                       run=(res or {}).get("run"), prove_time_limit=(res or {}).get("prove_time_limit"),
                       stderr=err[-1500:] if rc else None)
            for k, t in (("RD", "rd"), ("PC", "pc")):
                det = ((res or {}).get("determined") or {}).get(k) or {}
                if (res or {}).get("valid") and ((res or {}).get("status") or {}).get(k) == "proven" and \
                        det.get("status") == "proven":
                    self.credit(t, name, F + det["since_tool_start_s"], stamp_epoch=det["epoch"])
            self.save()

        # ---- model turns ------------------------------------------------------------------------------------
        def lane_turn(self, x, label, request_local, n, session, new_session, timeout):
            self.telemetry({"kind": "model_start", "lane": x, "label": label, "timeout": timeout,
                            "session_mode": "new" if new_session else "resume"})
            if self.rehearsal:
                return self.replay_lane(x, label, request_local, session, new_session, timeout)
            art, acc = self.local / f"{label}-model", self.local / f"accounting-{x}"
            argv = [sys.executable, "-m", "civ.measured_claude_provider", "--claude", v1.CLAUDE, "--model", v1.MODEL,
                    "--effort", v1.EFFORT, "--timeout", f"{timeout:.3f}",
                    "--session-id" if new_session else "--resume", session,
                    "--artifact-dir", str(art), "--accounting-dir", str(acc), "--execution-class",
                    "uninterrupted_automatic", "--case-id", v1.CASE_ID, "--arm", "BH", "--purpose", "generate_helper",
                    "--group-id", self.cell, "--bound-request-sha256", v1.sha256_file(request_local),
                    "--iteration", str(n), "--target", v1.DRIVER]
            env = dict(os.environ, PYTHONPATH=str(v1.PEER / "src"))
            started = time.monotonic()
            response = self.local / f"{label}-response.json"
            with open(request_local, "rb") as rin, open(response, "wb") as rout, \
                    open(self.local / f"{label}-provider.stderr", "wb") as rerr:
                rc = self.run_turn_proc(argv, rin, rout, rerr, env, started, timeout)
            end = time.monotonic()
            self.telemetry({"kind": "model", "lane": x, "label": label, "rc": rc, "timeout": timeout,
                            "wall": end - started, "session_mode": "new" if new_session else "resume"})
            self.after(f"model:{label}", end)
            return {"rc": rc, "wall": end - started, "response": response, "art": art}

        def run_turn_proc(self, argv, rin, rout, rerr, env, started, timeout):
            """The provider process in its own process group; killed when every property is credited (abandoned) or
            after timeout + PROVIDER_GRACE (local hard timeout). Returns its rc, 'abandoned' or 'local_hard_timeout'."""
            p = subprocess.Popen(argv, stdin=rin, stdout=rout, stderr=rerr, env=env, start_new_session=True)
            with self.lock:
                self.record.setdefault("turn_pids", []).append(p.pid)
            while True:
                try:
                    return p.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    why = "abandoned" if self.closed.is_set() else (
                        "local_hard_timeout" if time.monotonic() - started > timeout + v1.PROVIDER_GRACE else None)
                    if why:
                        try:
                            os.killpg(p.pid, signal.SIGTERM)
                            p.wait(timeout=20)
                        except Exception:
                            try:
                                os.killpg(p.pid, signal.SIGKILL)
                            except OSError:
                                pass
                            p.wait()
                        return why

        def fixture_proc(self, x, label, spec, timeout, session, new_session):
            """Rehearsal only, no model: 'sleep:S' is a provider process that runs S s and answers nothing;
            'timeout:S' one that runs S s and exits 1, as the provider does when its own timeout ends the turn.
            Both run through run_turn_proc (process group, abandon, hard timeout) like a real turn."""
            kind, secs = spec.split(":", 1)
            argv = ["/bin/sh", "-c", "sleep %s; exit %d" % (float(secs), 1 if kind == "timeout" else 0)]
            started = time.monotonic()
            with open(os.devnull, "rb") as rin, open(self.local / f"{label}-fixture.stdout", "wb") as rout, \
                    open(self.local / f"{label}-provider.stderr", "wb") as rerr:
                rc = self.run_turn_proc(argv, rin, rout, rerr, dict(os.environ), started, timeout)
            end = time.monotonic()
            with self.lock:
                self.record.setdefault("rehearsal_turns", []).append(
                    {"lane": x, "label": label, "source": "fixture process " + spec, "rc": rc, "wall": end - started,
                     "session_mode": "new" if new_session else "resume", "t": self.now()})
            return rc, end - started

        def replay_lane(self, x, label, request_local, session, new_session, timeout=None):
            """Rehearsal only: Stage AT's replay with the lane's own session; optional delay (abandonable)."""
            spec = self.fixtures.get(label)
            if spec is not None and spec.split(":", 1)[0] in ("sleep", "timeout"):
                rc, wall = self.fixture_proc(x, label, spec, float(timeout or v1.MODEL_TIMEOUT), session, new_session)
                if rc != 0:
                    self.telemetry({"kind": "model", "lane": x, "label": label, "rc": rc, "timeout": timeout,
                                    "wall": wall, "rehearsal": "fixture process %s, no model call" % spec})
                    return {"rc": rc, "wall": wall}
                self.fixtures = dict(self.fixtures)
                self.fixtures.pop(label)                 # answered with no candidates (template, emptied)
            started = time.monotonic()
            delay = self.opts["turn_delay"]
            while time.monotonic() - started < delay:
                if self.closed.is_set():
                    end = time.monotonic()
                    self.telemetry({"kind": "model", "lane": x, "label": label, "rc": "abandoned", "timeout": 0.0,
                                    "wall": end - started, "rehearsal": "replay, no model call"})
                    return {"rc": "abandoned", "wall": end - started}
                time.sleep(0.5)
            mode = "new" if new_session else "resume"
            src = self.fixtures.get(label)
            tmpl = Path(self.fixtures["template"])
            if src is not None:
                resp = Path(src).read_bytes()
            else:
                obj = json.loads((tmpl / "h-response.json").read_text())
                obj["candidates"] = []
                resp = (json.dumps(obj, sort_keys=True) + "\n").encode()
            candidates = json.loads(resp)["candidates"]
            art = self.local / f"{label}-model"
            shutil.copytree(tmpl / ("h-model" if new_session else "h2-model"), art)
            req = Path(request_local).read_bytes()
            (art / "request.json").write_bytes(req)
            (art / "normalized-response.json").write_bytes(resp)
            (art / "prompt.txt").write_bytes(b"REHEARSAL (all8-rerun-2026-12-07/stage-2/tools/s2_cell.py): synthetic provider turn "
                                             b"replaying stored candidates; no model was called; not evidence.\n")
            with self.lock:
                sys.path.insert(0, str(v1.PEER / "src"))
                try:
                    from civ.generation import json_bytes
                    from civ import serv_cti as cti
                finally:
                    sys.path.remove(str(v1.PEER / "src"))
            (art / "last-message.json").write_bytes(json_bytes({"candidates": candidates}))
            flag = "--session-id" if new_session else "--resume"
            for name in ("invocation.json", "launch.json", "completion.json"):
                rec = json.loads((art / name).read_text())
                rec["session_id"] = session
                if "session_mode" in rec:
                    rec["session_mode"] = mode
                if "session_flag" in rec:
                    rec["session_flag"] = flag
                if "command" in rec:
                    for f in ("--session-id", "--resume"):
                        if f in rec["command"]:
                            i = rec["command"].index(f)
                            rec["command"][i:i + 2] = [flag, session]
                (art / name).write_bytes(json_bytes(rec))
            cti.provider_binding(art, req, resp, {"model": v1.MODEL, "effort": v1.EFFORT, "session_id": session})
            response = self.local / f"{label}-response.json"
            response.write_bytes(resp)
            end = time.monotonic()
            with self.lock:
                self.record.setdefault("rehearsal_turns", []).append(
                    {"lane": x, "label": label, "source": str(src) if src else "empty (no fixture)",
                     "session_mode": mode, "candidates": [c.get("id") for c in candidates], "binding_ok": True,
                     "t": self.now()})
            self.telemetry({"kind": "model", "lane": x, "label": label, "rc": 0, "timeout": 0.0, "wall": end - started,
                            "session_mode": mode, "rehearsal": "replay, no model call"})
            return {"rc": 0, "wall": end - started, "response": response, "art": art}

        def dry_learn(self):
            """Rehearsal --l-dry: track L's timing without Jasper and without a model: init 1 s, P0 68 s, both
            lanes' SST 10 s each, then two parallel replayed turns (--turn-delay) that are abandoned if every
            property gets a credit; steps are atomic (the safe point is between them)."""
            self.record["l"]["dry"] = steps = []
            steps_b = (("b-init", 1.0), ("b-p0", 68.0), ("b-sst", 10.0)) if len(self.lanes_used) > 1 else ()
            for label, secs in (("init", 1.0), ("p0", 68.0), ("sst", 10.0)) + steps_b:
                if self.closed.is_set():
                    raise LStop(label)
                s = self.now()
                t_end = time.monotonic() + secs
                while time.monotonic() < t_end:
                    self.maybe_rehearsal_stop()
                    time.sleep(0.5)
                steps.append({"step": label, "start_t": s, "end_t": self.now(), "jasper": "none (dry)"})
                self.save()
            for _ in range(v1.CAP):
                if self.closed.is_set():
                    raise LStop("turn")
                res, s = {}, self.now()

                def one(x):
                    started = time.monotonic()
                    while time.monotonic() - started < self.opts["turn_delay"]:
                        if x == "A":
                            self.maybe_rehearsal_stop()
                        if self.closed.is_set():
                            res[x] = ("abandoned", time.monotonic() - started)
                            return
                        time.sleep(0.5)
                    res[x] = (0, time.monotonic() - started)
                th = [threading.Thread(target=one, args=(x,), daemon=True) for x in self.lanes_used]
                for t in th:
                    t.start()
                for t in th:
                    t.join()
                for x in self.lanes_used:
                    self.record["turns"].append({"lane": x, "batch": 1, "label": "dry-" + x, "rc": res[x][0],
                                                 "wall_s": res[x][1], "answered": res[x][0] == 0, "request_t": s,
                                                 "rehearsal": "dry turn, no request, no model"})
                self.save()
                if any(r[0] == "abandoned" for r in res.values()):
                    raise LStop("turn abandoned")
            self.end("dry_turns_done")

    return CellC()


def stage_tools(host):
    v1 = _v1()
    a = SP.guard(f"{v1.FP}/{AREA}")
    t = SP.guard(TOOLS_AREA)
    subprocess.run(["ssh", *v1.SSH_OPTS, host, f"mkdir -p {t} {a}/cells {a}/rehearsal/cells"], check=True)
    subprocess.run(["scp", "-q", *v1.SSH_OPTS, *[str(HERE / n) for n in SERVER_TOOLS], f"{host}:{t}/"],
                   check=True)
    out = subprocess.run(["ssh", *v1.SSH_OPTS, host, f"cd {t} && sha256sum {' '.join(SERVER_TOOLS)}"],
                         capture_output=True, check=True).stdout.decode()
    got = {l.split()[1]: l.split()[0] for l in out.splitlines() if l.strip()}
    want = {n: v1.sha256_file(HERE / n) for n in SERVER_TOOLS}
    print(json.dumps({"staged": got == want, "sha256": want}, indent=1))
    return 0 if got == want else 1


def preflight_only(c):
    """Zero Jasper, zero model: the cell's own preflight (server head, peer, tools, gate, pool resolve) against a
    throw-away server directory p2/preflight/<cell>-<time> and a local one stage-2/p2/preflight/<cell>-<time>."""
    stamp = time.strftime("%Y%m%dt%H%M%S")
    c.local = STAGE / "p2" / "preflight" / ("%s-%s" % (c.cell, stamp))
    c.r = PurePosixPath(SP.guard(c.area / "preflight" / c.local.name))
    c.local.mkdir(parents=True)
    v1 = _v1()
    try:
        c.preflight()
        out = {"preflight_ok": True, **{k: c.record.get(k) for k in (
            "server_head", "peer_files_checked", "preflight_gate", "preflight_load", "pool_size", "server_tools_sha256")}}
        rc = 0
    except v1.CellStop as stop:
        out = {"preflight_ok": False, "outcome": stop.outcome, **stop.details}
        rc = 1
    c.save()
    print(json.dumps(out, indent=1, default=str))
    return rc


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("command", choices=("stage", "run", "preflight"))
    p.add_argument("--cell")
    p.add_argument("--case")
    p.add_argument("--pool-key")
    p.add_argument("--pools")
    p.add_argument("--helpers")
    p.add_argument("--host", default="eda-3")
    p.add_argument("--fixtures", help="rehearsal only: template=CELLDIR,h=PATH,hb=PATH,...")
    p.add_argument("--final-cap", type=float, help="rehearsal only")
    p.add_argument("--no-f", action="store_true", help="rehearsal only: do not launch track F")
    p.add_argument("--l-dry", action="store_true", help="rehearsal only: track L without Jasper or model")
    p.add_argument("--turn-delay", type=float, default=0.0, help="rehearsal only: seconds before a replayed answer")
    p.add_argument("--stop-f-at", type=float, help="rehearsal only: stop the running tracks at this session second")
    p.add_argument("--f-delay", type=float, default=0.0, help="rehearsal only: track F's server tool starts this late")
    p.add_argument("--lanes", type=int, default=1, choices=(1, 2), help="track L lanes (registered: 1)")
    p.add_argument("--T", type=int, default=600, choices=TS, help="meeting time (case second of the session start)")
    a = p.parse_args(argv)
    if a.command == "stage":
        return stage_tools(a.host)
    for k in ("cell", "case", "pool_key", "pools", "helpers"):
        if not getattr(a, k):
            raise SystemExit("%s needs --%s" % (a.command, k.replace("_", "-")))
    fixtures = dict(x.split("=", 1) for x in a.fixtures.split(",")) if a.fixtures else None
    c = make_cell(a.cell, a.host, a.case, a.pool_key, a.pools, a.helpers, fixtures, a.final_cap, a.no_f, a.l_dry,
                  a.turn_delay, a.stop_f_at, a.f_delay, a.lanes, a.T)
    if a.command == "preflight":
        return preflight_only(c)
    rec = c.run()
    print(json.dumps({k: rec.get(k) for k in ("cell", "outcome", "end", "credits", "closed", "stop",
                                              "elapsed_session_s")}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
