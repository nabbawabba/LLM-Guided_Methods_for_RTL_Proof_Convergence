#!/usr/bin/env python3
"""Stage AG global cell ag-g-<case>-<d> (BH arm; shared prefix for the M3 cut final), cases add / sw / xori / bge,
draws 6 and 7, with the global helper-batch cap N = 4 (stage-ag/PROTOCOL-DRAFT.md).

stage-u/tools-global/su_g.py is imported UNCHANGED (sha256 pinned in stage-ag/tools/pins.json; it loads stage-p sp.py
unchanged) and its bind_u() runs exactly as Stage AE's ae_g.py runs it. Then, in this process only:
  roots     su_g.HERE -> stage-ag/tools-global; su_g.AREA_PREFIX -> artifacts/boundary-rfram-20261201/stage-ag/global/;
            sp.CASES / DRAWS / ROOT_NAMES -> the four cases x (6, 7); roster ids re-tagged rp-g- -> ag-g- (retag.py);
            marker roots/<case>-<d>/ag-wrapper.json; DISPATCHED.json gets a stage_ag block;
  pin       sp.COMMIT / WORKTREE / PEER -> bd91ea3 (branch feat/rfram-hbatches-global-20261203: the opt-in
            `serv_global init --h-batch-cap N --batch n`), worktree worktrees/rfram-stageag-bd91ea3, peer
            stage-ag/client (a clean local clone of the same commit). Without the two flags that commit is 1dd8587;
  final     sp.FINAL_MAP b2_final.py / pair_final.py -> bgcl8g.py (= the Stage U entry plus `--ag-batch run:id` levels;
            a call without them is the Stage U call exactly);
  attrib    ps.ATTRIB -> server/ag_attrib.py (ps_attrib's rule plus batch<n> screens and flows);
  cell      sp.si_class returns AGCell = AGMixin over the unchanged SICell (below).

AGMixin, the controller side of the rule. The stock prefix runs unchanged: batch 1 (root), its 60 s retry, the stock
child batch (batch 2, SST depth 3) after a productive batch 1 whose retry leaves the target pending, the fork on a
naturally pending H at batch 1 or 2. Where the stock flow would end learning and go to the shared final with
  no_certified_first_batch:<empty_batch|no_admitted_helper|no_blocked_helper|no_proved_helper|model_turn_failed>
  no_naturally_pending_h:child_<certified|empty_batch|no_admitted_helper|no_proved_helper|model_turn_failed>
it keeps requesting batches, up to N = 4 in total, while the pinned target is pending and the child guard (200 s
before the learning mark t0 + 1,300 s) fits:
  * batch n >= 2 that is not the stock child runs in <cell>/batch<n> (labels ag<n>-*, model label h<n> resuming the
    case session), `init --parent P --h-batch-cap 4 --batch n --sst-depth 3 --h-proof-jobs 8`; P is the latest
    productive run with a retry (root, child or batch<k>), or the root itself (P0 basis) when nothing is certified yet;
  * a productive batch below the cap gets its own 60 s retry (child-retry / ag<n>-retry, guard 75 s, the stock
    short-retry rule); a retry that leaves the target not pending ends learning; the retry is the next basis;
  * an unproductive batch does not end learning; the next batch keeps the same parent;
  * learning ends early when a batch's SST CTI (target, trace length, exported operand frames) equals the
    immediately preceding batch's, checked right after its SST (no request, no model turn);
  * a naturally pending H at a batch >= 3 (or at a P0-basis batch) is not certified and is not forked.
The shared final assumes root + child + every later level (--ag-batch). Per-cell record `ag`: batches started /
requested / productive, helpers certified per batch, case-clock end time of each batch and of each retry, the
repeated-CTI check, the end reason. Later retries are credited only through the post-budget extension audit
(server/agaudit_tail.py, appended to the frozen audit_cell.py in place of its __main__); the stock audit_ok is the
root audit, unchanged.

  python3 -B ag_g.py <verify|check|stage|preflight|run|attrib|report> --root add-6 [--host eda-N]
  python3 -B ag_g.py probe-g --root add-6 --host eda-N     # zero Jasper: su_g.probe_u + bgcl8g.py --help
"""
import hashlib
import importlib.util
import json
import math
from pathlib import Path, PurePosixPath
import re
import shlex
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent                              # stage-ag/tools
STAGE = HERE.parent                                                 # stage-ag
L = STAGE.parent
SU_G = L / "stage-u" / "tools-global" / "su_g.py"
AG_GT = STAGE / "tools-global"
AREA_PREFIX = "artifacts/boundary-rfram-20261201/stage-ag/global/"
CASES = ("add", "sw", "xori", "bge")
DRAWS = (6, 7)
CAP = 4
COMMIT = "bd91ea3f5e1bf25a84f1f51ebffb3dd3a3a3230c"
WORKTREE = "worktrees/rfram-stageag-bd91ea3"
PEER = (STAGE / "client").resolve()
PROTOCOL = "boundary-rfram-2026-12-01/stage-ag/PROTOCOL-DRAFT.md"
SERVER_AG = {"bgcl8g.py": HERE / "server" / "bgcl8g.py"}
ATTRIB_AG = HERE / "server" / "ag_attrib.py"
AUDIT_TAIL = HERE / "server" / "agaudit_tail.py"
FINAL_MAP_AG = {"b2_final.py": "bgcl8g.py", "pair_final.py": "bgcl8g.py", "longc.py": "lccwu.py", "longh.py": "lccwu.py"}
CONT_B1 = ("empty_batch", "no_admitted_helper", "no_blocked_helper", "no_proved_helper", "model_turn_failed")
CONT_CHILD = ("certified", "empty_batch", "no_admitted_helper", "no_proved_helper", "model_turn_failed")
AG_LABEL = re.compile(r"ag([2-6])-(.+)")
H_LABEL = re.compile(r"h([2-6])")
MAIN_TAIL = '\nif __name__ == "__main__":\n'
A8_JOBS = 8                                                         # all-8 (stage-3): every Jasper call at 8
A8_NATIVE_STEPS = ("sst", "gate", "retry")                          # a later batch's consumer steps (h-proof below)
sys.dont_write_bytecode = True


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pin_problems(names):
    pins = json.loads((HERE / "pins.json").read_text())
    return [f"{n}: sha256 {sha(L / n)[:16]} != pinned {pins.get(n, '')[:16]}" for n in names if sha(L / n) != pins.get(n)]


