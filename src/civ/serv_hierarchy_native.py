"""Native phases of the SERV hierarchy-only pilot.

Four capabilities, each one gated runner call in its own phase directory with
its purpose, engine jobs, limits, queue and elapsed seconds recorded:

  consumer  original connected testbench, original 2P/5E, clock and serv.init;
            one stopat per output port of the selected instance; boundary,
            hierarchy and connected-init inventory before and after the cut;
            optional certified contracts assumed; one prove of both targets; each
            CEX trace gets every non-clock boundary port added before its one save
  provider  the selected module as its own top, same analyze/defines (plus the
            table's explicit top parameters, if any), effective parameters read
            back, empty init (all state X), free inputs; two neutral smoke
            covers; optional single-cycle contract assertions
  replay    one cover on the original connected model (no cut) pinning reset,
            every resolved cut-output value per frame and the original
            violation at the last frame
  blocking  the pre-proof witness gate: the consumer's exact context (cut, 5E,
            init, certified C) and one finite cover per admitted candidate, with
            the candidate inside the window only, beside a baseline cover of the
            driving CEX (civ.blocking); eligibility only, never certification.
            `provider --gate` proves only its individually blocked subset, and
            `consumer --require-gate` imports only gate-bound providers
  B0        not here: the shared `civ.experiments` runner executes each prepared
            case.json unchanged; `prepare-suite` only writes the commands

Q=H (M2): `consumer --goal-*` proves one global helper H instead of the original
targets, in the same consumer context with the same gate-bound C. The goal is one
plain optional record re-derived on every use by `helper_goal` from the runtime's
`serv_global.revalidate_helper` (exact key and expression bytes, same job and source
pins, blocked gate with covered baseline, direct proof natively `pending_global` under
the unchanged ordinary policy, no cut-private name). Its CEX replays end in `!(H)`; a
covered replay refutes H, never an original target. `verify_modular` certifies H from
an attributable Q proof. Without a goal every script, record and verdict is unchanged.
A forced development entry (opt-in, `serv_bc_loop init --forced-development`) binds the
same helper with `route: forced_development`; it waives only the pending-direct condition
(the direct proof must exist at the ordinary policy and be pending or proved), keeps every
other check, and its label is part of the goal and certificate it produces.

M1 (consumer-local helpers, driven by serv_bc_loop): `helper_sst` on a strictly pending
target of a gate-bound consumer, `helper_request`/`helper_admission` (request layer, declared
measured provider turn), `helper_gate` (serv_cti shared assembly, empty-init effective
context), `local_proof` (one blocked helper, initialized consumer, exactly its C, no target or
peer), and `consumer(local_proofs=...)`, which assumes only `load_local` re-derived proved
helpers whose C dependencies are all imported identically. No local helper reaches a provider,
a connected replay or a Q=H consumer. Without local proofs every script, record and verdict is
unchanged.

Evidence is never read from a phase's own record. Every verdict that feeds a
later step (a certified contract, an abstract counterexample, a replay verdict)
is re-derived from the retained run: the phase script is re-rendered from its
bound inputs and must equal the retained script byte for byte and the run
manifest's digest; the events come from the run's own events.jsonl and must
equal result.json; the run must be clean; and the classification is redone.

Nothing here generates a contract. Contract text comes from a file the caller
supplies (separate tool-free generation). Single-cycle interface relations, and
entries explicitly marked `shape: hold_v1` or `shape: capture_v1` that match that template, are
rendered and certified; every other temporal candidate is recorded as
unsupported and is never asserted, certified or imported.
"""

import argparse
import copy
import functools
import html
import json
import os
from pathlib import Path
import re
import runpy
import sys
from uuid import uuid4

from . import blocking as blk
from . import experiments, generation, helper_flow, runner, serv_helper
from . import serv_guards as guards
from . import serv_helper_request as hreq
from . import serv_hierarchy_request as bridge
from . import serv_hierarchy as h
from .experiments import Case, Settings
from .generation import digest, json_bytes

ADAPTER = "serv_hierarchy"
SUITE = Path(__file__).resolve().parents[2] / "benchmarks" / "pilot" / "serv_hierarchy"
EMPTY_INIT = SUITE / "empty.init"
REPORT_FILE = "helper-native.json"
QUEUE_TIMEOUT_SECONDS = 300
# Fixed per-phase budgets. The consumer prove limit equals the B0 limit.
BUDGETS = {
    "consumer": {"engine_jobs": 2, "limits": {"consumer": 60}, "watchdog_seconds": 150},
    "provider": {"engine_jobs": 2, "limits": {"smoke": 10, "contract": 30}, "watchdog_seconds": 180},
    "replay": {"engine_jobs": 2, "limits": {"replay": 60}, "watchdog_seconds": 150},
    # One call: baseline + up to 3 candidates + joint, each cover up to 60 s.
    "blocking": {"engine_jobs": 2, "limits": {"blocking": 60}, "watchdog_seconds": 600},
    # M1 consumer-local helper phases: the shared BH policy (serv_cti.BUDGET): 60 s per property,
    # jobs 2, 150 s whole-call watchdog. The H gate's 150 s is a whole-batch cap (baseline + <= 2
    # covers), not a promise each cover can spend 60 s; the C gate above keeps its 600 s cap.
    "sst": {"engine_jobs": 2, "limits": {"consumer": 60}, "watchdog_seconds": 150},
    "hgate": {"engine_jobs": 2, "limits": {"consumer": 60}, "watchdog_seconds": 150},
    "hproof": {"engine_jobs": 2, "limits": {"consumer": 60}, "watchdog_seconds": 150},
    # Opt-in divergence report (serv_bc_loop init --divergence-report): one call of small covers in the provider
    # scope, each up to 20 s; no new cover starts after DIVERGENCE_PROBE_SECONDS, so the whole call stays inside
    # the watchdog (scope load + 120 s + one last cover).
    "diverge": {"engine_jobs": 2, "limits": {"divergence": 20}, "watchdog_seconds": 240},
    # Opt-in relevance (serv_bc_loop init --divergence-relevance): one elaboration of the abstract consumer's cut
    # design, no proof; Jasper's own cone query per original target. Once per job.
    "relevance": {"engine_jobs": 2, "limits": {}, "watchdog_seconds": 150},
    # Opt-in feedback inputs (serv_bc_loop init --divergence-feedback-inputs): one elaboration of the provider scope,
    # no proof; Jasper's own equivalence and fan-in queries per retained input. Once per job.
    "feedback": {"engine_jobs": 2, "limits": {}, "watchdog_seconds": 150},
}
# Opt-in job-wide engine width (`start --engine-jobs W`): written to job.json only when given; every phase of
# that job then runs, and is re-derived, with engine_jobs W and its unchanged limits and watchdog. Without the
# key every budget is BUDGETS[phase] itself, so default scripts, records and revalidation are unchanged.
ENGINE_JOBS_KEY = "engine_jobs"
JOB_ENGINE_WIDTHS = (2, 4, 8)
# Opt-in cut final (cut_final): the stock consumer script of the original targets with exactly the certified C
# and local H assumed, its one prove limit set to the final's seconds and per-target determination stamps
# (Jasper -on_determined, as civ.serv_b0) around the same prove. Watchdog = limit + margin.
CUT_FINAL_KIND = "cut_final"
CUT_FINAL_WATCHDOG_MARGIN = 120
CUT_FINAL_JOBS = (2, 4, 8)
# Opt-in imported global helpers of a cut final (Stage L M2): invariants of the CONNECTED design, each with its own
# initialized direct proof record (verified by the caller), assumed on the cut after the contracts. Sound because every
# connected trace is a cut trace and satisfies them. A name inside the cut instance (other than its ports) is refused.
IMPORTED_ASSUME = re.compile(r"civ_ih_[A-Za-z0-9_]{1,48}")
IMPORTED_KEYS = ("assume", "expression", "proof")
GATE_KIND = "blocking_gate"
GATE_FILE = "admitted-contracts.json"
GATE_REQUEST = "admitted-request.json"
GATE_RESPONSE = "admitted-response.json"
GATE_PREFIX = "G"
DRIVING_ORDER = h.DRIVING_ORDER        # default learning order; a job may pin one (h.driving_order)
MAX_CONTRACTS = 3
CONTRACT_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
RUN_ID = re.compile(r"[A-Za-z0-9_.-]+")
TRACE_FILE = re.compile(r"civ-trace-[0-9]+\.vcd")
NATIVE_TASK = "<embedded>"
CONTRACTS_FILE = "contracts.json"
# Opt-in seed contracts (serv_bc_loop init --seed-contracts): a provider phase whose contracts file carries a `seed`
# binding instead of a gate binding. Each seed law is proved by the unchanged provider script in this job's own scope;
# its binding only records where the text came from (soundness never depends on it). Seeds are imported only where the
# caller names their phases (`seed_phases`), never through the gate route, and never without require_gate.
SEED_KEYS = ("entries", "seed_sha256", "source_cell")
SEED_ENTRY_KEYS = ("name", "source_id", "source_round", "text_sha256")
SEED_PREFIX = "seed_"
REPLAY_COVER = "civ_h_replay"
UNSUPPORTED = "unsupported_in_this_execution"
# The accepted cover convention (shared_gray_cut.cover_classification): one
# ordinary record, no helper/SST/bound, and status == validity == raw reason.
ORDINARY_FLAGS = (("helper", "0"), ("target_bound", "0"), ("sst", "0"))
COVER_VERDICTS = {"covered": "original_violation_witness",
                  "unreachable": "spurious_for_this_projection"}
# Q=H goal (optional; absent = the original RD/PC goals, byte for byte). A covered Q=H
# replay refutes H in the original design; it is never an original-target violation.
GOAL_COVER_VERDICTS = {"covered": "h_violated_in_original",
                       "unreachable": "spurious_for_this_projection"}
GOAL_BINDING_KEYS = ("candidate_id", "global_run_dir", "helper_key")
PENDING_GLOBAL = "pending_global"
# The unchanged ordinary direct-H policy a natural Q=H entry requires (the B0/consumer limit).
DIRECT_POLICY = {"prove_seconds": 60, "engine_jobs": 2, "watchdog_seconds": 150}
# A direct H screen may run at a declared non-default width (serv_global init --h-proof-jobs); its re-derived record
# carries that width in policy.engine_jobs, already bound to the run's manifest and native readback.
DIRECT_JOBS = (2, 4, 8)            # serv_global.H_PROOF_JOBS: the default and the declarable widths only


def direct_policy_is(policy, **expected):
    """`policy` is DIRECT_POLICY updated by `expected`, except that engine_jobs may be any DIRECT_JOBS width."""
    jobs = policy.get("engine_jobs") if isinstance(policy, dict) else None
    if type(jobs) is not int or jobs not in DIRECT_JOBS:          # no bool or float (8.0)
        return False
    return dict(policy, engine_jobs=DIRECT_POLICY["engine_jobs"]) == dict(DIRECT_POLICY, **expected)
# Opt-in native limit of the FIRST Q=H consumer (zero contracts) of a modular loop: an integer
# 61..300 s, persisted in that phase's own record as `prove_seconds`; every other consumer, and
# every record without the key, keeps BUDGETS["consumer"]. Bounds are inclusive.
QUERY_SECONDS = (61, 300)
QUERY_SECONDS_KEY = "prove_seconds"
MODULAR_KIND = "modular_q_eq_h"
# Explicit forced development entry: the natural binding plus this route, never inferred. It waives
# only the natural pending-direct condition: the direct proof must still exist at DIRECT_POLICY with
# one of FORCED_DIRECT_VERDICTS. Gate, grammar, identity and scope checks are unchanged.
FORCED_ROUTE = "forced_development"
FORCED_BINDING_KEYS = ("candidate_id", "global_run_dir", "helper_key", "route")
FORCED_DIRECT_VERDICTS = (PENDING_GLOBAL, "proved_global")
# Development trigger control (opt-in `serv_global h-proof --proof-seconds N`, N < 60): a direct H
# proof under a shorter limit carries this route. Only a binding with the same route may enter Q=H
# from it, under the natural rule otherwise (pending, blocked gate, scope); never an evaluation result.
SHORT_H_ROUTE = "trigger_control_short_h_budget"
SHORT_H_SECONDS = range(1, DIRECT_POLICY["prove_seconds"])
GOAL_ROUTES = (FORCED_ROUTE, SHORT_H_ROUTE)


class Refused(ValueError):
    pass


class GoalIneligible(Refused):
    """A consistent, re-derived global helper that is not a natural Q=H goal (an outcome, not bad evidence).

    `outcome` is `unresolved_h_scope` (cut-private names) or `unresolved_q_eq_h_ineligible` (no
    blocked gate with a covered baseline, or no direct proof natively pending at the ordinary policy).
    Corrupt, mismatched or foreign metadata, source or context is a plain `Refused` instead.
    """

    def __init__(self, outcome, reason):
        super().__init__(reason if reason.startswith(outcome) else f"{outcome}: {reason}")
        self.outcome = outcome


# --- per-process revalidation memo ---------------------------------------------------
#
# revalidate_blocking -> gate_inputs -> revalidate_consumer -> load_certified(require_gate)
# -> gate_binding -> revalidate_blocking of every earlier round re-derives the same
# write-once phases again and again (the cost doubles per round). Within one process each
# distinct (function, resolved job/phase/workspace, record.json sha256) is re-derived in
# full once; a repeat returns a deep copy of that result only while the sha256 of every
# file it read (and every directory it listed), nested calls included, is unchanged.
# Refusals and other exceptions are never stored, so they are re-derived and raised again.
# serv_global.revalidate_helper uses the same memo.

_MEMO = {}
_READS = []
_HOOKED = []
_UNTRACKED = ("untracked", "")
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC


def clear_revalidation_cache():
    """Forget every memoized revalidation (a new process starts empty)."""
    _MEMO.clear()


def _audit(event, args):
    if not _READS or event not in ("open", "os.listdir", "os.scandir"):
        return
    try:
        if event == "open":
            name, mode, flags = args
            if isinstance(mode, str) and any(c in mode for c in "wax+"):
                return
            if mode is None and (flags or 0) & _WRITE_FLAGS:
                return
            if isinstance(name, int):
                _READS[-1].add(_UNTRACKED)
                return
            name = os.path.abspath(os.fsdecode(name))
            if not name.endswith((".py", ".pyc")):   # imported code is fixed for the process
                _READS[-1].add(("file", name))
        elif not isinstance(args[0], int):
            _READS[-1].add(("dir", os.path.abspath(os.fsdecode("." if args[0] is None else args[0]))))
        else:
            _READS[-1].add(_UNTRACKED)
    except Exception:   # an audit hook must never break the read it observes
        _READS[-1].add(_UNTRACKED)


def _fingerprint(item):
    kind, name = item
    try:
        if kind == "dir":
            return digest("\n".join(sorted(os.listdir(name))).encode())
        with open(name, "rb") as stream:
            return digest(stream.read())
    except OSError:
        return None


def memoized_revalidation(key):
    """Memoize a revalidator per process, keyed by `key(*args)` and checked against its read set."""
    def wrap(function):
        @functools.wraps(function)
        def memo(*args, **kwargs):
            try:
                found = (function.__name__,) + key(*args, **kwargs)
            except (TypeError, ValueError, OSError):
                return function(*args, **kwargs)
            entry = _MEMO.get(found)
            if entry is not None and all(_fingerprint(item) == seen for item, seen in entry[1].items()):
                if _READS:
                    _READS[-1].update(entry[1])
                return copy.deepcopy(entry[0])
            if not _HOOKED:
                sys.addaudithook(_audit)
                _HOOKED.append(True)
            _READS.append(set())
            try:
                value = function(*args, **kwargs)
            finally:
                reads = _READS.pop()
                if _READS:
                    _READS[-1].update(reads)
            if _UNTRACKED in reads:
                _MEMO.pop(found, None)
            else:
                _MEMO[found] = (copy.deepcopy(value), {item: _fingerprint(item) for item in sorted(reads)})
            return value
        return memo
    return wrap


def _phase_key(job, phase_dir, workspace):
    return (str(Path(job).resolve()), str(Path(phase_dir).resolve()), str(Path(workspace).resolve()),
            digest((Path(phase_dir) / "record.json").read_bytes()))


def descriptor():
    return {"original_targets": list(h.TARGETS.values()),
            "original_assumptions": list(h.ASSUMPTIONS)}


def suite_manifest():
    return json.loads((SUITE / "manifest.json").read_text())


def write_new(path, data):
    with Path(path).open("xb") as stream:
        stream.write(data)


def job_record(job):
    return json.loads((Path(job) / "job.json").read_text())


def boundary_of(job):
    return h.BOUNDARIES[job_record(job)["boundary"]]


def load_case(job):
    """The prepared case, hash-verified, and bound to the job record once it exists."""
    case = Case.load(Path(job) / "prepared" / "case.json")
    case.verify_inputs()
    if case.case_id not in {c["case_id"] for c in suite_manifest()["cases"]}:
        raise Refused(f"{case.case_id} is not a hierarchy suite case")
    if case.targets != tuple(h.TARGETS.values()):
        raise Refused("Prepared case does not carry the two original targets")
    if (Path(job) / "job.json").exists():
        record = job_record(job)
        if (record.get("case_id") != case.case_id or record.get("prepared_case_sha256")
                != digest((Path(job) / "prepared" / "case.json").read_bytes())):
            raise Refused("The prepared case is not the one this job was started with")
    return case


def source_check(job, boundary):
    prepared = Path(job) / "prepared"
    return h.verify_source(boundary, (prepared / boundary.source_file).read_text(),
                           (prepared / boundary.parent_file).read_text())


def start(cill_exp, case_id, job, boundary_key="decode", driving_property=None, local_helper_objective=None,
          engine_jobs=None):
    """Prepare one case into a fresh job and check the boundary against its bytes.

    `driving_property` (optional, rd or pc) pins the one original target that may drive learning in every flow
    on this job (h.driving_order); it is written to job.json only when given, so a default job is unchanged.
    `local_helper_objective` (optional, a non-default serv_helper_request objective) is carried by every
    consumer-local H bundle of this job (local_objective); also written only when given.
    `engine_jobs` (optional, one of JOB_ENGINE_WIDTHS) runs every native phase of this job at that engine width
    (phase_budget); also written only when given.
    """
    job = Path(job)
    pin = {} if driving_property is None else {h.DRIVING_PROPERTY: driving_property}
    h.driving_order(pin)                                      # refused before anything is created
    if local_helper_objective is not None:
        pin[h.LOCAL_HELPER_OBJECTIVE] = local_helper_objective
        local_objective(pin)                                  # refused before anything is created
    if engine_jobs is not None:
        pin[ENGINE_JOBS_KEY] = engine_jobs
        job_engine_jobs_of(pin)                               # refused before anything is created
    if job.exists():
        raise Refused(f"Refusing to reuse {job}")
    job.mkdir(parents=True)
    runpy.run_path(str(SUITE / "prepare.py"))["prepare"](cill_exp, case_id, job / "prepared")
    case = load_case(job)
    boundary = h.BOUNDARIES[boundary_key]
    record = {
        "adapter": ADAPTER, "case_id": case.case_id, "boundary": boundary.key,
        "instance": boundary.instance, "module": boundary.module,
        "prepared_case_sha256": digest((job / "prepared" / "case.json").read_bytes()),
        "source_check": source_check(job, boundary),
        "defines": list(guards.loader_defines(job)),
        "suite_manifest_sha256": digest((SUITE / "manifest.json").read_bytes()),
        **pin,
    }
    write_new(job / "job.json", json_bytes(record))
    return record


def local_objective(record):
    """The job record's consumer-local H objective (a written serv_helper_request objective), or None."""
    name = (record or {}).get(h.LOCAL_HELPER_OBJECTIVE)
    if name is None:
        return None
    try:
        return hreq.objective(name)
    except hreq.Refused as exc:
        raise Refused(f"job {h.LOCAL_HELPER_OBJECTIVE}: {exc}") from exc


def driving_order_of(job):
    """The job's learning order (h.driving_order of its job.json)."""
    return h.driving_order(job_record(job))


def job_engine_jobs_of(record):
    """The job record's opt-in engine width, or None (absent: the per-phase BUDGETS widths)."""
    if ENGINE_JOBS_KEY not in (record or {}):
        return None
    jobs = record[ENGINE_JOBS_KEY]
    if type(jobs) is not int or jobs not in JOB_ENGINE_WIDTHS:
        raise Refused(f"job {ENGINE_JOBS_KEY} must be one of {list(JOB_ENGINE_WIDTHS)}, not {jobs!r}")
    return jobs


def phase_budget(job, phase, budget=None):
    """BUDGETS[phase] (or the given per-phase budget) with the job's opt-in engine width, if any.

    Without the job key the very same object is returned, so every default call and record is unchanged."""
    base = BUDGETS[phase] if budget is None else budget
    jobs = job_engine_jobs_of(job_record(job))
    return base if jobs is None else dict(base, engine_jobs=jobs)


def phase_label(job, phase):
    return f"{ADAPTER}-{job_record(job)['case_id']}-{phase}"


def check_query_seconds(seconds):
    """A first Q=H consumer limit: an integer in QUERY_SECONDS (never the default 60 s spelled out)."""
    if type(seconds) is not int or not QUERY_SECONDS[0] <= seconds <= QUERY_SECONDS[1]:
        raise Refused(f"A first Q=H consumer limit is an integer {QUERY_SECONDS[0]}..{QUERY_SECONDS[1]} s, "
                      f"not {seconds!r}")
    return seconds


def consumer_budget(seconds=None):
    """The consumer phase budget: BUDGETS["consumer"] itself, or a per-phase copy with limit S and the
    same 90 s watchdog margin (S + 90). The shared BUDGETS table is never mutated."""
    base = BUDGETS["consumer"]
    if seconds is None:
        return base
    check_query_seconds(seconds)
    margin = base["watchdog_seconds"] - base["limits"]["consumer"]
    return {"engine_jobs": base["engine_jobs"], "limits": {"consumer": seconds}, "watchdog_seconds": seconds + margin}


def record_query_seconds(record, goal, contracts, local=()):
    """The validated first-Q=H limit a consumer record carries, or None (absent: the fixed budget)."""
    if QUERY_SECONDS_KEY not in record:
        return None
    if goal is None or contracts or local:
        raise Refused("Only a Q=H consumer with no imported contract or local helper carries a prove_seconds")
    return check_query_seconds(record[QUERY_SECONDS_KEY])


def run_phase(job, phase, script, purpose, workspace, extra=None, budget=None):
    """One gated native call in a fresh phase directory, with its timing record.

    `budget` (consumer_budget only) replaces BUDGETS[phase] for this one phase; a job's opt-in engine width
    applies on top (phase_budget)."""
    budget = phase_budget(job, phase, budget)
    load_case(job)
    directory = Path(job) / "phases" / f"{phase}-{uuid4().hex[:12]}"
    directory.mkdir(parents=True)
    for name, data in (extra or {}).items():
        write_new(directory / name, data)
    path = directory / "script.tcl"
    write_new(path, script)
    result = runner.run(path, phase_label(job, phase),
                        timeout=budget["watchdog_seconds"], jobs=budget["engine_jobs"],
                        workspace_root=str(workspace), queue_timeout=QUEUE_TIMEOUT_SECONDS)
    load_case(job)
    manifest = json.loads((Path(result["run_dir"]) / "manifest.json").read_text())
    call = {
        "purpose": purpose, "phase": phase, "run_id": result["run_id"],
        "run_dir": result["run_dir"], "script_sha256": digest(script),
        "engine_jobs": budget["engine_jobs"], "prove_limits_seconds": budget["limits"],
        "watchdog_seconds": budget["watchdog_seconds"],
        "queue_timeout_seconds": QUEUE_TIMEOUT_SECONDS,
        "queue_seconds": manifest.get("queue_seconds"),
        "elapsed_seconds_including_queue": result["elapsed_seconds"],
        "outcome": result["outcome"], "returncode": result["returncode"],
        "clean": helper_flow.clean_result(result),
    }
    return directory, result, call


def retained_run(job, phase_dir, phase, workspace, call, expected_script, budget=None):
    """Re-read one retained run and bind it to the script re-rendered from bound inputs.

    The record's `call` only locates the run. Everything else comes from the run
    directory the runner wrote: manifest (label, script path and digest, budget),
    result.json and events.jsonl (which must agree), and the clean-run flags.
    """
    job, phase_dir = Path(job).resolve(), Path(phase_dir).resolve()
    if phase_dir.parent != job / "phases" or not phase_dir.name.startswith(phase + "-"):
        raise Refused(f"{phase_dir} is not a {phase} phase of this job")
    script_path = phase_dir / "script.tcl"
    if script_path.read_bytes() != expected_script:
        raise Refused(f"The retained {phase} script is not the one re-rendered from its inputs")
    run_id = call.get("run_id") if isinstance(call, dict) else None
    if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
        raise Refused("The phase record does not name a run")
    run_dir = (Path(workspace).resolve() / "artifacts" / "runs" / run_id).resolve()
    if Path(str(call.get("run_dir", ""))).resolve() != run_dir:
        raise Refused(f"Run {run_id} is not in this workspace's run directory")
    manifest = json.loads((run_dir / "manifest.json").read_bytes())
    result = json.loads((run_dir / "result.json").read_bytes())
    budget = phase_budget(job, phase, budget)
    if (
        manifest.get("run_id") != run_id or result.get("run_id") != run_id
        or Path(str(result.get("run_dir", ""))).resolve() != run_dir
        or manifest.get("label") != phase_label(job, phase)
        or Path(str(manifest.get("script", ""))).resolve() != script_path.resolve()
        or manifest.get("script_sha256") != digest(expected_script)
        or manifest.get("engine_jobs") != budget["engine_jobs"]
        or float(manifest.get("watchdog_seconds", -1)) != float(budget["watchdog_seconds"])
    ):
        raise Refused(f"Run {run_id} is not bound to this {phase} script and budget")
    events, errors = runner.read_events(run_dir / "events.jsonl")
    if errors or events != result.get("events"):
        raise Refused(f"Run {run_id} events.jsonl and result.json disagree")
    if not helper_flow.clean_result(result):
        raise Refused(f"Run {run_id} was not clean")
    return result, manifest


def policy_ok(result, phase, seconds=None, budget=None):
    """Every proof_policy event matches its purpose's fixed limit and engine mode auto.

    `seconds` (serv_global's opt-in short direct-H budget only) replaces the prove limit; `budget`
    (consumer_budget only) is the phase's own budget instead of BUDGETS[phase].
    """
    if budget is not None:
        if seconds is not None:
            raise Refused("Give a prove limit either as seconds or as a phase budget")
        limits = budget["limits"]
    else:
        limits = BUDGETS[phase]["limits"] if seconds is None else {p: seconds for p in BUDGETS[phase]["limits"]}
    records = [e for e in result["events"] if e.get("event") == "proof_policy"]
    if {e.get("purpose") for e in records} != set(limits) or len(records) != len(limits):
        return False
    return all(experiments.policy_matches(
        Settings("serial", "auto", BUDGETS[phase]["engine_jobs"], limits[e["purpose"]],
                 BUDGETS[phase]["watchdog_seconds"], QUEUE_TIMEOUT_SECONDS), [e])
               for e in records)