# --- pure rule (unit-tested in test_ag.py) ----------------------------------------------------------------------------

def plan(reason, cap=CAP):
    """Where the stock flow stops learning with `reason`: ('p0', 2) | ('child', 3) to keep requesting, else None."""
    m = re.fullmatch(r"no_certified_first_batch:(.+)", reason or "")
    if m:
        return ("p0", 2) if m.group(1) in CONT_B1 and cap >= 2 else None
    m = re.fullmatch(r"no_naturally_pending_h:child_(.+)", reason or "")
    if m:
        return ("child", 3) if m.group(1) in CONT_CHILD and cap >= 3 else None
    return None


def cti_identity(out):
    """The CTI of an SST stage payload for the repeated-CTI rule, or None (no usable CTI)."""
    out = out or {}
    if out.get("verdict") != "cti" or out.get("operand_frames") is None:
        return None
    return {"target": out.get("target"), "length": (out.get("trace") or {}).get("length"),
            "frames": out.get("operand_frames")}


def cti_digest(ident):
    return None if ident is None else hashlib.sha256(json.dumps(ident, sort_keys=True).encode()).hexdigest()


def level_args(root_ids, child_ids, levels, chosen):
    """--expect / --expect-child / --ag-batch arguments for an accumulated set; refuses a set of another shape."""
    flat = list(root_ids) + list(child_ids) + [c for _, ids in levels for c in ids]
    if list(chosen) != flat:
        raise ValueError(f"chosen {list(chosen)} is not root {list(root_ids)} + child {list(child_ids)} + levels {levels}")
    if child_ids and not root_ids:
        raise ValueError("a stock child set needs a root set")
    args = [x for c in root_ids for x in ("--expect", c)] if root_ids else ["--expect-none"]
    args += [x for c in child_ids for x in ("--expect-child", c)]
    return args + [x for run, ids in levels for c in ids for x in ("--ag-batch", f"{run}:{c}")]


def audit_program(audit_cell_bytes, tail_bytes):
    text = audit_cell_bytes.decode()
    if text.count(MAIN_TAIL) != 1:
        raise ValueError("audit_cell.py does not end in exactly one __main__ block")
    return (text[:text.index(MAIN_TAIL)] + "\n" + tail_bytes.decode()).encode()


# --- the controller ---------------------------------------------------------------------------------------------------

class AGMixin:
    """The global batch cap over the stock flow (module docstring). Needs the B2/MG/Portable cell API below it."""
    AG = {}                                                         # bound module refs: lc, fb, b2, mg, rp

    def ag_init(self):
        self.ag_routed, self.ag_in_batch, self.ag_levels, self.ag_child_ids = False, False, [], []
        self.ag_cti, self.ag_retry_runs = {}, []
        self.record["ag"] = {"protocol": PROTOCOL, "cap": CAP, "pin": COMMIT, "batches": [], "stock_reason": None,
                             "end": None, "final_set": None, "levels": [], "sst": {},
                             "rule": "keep requesting batches while the pinned target is pending, up to the cap, "
                                     "before the learning mark (child guard 200 s); unproductive batches do not end "
                                     "learning; a repeated CTI (vs the preceding batch) ends it"}

    # stages: capped-batch init flags and width checks; SST identities for the repeated-CTI rule
    def stage(self, label, module, args, timeout, stage_dir=None):
        lc = self.AG["lc"]
        m = AG_LABEL.fullmatch(label)
        if m and m.group(2) == "init":
            args = [str(a) for a in args]
            if "--h-proof-jobs" in args or "--sst-depth" in args or "--consumer-jobs" in args or self.jobs != A8_JOBS:
                raise lc.CellStop("width_binding", label=label, args=args)
            # all-8 (stage-3): the later batch states the consumer width of its parent chain (8), as the core requires
            args = args + ["--sst-depth", str(self.AG["mg"].CHILD_DEPTH), "--h-proof-jobs", str(self.jobs),
                           "--consumer-jobs", str(A8_JOBS)]
            out = super().stage(label, module, args, timeout, stage_dir)
            flow = out if isinstance(out, dict) else {}
            self.record["portable"]["init"][label] = {"out": flow.get("out"), "h_proof_jobs": flow.get("h_proof_jobs"),
                                                      "consumer_jobs": flow.get("consumer_jobs")}
            if "out" not in flow or flow.get("h_proof_jobs") != self.jobs or flow.get("consumer_jobs") != A8_JOBS:
                raise lc.CellStop("width_binding", label=label, flow_width=flow.get("h_proof_jobs"),
                                  consumer_width=flow.get("consumer_jobs"), expected=A8_JOBS)
            return out
        if m and m.group(2) in A8_NATIVE_STEPS:                     # all-8: a later batch's SST / gate / retry at 8
            out = super().stage(label, module, args, timeout, stage_dir)
            call = (self.record["stages"].get(label) or {}).get("call") or {}
            self.record["ag"].setdefault("widths", {})[label] = call.get("engine_jobs")
            if call.get("engine_jobs") != A8_JOBS:
                raise lc.CellStop("width_binding", label=label, call=call, expected=A8_JOBS)
            if m.group(2) == "sst":
                self.ag_note_sst(label, out)
            return out
        if m and m.group(2).startswith("h-proof-"):
            out = super().stage(label, module, args, timeout, stage_dir)
            call = (self.record["stages"].get(label) or {}).get("call") or {}
            self.record["portable"]["direct"][label] = {
                "run_id": call.get("run_id"), "engine_jobs": call.get("engine_jobs"), "clean": call.get("clean"),
                "verdict": (out or {}).get("verdict"), "wall_including_queue": call.get("elapsed_seconds_including_queue"),
                "queue_seconds": call.get("queue_seconds")}
            if call.get("engine_jobs") != self.h_jobs or call.get("clean") is not True:
                raise lc.CellStop("width_binding", label=label, call=call, expected=self.h_jobs)
            return out
        out = super().stage(label, module, args, timeout, stage_dir)
        if label == "child-retry":                                  # all-8: the stage-3 child retry at 8
            call = (self.record["stages"].get(label) or {}).get("call") or {}
            self.record["ag"].setdefault("widths", {})[label] = call.get("engine_jobs")
            if call.get("engine_jobs") != A8_JOBS:
                raise lc.CellStop("width_binding", label=label, call=call, expected=A8_JOBS)
        if label in ("sst", "child-sst"):
            self.ag_note_sst(label, out)
        return out

    def ag_note_sst(self, label, out):
        lc = self.AG["lc"]
        ident = cti_identity(out)
        self.ag_cti[label] = ident
        self.record["ag"]["sst"][label] = {"verdict": (out or {}).get("verdict"), "target": (out or {}).get("target"),
                                           "run_id": (out or {}).get("run_id"), "cti_sha256": cti_digest(ident),
                                           "t": self.now()}
        if AG_LABEL.fullmatch(label) and (out or {}).get("target") != self.target:
            raise lc.CellStop("witness_target_mismatch", target=self.target, sst_target=(out or {}).get("target"))

    def model_turn(self, label, request_local, purpose, targets, iteration, new_session):
        if not (self.ag_in_batch and H_LABEL.fullmatch(label)):
            return super().model_turn(label, request_local, purpose, targets, iteration, new_session)
        below = super(self.AG["mg"].MGCell, self)                   # past MGCell's literal h2 rule
        if self.case_session is None:                               # batch 1's turn never completed: a new session
            self.session = str(uuid.uuid4())
            self.ag_cur["session"] = {"mode": "new", "id": self.session, "why": "no completed case-session turn"}
            out = below.model_turn(label, request_local, purpose, targets, iteration, True)
            self.case_session = self.session
            return out
        self.session = self.case_session
        self.ag_cur["session"] = {"mode": "resume", "id": self.session}
        return below.model_turn(label, request_local, purpose, targets, iteration, False)

    # routing: the stock fork is untouched; the stock shared final is where the cap continues learning
    def paired(self, run, eligible, common, pending):
        if not self.ag_routed:
            self.ag_routed = True
            self.ag_seed()
            self.ag_end(f"stock_fork:{run}")
        return super().paired(run, eligible, common, pending)

    def shared(self, final_set, reason):
        if self.ag_routed:
            return super().shared(final_set, reason)
        self.ag_routed = True
        ag = self.record["ag"]
        ag["stock_reason"] = reason
        final_set = self.ag_learn(list(final_set), reason)
        ag["final_set"] = list(final_set)
        ag["levels"] = [[r, list(ids)] for r, ids in self.ag_levels]
        if any(b["batch"] >= 2 and b["run"] != "child" for b in ag["batches"]) or self.ag_retry_runs:
            reason = f"ag:{ag['end']['reason']}"
        self.save()
        return super().shared(final_set, reason)

    def ag_seed(self):
        """Batches 1 and 2 (stock) as the B2 record has them."""
        rows, b2 = self.record["ag"]["batches"], self.record["b2"]
        if rows:
            return
        b1 = b2.get("batch1")
        if b1:
            rows.append({"batch": 1, "run": "root", "parent": None, "basis": None, "outcome": b1.get("outcome"),
                         "requested": b1.get("candidates") is not None or b1.get("outcome") == "model_turn_failed",
                         "candidates": b1.get("candidates"), "eligible": b1.get("eligible"),
                         "certified": list(b1.get("certified") or []), "pending": list(b1.get("pending") or []),
                         "productive": bool(b1.get("certified")), "end_t": b1.get("end_t"),
                         "cti_sha256": (self.record["ag"]["sst"].get("sst") or {}).get("cti_sha256"),
                         "retry": dict(b2["retry"]) if b2.get("retry") else None})
        ch = b2.get("child")
        if ch:
            rows.append({"batch": 2, "run": "child", "parent": "root", "basis": "retry", "outcome": ch.get("outcome"),
                         "requested": ch.get("candidates") is not None or ch.get("outcome") == "model_turn_failed",
                         "candidates": ch.get("candidates"), "eligible": ch.get("eligible"),
                         "certified": list(ch.get("certified") or []), "pending": list(ch.get("pending") or []),
                         "productive": bool(ch.get("certified")), "end_t": ch.get("end_t"),
                         "cti_sha256": (self.record["ag"]["sst"].get("child-sst") or {}).get("cti_sha256"),
                         "retry": None})

    def ag_end(self, why, **extra):
        self.record["ag"]["end"] = dict(extra, reason=why, t=self.now())
        self.save()

    def ag_learn(self, acc, reason):
        """The later batches; returns the accumulated certified set (root, child, levels, in that order)."""
        b2, R = self.AG["b2"], self.r
        self.ag_seed()
        how = plan(reason)
        if how is None:
            self.ag_end(f"stock:{reason}")
            return acc
        if how[0] == "p0":
            parent, n, self.ag_prev = R / "root", 2, self.ag_cti.get("sst")
        else:
            self.ag_child_ids = list(self.record["b2"]["child"].get("certified") or [])
            self.ag_prev, parent, n = self.ag_cti.get("child-sst"), R / "root", 3
            if self.ag_child_ids:
                r = self.ag_retry("child-retry", "child", self.record["ag"]["batches"][-1])
                if r != "pending":
                    self.ag_end(f"child_retry:{r}")
                    return acc
                parent = R / "child"
        need = b2.GUARD["child_setup"] + b2.GUARD["child_model_min"] + b2.GUARD["child_after_model"]
        while True:
            if n > CAP:
                self.ag_end("cap_reached")
                return acc
            if not self.fits(need):
                self.ag_end("window", prefinal_left=self.prefinal_left(), next_batch=n)
                return acc
            info = self.ag_batch(n, parent, "p0" if not acc else "retry")
            out = info["outcome"]
            if out == "repeated_cti":
                self.ag_end("repeated_cti", batch=n)
                return acc
            if out.startswith(("no_usable_cti", "skipped_time", "stage_refused")):
                self.ag_end(f"batch{n}:{out}")
                return acc
            if info["certified"]:
                acc += info["certified"]
                self.ag_levels.append((f"batch{n}", list(info["certified"])))
                if n == CAP:
                    self.ag_end("cap_reached")
                    return acc
                r = self.ag_retry(f"ag{n}-retry", f"batch{n}", info)
                if r != "pending":
                    self.ag_end(f"batch{n}_retry:{r}")
                    return acc
                parent = R / f"batch{n}"
            n += 1

    def ag_retry(self, label, run, row):
        """The stock 60 s retry on one productive run (guard 75 s); the target's outcome, or a status."""
        b2, lc = self.AG["b2"], self.AG["lc"]
        d = self.r / run
        if not self.fits(b2.GUARD["retry"]):
            row["retry"] = {"status": "skipped_time", "prefinal_left": self.prefinal_left()}
            self.save()
            return "skipped_time"
        try:
            out = self.stage(label, "civ.serv_global", ["retry", "--out", d], self.a.native_ssh_timeout, d / "retry")
        except lc.CellStop as stop:
            if not stop.outcome.startswith("stage_refused"):
                raise
            row["retry"] = {"status": stop.outcome, "stderr": (stop.details.get("stderr") or "")[-800:]}
            self.save()
            return stop.outcome
        self.note_targets(label, out)
        self.ag_retry_runs.append([label, run])
        targets = {t: r.get("outcome") for t, r in ((out or {}).get("targets") or {}).items()}
        self.decide(label, targets)
        row["retry"] = {"status": "finished", "label": label, "run_id": (out or {}).get("run_id"), "targets": targets,
                        "end_t": self.record["stages"][label].get("end_t")}
        self.save()
        return targets.get(self.target)

    def ag_batch(self, n, parent, basis):
        """Batch n in <cell>/batch<n> (the stock child_batch steps, new labels)."""
        lc, fb = self.AG["lc"], self.AG["fb"]
        R, ws, long_t = self.r, str(self.fp), self.a.native_ssh_timeout
        job, d = R / "job", R / f"batch{n}"
        info = self.ag_cur = {"batch": n, "run": f"batch{n}", "parent": parent.name, "basis": basis, "steps": [],
                              "requested": False, "candidates": None, "eligible": [], "certified": [], "pending": [],
                              "productive": False}
        self.record["ag"]["batches"].append(info)
        try:
            for label, args, sd in ((f"ag{n}-init", ["init", "--job", job, "--workspace-root", ws, "--out", d, "--parent",
                                                     parent, "--helper-objective", "strengthen", "--h-batch-cap", CAP,
                                                     "--batch", n], None),
                                    (f"ag{n}-sst", ["sst", "--out", d], d / "sst")):
                out = self.stage(label, "civ.serv_global", args, long_t, sd)
                info["steps"].append(label)
            ident = self.ag_cti.get(f"ag{n}-sst")
            info["sst"] = {k: (out or {}).get(k) for k in ("verdict", "target", "run_id", "reason")}
            info["cti_sha256"] = cti_digest(ident)
            if ident is None:
                info["outcome"] = f"no_usable_cti:{(out or {}).get('verdict')}"
                return info
            info["repeated_cti_check"] = {"previous_sha256": cti_digest(self.ag_prev), "same": ident == self.ag_prev}
            if ident == self.ag_prev:
                info["outcome"] = "repeated_cti"
                return info
            self.ag_prev = ident
            self.stage(f"ag{n}-bundle", "civ.serv_global", ["bundle", "--out", d], long_t)
            self.stage(f"ag{n}-request", "civ.serv_helper_request",
                       ["build", "--bundle", d / "request-bundle.json", "--out", R / f"batch{n}-request.json"], long_t)
            request = self.local / f"h{n}-request.json"
            self.fetch(f"h{n}-request", R / f"batch{n}-request.json", request)
            b2 = self.AG["b2"]
            cap = math.floor(min(self.a.model_timeout, self.prefinal_left() - b2.GUARD["child_after_model"]))
            if cap < b2.GUARD["child_model_min"]:
                info.update(outcome="skipped_time:model", model_cap=cap)
                return info
            saved = self.a.model_timeout
            self.a.model_timeout, self.ag_in_batch = float(cap), True
            info.update(model_timeout_seconds=cap, requested=True)
            try:
                response, art = self.model_turn(f"h{n}", request, "generate_helper", [self.target], n, False)
            except lc.CellStop as stop:
                if stop.outcome != "model_turn_failed":
                    raise
                info.update(outcome="model_turn_failed", stop=stop.details)
                return info
            finally:
                self.a.model_timeout, self.ag_in_batch = saved, False
            order = [c.get("id") for c in json.loads(response.read_text()).get("candidates") or []]
            info["candidates"] = order
            self.stage_up(f"h{n}-response", response, R / f"batch{n}-response.json")
            self.stage_up(f"h{n}-model", art, R / f"batch{n}-model")
            if not order:
                info["outcome"] = "empty_batch"
                return info
            try:
                gate = self.stage(f"ag{n}-gate", "civ.serv_global",
                                  ["gate", "--out", d, "--request", R / f"batch{n}-request.json", "--response",
                                   R / f"batch{n}-response.json", "--artifacts", R / f"batch{n}-model", "--model",
                                   lc.MODEL, "--effort", lc.EFFORT, "--session-id", self.session], long_t, d / "gate")
            except lc.CellStop as stop:
                if stop.outcome == f"stage_refused:ag{n}-gate" and fb.NO_ADMITTED in str(stop.details.get("stderr")):
                    info["outcome"] = "no_admitted_helper"
                    return info
                raise
            rows = (gate or {}).get("rows") or {}
            info["eligible"] = eligible = [i for i in order if (rows.get(i) or {}).get("eligible")][:lc.MAX_H]
            info["direct"] = {}
            for cid in eligible:
                if not self.fits(b2.GUARD["proof"]):
                    info["direct"][cid] = "not_started_time"
                    continue
                proof = self.stage(f"ag{n}-h-proof-{cid}", "civ.serv_global",
                                   ["h-proof", "--out", d, "--candidate", cid], long_t, d / f"h-proof-{cid}")
                info["direct"][cid] = (proof or {}).get("verdict")
                self.save()
            info["certified"] = [c for c in eligible if info["direct"].get(c) == "proved_global"]
            info["pending"] = [c for c in eligible if info["direct"].get(c) == "pending_global"]
            info["productive"] = bool(info["certified"])
            info["outcome"] = ("certified" if info["certified"] else
                               "pending_h_not_certified" if info["pending"] else "no_proved_helper")
            return info
        except lc.CellStop as stop:
            if not stop.outcome.startswith("stage_refused"):
                raise                                               # transport / witness mismatch: the cell stops
            info.update(outcome=stop.outcome, stderr=(stop.details.get("stderr") or "")[-800:])
            return info
        finally:
            info["end_t"] = self.now()
            self.save()

    # finals: root + child + levels
    def branch_args(self, name, chosen, extra):
        if not self.ag_levels:
            return super().branch_args(name, chosen, extra)
        try:
            sets = level_args(self.parent_set, self.ag_child_ids, self.ag_levels, chosen)
        except ValueError as exc:
            raise self.AG["lc"].CellStop("ag_binding", problem=str(exc))
        return ["--ws", self.fp, "--case", self.case_key, "--server-cell", self.r, "--driving", self.target,
                "--branch", name] + sets + list(extra)

    # audit: the stock root audit, plus the later retries re-derived by the extension
    def primary_audit(self):
        audit = super().primary_audit()
        if not self.ag_retry_runs:
            return audit
        ext = self.record["ag"]["audit_extension"] = {"runs": [list(x) for x in self.ag_retry_runs]}
        try:
            got = self.ag_extension_audit()
        except Exception as exc:                                    # no credit from the later retries, nothing else
            ext["error"] = getattr(exc, "outcome", f"{type(exc).__name__}: {exc}")
            return audit
        (self.local / "audit-ag.json").write_text(json.dumps(got, indent=2, sort_keys=True) + "\n")
        ok = {lbl for lbl, _ in self.ag_retry_runs if ((got.get("checks") or {}).get(f"{lbl}_rederived") or {}).get("ok")}
        ext.update(ok=sorted(ok), failures=got.get("failures"))
        stages = audit.setdefault("stages", {}) if isinstance(audit, dict) else {}
        for lbl in ok:
            if lbl in stages:
                raise self.AG["lc"].CellStop("ag_audit_label_clash", label=lbl)
            stages[lbl] = got["stages"][lbl]
        return audit

    def ag_extension_audit(self):
        fc, q = self.AG["rp"].fc, shlex.quote
        program = audit_program((fc.HERE / "audit_cell.py").read_bytes(), AUDIT_TAIL.read_bytes())
        self.record["ag"]["audit_extension"]["program_sha256"] = hashlib.sha256(program).hexdigest()
        runs = json.dumps([list(x) for x in self.ag_retry_runs])
        proc = self.ssh("audit-ag", f"cd {q(str(self.wt))} || exit 97; source {q(str(self.fp / 'cadencerc'))} "
                                    f">/dev/null 2>&1; PYTHONPATH=.:src python3 - {q(str(self.r))} {q(runs)}",
                        stdin=program, timeout=self.a.native_ssh_timeout, check=False)[0]
        if proc.returncode != 0:
            raise RuntimeError(f"extension audit rc {proc.returncode}: {proc.stderr.decode(errors='replace')[-800:]}")
        return json.loads(proc.stdout)

    def finalize(self):
        super().finalize()
        ag = self.record.get("ag")
        if ag is None:
            return
        rows = ag["batches"]
        ag["summary"] = {"started": len(rows), "requested": sum(1 for b in rows if b.get("requested")),
                         "productive": sum(1 for b in rows if b.get("productive")),
                         "certified_per_batch": [[b["batch"], b["run"], list(b.get("certified") or [])] for b in rows],
                         "end_t_per_batch": [[b["batch"], b.get("end_t")] for b in rows],
                         "retry_end_t": [[b["batch"], (b.get("retry") or {}).get("end_t")] for b in rows if b.get("retry")],
                         "end": ag.get("end") or {"reason": "not_reached (the cell stopped before the route)"}}
        self.save()