def policy_line(purpose, seconds):
    return [f"set_prove_time_limit {seconds}s",
            f"civ::emit [dict create event proof_policy purpose {purpose} "
            "prove_time_limit [get_prove_time_limit] engine_mode [get_engine_mode]]"]


def jasper_version(result):
    report = json.loads((Path(result["run_dir"]) / REPORT_FILE).read_bytes())
    version = report.get("version") if isinstance(report, dict) else None
    if not isinstance(version, str) or not version.strip():
        raise Refused("Missing Jasper version in the native report")
    return version


def property_events(result, kind):
    return [e for e in result["events"] if e.get("event") == "property" and e.get("query_kind") == kind]


def target_events(result, kind):
    found = {}
    for event in property_events(result, kind):
        if event.get("property") in found:
            raise Refused(f"Two {kind} records for {event.get('property')}")
        found[event.get("property")] = event
    return found


# --- consumer ------------------------------------------------------------------

FACTS_PROC = [
    "proc civ_h_facts {phase} {",
    "    global civ_inst civ_ports",
    "    foreach civ_port $civ_ports {",
    "        set civ_path ${civ_inst}.$civ_port",
    "        set w {}; set t {}; set q {}",
    "        catch {set w [get_signal_info -width $civ_path]}",
    "        catch {set t [get_signal_info -port_type $civ_path]}",
    "        catch {set q [get_signal_info -equiv $civ_path]}",
    "        civ::emit [dict create event h_port phase $phase port $civ_port path $civ_path "
    "width $w port_type $t equiv $q]",
    "    }",
    "    civ::emit [dict create event h_cut phase $phase stopats [stopat -list -silent] "
    "env_stopats [stopat -env -list -silent] free_inputs [stopat -list_all -silent]]",
    "    civ::emit [dict create event h_rosters phase $phase "
    "asserts [get_property_list -include {type assert}] "
    "assumes [get_property_list -include {type assume}]]",
    "    set civ_i {}; catch {set civ_i [get_design_info -list instance -silent]}",
    "    civ::emit [dict create event h_hierarchy phase $phase instances $civ_i]",
    "}",
    "proc civ_h_query {id command} {",
    "    if {[catch {set raw [uplevel #0 $command]} message]} {",
    "        civ::emit [dict create event h_query id $id status error raw {} message $message]",
    "    } else {",
    "        civ::emit [dict create event h_query id $id status ok raw $raw message {}]",
    "    }",
    "}",
]


def goal_lines(goal):
    """The Q=H assertion: the helper's exact expression, after the facts and every assume."""
    return [f"set civ_goal_targets [list [assert -name {goal['property']} {{{goal['expression']}}}]]",
            "civ::emit [dict create event h_goal properties $civ_goal_targets]"]


def interface_paths(boundary):
    """Every non-clock port of the cut instance, inputs and outputs, in declaration order.

    The consumer adds exactly these to each selected trace before its only VCD save. In the
    default trace optimization the saved trace holds only the analysis region: with the outputs
    stopped, an input that only the cut instance reads is absent, and an out-of-region bit of a
    partly-read vector was exported with a value the RTL contradicts (ALU probes 92/93). Adding
    the ports makes the tool simulate them in the same selected trace; nothing is evaluated here.
    """
    return tuple(f"{boundary.instance}.{p.name}" for p in boundary.ports if p.name != boundary.clock)


def consumer_script(job, boundary, contracts=(), goal=None, local=(), seconds=None):
    """`seconds`: the opt-in first Q=H limit (consumer_budget); None renders the fixed 60 s line."""
    if seconds is not None and (goal is None or contracts or local):
        raise Refused("A prove_seconds limit applies only to a Q=H consumer with no contract or local helper")
    lines = consumer_context(job, boundary, contracts, local)
    targets = "$original_targets"
    if goal is not None:   # only a Q=H goal changes the script; the original targets stay unproved here
        lines += goal_lines(goal)
        targets = "$civ_goal_targets"
    lines += [
        *policy_line("consumer", consumer_budget(seconds)["limits"]["consumer"]),
        f"set civ_reason [prove -property {targets}]",
        f"set civ_interface {{{' '.join(interface_paths(boundary))}}}",
        "set civ_k 0",
        f"foreach civ_t {targets} {{",
        "    civ::record $civ_t abstract_consumer $civ_reason",
        "    set civ_ids {}",
        "    if {[get_property_info -list status $civ_t] eq {cex}} {",
        "        catch {set civ_ids [get_property_info -list trace_id $civ_t]}",
        "    }",
        "    if {[llength $civ_ids] == 1} {",
        "        set civ_vcd civ-trace-$civ_k.vcd",
        # Any add_sig error skips the save: h_trace_error, no waveform, as for a failed export.
        "        if {[catch {",
        "            visualize -violation -property $civ_t -trace_id [lindex $civ_ids 0]",
        "            foreach civ_s $civ_interface { visualize -add_sig $civ_s }",
        "            visualize -save -vcd $civ_vcd -force",
        "            civ::emit [dict create event h_trace property $civ_t "
        "trace_id [lindex $civ_ids 0] waveform $civ_vcd interface $civ_interface]",
        "        } civ_msg]} {",
        "            civ::emit [dict create event h_trace_error property $civ_t message $civ_msg]",
        "        }",
        "    }",
        "    incr civ_k",
        "}",
        f"report -json -file {REPORT_FILE}",
    ]
    return ("\n".join(lines) + "\n").encode()


def consumer_context(job, boundary, contracts=(), local=()):
    """The abstract consumer's model: load, facts, the output cut, the certified C and (M1) local H.

    Shared verbatim by the consumer proof and the blocking gate, so the gate runs in
    exactly the consumer's context. `local` are re-derived consumer-local helper records
    (`load_local`), each proved here under a subset of these C; empty adds no byte.
    """
    lines = list(serv_helper.tcl_load(Path(job), descriptor()))
    lines += [
        f"set civ_inst {{{boundary.instance}}}",
        f"set civ_ports {{{' '.join(p.name for p in boundary.ports)}}}",
        f"set civ_outputs {{{' '.join(p.name for p in boundary.outputs)}}}",
        *FACTS_PROC,
        "civ_h_query module {get_design_info -instance $civ_inst -list module_name -silent}",
        "civ_h_query own_inputs {get_design_info -instance $civ_inst -list input -silent}",
        "civ_h_query own_outputs {get_design_info -instance $civ_inst -list output -silent}",
        f"civ_h_query clk_equiv {{get_signal_info -equiv ${{civ_inst}}.{boundary.clock}}}",
        "foreach {civ_n civ_v} [get_design_info -instance $civ_inst -list parameter -silent] {",
        "    civ::emit [dict create event h_connected_parameter name $civ_n value $civ_v]",
        "}",
        # Connected initial values of the selected instance's registers (evidence only).
        "foreach {civ_cmd civ_ev} {{-x_value -bit_blast} h_connected_x {-all -bit_blast} h_connected_init} {",
        "    foreach civ_entry [get_reset_info {*}$civ_cmd] {",
        "        lassign $civ_entry civ_s civ_v",
        "        if {[string first ${civ_inst}. $civ_s] >= 0} {",
        "            civ::emit [dict create event $civ_ev signal $civ_s value $civ_v]",
        "        }",
        "    }",
        "}",
        "civ_h_facts before",
        "if {[llength [stopat -list -silent]] || [llength [stopat -env -list -silent]]} {",
        '    error "Unexpected pre-existing stopat in the prepared SERV context"',
        "}",
        "foreach civ_port $civ_outputs { stopat ${civ_inst}.$civ_port }",
        "civ_h_facts after",
    ]
    for contract in contracts:
        lines += [f"assume -name {contract['assume']} {{{contract['consumer_expression']}}}",
                  f"civ::emit [dict create event h_contract name {contract['assume']}]"]
    for helper in local:
        lines += [f"assume -name {helper['assume']} {{{helper['expression']}}}",
                  f"civ::emit [dict create event h_local_helper name {helper['assume']}]"]
    lines.append("civ::emit [dict create event h_assumes assumes [get_property_list -include {type assume}]]")
    return lines


def load_certified(job, phase_dirs, boundary, workspace, require_gate=False, seed_phases=()):
    """Contracts re-derived from retained provider runs of this job, then bound.

    The provider record only locates its run; its `certified` claim must equal
    what the retained run re-derives, or the import is refused. With
    `require_gate`, every provider phase must also be bound to a revalidated
    blocking gate (`gate_binding`); old diagnostic flows leave it off.
    `seed_phases` (opt-in, require_gate only): these named phases are seed provider phases, bound by `seed_binding`
    instead of a gate; every other phase still needs its gate. Empty (default): unchanged.
    """
    seeds = {str(Path(p).resolve()) for p in seed_phases}
    if seeds and not require_gate:
        raise Refused("Seed provider phases are imported only together with require_gate")
    if seeds - {str(Path(p).resolve()) for p in phase_dirs}:
        raise Refused("A named seed phase is not among the imported provider phases")
    contracts = []
    for phase_dir in phase_dirs:
        phase_dir = Path(phase_dir)
        record = json.loads((phase_dir / "record.json").read_bytes())
        if record.get("boundary") != boundary.key or record.get("case_id") != job_record(job)["case_id"]:
            raise Refused(f"{phase_dir} certifies another boundary or case")
        evidence = provider_evidence(job, phase_dir, workspace, record.get("call"))
        if record.get("certified") != evidence["proved"]:
            raise Refused(f"{phase_dir} record claims differ from its retained run")
        if not evidence["proved"]:
            raise Refused(f"{phase_dir} has no proved contract to import")
        seed = None
        if str(phase_dir.resolve()) in seeds:
            seed, gate = seed_binding(job, phase_dir, workspace, evidence), None
        else:
            gate = gate_binding(job, phase_dir, workspace, evidence) if require_gate else None
        for entry in evidence["proved"]:
            contracts.append({
                "name": entry["name"], "expression": entry["expression"], **shaped(entry),
                "assume": f"civ_hc_{entry['name']}",
                "consumer_expression": h.bind(entry["expression"], boundary, "consumer",
                                              entry.get("shape")),
                "provider_phase": str(phase_dir.resolve()),
                "provider_run_id": evidence["run_id"],
                "provider_script_sha256": evidence["script_sha256"],
                "local_parameters": evidence["context"]["parameters"],
                **({"gate_phase": gate["blocking_phase"], "gate_run_id": gate["blocking_run_id"]}
                   if gate else {}),
                **(seed_origin(seed, entry["name"]) if seed else {}),
            })
    names = [c["name"] for c in contracts]
    if len(set(names)) != len(names):
        raise Refused("Duplicate certified contract names")
    return contracts


MODULE_READBACK = re.compile(r"(?P<module>[A-Za-z_][A-Za-z0-9_]*)(?::\((?P<params>[^()]*)\))?")
PARAMETER_ITEM = re.compile(r"(?P<name>[A-Za-z_][A-Za-z0-9_]*)=(?P<value>[0-9]*'[sS]?[bdh][0-9a-fA-F_]+|[0-9]+)")


def module_identity(events, boundary):
    """Parse the connected instance's `module_name` readback, exactly.

    Accepted forms, as Jasper returns them: the bare module name, or
    `<module>:(NAME=literal,...)` (native SERV form
    `serv_decode:(PRE_REGISTER=1'b1,MDU=1'b0)`). The base name must equal the
    boundary module; a parameter suffix must name each boundary parameter exactly
    once with a literal-equal value (only the table's `readback_parameters` when it
    sets them: `serv_rf_ram:(width=2)` lists only width). The separate full parameter
    readback remains its own transfer obligation in either form. Anything else is refused.
    """
    records = [e for e in events if e.get("event") == "h_query" and e.get("id") == "module"]
    identity = {"ok": False, "raw": None, "form": None, "parameters": None, "problem": None}
    if len(records) != 1:
        identity["problem"] = f"expected one module query record, saw {len(records)}"
        return identity
    record = records[0]
    raw = record.get("raw")
    identity["raw"] = raw
    if record.get("status") != "ok" or not isinstance(raw, str):
        identity["problem"] = f"module query status {record.get('status')!r}"
        return identity
    match = MODULE_READBACK.fullmatch(raw)
    if match is None:
        identity["problem"] = f"module readback {raw!r} is not `<module>` or `<module>:(NAME=value,...)`"
        return identity
    if match.group("module") != boundary.module:
        identity["problem"] = f"connected instance module is {match.group('module')!r}, not {boundary.module}"
        return identity
    if match.group("params") is None:
        identity.update(ok=True, form="bare")
        return identity
    found = {}
    for item in match.group("params").split(","):
        parsed = PARAMETER_ITEM.fullmatch(item)
        if parsed is None:
            identity["problem"] = f"malformed parameter item {item!r} in {raw!r}"
            return identity
        if parsed.group("name") in found:
            identity["problem"] = f"parameter {parsed.group('name')} appears twice in {raw!r}"
            return identity
        found[parsed.group("name")] = parsed.group("value")
    identity["parameters"] = found
    listed = boundary.readback_parameters
    expected = {name: h.literal_value(value) for name, value in boundary.parameters
                if listed is None or name in listed}
    if {name: h.literal_value(value) for name, value in found.items()} != expected:
        identity["problem"] = f"module readback parameters {found} differ from {dict(boundary.parameters)}"
        return identity
    identity.update(ok=True, form="parameterized")
    return identity


def transfer_check(checks, contracts, boundary):
    """What an imported contract needs from the consumer run, beyond the cut.

    The provider evidence already fixes the local side (module as top, same
    analyzed sources, effective parameters, all state X, free inputs). Here the
    connected instance must be the same module with the same parameters, and its
    clock must be the consumer clock. No connected init constraint is needed:
    the local all-X start contains every connected initial state.
    """
    missing = []
    if not checks.get("module"):
        reason = (checks.get("module_readback") or {}).get("problem")
        missing.append(f"connected instance module is not {boundary.module}"
                       + (f" ({reason})" if reason else ""))
    if not checks.get("clock_alias"):
        missing.append(f"{boundary.instance}.{boundary.clock} is not shown equivalent to "
                       f"{h.CONSUMER_CLOCK}")
    connected = checks.get("connected_parameters")
    if connected is None:
        missing.append("connected parameters were not read back")
    else:
        values = {k: h.literal_value(v) for k, v in connected.items()}
        for contract in contracts:
            local = {k: h.literal_value(v) for k, v in contract["local_parameters"].items()}
            if local != values:
                missing.append(f"{contract['name']}: local parameters {contract['local_parameters']} "
                               f"differ from connected {connected}")
    support = ("provider run re-verified: module as top, all state bits X, free inputs; "
               "a single-cycle C proved there holds on every connected cycle")
    if any(c.get("shape") == h.HOLD_SHAPE for c in contracts):
        support += ("; a hold_v1 C relates only one-bit-input values at cycle t to output values "
                    "at t and t+1 under the same clock, so it too holds at every connected cycle")
    if any(c.get("shape") == h.CAPTURE_SHAPE for c in contracts):
        support += ("; a capture_v1 C relates only the instance's own input values at cycle t to its "
                    "output values at t+1 under the same clock, so it too holds at every connected cycle")
    if any(c.get("shape") == h.PREV_SHAPE for c in contracts):
        support += ("; a prev_v1 C relates the instance's own port values at cycle t to its port values "
                    "at t+1 under the same clock, so it too holds at every connected cycle")
    if boundary.provider_scope == BEHIND_CUT:
        # Opt-in scope only; module-scope boundaries keep the support text above byte for byte.
        support = (f"provider run re-verified (behind the cut): the consumer's own testbench, serv.init and "
                   f"original assumptions, every output of {boundary.behind_cut_cut} stopped and nothing assumed "
                   f"about them, every state bit behind the cut X; a C proved there holds on every connected "
                   "cycle, since the connected cpu's outputs are one of the behaviours the stopats allow")
    if any(c.get("shape") == h.HIST_SHAPE for c in contracts):
        support += ("; a hist_v1 C relates the instance's own port values at cycles t-3..t under the same clock "
                    "and is placed from cycle 0 with the tool's own (free) pre-cycle-0 history in provider and "
                    "consumer alike, so it too holds at every connected cycle")
    return {"closed": not missing, "missing": missing, "support": support}


def consumer_evidence(job, phase_dir, workspace, call, contracts, goal=None, local=(), seconds=None):
    """Re-derive the consumer verdicts from its retained run (the Q=H goal's only, when given).

    `local` are the (already re-derived) consumer-local helpers the run assumed; M1 only. `seconds` is
    the phase's own first-Q=H limit from its record (None: the fixed budget); script, manifest and
    proof_policy must all carry exactly that phase budget.
    """
    if goal is not None and local:
        raise Refused("No M1 local helper inside a Q=H consumer")
    boundary = boundary_of(job)
    budget = consumer_budget(seconds)
    load_case(job)
    result, manifest = retained_run(job, phase_dir, "consumer", workspace, call,
                                    consumer_script(job, boundary, contracts, goal, local, seconds), budget)
    return consumer_verdicts(job, boundary, result, manifest, call["run_id"], contracts, goal, local, seconds,
                             phase_budget(job, "consumer", budget))


def consumer_verdicts(job, boundary, result, manifest, run_id, contracts, goal=None, local=(), seconds=None,
                      budget=None, imported=()):
    """The consumer evidence of one re-read run (consumer_evidence after its retained_run; cut_final_evidence).

    `budget` is the run's own budget: its prove limit is what proof_policy must carry."""
    events = result["events"]
    checks, problems, cut_valid = {}, [], True
    for name, check in (
        ("serv_context", lambda: serv_helper.check_native(result, descriptor(), "hierarchy_consumer")),
        ("cut", lambda: h.check_cut(events, boundary)),
    ):
        try:
            checks[name] = check()
        except (OSError, ValueError, KeyError) as exc:
            checks[name] = None
            problems.append(f"{name}: {exc}")
            cut_valid = False
    # Evidence. Not needed for a bare abstraction probe; parameters are needed
    # for a contract import (transfer_check).
    for name, check in (
        ("hierarchy", lambda: h.check_hierarchy(events)),
        ("connected_parameters", lambda: h.check_parameters(events, boundary, "h_connected_parameter")),
        ("init_relation", lambda: h.init_relation(events, boundary)),
    ):
        try:
            checks[name] = check()
        except (OSError, ValueError, KeyError) as exc:
            checks[name] = None
            problems.append(f"{name}: {exc}")
    queries = {e.get("id"): e for e in events if e.get("event") == "h_query" and e.get("status") == "ok"}
    checks["module_readback"] = module_identity(events, boundary)  # keeps the raw text
    checks["module"] = checks["module_readback"]["ok"]
    checks["clock_alias"] = any(name in {h.CONSUMER_CLOCK, f"{h.TOP}.{h.CONSUMER_CLOCK}"}
                                for name in queries.get("clk_equiv", {}).get("raw", "").split())
    assumes = [e for e in events if e.get("event") == "h_assumes"]
    expected = sorted(list(h.ASSUMPTIONS) + [f"{NATIVE_TASK}::{c['assume']}" for c in contracts]
                      + [f"{NATIVE_TASK}::{x['assume']}" for x in local]
                      + [f"{NATIVE_TASK}::{x['assume']}" for x in imported])
    if len(assumes) != 1 or sorted(assumes[0].get("assumes", "").split()) != expected:
        problems.append("assumption roster after import is not 5E plus the certified contracts"
                        + (" and local helpers" if local else "")
                        + (" and imported global helpers" if imported else ""))
        cut_valid = False
    if not policy_ok(result, "consumer", budget=budget):
        problems.append("native proof policy did not match the fixed budget" if seconds is None
                        else f"native proof policy did not match this phase's {seconds} s budget")
        cut_valid = False
    goal_name = None
    if goal is not None:
        rendered = [e.get("properties") for e in events if e.get("event") == "h_goal"]
        if len(rendered) == 1 and rendered[0] in h.goal_names(goal):
            goal_name = rendered[0]
        else:
            problems.append(f"the Q=H assertion readback {rendered!r} is not {goal['property']}")
            cut_valid = False
            goal_name = h.goal_property(goal)
    transfer = transfer_check(checks, contracts, boundary) if contracts else None
    if transfer is not None and not transfer["closed"]:
        problems.append("contract transfer not closed: " + "; ".join(transfer["missing"]))
    # A proof is attributed only when the cut is valid and every imported
    # contract transfers; an abstract counterexample only needs the cut.
    attributable = cut_valid and (transfer is None or transfer["closed"])
    traces = {}
    for event in events:
        if event.get("event") == "h_trace":
            if event.get("property") in traces:
                raise Refused("Two exported traces for one target")
            traces[event.get("property")] = event
    found = target_events(result, "abstract_consumer")
    targets = {}
    goals = h.TARGETS if goal is None else {goal["name"]: goal_name}
    for choice, target in goals.items():
        event = found.get(target)
        verdict = experiments.classify(event) if event else "missing"
        trace = traces.get(target)
        if verdict == "proven" and attributable:
            mapped = "proved"
        elif verdict == "refuted" and cut_valid:
            mapped = "abstract_cex_unresolved"
            if (trace is None or trace.get("trace_id") != event.get("trace_id")
                    or not TRACE_FILE.fullmatch(str(trace.get("waveform", "")))):
                trace = None
        else:
            mapped = "pending"
        targets[choice] = {"property": target, "native": event, "verdict": mapped,
                           "trace": trace if mapped == "abstract_cex_unresolved" else None}
    evidence = {
        "run_id": run_id, "script_sha256": manifest["script_sha256"],
        "checks": checks, "problems": problems, "cut_valid": cut_valid, "transfer": transfer,
        "usable": attributable, "targets": targets,
        # A proved Q=H goal certifies H only (verify_modular); it is never original-target success.
        "whole_case_proved": goal is None and attributable and all(t["verdict"] == "proved"
                                                                   for t in targets.values()),
        "note": "proved: the original target holds, because the port cut only over-approximates "
                "and every imported "
                + ("single-cycle, hold_v1 or capture_v1"
                   if any(c.get("shape") == h.CAPTURE_SHAPE for c in contracts)
                   else "single-cycle or hold_v1" if any(c.get("shape") for c in contracts)
                   else "single-cycle")
                + " contract was re-verified from its provider run "
                "and transfers (same module, parameters and clock). abstract_cex_unresolved needs "
                "one connected replay and is never an original bug.",
    }
    if goal is not None:
        evidence["goal"] = goal
        evidence["note"] = ("Q=H goal: proved means the global helper H holds in this abstract consumer, so in "
                            "the original design (the cut only over-approximates and every imported contract "
                            "was re-verified and transfers); it certifies H only through verify_modular and is "
                            "never an original-target result. abstract_cex_unresolved needs one connected "
                            "replay; a covered replay refutes H, never an original target.")
    if local:
        evidence["local_assumes"] = [x["assume"] for x in local]   # the record keeps the full local_helpers
        evidence["note"] += (" Consumer-local helpers were also assumed: each was independently proved in this "
                             "consumer from serv.init under a subset of these certified contracts (no target, no "
                             "peer helper); they are local records, never exported or global certificates.")
    return evidence


# --- opt-in cut final: the original targets on the cut under certified C and local H ----------------
#
# The stock consumer script of the original targets (consumer_script, no Q=H goal) with exactly the given
# certified contracts and proved local helpers, two changes only: its one prove limit is the final's
# seconds, and the same `prove` carries an -on_determined callback with epoch stamps (civ.serv_b0's
# mechanism; Jasper replaces Tcl `clock`, so GNU date is read). The run lives outside the job (the caller's
# fresh directory), so a finished cell is never modified. Its verdicts are the consumer's own
# (consumer_verdicts): the same cut, roster, policy, transfer and target classification as a learning
# retry consumer, whose proof the flow already credits.

CUT_FINAL_PROCS = [
    "proc civ_cf_now {} {return [exec date +%s%3N]}",
    "proc civ_cf_mark {mark args} {",
    "    civ::emit [dict create event cf_mark mark $mark epoch_ms [civ_cf_now] {*}$args]",
    "}",
    "proc civ_cf_determined {args} {",
    "    catch {",
    "        set property [lindex $args 1]",
    "        set record [dict create event cf_determined arguments $args property $property epoch_ms [civ_cf_now]]",
    "        if {[catch {get_property_info $property} info]} {",
    "            dict set record info_error $info",
    "        } else {",
    "            foreach key {status validity_status time engine trace_length} {",
    "                if {[dict exists $info $key]} {dict set record $key [dict get $info $key]}",
    "            }",
    "        }",
    "        civ::emit $record",
    "    }",
    "}",
]
CUT_FINAL_PROVE = "set civ_reason [prove -property $original_targets]"


def cut_final_budget(seconds, jobs):
    """The cut final's own budget: limit `seconds`, `jobs` engine jobs, watchdog seconds + margin."""
    if type(seconds) is not int or not 1 <= seconds <= 86400:
        raise Refused(f"A cut final limit is an integer number of seconds 1..86400, not {seconds!r}")
    if type(jobs) is not int or jobs not in CUT_FINAL_JOBS:
        raise Refused(f"A cut final runs at one of {list(CUT_FINAL_JOBS)} engine jobs, not {jobs!r}")
    return {"engine_jobs": jobs, "limits": {"consumer": seconds},
            "watchdog_seconds": seconds + CUT_FINAL_WATCHDOG_MARGIN}


def check_imported(imported, boundary):
    """Shape and scope of imported global helper records; returns them unchanged or raises Refused."""
    names = set()
    for row in imported:
        if not isinstance(row, dict) or tuple(sorted(row)) != tuple(sorted(IMPORTED_KEYS)):
            raise Refused(f"An imported helper is exactly {list(IMPORTED_KEYS)}")
        name, expression, proof = row["assume"], row["expression"], row["proof"]
        if not isinstance(name, str) or not IMPORTED_ASSUME.fullmatch(name) or name in names:
            raise Refused(f"Imported helper assume name {name!r} is not a fresh civ_ih_ name")
        names.add(name)
        if (not isinstance(expression, str) or not expression.strip() or "\n" in expression
                or expression.count("{") != expression.count("}") or len(expression) > hreq.MAX_EXPRESSION):
            raise Refused(f"Imported helper {name} has no single-line, brace-balanced expression")
        if not isinstance(proof, dict) or not proof:
            raise Refused(f"Imported helper {name} carries no proof reference")
        try:
            h.goal_scope(hreq.referenced_bases(expression), boundary)
        except (h.Refused, ValueError) as exc:
            raise Refused(f"Imported helper {name} is out of scope: {exc}") from exc
    return list(imported)