def make_cell(SICell, portable):
    class AGCell(AGMixin, SICell):
        AG = {"lc": portable.lc, "fb": portable.fb, "b2": portable.b2, "mg": portable.mg, "rp": portable.rp}

        def __init__(self, args, case, cfg, out):
            super().__init__(args, case, cfg, out)
            self.ag_init()
            self.record["stage_l"]["sha256"]["ag_g.py"] = sha(__file__)
            self.record["stage_l"]["sha256"].update({n: sha(p) for n, p in SERVER_AG.items()})
    for n in ("stage", "model_turn", "paired", "shared", "branch_args", "primary_audit", "finalize"):
        if not callable(getattr(SICell, n, None)):
            raise SystemExit(f"ag_g.py: the composed cell has no {n}")
    return AGCell


# --- binding (in the ae_g.py pattern) ----------------------------------------------------------------------------------

PINNED = ("stage-u/tools-global/su_g.py", "stage-u/tools/retag.py", "stage-p/tools-global/sp.py")
ROOT_NAMES = tuple(f"{c}-{d}" for c in CASES for d in DRAWS)
_LOADED = {}


def load():
    """su_g (and through it sp, ps, cw, ctl) once per process, pins checked first."""
    if _LOADED:
        return _LOADED["su_g"]
    p = pin_problems(PINNED)
    if p:
        raise SystemExit(f"ag_g.py refused: {p}")
    spec = importlib.util.spec_from_file_location("su_g", SU_G)
    su_g = importlib.util.module_from_spec(spec)
    sys.modules["su_g"] = su_g
    spec.loader.exec_module(su_g)
    _LOADED.update(su_g=su_g, roster_problems=su_g.sp.roster_problems, si_class=su_g.sp.si_class)
    return su_g