def cut_final_script(job, boundary, contracts, local, seconds, imported=()):
    """consumer_script(job, boundary, contracts, None, local) with exactly the limit line and the stamped prove
    changed; each anchor must occur once, so any other change of the consumer script is refused here."""
    cut_final_budget(seconds, CUT_FINAL_JOBS[-1])
    base = consumer_script(job, boundary, contracts, None, local).decode()
    old_policy = "\n".join(policy_line("consumer", BUDGETS["consumer"]["limits"]["consumer"])) + "\n"
    old_prove = CUT_FINAL_PROVE + "\n"
    if base.count(old_policy) != 1 or base.count(old_prove) != 1:
        raise Refused("The consumer script's policy or prove line is not unique")
    stamped = ("\n".join(CUT_FINAL_PROCS + ["civ_cf_mark prove_start",
                                            "set civ_reason [prove -property $original_targets "
                                            "-on_determined civ_cf_determined]",
                                            "civ_cf_mark prove_end result $civ_reason"]) + "\n")
    text = base.replace(old_policy, "\n".join(policy_line("consumer", seconds)) + "\n").replace(old_prove, stamped)
    if imported:   # after the contract (and local) assumes, before the assumption roster readback
        check_imported(imported, boundary)
        roster = "civ::emit [dict create event h_assumes assumes [get_property_list -include {type assume}]]\n"
        if text.count(roster) != 1:
            raise Refused("The consumer script's assumption roster line is not unique")
        block = "".join(f"assume -name {x['assume']} {{{x['expression']}}}\n"
                        f"civ::emit [dict create event h_imported_helper name {x['assume']}]\n" for x in imported)
        text = text.replace(roster, block + roster)
    return text.encode()


def cut_final_stamps(events, result, contracts_verdicts):
    """Per original target: the determination epoch (on_determined when it agrees with the final record, else
    prove end as an upper bound) and the prove start/end epochs. Pure."""
    marks = {}
    for event in events:
        if event.get("event") == "cf_mark":
            marks.setdefault(event.get("mark"), event)
    def epoch(event):
        try:
            return int((event or {}).get("epoch_ms"))
        except (TypeError, ValueError):
            return None
    start, end = epoch(marks.get("prove_start")), epoch(marks.get("prove_end"))
    # Jasper passes the -on_determined property name XML-escaped (`&lt;embedded&gt;::...`, observed natively in
    # the first Stage I cut final); the final property record carries `<embedded>::...`. Compare unescaped names.
    plain = lambda name: html.unescape(str(name)).removeprefix(f"{NATIVE_TASK}::")
    out = {"prove_start_epoch_ms": start, "prove_end_epoch_ms": end, "targets": {}}
    for choice, row in contracts_verdicts.items():
        final = row.get("native") or {}
        callback = next((e for e in events if e.get("event") == "cf_determined"
                         and plain(e.get("property")) == plain(row.get("property"))), None)
        entry = {"verdict": row.get("verdict"), "on_determined": callback,
                 "engine": final.get("engine"), "engine_local_seconds": final.get("time"),
                 "determined_epoch_ms": None, "determined_time_source": None, "determined_seconds_from_prove_start": None}
        if row.get("verdict") in ("proved", "abstract_cex_unresolved"):
            agrees = callback is not None and callback.get("status") in (None, final.get("status"))
            at = epoch(callback) if agrees else end
            entry["determined_epoch_ms"] = at
            entry["determined_time_source"] = "on_determined" if agrees else "prove_end_upper_bound"
            if at is not None and start is not None:
                entry["determined_seconds_from_prove_start"] = (at - start) / 1000
        out["targets"][choice] = entry
    return out


def cut_final_evidence(job, workspace, run_dir, script, label, contracts, local, seconds, jobs, imported=()):
    """Re-read one cut-final run: bound to this exact script, label, width and watchdog; consumer verdicts under
    the cut final's budget; determination stamps. Raises Refused on any binding failure."""
    boundary = boundary_of(job)
    budget = cut_final_budget(seconds, jobs)
    run_dir = Path(run_dir).resolve()
    manifest = json.loads((run_dir / "manifest.json").read_bytes())
    result = json.loads((run_dir / "result.json").read_bytes())
    if (manifest.get("label") != label or manifest.get("script_sha256") != digest(script)
            or manifest.get("engine_jobs") != jobs
            or float(manifest.get("watchdog_seconds", -1)) != float(budget["watchdog_seconds"])
            or Path(str(result.get("run_dir", ""))).resolve() != run_dir):
        raise Refused(f"Run {manifest.get('run_id')} is not bound to this cut-final script, label and budget")
    events, errors = runner.read_events(run_dir / "events.jsonl")
    if errors or events != result.get("events"):
        raise Refused("events.jsonl and result.json disagree")
    clean = helper_flow.clean_result(result)
    evidence = consumer_verdicts(job, boundary, result, manifest, manifest.get("run_id"), contracts, None, local,
                                 seconds, budget, imported)
    if not clean:
        evidence["problems"].append("the run was not clean")
        evidence["usable"] = False
        for row in evidence["targets"].values():
            if row["verdict"] == "proved":
                row["verdict"] = "pending"
    evidence["kind"] = CUT_FINAL_KIND
    if imported:   # absent by default: a final without imported helpers records exactly what it recorded before
        evidence["imported_helpers"] = [dict(x) for x in imported]
    evidence["budget"] = budget
    evidence["run_clean"] = clean
    evidence["stamps"] = cut_final_stamps(events, result, evidence["targets"])
    return evidence


def cut_final(job, workspace, contracts, local, seconds, jobs, out_dir, width_readback=True, imported=()):
    """ONE native cut final into the fresh directory `out_dir` (never inside the job): script, runner call and
    evidence. `contracts`/`local` must already be re-derived (load_certified with require_gate / load_local)."""
    boundary = boundary_of(job)
    budget = cut_final_budget(seconds, jobs)
    script = cut_final_script(job, boundary, contracts, local, seconds, imported)
    out_dir = Path(out_dir)
    if Path(out_dir).resolve().is_relative_to(Path(job).resolve()):
        raise Refused("A cut final never writes inside its job")
    out_dir.mkdir(parents=True)
    write_new(out_dir / "script.tcl", script)
    label = phase_label(job, CUT_FINAL_KIND)
    load_case(job)
    result = runner.run(out_dir / "script.tcl", label, timeout=budget["watchdog_seconds"], jobs=jobs,
                        workspace_root=str(workspace), queue_timeout=QUEUE_TIMEOUT_SECONDS,
                        width_readback=width_readback)
    load_case(job)
    manifest = json.loads((Path(result["run_dir"]) / "manifest.json").read_bytes())
    call = {"purpose": "cut_final_original_targets", "run_id": result["run_id"], "run_dir": result["run_dir"],
            "label": label, "script_sha256": digest(script), "engine_jobs": jobs,
            "prove_limits_seconds": budget["limits"], "watchdog_seconds": budget["watchdog_seconds"],
            "queue_seconds": manifest.get("queue_seconds"),
            "elapsed_seconds_including_queue": result["elapsed_seconds"], "outcome": result["outcome"],
            "returncode": result["returncode"], "clean": helper_flow.clean_result(result)}
    write_new(out_dir / "call.json", json_bytes(call))
    try:
        evidence = cut_final_evidence(job, workspace, result["run_dir"], script, label, contracts, local,
                                      seconds, jobs, imported)
    except (OSError, ValueError, KeyError) as exc:
        evidence = {"kind": CUT_FINAL_KIND, "usable": False, "problems": [str(exc)], "targets": {}}
    return call, evidence


# --- Q=H goal: one global helper, re-derived through the runtime revalidator --------------

def prepared_source_pins(job):
    """The .v/.sv/.vh pin table of prepared.json, every pinned file re-hashed (the request layer's table)."""
    prepared = Path(job) / "prepared"
    pins = json.loads((prepared / "prepared.json").read_bytes()).get("sha256")
    if not isinstance(pins, dict) or not pins:
        raise Refused("prepared.json carries no pin table")
    for name, expected in pins.items():
        if Path(name).name != name or digest((prepared / name).read_bytes()) != expected:
            raise Refused(f"Source drift: prepared {name} no longer matches prepared.json")
    return {n: d for n, d in sorted(pins.items()) if n.endswith(hreq.SOURCE_SUFFIXES)}


def _runtime():
    """The runtime-owned global BH module (serv_global); absent in a tree that does not include it."""
    from . import serv_global
    return serv_global


def helper_goal(job, workspace, binding):
    """(goal, identity) of one global helper bound for Q=H, refused unless natively pending.

    `binding` is exactly {global_run_dir, candidate_id, helper_key}. The runtime revalidator
    re-derives the helper identity and its direct proof from the original artifacts; this
    function requires the exact key, the same job/prepared case/source pins, the helper grammar,
    re-derived references, an individually blocked gate with a covered baseline, a direct
    verdict `pending_global` under the unchanged ordinary policy, and no cut-private name.
    Inconsistent evidence raises `Refused`; a consistent but ineligible helper raises
    `GoalIneligible` with its outcome. Both refuse before any native call.

    A binding that also carries `route: forced_development` (and only then) is the explicit forced
    development entry: the direct verdict may be `pending_global` or `proved_global` (still under the
    ordinary policy); everything else above is unchanged and the goal keeps the route. A binding with
    `route: trigger_control_short_h_budget` requires the direct proof to be `pending_global` under an
    opt-in shorter prove limit (that route recorded on the direct record, jobs and watchdog unchanged).
    """
    routed = isinstance(binding, dict) and tuple(sorted(binding)) == FORCED_BINDING_KEYS
    if routed and binding["route"] not in GOAL_ROUTES:
        raise Refused(f"A goal route is one of {list(GOAL_ROUTES)}")
    route = binding["route"] if routed else None
    forced, short = route == FORCED_ROUTE, route == SHORT_H_ROUTE
    if not routed and (not isinstance(binding, dict) or tuple(sorted(binding)) != GOAL_BINDING_KEYS):
        raise Refused(f"A goal binding is exactly {list(GOAL_BINDING_KEYS)}")
    candidate_id, key = binding["candidate_id"], binding["helper_key"]
    if not isinstance(candidate_id, str) or not h.HELPER_ID.fullmatch(candidate_id):
        raise Refused(f"{candidate_id!r} is not a helper candidate id")
    try:
        runtime = _runtime()
    except ImportError as exc:
        raise Refused("serv_global.revalidate_helper is not integrated in this tree") from exc
    revalidated = runtime.revalidate_helper(job, workspace, binding["global_run_dir"], candidate_id)
    if not isinstance(revalidated, dict) or set(revalidated) != {"identity", "helper_key", "direct"}:
        raise Refused("revalidate_helper must return exactly identity, helper_key and direct")
    identity, direct = revalidated["identity"], revalidated["direct"]
    if not isinstance(identity, dict) or not (direct is None or isinstance(direct, dict)):
        raise Refused("The revalidated helper identity or direct record is not an object")
    if not (revalidated["helper_key"] == key == digest(json_bytes(identity))):
        raise Refused("The helper key differs from the goal binding or from digest(identity)")
    expression = identity.get("expression")
    context, gate = identity.get("context") or {}, identity.get("gate") or {}
    load_case(job)
    pins = prepared_source_pins(job)
    # Integrity first: any mismatch here is bad metadata, source or context, never an outcome.
    checks = {
        "global scope": identity.get("scope") == "global",
        "candidate id": identity.get("candidate_id") == candidate_id,
        "expression bytes": isinstance(expression, str) and expression.strip() != ""
        and identity.get("expression_sha256") == digest(expression.encode()),
        "same job": context.get("job") == str(Path(job).resolve())
        and context.get("prepared_case_sha256") == job_record(job)["prepared_case_sha256"],
        "same source pins": identity.get("source_sha256") == pins,
        "direct record of this helper key": direct is None or direct.get("helper_key") == key,
    }
    failed = [name for name, ok in checks.items() if not ok]
    if failed:
        raise Refused(f"The global helper binding does not re-derive consistently: {failed}")
    try:
        referenced = hreq.referenced_bases(expression)
        generation.parse_candidate({"id": candidate_id, "expression": expression, "rationale": "Q=H goal",
                                    "signals": referenced})
    except ValueError as exc:   # hreq.Unsupported is a ValueError
        raise Refused(f"The helper expression is outside the helper grammar: {exc}") from exc
    if len(expression) > hreq.MAX_EXPRESSION or identity.get("referenced") != referenced:
        raise Refused("The identity's references do not re-derive from its exact expression")
    # Eligibility: a consistent helper that is simply not a natural Q=H goal is an outcome.
    eligibility = {
        "blocked gate with covered baseline": gate.get("verdict") == "blocked" and gate.get("baseline") == "covered",
    }
    if forced:
        eligibility["direct H attempted at the ordinary policy, pending or proved"] = direct is not None \
            and direct.get("verdict") in FORCED_DIRECT_VERDICTS and direct_policy_is(direct.get("policy"))
    elif short:
        seconds = ((direct or {}).get("policy") or {}).get("prove_seconds")
        eligibility["direct H natively pending under a recorded short development limit"] = direct is not None \
            and direct.get("verdict") == PENDING_GLOBAL and direct.get("route") == SHORT_H_ROUTE \
            and isinstance(seconds, int) and seconds in SHORT_H_SECONDS \
            and direct_policy_is(direct.get("policy"), prove_seconds=seconds)
    else:
        eligibility["direct H natively pending at the ordinary policy"] = direct is not None \
            and direct.get("verdict") == PENDING_GLOBAL and direct_policy_is(direct.get("policy"))
    missing = [name for name, ok in eligibility.items() if not ok]
    if missing:
        raise GoalIneligible("unresolved_q_eq_h_ineligible",
                             f"the global helper is not a {(route or 'natural').replace('_', ' ')} "
                             f"Q=H goal: {missing} (direct verdict "
                             f"{None if direct is None else direct.get('verdict')!r})")
    try:
        h.goal_scope(referenced, boundary_of(job))   # a cut-private H stays global
    except h.Refused as exc:
        raise GoalIneligible("unresolved_h_scope", str(exc)) from exc
    goal = {"kind": "helper", "name": f"q_{candidate_id}", "property": f"civ_q_{candidate_id}",
            "expression": expression, "violation": f"!({expression})", "helper_key": key,
            "binding": {k: binding[k] for k in (FORCED_BINDING_KEYS if routed else GOAL_BINDING_KEYS)}}
    if routed:
        goal["route"] = route
    return goal, identity


def record_goal(job, workspace, record):
    """The goal a consumer record was run for, re-derived; None for the original targets."""
    if "goal" not in record:
        return None
    goal = record["goal"]
    if record.get("gate_required") is not True:
        raise Refused("A Q=H consumer imports only gate-bound contracts")
    rederived, _ = helper_goal(job, workspace, (goal or {}).get("binding"))
    if rederived != goal:
        raise Refused("The consumer's Q=H goal no longer re-derives from its global helper")
    return goal


def consumer(job, workspace, certified=(), require_gate=False, goal_binding=None, local_proofs=(),
             prove_seconds=None, seed_phases=()):
    """`prove_seconds` (opt-in): the native limit of a FIRST Q=H consumer, i.e. a goal and no certified C;
    it is persisted in this phase's record and used by every later re-derivation of this phase only."""
    boundary = boundary_of(job)
    goal = None
    if prove_seconds is not None:
        check_query_seconds(prove_seconds)
        if goal_binding is None or certified or local_proofs:
            raise Refused("prove_seconds is only for a first Q=H consumer (a goal, no certified C, no local H)")
    if goal_binding is not None and local_proofs:
        raise Refused("No M1 local helper inside a Q=H consumer")
    if local_proofs and not require_gate:
        raise Refused("A consumer with local helpers imports only gate-bound contracts (require_gate)")
    if seed_phases and (goal_binding is not None or not require_gate):
        raise Refused("Seed contracts are imported only by an original-target consumer with require_gate")
    if goal_binding is not None:
        if not require_gate:
            raise Refused("A Q=H consumer imports only gate-bound contracts (require_gate)")
        goal, _ = helper_goal(job, workspace, goal_binding)   # refuse before any call
    seeds = [str(Path(p).resolve()) for p in seed_phases]
    contracts = (load_certified(job, certified, boundary, workspace, require_gate, seed_phases=seeds) if seeds
                 else load_certified(job, certified, boundary, workspace, require_gate))
    local = load_local(job, workspace, local_proofs, contracts) if local_proofs else []   # fail closed before any call
    script = consumer_script(job, boundary, contracts, goal, local, prove_seconds)
    purpose = "abstract_consumer_original_targets" if goal is None else "abstract_consumer_helper_goal"
    directory, result, call = run_phase(job, "consumer", script, purpose, workspace,
                                        budget=consumer_budget(prove_seconds))
    record = {"phase": "consumer", "call": call, "boundary": boundary.key,
              "case_id": job_record(job)["case_id"], "contracts": contracts}
    if prove_seconds is not None:   # absent by default: every default record is unchanged
        record[QUERY_SECONDS_KEY] = prove_seconds
    if require_gate:
        record["gate_required"] = True
    if seeds:   # absent without seed contracts: every default record is unchanged
        record["seed_phases"] = seeds
    if goal is not None:
        record["goal"] = goal
    if local:
        record["local_helpers"] = local
    try:
        record.update(consumer_evidence(job, directory, workspace, call, contracts, goal, local, prove_seconds))
    except (OSError, ValueError, KeyError) as exc:
        record.update(usable=False, cut_valid=False, problems=[str(exc)], targets={},
                      whole_case_proved=False)
    write_new(directory / "record.json", json_bytes(record))
    return directory, record


def record_local(job, workspace, record, contracts):
    """The local helpers a consumer record assumed, re-derived exactly; [] for none (fail closed on drift)."""
    if "local_helpers" not in record:
        return []
    local = record["local_helpers"]
    if not isinstance(local, list) or not local:
        raise Refused("A consumer record's local helpers must be a non-empty list")
    rederived = load_local(job, workspace, [x.get("proof_phase") for x in local], contracts)
    if rederived != local:
        raise Refused("The consumer's local helpers no longer re-derive from their proofs")
    return local


@memoized_revalidation(_phase_key)
def revalidate_consumer(job, phase_dir, workspace):
    """Re-derive a consumer record, re-certifying every imported contract (and a Q=H goal or local H)."""
    record = json.loads((Path(phase_dir) / "record.json").read_bytes())
    goal = record_goal(job, workspace, record)
    providers = list(dict.fromkeys(c["provider_phase"] for c in record.get("contracts", [])))
    contracts = (load_certified(job, providers, boundary_of(job), workspace, record.get("gate_required") is True,
                                seed_phases=record["seed_phases"]) if "seed_phases" in record
                 else load_certified(job, providers, boundary_of(job), workspace,
                                     record.get("gate_required") is True))
    if contracts != record.get("contracts"):
        raise Refused("The consumer's imported contracts no longer re-derive")
    local = record_local(job, workspace, record, contracts)
    seconds = record_query_seconds(record, goal, contracts, local)
    if local:
        return consumer_evidence(job, phase_dir, workspace, record.get("call"), contracts, goal, local)
    if seconds is not None:
        return consumer_evidence(job, phase_dir, workspace, record.get("call"), contracts, goal, seconds=seconds)
    return consumer_evidence(job, phase_dir, workspace, record.get("call"), contracts, goal)


def verify_modular(job, workspace, cert):
    """The validated helper identity of one modular Q=H certificate, re-derived; Refused otherwise.

    Requires the exact goal binding and key, a gate-bound Q=H consumer phase of this job whose
    goal re-derives, a valid cut, every imported C re-certified from its gate-bound provider, a
    closed transfer when C are imported, and the Q goal itself proved there. The pending direct
    H proof is re-read through the runtime revalidator, never tried again. A forced development
    or short-budget trigger control certificate carries its `route` in its binding; removing or altering that label
    makes the binding re-derive another goal and the certificate is refused.
    """
    if not isinstance(cert, dict) or set(cert) != {"kind", "helper_key", "binding", "consumer_phase"} \
            or cert["kind"] != MODULAR_KIND:
        raise Refused(f"A modular certificate is exactly kind={MODULAR_KIND}, helper_key, binding, consumer_phase")
    if (cert.get("binding") or {}).get("helper_key") != cert["helper_key"]:
        raise Refused("The certificate key differs from its goal binding")
    goal, identity = helper_goal(job, workspace, cert["binding"])
    phase_dir = Path(cert["consumer_phase"]).resolve()
    if phase_dir.parent != Path(job).resolve() / "phases" or not phase_dir.name.startswith("consumer-"):
        raise Refused(f"{phase_dir} is not a consumer phase of this job")
    record = json.loads((phase_dir / "record.json").read_bytes())
    if record.get("goal") != goal:
        raise Refused("The consumer phase was not run for this goal")
    evidence = revalidate_consumer(job, phase_dir, workspace)
    row = evidence["targets"].get(goal["name"]) or {}
    if not (evidence["cut_valid"] and evidence["usable"] and row.get("verdict") == "proved"
            and (evidence["transfer"] is None or evidence["transfer"]["closed"])):
        raise Refused("The Q=H consumer does not attribute a proof of the goal (cut, C, transfer or verdict)")
    return identity


# --- provider ------------------------------------------------------------------

def shaped(contract):
    """The `shape` key of a contract record, present only for a non-default shape."""
    return {"shape": contract["shape"]} if contract.get("shape") is not None else {}


def load_contracts(path, boundary):
    """Supplied candidates: (supported, unsupported).

    An entry without `shape` is single-cycle and is admitted exactly as before;
    an entry marked `shape: hold_v1` is admitted only as that template. Unmarked
    temporal text, unknown shapes and marked text that is not the template are
    recorded unsupported and never rendered.
    """
    if path is None:
        return [], []
    return parse_contracts(json.loads(Path(path).read_bytes()), boundary)


def parse_contracts(data, boundary):
    """`load_contracts` on already-read JSON data."""
    entries = data.get("contracts") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_CONTRACTS:
        raise Refused(f"Expected 1..{MAX_CONTRACTS} contracts")
    supported, unsupported = [], []
    for entry in entries:
        if not isinstance(entry, dict) or not CONTRACT_NAME.fullmatch(str(entry.get("name", ""))):
            raise Refused(f"Bad contract entry {entry!r}")
        try:
            ports = h.check_contract(entry.get("expression"), boundary, entry.get("shape"))
        except h.TemporalUnsupported as exc:
            unsupported.append({"name": entry["name"], "expression": entry["expression"],
                                **shaped(entry), "verdict": UNSUPPORTED, "reason": str(exc)})
            continue
        supported.append({"name": entry["name"], "expression": entry["expression"], "ports": ports,
                          **shaped(entry)})
    names = [c["name"] for c in supported + unsupported]
    if len(set(names)) != len(names):
        raise Refused("Duplicate contract names")
    return supported, unsupported


BEHIND_CUT = "behind_cut"


def behind_cut_script(job, boundary, contracts=()):
    """Opt-in provider scope "behind the cut" (boundary.provider_scope): the consumer's own load (testbench,
    clock, serv.init, the five original assumptions) with every output of `boundary.behind_cut_cut` stopped and
    nothing assumed about them; the boundary instance stays connected to what lies behind it. Each contract is
    asserted on the instance's own port paths (consumer binding) and proved alone.
    """
    if boundary.provider_scope != BEHIND_CUT or not boundary.behind_cut_cut:
        raise Refused(f"{boundary.key} has no behind-the-cut provider scope")
    limits = BUDGETS["provider"]["limits"]
    pulse = next(p.name for p in boundary.inputs if p.width == 1 and p.name != boundary.clock)
    level = next((p.name for p in boundary.outputs if p.width == 1), f"|{boundary.outputs[0].name}")
    lines = behind_cut_preamble(job, boundary)
    lines += [
        *policy_line("smoke", limits["smoke"]),
        f"set civ_c0 [cover -name civ_hs_pulse {{{boundary.instance}.{pulse} ##1 !{boundary.instance}.{pulse}}}]",
        f"set civ_c1 [cover -name civ_hs_level {{{boundary.instance}.{level}}}]",
        "civ::prove $civ_c0 provider_smoke",
        "civ::prove $civ_c1 provider_smoke",
        *policy_line("contract", limits["contract"]),
    ]
    for contract in contracts:
        name = f"civ_hp_{contract['name']}"
        bound = h.bind(contract["expression"], boundary, "consumer", contract.get("shape"))
        lines += [f"assert -name {name} {{{bound}}}",
                  f"civ::prove {name} provider_contract"]
    lines += [f"report -json -file {REPORT_FILE}"]
    return ("\n".join(lines) + "\n").encode()


def behind_cut_preamble(job, boundary):
    """The behind-the-cut context lines (load, cut, readbacks), shared verbatim by the provider and the opt-in
    divergence report, so both run in exactly the same scope (check_behind_cut_context re-checks it)."""
    if boundary.provider_scope != BEHIND_CUT or not boundary.behind_cut_cut:
        raise Refused(f"{boundary.key} has no behind-the-cut provider scope")
    parent = boundary.instance.rsplit(".", 1)[0]
    lines = list(serv_helper.tcl_load(Path(job), descriptor()))
    lines += [
        f"set civ_inst {{{boundary.instance}}}",
        f"set civ_cut {{{boundary.behind_cut_cut}}}",
        "if {[llength [stopat -list -silent]] || [llength [stopat -env -list -silent]]} {",
        '    error "Unexpected pre-existing stopat in the prepared SERV context"',
        "}",
        "set civ_cut_outputs [get_design_info -instance $civ_cut -list output -silent]",
        "foreach civ_port $civ_cut_outputs { stopat ${civ_cut}.$civ_port }",
        "civ::emit [dict create event h_behind_cut cut $civ_cut outputs $civ_cut_outputs"
        " stopats [stopat -list -silent] env_stopats [stopat -env -list -silent]"
        " asserts [get_property_list -include {type assert}]"
        " assumes [get_property_list -include {type assume}]]",
        "civ::emit [dict create event h_query id module status ok"
        " raw [get_design_info -instance $civ_inst -list module_name -silent] message {}]",
        f"civ::emit [dict create event h_query id clk_equiv status ok"
        f" raw [get_signal_info -equiv ${{civ_inst}}.{boundary.clock}] message {{}}]",
        "foreach {civ_n civ_v} [get_design_info -instance $civ_inst -list parameter -silent] {",
        "    civ::emit [dict create event h_local_parameter name $civ_n value $civ_v]",
        "}",
        f"foreach civ_port {{{' '.join(p.name for p in boundary.ports)}}} {{",
        "    civ::emit [dict create event h_local_port port $civ_port"
        " width [get_signal_info -width ${civ_inst}.$civ_port]"
        " port_type [get_signal_info -port_type ${civ_inst}.$civ_port]]",
        "}",
        # Initial values of every state bit behind the cut (under the boundary's parent, not under the cut).
        "foreach {civ_cmd civ_ev} {{-x_value -bit_blast} h_local_x {-all -bit_blast} h_local_init} {",
        "    foreach civ_entry [get_reset_info {*}$civ_cmd] {",
        "        lassign $civ_entry civ_s civ_v",
        f"        if {{[string first {parent}. $civ_s] >= 0 && [string first ${{civ_cut}}. $civ_s] < 0}} {{",
        "            civ::emit [dict create event $civ_ev phase before signal $civ_s value $civ_v]",
        "        }",
        "    }",
        "}",
    ]
    return lines


def check_behind_cut_context(events, boundary):
    """The behind-the-cut provider context, re-established from this run's own records."""
    cut = [e for e in events if e.get("event") == "h_behind_cut"]
    if len(cut) != 1:
        raise Refused("Behind-the-cut provider run has no single cut record")
    cut = cut[0]
    strip = lambda name: name[len(h.TOP) + 1:] if name.startswith(h.TOP + ".") else name
    outputs = cut.get("outputs", "").split()
    stopats = sorted(strip(n) for n in cut.get("stopats", "").split())
    if not outputs or stopats != sorted(f"{boundary.behind_cut_cut}.{o}" for o in outputs):
        raise Refused(f"Behind-the-cut stopats {stopats} are not exactly the outputs of {boundary.behind_cut_cut}")
    if cut.get("env_stopats", "").strip():
        raise Refused("Behind-the-cut provider run has environment stopats")
    assumes = sorted(cut.get("assumes", "").split())
    if assumes != sorted(h.ASSUMPTIONS):
        raise Refused(f"Behind-the-cut provider assumes {assumes}, not exactly the original environment")
    identity = module_identity(events, boundary)
    if not identity["ok"]:
        raise Refused(f"Behind-the-cut instance identity: {identity['problem']}")
    clock = [e for e in events if e.get("event") == "h_query" and e.get("id") == "clk_equiv"]
    if len(clock) != 1 or not any(n in {h.CONSUMER_CLOCK, f"{h.TOP}.{h.CONSUMER_CLOCK}"}
                                  for n in str(clock[0].get("raw", "")).split()):
        raise Refused(f"{boundary.instance}.{boundary.clock} is not shown equivalent to {h.CONSUMER_CLOCK}")
    try:
        params = h.check_parameters(events, boundary, "h_local_parameter")
    except h.Refused as exc:
        raise Refused(str(exc)) from exc
    for port in boundary.ports:
        record = [e for e in events if e.get("event") == "h_local_port" and e.get("port") == port.name]
        if len(record) != 1 or record[0].get("width") != str(port.width) \
                or record[0].get("port_type") != port.direction:
            raise Refused(f"Behind-the-cut port {port.name} did not verify")
    xbits = {strip(e.get("signal", "")): e.get("value") for e in events if e.get("event") == "h_local_x"}
    allbits = {strip(e.get("signal", "")): e.get("value") for e in events if e.get("event") == "h_local_init"}
    own = {h.normalize_bit(s[len(boundary.instance) + 1:], boundary) for s in allbits
           if s.startswith(boundary.instance + ".")}
    expected = set(h.expected_state_bits(boundary))
    if own != expected:
        raise Refused(f"Behind-the-cut init map of {boundary.instance} is not exactly its {len(expected)} state bits")
    if set(xbits) != set(allbits) or set(allbits.values()) != {"X"}:
        raise Refused("Some state bit behind the cut is not X at cycle 0")
    return {"scope": BEHIND_CUT, "top": h.TOP, "instance": boundary.instance, "clock": h.CONSUMER_CLOCK,
            "cut": boundary.behind_cut_cut, "cut_outputs": len(outputs), "parameters": params,
            "module_readback": identity["raw"], "assumptions": assumes,
            "state_bits_behind_cut_all_x": len(allbits), "instance_state_bits": len(expected)}


def provider_script(job, boundary, contracts=()):
    if boundary.provider_scope == BEHIND_CUT:
        return behind_cut_script(job, boundary, contracts)
    lines = module_preamble(job, boundary)
    pulse = next(p.name for p in boundary.inputs if p.width == 1 and p.name != boundary.clock)
    # A boundary with no one-bit output covers the OR-reduction of its first output instead.
    level = next((p.name for p in boundary.outputs if p.width == 1), f"|{boundary.outputs[0].name}")
    limits = BUDGETS["provider"]["limits"]
    lines += [
        # Neutral plumbing covers. Covers are never importable as contracts.
        *policy_line("smoke", limits["smoke"]),
        f"set civ_c0 [cover -name civ_hs_pulse {{{pulse} ##1 !{pulse}}}]",
        f"set civ_c1 [cover -name civ_hs_level {{{level}}}]",
        "civ::prove $civ_c0 provider_smoke",
        "civ::prove $civ_c1 provider_smoke",
        *policy_line("contract", limits["contract"]),
    ]
    for contract in contracts:
        name = f"civ_hp_{contract['name']}"
        bound = h.bind(contract["expression"], boundary, "provider", contract.get("shape"))
        lines += [f"assert -name {name} {{{bound}}}",
                  f"civ::prove {name} provider_contract"]
    lines += ["civ_h_bits after", f"report -json -file {REPORT_FILE}"]
    return ("\n".join(lines) + "\n").encode()


def module_preamble(job, boundary):
    """The isolated module context lines (module as top, empty init, readbacks), shared verbatim by the provider
    and the opt-in divergence report; h.check_provider_context re-checks it (with a closing `civ_h_bits after`)."""
    prepared = Path(job) / "prepared"
    if EMPTY_INIT.stat().st_size != 0:
        raise Refused(f"{EMPTY_INIT} must stay empty")
    return [
        # Same analyze line as the prepared load.tcl, so defines and sources match.
        "analyze -sv +incdir+" + runner.tcl_string(prepared) + " +define+FORMAL +define+YOSYS_SLANG "
        + runner.tcl_string(prepared / "design.sv"),
        f"elaborate -top {boundary.module}"
        + "".join(f" -parameter {name} {value}" for name, value in boundary.top_parameters),
        f"clock {boundary.clock}",
        "reset -init_state " + runner.tcl_string(EMPTY_INIT),
        "foreach {civ_n civ_v} [get_design_info -list parameter -silent] {",
        "    civ::emit [dict create event h_local_parameter name $civ_n value $civ_v]",
        "}",
        "proc civ_h_bits {phase} {",
        "    foreach {civ_cmd civ_ev} {{-x_value -bit_blast} h_local_x {-all -bit_blast} h_local_init} {",
        "        foreach civ_entry [get_reset_info {*}$civ_cmd] {",
        "            lassign $civ_entry civ_s civ_v",
        "            civ::emit [dict create event $civ_ev phase $phase signal $civ_s value $civ_v]",
        "        }",
        "    }",
        "}",
        "civ_h_bits before",
        "civ::emit [dict create event h_local_context"
        " inputs [get_design_info -list input -silent]"
        " outputs [get_design_info -list output -silent]"
        " flops [get_design_info -list flop -silent]"
        " constants [get_reset_info -constant_registers]"
        " asserts [get_property_list -include {type assert}]"
        " assumes [get_property_list -include {type assume}]"
        " stopats [stopat -list -silent] env_stopats [stopat -env -list -silent]"
        " free_inputs [stopat -list_all -silent]]",
        f"foreach civ_port {{{' '.join(p.name for p in boundary.ports)}}} {{",
        "    civ::emit [dict create event h_local_port port $civ_port"
        " width [get_signal_info -width $civ_port] port_type [get_signal_info -port_type $civ_port]]",
        "}",
    ]


def provider_evidence(job, phase_dir, workspace, call):
    """Re-derive provider verdicts from the retained run of this phase.

    The contract text comes from the phase's own copy of the candidate file and
    is re-rendered into the script; that script must be the one the runner
    executed. The context (parameters, ports, all-X state, free inputs, empty
    property and cut rosters) and the policy are re-checked from the run's
    events, and each contract verdict is read only from the one ordinary record
    of exactly its assertion.
    """
    boundary = boundary_of(job)
    load_case(job)
    path = Path(phase_dir) / CONTRACTS_FILE
    supported, unsupported = load_contracts(path if path.is_file() else None, boundary)
    result, manifest = retained_run(job, phase_dir, "provider", workspace, call,
                                    provider_script(job, boundary, supported))
    events = result["events"]
    context = (check_behind_cut_context(events, boundary) if boundary.provider_scope == BEHIND_CUT
               else h.check_provider_context(events, boundary))
    if not policy_ok(result, "provider"):
        raise Refused("Provider proof policy did not match the fixed budget")
    version = jasper_version(result)
    names = {f"civ_hp_{c['name']}" for c in supported}
    found = target_events(result, "provider_contract")
    if set(found) - names:
        raise Refused(f"Provider run carries contract records it did not render: {sorted(set(found) - names)}")
    other = [e for e in events if e.get("event") == "property"
             and e.get("query_kind") not in {"provider_smoke", "provider_contract"}]
    if other or len(property_events(result, "provider_smoke")) > 2:
        raise Refused("Provider run carries unexpected property records")
    contracts, proved = [], []
    for contract in supported:
        prop = f"civ_hp_{contract['name']}"
        event = found.get(prop)
        verdict = experiments.classify(event) if event else "missing"
        mapped = {"proven": "proved", "refuted": "local_cex"}.get(verdict, "pending")
        contracts.append({"name": contract["name"], "expression": contract["expression"],
                          **shaped(contract), "property": prop, "event": event, "verdict": mapped})
        if mapped == "proved":
            proved.append({"name": contract["name"], "expression": contract["expression"],
                           **shaped(contract), "property": prop,
                           "digest": digest(contract["expression"].encode())})
    return {"run_id": call["run_id"], "script_sha256": manifest["script_sha256"],
            "jasper_version": version, "context": context,
            "contracts": contracts + unsupported, "proved": proved}


def provider_record(job, directory, workspace, call, gate=None, seed=None):
    """The provider record, derived from the retained run, never from claims."""
    record = {"phase": "provider", "call": call, "boundary": boundary_of(job).key,
              "case_id": job_record(job)["case_id"], "problems": [], "certified": [], "contracts": []}
    if gate is not None:
        record["gate"] = gate
    if seed is not None:   # opt-in seed provider only
        record["seed"] = seed
    try:
        evidence = provider_evidence(job, directory, workspace, call)
        record.update(usable=True, contracts=evidence["contracts"], certified=evidence["proved"],
                      evidence={k: evidence[k] for k in ("run_id", "script_sha256", "jasper_version",
                                                          "context")})
    except (OSError, ValueError, KeyError) as exc:
        record.update(usable=False)
        record["problems"].append(str(exc))
    record["note"] = ("local_cex is a counterexample in the isolated provider only. "
                      f"{UNSUPPORTED}: temporal syntax is not rendered or certified in this execution.")
    if any(c.get("shape") == h.HOLD_SHAPE for c in record["contracts"]):
        record["note"] += (f" The one exception is a contract marked {h.HOLD_SHAPE}: that exact "
                           "template is rendered verbatim and proved like any other contract.")
    if any(c.get("shape") == h.CAPTURE_SHAPE for c in record["contracts"]):
        record["note"] += (f" A contract marked {h.CAPTURE_SHAPE} is likewise rendered verbatim and "
                           "proved alone before it can be imported.")
    if any(c.get("shape") == h.PREV_SHAPE for c in record["contracts"]):
        record["note"] += (f" A contract marked {h.PREV_SHAPE} is likewise rendered verbatim and "
                           "proved alone before it can be imported.")
    if any(c.get("shape") == h.HIST_SHAPE for c in record["contracts"]):
        record["note"] += (f" A contract marked {h.HIST_SHAPE} is likewise rendered verbatim and "
                           "proved alone before it can be imported.")
    if boundary_of(job).provider_scope == BEHIND_CUT:
        record["note"] += (f" Provider scope behind_cut: the consumer's testbench with every output of "
                           f"{boundary_of(job).behind_cut_cut} stopped; local_cex there is a counterexample under "
                           "free cpu outputs only.")
    write_new(Path(directory) / "record.json", json_bytes(record))
    return record


def provider(job, workspace, contracts_path=None, gate_dir=None, seed_path=None):
    """Prove candidates independently. With `gate_dir`, only the gate's eligible subset.

    `contracts_path` alone is the old diagnostic route; a production import through
    `load_certified(require_gate=True)` refuses its phases.
    `seed_path` (opt-in): a seed batch file {contracts, seed} (check_seed), proved by the same provider script; its
    phase is importable only where a caller names it in `seed_phases`.
    """
    boundary = boundary_of(job)
    gate = seed = None
    if seed_path is not None:
        if contracts_path is not None or gate_dir is not None:
            raise Refused("A seed batch is proved alone (no --contracts, no --gate)")
        data = Path(seed_path).read_bytes()
        seed = check_seed(json.loads(data), boundary)
    elif gate_dir is not None:
        if contracts_path is not None:
            raise Refused("Give either --contracts or --gate, not both")
        data, gate = gate_subset(job, gate_dir, workspace)
    else:
        data = Path(contracts_path).read_bytes() if contracts_path else None
    supported, _ = parse_contracts(json.loads(data), boundary) if data else ([], [])
    extra = {CONTRACTS_FILE: data} if data else None
    script = provider_script(job, boundary, supported)
    directory, result, call = run_phase(job, "provider", script, "isolated_provider", workspace, extra)
    if seed is not None:
        return directory, provider_record(job, directory, workspace, call, seed=seed)
    return directory, provider_record(job, directory, workspace, call, gate)