def marker(root):
    su_g = load()
    m = Path(su_g.HERE) / "roots" / root / "ag-wrapper.json"
    if not m.exists():
        with m.open("x") as f:
            f.write(json.dumps({"wrapper": "stage-ag/tools/ag_g.py", "wrapper_sha256": sha(__file__),
                                "su_g_sha256": sha(SU_G), "sp_sha256": sha(su_g.SP),
                                "retag_sha256": sha(L / "stage-u" / "tools" / "retag.py"),
                                "roster_sha256": sha(Path(su_g.HERE) / "roster.json"),
                                "server_sha256": {n: sha(x) for n, x in dict(su_g.SERVER_U, **SERVER_AG).items()},
                                "attrib_sha256": sha(ATTRIB_AG), "audit_tail_sha256": sha(AUDIT_TAIL),
                                "pin": {"commit": COMMIT, "worktree": WORKTREE, "peer": str(PEER)},
                                "client_tables": su_g.STATE.get("tables"), "prem_tool_map": su_g.STATE.get("tool_map"),
                                "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                               indent=1, sort_keys=True) + "\n")


def bind_ag(gt=AG_GT, area_prefix=AREA_PREFIX, cases=CASES, draws=DRAWS, tag="ag-g-", wrap=None):
    """The Stage AG binding; the rehearsal (ag_rehearse.py) passes its own roots, area, ids and a cell wrapper."""
    su_g = load()
    sp, retag = su_g.sp, su_g.retag
    su_g.HERE = gt
    su_g.AREA_PREFIX = area_prefix
    su_g.bind_u()                                                   # Stage U binding, unchanged
    sp.CASES, sp.DRAWS, sp.ROOT_NAMES = cases, draws, tuple(f"{c}-{d}" for c in cases for d in draws)
    sp.roster_problems = retag.retag(_LOADED["roster_problems"], [('f"rp-g-', f'f"{tag}', 1)])
    sp.COMMIT, sp.WORKTREE, sp.PEER = COMMIT, WORKTREE, PEER
    sp.FINAL_MAP = dict(FINAL_MAP_AG)
    sp.SERVER = dict(sp.SERVER, **SERVER_AG)
    sp.ps.ATTRIB = ATTRIB_AG
    si_class = _LOADED["si_class"]
    sp.si_class = lambda portable, PSCell: (wrap or (lambda C, pt: C))(make_cell(si_class(portable, PSCell), portable),
                                                                        portable)
    su_g.marker = marker
    claim_u = sp.claim

    def claim_ag(root, record):
        record = dict(record, stage_ag={"protocol": PROTOCOL, "wrapper_sha256": sha(__file__), "su_g_sha256": sha(SU_G),
                                        "draws": list(draws), "cases": list(cases), "cap": CAP,
                                        "pin": {"commit": COMMIT, "worktree": WORKTREE},
                                        "server_sha256": {n: sha(x) for n, x in SERVER_AG.items()},
                                        "attrib_sha256": sha(ATTRIB_AG), "audit_tail_sha256": sha(AUDIT_TAIL)})
        claim_u(root, record)
    sp.claim = claim_ag
    if (sp.HERE, sp.ROSTER, sp.ROOTS) != (gt, gt / "roster.json", gt / "roots") or \
            sp.AREA_PREFIX != area_prefix or sp.bind.__defaults__[1] != gt / "roots" or \
            sp.FINAL_MAP["b2_final.py"] != "bgcl8g.py":
        raise SystemExit("ag_g.py: binding did not take")
    return sp


def probe_g(root, host):
    """Zero Jasper, zero model: su_g.probe_u on the staged tools, then bgcl8g.py --help through ucase, and the
    --ag-batch argv split on a sample (bgcl8g.split_argv, no import of the final chain)."""
    import subprocess
    su_g = load()
    out = su_g.probe_u(root, host)
    e = su_g.sp.load_json(su_g.sp.ROSTER)["cells"][root]
    cfg = su_g.sp.load_json(AG_GT / e["config"])
    q = shlex.quote
    tools = f"{cfg['fp']}/{cfg['server_area']}/tools"
    pre = f"cd {q(cfg['fp'] + '/' + cfg['worktree'])} && source {q(cfg['fp'] + '/cadencerc')} >/dev/null 2>&1; PYTHONPATH=.:src "
    split = ("import sys, json; sys.path.insert(0, sys.argv[1]); import bgcl8g; "
             "print(json.dumps(bgcl8g.split_argv(['run', '--expect', 'h_a', '--ag-batch', 'batch3:h_b', "
             "'--ag-batch', 'batch3:h_c', '--ag-batch', 'batch4:h_d'])))")
    cmds = {"bgcl8g_help": pre + f"python3 -B {q(tools + '/bgcl8g.py')} --help",
            "bgcl8g_split": pre + f"python3 -B -c {q(split)} {q(tools)}"}
    for k, c in cmds.items():
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host, "bash -c " + q(c)],
                           capture_output=True, text=True, timeout=600)
        out["calls"][k] = {"rc": r.returncode, "stdout": r.stdout[-3000:], "stderr": r.stderr[-1500:]}
    want = [["run", "--expect", "h_a"], [["batch3", ["h_b", "h_c"]], ["batch4", ["h_d"]]]]
    try:
        split_ok = json.loads(out["calls"]["bgcl8g_split"]["stdout"]) == want
    except ValueError:
        split_ok = False
    out["bgcl8g_help_ok"] = out["calls"]["bgcl8g_help"]["rc"] == 0 and "--expect-child" in out["calls"]["bgcl8g_help"]["stdout"]
    out["bgcl8g_split_ok"] = split_ok
    out["ok"] = bool(out["ok"] and out["bgcl8g_help_ok"] and split_ok)
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    su_g = load()
    p = su_g.problems() + [f"missing {n}" for n, x in dict(SERVER_AG, attrib=ATTRIB_AG, tail=AUDIT_TAIL).items()
                           if not Path(x).is_file()]
    if p:
        print(json.dumps({"refused": p}, indent=1))
        return 2
    sp = bind_ag()
    root = argv[argv.index("--root") + 1] if "--root" in argv[:-1] else None
    if root not in ROOT_NAMES:
        print(json.dumps({"refused": [f"--root must be one of {list(ROOT_NAMES)}"]}, indent=1))
        return 2
    if argv and argv[0] == "probe-g":
        host = argv[argv.index("--host") + 1] if "--host" in argv[:-1] else None
        if not host:
            print(json.dumps({"refused": ["probe-g --root <case>-<d> --host eda-N"]}, indent=1))
            return 2
        out = probe_g(root, host)
        print(json.dumps(out, indent=1, sort_keys=True))
        return 0 if out["ok"] else 2
    rc = sp.main(argv)
    if su_g.STATE and argv and argv[0] in ("check", "stage", "preflight"):
        marker(root)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