def check_seed(data, boundary):
    """A seed batch: exactly {contracts, seed}; 1..MAX_CONTRACTS supported entries named seed_<...>, each with one
    seed entry (same name, in order) whose text_sha256 is the sha256 of its expression. Returns the seed binding."""
    if not isinstance(data, dict) or set(data) != {"contracts", "seed"}:
        raise Refused("A seed batch is exactly {contracts, seed}")
    seed = data["seed"]
    if not isinstance(seed, dict) or tuple(sorted(seed)) != SEED_KEYS:
        raise Refused(f"A seed binding is exactly {list(SEED_KEYS)}")
    if not (isinstance(seed["source_cell"], str) and seed["source_cell"].strip()
            and isinstance(seed["seed_sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", seed["seed_sha256"])):
        raise Refused("A seed binding names its source cell and the sha256 of its seed file")
    supported, unsupported = parse_contracts(data, boundary)
    if unsupported:
        raise Refused(f"Seed entries {[c['name'] for c in unsupported]} are not supported here")
    entries = seed["entries"]
    if not isinstance(entries, list) or len(entries) != len(data["contracts"]):
        raise Refused("A seed binding has one entry per seed contract")
    for contract, entry in zip(data["contracts"], entries):
        if (not isinstance(entry, dict) or tuple(sorted(entry)) != SEED_ENTRY_KEYS
                or entry["name"] != contract["name"] or not contract["name"].startswith(SEED_PREFIX)
                or not isinstance(entry["source_id"], str) or not entry["source_id"]
                or type(entry["source_round"]) is not int
                or entry["text_sha256"] != digest(contract["expression"].encode())):
            raise Refused(f"Seed entry for {contract.get('name')!r} does not match its contract")
    return seed


def seed_binding(job, provider_dir, workspace, provider_ev):
    """A seed provider phase's binding, re-derived from its own contracts file; refused for a gate-bound or plain
    phase. The proof itself is provider_evidence's (the caller's), in this job's own provider scope."""
    data = json.loads((Path(provider_dir) / CONTRACTS_FILE).read_bytes())
    seed = check_seed(data, boundary_of(job))
    record = json.loads((Path(provider_dir) / "record.json").read_bytes())
    if record.get("seed") != seed or "gate" in record:
        raise Refused(f"{provider_dir} record does not carry exactly its seed binding")
    if {e["name"] for e in provider_ev["proved"]} - {e["name"] for e in seed["entries"]}:
        raise Refused(f"{provider_dir} certified a contract outside its seed batch")
    return seed


def seed_origin(seed, name):
    """The origin keys a seeded contract carries in every import (consumer records, requests, finals)."""
    entry = next(e for e in seed["entries"] if e["name"] == name)
    return {"origin": "seed", "seed_source_cell": seed["source_cell"], "seed_source_id": entry["source_id"],
            "seed_source_round": entry["source_round"], "seed_text_sha256": entry["text_sha256"],
            "seed_sha256": seed["seed_sha256"]}


# --- witness-blocking gate (pre-proof eligibility, never certification) -------------

def driving_target(evidence, order=DRIVING_ORDER):
    """The first still-open target with a usable exported CEX (RD before PC; the Q=H goal alone), or None.

    `order`: driving_order_of(job) for a job that pins its driving property (never applied to a Q=H goal)."""
    for choice in (tuple(evidence["targets"]) if evidence.get("goal") else tuple(order)):
        target = (evidence.get("targets") or {}).get(choice) or {}
        if target.get("verdict") == "abstract_cex_unresolved" and target.get("trace"):
            return choice
    return None


def gate_candidates(data, boundary):
    """Admitted entries as common Candidates bound to the consumer's instance paths.

    Admission is `parse_contracts` (the existing grammar and template matchers). The
    single-cycle text is bound exactly as the consumer would assume it; hold_v1 and
    capture_v1 are lowered by the common `Candidate.hold_v1` / `Candidate.capture_v1`
    over the same instance paths.
    """
    supported, unsupported = parse_contracts(data, boundary)
    ports = {p.name: (p.width, p.direction) for p in boundary.ports if p.name != boundary.clock}
    bind = {p.name: f"{boundary.instance}.{p.name}" for p in boundary.ports}
    candidates = []
    for entry in supported:
        if entry.get("shape") == h.HOLD_SHAPE:
            candidates.append(blk.Candidate.hold_v1(entry["name"], entry["expression"], ports, bind))
        elif entry.get("shape") == h.CAPTURE_SHAPE:
            candidates.append(blk.Candidate.capture_v1(entry["name"], entry["expression"], ports, bind))
        elif entry.get("shape") == h.PREV_SHAPE:
            candidates.append(blk.Candidate.prev_v1(entry["name"], entry["expression"], ports, bind))
        elif entry.get("shape") == h.HIST_SHAPE:
            candidates.append(blk.Candidate.hist_v1(entry["name"], entry["expression"], ports, bind))
        else:
            candidates.append(blk.Candidate(entry["name"], "contract",
                                            h.bind(entry["expression"], boundary, "consumer")))
    return candidates, supported, unsupported


def gate_witness(job, workspace, consumer_dir, replay_dir):
    """The driving CEX of the abstract consumer, pinned as the replay and bridge read it."""
    boundary = boundary_of(job)
    consumer_dir, replay_dir = Path(consumer_dir).resolve(), Path(replay_dir).resolve()
    replay_record = json.loads((replay_dir / "record.json").read_bytes())
    if Path(str(replay_record.get("consumer_phase", ""))).resolve() != consumer_dir:
        raise Refused("The replay was not planned from this consumer")
    replayed = revalidate_replay(job, replay_dir, workspace)
    if replayed["verdict"] != COVER_VERDICTS["unreachable"]:
        raise Refused(f"Replay verdict {replayed['verdict']!r}: only a spurious CEX drives a contract gate")
    choice = replay_record["target"]
    plan = replay_plan(job, workspace, consumer_dir, choice)  # re-derives the consumer CEX and its pins
    raw = Path(plan["waveform"]["file"]).read_bytes()
    if digest(raw) != plan["waveform"]["sha256"]:
        raise Refused("The consumer waveform changed")
    text = raw.decode("utf-8")
    ranges = {p.name: (f"[{p.lsb + p.width - 1}:{p.lsb}]" if p.width > 1 else "", p.lsb + p.width - 1, p.lsb)
              for p in boundary.ports}
    plans = bridge.projection_plans(text, boundary, ranges)
    length = len(plan["frames"])
    samples = h.vcd_samples(text, {pl["vcd_path"] for pl in plans.values() if pl["vcd_path"]}, length)
    # Inputs keep a partly unknown declared-width value: its known bits are pinned and
    # its x/z bits stay free (the request trace keeps such a value null instead).
    inputs, unresolved_inputs = bridge.project_inputs(samples, plans, keep_partial=True)
    # Cut outputs: the replay's own path order (instance port, then reader net), but the
    # raw declared-width value is kept so that known bits of a partly unknown output are
    # pinned per bit; the replay itself drops such a term whole.
    out_paths = {k: v for k, v in h.replay_paths(boundary).items() if k != "reset"}
    out_samples = h.vcd_samples(text, {p for paths in out_paths.values() for p in paths}, length)
    path = lambda name: f"{boundary.instance}.{name}"
    signals = tuple(blk.Signal(path(p.name), p.width, p.lsb) for p in boundary.ports if p.name != boundary.clock)
    widths = {p.name: p.width for p in boundary.ports}
    counts = {side: {"pinned_bits": 0, "omitted_bits": 0} for side in ("inputs", "outputs")}

    def count(side, name, value):
        known = 0 if value is None else sum(bit in "01" for bit in value)
        counts[side]["pinned_bits"] += known
        counts[side]["omitted_bits"] += widths[name] - known

    frames, anchors = [], []
    for pinned, projected, sample in zip(plan["frames"], inputs, out_samples):
        frame = {}
        for port in boundary.outputs:
            raw = next((sample.get(p) for p in out_paths[port.name] if sample.get(p) is not None), None)
            value = raw if raw is not None and len(raw) == port.width else None
            count("outputs", port.name, value)
            frame[path(port.name)] = value
        for name, value in projected.items():
            count("inputs", name, value)
            frame[path(name)] = value
        frames.append(frame)
        anchors.append("reset" if pinned["reset"] == "1" else "!reset")
    source = {"target": choice, "consumer_phase": str(consumer_dir), "consumer_run_id": plan["consumer_run_id"],
              "replay_phase": str(replay_dir), "replay_run_id": replayed["run_id"],
              "waveform_sha256": plan["waveform"]["sha256"], "trace_id": plan["trace"].get("trace_id"),
              "trace_length": len(plan["frames"]),
              "input_projection": {n: {k: pl[k] for k in ("source", "vcd_path", "slice", "reason")}
                                   for n, pl in plans.items()},
              "unresolved_inputs": [{k: u[k] for k in ("frame", "port", "reason") if k in u}
                                    | {"partial": bool(u.get("partial"))} for u in unresolved_inputs],
              "bits": counts}
    # The plan's endpoint: the original violation, or `!(H)` for a Q=H goal.
    witness = blk.Witness("initialized_cex", signals, tuple(frames), tuple(anchors), plan["violation"],
                          source=source)
    return witness, choice, plan, replayed


def admitted_attribution(job, data, consumer_dir, replay_dir, consumer_ev, replayed, choice, plan):
    """The admitted file, re-derived by the existing bridge admission and bound to this witness.

    The original request and response files named in the provenance must still
    exist. The response must hash to its recorded digest, `bridge.convert` must
    reproduce the admitted bytes exactly (same origin and provider artifacts, no
    new model call), and the request's own bindings must name this case,
    boundary, prepared case, driving consumer and replay runs, target and
    waveform, with the blocking gate stated. Anything else is refused.
    """
    admitted = json.loads(data)
    provenance = admitted.get("provenance") if isinstance(admitted, dict) else None
    keys = ("request_file", "response_file", "origin", "request_sha256", "response_sha256")
    if not isinstance(provenance, dict) or not all(isinstance(provenance.get(k), str) for k in keys):
        raise Refused("The admitted contracts file does not name its request and response")
    request_file, response_file = Path(provenance["request_file"]), Path(provenance["response_file"])
    for label, path in (("request", request_file), ("response", response_file)):
        if not path.is_file():
            raise Refused(f"The original {label} file {path} is missing")
    response = response_file.read_bytes()
    if digest(response) != provenance["response_sha256"]:
        raise Refused("The response file no longer hashes to its recorded digest")
    try:
        status, out = bridge.convert(request_file, response_file, provenance["origin"],
                                     provenance["request_sha256"], provenance.get("provider_artifacts"))
        _, context = bridge.bound_request(request_file, provenance["request_sha256"])
    except (OSError, ValueError, KeyError) as exc:
        raise Refused(f"The admission does not re-derive: {exc}") from exc
    if json_bytes(out) != data:
        raise Refused("The admitted file differs from the bridge's re-derived admission")
    if status != "contracts":
        raise Refused(f"The admission status is {status!r}, not contracts")
    bindings, case = context.get("bindings") or {}, context.get("case") or {}
    expected = {
        "case": (case.get("case_id"), job_record(job)["case_id"]),
        "boundary": (case.get("boundary"), boundary_of(job).key),
        "prepared case": (bindings.get("case.json_sha256"), job_record(job)["prepared_case_sha256"]),
        "consumer run": (bindings.get("consumer_run_id"), consumer_ev["run_id"]),
        "replay run": (bindings.get("replay_run_id"), replayed["run_id"]),
        "consumer phase": (bindings.get("consumer_phase"), str(Path(consumer_dir).resolve())),
        "replay phase": (bindings.get("replay_phase"), str(Path(replay_dir).resolve())),
        "target": ((context.get("target") or {}).get("choice"), choice),
        "waveform": (bindings.get("waveform_sha256"), plan["waveform"]["sha256"]),
    }
    wrong = sorted(name for name, (got, want) in expected.items() if got != want)
    if wrong:
        raise Refused(f"The request was built for another witness: {', '.join(wrong)} differ")
    if not isinstance(context.get("blocking_gate"), dict):
        raise Refused("The request did not state the blocking gate (request --blocking-gate)")
    return {"request_file": str(request_file), "response_file": str(response_file),
            "request_sha256": provenance["request_sha256"], "response_sha256": provenance["response_sha256"],
            "origin": provenance["origin"], "provider_artifacts": provenance.get("provider_artifacts"),
            "artifact_binding": out["provenance"].get("artifact_binding"),
            "context_sha256": context.get("context_sha256")}, response, request_file.read_bytes()


def gate_inputs(job, workspace, consumer_dir, replay_dir, data):
    """Everything one gate call is rendered from; recomputed identically on revalidation."""
    boundary = boundary_of(job)
    load_case(job)
    admitted = json.loads(data)
    consumer_record = json.loads((Path(consumer_dir) / "record.json").read_bytes())
    consumer_ev = revalidate_consumer(job, consumer_dir, workspace)   # re-certifies the imported C (and local H)
    certified = consumer_record.get("contracts", [])
    local = consumer_record.get("local_helpers", [])      # M1 only; re-derived by revalidate_consumer above
    if not consumer_ev["cut_valid"]:
        raise Refused("The driving consumer's cut is not valid")
    witness, choice, plan, replayed = gate_witness(job, workspace, consumer_dir, replay_dir)
    provenance, response, request = admitted_attribution(job, data, consumer_dir, replay_dir, consumer_ev,
                                                         replayed, choice, plan)
    candidates, supported, unsupported = gate_candidates(admitted, boundary)
    queries = blk.queries(GATE_PREFIX, candidates)
    limit = BUDGETS["blocking"]["limits"]["blocking"]
    context = consumer_context(job, boundary, certified, local)
    lines = context + policy_line("blocking", limit) + blk.cover_lines(witness, queries, kind=GATE_KIND,
                                                                       seconds=limit)
    script = ("\n".join(lines + [f"report -json -file {REPORT_FILE}"]) + "\n").encode()
    pins = {"prepared_case_sha256": job_record(job)["prepared_case_sha256"],
            "consumer_script_sha256": consumer_ev["script_sha256"],
            "certified_provider_runs": [c.get("provider_run_id") for c in certified],
            "contracts_sha256": digest(data)}
    return {"boundary": boundary, "witness": witness, "choice": choice, "plan": plan, "replayed": replayed,
            "consumer_ev": consumer_ev, "certified": certified, "local": local, "candidates": candidates,
            "supported": supported, "unsupported": unsupported, "queries": queries, "script": script,
            "context_sha256": digest("\n".join(context).encode()), "pins": pins, "provenance": provenance,
            "admitted": admitted, "request_bytes": request, "response_bytes": response}


def blocking_evidence(job, phase_dir, workspace, call, consumer_dir, replay_dir):
    """Re-derive one gate call from its retained run; eligibility only, never validity."""
    data = (Path(phase_dir) / GATE_FILE).read_bytes()
    bundle = gate_inputs(job, workspace, consumer_dir, replay_dir, data)
    # The phase keeps the exact request/response bytes it was admitted from.
    for name, key in ((GATE_REQUEST, "request_bytes"), (GATE_RESPONSE, "response_bytes")):
        snapshot = Path(phase_dir) / name
        if not snapshot.is_file() or snapshot.read_bytes() != bundle[key]:
            raise Refused(f"The gate's {name} snapshot is missing or differs from the original file")
    result, manifest = retained_run(job, phase_dir, "blocking", workspace, call, bundle["script"])
    events, boundary = result["events"], bundle["boundary"]
    problems = []
    for name, check in (("serv_context", lambda: serv_helper.check_native(result, descriptor(), "hierarchy_blocking")),
                        ("cut", lambda: h.check_cut(events, boundary))):
        try:
            check()
        except (OSError, ValueError, KeyError) as exc:
            problems.append(f"{name}: {exc}")
    assumes = [e for e in events if e.get("event") == "h_assumes"]
    expected = sorted(list(h.ASSUMPTIONS) + [f"{NATIVE_TASK}::{c['assume']}" for c in bundle["certified"]]
                      + [f"{NATIVE_TASK}::{x['assume']}" for x in bundle["local"]])
    if len(assumes) != 1 or sorted(assumes[0].get("assumes", "").split()) != expected:
        problems.append("assumption roster is not 5E plus the consumer's certified contracts")
    if not policy_ok(result, "blocking"):
        problems.append("native proof policy did not match the fixed budget")
    queries = bundle["queries"]
    verdicts = blk.classify(events, queries, kind=GATE_KIND)
    base = blk.baseline_of(queries)
    context_ok = not problems
    names = (bundle["admitted"].get("provenance") or {}).get("candidate_names") or []
    ids = {row.get("name"): row.get("candidate_id") for row in names if isinstance(row, dict)}
    candidates, eligible, not_eligible = {}, [], []
    for entry in bundle["supported"]:
        cover = f"{blk.COVER_PREFIX}{GATE_PREFIX}_{entry['name']}"
        verdict = dict(verdicts[cover])
        if not context_ok:
            # A readback problem makes every result unknown; the raw verdict stays visible.
            verdict.update(raw_verdict=verdict["verdict"], verdict="inconclusive_context")
        candidates[entry["name"]] = {"verdict": verdict["verdict"], "status": verdict["status"],
                                     "raw_verdict": verdict.get("raw_verdict"),
                                     "expression": entry["expression"], "shape": entry.get("shape"),
                                     "candidate_id": ids.get(entry["name"]), "cover": cover}
        if context_ok and verdict["verdict"] == "blocked":
            eligible.append(entry["name"])
        else:
            not_eligible.append({"name": entry["name"], "verdict": verdict["verdict"],
                                 "reason": "the gate context is not valid" if not context_ok else
                                 {"not_blocked": "does not exclude the driving witness",
                                  "inconclusive_context": "the witness baseline was not covered",
                                  "inconclusive": "no conclusive cover result"}.get(verdict["verdict"],
                                                                                     verdict["verdict"])})
    for entry in bundle["unsupported"]:
        not_eligible.append({"name": entry["name"], "verdict": UNSUPPORTED, "reason": entry["reason"]})
    joint_name = f"{blk.COVER_PREFIX}{GATE_PREFIX}_JOINT"
    joint = ({"verdict": verdicts[joint_name]["verdict"] if context_ok else "inconclusive_context",
              "status": verdicts[joint_name]["status"],
              "members": verdicts[joint_name]["candidates"]} if joint_name in verdicts else None)
    record = blk.gate_record(bundle["witness"], queries, verdicts, context_sha256=bundle["context_sha256"],
                             context_pins=bundle["pins"], kind=GATE_KIND)
    for name, row in candidates.items():
        row["check_key"] = record["queries"][row["cover"]]["check_key"]
    source = dict(bundle["witness"].source)
    source.update(contracts_sha256=bundle["pins"]["contracts_sha256"],
                  request_sha256=bundle["provenance"]["request_sha256"],
                  response_sha256=bundle["provenance"]["response_sha256"],
                  certified=bundle["pins"]["certified_provider_runs"])
    prior = [{k: c.get(k) for k in ("name", "expression", "shape", "provider_run_id", "provider_script_sha256")}
             for c in bundle["certified"]]
    evidence = {"run_id": call["run_id"], "script_sha256": manifest["script_sha256"], "target": bundle["choice"],
                "consumer_run_id": bundle["consumer_ev"]["run_id"], "replay_run_id": bundle["replayed"]["run_id"],
                "attribution": bundle["provenance"], "prior_certified": prior,
                "context_ok": context_ok, "context": "clean" if context_ok else "readback_problems",
                "problems": problems, "baseline": verdicts[base]["status"],
                "candidates": candidates, "joint": joint, "unsupported": bundle["unsupported"],
                "eligible": eligible, "not_eligible": not_eligible, "source": source, "gate_record": record,
                "note": "blocked: the candidate excludes this finite witness in the consumer's own context. "
                        "Eligibility for an independent proof only; a false candidate may block. Joint results "
                        "are reported, never used for eligibility."}
    if bundle["local"]:   # M1 only: the gate also assumed these validated local helper records
        evidence["prior_local"] = bundle["local"]
    return evidence


def blocking_record(job, directory, workspace, call, consumer_dir, replay_dir):
    record = {"phase": "blocking", "call": call, "boundary": boundary_of(job).key,
              "case_id": job_record(job)["case_id"], "consumer_phase": str(Path(consumer_dir).resolve()),
              "replay_phase": str(Path(replay_dir).resolve()), "eligible": [], "problems": []}
    try:
        record.update(usable=True, **blocking_evidence(job, directory, workspace, call, consumer_dir, replay_dir))
    except (OSError, ValueError, KeyError) as exc:
        record.update(usable=False, eligible=[])
        record["problems"].append(str(exc))
    write_new(Path(directory) / "record.json", json_bytes(record))
    return record


def blocking(job, workspace, consumer_dir, replay_dir, contracts_path):
    """One gate call: baseline + one cover per admitted candidate (+ joint) in the consumer context."""
    data = Path(contracts_path).read_bytes()
    bundle = gate_inputs(job, workspace, consumer_dir, replay_dir, data)   # refuse before any call
    directory, _, call = run_phase(job, "blocking", bundle["script"], "witness_blocking_gate", workspace,
                                   {GATE_FILE: data, GATE_REQUEST: bundle["request_bytes"],
                                    GATE_RESPONSE: bundle["response_bytes"]})
    return directory, blocking_record(job, directory, workspace, call, consumer_dir, replay_dir)


@memoized_revalidation(_phase_key)
def revalidate_blocking(job, phase_dir, workspace):
    """The gate evidence re-derived from the retained run; refused on any disagreement."""
    record = json.loads((Path(phase_dir) / "record.json").read_bytes())
    if record.get("phase") != "blocking" or record.get("usable") is not True:
        raise Refused(f"{phase_dir} is not a usable blocking gate")
    evidence = blocking_evidence(job, phase_dir, workspace, record.get("call"), record.get("consumer_phase"),
                                 record.get("replay_phase"))
    if record.get("eligible") != evidence["eligible"] or record.get("run_id") != evidence["run_id"]:
        raise Refused(f"{phase_dir} record claims differ from its retained run")
    return evidence


def gate_subset(job, gate_dir, workspace):
    """The admitted entries the gate found individually blocking, byte-identical, plus the binding."""
    evidence = revalidate_blocking(job, gate_dir, workspace)
    admitted = json.loads((Path(gate_dir) / GATE_FILE).read_bytes())
    subset = [entry for entry in admitted["contracts"] if entry.get("name") in evidence["eligible"]]
    if not subset:
        raise Refused("The gate found no eligible candidate; nothing is proved")
    gate = {"blocking_phase": str(Path(gate_dir).resolve()), "blocking_run_id": evidence["run_id"],
            "target": evidence["target"], "eligible": evidence["eligible"],
            "not_eligible": evidence["not_eligible"],
            **{k: evidence["source"][k] for k in ("contracts_sha256", "request_sha256", "response_sha256")}}
    return json_bytes({"contracts": subset, "gate": gate}), gate


def gate_binding(job, provider_dir, workspace, provider_ev):
    """A provider phase's gate binding, revalidated; refused unless every entry is eligible."""
    data = json.loads((Path(provider_dir) / CONTRACTS_FILE).read_bytes())
    gate = data.get("gate") if isinstance(data, dict) else None
    if not isinstance(gate, dict):
        raise Refused(f"{provider_dir} is not bound to a blocking gate")
    evidence = revalidate_blocking(job, gate.get("blocking_phase"), workspace)   # re-derives provenance too
    bound = {"blocking_run_id": evidence["run_id"], "eligible": evidence["eligible"], "target": evidence["target"],
             **{k: evidence["source"][k] for k in ("contracts_sha256", "request_sha256", "response_sha256")}}
    if any(gate.get(k) != v for k, v in bound.items()):
        raise Refused(f"{provider_dir} gate binding differs from its revalidated gate")
    admitted = {e.get("name"): e for e in json.loads(
        (Path(gate["blocking_phase"]) / GATE_FILE).read_bytes())["contracts"]}
    for entry in data["contracts"]:
        if entry.get("name") not in evidence["eligible"] or admitted.get(entry.get("name")) != entry:
            raise Refused(f"{provider_dir} proves {entry.get('name')!r}, which is not an eligible admitted entry")
    if {e["name"] for e in provider_ev["proved"]} - set(evidence["eligible"]):
        raise Refused(f"{provider_dir} certified a contract outside the gate's eligible set")
    return gate


def revalidate_progress(job, blocking_dir, retry_consumer_dir, workspace):
    """Old-witness exclusion after an independent proof and a closed import, re-derived.

    Reuses the exact pre-proof gate query (same witness, context, formula, window);
    it is not rerun with a real assumption. A new CEX or a timeout after the retry
    neither adds to nor removes this.
    """
    gate = revalidate_blocking(job, blocking_dir, workspace)
    retry = json.loads((Path(retry_consumer_dir) / "record.json").read_bytes())
    if retry.get("gate_required") is not True:
        raise Refused("Progress needs a retry consumer that imported through the gate")
    driving_dir = json.loads((Path(blocking_dir) / "record.json").read_bytes())["consumer_phase"]
    driving = json.loads((Path(driving_dir) / "record.json").read_bytes())
    if driving.get("goal") != retry.get("goal"):
        raise Refused("The retry consumer was run for another goal than the gate's driving consumer")
    consumer_ev = revalidate_consumer(job, retry_consumer_dir, workspace)   # re-derives its C and local H
    # The old query excluded the witness under the driving consumer's certified C (and, M1, its
    # local H); the claim carries over only if the retry still assumes exactly those proofs.
    key = lambda c: (c.get("name"), c.get("expression"), c.get("shape"), c.get("provider_run_id"),
                     c.get("provider_script_sha256"))
    kept = {key(c) for c in retry.get("contracts", [])}
    dropped = [c["name"] for c in gate["prior_certified"] if key(c) not in kept]
    # Whole validated local records (proof run, script, expression, gate/SST/request sources, C
    # dependencies), never the proof path alone; both sides were re-derived above.
    dropped_local = [x["assume"] for x in gate.get("prior_local", []) if x not in retry.get("local_helpers", [])]
    if dropped or dropped_local:
        out = {"old_witness_excluded": False, "by": [], "target": gate["target"], "gate_run_id": gate["run_id"],
               "retry_run_id": consumer_ev["run_id"], "dropped_prior_certified": dropped,
               "reason": "the retry no longer imports the certified contracts the gate query assumed" if dropped
               else "the retry no longer assumes the exact local helpers the gate query assumed"}
        if "prior_local" in gate:
            out["dropped_prior_local"] = dropped_local
        return out
    blocking_phase = str(Path(blocking_dir).resolve())
    by = []
    if consumer_ev["cut_valid"] and consumer_ev["transfer"] and consumer_ev["transfer"]["closed"]:
        for contract in retry.get("contracts", []):
            row = gate["candidates"].get(contract["name"])
            if (contract.get("gate_phase") == blocking_phase and row and contract["name"] in gate["eligible"]
                    and row["expression"] == contract["expression"] and row["shape"] == contract.get("shape")):
                by.append(contract["name"])
    out = {"old_witness_excluded": bool(by), "by": by, "target": gate["target"],
           "gate_run_id": gate["run_id"], "retry_run_id": consumer_ev["run_id"], "dropped_prior_certified": [],
           "retry_targets": {k: v["verdict"] for k, v in consumer_ev["targets"].items()},
           "transfer_closed": bool(consumer_ev["transfer"] and consumer_ev["transfer"]["closed"]),
           "basis": "individually blocked in the revalidated gate, independently proved by a provider "
                    "bound to that gate, and imported with a closed transfer"}
    if "prior_local" in gate:   # M1 only
        out["dropped_prior_local"] = []
    return out


# --- connected replay ----------------------------------------------------------

def replay_script(job, sequence):
    lines = list(serv_helper.tcl_load(Path(job), descriptor()))
    lines += [
        "if {[llength [stopat -list -silent]] || [llength [stopat -env -list -silent]]} {",
        '    error "The connected replay must run without any cut"',
        "}",
        "civ::emit [dict create event h_rosters phase replay "
        "asserts [get_property_list -include {type assert}] "
        "assumes [get_property_list -include {type assume}]]",
        f"set civ_cover [cover -name {REPLAY_COVER} {{{sequence}}}]",
        "civ::emit [dict create event h_replay_cover property $civ_cover]",
        *policy_line("replay", BUDGETS["replay"]["limits"]["replay"]),
        "set civ_reason [prove -property $civ_cover]",
        "civ::record $civ_cover replay $civ_reason",
        f"report -json -file {REPORT_FILE}",
    ]
    return ("\n".join(lines) + "\n").encode()


def guard_sources(job):
    prepared = Path(job) / "prepared"
    return {p.name: p.read_text() for p in prepared.iterdir() if p.suffix in {".sv", ".v", ".vh"}}


def replay_plan(job, workspace, consumer_dir, choice):
    """The cover, re-derived from the retained consumer run and its exported trace."""
    boundary = boundary_of(job)
    record = json.loads((Path(consumer_dir) / "record.json").read_bytes())
    goal = record_goal(job, workspace, record)
    # M1: the consumer's own run assumed its local helpers, so its script is re-rendered with them,
    # re-derived exactly as revalidate_consumer does (fail closed on drift); the connected replay
    # below stays the original model with no cut, no C and no H.
    local = record_local(job, workspace, record, record.get("contracts", []))
    seconds = record_query_seconds(record, goal, record.get("contracts", []), local)
    evidence = consumer_evidence(job, consumer_dir, workspace, record.get("call"), record.get("contracts", []),
                                 goal, local, seconds)
    if choice not in evidence["targets"]:
        raise Refused(f"{choice!r} is not a goal of this consumer")
    target = evidence["targets"][choice]
    if target["verdict"] != "abstract_cex_unresolved" or not target["trace"]:
        raise Refused("Replay needs a valid cut with an exported abstract counterexample")
    run_dir = Path(workspace).resolve() / "artifacts" / "runs" / evidence["run_id"]
    waveform = run_dir / target["trace"]["waveform"]
    raw = waveform.read_bytes()
    wanted = {path for paths in h.replay_paths(boundary).values() for path in paths}
    samples = h.vcd_samples(raw.decode(), wanted, int(target["native"]["trace_length"]))
    # The violation predicates rely on the pinned header's default address guard.
    guard = guards.macro_pin(job, guard_sources(job))
    violation = h.VIOLATIONS[choice] if goal is None else goal["violation"]
    sequence, pinned, unresolved = h.replay_cover(samples, boundary, choice,
                                                  violation=None if goal is None else violation)
    plan = {"consumer_phase": str(Path(consumer_dir).resolve()), "consumer_run_id": evidence["run_id"],
            "target": choice, "trace": target["trace"],
            "waveform": {"file": str(waveform), "sha256": digest(raw), "bytes": len(raw)},
            "guard": guard, "frames": pinned, "unresolved_terms": unresolved,
            "violation": violation, "sequence": sequence}
    if goal is not None:
        plan["goal"] = {"name": goal["name"], "helper_key": goal["helper_key"]}
    return plan


def replay_evidence(job, phase_dir, workspace, call, plan):
    """Classify the retained replay run; anything not an exact ordinary result is unknown."""
    result, manifest = retained_run(job, phase_dir, "replay", workspace, call,
                                    replay_script(job, plan["sequence"]))
    events = result["events"]
    serv_helper.check_native(result, descriptor(), "hierarchy_replay")
    h.check_rosters(events, "replay")
    problems = []
    covers = [e.get("property") for e in events if e.get("event") == "h_replay_cover"]
    records = property_events(result, "replay")
    event = records[0] if len(records) == 1 else None
    if not policy_ok(result, "replay"):
        problems.append("native proof policy did not match the fixed budget")
    if len(covers) != 1 or covers[0] not in {REPLAY_COVER, f"{NATIVE_TASK}::{REPLAY_COVER}"}:
        problems.append(f"cover identity {covers!r} is not {REPLAY_COVER}")
    if event is None or (covers and event.get("property") != covers[0]):
        problems.append("no single replay record for the rendered cover")
    elif any(event.get(flag) != value for flag, value in ORDINARY_FLAGS):
        problems.append("replay record is not an ordinary unbounded cover result")
    elif not (event.get("status") == event.get("validity_status") == event.get("raw_reason")
              and event.get("status") in COVER_VERDICTS):
        problems.append(f"replay status/validity/reason {event.get('status')!r}/"
                        f"{event.get('validity_status')!r}/{event.get('raw_reason')!r} is not conclusive")
    meanings = COVER_VERDICTS if plan.get("goal") is None else GOAL_COVER_VERDICTS
    verdict = "unknown" if problems else meanings[event["status"]]
    return {"run_id": call["run_id"], "script_sha256": manifest["script_sha256"],
            "native": event, "problems": problems, "verdict": verdict}


def replay(job, workspace, consumer_dir, choice):
    plan = replay_plan(job, workspace, consumer_dir, choice)
    directory, result, call = run_phase(job, "replay", replay_script(job, plan["sequence"]),
                                        "connected_replay", workspace)
    record = {"phase": "replay", "call": call, **{k: v for k, v in plan.items() if k != "sequence"},
              "sequence_sha256": digest(plan["sequence"].encode())}
    try:
        record.update(replay_evidence(job, directory, workspace, call, plan))
    except (OSError, ValueError, KeyError) as exc:
        record.update(verdict="unknown", problems=[str(exc)], native=None)
    record["note"] = ("One cover on the original model with no cut, original 2P/5E and serv.init. "
                      "original_violation_witness: an initialized violation of the original target "
                      "exists (confirm independently before reporting). spurious_for_this_projection: "
                      "this abstract trace's reset/cut-output projection is infeasible; inputs stay "
                      "free and unresolved outputs are dropped, which only weakens the cover. "
                      "Anything else is unknown.")
    if plan.get("goal") is not None:
        record["note"] = ("One cover on the original model with no cut, original 2P/5E and serv.init, ending in "
                          "!(H) of the Q=H goal. h_violated_in_original: H is false on an initialized original "
                          "trace, so H is refuted and dropped; this is never an original-target violation. "
                          "spurious_for_this_projection: as for the original targets. Anything else is unknown.")
    write_new(directory / "record.json", json_bytes(record))
    return directory, record


@memoized_revalidation(_phase_key)
def revalidate_replay(job, phase_dir, workspace):
    record = json.loads((Path(phase_dir) / "record.json").read_bytes())
    plan = replay_plan(job, workspace, record["consumer_phase"], record["target"])
    return replay_evidence(job, phase_dir, workspace, record.get("call"), plan)


# --- divergence report (opt-in, serv_bc_loop init --divergence-report) ---------------------
#
# Where does a spurious abstract counterexample first become impossible for the real provider, and on which
# cut output(s)? One native call in the boundary's own provider scope (behind_cut_preamble / module_preamble,
# the very lines its contracts are proved under), no candidate, no contract, no assumption added. The witness
# is the gate's (gate_witness: the driving CEX of the consumer, a replay found spurious): per frame the reset
# anchor (behind the cut only: the module scope has no testbench reset), every known bit of every instance input,
# and every known bit of every cut output. Unknown bits are never pinned.
#
#   P_t = F_0 ##1 ... ##1 F_t   (F_j: anchor, inputs and outputs of frame j)
#
# A match of P_(t+1) contains a match of P_t, so "P_t is unreachable" is monotone in t and a binary search over
# t (first probe: the whole witness) finds the first infeasible frame exactly when every probe is conclusive.
# At that frame t (P_(t-1) covered, P_t unreachable): I_t = P_(t-1) ##1 (anchor and inputs of frame t) separates
# an impossible input value (not an output divergence) from an output one; each output X alone at frame t
# (inputs and X only) is "impossible alone" when unreachable; if no output is impossible alone, leaving one
# output out (all others pinned) shows which outputs the joint impossibility needs; for each blamed output of
# width <= DIVERGENCE_VALUE_WIDTH every value is covered alone to list what the real module allows. Any probe
# that is not conclusive (or not started before the probe budget) is reported as unknown, never guessed. The
# order of the probes is a function of the earlier statuses only; revalidation replays it from the run's own
# records and refuses any deviation.
# When the inputs of that frame are possible, a per-output horizon follows: for the inputs alone, then for each
# output pinned somewhere, the first frame t at which "inputs and that one output, frames 0..t" is impossible
# (binary search from the first infeasible frame on). The first infeasible frame can be set by an output that is
# wrong from the start but irrelevant to the violation; the horizons show when each output on its own departs.

DIVERGE = "diverge"
DIVERGENCE_KIND = "divergence"
DIVERGENCE_PROBE_SECONDS = 120
DIVERGENCE_VALUE_WIDTH = 2
HORIZON_INPUTS = "inputs_only"
DIVERGENCE_VERDICTS = ("diverges", "inputs_infeasible", "no_divergence_in_scope", "undetermined")
DIVERGENCE_NOTE = (
    "Provider-scope divergence of one spurious abstract counterexample. P_t pins, for frames 0..t, the reset "
    "anchor (behind the cut only), every known bit of every instance input and every known bit of every cut "
    "output; first_infeasible_frame is the smallest t with P_t unreachable (found by a monotone binary search). "
    "At that frame each output is covered alone (inputs of the frame pinned, earlier frames fully pinned): "
    "'impossible' there blames that output. With none impossible alone, leaving one output out shows which "
    "outputs a joint impossibility needs. horizons[port] is the first frame t at which the inputs and that one "
    "output alone (frames 0..t, other outputs free) are impossible; horizons['inputs_only'] the same for the "
    "inputs alone. A status that is not covered/unreachable is unknown; nothing is guessed. "
    "This is information for the contract author only: it decides nothing about any contract or target.")


def _divergence_pins(path, width, lsb, value):
    """Equalities for the known bits of one value (MSB first); none for an unknown value (blk.pins rule)."""
    if value is None:
        return []
    if set(value) <= set("01"):
        return [f"{path} == {width}'b{value}" if width > 1 else f"{path} == 1'b{value}"]
    msb, terms = lsb + width - 1, []
    for offset, bit in enumerate(value):
        if bit in "01":
            terms.append(f"{path}[{msb - offset}] == 1'b{bit}" if width > 1 else f"{path} == 1'b{bit}")
    return terms


def _conj(terms):
    return "(" + " && ".join(terms or ["1'b1"]) + ")"


def divergence_tables(witness, boundary, scope, relevant=None, unpinned_inputs=()):
    """Per-frame terms of the witness in the provider scope's own names.

    Behind the cut the scope is the consumer's testbench, so the instance paths and the reset anchors are kept;
    in the module scope the module is the top (bare port names) and has no testbench reset, so anchors are
    dropped (its state is free at cycle 0 anyway). With `relevant` (the relevance variant) only those cut outputs are
    pinned and examined; the others cannot influence the target in the cut design and are left free. With
    `unpinned_inputs` (the feedback-inputs variant) those retained inputs, driven inside the provider scope, are never
    pinned."""
    behind = scope == BEHIND_CUT
    name = (lambda port: f"{boundary.instance}.{port}") if behind else (lambda port: port)
    declared = witness.declared
    outputs = [p for p in boundary.outputs if relevant is None or p.name in relevant]
    inputs = [p for p in boundary.inputs if p.name != boundary.clock and p.name not in unpinned_inputs]
    full, ins, outs, values = [], [], {p.name: [] for p in outputs}, {}
    witness_out = {p.name: [] for p in outputs}
    for index, frame in enumerate(witness.frames):
        anchor = [witness.anchors[index]] if behind and witness.anchors[index] else []
        in_terms = list(anchor)
        for port in inputs:
            signal = declared[f"{boundary.instance}.{port.name}"]
            in_terms += _divergence_pins(name(port.name), signal.width, signal.lsb,
                                         frame.get(f"{boundary.instance}.{port.name}"))
        out_terms = []
        for port in outputs:
            signal = declared[f"{boundary.instance}.{port.name}"]
            value = frame.get(f"{boundary.instance}.{port.name}")
            terms = _divergence_pins(name(port.name), signal.width, signal.lsb, value)
            outs[port.name].append(_conj(terms) if terms else "")
            witness_out[port.name].append(value)
            out_terms += terms
        ins.append(_conj(in_terms))
        full.append(_conj(in_terms + out_terms))
    for port in outputs:
        if port.width <= DIVERGENCE_VALUE_WIDTH:
            values[port.name] = [(format(v, f"0{port.width}b"),
                                  f"{name(port.name)} == {port.width}'b{format(v, f'0{port.width}b')}")
                                 for v in range(2 ** port.width)]
    for text in full + ins + [t for row in outs.values() for t in row] + [t for row in values.values() for _, t in row]:
        if text and blk.UNSAFE.search(text):
            raise Refused("A divergence term is not safe inside one Tcl brace pair")
    return {"n": len(witness.frames), "ports": [p.name for p in outputs], "full": full, "inputs": ins,
            "outputs": outs, "values": values, "witness_outputs": witness_out, "scope": scope}


def _tcl_list(items):
    return "[list " + " ".join("{" + item + "}" for item in items) + "]"


def divergence_lines(tables):
    """The probe procedure in Tcl (mirrors divergence_walk, which revalidation replays)."""
    limit = BUDGETS["diverge"]["limits"]["divergence"]
    lines = [*policy_line(DIVERGENCE_KIND, limit),
             f"set civ_dv_n {tables['n']}",
             f"set civ_dv_full {_tcl_list(tables['full'])}",
             f"set civ_dv_in {_tcl_list(tables['inputs'])}",
             f"set civ_dv_ports {{{' '.join(tables['ports'])}}}",
             "set civ_dv_out [dict create]"]
    lines += [f"dict set civ_dv_out {p} {_tcl_list(tables['outputs'][p])}" for p in tables["ports"]]
    lines.append("set civ_dv_vals [dict create]")
    for port, pairs in tables["values"].items():
        lines.append(f"dict set civ_dv_vals {port} {_tcl_list([x for pair in pairs for x in pair])}")
    lines += [
        "proc civ_dv_now {} {return [exec date +%s]}",
        f"set civ_dv_deadline [expr {{[civ_dv_now] + {DIVERGENCE_PROBE_SECONDS}}}]",
        "proc civ_dv_prefix {t} {",
        "    if {$t <= 0} { return {} }",
        "    return \"[join [lrange $::civ_dv_full 0 [expr {$t - 1}]] { ##1 }] ##1 \"",
        "}",
        "proc civ_dv_probe {name stage t port value text {whole 0}} {",
        "    if {[civ_dv_now] > $::civ_dv_deadline} {",
        "        civ::emit [dict create event h_div_skip name $name stage $stage t $t port $port value $value]",
        "        return skipped",
        "    }",
        "    if {$whole} { cover -name $name $text } else { cover -name $name \"[civ_dv_prefix $t]$text\" }",
        "    civ::emit [dict create event h_div_probe name $name stage $stage t $t port $port value $value]",
        f"    set civ_r [civ::prove $name {DIVERGENCE_KIND} -time_limit {limit}s]",
        "    set civ_i [get_property_info $name]",
        "    foreach civ_k {helper sst target_bound} {",
        "        if {![dict exists $civ_i $civ_k] || [dict get $civ_i $civ_k] ne {0}} { return unknown }",
        "    }",
        "    if {![dict exists $civ_i status] || ![dict exists $civ_i validity_status]} { return unknown }",
        "    set civ_s [dict get $civ_i status]",
        "    if {$civ_s eq [dict get $civ_i validity_status] && $civ_s eq $civ_r",
        "            && ($civ_s eq {covered} || $civ_s eq {unreachable})} { return $civ_s }",
        "    return unknown",
        "}",
        "proc civ_dv_out_at {p t} { return [lindex [dict get $::civ_dv_out $p] $t] }",
        "proc civ_dv_seq {p u} {",
        "    set seq {}",
        "    for {set k 0} {$k <= $u} {incr k} {",
        "        set f [lindex $::civ_dv_in $k]",
        "        if {$p ne {}} { set o [civ_dv_out_at $p $k]; if {$o ne {}} { set f \"($f && $o)\" } }",
        "        lappend seq $f",
        "    }",
        "    return [join $seq { ##1 }]",
        "}",
        # search
        "set civ_lo -1",
        "set civ_hi $civ_dv_n",
        "set civ_state ok",
        "set civ_t [expr {$civ_dv_n - 1}]",
        "while {1} {",
        "    set civ_s [civ_dv_probe CIV_DV_T$civ_t search $civ_t {} {} [lindex $civ_dv_full $civ_t]]",
        "    if {$civ_s eq {covered}} { set civ_lo $civ_t } elseif {$civ_s eq {unreachable}} { set civ_hi $civ_t } "
        "else { set civ_state $civ_s; break }",
        "    if {$civ_hi >= $civ_dv_n || $civ_hi - $civ_lo <= 1} { break }",
        "    set civ_t [expr {($civ_lo + $civ_hi) / 2}]",
        "}",
        "civ::emit [dict create event h_div_search state $civ_state lo $civ_lo hi $civ_hi]",
        # blame at the first infeasible frame
        "if {$civ_state eq {ok} && $civ_hi < $civ_dv_n} {",
        "    set civ_t $civ_hi",
        "    set civ_in [lindex $civ_dv_in $civ_t]",
        "    set civ_s [civ_dv_probe CIV_DV_I$civ_t inputs $civ_t {} {} $civ_in]",
        "    if {$civ_s eq {covered}} {",
        "        set civ_blamed {}",
        "        foreach civ_p $civ_dv_ports {",
        "            set civ_o [civ_dv_out_at $civ_p $civ_t]",
        "            if {$civ_o eq {}} { continue }",
        "            if {[civ_dv_probe CIV_DV_O${civ_t}_$civ_p alone $civ_t $civ_p {} \"($civ_in && $civ_o)\"]"
        " eq {unreachable}} { lappend civ_blamed $civ_p }",
        "        }",
        "        if {![llength $civ_blamed]} {",
        "            foreach civ_p $civ_dv_ports {",
        "                if {[civ_dv_out_at $civ_p $civ_t] eq {}} { continue }",
        "                set civ_terms [list $civ_in]",
        "                foreach civ_q $civ_dv_ports {",
        "                    set civ_o [civ_dv_out_at $civ_q $civ_t]",
        "                    if {$civ_q ne $civ_p && $civ_o ne {}} { lappend civ_terms $civ_o }",
        "                }",
        "                if {[civ_dv_probe CIV_DV_L${civ_t}_$civ_p leave $civ_t $civ_p {}"
        " \"([join $civ_terms { && }])\"] eq {covered}} { lappend civ_blamed $civ_p }",
        "            }",
        "        }",
        "        foreach civ_p $civ_blamed {",
        "            if {![dict exists $civ_dv_vals $civ_p]} { continue }",
        "            foreach {civ_v civ_vt} [dict get $civ_dv_vals $civ_p] {",
        "                civ_dv_probe CIV_DV_V${civ_t}_${civ_p}_$civ_v value $civ_t $civ_p $civ_v \"($civ_in && $civ_vt)\"",
        "            }",
        "        }",
        # per-output horizons
        "        set civ_hports [list {}]",
        "        foreach civ_p $civ_dv_ports {",
        "            if {[join [dict get $civ_dv_out $civ_p] {}] ne {}} { lappend civ_hports $civ_p }",
        "        }",
        "        foreach civ_p $civ_hports {",
        "            set civ_hlo [expr {$civ_t - 1}]",
        "            set civ_hhi $civ_dv_n",
        "            set civ_hstate ok",
        "            while {$civ_hhi - $civ_hlo > 1} {",
        "                set civ_u [expr {($civ_hlo + $civ_hhi) / 2}]",
        "                if {$civ_p eq {}} { set civ_hn CIV_DV_HI$civ_u } else { set civ_hn CIV_DV_H${civ_u}_$civ_p }",
        "                set civ_hs [civ_dv_probe $civ_hn horizon $civ_u $civ_p {} [civ_dv_seq $civ_p $civ_u] 1]",
        "                if {$civ_hs eq {covered}} { set civ_hlo $civ_u } elseif {$civ_hs eq {unreachable}} "
        "{ set civ_hhi $civ_u } else { set civ_hstate $civ_hs; break }",
        "            }",
        "            civ::emit [dict create event h_div_horizon port $civ_p state $civ_hstate lo $civ_hlo hi $civ_hhi]",
        "        }",
        "    }",
        "}",
    ]
    return lines


def divergence_walk(tables, observe):
    """The probe procedure of divergence_lines in Python. `observe(name, stage, t, port, value)` returns the
    status of that probe (covered, unreachable, unknown or skipped). Returns the report."""
    n, ports = tables["n"], tables["ports"]
    probes = []

    def probe(name, stage, t, port="", value=""):
        status = observe(name, stage, t, port, value)
        probes.append({"name": name, "stage": stage, "frame": t, "port": port or None, "value": value or None,
                       "status": status})
        return status

    lo, hi, state, t = -1, n, "ok", n - 1
    while True:
        status = probe(f"CIV_DV_T{t}", "search", t)
        if status == "covered":
            lo = t
        elif status == "unreachable":
            hi = t
        else:
            state = status
            break
        if hi >= n or hi - lo <= 1:
            break
        t = (lo + hi) // 2
    report = {"frames": n, "search_state": state, "last_feasible_frame": lo if lo >= 0 else None,
              "first_infeasible_frame": None, "blame": None, "blamed_outputs": [], "at_frame": {},
              "allowed_values": {}, "horizons": {}, "probes": probes}
    if state != "ok":
        report["verdict"] = "undetermined"
        report["infeasible_by_frame"] = hi if hi < n else None   # an upper bound only, when known
        return report
    if hi >= n:
        report["verdict"] = "no_divergence_in_scope"
        return report
    t = hi
    report["first_infeasible_frame"] = t
    pinned = [p for p in ports if tables["outputs"][p][t]]
    report["at_frame"] = {p: {"witness_value": tables["witness_outputs"][p][t],
                              "alone": "not_pinned" if p not in pinned else None} for p in ports}
    inputs = probe(f"CIV_DV_I{t}", "inputs", t)
    report["inputs_at_frame"] = inputs
    if inputs == "unreachable":
        report["verdict"], report["blame"] = "inputs_infeasible", "inputs"
        return report
    report["verdict"] = "diverges"
    if inputs != "covered":
        report["blame"] = "undetermined"
        return report
    alone = {p: probe(f"CIV_DV_O{t}_{p}", "alone", t, p) for p in pinned}
    single = [p for p in pinned if alone[p] == "unreachable"]
    for p in pinned:
        report["at_frame"][p]["alone"] = {"unreachable": "impossible", "covered": "possible"}.get(alone[p], "unknown")
    blamed, kind = list(single), "single"
    if not single:
        leave = {p: probe(f"CIV_DV_L{t}_{p}", "leave", t, p) for p in pinned}
        for p in pinned:
            report["at_frame"][p]["without_it_the_rest"] = {"covered": "possible", "unreachable": "impossible"}.get(
                leave[p], "unknown")
        blamed = [p for p in pinned if leave[p] == "covered"]
        unknown = any(s not in ("covered", "unreachable") for s in list(alone.values()) + list(leave.values()))
        kind = "joint" if blamed else ("undetermined" if unknown else "joint_unlocalized")
    report["blame"], report["blamed_outputs"] = kind, blamed
    for p in blamed:
        if p in tables["values"]:
            report["allowed_values"][p] = {
                label: {"covered": "possible", "unreachable": "impossible"}.get(
                    probe(f"CIV_DV_V{t}_{p}_{label}", "value", t, p, label), "unknown")
                for label, _ in tables["values"][p]}
    for p in [""] + [q for q in ports if any(tables["outputs"][q])]:
        hlo, hhi, hstate = t - 1, n, "ok"
        while hhi - hlo > 1:
            u = (hlo + hhi) // 2
            status = probe(f"CIV_DV_H{u}_{p}" if p else f"CIV_DV_HI{u}", "horizon", u, p)
            if status == "covered":
                hlo = u
            elif status == "unreachable":
                hhi = u
            else:
                hstate = status
                break
        entry = {"state": hstate, "last_feasible_frame": hlo if hlo >= 0 else None,
                 "first_infeasible_frame": hhi if hstate == "ok" and hhi < n else None}
        if hstate != "ok" and hhi < n:
            entry["infeasible_by_frame"] = hhi
        entry["_record"] = (p, hstate, str(hlo), str(hhi))
        report["horizons"][p or HORIZON_INPUTS] = entry
    return report


def divergence_inputs(job, workspace, consumer_dir, replay_dir, relevance_phase=None, feedback_phase=None):
    """Everything one divergence call is rendered from; recomputed identically on revalidation (read only).
    `relevance_phase` (relevance variant only) restricts the pinned outputs to the relevant ones; `feedback_phase`
    (feedback-inputs variant only) leaves the job's feedback inputs unpinned; None renders every byte as before."""
    boundary = boundary_of(job)
    load_case(job)
    consumer_ev = revalidate_consumer(job, consumer_dir, workspace)
    if not consumer_ev["cut_valid"]:
        raise Refused("The driving consumer's cut is not valid")
    witness, choice, plan, replayed = gate_witness(job, workspace, consumer_dir, replay_dir)
    scope = BEHIND_CUT if boundary.provider_scope == BEHIND_CUT else "module"
    relevance = None
    if relevance_phase is not None:
        relevance = relevance_view(job, boundary, workspace, relevance_phase, consumer_dir)
    feedback = None
    if feedback_phase is not None:
        feedback = feedback_view(job, boundary, workspace, feedback_phase)
    tables = divergence_tables(witness, boundary, scope,
                               None if relevance is None else relevance["relevant_outputs"],
                               **({"unpinned_inputs": tuple(x["input"] for x in feedback["feedback_inputs"])}
                                  if feedback is not None else {}))
    lines = behind_cut_preamble(job, boundary) if scope == BEHIND_CUT else module_preamble(job, boundary)
    lines += divergence_lines(tables)
    if scope != BEHIND_CUT:
        lines.append("civ_h_bits after")
    script = ("\n".join(lines + [f"report -json -file {REPORT_FILE}"]) + "\n").encode()
    out = {"boundary": boundary, "scope": scope, "witness": witness, "choice": choice, "plan": plan,
           "replayed": replayed, "consumer_ev": consumer_ev, "tables": tables, "script": script}
    if relevance is not None:
        out["relevance"] = relevance
    if feedback is not None:
        out["feedback"] = feedback
    return out


def divergence_events(events, tables):
    """observe() for divergence_walk over one run's events: each probe must be the next h_div_probe (with its
    one ordinary record) or h_div_skip, in order; any other order or a stray record is refused."""
    steps = [e for e in events if e.get("event") in ("h_div_probe", "h_div_skip")]
    records = [e for e in events if e.get("event") == "property"]
    if any(e.get("query_kind") != DIVERGENCE_KIND for e in records):
        raise Refused("The divergence run carries property records of another kind")
    position = {"next": 0}

    def observe(name, stage, t, port, value):
        if position["next"] >= len(steps):
            raise Refused(f"The divergence run stopped before probe {name}")
        step = steps[position["next"]]
        position["next"] += 1
        if (step.get("name"), step.get("stage"), step.get("t"), step.get("port"), step.get("value")) != \
                (name, stage, str(t), port, value):
            raise Refused(f"Divergence probe {step.get('name')} is not the procedure's next probe {name}")
        if step["event"] == "h_div_skip":
            return "skipped"
        rows = [e for e in records if e.get("property") in (name, f"{NATIVE_TASK}::{name}")]
        if len(rows) != 1:
            raise Refused(f"Divergence probe {name} has {len(rows)} records")
        return blk.cover_status(rows[0])

    def done():
        if position["next"] != len(steps):
            raise Refused("The divergence run carries probes the procedure did not ask for")
        named = {s.get("name") for s in steps if s["event"] == "h_div_probe"}
        if {str(e.get("property")).split("::")[-1] for e in records} != named:
            raise Refused("Divergence records and probes differ")
    return observe, done


def divergence_evidence(job, phase_dir, workspace, call, consumer_dir, replay_dir, relevance_phase=None,
                        feedback_phase=None):
    """Re-derive one divergence call from its retained run (script bytes, scope context, policy, probe order)."""
    bundle = divergence_inputs(job, workspace, consumer_dir, replay_dir, relevance_phase,
                               **({"feedback_phase": feedback_phase} if feedback_phase is not None else {}))
    result, manifest = retained_run(job, phase_dir, DIVERGE, workspace, call, bundle["script"])
    found = divergence_from_result(bundle, result)
    return {"run_id": call["run_id"], "script_sha256": manifest["script_sha256"], **found}


def divergence_from_result(bundle, result):
    """The report of one finished divergence run (its events), checked against the bundle it was rendered from:
    scope context, proof policy, probe order and search record. Shared by revalidation and the no-model
    rehearsal tool, which runs the same script outside a job."""
    events, boundary = result["events"], bundle["boundary"]
    context = (check_behind_cut_context(events, boundary) if bundle["scope"] == BEHIND_CUT
               else h.check_provider_context(events, boundary))
    if not policy_ok(result, DIVERGE):
        raise Refused("Divergence proof policy did not match the fixed budget")
    observe, done = divergence_events(events, bundle["tables"])
    report = divergence_walk(bundle["tables"], observe)
    done()
    search = [e for e in events if e.get("event") == "h_div_search"]
    if len(search) != 1 or (search[0].get("state"), search[0].get("lo"), search[0].get("hi")) != (
            report["search_state"], str(-1 if report["last_feasible_frame"] is None else report["last_feasible_frame"]),
            str(report["first_infeasible_frame"] if report["first_infeasible_frame"] is not None
                else report.get("infeasible_by_frame") if report.get("infeasible_by_frame") is not None
                else bundle["tables"]["n"])):
        raise Refused("The divergence search record differs from its replay")
    horizon = [(e.get("port"), e.get("state"), e.get("lo"), e.get("hi")) for e in events
               if e.get("event") == "h_div_horizon"]
    if horizon != [entry.pop("_record") for entry in report["horizons"].values()]:
        raise Refused("The divergence horizon records differ from their replay")
    times = {p["name"]: (next((e.get("time") for e in events if e.get("event") == "property"
                               and str(e.get("property")).split("::")[-1] == p["name"]), None))
             for p in report["probes"]}
    for p in report["probes"]:
        p["time"] = times[p["name"]]
    report["scope"] = bundle["scope"]
    if "relevance" in bundle:
        report["relevance"] = bundle["relevance"]
        report["headline"] = divergence_headline(report)
    if "feedback" in bundle:   # feedback-inputs variant only
        report["feedback_inputs"] = bundle["feedback"]
    return {"jasper_version": jasper_version(result), "target": bundle["choice"],
            "consumer_run_id": bundle["consumer_ev"]["run_id"], "replay_run_id": bundle["replayed"]["run_id"],
            "witness_sha256": bundle["witness"].key(), "context": context, "report": report}


def divergence_record(job, directory, workspace, call, consumer_dir, replay_dir, relevance_phase=None,
                      feedback_phase=None):
    record = {"phase": DIVERGE, "call": call, "boundary": boundary_of(job).key,
              "case_id": job_record(job)["case_id"], "consumer_phase": str(Path(consumer_dir).resolve()),
              "replay_phase": str(Path(replay_dir).resolve()), "problems": []}
    if relevance_phase is not None:   # relevance variant only; absent otherwise
        record["relevance_phase"] = str(Path(relevance_phase).resolve())
    fb = {}
    if feedback_phase is not None:   # feedback-inputs variant only; absent otherwise
        record["feedback_phase"] = str(Path(feedback_phase).resolve())
        fb = {"feedback_phase": feedback_phase}
    try:
        record.update(usable=True, **divergence_evidence(job, directory, workspace, call, consumer_dir, replay_dir,
                                                         relevance_phase, **fb))
    except (OSError, ValueError, KeyError) as exc:
        record.update(usable=False, report=None)
        record["problems"].append(str(exc))
    record["note"] = DIVERGENCE_NOTE
    write_new(Path(directory) / "record.json", json_bytes(record))
    return record


def divergence(job, workspace, consumer_dir, replay_dir, relevance=False, feedback=False):
    """One divergence call for the driving spurious CEX (consumer + its spurious replay), in the provider scope.
    With `relevance` (opt-in) the job's relevance phase is found or made first (once per job); with `feedback`
    (opt-in) the job's feedback-inputs phase likewise."""
    relevance_phase = job_relevance(job, workspace) if relevance else None
    fb = {"feedback_phase": job_feedback(job, workspace)} if feedback else {}
    bundle = divergence_inputs(job, workspace, consumer_dir, replay_dir, relevance_phase, **fb)   # refuses before any call
    directory, _, call = run_phase(job, DIVERGE, bundle["script"], "divergence_report", workspace)
    return directory, divergence_record(job, directory, workspace, call, consumer_dir, replay_dir, relevance_phase,
                                        **fb)


@memoized_revalidation(_phase_key)
def revalidate_divergence(job, phase_dir, workspace):
    """The divergence report re-derived from the retained run. An unusable record (a failed or unclean call)
    yields `usable: False` and no report: it withholds information and never decides anything."""
    record = json.loads((Path(phase_dir) / "record.json").read_bytes())
    if record.get("phase") != DIVERGE:
        raise Refused(f"{phase_dir} is not a divergence phase")
    base = {"consumer_phase": record.get("consumer_phase"), "replay_phase": record.get("replay_phase"),
            "run_id": (record.get("call") or {}).get("run_id")}
    if record.get("usable") is not True:
        return dict(base, usable=False, report=None, problems=list(record.get("problems") or []))
    evidence = divergence_evidence(job, phase_dir, workspace, record.get("call"), record.get("consumer_phase"),
                                   record.get("replay_phase"), record.get("relevance_phase"),
                                   **({"feedback_phase": record["feedback_phase"]} if "feedback_phase" in record
                                      else {}))
    if record.get("report") != evidence["report"] or record.get("run_id") != evidence["run_id"]:
        raise Refused(f"{phase_dir} record claims differ from its retained run")
    return dict(base, usable=True, problems=[], **evidence)


# --- opt-in relevance: which cut outputs can influence the original targets in the cut design ------------------
#
# One elaboration of the abstract consumer's design (stock load, the output cut, no contract, no proof) and, per
# original target, Jasper's own cone query `get_design_info -property T -list stopat`: the stopat points in the
# target's structural cone of influence. Measured (stage-x relevance probes): on the rf_ram_if cut it is
# o_ready, o_rdata0, o_rdata1 for both targets, with and without 12 assumed contracts (the target cone lists no
# assumption); on the rf_ram cut it is o_rdata. The design cone is the relevance: an assumed contract is a
# constraint, not a driver, and is not followed. A contract that ties a free out-of-cone output to in-cone signals
# is listed (coupled_by_contracts) but does not make that output relevant; such ties can still restrict in-cone
# signals in general (a chain of assumptions forcing the free output), which this reading does not capture.

RELEVANCE = "relevance"
RELEVANCE_METHOD = ("Jasper get_design_info -property <original target> -list stopat in the abstract consumer's "
                    "cut design (stock load, every cut output stopped, no contract assumed, no proof): the cut "
                    "outputs in the structural cone of influence of each target; union over the targets")


def relevance_script(job, boundary):
    lines = consumer_context(job, boundary)
    lines += [
        "foreach civ_t $original_targets {",
        "    if {[catch {set civ_c [get_design_info -property $civ_t -list stopat -silent]} civ_m]} {",
        "        civ::emit [dict create event h_relevance target $civ_t status error stopats {} message $civ_m]",
        "    } else {",
        "        civ::emit [dict create event h_relevance target $civ_t status ok stopats $civ_c message {}]",
        "    }",
        "}",
        f"report -json -file {REPORT_FILE}",
    ]
    return ("\n".join(lines) + "\n").encode()


def _tcl_words(text):
    return [a or b for a, b in re.findall(r"\{([^{}]*)\}|(\S+)", text or "")]


def relevance_from_result(boundary, result):
    """The relevant cut outputs from one relevance run's events (cut, context and rosters checked)."""
    events = result["events"]
    serv_helper.check_native(result, descriptor(), "hierarchy_consumer")
    h.check_cut(events, boundary)
    assumes = [e for e in events if e.get("event") == "h_assumes"]
    if len(assumes) != 1 or sorted(assumes[0].get("assumes", "").split()) != sorted(h.ASSUMPTIONS):
        raise Refused("The relevance run's assumption roster is not the original five")
    rows = [e for e in events if e.get("event") == "h_relevance"]
    targets = descriptor()["original_targets"]
    if [e.get("target") for e in rows] != targets or any(e.get("status") != "ok" for e in rows):
        raise Refused("The relevance run did not answer the cone query for every original target")
    paths = {f"{boundary.instance}.{p.name}": p.name for p in boundary.outputs}
    per_target = {}
    for e in rows:
        found = set()
        for word in _tcl_words(e.get("stopats")):
            base = re.sub(r"\[[0-9:]+\]$", "", word)
            if base not in paths:
                raise Refused(f"The cone of {e['target']} names a stopat {word!r} that is not a cut output")
            found.add(paths[base])
        per_target[e["target"]] = [p.name for p in boundary.outputs if p.name in found]
    relevant = [p.name for p in boundary.outputs if any(p.name in v for v in per_target.values())]
    return {"relevant_outputs": relevant,
            "out_of_cone_outputs": [p.name for p in boundary.outputs if p.name not in relevant],
            "per_target": per_target, "method": RELEVANCE_METHOD}


def relevance(job, workspace):
    load_case(job)
    script = relevance_script(job, boundary_of(job))
    directory, _, call = run_phase(job, RELEVANCE, script, "relevance", workspace)
    record = {"phase": RELEVANCE, "call": call, "boundary": boundary_of(job).key,
              "case_id": job_record(job)["case_id"], "problems": []}
    try:
        record.update(usable=True, **relevance_evidence(job, directory, workspace, call))
    except (OSError, ValueError, KeyError) as exc:
        record.update(usable=False, relevance=None)
        record["problems"].append(str(exc))
    write_new(Path(directory) / "record.json", json_bytes(record))
    return directory, record


def relevance_evidence(job, phase_dir, workspace, call):
    boundary = boundary_of(job)
    load_case(job)
    result, manifest = retained_run(job, phase_dir, RELEVANCE, workspace, call, relevance_script(job, boundary))
    return {"run_id": call["run_id"], "script_sha256": manifest["script_sha256"],
            "jasper_version": jasper_version(result), "relevance": relevance_from_result(boundary, result)}


@memoized_revalidation(_phase_key)
def revalidate_relevance(job, phase_dir, workspace):
    record = json.loads((Path(phase_dir) / "record.json").read_bytes())
    if record.get("phase") != RELEVANCE:
        raise Refused(f"{phase_dir} is not a relevance phase")
    if record.get("usable") is not True:
        return {"usable": False, "relevance": None, "problems": list(record.get("problems") or [])}
    evidence = relevance_evidence(job, phase_dir, workspace, record.get("call"))
    if record.get("relevance") != evidence["relevance"] or record.get("run_id") != evidence["run_id"]:
        raise Refused(f"{phase_dir} record claims differ from its retained run")
    return dict(evidence, usable=True, problems=[])


def job_relevance(job, workspace):
    """The job's one relevance phase: the existing one (the cut design does not change within a job), else a
    new call. More than one is refused."""
    found = sorted(Path(job).glob(f"phases/{RELEVANCE}-*"))
    if len(found) > 1:
        raise Refused("The job holds more than one relevance phase")
    return found[0] if found else relevance(job, workspace)[0]


def relevance_view(job, boundary, workspace, relevance_phase, consumer_dir):
    """What the divergence script and report use: the relevant outputs (every output, marked unavailable, when
    the relevance call is unusable) and the assumed contracts that reference an out-of-cone output."""
    phase_dir = Path(relevance_phase)
    if phase_dir.resolve().parent != (Path(job) / "phases").resolve() or \
            not phase_dir.name.startswith(RELEVANCE + "-"):
        raise Refused(f"{phase_dir} is not a relevance phase of this job")
    try:
        found = revalidate_relevance(job, phase_dir, workspace)
    except (OSError, ValueError, KeyError) as exc:   # an unreadable relevance phase withholds, never decides
        found = {"usable": False, "relevance": None, "problems": [str(exc)]}
    return relevance_view_from(found, boundary, consumer_dir)


def relevance_view_from(found, boundary, consumer_dir):
    """relevance_view's body for one (re)validated relevance answer; shared with the no-model rehearsal tool."""
    if found["usable"]:
        view = dict(found["relevance"], available=True)
    else:
        names = [p.name for p in boundary.outputs]
        view = {"relevant_outputs": names, "out_of_cone_outputs": [], "per_target": {}, "available": False,
                "method": RELEVANCE_METHOD, "note": "relevance call unusable: every cut output is treated as relevant"}
    view["run_id"] = found.get("run_id")
    coupled = {}
    for c in json.loads((Path(consumer_dir) / "record.json").read_bytes()).get("contracts") or []:
        ports = set(h.check_contract(c["expression"], boundary, c.get("shape")))
        for p in view["out_of_cone_outputs"]:
            if p in ports:
                coupled.setdefault(p, []).append(c["name"])
    view["coupled_by_contracts"] = coupled
    return view


# --- opt-in feedback inputs: retained inputs driven inside the provider scope --------------------------------------
#
# One elaboration of the provider scope (the provider's own preamble, no proof) and, per retained input of the
# boundary instance, Jasper's own equivalence class (get_signal_info -equiv), immediate fan-in (get_fanin) and
# transitive fan-in (get_fanin -transitive). An input is free in the scope when its equivalence class holds a
# primary input of the scope or a stopped signal. Otherwise it is driven inside the scope; it is a feedback input when
# its transitive fan-in names some cut output of the boundary instance (its value follows the instance's own outputs
# through logic in the scope, which in the consumer are free). A driven input whose fan-in names no cut output (the
# testbench reset, say) behaves alike in both scopes and stays pinned (driven_independent_inputs). A feedback input's
# drivers are the instances of its immediate fan-in (other than the boundary instance); its cut_outputs_in_fanin are
# the boundary's cut outputs named in its transitive fan-in. Structural facts only.
# Measured (stage-x feedback-inputs probes): behind the rf_ram_if cut, i_rdata is equivalent to
# wrapper.uut.rf_ram.o_rdata, its immediate fan-in is rf_ram's rdata/regzero and its transitive fan-in names
# o_waddr, o_wdata, o_wen, o_raddr, o_ren; every other input is equivalent to a stopped cpu output or to the reset.

FEEDBACK = "feedback"
FEEDBACK_METHOD = ("Jasper get_signal_info -equiv, get_fanin and get_fanin -transitive per retained input in the "
                   "provider scope (its own preamble, no proof): an input whose equivalence class holds no primary "
                   "input of the scope and no stopped signal, and whose transitive fan-in names a cut output of the "
                   "boundary instance, is a feedback input")


def feedback_script(job, boundary):
    behind = boundary.provider_scope == BEHIND_CUT
    lines = behind_cut_preamble(job, boundary) if behind else module_preamble(job, boundary)
    lines += ["civ::emit [dict create event h_feedback_scope inputs [get_design_info -list input -silent]"
              " stopats [stopat -list -silent]]"]
    for port in boundary.inputs:
        if port.name == boundary.clock:
            continue
        path = f"{boundary.instance}.{port.name}" if behind else port.name
        lines.append(f"civ::emit [dict create event h_feedback port {port.name}"
                     f" equiv [get_signal_info -equiv {{{path}}}]"
                     f" fanin [get_fanin {{{path}}}] fanin_t [get_fanin -transitive {{{path}}}]]")
    if not behind:
        lines.append("civ_h_bits after")
    lines.append(f"report -json -file {REPORT_FILE}")
    return ("\n".join(lines) + "\n").encode()


def feedback_from_result(boundary, result):
    """The feedback inputs from one feedback run's events (scope context, rosters and per-input rows checked)."""
    events = result["events"]
    behind = boundary.provider_scope == BEHIND_CUT
    if behind:
        check_behind_cut_context(events, boundary)
    else:
        h.check_provider_context(events, boundary)
    strip = lambda name: name[len(h.TOP) + 1:] if name.startswith(h.TOP + ".") else name
    scope = [e for e in events if e.get("event") == "h_feedback_scope"]
    if len(scope) != 1:
        raise Refused("The feedback run has no single scope roster")
    free = {strip(w) for w in _tcl_words(scope[0].get("inputs")) + _tcl_words(scope[0].get("stopats"))}
    if not free:
        raise Refused("The feedback run lists no free signal in its scope")
    ports = [p for p in boundary.inputs if p.name != boundary.clock]
    rows = [e for e in events if e.get("event") == "h_feedback"]
    if [e.get("port") for e in rows] != [p.name for p in ports]:
        raise Refused("The feedback run did not answer every retained input once, in order")
    prefix = f"{boundary.instance}." if behind else ""
    found, free_inputs, independent = [], [], []
    for port, row in zip(ports, rows):
        equiv = {strip(w) for w in _tcl_words(row.get("equiv"))}
        if prefix + port.name not in equiv:
            raise Refused(f"The equivalence class of {port.name} does not contain the port itself")
        if equiv & free:
            free_inputs.append(port.name)
            continue
        fanin = [strip(w) for w in _tcl_words(row.get("fanin"))]
        if not fanin:
            raise Refused(f"The feedback input {port.name} has no fan-in")
        fanin_t = {re.sub(r"\[[0-9:]+\]$", "", strip(w)) for w in _tcl_words(row.get("fanin_t"))}
        drivers = sorted({re.sub(r"\[[0-9:]+\]$", "", w).rsplit(".", 1)[0] for w in fanin if "." in w}
                         - {boundary.instance})
        through = [o.name for o in boundary.outputs if prefix + o.name in fanin_t]
        if not through:
            independent.append(port.name)
            continue
        found.append({"input": port.name, "driven_by": drivers, "cut_outputs_in_fanin": through})
    return {"feedback_inputs": found, "free_inputs": free_inputs, "driven_independent_inputs": independent,
            "method": FEEDBACK_METHOD}


def feedback(job, workspace):
    load_case(job)
    script = feedback_script(job, boundary_of(job))
    directory, _, call = run_phase(job, FEEDBACK, script, "feedback_inputs", workspace)
    record = {"phase": FEEDBACK, "call": call, "boundary": boundary_of(job).key,
              "case_id": job_record(job)["case_id"], "problems": []}
    try:
        record.update(usable=True, **feedback_evidence(job, directory, workspace, call))
    except (OSError, ValueError, KeyError) as exc:
        record.update(usable=False, feedback=None)
        record["problems"].append(str(exc))
    write_new(Path(directory) / "record.json", json_bytes(record))
    return directory, record


def feedback_evidence(job, phase_dir, workspace, call):
    boundary = boundary_of(job)
    load_case(job)
    result, manifest = retained_run(job, phase_dir, FEEDBACK, workspace, call, feedback_script(job, boundary))
    return {"run_id": call["run_id"], "script_sha256": manifest["script_sha256"],
            "jasper_version": jasper_version(result), "feedback": feedback_from_result(boundary, result)}


@memoized_revalidation(_phase_key)
def revalidate_feedback(job, phase_dir, workspace):
    record = json.loads((Path(phase_dir) / "record.json").read_bytes())
    if record.get("phase") != FEEDBACK:
        raise Refused(f"{phase_dir} is not a feedback-inputs phase")
    if record.get("usable") is not True:
        return {"usable": False, "feedback": None, "problems": list(record.get("problems") or [])}
    evidence = feedback_evidence(job, phase_dir, workspace, record.get("call"))
    if record.get("feedback") != evidence["feedback"] or record.get("run_id") != evidence["run_id"]:
        raise Refused(f"{phase_dir} record claims differ from its retained run")
    return dict(evidence, usable=True, problems=[])


def job_feedback(job, workspace):
    """The job's one feedback-inputs phase: the existing one (the scope does not change within a job), else a new
    call. More than one is refused."""
    found = sorted(Path(job).glob(f"phases/{FEEDBACK}-*"))
    if len(found) > 1:
        raise Refused("The job holds more than one feedback-inputs phase")
    return found[0] if found else feedback(job, workspace)[0]


def feedback_view(job, boundary, workspace, feedback_phase):
    """What the divergence script and report use: the feedback inputs (none, marked unavailable, when the call is
    unusable, so every input stays pinned as before)."""
    phase_dir = Path(feedback_phase)
    if phase_dir.resolve().parent != (Path(job) / "phases").resolve() or \
            not phase_dir.name.startswith(FEEDBACK + "-"):
        raise Refused(f"{phase_dir} is not a feedback-inputs phase of this job")
    try:
        found = revalidate_feedback(job, phase_dir, workspace)
    except (OSError, ValueError, KeyError) as exc:   # an unreadable phase withholds, never decides
        found = {"usable": False, "feedback": None, "problems": [str(exc)]}
    return feedback_view_from(found)


def feedback_view_from(found):
    """feedback_view's body for one (re)validated answer; shared with the no-model rehearsal tool."""
    if found["usable"]:
        view = dict(found["feedback"], available=True)
    else:
        view = {"feedback_inputs": [], "free_inputs": None, "driven_independent_inputs": None, "available": False,
                "method": FEEDBACK_METHOD,
                "note": "feedback-inputs call unusable: every retained input is pinned as before"}
    view["run_id"] = found.get("run_id")
    return view


def divergence_headline(report):
    """The earliest horizon among the relevant (examined) outputs: frame and output(s). `complete` is False when
    some relevant output's horizon was not determined, so an earlier one cannot be ruled out."""
    rows = {p: v for p, v in (report.get("horizons") or {}).items() if p != HORIZON_INPUTS}
    known = {p: v["first_infeasible_frame"] for p, v in rows.items() if v.get("first_infeasible_frame") is not None}
    complete = bool(rows) and all(v.get("state") == "ok" for v in rows.values())
    if not known:
        return {"frame": None, "outputs": [], "complete": complete}
    frame = min(known.values())
    return {"frame": frame, "outputs": [p for p, f in known.items() if f == frame], "complete": complete}


def divergence_mentions(boundary, contracts, blamed):
    """{name: True when the contract's referenced ports include a blamed output} (admission's own port list)."""
    return {c["name"]: bool(set(h.check_contract(c["expression"], boundary, c.get("shape"))) & set(blamed))
            for c in contracts}


# --- M1: consumer-local helpers (consumer scope, one batch of <= 2) ------------------------
#
# pending target (strict) -> SST2 in the consumer context -> consumer-scope request (request
# layer) -> declared measured provider turn + admission -> one H gate (empty-init effective
# context, prefix-only helper covers, covered baseline, init/width readback) -> each blocked H
# proved alone in the initialized consumer under exactly its C (no target, no peer H). Only
# `proved_local` H are imported, by later consumers of this same job/cut/source whose C contain
# every C the proof assumed (`load_local`). Local H are never exported, never assumed by a
# provider, a connected replay or the global/Q=H flow, and never a BH/M2 certificate.

SST_INPUT, HGATE_INPUT, HPROOF_INPUT = "sst-input.json", "hgate-input.json", "hproof-input.json"
LH_GATE_KIND, LH_PROOF_KIND, LH_PREFIX = "local_helper_gate", "local_helper", "LH"
MAX_LOCAL_HELPERS = 2
LOCAL_KIND = "local_helper"
LH_VERDICTS = {"proven": "proved_local", "refuted": "local_refuted", "pending": "local_pending"}
CONTRACT_KEY = ("name", "expression", "shape", "provider_run_id", "provider_script_sha256")


def _cti():
    """The runtime-owned shared CTI primitives (lazy: serv_cti imports this module)."""
    from . import serv_cti
    return serv_cti


def shared_gate_parts(**parts):
    """The runtime's shared helper-gate assembly (m1-shared-gate-api51); refused if absent.

    `serv_cti.helper_gate_parts(target, operand_frames, export_text, length, allowed, admitted,
    prefix, source, assert_prefix) -> {helpers, witness, plan}`, the block the global gate uses.
    """
    build = getattr(_cti(), "helper_gate_parts", None)
    if not callable(build):
        raise Refused("serv_cti.helper_gate_parts (m1-shared-gate-api51) is not integrated in this tree")
    return build(**parts)


def strictly_pending(row):
    """One consumer target row natively pending at the ordinary limit: one ordinary time_limit record, no trace."""
    event = (row or {}).get("native")
    return isinstance(event, dict) and row.get("trace") is None and _cti().native_status([event])[0] == "pending"


def m1_guard(job):
    """The pinned RVFI default address guard h.VIOLATIONS relies on (existing validator), checked on
    every M1 SST/H gate launch and revalidation: M1 may run before any replay pinned it."""
    return guards.macro_pin(job, guard_sources(job))


def contract_key(contract):
    return {k: contract.get(k) for k in CONTRACT_KEY}


def _input(phase_dir, name):
    return json.loads((Path(phase_dir) / name).read_bytes())


def m1_consumer(job, workspace, consumer_dir, residual=False):
    """(record, evidence, contracts) of the consumer an H batch is driven from, revalidated.

    Default: the consumer assumes no local helper (the one ordinary batch). `residual=True` (opt-in M1
    `residual_depth` only): the retry consumer of that batch, which must assume its proved local helpers.
    `residual="extended"` (opt-in M1 `h_batch_cap` only, a residual input carrying `batch`): a later batch driven
    from the loop's current consumer, which assumes every local helper proved so far (possibly none)."""
    record = json.loads((Path(consumer_dir) / "record.json").read_bytes())
    if "goal" in record:
        raise Refused("No M1 local helper inside a Q=H consumer")
    if record.get("gate_required") is not True:
        raise Refused("An M1 consumer imports only gate-bound contracts")
    if residual is True and not record.get("local_helpers"):
        raise Refused("A residual batch is driven only from a retry consumer that assumes proved local helpers")
    if not residual and record.get("local_helpers"):
        raise Refused("One local-helper batch only: this consumer already assumes local helpers")
    evidence = revalidate_consumer(job, consumer_dir, workspace)
    if not evidence["cut_valid"]:
        raise Refused("The driving consumer's cut is not valid")
    return record, evidence, record.get("contracts", [])


def m1_problems(result, boundary, contracts, purpose, phase, local=()):
    """The consumer-context checks every M1 run must pass (context, cut, 5E+C(+local H) roster, policy, version)."""
    events, problems = result["events"], []
    for name, check in (("serv_context", lambda: serv_helper.check_native(result, descriptor(), purpose)),
                        ("cut", lambda: h.check_cut(events, boundary))):
        try:
            check()
        except (OSError, ValueError, KeyError) as exc:
            problems.append(f"{name}: {exc}")
    assumes = [e for e in events if e.get("event") == "h_assumes"]
    expected = sorted(list(h.ASSUMPTIONS) + [f"{NATIVE_TASK}::{c['assume']}" for c in contracts]
                      + [f"{NATIVE_TASK}::{x['assume']}" for x in local])
    if len(assumes) != 1 or sorted(assumes[0].get("assumes", "").split()) != expected:
        problems.append("assumption roster is not 5E plus the consumer's certified contracts"
                        + (" and its local helpers" if local else ""))
    if not policy_ok(result, phase):
        problems.append("native proof policy did not match the fixed budget")
    try:
        jasper_version(result)
    except (OSError, ValueError, KeyError) as exc:
        problems.append(f"jasper version: {exc}")
    return problems


def sst_names(boundary, target):
    """Clock, the cut instance's non-clock ports and the target's violation operands (top-relative)."""
    names = ["clock"] + [f"{boundary.instance}.{p.name}" for p in boundary.ports if p.name != boundary.clock]
    return names + [n for n in _cti().operands(target) if n not in names]


def sst_script(job, boundary, contracts, target, local=(), depth=None):
    """The SST query in the consumer's exact context; `local`/`depth` only for an opt-in residual batch."""
    cti = _cti()
    query = (cti.sst_lines(h.TARGETS[target], sst_names(boundary, target)) if depth is None   # default: unchanged
             else cti.sst_lines(h.TARGETS[target], sst_names(boundary, target), depth=depth))
    lines = (consumer_context(job, boundary, contracts, local)
             + policy_line("consumer", BUDGETS["sst"]["limits"]["consumer"]) + query
             + [f"report -json -file {REPORT_FILE}"])
    return ("\n".join(lines) + "\n").encode()


def sst_evidence(job, phase_dir, workspace, call, retain=False):
    """The SST record re-derived from its retained run; `retain` only at its first classification."""
    cti, boundary = _cti(), boundary_of(job)
    inputs = _input(phase_dir, SST_INPUT)
    consumer_dir, target = inputs["consumer_phase"], inputs["target"]
    residual = inputs.get("residual")                  # opt-in residual batch only; absent: unchanged
    depth = residual_depth(residual)
    record, evidence, contracts = m1_consumer(job, workspace, consumer_dir, residual=residual_mode(residual))
    local = (record.get("local_helpers") or []) if residual is not None else []
    if target not in h.TARGETS or not strictly_pending(evidence["targets"].get(target)):
        raise Refused(f"{target!r} is not strictly pending in {consumer_dir}")
    guard = m1_guard(job)
    result, manifest = retained_run(job, phase_dir, "sst", workspace, call,
                                    sst_script(job, boundary, contracts, target, local, depth))
    events = result["events"]
    problems = m1_problems(result, boundary, contracts, "hierarchy_local_helper_sst", "sst", local)
    verdict, reason, trace = (cti.sst_verdict(events, h.TARGETS[target]) if depth is None
                              else cti.sst_verdict(events, h.TARGETS[target], depth))
    names = sst_names(boundary, target)
    out = {"run_id": call["run_id"], "script_sha256": manifest["script_sha256"],
           "consumer_phase": str(Path(consumer_dir).resolve()), "consumer_run_id": evidence["run_id"],
           "target": target, "names": names, "problems": problems,
           "verdict": "error" if problems else verdict, "reason": reason, "trace": trace, "export": None,
           "guard": guard, "limits": phase_budget(job, "sst")}
    if residual is not None:
        out.update(residual=dict(residual), local=[x["assume"] for x in local])
    if out["verdict"] == "cti":
        attribution = cti.export_attribution(events, trace["trace_id"])
        export, export_problems = cti.usable_export(result["run_dir"], phase_dir, trace["length"],
                                                    [f"{h.TOP}.{n}" for n in names], attribution, retain)
        out["export_problems"] = export_problems
        if export is None:
            out["verdict"] = "cti_unusable"
        else:
            out["export"] = {k: export[k] for k in ("file", "sha256", "bytes")}
            out["frames"] = export["frames"]
    return out


# Opt-in M1 `h_batch_cap` only: a later H batch's input is {depth, batch}, batch its 1-based index in the loop.
EXTENDED_BATCHES = tuple(range(2, 7))


def residual_depth(residual):
    """None (ordinary batch, default SST2) or the opt-in residual batch's SST depth (2..6).

    A residual input is exactly {depth}; or, only for an opt-in M1 `h_batch_cap` later batch, {depth, batch}."""
    if residual is None:
        return None
    if not isinstance(residual, dict) or set(residual) not in ({"depth"}, {"depth", "batch"}):
        raise Refused("A residual SST input is exactly {depth} (or {depth, batch} for an extended batch)")
    if "batch" in residual and (type(residual["batch"]) is not int or residual["batch"] not in EXTENDED_BATCHES):
        raise Refused(f"An extended batch index is in {EXTENDED_BATCHES[0]}..{EXTENDED_BATCHES[-1]}")
    return _cti().sst_depth(residual["depth"])


def residual_mode(residual):
    """m1_consumer's mode for a residual input: False (none), True (stock residual), "extended" (with batch)."""
    if residual is None:
        return False
    return "extended" if isinstance(residual, dict) and "batch" in residual else True


def helper_sst(job, workspace, consumer_dir, target, depth=None, batch=None):
    """One SST query on a strictly pending target of this consumer, in its exact context.

    Default (depth None): SST2 from a consumer without local helpers, unchanged. Opt-in residual batch
    (M1 `residual_depth`): SST `depth` from the retry consumer, with its proved local helpers assumed.
    Opt-in extended batch (M1 `h_batch_cap`, `batch` given): SST `depth` from the loop's current consumer with
    every local helper it assumes (possibly none); the batch index names the helpers' own namespace."""
    if batch is not None and depth is None:
        raise Refused("An extended batch needs its SST depth")
    boundary = boundary_of(job)
    residual = None if depth is None else {"depth": depth, **({"batch": batch} if batch is not None else {})}
    depth = residual_depth(residual)
    record, evidence, contracts = m1_consumer(job, workspace, consumer_dir, residual=residual_mode(residual))
    local = (record.get("local_helpers") or []) if residual is not None else []
    if target not in h.TARGETS or not strictly_pending(evidence["targets"].get(target)):
        raise Refused(f"{target!r} is not strictly pending in {consumer_dir}")   # before any call
    m1_guard(job)                                                                # before any call
    inputs = {"consumer_phase": str(Path(consumer_dir).resolve()), "target": target}
    if residual is not None:
        inputs["residual"] = residual
    directory, _, call = run_phase(job, "sst", sst_script(job, boundary, contracts, target, local, depth),
                                   "consumer_local_helper_sst", workspace, {SST_INPUT: json_bytes(inputs)})
    record = {"phase": "sst", "call": call, "boundary": boundary.key, "case_id": job_record(job)["case_id"],
              "consumer_phase": str(Path(consumer_dir).resolve()), "target": target}
    try:
        record.update(usable=True, **sst_evidence(job, directory, workspace, call, retain=True))
    except (OSError, ValueError, KeyError) as exc:
        record.update(usable=False, verdict="error", problems=[str(exc)])
    write_new(directory / "record.json", json_bytes(record))
    return directory, record


def revalidate_sst(job, workspace, phase_dir):
    record = json.loads((Path(phase_dir) / "record.json").read_bytes())
    if record.get("phase") != "sst" or record.get("usable") is not True:
        raise Refused(f"{phase_dir} is not a usable SST phase")
    evidence = sst_evidence(job, phase_dir, workspace, record.get("call"))
    if (record.get("verdict"), record.get("run_id"), record.get("guard")) != (
            evidence["verdict"], evidence["run_id"], evidence["guard"]):
        raise Refused(f"{phase_dir} record claims differ from its retained run")
    return evidence


def helper_bundle(job, workspace, sst_dir, repair_of=None):
    """The serv_helper_request consumer-scope bundle of one usable CTI, from re-derived records only.

    `repair_of` (opt-in M1 `repair_refuted` only): proof phases of a batch on this same SST whose candidates were
    all refuted by their independent initialized local proofs; each adds one existing-verdict `local_refuted`
    prior attempt carrying that proof's own counterexample values. Absent: the bundle is unchanged."""
    cti, boundary = _cti(), boundary_of(job)
    sst = revalidate_sst(job, workspace, sst_dir)
    if sst["verdict"] != "cti":
        raise Refused(f"No usable CTI ({sst['verdict']}): no helper request")
    residual = sst.get("residual")
    depth = residual_depth(residual)
    record, evidence, contracts = m1_consumer(job, workspace, sst["consumer_phase"], residual=residual_mode(residual))
    local = (record.get("local_helpers") or []) if residual is not None else []
    consumer_dir, target, job_dir = Path(sst["consumer_phase"]), sst["target"], str(Path(job).resolve())
    providers = list(dict.fromkeys(c["provider_phase"] for c in contracts))
    verdicts = {name: {"verdict": row.get("verdict"), "raw_reason": (row.get("native") or {}).get("raw_reason"),
                       "status": (row.get("native") or {}).get("status")}
                for name, row in evidence["targets"].items()}
    bundle = {
        "scope": "consumer", "job_dir": job_dir,
        "target": {"choice": target, "verdicts": verdicts, "predecessor_native": evidence["targets"][target]["native"]},
        "cti": {"run_id": sst["run_id"], "label": phase_label(job, "sst"), "script_sha256": sst["script_sha256"],
                "trace_id": sst["trace"]["trace_id"], "length": sst["trace"]["length"],
                "prefix_frames": cti.SST_PREFIX_FRAMES if depth is None else depth - 1,
                "export_file": str((Path(sst_dir) / sst["export"]["file"]).resolve()),
                "export_sha256": sst["export"]["sha256"], "export_bytes": sst["export"]["bytes"],
                "selected_names": list(sst["names"])},
        "bindings": {"job": job_dir, "prepared_case_sha256": job_record(job)["prepared_case_sha256"],
                     "sst_run_id": sst["run_id"], "sst_script_sha256": sst["script_sha256"],
                     "consumer_phase": str(consumer_dir.resolve()),
                     "consumer_record_sha256": digest((consumer_dir / "record.json").read_bytes()),
                     "consumer_run_id": evidence["run_id"], "consumer_script_sha256": evidence["script_sha256"],
                     "contracts_sha256": digest(json_bytes(contracts)),
                     "provider_records_sha256": {p: digest((Path(p) / "record.json").read_bytes()) for p in providers},
                     "sst_context_prefix_sha256": digest("\n".join(consumer_context(job, boundary, contracts,
                                                                                      local)).encode())},
        "contracts": contracts, "prior_attempts": [residual_feedback(x, evidence["run_id"]) for x in local],
        # opt-in residual batch only (M1 `residual_depth`; an extended batch only when it assumes local helpers,
        # a stock residual batch always does); absent: the bundle is unchanged
        **({"assumed_local_helpers": [{"id": x["candidate_id"], "expression": x["expression"],
                                       "proof_run_id": x["proof_run_id"], "gate_run_id": x["gate_run_id"]}
                                      for x in local],
            "residual_retry_run_id": evidence["run_id"]} if residual is not None and local else {}),
        **({"sst_depth": depth} if residual is not None and depth != cti.SST_DEPTH else {}),
        # the job's optional local objective (existing request-layer wording); absent: the bundle is unchanged
        **({"helper_objective": objective} if (objective := local_objective(job_record(job))) else {})}
    if repair_of is not None:
        context = hreq.context_for(bundle)
        bundle["prior_attempts"] += [refutation_feedback(job, workspace, sst_dir, proof_dir, context)
                                     for proof_dir in repair_of]
    return bundle


REFUTED_REASON = ("independent local proof of this candidate alone in this consumer returned a native counterexample "
                  "(status cex); the candidate is never assumed")
REFUTED_MEANING = ("an initialized counterexample of this candidate's independent local proof: frame 0 is the initial "
                   "state of that proof (context.reset with context.initial_state) and the candidate is false at the "
                   "last frame. It is not a step witness: unlike context.trace, whose frame 0 is an arbitrary state, "
                   "this trace starts from the initial state.")
REFUTED_SAMPLING = ("one sample per rising edge of testbench.clock, read by the same reader as context.trace "
                    "(serv_hierarchy.vcd_samples); frame k is the k-th sample")


def refutation_feedback(job, workspace, sst_dir, proof_dir, context):
    """One refuted candidate of this SST as a `local_refuted` prior attempt with its authentic initialized trace.

    The proof must re-derive `local_refuted` without problems from its own native run (a cex of the initialized
    local proof, never an SST step trace), be gated on this same SST, and keep its `lh_trace` and trace file."""
    proof = revalidate_local_proof(job, workspace, proof_dir)
    event = (proof.get("native_events") or [{}])[0]
    trace = proof.get("trace") or {}
    run_dir = Path(json.loads((Path(proof_dir) / "record.json").read_bytes())["call"]["run_dir"])
    vcd = run_dir / str(trace.get("waveform"))
    length = event.get("trace_length")
    if (proof["verdict"] != "local_refuted" or proof["problems"] or event.get("status") != "cex"
            or trace.get("event") != "lh_trace" or not vcd.is_file() or not str(length).isdigit() or int(length) < 1):
        raise Refused(f"{proof_dir} is not an initialized local refutation with its native trace")
    if str(Path(proof["sst_phase"]).resolve()) != str(Path(sst_dir).resolve()):
        raise Refused(f"{proof_dir} refutes a candidate of another SST")
    data, length = vcd.read_bytes(), int(length)
    selected = list(context["trace"]["selected_names"])
    internal = sorted(r["path"] for r in context["vocabulary"]["allowed"] if r["path"] not in set(selected))
    signals = sorted(hreq.referenced_bases(proof["expression"]))
    samples = h.vcd_samples(data.decode(), {f"{h.TOP}.{p}" for p in selected + internal + signals}, length)
    roles = (["initial_state_and_failing"] if length == 1
             else ["initial_state"] + ["step"] * (length - 2) + ["failing"])
    frames = [{"frame": k, "role": role,
               "candidate_signals": {p: sample[f"{h.TOP}.{p}"] for p in signals},
               "target_and_boundary": {n: sample[f"{h.TOP}.{n}"] for n in selected},
               "dut_internal": {p: sample[f"{h.TOP}.{p}"] for p in internal}}
              for k, (role, sample) in enumerate(zip(roles, samples[:length]))]
    counterexample = {"kind": "initialized_counterexample", "meaning": REFUTED_MEANING, "sampling": REFUTED_SAMPLING,
                      "values": context["trace"]["values"], "description_only": context["trace"]["description_only"],
                      "source": {"run_id": proof["run_id"], "waveform": trace.get("waveform"),
                                 "export_sha256": digest(data), "export_bytes": len(data)},
                      "length": length, "frame_roles": roles, "candidate_signals": signals, "frames": frames}
    return hreq.feedback(proof["candidate_id"], proof["expression"], "local_refuted", stage="local_proof",
                         reason=REFUTED_REASON, evidence={"run_id": proof["run_id"], "gate_run_id": proof["gate_run_id"],
                                                          "trace": trace, "counterexample": counterexample})


def residual_feedback(helper, retry_run_id):
    """The prior-attempt record of one assumed local helper of a residual batch (existing verdict)."""
    return hreq.feedback(helper["candidate_id"], helper["expression"], "proved_retry_open", stage="local_proof",
                         reason="proved_local in this consumer under the certified contracts; assumed in "
                                "context.trace; the consumer retry with it left the target pending",
                         evidence={"run_id": helper["proof_run_id"], "gate_run_id": helper["gate_run_id"],
                                   "retry_run_id": retry_run_id})


def helper_request(job, workspace, sst_dir, repair_of=None):
    """The exact consumer-scope helper request bytes of one usable CTI (request layer `rebuild`)."""
    return hreq.rebuild(helper_bundle(job, workspace, sst_dir, repair_of)).payload


def helper_admission(job, workspace, inputs):
    """Rebuilt request, the declared measured provider turn and the admission; no native call."""
    cti = _cti()
    if set(inputs) - {"repair_of"} != {"sst_phase", "request", "response", "artifacts", "declared"}:
        raise Refused("Helper admission needs exactly sst_phase, request, response, artifacts and declared "
                      "(plus repair_of for an opt-in repair batch)")
    bundle = helper_bundle(job, workspace, inputs["sst_phase"], inputs.get("repair_of"))
    request_bytes, response_bytes = Path(inputs["request"]).read_bytes(), Path(inputs["response"]).read_bytes()
    if hreq.rebuild(bundle).payload != request_bytes:
        raise Refused("The helper request is not the one rebuilt from this SST's validated bundle")
    provider = cti.provider_binding(inputs["artifacts"], request_bytes, response_bytes, inputs["declared"])
    _, context = hreq.read_request(inputs["request"])
    if (context.get("vocabulary") or {}).get("scope") != "consumer":
        raise Refused("The request is not a consumer-scope helper request")
    admission = hreq.admit(inputs["request"], inputs["response"])
    if (admission.get("request_sha256"), admission.get("response_sha256")) != (digest(request_bytes), digest(response_bytes)):
        raise Refused("The admission is not of this request and response")
    ids = admission.get("admitted_for_gate") or []
    if len(ids) > MAX_LOCAL_HELPERS:
        raise Refused(f"At most {MAX_LOCAL_HELPERS} local helpers in one batch")
    return {"bundle": bundle, "context": context, "provider": provider, "admission": admission,
            "admitted": [hreq.candidate(admission, i) for i in ids],
            "request_bytes": request_bytes, "response_bytes": response_bytes}


def helper_gate_inputs(job, workspace, inputs):
    """Everything one H gate call is rendered from; recomputed identically on revalidation."""
    cti, boundary = _cti(), boundary_of(job)
    guard = m1_guard(job)
    admitted = helper_admission(job, workspace, inputs)
    if not admitted["admitted"]:
        raise Refused("No admitted helper: nothing is gated")
    sst = revalidate_sst(job, workspace, inputs["sst_phase"])
    residual = sst.get("residual")
    depth = residual_depth(residual)
    record, evidence, contracts = m1_consumer(job, workspace, sst["consumer_phase"], residual=residual_mode(residual))
    local = (record.get("local_helpers") or []) if residual is not None else []
    text = (Path(inputs["sst_phase"]) / sst["export"]["file"]).read_text()   # verified read-only above
    # Gate projection: the target operands plus the internals the admitted helpers reference (the
    # shared builder's). The request showed every attributed cut-port frame as generation context; the
    # gate pins fewer signals than that, a weaker witness, so "blocked" is the stronger claim.
    keys = [f"{h.TOP}.{n}" for n in ["clock", *cti.operands(sst["target"])]]
    source = {"sst_run_id": sst["run_id"], "trace_id": sst["trace"]["trace_id"],
              "export_sha256": sst["export"]["sha256"], "request_sha256": digest(admitted["request_bytes"])}
    gate_args = dict(target=sst["target"], operand_frames=[{k: f[k] for k in keys} for f in sst["frames"]],
                     export_text=text, length=sst["trace"]["length"],
                     allowed=admitted["context"]["vocabulary"]["allowed"], admitted=admitted["admitted"],
                     prefix=LH_PREFIX, source=source, assert_prefix=local_prefix(residual))
    if residual is None:
        parts = shared_gate_parts(**gate_args)
    else:   # opt-in residual batch: the same assembly at the SST's declared prefix (depth - 1 frames)
        parts = cti.gate_parts_at(**gate_args, prefix_frames=depth - 1)
    witness, helpers, plan = parts["witness"], parts["helpers"], parts["plan"]
    load = list(serv_helper.tcl_load(Path(job), descriptor()))
    context = consumer_context(job, boundary, contracts, local)
    if context[:len(load)] != load:
        raise Refused("The consumer context does not begin with the original load")
    effective = load + cti.override_lines() + context[len(load):]
    script = ("\n".join(cti.gate_lines(effective, witness, plan, LH_GATE_KIND)) + "\n").encode()
    return {"admitted": admitted, "sst": sst, "evidence": evidence, "contracts": contracts, "local": local,
            "residual": residual, "witness": witness,
            "helpers": helpers, "plan": plan, "script": script, "guard": guard,
            "effective_sha256": digest("\n".join(effective).encode())}


def helper_gate_evidence(job, phase_dir, workspace, call):
    """One H gate re-derived from its retained run: eligibility only, never validity."""
    cti, boundary = _cti(), boundary_of(job)
    inputs = _input(phase_dir, HGATE_INPUT)
    gate = helper_gate_inputs(job, workspace, inputs)
    for name, key in ((GATE_REQUEST, "request_bytes"), (GATE_RESPONSE, "response_bytes")):
        snapshot = Path(phase_dir) / name
        if not snapshot.is_file() or snapshot.read_bytes() != gate["admitted"][key]:
            raise Refused(f"The H gate's {name} snapshot is missing or differs from the original file")
    result, manifest = retained_run(job, phase_dir, "hgate", workspace, call, gate["script"])
    events = result["events"]
    problems = m1_problems(result, boundary, gate["contracts"], "hierarchy_local_helper_gate", "hgate", gate["local"])
    init_problems, init = cti.init_check(events)
    problems += init_problems + cti.width_check(events, gate["witness"].signals)
    verdicts = blk.classify(events, gate["plan"], kind=LH_GATE_KIND)
    base = blk.baseline_of(gate["plan"])
    clean = not problems and verdicts[base]["status"] == "covered"
    rows = {}
    for x in gate["helpers"]:
        verdict = verdicts[f"{blk.COVER_PREFIX}{LH_PREFIX}_{x['query']}"]["verdict"]
        rows[x["id"]] = {"query": x["query"], "expression": x["expression"], "gate_verdict": verdict,
                         "eligible": clean and verdict == "blocked",
                         "feedback": None if clean and verdict == "blocked"
                         else ("not_blocked" if clean and verdict == "not_blocked" else "gate_inconclusive")}
    return {"run_id": call["run_id"], "script_sha256": manifest["script_sha256"],
            "sst_phase": str(Path(inputs["sst_phase"]).resolve()), "consumer_phase": gate["sst"]["consumer_phase"],
            "target": gate["sst"]["target"], "problems": problems, "init": init,
            "baseline": verdicts[base]["status"], "candidates": rows,
            "eligible": [i for i, row in rows.items() if row["eligible"]],
            **({"residual": dict(gate["residual"])} if gate["residual"] is not None else {}),
            "request_sha256": digest(gate["admitted"]["request_bytes"]),
            "response_sha256": digest(gate["admitted"]["response_bytes"]),
            "provider": {"declared": gate["admitted"]["provider"]["declared"],
                         "artifact_sha256": gate["admitted"]["provider"]["artifact_sha256"]},
            "effective_context_sha256": gate["effective_sha256"], "guard": gate["guard"], "limits": phase_budget(job, "hgate"),
            "c_gate_watchdog_seconds": BUDGETS["blocking"]["watchdog_seconds"],
            "note": "blocked: the helper excludes this CTI's prefix in the consumer's own context; eligibility for "
                    "an independent local proof only. The H gate uses the shared BH budget (150 s whole-call cap); "
                    "the C gate keeps its 600 s cap."}


def helper_gate(job, workspace, sst_dir, request, response, artifacts, declared, repair_of=None):
    """One H gate call (baseline + one prefix-only cover per admitted helper, at most 2).

    `repair_of` (opt-in repair batch only) is persisted with the inputs so revalidation rebuilds the same request."""
    boundary = boundary_of(job)
    inputs = {"sst_phase": str(Path(sst_dir).resolve()), "request": str(Path(request).resolve()),
              "response": str(Path(response).resolve()), "artifacts": str(Path(artifacts).resolve()),
              "declared": dict(declared)}
    if repair_of is not None:
        inputs["repair_of"] = [str(Path(d).resolve()) for d in repair_of]
    gate = helper_gate_inputs(job, workspace, inputs)   # refuse before any call
    directory, _, call = run_phase(job, "hgate", gate["script"], "consumer_local_helper_gate", workspace,
                                   {HGATE_INPUT: json_bytes(inputs), GATE_REQUEST: gate["admitted"]["request_bytes"],
                                    GATE_RESPONSE: gate["admitted"]["response_bytes"]})
    record = {"phase": "hgate", "call": call, "boundary": boundary.key, "case_id": job_record(job)["case_id"],
              "sst_phase": inputs["sst_phase"], "eligible": [], "problems": []}
    try:
        record.update(usable=True, **helper_gate_evidence(job, directory, workspace, call))
    except (OSError, ValueError, KeyError) as exc:
        record.update(usable=False, eligible=[])
        record["problems"].append(str(exc))
    write_new(directory / "record.json", json_bytes(record))
    return directory, record


def revalidate_helper_gate(job, workspace, phase_dir):
    record = json.loads((Path(phase_dir) / "record.json").read_bytes())
    if record.get("phase") != "hgate" or record.get("usable") is not True:
        raise Refused(f"{phase_dir} is not a usable H gate")
    evidence = helper_gate_evidence(job, phase_dir, workspace, record.get("call"))
    if (record.get("eligible"), record.get("run_id"), record.get("guard")) != (
            evidence["eligible"], evidence["run_id"], evidence["guard"]):
        raise Refused(f"{phase_dir} record claims differ from its retained run")
    return evidence


def local_prefix(residual):
    """Assert/assume namespace of a batch's helpers: civ_lh_ (ordinary), civ_lh2_ (opt-in residual batch),
    civ_lh<n>_ (opt-in extended batch n, M1 `h_batch_cap`; batch 2 is civ_lh2_ as the stock residual)."""
    if residual is None:
        return "civ_lh_"
    return f"civ_lh{residual['batch']}_" if "batch" in residual else "civ_lh2_"


def local_proof_script(job, boundary, contracts, helper):
    """The initialized consumer with exactly its C; this helper asserted and proved alone."""
    cti, name = _cti(), helper["assume"]
    lines = (consumer_context(job, boundary, contracts)
             + [f"assert -name {name} {{{helper['expression']}}}", cti.ROSTER,
                *policy_line("consumer", BUDGETS["hproof"]["limits"]["consumer"]), f"civ::prove {name} {LH_PROOF_KIND}"]
             + cti.trace_export_lines(name, "lh-cex.vcd", "lh_trace") + [f"report -json -file {REPORT_FILE}"])
    return ("\n".join(lines) + "\n").encode()


def local_proof_inputs(job, workspace, inputs):
    if set(inputs) != {"gate_phase", "candidate_id"} or not h.HELPER_ID.fullmatch(str(inputs["candidate_id"])):
        raise Refused("A local proof needs exactly gate_phase and a helper candidate_id")
    gate = revalidate_helper_gate(job, workspace, inputs["gate_phase"])
    row = gate["candidates"].get(inputs["candidate_id"]) or {}
    if not row.get("eligible"):
        raise Refused(f"{inputs['candidate_id']} is not an individually blocked helper of {inputs['gate_phase']}")
    residual = gate.get("residual")
    _, _, contracts = m1_consumer(job, workspace, gate["consumer_phase"], residual=residual_mode(residual))
    helper = {"candidate_id": inputs["candidate_id"], "expression": row["expression"],
              "assume": f"{local_prefix(residual)}{inputs['candidate_id']}"}
    return gate, contracts, helper


def local_proof_evidence(job, phase_dir, workspace, call):
    cti, boundary = _cti(), boundary_of(job)
    inputs = _input(phase_dir, HPROOF_INPUT)
    gate, contracts, helper = local_proof_inputs(job, workspace, inputs)
    result, manifest = retained_run(job, phase_dir, "hproof", workspace, call,
                                    local_proof_script(job, boundary, contracts, helper))
    events, name = result["events"], helper["assume"]
    problems = m1_problems(result, boundary, contracts, "hierarchy_local_helper_proof", "hproof")
    problems += cti.roster_problems(events, list(h.TARGETS.values()) + [cti.embedded(name)],
                                    list(h.ASSUMPTIONS) + [cti.embedded(c["assume"]) for c in contracts])
    rows = cti.property_rows(events, LH_PROOF_KIND, (name, cti.embedded(name)))
    status, reason = cti.native_status(rows)
    verdict = "error" if problems else LH_VERDICTS.get(status, "error")
    trace = next((e for e in events if e.get("event") == "lh_trace"), None)
    return {"run_id": call["run_id"], "script_sha256": manifest["script_sha256"], "verdict": verdict,
            "candidate_id": helper["candidate_id"], "assume": name, "expression": helper["expression"],
            "contracts_used": [contract_key(c) for c in contracts], "gate_phase": str(Path(inputs["gate_phase"]).resolve()),
            "gate_run_id": gate["run_id"], "sst_phase": gate["sst_phase"], "consumer_phase": gate["consumer_phase"],
            "request_sha256": gate["request_sha256"], "response_sha256": gate["response_sha256"],
            "problems": problems, "native_events": rows, "native_problem": reason,
            "trace": trace if verdict == "local_refuted" else None, "limits": phase_budget(job, "hproof"),
            "meaning": "local_refuted: the helper is false in this consumer; it is dropped and is never an "
                       "original-target bug. proved_local: valid in this consumer under exactly contracts_used."}


def local_proof(job, workspace, gate_dir, candidate_id):
    """One independent local proof of one gate-blocked helper (no target, no peer helper)."""
    boundary = boundary_of(job)
    inputs = {"gate_phase": str(Path(gate_dir).resolve()), "candidate_id": candidate_id}
    _, contracts, helper = local_proof_inputs(job, workspace, inputs)   # refuse before any call
    directory, _, call = run_phase(job, "hproof", local_proof_script(job, boundary, contracts, helper),
                                   "consumer_local_helper_proof", workspace, {HPROOF_INPUT: json_bytes(inputs)})
    record = {"phase": "hproof", "call": call, "boundary": boundary.key, "case_id": job_record(job)["case_id"],
              "gate_phase": inputs["gate_phase"], "candidate_id": candidate_id}
    try:
        record.update(usable=True, **local_proof_evidence(job, directory, workspace, call))
    except (OSError, ValueError, KeyError) as exc:
        record.update(usable=False, verdict="error", problems=[str(exc)])
    write_new(directory / "record.json", json_bytes(record))
    return directory, record


def revalidate_local_proof(job, workspace, phase_dir):
    record = json.loads((Path(phase_dir) / "record.json").read_bytes())
    if record.get("phase") != "hproof" or record.get("usable") is not True:
        raise Refused(f"{phase_dir} is not a usable local helper proof")
    evidence = local_proof_evidence(job, phase_dir, workspace, record.get("call"))
    if (record.get("verdict"), record.get("run_id")) != (evidence["verdict"], evidence["run_id"]):
        raise Refused(f"{phase_dir} record claims differ from its retained run")
    return evidence


def load_local(job, workspace, proof_dirs, contracts):
    """Proved local helpers a consumer importing `contracts` may assume; refused (fail closed) otherwise.

    Each proof is re-derived from its retained run back through its gate, admission, request, SST
    and driving consumer of this same job/cut/source; every C its proof assumed must be imported
    here with the identical record (name, expression, shape, provider run and script).
    """
    imported = [contract_key(c) for c in contracts]
    local, names = [], set()
    for proof_dir in proof_dirs:
        proof = revalidate_local_proof(job, workspace, proof_dir)
        if proof["verdict"] != "proved_local":
            raise Refused(f"{proof_dir} is {proof['verdict']}, not a proved local helper")
        missing = [c["name"] for c in proof["contracts_used"] if c not in imported]
        if missing:
            raise Refused(f"local helper {proof['candidate_id']} depends on certified contracts this consumer no "
                          f"longer imports identically: {missing}")
        if proof["assume"] in names:
            raise Refused(f"Duplicate local helper {proof['assume']}")
        names.add(proof["assume"])
        local.append({"kind": LOCAL_KIND, "candidate_id": proof["candidate_id"], "assume": proof["assume"],
                      "expression": proof["expression"], "proof_phase": str(Path(proof_dir).resolve()),
                      "proof_run_id": proof["run_id"], "proof_script_sha256": proof["script_sha256"],
                      "gate_phase": proof["gate_phase"], "gate_run_id": proof["gate_run_id"],
                      "sst_phase": proof["sst_phase"], "consumer_phase": proof["consumer_phase"],
                      "request_sha256": proof["request_sha256"], "response_sha256": proof["response_sha256"],
                      "contracts_used": proof["contracts_used"]})
    return local


# --- suite preparation (no native call) ---------------------------------------

def b0_command(job, workspace):
    return ["env", "PYTHONPATH=src", "python3", "-m", "civ.experiments",
            "--case", str(Path(job) / "prepared" / "case.json"), "--arm", "B0",
            "--workspace-root", str(workspace)]


def prepare_suite(cill_exp, root, workspace, boundary_key="decode"):
    """One fresh job per shortlisted case and a plan of the common B0 calls."""
    root = Path(root)
    if root.exists():
        raise Refused(f"Refusing to reuse {root}")
    root.mkdir(parents=True)
    suite, boundary = suite_manifest(), h.BOUNDARIES[boundary_key]
    plan = {"suite_id": suite["suite_id"], "settings": suite["settings"], "boundary": {
        "key": boundary.key, "instance": boundary.instance, "module": boundary.module,
        "outputs": len(boundary.outputs), "output_bits": boundary.output_bits,
        "inputs": [p.name for p in boundary.inputs], "state_bits": boundary.state_bits,
        "parameters": dict(boundary.parameters),
        "cut_implementation": "one stopat per output port path"}, "cases": [],
        "note": "Commands are not run here. B0 uses the shared executor unchanged; add "
                "--accounting-dir DIR --execution-class CLASS to record task timing."}
    for entry in suite["cases"]:
        job = root / entry["case_id"]
        record = start(cill_exp, entry["case_id"], job, boundary_key)
        plan["cases"].append({
            "case_id": entry["case_id"], "job": str(job), "b0_command": b0_command(job, workspace),
            "original_assertions": len(suite["original_targets"]),
            "original_assumptions": suite["original_assumption_count"],
            "source_check": record["source_check"], "metadata": entry,
        })
    write_new(root / "suite-plan.json", json_bytes(plan))
    return plan


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("start", "prepare-suite", "consumer", "provider", "replay", "blocking", "verify-modular"):
        sub = commands.add_parser(name)
        sub.add_argument("--workspace-root")
        if name in ("start", "prepare-suite"):
            sub.add_argument("--serv-cill-exp", required=True)
            sub.add_argument("--boundary", choices=sorted(h.BOUNDARIES), default="decode")
        if name == "start":
            sub.add_argument("--case", required=True)
            sub.add_argument("--job", type=Path)
            sub.add_argument("--local-helper-objective", choices=[o for o in hreq.HELPER_OBJECTIVES
                                                                  if o != hreq.DEFAULT_OBJECTIVE],
                             help="existing helper objective carried by this job's consumer-local (M1) H "
                                  "requests (default: unchanged requests)")
            sub.add_argument("--driving-property", choices=DRIVING_ORDER,
                             help="pin the one original target that may drive learning on this job "
                                  "(default: RD before PC); both targets are still checked everywhere")
            sub.add_argument("--engine-jobs", type=int, choices=JOB_ENGINE_WIDTHS,
                             help="opt-in: run every native phase of this job at this engine width "
                                  "(default: the fixed per-phase widths)")
        if name == "prepare-suite":
            sub.add_argument("--root", type=Path, required=True)
        if name in ("consumer", "provider", "replay", "blocking", "verify-modular"):
            sub.add_argument("--job", type=Path, required=True)
        if name == "verify-modular":
            sub.add_argument("--cert", type=Path, required=True, help="modular_q_eq_h certificate JSON")
        if name == "consumer":
            sub.add_argument("--certified", type=Path, action="append", default=[],
                             help="provider phase directory of this job (repeatable)")
            sub.add_argument("--require-gate", action="store_true",
                             help="production import: every provider phase must be bound to a revalidated gate")
            sub.add_argument("--goal-run-dir", help="Q=H: the runtime's global flow directory")
            sub.add_argument("--goal-candidate", help="Q=H: the global helper's candidate id")
            sub.add_argument("--goal-key", help="Q=H: the global helper's helper_key")
        if name == "provider":
            sub.add_argument("--contracts", type=Path, help="diagnostic: prove this file as is")
            sub.add_argument("--gate", type=Path, help="blocking phase: prove only its eligible subset")
        if name == "replay":
            sub.add_argument("--consumer", type=Path, required=True, help="consumer phase directory")
            sub.add_argument("--target", required=True, help="rd, pc or the consumer's Q=H goal name")
        if name == "blocking":
            sub.add_argument("--consumer", type=Path, required=True, help="consumer phase with the driving CEX")
            sub.add_argument("--replay", type=Path, required=True, help="its spurious connected replay")
            sub.add_argument("--contracts", type=Path, required=True, help="admitted bridge contracts file")
    args = parser.parse_args(argv)
    try:
        workspace = (Path(args.workspace_root).resolve() if args.workspace_root
                     else runner.find_workspace(SUITE / "manifest.json"))
        if args.command == "start":
            job = args.job or workspace / "artifacts" / "serv-hierarchy" / f"{args.case}-{uuid4().hex[:12]}"
            output = {"job": str(job), **start(args.serv_cill_exp, args.case, job, args.boundary,
                                               args.driving_property, args.local_helper_objective,
                                               **({"engine_jobs": args.engine_jobs}
                                                  if args.engine_jobs is not None else {}))}
        elif args.command == "prepare-suite":
            output = prepare_suite(args.serv_cill_exp, args.root, workspace, args.boundary)
        elif args.command == "consumer":
            parts = (args.goal_run_dir, args.goal_candidate, args.goal_key)
            if any(parts) and not all(parts):
                raise Refused("Give all of --goal-run-dir, --goal-candidate and --goal-key, or none")
            binding = ({"global_run_dir": args.goal_run_dir, "candidate_id": args.goal_candidate,
                        "helper_key": args.goal_key} if all(parts) else None)
            directory, record = consumer(args.job, workspace, args.certified, args.require_gate, binding)
            output = {"phase_dir": str(directory), "usable": record["usable"],
                      "cut_valid": record["cut_valid"], "gate_required": bool(record.get("gate_required")),
                      "targets": {k: v["verdict"] for k, v in record["targets"].items()},
                      "problems": record["problems"], "call": record["call"]}
            if binding is not None:
                output["goal"] = record.get("goal", {}).get("name")
        elif args.command == "verify-modular":
            identity = verify_modular(args.job, workspace, json.loads(args.cert.read_bytes()))
            output = {"verified": True, "helper_key": digest(json_bytes(identity)),
                      "candidate_id": identity.get("candidate_id")}
        elif args.command == "provider":
            directory, record = provider(args.job, workspace, args.contracts, args.gate)
            output = {"phase_dir": str(directory), "usable": record["usable"],
                      "contracts": {c["name"]: c["verdict"] for c in record["contracts"]},
                      "gate": record.get("gate"), "problems": record["problems"], "call": record["call"]}
        elif args.command == "blocking":
            directory, record = blocking(args.job, workspace, args.consumer, args.replay, args.contracts)
            output = {"phase_dir": str(directory), "usable": record["usable"], "target": record.get("target"),
                      "baseline": record.get("baseline"), "eligible": record["eligible"],
                      "candidates": {k: v["verdict"] for k, v in (record.get("candidates") or {}).items()},
                      "joint": record.get("joint"), "problems": record["problems"], "call": record["call"]}
        else:
            directory, record = replay(args.job, workspace, args.consumer, args.target)
            output = {"phase_dir": str(directory), "verdict": record["verdict"],
                      "unresolved_terms": len(record["unresolved_terms"]),
                      "problems": record["problems"], "call": record["call"]}
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"SERV hierarchy stopped: {exc}\n")
    print(json.dumps(output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
