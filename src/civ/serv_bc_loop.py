"""Bounded SERV BC (contract CEGAR) sequencer over existing phases. Plumbing only.

One existing serv_hierarchy job (one case). Each round (serv-blocking-api.md):

  consumer (all same-job gate-bound certified C) -> connected replay of each
  abstract CEX -> request --blocking-gate from the driving target (stop: the operator
  runs the measured tool-free model) -> response admission -> native `blocking`
  gate -> `provider(gate_dir=...)` on the gate's own eligible subset -> next
  round retries RD and PC under every certified C (`require_gate=True`) ->
  `revalidate_progress` for the preceding round.

Every verdict is re-derived on every step: consumers, replays, gates
(`revalidate_blocking`), providers (`provider_evidence` + `gate_binding`),
imports (`load_certified(require_gate=True)`) and progress
(`revalidate_progress`). `loop.json` only indexes which phase directories belong
to which round, plus timestamps; its gate summary and progress copies are
compared with the re-derivation and refused on any difference.

The gate, gate-bound provider/import and progress APIs belong to the runtime.
`NativeOps` reaches them only through `needs`, which fails closed
(`RuntimeUnavailable`) when this tree's runtime lacks the callable or keyword.
There is no production bypass and no loop-built contract subset.

Rules: a C is proved only by its own gate-bound provider phase; certified C from
earlier rounds of the same job are reused through `load_certified`, never
reproved. An unchanged context (same certified set) reuses its consumer and
replays. An `original_violation_witness` replay keeps its native meaning and ends
the loop. P still open after a proved C is normal CEGAR.

Q=H (`init --goal-*`): the same loop with one global helper as the only consumer goal
(native `consumer(goal_binding=...)`); the same interface C grammar, gate, provider and
refinement. A covered replay ends `h_violated_in_original` (H refuted, never a P bug);
a proved goal ends `h_certified_by_decomposition` only after `verify_modular` re-derives
the certificate. Before any Q consumer launch the bound helper is classified read-only:
a consistent but ineligible one ends `unresolved_h_scope` / `unresolved_q_eq_h_ineligible`
(logged, no native call); inconsistent evidence stays a refusal. Both original targets are
untouched here. Without a goal the loop and its state are unchanged.

Forced development Q=H (`init --goal-* --forced-development`, explicit opt-in only): the goal
binding also carries `route: forced_development`, so its direct proof may be pending or proved
(native `helper_goal`); gate, scope, provider, transfer and `verify_modular` are unchanged. A
proved goal ends `h_certified_by_forced_decomposition` (never the natural outcome) and its
certificate keeps the route in its binding. Without the flag nothing changes.
Short-budget trigger control (`init --goal-* --trigger-control-short-h-budget`, opt-in): the
binding carries `route: trigger_control_short_h_budget`; the H must be natively pending under the
labelled shorter direct limit of `serv_global h-proof --proof-seconds N`, every other rule is
natural, and a proved goal ends `h_certified_by_trigger_control_decomposition`. The two flags
are independent and never combined in one loop; neither is evaluation evidence.

M1 (`init --enable-m1`, never with a goal): after the usual connected replays, one rule picks
the next step. H if a target is strictly pending, the one H batch is unused and (C rounds used
>= `h_after_c_rounds` or no C is possible); else C while the shared, never-reset `max_c_rounds`
budget remains. The H batch is SST -> consumer-scope request (stop: measured provider turn with
declared model/effort/session) -> admission -> H gate -> one independent local proof per blocked
helper; proved helpers are assumed by later consumers of this job only. No CTI, no admitted, no
blocking or no proved helper spends the batch and the same round continues with C if possible;
native, source or provenance errors stop or refuse, never rerun. Without M1 nothing changes.

M1 residual depth (`init --enable-m1 --residual-depth k`, opt-in, k in 2..6): exactly one extra paid H batch,
only after the ordinary batch proved at least one helper, its retry consumer (assuming those helpers) left the
same driving target strictly pending, and no C step is possible (where the loop would otherwise finish
`unresolved_h_batches_exhausted` / `unresolved_c_rounds_exhausted`). The residual batch is driven from that retry
consumer: SST at depth k with its local helpers assumed, the request's opt-in residual block and `sst_depth`, the
gate on k - 1 prefix frames, and the unchanged independent local proof under C only (namespace civ_lh2_). Later
consumers assume both batches' proved helpers. Without the setting loop.json, the schedule and every request are
unchanged.

M1 refutation repair (`init --enable-m1 --repair-refuted`, opt-in): at most one extra H batch per loop, only when a
spent batch had every gated candidate refuted by its independent initialized local proof (each with its own native
trace) and no C step remains. The next round reuses the same consumer and the refuted batch's own paid SST/CTI; its
request adds one existing-verdict `local_refuted` prior attempt per refuted candidate carrying that proof's
counterexample values. Admission, the hard gate, the C-only local proof and later retries are unchanged.

M1 helper-batch cap (`init --enable-m1 --residual-depth k --h-batch-cap N`, opt-in, N in 2..6; never with
`--repair-refuted`): while no C step is possible and the pinned driving target is still strictly pending in the
current consumer, keep requesting H batches up to N in total. The first batch is the ordinary one, unchanged. Every
later batch is driven from the current consumer (which assumes every local helper proved so far, possibly none), by
a NEW SST at depth k. An unproductive batch (no CTI, no admitted, no blocking or no proved helper) no longer ends the
loop while batches remain: the next round reuses that consumer and requests the next batch. A later batch whose SST
CTI equals the preceding batch's (identical exported frames over the identical name list) is spent as
`repeated_cti` and ends the loop (`unresolved_h_repeated_cti`), since nothing can progress. Batch 2 after a
productive first batch is bound exactly as the stock residual batch ({depth}, namespace civ_lh2_); any other later
batch n carries {depth, batch: n} (namespace civ_lh<n>_). The wall-clock learning cut-off is not the loop's: the
caller (guarded coordinator) stops dispatching steps at it. Without the setting nothing changes.

Consumer context (`init --consumer-context`, opt-in): pinned in loop.json as `consumer_context: true`
and carried into every C request of the loop (bridge `build_request(consumer_context=True)`: the cut
outputs' retained readers, their source and witness values, as observations only). The C grammar,
admission, gate, provider and transfer are unchanged; H requests are not affected. Without the flag
loop.json and every request are unchanged.

Scope sources (`init --scope-sources`, opt-in): pinned in loop.json as `scope_sources: true` and carried into every
C request of the loop, BC and M1 alike (bridge `build_request(scope_sources=True)`: context.sources also holds the
source of every other module instantiated in the provider proof scope, never the cut-away side, with one neutral
sentence). H requests, the gate, provider proofs, the divergence report, relevance and admission are unchanged.
Without the flag loop.json and every request are unchanged.

Feedback inputs (`init --divergence-feedback-inputs`, needs `--divergence-report`, opt-in): stored as an added
`feedback: true` in the loop's divergence setting. Each divergence call first finds or makes the job's one native
feedback-inputs phase (serv_hierarchy_native.feedback: retained inputs whose value is driven inside the provider
scope by logic fed from cut outputs) and leaves those inputs unpinned in every probe; the report and the request
context list them. Relevance, admission, gate, provider proofs, helper requests, finals and scope sources are
unchanged. Without the flag loop.json, every script and every request are unchanged.

Seed contracts (`init --seed-contracts FILE`, opt-in): contracts certified in another cell (seed_builder), each
whole and unedited, named `seed_<source id>`. Init copies the file into the loop (`seed/seed.json`) and splits it, in
order, into batches of at most the provider's own limit (serv_hierarchy_native MAX_CONTRACTS); before round 1 every batch is proved by the unchanged provider script in this job's own provider scope
(`provider(seed_path=...)`, same limits and engine jobs as any candidate). No witness gate (there is no witness yet):
a seed is admitted only by its own proof here, never by its source. Proved seeds are certified contracts of every
consumer of this loop (imported through `load_certified(require_gate=True, seed_phases=...)`, each with
`origin: seed` and its source cell / id / text sha256); unproved ones are dropped and recorded in
`loop.json` seed.summary. Seeds use no round, no request and no candidate slot: the round limit and the per-round
candidate limit are unchanged. Everything else (consumer, replays, divergence, C rounds, M1 helpers) runs as before.
Without the flag loop.json, every script and every request are unchanged.

Driving property (optional, from the job): a job started with `serv_hierarchy_native start --driving-property
rd|pc` lets only that original target drive learning (`Loop.drivers`): the C round's replayed CEX and the M1 H
batch's strictly pending target. Every consumer still checks both targets, every CEX is still replayed (an
original violation of either target still stops the loop), and the pinned target is never replaced by the other
one: when it has no usable spurious CEX / is not strictly pending, that branch is unavailable. A Q=H loop drives
its own goal. The pin is copied into loop.json (and every finish) and re-checked against the job on load.
"""

import argparse
from datetime import datetime, timezone
import inspect
import json
from pathlib import Path
import re

from . import serv_hierarchy as h
from .generation import digest, json_bytes

SCHEMA = 2
FILE = "loop.json"
TARGETS = ("rd", "pc")
PHASE = re.compile(r"(consumer|replay|blocking|provider|sst|hgate|hproof|diverge)-[0-9a-f]{12}")
DEFAULT_POLICY = {"max_c_rounds": 2, "max_candidates": 3, "shapes": ["hold_v1"]}
# The highest total C budget a loop may be initialized with (the default stays 2). A bounded development
# ceiling only: the loop never resets or extends the configured budget. BC may go up to 10 (long convergence
# diagnostics); an M1 loop keeps its earlier ceiling of 4.
MAX_C_ROUNDS = 10
M1_MAX_C_ROUNDS = 4
# The only shape sets a loop may carry, in canonical order. The last two exist only
# through the explicit `init --enable-capture` and `init --enable-prev`; the default is unchanged. The
# fifth exists only through `init --enable-hist` (Stage V opt-in: prev set plus hist_v1).
SHAPE_SETS = ([], ["hold_v1"], ["hold_v1", "capture_v1"], ["hold_v1", "capture_v1", "prev_v1"],
              ["hold_v1", "capture_v1", "prev_v1", "hist_v1"])
CAPTURE_SHAPES = SHAPE_SETS[2]
PREV_SHAPES = SHAPE_SETS[3]
HIST_SHAPES = SHAPE_SETS[4]
BLOCKED = "blocked"
SPURIOUS, VIOLATION = "spurious_for_this_projection", "original_violation_witness"
H_VIOLATION = "h_violated_in_original"
GOAL_BINDING_KEYS = ("candidate_id", "global_run_dir", "helper_key")
MODULAR_KIND = "modular_q_eq_h"
# Only through `init --forced-development` / `--trigger-control-short-h-budget`: the goal binding
# plus one route (never natural recovery, never an evaluation result) and its own success outcome.
FORCED_ROUTE = "forced_development"
SHORT_H_ROUTE = "trigger_control_short_h_budget"
FORCED_BINDING_KEYS = GOAL_BINDING_KEYS + ("route",)
FORCED_CERTIFIED = "h_certified_by_forced_decomposition"
SHORT_H_CERTIFIED = "h_certified_by_trigger_control_decomposition"
ROUTE_OUTCOMES = {FORCED_ROUTE: FORCED_CERTIFIED, SHORT_H_ROUTE: SHORT_H_CERTIFIED}
ROUTE_NOTES = {FORCED_ROUTE: "forced development route, never natural modular recovery: H is certified by a "
                             "closed modular Q=H proof entered regardless of its direct proof outcome",
               SHORT_H_ROUTE: "short-budget trigger control, never an evaluation result: H was natively pending "
                              "only under a shortened direct-H limit and is certified by a closed modular Q=H proof"}
INELIGIBLE_OUTCOMES = ("unresolved_h_scope", "unresolved_q_eq_h_ineligible")
# M1 (consumer-local helpers), only through `init --enable-m1`: one H batch of <= 2 helpers and
# the single scheduling threshold `h_after_c_rounds`; the C budget stays `policy.max_c_rounds`
# (shared with BC, never reset). Development pilot default: threshold 1.
M1_KEYS = ("h_after_c_rounds", "label", "max_h_batches", "max_helpers")
RESIDUAL_KEY = "residual_depth"          # optional M1 key, only through `--residual-depth`
REPAIR_KEY = "repair_refuted"            # optional M1 key (true), only through `--repair-refuted`
CAP_KEY = "h_batch_cap"                  # optional M1 key, only through `--h-batch-cap` (with --residual-depth)
BATCH_CAPS = tuple(range(2, 7))
REPEATED_CTI = "repeated_cti"            # an extended later batch whose CTI equals the preceding batch's
RESIDUAL_DEPTHS = tuple(range(2, 7))     # serv_cti.SST_DEPTHS
M1_LABELS = ("development_pilot", "matched", "diagnostic")
DEFAULT_M1 = {"max_h_batches": 1, "max_helpers": 2, "h_after_c_rounds": 1, "label": "development_pilot"}
# An attempted but unproductive H batch: the batch is spent; remaining C refinement continues.
H_UNPRODUCTIVE = ("no_usable_cti", "no_admitted_helper", "no_blocking_helper", "no_proved_helper")
H_PRODUCTIVE = "local_helpers_proved"
DECLARED_KEYS = ("effort", "model", "session_id")
# Opt-in divergence report (`init --divergence-report`, Stage X): before each C request, one native call in the
# provider scope locates where the driving spurious witness first becomes impossible for the real module and on
# which cut output(s) (serv_hierarchy_native.divergence); the request carries it as context.divergence. The gate,
# provider and progress are unchanged. `--divergence-admission` (needs the report) additionally admits only
# candidates that reference at least one blamed output (bridge admission, re-derived by the gate). Absent: off.
DIVERGENCE_KEY = "divergence"
SCOPE_SOURCES_KEY = "scope_sources"      # opt-in (`init --scope-sources`); absent means off
DIVERGENCE_ADMISSIONS = ("all", "blamed_output_required", "relevant_output_required")
# `--divergence-relevance` (needs the report) restricts the report to the cut outputs in the targets' cone of
# influence in the cut design (serv_hierarchy_native.relevance, once per job); `--relevance-admission` admits only
# candidates that reference at least one relevant output. Stored as {"admission", "relevance": true}.
# `--divergence-feedback-inputs` (needs the report) leaves the retained inputs that are driven inside the provider scope
# unpinned in every probe (serv_hierarchy_native.feedback, once per job); stored as an added "feedback": true.
FEEDBACK_SETTING = "feedback"
# Opt-in seed contracts (`init --seed-contracts`); absent means off.
SEED_KEY = "seed"
SEED_SCHEMA = "serv_bc_loop_seed/1"
SEED_FILE_KEYS = ("contracts", "schema", "source_boundary", "source_case", "source_cell")
SEED_CONTRACT_KEYS = ("expression", "name", "source_id", "source_round", "text_sha256")
SEED_BATCH = 3                           # serv_hierarchy_native.MAX_CONTRACTS (one provider phase per batch)
MAX_SEEDS = 60
# Bridge `convert` statuses -> loop outcomes (the bridge's names are not changed).
RESPONSE_STOPS = {"no_candidate": "unresolved_model_no_candidate",
                  "none_admitted": "unresolved_no_admitted_candidate",
                  "inadmissible": "unresolved_no_admitted_candidate"}


class LoopRefused(ValueError):
    pass


class RuntimeUnavailable(RuntimeError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def check_policy(policy):
    if not isinstance(policy, dict) or set(policy) != set(DEFAULT_POLICY):
        raise LoopRefused("Policy keys differ from the loop's fixed policy")
    if not (1 <= policy["max_c_rounds"] <= MAX_C_ROUNDS and 1 <= policy["max_candidates"] <= 3
            and policy["shapes"] in SHAPE_SETS):
        raise LoopRefused(f"C rounds 1..{MAX_C_ROUNDS}, candidates 1..3, shapes [], [hold_v1], "
                          "[hold_v1, capture_v1] or [hold_v1, capture_v1, prev_v1]")
    return policy


def check_goal(goal):
    """A Q=H goal binding is exactly {global_run_dir, candidate_id, helper_key}, all nonempty text.

    A forced development or short-budget trigger control binding also carries exactly its `route`.
    """
    if isinstance(goal, dict) and tuple(sorted(goal)) == FORCED_BINDING_KEYS:
        if goal["route"] not in ROUTE_OUTCOMES:
            raise LoopRefused(f"A goal route is one of {sorted(ROUTE_OUTCOMES)}")
        check_goal({k: goal[k] for k in GOAL_BINDING_KEYS})
        return goal
    if (not isinstance(goal, dict) or tuple(sorted(goal)) != GOAL_BINDING_KEYS
            or not all(isinstance(v, str) and v.strip() for v in goal.values())):
        raise LoopRefused(f"A goal binding is exactly {list(GOAL_BINDING_KEYS)} with nonempty text values")
    return goal


def check_m1(m1, policy):
    """The explicit M1 schedule: one batch, <= 2 helpers, threshold within the shared C budget."""
    if not isinstance(m1, dict) or tuple(sorted(set(m1) - {RESIDUAL_KEY, REPAIR_KEY, CAP_KEY})) != M1_KEYS:
        raise LoopRefused(f"An M1 configuration is exactly {list(M1_KEYS)} (plus optional {RESIDUAL_KEY}, "
                          f"{REPAIR_KEY}, {CAP_KEY})")
    if CAP_KEY in m1 and (type(m1[CAP_KEY]) is not int or m1[CAP_KEY] not in BATCH_CAPS
                          or RESIDUAL_KEY not in m1 or REPAIR_KEY in m1):
        raise LoopRefused(f"M1 {CAP_KEY} is a batch count in {BATCH_CAPS[0]}..{BATCH_CAPS[-1]}, needs "
                          f"{RESIDUAL_KEY} (the later batches' SST depth) and excludes {REPAIR_KEY}")
    if REPAIR_KEY in m1 and m1[REPAIR_KEY] is not True:
        raise LoopRefused(f"M1 {REPAIR_KEY} is exactly true when present")
    if RESIDUAL_KEY in m1 and (type(m1[RESIDUAL_KEY]) is not int or m1[RESIDUAL_KEY] not in RESIDUAL_DEPTHS):
        raise LoopRefused(f"M1 {RESIDUAL_KEY} is an SST depth in {RESIDUAL_DEPTHS[0]}..{RESIDUAL_DEPTHS[-1]}")
    if policy["max_c_rounds"] > M1_MAX_C_ROUNDS:
        raise LoopRefused(f"An M1 loop has at most {M1_MAX_C_ROUNDS} C rounds")
    t = m1["h_after_c_rounds"]
    if (m1["max_h_batches"] != 1 or m1["max_helpers"] not in (1, 2) or type(t) is not int
            or not 0 <= t <= policy["max_c_rounds"] or m1["label"] not in M1_LABELS):
        raise LoopRefused(f"M1: one H batch, 1..2 helpers, 0 <= h_after_c_rounds <= max_c_rounds, "
                          f"label in {list(M1_LABELS)}")
    return m1


def check_declared(declared):
    if (not isinstance(declared, dict) or tuple(sorted(declared)) != DECLARED_KEYS
            or not all(isinstance(v, str) and v.strip() for v in declared.values())):
        raise LoopRefused(f"A helper response needs its declared provider turn {list(DECLARED_KEYS)}")
    return declared


GOAL_QUERY_KEY = "goal_query_seconds"   # opt-in loop pin: the first Q=H consumer's native limit
QUERY_SECONDS_KEY = "prove_seconds"      # the consumer record's own copy (serv_hierarchy_native)
GOAL_QUERY_SECONDS = (61, 300)


def check_divergence(divergence):
    """The opt-in divergence setting: {admission} with all / blamed_output_required, or {admission, relevance:
    true} with all / relevant_output_required; either may also carry `feedback: true` (feedback-inputs variant)."""
    base = dict(divergence) if isinstance(divergence, dict) else None
    ok = base is not None and base.pop(FEEDBACK_SETTING, True) is True and (
        (set(base) == {"admission"} and base["admission"] in DIVERGENCE_ADMISSIONS[:2])
        or (set(base) == {"admission", "relevance"} and base["relevance"] is True
            and base["admission"] in ("all", "relevant_output_required")))
    if not ok:
        raise LoopRefused("A divergence setting is {admission: all|blamed_output_required} or {admission: "
                          "all|relevant_output_required, relevance: true}, optionally with feedback: true")
    return divergence


def check_seed_file(data, policy, boundary):
    """A seed file (seed_builder): exactly SEED_FILE_KEYS; 1..MAX_SEEDS contracts, each exactly SEED_CONTRACT_KEYS
    (+ optional shape from this loop's shape set), named seed_<source_id>, text_sha256 = sha256(expression)."""
    if not isinstance(data, dict) or tuple(sorted(data)) != SEED_FILE_KEYS or data["schema"] != SEED_SCHEMA:
        raise LoopRefused(f"A seed file is exactly {list(SEED_FILE_KEYS)} with schema {SEED_SCHEMA}")
    if data["source_boundary"] != boundary:
        raise LoopRefused(f"Seed contracts of boundary {data['source_boundary']!r} cannot seed a {boundary!r} loop")
    if not all(isinstance(data[k], str) and data[k].strip() for k in ("source_cell", "source_case")):
        raise LoopRefused("A seed file names its source cell and case")
    rows = data["contracts"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_SEEDS:
        raise LoopRefused(f"A seed file holds 1..{MAX_SEEDS} contracts")
    for row in rows:
        keys = tuple(sorted(set(row) - {"shape"})) if isinstance(row, dict) else None
        if (keys != SEED_CONTRACT_KEYS or not isinstance(row["source_id"], str) or not row["source_id"]
                or row["name"] != "seed_" + row["source_id"] or type(row["source_round"]) is not int
                or not isinstance(row["expression"], str) or row["text_sha256"] != digest(row["expression"].encode())
                or ("shape" in row and row["shape"] not in policy["shapes"])):
            raise LoopRefused(f"Bad seed contract {row!r}")
    if len({r["name"] for r in rows}) != len(rows):
        raise LoopRefused("Duplicate seed contract names")
    return data


def seed_batches(data, sha256):
    """The seed file split in order into provider batches (serv_hierarchy_native.check_seed shape), as bytes."""
    rows = data["contracts"]
    out = []
    for i in range(0, len(rows), SEED_BATCH):
        part = rows[i:i + SEED_BATCH]
        out.append(json_bytes({
            "contracts": [{"name": r["name"], "expression": r["expression"],
                           **({"shape": r["shape"]} if "shape" in r else {})} for r in part],
            "seed": {"source_cell": data["source_cell"], "seed_sha256": sha256,
                     "entries": [{k: r[k] for k in ("name", "source_id", "source_round", "text_sha256")}
                                 for r in part]}}))
    return out


def check_goal_query_seconds(seconds, goal):
    if goal is None:
        raise LoopRefused("--goal-query-seconds needs a Q=H goal")
    if type(seconds) is not int or not GOAL_QUERY_SECONDS[0] <= seconds <= GOAL_QUERY_SECONDS[1]:
        raise LoopRefused(f"--goal-query-seconds is an integer {GOAL_QUERY_SECONDS[0]}..{GOAL_QUERY_SECONDS[1]}")
    return seconds


def needs(module, name, *keywords):
    """The runtime callable `name` accepting `keywords`, or RuntimeUnavailable (fail closed)."""
    function = getattr(module, name, None)
    owner = getattr(module, "__name__", "runtime")
    if not callable(function):
        raise RuntimeUnavailable(f"{owner}.{name} is absent; the reviewed runtime is not integrated")
    missing = [k for k in keywords if k not in inspect.signature(function).parameters]
    if missing:
        raise RuntimeUnavailable(f"{owner}.{name} lacks {missing}; the reviewed runtime is not integrated")
    return function


def record_of(phase):
    return json.loads((Path(phase) / "record.json").read_bytes())


def resolved(path):
    return str(Path(path).resolve())


class NativeOps:
    """Production mapping onto the runtime's native phases and request bridge."""

    def __init__(self, native=None, bridge=None):
        if native is None or bridge is None:
            from . import serv_hierarchy_native, serv_hierarchy_request
            native, bridge = native or serv_hierarchy_native, bridge or serv_hierarchy_request
        self.native, self.bridge = native, bridge

    def check_job(self, job):
        self.native.load_case(job)
        return self.native.job_record(job)

    def consumer(self, job, ws, certified, goal=None, local=None, prove_seconds=None, seed_phases=None):
        if goal is not None and local:
            raise LoopRefused("No M1 local helper inside a Q=H consumer")
        if seed_phases:   # opt-in seed contracts only; without them the calls below are unchanged
            if goal is not None or prove_seconds is not None:
                raise LoopRefused("Seed contracts are only for original-target consumers")
            extra = {"local_proofs": local} if local else {}
            return needs(self.native, "consumer", "require_gate", "seed_phases", *extra)(
                job, ws, certified, require_gate=True, seed_phases=list(seed_phases), **extra)
        if prove_seconds is not None:   # opt-in first Q=H query limit only
            if goal is None or certified:
                raise LoopRefused("A first-query limit is only for the first Q=H consumer (no certified C)")
            return needs(self.native, "consumer", "require_gate", "goal_binding", "prove_seconds")(
                job, ws, certified, require_gate=True, goal_binding=goal, prove_seconds=prove_seconds)
        if local:
            return needs(self.native, "consumer", "require_gate", "local_proofs")(
                job, ws, certified, require_gate=True, local_proofs=local)
        if goal is None:
            return needs(self.native, "consumer", "require_gate")(job, ws, certified, require_gate=True)
        return needs(self.native, "consumer", "require_gate", "goal_binding")(
            job, ws, certified, require_gate=True, goal_binding=goal)

    # M1 consumer-local helper phases (native, runtime-shared primitives underneath) -------------
    def strictly_pending(self, row):
        return needs(self.native, "strictly_pending")(row)

    def helper_sst(self, job, ws, consumer, target, depth=None, batch=None):
        if depth is None:
            return needs(self.native, "helper_sst")(job, ws, consumer, target)
        if batch is not None:   # opt-in extended batch only (M1 h_batch_cap)
            return needs(self.native, "helper_sst", "depth", "batch")(job, ws, consumer, target, depth=depth,
                                                                       batch=batch)
        return needs(self.native, "helper_sst", "depth")(job, ws, consumer, target, depth=depth)

    def revalidate_sst(self, job, ws, phase):
        return needs(self.native, "revalidate_sst")(job, ws, phase)

    def helper_request(self, job, ws, sst, repair_of=None):
        if repair_of is None:
            return needs(self.native, "helper_request")(job, ws, sst)
        return needs(self.native, "helper_request", "repair_of")(job, ws, sst, repair_of=repair_of)

    def helper_admission(self, job, ws, inputs):
        return needs(self.native, "helper_admission")(job, ws, inputs)

    def helper_gate(self, job, ws, sst, request, response, artifacts, declared, repair_of=None):
        if repair_of is None:
            return needs(self.native, "helper_gate")(job, ws, sst, request, response, artifacts, declared)
        return needs(self.native, "helper_gate", "repair_of")(job, ws, sst, request, response, artifacts, declared,
                                                              repair_of=repair_of)

    def revalidate_helper_gate(self, job, ws, phase):
        return needs(self.native, "revalidate_helper_gate")(job, ws, phase)

    def local_proof(self, job, ws, gate, candidate_id):
        return needs(self.native, "local_proof")(job, ws, gate, candidate_id)

    def revalidate_local_proof(self, job, ws, phase):
        return needs(self.native, "revalidate_local_proof")(job, ws, phase)

    def verify_modular(self, job, ws, cert):
        return needs(self.native, "verify_modular")(job, ws, cert)

    def goal_eligibility(self, job, ws, goal):
        """Read-only: None for a natural Q=H goal, {outcome, reason} for a consistent ineligible one.

        Inconsistent metadata, source or context is not an outcome: `helper_goal` raises and the
        refusal propagates with its reason. Nothing is launched either way.
        """
        check = needs(self.native, "helper_goal")
        ineligible = getattr(self.native, "GoalIneligible", None)
        if not isinstance(ineligible, type):
            raise RuntimeUnavailable("native.GoalIneligible is absent; the reviewed runtime is not integrated")
        try:
            check(job, ws, goal)
        except ineligible as exc:
            return {"outcome": exc.outcome, "reason": str(exc)}
        return None

    def revalidate_consumer(self, job, phase, ws):
        return self.native.revalidate_consumer(job, phase, ws)

    def replay(self, job, ws, consumer, choice):
        return self.native.replay(job, ws, consumer, choice)

    def revalidate_replay(self, job, phase, ws):
        return self.native.revalidate_replay(job, phase, ws)

    def request(self, job, consumer, replay, feedback, max_candidates, shapes, consumer_context=False,
                divergence=None, divergence_admission=None, scope_sources=False):
        extra = {}
        if consumer_context:
            extra["consumer_context"] = True
        if scope_sources:   # opt-in only; without it the call below is unchanged
            extra["scope_sources"] = True
        if divergence is not None:   # opt-in only; without it the call below is unchanged
            extra.update(divergence=divergence, divergence_admission=divergence_admission)
        if extra:
            build = needs(self.bridge, "build_request", "gate", *extra)
            return build(job, consumer, replay, (), feedback, max_candidates, shapes, gate=True, **extra).payload
        build = needs(self.bridge, "build_request", "gate")
        return build(job, consumer, replay, (), feedback, max_candidates, shapes, gate=True).payload

    def divergence(self, job, ws, consumer, replay, relevance=False, feedback=False):
        extra = {}
        if relevance:   # opt-in only; without it the call below is unchanged
            extra["relevance"] = True
        if feedback:    # opt-in only (feedback-inputs variant)
            extra["feedback"] = True
        if extra:
            return needs(self.native, "divergence", *extra)(job, ws, consumer, replay, **extra)
        return needs(self.native, "divergence")(job, ws, consumer, replay)

    def revalidate_divergence(self, job, phase, ws):
        return needs(self.native, "revalidate_divergence")(job, phase, ws)

    def divergence_mentions(self, job, contracts, blamed):
        return needs(self.native, "divergence_mentions")(self.native.boundary_of(job), contracts, blamed)

    def convert(self, request_path, response_path, origin, sha, artifacts=None):
        return self.bridge.convert(request_path, response_path, origin, sha, artifacts)

    def blocking(self, job, ws, consumer, replay, contracts_path):
        return needs(self.native, "blocking")(job, ws, consumer, replay, contracts_path)

    def revalidate_blocking(self, job, phase, ws):
        return needs(self.native, "revalidate_blocking")(job, phase, ws)

    def provider(self, job, ws, gate_dir):
        return needs(self.native, "provider", "gate_dir")(job, ws, gate_dir=gate_dir)

    def provider_proof(self, job, phase, ws):
        """Re-derived proved C of a provider phase plus its revalidated gate binding (refused if unbound)."""
        binding = needs(self.native, "gate_binding")
        record = record_of(phase)
        evidence = self.native.provider_evidence(job, phase, ws, record.get("call"))
        if record.get("certified") != evidence["proved"]:
            raise LoopRefused(f"{phase} record claims differ from its retained run")
        return {"run_id": evidence["run_id"], "proved": evidence["proved"],
                "gate": binding(job, phase, ws, evidence)}

    def certified(self, job, phases, ws, seed_phases=None):
        if seed_phases:   # opt-in seed contracts only
            load = needs(self.native, "load_certified", "require_gate", "seed_phases")
            return load(job, phases, self.native.boundary_of(job), ws, require_gate=True,
                        seed_phases=list(seed_phases))
        load = needs(self.native, "load_certified", "require_gate")
        return load(job, phases, self.native.boundary_of(job), ws, require_gate=True)

    def seed_provider(self, job, ws, seed_path):
        return needs(self.native, "provider", "seed_path")(job, ws, seed_path=seed_path)

    def seed_proof(self, job, phase, ws):
        """Re-derived verdicts of a seed provider phase plus its re-derived seed binding."""
        binding = needs(self.native, "seed_binding")
        record = record_of(phase)
        evidence = self.native.provider_evidence(job, phase, ws, record.get("call"))
        if record.get("certified") != evidence["proved"]:
            raise LoopRefused(f"{phase} record claims differ from its retained run")
        return {"run_id": evidence["run_id"], "proved": evidence["proved"],
                "verdicts": {c["name"]: c.get("verdict") for c in evidence["contracts"]},
                "seed": binding(job, phase, ws, evidence)}

    def progress(self, job, blocking, retry_consumer, ws):
        return needs(self.native, "revalidate_progress")(job, blocking, retry_consumer, ws)


class Loop:
    def __init__(self, directory, ops=None, workspace_root=None):
        self.dir = Path(directory)
        if not self.dir.is_absolute():
            raise LoopRefused("Use an absolute loop directory")
        self.ops = ops or NativeOps()
        self.ws = workspace_root
        self.data = None

    # index --------------------------------------------------------------------
    def init(self, job, goal=None, m1=None, consumer_context=False, goal_query_seconds=None, divergence=None,
             scope_sources=False, seed_contracts=None, **overrides):
        job = Path(job)
        if not job.is_absolute():
            raise LoopRefused("Use an absolute job directory")
        if type(consumer_context) is not bool:
            raise LoopRefused("consumer_context is true or false")
        if type(scope_sources) is not bool:
            raise LoopRefused("scope_sources is true or false")
        if goal is not None and m1 is not None:
            raise LoopRefused("No M1 local helpers inside a Q=H/M2 loop: give either a goal or --enable-m1")
        record = self.ops.check_job(job)
        h.driving_order(record)                    # a malformed job pin refuses before anything is created
        policy = check_policy(dict(DEFAULT_POLICY, **overrides))
        if goal is not None:
            check_goal(goal)
        if m1 is not None:
            check_m1(m1, policy)
        if goal_query_seconds is not None:
            check_goal_query_seconds(goal_query_seconds, goal)
        if divergence is not None:
            check_divergence(divergence)
        seed = None
        if seed_contracts is not None:   # opt-in; read and checked before anything is created
            if goal is not None:
                raise LoopRefused("Seed contracts are only for original-target loops (no Q=H goal)")
            seed = Path(seed_contracts).read_bytes()
            check_seed_file(json.loads(seed), policy, record.get("boundary"))
        self.dir.mkdir(parents=True, exist_ok=False)
        self.data = {"schema": SCHEMA, "loop": "serv_bc_loop", "job": str(job), "policy": policy,
                     "case_id": record.get("case_id"), "boundary": record.get("boundary"),
                     "created_utc": now(), "rounds": [], "log": []}
        if goal is not None:   # absent for the original targets: the default state is unchanged
            self.data["goal_binding"] = dict(goal)
        if m1 is not None:     # absent without --enable-m1: the default state is unchanged
            self.data["m1"] = dict(m1)
        if consumer_context:   # absent without --consumer-context: the default state is unchanged
            self.data["consumer_context"] = True
        if goal_query_seconds is not None:   # absent without --goal-query-seconds: the default state is unchanged
            self.data[GOAL_QUERY_KEY] = goal_query_seconds
        if divergence is not None:   # absent without --divergence-report: the default state is unchanged
            self.data[DIVERGENCE_KEY] = dict(divergence)
        if scope_sources:   # absent without --scope-sources: the default state is unchanged
            self.data[SCOPE_SOURCES_KEY] = True
        if seed is not None:   # absent without --seed-contracts: the default state is unchanged
            data, sha = json.loads(seed), digest(seed)
            (self.dir / "seed").mkdir()
            copy = self.dir / "seed" / "seed.json"
            with copy.open("xb") as stream:
                stream.write(seed)
            batches = []
            for i, payload in enumerate(seed_batches(data, sha), 1):
                path = self.dir / "seed" / f"batch-{i}.json"
                with path.open("xb") as stream:
                    stream.write(payload)
                batches.append({"path": str(path), "sha256": digest(payload)})
            self.data[SEED_KEY] = {"file": str(copy), "sha256": sha, "origin_path": str(Path(seed_contracts)),
                                   "source_cell": data["source_cell"], "source_case": data["source_case"],
                                   "contracts": len(data["contracts"]), "batches": batches, "providers": []}
        for key in (h.DRIVING_PROPERTY, h.LOCAL_HELPER_OBJECTIVE):   # job metadata as evidence; absent: unchanged
            if record.get(key) is not None:
                self.data[key] = record[key]
        self.save()
        return self.data

    def load(self):
        self.data = json.loads((self.dir / FILE).read_bytes())
        if self.data.get("schema") != SCHEMA or self.data.get("loop") != "serv_bc_loop":
            raise LoopRefused("Not a SERV BC loop directory of this schema")
        check_policy(self.data["policy"])
        if "goal_binding" in self.data:
            check_goal(self.data["goal_binding"])
        if "m1" in self.data:
            if "goal_binding" in self.data:
                raise LoopRefused("No M1 local helpers inside a Q=H/M2 loop")
            check_m1(self.data["m1"], self.data["policy"])
        if "consumer_context" in self.data and self.data["consumer_context"] is not True:
            raise LoopRefused("A pinned consumer_context is exactly true (absent means off)")
        if GOAL_QUERY_KEY in self.data:
            check_goal_query_seconds(self.data[GOAL_QUERY_KEY], self.data.get("goal_binding"))
        if DIVERGENCE_KEY in self.data:
            check_divergence(self.data[DIVERGENCE_KEY])
        if SCOPE_SOURCES_KEY in self.data and self.data[SCOPE_SOURCES_KEY] is not True:
            raise LoopRefused("A pinned scope_sources is exactly true (absent means off)")
        if SEED_KEY in self.data:
            self.check_seed()
        record = self.ops.check_job(self.job)
        if (record.get("case_id"), record.get("boundary")) != (self.data["case_id"], self.data["boundary"]):
            raise LoopRefused("The job is not the one this loop was created for")
        for key in (h.DRIVING_PROPERTY, h.LOCAL_HELPER_OBJECTIVE):
            if record.get(key) != self.data.get(key):
                raise LoopRefused(f"The job's {key} differs from the one this loop was created with")
        h.driving_order(self.data)
        if len(self.data["rounds"]) > self.round_bound():
            raise LoopRefused("More rounds recorded than the policy allows")
        return self.data

    def first_query_seconds(self, k, certified):
        """The pinned first-Q=H limit for round k's consumer, or None: round 1 of a Q=H loop with no C only."""
        if GOAL_QUERY_KEY not in self.data or k != 0 or certified:
            return None
        return self.data[GOAL_QUERY_KEY]

    def round_bound(self):
        """BC: C rounds + 1. M1: the same total C budget plus its H batch (and each opt-in extra batch), + 1."""
        m = self.data.get("m1")
        extra = (0 if m is None else m[CAP_KEY] if CAP_KEY in m
                 else m["max_h_batches"] + (RESIDUAL_KEY in m) + (REPAIR_KEY in m))
        return self.data["policy"]["max_c_rounds"] + extra + 1

    def save(self):
        tmp = self.dir / (FILE + ".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, sort_keys=True) + "\n")
        tmp.replace(self.dir / FILE)

    @property
    def job(self):
        return Path(self.data["job"])

    def phase(self, path, kind):
        path = Path(path)
        match = PHASE.fullmatch(path.name)
        if path.parent != self.job / "phases" or not match or match.group(1) != kind or not path.is_dir():
            raise LoopRefused(f"{path} is not a {kind} phase of {self.job}")
        return path

    def log(self, kind, **fields):
        self.data["log"].append(dict(fields, kind=kind, time_utc=now()))
        self.save()

    def keep(self, entry, key, value, launch):
        """Store a re-derived value once; later steps must re-derive the same value."""
        if key in entry and entry[key] != value:
            raise LoopRefused(f"Stored {key} differs from its re-derivation; the index is not evidence")
        if launch and key not in entry:
            entry[key] = value
            self.save()

    # routing ----------------------------------------------------------------------
    def finish(self, outcome, **details):
        pin = {h.DRIVING_PROPERTY: self.data[h.DRIVING_PROPERTY]} if h.DRIVING_PROPERTY in self.data else {}
        return {"status": "finished", "outcome": outcome, **details, **pin}

    def drivers(self, names):
        """Goals that may drive learning (a C round's replayed CEX, an M1 H batch), in order.

        A Q=H loop drives exactly its own goal. Otherwise h.driving_order of the loop's pinned job: by default
        RD before PC; a pinned job drives only that target and never borrows the other one. Every goal is still
        consumed, replayed and checked; only the choice of what drives learning is restricted."""
        if "goal_binding" in self.data:
            return list(names)
        return [t for t in h.driving_order(self.data) if t in names]

    def certified_set(self, upto):
        """Provider phases of rounds before `upto` that certified a C, each bound to its own round's gate.
        With seed contracts (opt-in), the seed provider phases that proved a seed come first."""
        phases = list(self.seed_set())
        for entry in self.data["rounds"][:upto]:
            if entry.get("provider"):
                proof = self.proof(entry)
                if proof["proved"]:
                    phases.append(entry["provider"])
        return phases

    def proof(self, entry):
        proof = self.ops.provider_proof(self.job, self.phase(entry["provider"], "provider"), self.ws)
        if (proof["gate"] or {}).get("blocking_phase") != resolved(self.phase(entry["blocking"], "blocking")):
            raise LoopRefused(f"{entry['provider']} is bound to another blocking gate than its round's")
        return proof

    def imports(self, consumer, certified):
        """Provider runs the (revalidated) consumer imported; its providers must be exactly `certified`."""
        contracts = record_of(consumer).get("contracts") or []
        if list(dict.fromkeys(c.get("provider_phase") for c in contracts)) != [resolved(d) for d in certified]:
            raise LoopRefused(f"{consumer} does not import exactly this round's certified providers")
        return [c.get("provider_run_id") for c in contracts]

    def advance(self, launch=True):
        """The next action, re-derived from the phases. With launch=False nothing runs or is written."""
        p, rounds = self.data["policy"], self.data["rounds"]
        if SEED_KEY in self.data:   # opt-in: every seed batch is proved here before round 1
            pending = self.seed_step(launch)
            if pending is not None:
                return pending
        seeded = self.seed_set()
        seeds = {"seed_phases": seeded} if seeded else {}
        for k in range(len(rounds) + 1):
            certified = self.certified_set(k)
            self.ops.certified(self.job, certified, self.ws, **seeds)  # gate- or seed-bound, re-derived
            local = self.local_set(k)                         # M1 only; [] otherwise
            previous = rounds[k - 1] if k else None
            reuse = bool(previous and previous.get("certified") == certified and "consumer" in previous
                         and previous.get("local", []) == local)
            if k == len(rounds) or "consumer" not in rounds[k]:
                if not launch:
                    return {"status": "next", "action": "consumer_reuse" if reuse else "consumer", "round": k + 1}
                binding = self.data.get("goal_binding")
                if binding and not reuse:   # Q=H only: classify before any launch or round entry
                    ineligible = self.ops.goal_eligibility(self.job, self.ws, binding)
                    if ineligible is not None:
                        return self.ineligible(k, ineligible)
                if k == len(rounds):
                    rounds.append({})
                entry = rounds[k]
                if reuse:  # unchanged context: no repeated consumer or replay query
                    entry.update(consumer=previous["consumer"], replays=dict(previous.get("replays", {})),
                                 certified=certified, reused_context=True)
                    if local:   # M1: the reused consumer keeps its validated local-helper set
                        entry["local"] = list(local)
                else:
                    first = self.first_query_seconds(k, certified)
                    directory, _ = self.ops.consumer(self.job, self.ws, certified, **seeds,
                                                     **({"goal": binding} if binding else {}),
                                                     **({"local": local} if local else {}),
                                                     **({"prove_seconds": first} if first is not None else {}))
                    entry.update(consumer=str(directory), replays={}, certified=certified)
                    if local:
                        entry["local"] = local
                self.save()
            entry = rounds[k]
            if entry["certified"] != certified or entry.get("local", []) != local:
                raise LoopRefused(f"Round {k + 1} consumer was run under another certified or local-helper set")
            consumer = self.phase(entry["consumer"], "consumer")
            # the limit belongs to the phase: a reused round-1 consumer keeps the round-1 pin
            first = rounds[0]
            pinned = (self.first_query_seconds(0, first.get("certified")) if entry["consumer"] == first.get("consumer")
                      else None)
            if record_of(consumer).get(QUERY_SECONDS_KEY) != pinned:
                raise LoopRefused(f"Round {k + 1} consumer limit is not the one this loop pins for it")
            evidence = self.ops.revalidate_consumer(self.job, consumer, self.ws)
            imported = self.imports(consumer, certified)
            # Unconditional (also when none are expected): no unclaimed local helper behind a verdict.
            if [x.get("proof_phase") for x in record_of(consumer).get("local_helpers") or []] \
                    != [resolved(d) for d in local]:
                raise LoopRefused(f"{consumer} does not assume exactly this round's local helpers")
            if previous is not None and previous["certified"] != certified:
                self.progress(k - 1, consumer, imported, launch)
            names = self.goals(evidence)
            if not evidence.get("cut_valid"):
                return self.finish("unresolved_consumer_invalid", round=k + 1, problems=evidence.get("problems"))
            targets = {t: evidence["targets"][t]["verdict"] for t in names}
            if all(v == "proved" for v in targets.values()):
                if not evidence.get("usable"):
                    return self.finish("unresolved_proof_not_attributable", round=k + 1, targets=targets)
                if "goal_binding" in self.data:
                    return self.certify(k, consumer, targets, certified)
                if local:
                    return self.finish("proved_under_certified_contracts_and_local_helpers", round=k + 1,
                                       targets=targets, certified=certified, local=local,
                                       note="both original targets proved in the abstract consumer under certified "
                                            "contracts and consumer-local helpers, each independently proved there")
                return self.finish("proved_under_certified_contracts", round=k + 1, targets=targets,
                                   certified=certified)
            replays = {}
            for t in names:
                if targets[t] != "abstract_cex_unresolved" or not evidence["targets"][t].get("trace"):
                    continue
                if t not in entry["replays"]:
                    if not launch:
                        return {"status": "next", "action": f"replay_{t}", "round": k + 1}
                    directory, _ = self.ops.replay(self.job, self.ws, consumer, t)
                    entry["replays"][t] = str(directory)
                    self.save()
                replays[t] = self.ops.revalidate_replay(self.job, self.phase(entry["replays"][t], "replay"),
                                                        self.ws)
                if replays[t]["verdict"] == VIOLATION:
                    return self.finish("original_violation_witness", round=k + 1, target=t,
                                       replay=entry["replays"][t], targets=targets,
                                       note="native connected replay covered an initialized violation of "
                                            "the original target; evidence meaning is preserved")
                if replays[t]["verdict"] == H_VIOLATION and "goal_binding" in self.data:
                    return self.finish(H_VIOLATION, round=k + 1, target=t, replay=entry["replays"][t],
                                       targets=targets,
                                       note="native connected replay covered !(H) on an initialized original "
                                            "trace: the global helper is refuted and dropped; this is never "
                                            "an original-target violation")
            usable = [t for t in self.drivers(names) if t in replays and replays[t]["verdict"] == SPURIOUS]
            if "m1" in self.data:   # the explicit C/H schedule; the default path below is unchanged
                context = {"consumer": evidence, "replay": replays[usable[0]] if usable else None,
                           "imported": imported}
                result = self.m1_round(k, entry, consumer, evidence, targets, usable, replays, context, launch)
                if result is not None:
                    return result
                continue
            if not usable:
                return self.finish("unresolved_no_usable_cex", round=k + 1, targets=targets,
                                   replays={t: r["verdict"] for t, r in replays.items()})
            if k >= p["max_c_rounds"]:
                return self.finish("unresolved_c_rounds_exhausted", round=k + 1, targets=targets)
            context = {"consumer": evidence, "replay": replays[usable[0]], "imported": imported}
            result = self.contract_round(k, entry, usable[0], context, launch)  # RD before PC
            if result is not None:
                return result
        raise LoopRefused("Round bound exceeded")

    # seed contracts (opt-in) ----------------------------------------------------------
    def check_seed(self):
        """The pinned seed file and its batches re-derive from the loop's own copy (refused on any drift)."""
        seed = self.data[SEED_KEY]
        raw = Path(seed["file"]).read_bytes()
        if digest(raw) != seed["sha256"] or Path(seed["file"]).parent != self.dir / "seed":
            raise LoopRefused("The loop's seed file no longer re-derives")
        data = check_seed_file(json.loads(raw), self.data["policy"], self.data["boundary"])
        batches = seed_batches(data, seed["sha256"])
        if ([b["sha256"] for b in seed["batches"]] != [digest(b) for b in batches]
                or any(digest(Path(b["path"]).read_bytes()) != b["sha256"] for b in seed["batches"])
                or len(seed["providers"]) > len(batches) or seed["contracts"] != len(data["contracts"])
                or (seed["source_cell"], seed["source_case"]) != (data["source_cell"], data["source_case"])):
            raise LoopRefused("The loop's seed batches no longer re-derive from its seed file")
        return data

    def seed_proofs(self):
        """[(batch index, phase, proof)] of the launched seed batches, each re-derived and bound to its batch."""
        out = []
        seed = self.data[SEED_KEY]
        for i, phase in enumerate(seed["providers"]):
            batch = json.loads(Path(seed["batches"][i]["path"]).read_bytes())
            proof = self.ops.seed_proof(self.job, self.phase(phase, "provider"), self.ws)
            if proof["seed"] != batch["seed"]:
                raise LoopRefused(f"{phase} is not bound to seed batch {i + 1} of this loop")
            out.append((i, phase, proof))
        return out

    def seed_set(self):
        """Seed provider phases that proved at least one seed ([] without seed contracts)."""
        if SEED_KEY not in self.data:
            return []
        return [phase for _, phase, proof in self.seed_proofs() if proof["proved"]]

    def seed_step(self, launch):
        """Prove every seed batch (one provider phase each, in order), then record admitted / dropped once."""
        seed = self.data[SEED_KEY]
        while len(seed["providers"]) < len(seed["batches"]):
            if not launch:
                return {"status": "next", "action": "seed_provider", "batch": len(seed["providers"]) + 1}
            directory, _ = self.ops.seed_provider(self.job, self.ws, Path(seed["batches"][len(seed["providers"])]["path"]))
            seed["providers"].append(str(directory))
            self.save()
        admitted, dropped = [], []
        for i, phase, proof in self.seed_proofs():
            batch = json.loads(Path(seed["batches"][i]["path"]).read_bytes())
            proved = {c["name"] for c in proof["proved"]}
            for entry in batch["seed"]["entries"]:
                row = dict(entry, batch=i + 1, provider=phase)
                if entry["name"] in proved:
                    admitted.append(row)
                else:
                    dropped.append(dict(row, verdict=proof["verdicts"].get(entry["name"]) or "unsupported"))
        self.keep(seed, "summary", {"admitted": admitted, "dropped": dropped,
                                    "note": "seed contracts proved in this job's own provider scope (no witness "
                                            "gate, no round, no candidate slot); dropped ones were not proved here"},
                  launch)
        return None

    def goals(self, evidence):
        """The consumer goals this loop drives: RD/PC, or exactly its own Q=H goal."""
        binding, goal = self.data.get("goal_binding"), evidence.get("goal")
        if binding is None:
            if goal is not None:
                raise LoopRefused("A consumer of this loop carries a Q=H goal the loop was not created for")
            return TARGETS
        if not isinstance(goal, dict) or goal.get("binding") != binding or goal.get("helper_key") != binding["helper_key"]:
            raise LoopRefused("The consumer was not run for this loop's Q=H goal binding")
        return (goal["name"],)

    # M1 ---------------------------------------------------------------------------------
    def local_set(self, upto):
        """Proof phases of proved local helpers from H batches before round `upto` ([] without M1)."""
        if "m1" not in self.data:
            return []
        phases = []
        for entry in self.data["rounds"][:upto]:
            batch = entry.get("helper") or {}
            proofs = batch.get("proofs") or {}
            # save() writes loop.json with sort_keys, so a reloaded `proofs` dict iterates in candidate-id
            # order, not launch order. The kept gate_summary list (checked against the re-derived gate on
            # every pass) is the launch order, and so the order the retry consumer assumed, in every process.
            order = (batch.get("gate_summary") or {}).get("eligible", list(proofs))
            if set(proofs) - set(order):
                raise LoopRefused(f"H proofs {sorted(set(proofs) - set(order))} are not in their gate's "
                                  "eligible list")
            for proof in [proofs[c] for c in order if c in proofs]:
                record = self.ops.revalidate_local_proof(self.job, self.ws, self.phase(proof, "hproof"))
                if record["verdict"] == "proved_local":
                    phases.append(proof)
        return phases

    def c_used(self, upto):
        """C rounds attempted before round `upto` (each requested a contract batch), out of the shared budget."""
        return sum(1 for entry in self.data["rounds"][:upto] if "request" in entry)

    def h_used(self, upto):
        return sum(1 for entry in self.data["rounds"][:upto] if "helper" in entry)

    def m1_round(self, k, entry, consumer, evidence, targets, usable, replays, context, launch):
        """The single explicit rule: H when a target is strictly pending, the batch is unused and
        (c_used >= h_after_c_rounds or no C is possible); else C while the shared budget remains.
        An unproductive H batch is spent and the same round continues with C if possible."""
        p, m = self.data["policy"], self.data["m1"]
        c_used, h_used = self.c_used(k), self.h_used(k)
        can_c = bool(usable) and c_used < p["max_c_rounds"]
        pending = [t for t in self.drivers(TARGETS) if self.ops.strictly_pending(evidence["targets"][t])]
        can_h = bool(pending) and h_used < m["max_h_batches"]
        repair = None if "helper" in entry or can_c else self.repair_due(k, consumer)
        extended = CAP_KEY in m   # opt-in batch cap: later batches come from more_due, never residual_due
        more = None if "helper" in entry or can_c or not extended else self.more_due(k, pending)
        residual = None if "helper" in entry or can_c or repair or extended else self.residual_due(k, pending)
        if "helper" in entry or (can_h and (c_used >= m["h_after_c_rounds"] or not can_c)) or residual or repair \
                or more:
            target = (entry["helper"]["target"] if "helper" in entry else repair["target"] if repair
                      else more[0] if more else residual or pending[0])
            depth = ((entry["helper"].get("residual") or {}).get("depth") if "helper" in entry
                     else repair["depth"] if repair else m[RESIDUAL_KEY] if residual or more else None)
            batch_no = ((entry["helper"].get("residual") or {}).get("batch") if "helper" in entry
                        else more[1] if more else None)
            outcome = self.helper_round(k, entry, consumer, target, launch, depth, repair,
                                        **({"batch_no": batch_no} if batch_no is not None else {}))
            if isinstance(outcome, dict):
                return outcome                  # awaiting, next action or a fail-closed finish
            if outcome == H_PRODUCTIVE:
                return None                     # next round: the retry consumer with the local helpers
            if not can_c and self.repair_eligible(k, entry["helper"]):
                return None                     # next round: the one opt-in repair batch on this same CTI
            if not can_c and extended and outcome != REPEATED_CTI and self.h_used(k + 1) < m[CAP_KEY]:
                return None                     # opt-in cap: next round reuses this consumer for the next batch
            if not can_c:                       # unproductive and no C left: an explicit unresolved reason
                return self.finish(f"unresolved_h_{outcome}", round=k + 1, targets=targets,
                                   c_rounds_used=c_used, h_batches_used=h_used + 1,
                                   note="the one H batch was attempted and was unproductive; no usable "
                                        "spurious CEX or C budget remains. Never an original-target bug.")
        if can_c:
            return self.contract_round(k, entry, usable[0], context, launch)   # RD before PC
        if usable:
            return self.finish("unresolved_c_rounds_exhausted", round=k + 1, targets=targets,
                               c_rounds_used=c_used, h_batches_used=h_used)
        if pending:
            return self.finish("unresolved_h_batches_exhausted", round=k + 1, targets=targets,
                               c_rounds_used=c_used, h_batches_used=h_used)
        return self.finish("unresolved_no_usable_cex", round=k + 1, targets=targets,
                           replays={t: r["verdict"] for t, r in replays.items()})

    def residual_due(self, k, pending):
        """The opt-in residual batch's target, or None. Exactly once, after a productive ordinary batch whose
        retry consumer (this round's, assuming its proved helpers) left the same driving target strictly pending."""
        m = self.data["m1"]
        if RESIDUAL_KEY not in m or self.h_used(k) != 1 or not self.local_set(k):
            return None
        first = next(e["helper"] for e in self.data["rounds"][:k] if "helper" in e)
        if first.get("outcome") != H_PRODUCTIVE or first["target"] not in pending:
            return None
        return first["target"]

    def more_due(self, k, pending):
        """Opt-in batch cap: (target, batch index or None) of the next later batch, or None.

        Due when at least one batch was taken, fewer than the cap, the pinned driver is strictly pending in this
        round's consumer and the preceding batch was not a repeated CTI. Batch 2 after a productive first batch
        whose retry left the same driver pending is bound exactly as the stock residual batch (index None);
        every other later batch carries its index."""
        m = self.data["m1"]
        used = self.h_used(k)
        if not pending or not 1 <= used < m[CAP_KEY]:
            return None
        batches = [e["helper"] for e in self.data["rounds"][:k] if "helper" in e]
        if batches[-1].get("outcome") == REPEATED_CTI:
            return None
        target = pending[0]
        if used == 1 and batches[0].get("outcome") == H_PRODUCTIVE and batches[0]["target"] == target \
                and self.local_set(k):
            return target, None
        return target, used + 1

    def repeated_cti(self, k, sst):
        """Opt-in batch cap: True when this CTI equals the preceding batch's (same names, same frame values)."""
        earlier = [e["helper"] for e in self.data["rounds"][:k] if "helper" in e and (e["helper"].get("sst"))]
        if not earlier:
            return False
        previous = self.ops.revalidate_sst(self.job, self.ws, self.phase(earlier[-1]["sst"], "sst"))
        return (previous.get("verdict") == "cti" and previous.get("names") == sst.get("names")
                and previous.get("frames") == sst.get("frames"))

    def repair_eligible(self, k, batch):
        """Opt-in repair: this spent batch's proofs were ALL refuted (each with its native trace), the loop has
        not used its one repair batch, and the batch is not itself a repair."""
        if REPAIR_KEY not in self.data["m1"] or batch.get("outcome") != "no_proved_helper" or "repair" in batch:
            return False
        if any("repair" in (e.get("helper") or {}) for e in self.data["rounds"][:k]):
            return False
        proofs = batch.get("proofs") or {}
        if not proofs:
            return False
        for proof in proofs.values():
            record = self.ops.revalidate_local_proof(self.job, self.ws, self.phase(proof, "hproof"))
            if record["verdict"] != "local_refuted" or not record.get("trace"):
                return False
        return True

    def repair_due(self, k, consumer):
        """The repair batch's binding, or None: the previous round's spent batch is repair-eligible and this round
        reuses its consumer (same certified and local context), so the same paid SST/CTI still applies."""
        if not k or REPAIR_KEY not in self.data["m1"]:
            return None
        previous = self.data["rounds"][k - 1]
        batch = previous.get("helper") or {}
        if (not batch or not self.repair_eligible(k - 1, batch)
                or resolved(previous["consumer"]) != resolved(consumer)):
            return None
        order = [c for c in (batch.get("gate_summary") or {}).get("eligible", []) if c in batch["proofs"]]
        return {"target": batch["target"], "depth": (batch.get("residual") or {}).get("depth"),
                "of_round": k, "sst": batch["sst"], "proofs": [batch["proofs"][c] for c in order]}

    def helper_round(self, k, entry, consumer, target, launch, depth=None, repair=None, batch_no=None):
        """One H batch in round k: SST -> request -> response -> gate -> independent local proofs.

        Returns an action/finish dict, H_PRODUCTIVE, or one H_UNPRODUCTIVE reason (batch spent).
        Native, provenance or source problems raise or finish as errors; nothing is rerun.
        """
        if "helper" not in entry:
            if not launch:
                return {"status": "next", "action": "helper_sst", "round": k + 1, "target": target}
            entry["helper"] = {"target": target, "proofs": {}}
            if depth is not None:   # opt-in residual batch only; an ordinary batch is unchanged
                entry["helper"]["residual"] = {"depth": depth}
                if batch_no is not None:   # opt-in extended batch only (M1 h_batch_cap)
                    entry["helper"]["residual"]["batch"] = batch_no
            if repair is not None:  # opt-in repair batch only: the refuted batch's own paid SST, and its proofs
                entry["helper"].update(sst=repair["sst"], repair={"of_round": repair["of_round"],
                                                                  "proofs": list(repair["proofs"])})
            self.save()
        batch = entry["helper"]
        repair_of = (batch.get("repair") or {}).get("proofs")
        bound = None if depth is None else dict({"depth": depth}, **({"batch": batch_no} if batch_no is not None else {}))
        if batch["target"] != target or batch.get("residual") != bound:
            raise LoopRefused(f"Round {k + 1} H batch is bound to another target or depth")
        if "sst" not in batch:
            if not launch:
                return {"status": "next", "action": "helper_sst", "round": k + 1, "target": target}
            directory, _ = self.ops.helper_sst(self.job, self.ws, consumer, target,
                                               **({"depth": depth} if depth is not None else {}),
                                               **({"batch": batch_no} if batch_no is not None else {}))
            batch["sst"] = str(directory)
            self.save()
        sst_dir = self.phase(batch["sst"], "sst")
        sst = self.ops.revalidate_sst(self.job, self.ws, sst_dir)
        if (resolved(sst["consumer_phase"]) != resolved(consumer) or sst["target"] != target
                or sst.get("residual") != batch.get("residual")):
            raise LoopRefused(f"{sst_dir} is not this round's SST of {target}")
        if sst["verdict"] in ("error", "unknown"):
            return self.finish("unresolved_helper_native_error", round=k + 1, stage="sst", sst=batch["sst"],
                               reason=sst.get("reason"), problems=sst.get("problems"),
                               note="a native SST error is not an unproductive H attempt; nothing is rerun")
        if sst["verdict"] != "cti":
            return self.spent(entry, "no_usable_cti", launch)
        if CAP_KEY in self.data["m1"] and self.repeated_cti(k, sst):   # opt-in batch cap only
            return self.spent(entry, REPEATED_CTI, launch)
        if "request" not in batch:
            if not launch:
                return {"status": "next", "action": "helper_request", "round": k + 1}
            payload = self.ops.helper_request(self.job, self.ws, sst_dir,
                                              **({"repair_of": repair_of} if repair_of else {}))
            path = self.dir / "requests" / f"round-{k + 1}-helper.json"
            path.parent.mkdir(exist_ok=True)
            with path.open("xb") as stream:
                stream.write(payload)
            batch["request"] = {"path": str(path), "sha256": digest(payload)}
            self.save()
        request = batch["request"]
        if digest(Path(request["path"]).read_bytes()) != request["sha256"] or \
                digest(self.ops.helper_request(self.job, self.ws, sst_dir,
                                               **({"repair_of": repair_of} if repair_of else {}))) != request["sha256"]:
            raise LoopRefused(f"Round {k + 1} helper request no longer re-derives from its SST")
        if "response" not in batch:
            return {"status": "awaiting_response", "kind": "helper", "round": k + 1,
                    "request_path": request["path"], "request_sha256": request["sha256"], "target": target,
                    "max_helpers": self.data["m1"]["max_helpers"]}
        response = batch["response"]
        inputs = {"sst_phase": str(sst_dir.resolve()), "request": request["path"], "response": response["response"],
                  "artifacts": response["artifacts"], "declared": response["declared"]}
        if repair_of:
            inputs["repair_of"] = list(repair_of)
        admission = self.ops.helper_admission(self.job, self.ws, inputs)   # provenance enforced every time
        admitted = admission["admitted"]
        if len(admitted) > self.data["m1"]["max_helpers"]:
            raise LoopRefused(f"At most {self.data['m1']['max_helpers']} helpers in this batch")
        if not admitted:
            return self.spent(entry, "no_admitted_helper", launch)
        if "gate" not in batch:
            if not launch:
                return {"status": "next", "action": "helper_gate", "round": k + 1}
            directory, _ = self.ops.helper_gate(self.job, self.ws, sst_dir, request["path"], response["response"],
                                                response["artifacts"], response["declared"],
                                                **({"repair_of": list(repair_of)} if repair_of else {}))
            batch["gate"] = str(directory)
            self.save()
        gate_dir = self.phase(batch["gate"], "hgate")
        if record_of(gate_dir).get("usable") is not True:
            return self.finish("unresolved_helper_native_error", round=k + 1, stage="hgate", gate=batch["gate"],
                               problems=record_of(gate_dir).get("problems"),
                               note="an unusable H gate run is an error, not a non-blocking result; nothing is rerun")
        gate = self.ops.revalidate_helper_gate(self.job, self.ws, gate_dir)
        if resolved(gate["sst_phase"]) != resolved(sst_dir):
            raise LoopRefused(f"{gate_dir} is not this round's H gate")
        self.keep(batch, "gate_summary", {"run_id": gate["run_id"], "eligible": gate["eligible"],
                                          "baseline": gate["baseline"]}, launch)
        if gate["problems"] or gate["baseline"] != "covered":   # uncertain gate: fail closed, not "not blocked"
            return self.finish("unresolved_helper_native_error", round=k + 1, stage="hgate", gate=batch["gate"],
                               baseline=gate["baseline"], problems=gate["problems"],
                               note="the H gate context or baseline is not clean; nothing is rerun")
        if not gate["eligible"]:
            return self.spent(entry, "no_blocking_helper", launch)
        proved = []
        for candidate_id in gate["eligible"]:
            if candidate_id not in batch["proofs"]:
                if not launch:
                    return {"status": "next", "action": f"helper_proof_{candidate_id}", "round": k + 1}
                directory, _ = self.ops.local_proof(self.job, self.ws, gate_dir, candidate_id)
                batch["proofs"][candidate_id] = str(directory)
                self.save()
            proof_dir = self.phase(batch["proofs"][candidate_id], "hproof")
            if record_of(proof_dir).get("usable") is not True:
                return self.finish("unresolved_helper_native_error", round=k + 1, stage="hproof",
                                   proof=batch["proofs"][candidate_id], problems=record_of(proof_dir).get("problems"))
            proof = self.ops.revalidate_local_proof(self.job, self.ws, proof_dir)
            if proof["verdict"] == "error":
                return self.finish("unresolved_helper_native_error", round=k + 1, stage="hproof",
                                   proof=batch["proofs"][candidate_id], problems=proof.get("problems"))
            if proof["verdict"] == "proved_local":
                proved.append(candidate_id)
        if not proved:                          # refuted or pending local H: dropped, never a P bug
            return self.spent(entry, "no_proved_helper", launch)
        self.keep(batch, "outcome", H_PRODUCTIVE, launch)
        return H_PRODUCTIVE

    def spent(self, entry, reason, launch):
        """An attempted, unproductive H batch: recorded once; the caller continues with C if possible.

        Like every stored classification, the batch outcome must equal its re-derivation (also in
        read-only status): a later contradiction refuses, never silently rewrites history."""
        self.keep(entry["helper"], "outcome", reason, launch)
        return reason

    def ineligible(self, k, found):
        """A consistent but ineligible Q=H goal: recorded once in the log, no native call, no round entry."""
        if found.get("outcome") not in INELIGIBLE_OUTCOMES:
            raise LoopRefused(f"Unknown Q=H ineligibility outcome {found.get('outcome')!r}")
        if not any(e["kind"] == "goal_ineligible" and e.get("outcome") == found["outcome"]
                   and e.get("reason") == found["reason"] for e in self.data["log"]):
            self.log("goal_ineligible", round=k + 1, outcome=found["outcome"], reason=found["reason"])
        return self.finish(found["outcome"], round=k + 1, reason=found["reason"],
                           note="classified read-only before any Q=H consumer launch; no native call was made")

    def certify(self, k, consumer, targets, certified):
        """A proved, attributable Q=H goal: the modular certificate, re-derived by verify_modular."""
        binding = self.data["goal_binding"]
        cert = {"kind": MODULAR_KIND, "helper_key": binding["helper_key"], "binding": dict(binding),
                "consumer_phase": resolved(consumer)}
        identity = self.ops.verify_modular(self.job, self.ws, cert)
        route = binding.get("route")
        if route is not None:
            return self.finish(ROUTE_OUTCOMES[route], round=k + 1, targets=targets, certified=certified,
                               certificate=cert, candidate_id=(identity or {}).get("candidate_id"), route=route,
                               note=ROUTE_NOTES[route] + "; both original targets are untouched here and need the "
                                    "runtime's final retry under certified H")
        return self.finish("h_certified_by_decomposition", round=k + 1, targets=targets, certified=certified,
                           certificate=cert, candidate_id=(identity or {}).get("candidate_id"),
                           note="H is certified by a closed modular Q=H proof only; both original targets are "
                                "untouched here and need the runtime's final retry under certified H")

    def progress(self, j, retry, retry_imports, launch):
        """Old-witness exclusion for round j+1, re-derived by the runtime after the retry consumer."""
        entry = self.data["rounds"][j]
        gate = self.ops.revalidate_blocking(self.job, self.phase(entry["blocking"], "blocking"), self.ws)
        needed = list(gate["source"]["certified"]) + [self.proof(entry)["run_id"]]
        if not set(needed) <= set(retry_imports):
            raise LoopRefused(f"Round {j + 2} retry does not import every certified C that round {j + 1}'s "
                              "gate depended on, plus that round's provider")
        result = self.ops.progress(self.job, self.phase(entry["blocking"], "blocking"), retry, self.ws)
        self.keep(entry, "progress", result, launch)
        return result

    def feedback(self, upto):
        """Earlier consumer, blocking (nonblocking text/verdict/target) and provider phases."""
        dirs = []
        for entry in self.data["rounds"][:upto]:
            for d in (entry.get("consumer"), entry.get("blocking"), entry.get("provider")):
                if d and d not in dirs:
                    dirs.append(d)
        return dirs

    def mark(self, entry, outcome, launch):
        if launch:
            entry["outcome"] = outcome
            self.save()

    def gate(self, entry, context):
        """The revalidated gate, bound to this round's consumer, replay, driver, request, contracts and C."""
        evidence = self.ops.revalidate_blocking(self.job, self.phase(entry["blocking"], "blocking"), self.ws)
        source, request = evidence.get("source") or {}, entry["request"]
        admitted = Path(entry["response"]["contracts"]).read_bytes()
        if (evidence.get("consumer_run_id") != context["consumer"]["run_id"]
                or evidence.get("replay_run_id") != context["replay"]["run_id"]
                or evidence.get("target") != request["driver"]
                or source.get("contracts_sha256") != digest(admitted)
                or source.get("request_sha256") != request["sha256"]
                or source.get("certified") != context["imported"]):
            raise LoopRefused(f"{entry['blocking']} is not this round's gate query (consumer, replay, target, "
                              "request, admitted contracts or certified context differ)")
        candidates = evidence.get("candidates") or {}
        clean = evidence.get("context_ok") is True and evidence.get("baseline") == "covered"
        eligible = [n for n in evidence.get("eligible") or []
                    if clean and (candidates.get(n) or {}).get("verdict") == BLOCKED]
        summary = {"run_id": evidence["run_id"], "eligible": eligible, "baseline": evidence.get("baseline"),
                   "context_ok": evidence.get("context_ok"),
                   "verdicts": {n: row.get("verdict") for n, row in sorted(candidates.items())}}
        return evidence, eligible, summary

    def contract_round(self, k, entry, driver, context, launch):
        p = self.data["policy"]
        report = None
        if DIVERGENCE_KEY in self.data:   # opt-in; the default round below is unchanged
            report = self.divergence(k, entry, driver, context, launch)
            if report.get("status") == "next":
                return report
        if "request" not in entry:
            if not launch:
                return {"status": "next", "action": "request", "round": k + 1}
            replay = entry["replays"][driver]
            extra = {"consumer_context": True} if self.data.get("consumer_context") else {}
            if self.data.get(SCOPE_SOURCES_KEY):   # opt-in only; without it the call is unchanged
                extra["scope_sources"] = True
            if report is not None:
                extra.update(divergence=Path(entry["divergence"]),
                             divergence_admission=self.data[DIVERGENCE_KEY]["admission"])
            payload = self.ops.request(self.job, Path(entry["consumer"]), Path(replay), self.feedback(k),
                                       p["max_candidates"], tuple(p["shapes"]), **extra)
            path = self.dir / "requests" / f"round-{k + 1}.json"
            path.parent.mkdir(exist_ok=True)
            with path.open("xb") as stream:
                stream.write(payload)
            entry["request"] = {"path": str(path), "sha256": digest(payload), "driver": driver,
                                "replay": replay, "feedback": self.feedback(k)}
            if report is not None:
                entry["request"]["divergence"] = entry["divergence"]
            self.save()
        request = entry["request"]
        if request["driver"] != driver or request["replay"] != entry["replays"].get(driver):
            raise LoopRefused(f"Round {k + 1} request is not bound to this round's driving replay")
        if request.get("divergence") != entry.get("divergence"):
            raise LoopRefused(f"Round {k + 1} request is not bound to this round's divergence report")
        if "response" not in entry:
            return {"status": "awaiting_response", "kind": "contract", "round": k + 1,
                    "request_path": request["path"], "request_sha256": request["sha256"], "driver": driver}
        status = entry["response"]["status"]
        if status != "contracts":
            return self.finish(RESPONSE_STOPS.get(status, "unresolved_no_admitted_candidate"), round=k + 1,
                               response_status=status)
        if "blocking" not in entry:
            if not launch:
                return {"status": "next", "action": "blocking", "round": k + 1}
            directory, _ = self.ops.blocking(self.job, self.ws, Path(entry["consumer"]), Path(request["replay"]),
                                             Path(entry["response"]["contracts"]))
            entry["blocking"] = str(directory)
            self.save()
        blocking = self.phase(entry["blocking"], "blocking")
        if record_of(blocking).get("usable") is not True:  # only ever used to stop, never to proceed
            self.mark(entry, "blocking_unusable", launch)
            return self.finish("unresolved_blocking_unusable", round=k + 1, blocking=entry["blocking"],
                               problems=record_of(blocking).get("problems"))
        evidence, eligible, summary = self.gate(entry, context)
        self.keep(entry, "gate", summary, launch)
        if not eligible:
            self.mark(entry, "no_blocked_candidate", launch)
            return None  # next round: unchanged context, request again with the gate as feedback
        if "provider" not in entry:
            if not launch:
                return {"status": "next", "action": "provider", "round": k + 1}
            directory, _ = self.ops.provider(self.job, self.ws, blocking)  # the runtime's exact subset
            entry["provider"] = str(directory)
            self.save()
        proof = self.proof(entry)
        if proof["gate"].get("blocking_run_id") != evidence["run_id"]:
            raise LoopRefused(f"{entry['provider']} is bound to another run of its round's gate")
        for c in proof["proved"]:  # post-proof: exactly an eligible gated text of this round
            row = evidence["candidates"].get(c["name"]) or {}
            if c["name"] not in eligible or (row.get("expression"), row.get("shape")) != (c["expression"],
                                                                                          c.get("shape")):
                raise LoopRefused(f"Proved {c['name']} is not an eligible candidate of this round's gate")
        if report is not None and proof["proved"]:   # opt-in record only; the certification is unchanged
            blamed = (report.get("report") or {}).get("blamed_outputs") or [] if report.get("usable") else []
            self.keep(entry, "divergence_mentions", self.ops.divergence_mentions(self.job, proof["proved"], blamed),
                      launch)
            if self.data[DIVERGENCE_KEY].get("relevance"):   # relevance variant only
                relevant = ((report.get("report") or {}).get("relevance") or {}).get("relevant_outputs") or [] \
                    if report.get("usable") else []
                self.keep(entry, "relevance_mentions",
                          self.ops.divergence_mentions(self.job, proof["proved"], relevant), launch)
        self.mark(entry, "certified" if proof["proved"] else "none_proved", launch)
        return None

    def divergence(self, k, entry, driver, context, launch):
        """The opt-in divergence report of this round's driving witness (consumer + driving replay).

        A round that reuses the previous round's consumer and replay reuses its report (no repeated call). The
        report is re-derived on every pass and bound to this round's consumer and replay runs; a stored summary
        must equal the re-derivation. An unusable report (failed call) is carried as unavailable, never guessed."""
        replay = entry["replays"][driver]
        if "divergence" not in entry:
            previous = self.data["rounds"][k - 1] if k else None
            same = bool(previous and previous.get("divergence") and previous.get("consumer") == entry["consumer"]
                        and (previous.get("request") or {}).get("replay") == replay)
            if not launch:
                return {"status": "next", "action": "divergence_reuse" if same else "divergence", "round": k + 1}
            if same:
                entry["divergence"] = previous["divergence"]
            else:
                rel = {"relevance": True} if self.data[DIVERGENCE_KEY].get("relevance") else {}
                if self.data[DIVERGENCE_KEY].get(FEEDBACK_SETTING):   # feedback-inputs variant only
                    rel["feedback"] = True
                directory, _ = self.ops.divergence(self.job, self.ws, Path(entry["consumer"]), Path(replay), **rel)
                entry["divergence"] = str(directory)
            self.save()
        found = self.ops.revalidate_divergence(self.job, self.phase(entry["divergence"], "diverge"), self.ws)
        if (resolved(found.get("consumer_phase") or "") != resolved(entry["consumer"])
                or resolved(found.get("replay_phase") or "") != resolved(replay)):
            raise LoopRefused(f"Round {k + 1} divergence report is not this round's consumer and replay")
        if found.get("usable") and (found.get("consumer_run_id") != context["consumer"]["run_id"]
                                    or found.get("replay_run_id") != context["replay"]["run_id"]):
            raise LoopRefused(f"Round {k + 1} divergence report is bound to other consumer or replay runs")
        body = found.get("report") or {}
        summary = {"run_id": found.get("run_id"), "usable": bool(found.get("usable")), "verdict": body.get("verdict"),
                   "first_infeasible_frame": body.get("first_infeasible_frame"), "blame": body.get("blame"),
                   "blamed_outputs": body.get("blamed_outputs") or []}
        if self.data[DIVERGENCE_KEY].get("relevance"):   # relevance variant only
            if found.get("usable") and "relevance" not in body:
                raise LoopRefused(f"Round {k + 1} divergence report was made without the relevance setting")
            summary.update(headline=body.get("headline"),
                           relevant_outputs=(body.get("relevance") or {}).get("relevant_outputs"))
        elif "relevance" in body:
            raise LoopRefused(f"Round {k + 1} divergence report carries relevance the setting does not ask for")
        if self.data[DIVERGENCE_KEY].get(FEEDBACK_SETTING):   # feedback-inputs variant only
            if found.get("usable") and "feedback_inputs" not in body:
                raise LoopRefused(f"Round {k + 1} divergence report was made without the feedback-inputs setting")
            summary["feedback_inputs"] = [x.get("input") for x in
                                          (body.get("feedback_inputs") or {}).get("feedback_inputs") or []]
        elif "feedback_inputs" in body:
            raise LoopRefused(f"Round {k + 1} divergence report carries feedback inputs the setting does not ask for")
        self.keep(entry, "divergence_summary", summary, launch)
        return found

    # step ---------------------------------------------------------------------------
    def step(self, response=None, request_sha256=None, origin=None, artifacts=None, declared=None):
        self.load()
        try:
            action = self.advance()
            if action["status"] == "awaiting_response" and response is not None:
                if request_sha256 != action["request_sha256"] or not origin or not origin.strip():
                    raise LoopRefused("The response does not answer the current request, or has no origin")
                entry = self.data["rounds"][action["round"] - 1]
                if action["kind"] == "helper":
                    self.helper_response(entry, action, response, origin, artifacts, declared)
                elif declared is not None:
                    raise LoopRefused("A declared provider turn is given only with a helper response")
                else:
                    status, record = self.ops.convert(Path(action["request_path"]), Path(response), origin,
                                                      request_sha256, artifacts)
                    path = self.dir / "contracts" / f"round-{action['round']}-admitted.json"
                    path.parent.mkdir(exist_ok=True)
                    with path.open("xb") as stream:  # the bridge CLI's canonical bytes; the gate re-derives them
                        stream.write(json_bytes(record))
                    entry["response"] = {"status": status, "contracts": str(path), "origin": origin,
                                         "response": str(Path(response).resolve())}
                self.log("response_submitted", round=action["round"], request_sha256=request_sha256)
                action = self.advance()
            elif response is not None:
                raise LoopRefused("A response was given but no request is awaiting one")
        except RuntimeUnavailable as error:
            action = {"status": "stopped", "stage": "awaiting_reviewed_runtime", "reason": str(error)}
        if action["status"] == "awaiting_response":
            if not any(e["kind"] == "request_emitted" and e["request_sha256"] == action["request_sha256"]
                       for e in self.data["log"]):
                self.log("request_emitted", round=action["round"], request_sha256=action["request_sha256"])
        return self.report(action)

    def helper_response(self, entry, action, response, origin, artifacts, declared):
        """Record one H response only after the native admission accepts its declared measured turn."""
        if artifacts is None:
            raise LoopRefused("A helper response needs its measured provider artifact directory")
        recorded = {"response": resolved(response), "artifacts": resolved(artifacts),
                    "declared": dict(check_declared(declared)), "origin": origin}
        inputs = {"sst_phase": resolved(entry["helper"]["sst"]), "request": action["request_path"],
                  "response": recorded["response"], "artifacts": recorded["artifacts"],
                  "declared": recorded["declared"]}
        if (entry["helper"].get("repair") or {}).get("proofs"):   # opt-in repair batch only
            inputs["repair_of"] = list(entry["helper"]["repair"]["proofs"])
        admission = self.ops.helper_admission(self.job, self.ws, inputs)   # model/effort/session or source drift refuses
        if len(admission["admitted"]) > self.data["m1"]["max_helpers"]:
            raise LoopRefused(f"At most {self.data['m1']['max_helpers']} helpers in this batch")
        entry["helper"]["response"] = recorded

    def status(self):
        """Read-only: re-derives from retained phases, launches nothing and writes nothing."""
        self.load()
        try:
            action = self.advance(launch=False)
        except RuntimeUnavailable as error:
            action = {"status": "stopped", "stage": "awaiting_reviewed_runtime", "reason": str(error)}
        return self.report(action)

    def report(self, action):
        calls, seen = [], set()
        for d in (self.data.get(SEED_KEY) or {}).get("providers", []):   # opt-in seed batches only
            seen.add(d)
            call = record_of(d).get("call") or {}
            calls.append({"kind": "seed_provider", "phase": d, "run_id": call.get("run_id"),
                          "seconds": call.get("elapsed_seconds_including_queue")})
        for entry in self.data["rounds"]:
            phases = [("consumer", entry.get("consumer"))]
            phases += [("replay", d) for d in (entry.get("replays") or {}).values()]
            phases += [("blocking", entry.get("blocking")), ("provider", entry.get("provider"))]
            if entry.get("divergence"):   # opt-in only; a reused report is counted once (`seen`)
                rel = (record_of(entry["divergence"]).get("relevance_phase")   # relevance variant only
                       if self.data[DIVERGENCE_KEY].get("relevance") else None)
                if rel:
                    phases.append(("relevance", rel))
                fbp = (record_of(entry["divergence"]).get("feedback_phase")   # feedback-inputs variant only
                       if self.data[DIVERGENCE_KEY].get(FEEDBACK_SETTING) else None)
                if fbp:
                    phases.append(("feedback", fbp))
                phases.append(("divergence", entry["divergence"]))
            batch = entry.get("helper") or {}   # M1 only: absent from every default round
            phases += [("sst", batch.get("sst")), ("hgate", batch.get("gate"))]
            phases += [("hproof", d) for d in (batch.get("proofs") or {}).values()]
            for kind, d in phases:
                if d and d not in seen:  # once per native phase; a reused context is not a new call
                    seen.add(d)
                    call = record_of(d).get("call") or {}
                    calls.append({"kind": kind, "phase": d, "run_id": call.get("run_id"),
                                  "seconds": call.get("elapsed_seconds_including_queue")})
        known = all(isinstance(c["seconds"], (int, float)) for c in calls)
        pauses = []
        for event in self.data["log"]:
            if event["kind"] == "response_submitted":
                emitted = [e for e in self.data["log"] if e["kind"] == "request_emitted"
                           and e["request_sha256"] == event["request_sha256"]]
                if emitted:
                    pauses.append((datetime.fromisoformat(event["time_utc"])
                                   - datetime.fromisoformat(emitted[0]["time_utc"])).total_seconds())
        wall = (datetime.now(timezone.utc) - datetime.fromisoformat(self.data["created_utc"])).total_seconds()
        goal = {"goal_binding": self.data["goal_binding"]} if "goal_binding" in self.data else {}
        keys = ("consumer", "replays", "certified", "blocking", "gate", "provider", "outcome", "progress",
                "reused_context")
        if "m1" in self.data:   # M1 extras only; the default report is unchanged
            keys += ("helper", "local")
            n = len(self.data["rounds"])
            goal = dict(goal, m1=self.data["m1"], c_rounds_used=self.c_used(n), h_batches_used=self.h_used(n))
        if self.data.get("consumer_context"):   # absent from the default report
            goal = dict(goal, consumer_context=True)
        if self.data.get(SCOPE_SOURCES_KEY):   # absent from the default report
            goal = dict(goal, scope_sources=True)
        if SEED_KEY in self.data:   # absent from the default report
            goal = dict(goal, seed={k: v for k, v in self.data[SEED_KEY].items() if k != "batches"})
        if DIVERGENCE_KEY in self.data:   # opt-in extras only; the default report is unchanged
            keys += ("divergence", "divergence_summary", "divergence_mentions")
            if self.data[DIVERGENCE_KEY].get("relevance"):
                keys += ("relevance_mentions",)
            goal = dict(goal, divergence=self.data[DIVERGENCE_KEY])
        return dict(action, **goal, job=str(self.job), policy=self.data["policy"],
                    rounds=[{k: e.get(k) for k in keys} for e in self.data["rounds"]],
                    native_calls=calls, external_call_seconds=sum(c["seconds"] for c in calls) if known else None,
                    model_pause_seconds=pauses, wall_seconds_since_init=wall,
                    timing_note="external call seconds sum each native phase once (not wall time); model/user "
                                "pauses are separate; wall time includes pauses and idle time between steps")


def main(argv=None, ops=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    actions = parser.add_subparsers(dest="action", required=True)
    init = actions.add_parser("init")
    step = actions.add_parser("step")
    status = actions.add_parser("status")
    for command in (init, step, status):
        command.add_argument("--loop", type=Path, required=True)
        command.add_argument("--workspace-root")
    init.add_argument("--job", type=Path, required=True)
    init.add_argument("--max-c-rounds", type=int, default=DEFAULT_POLICY["max_c_rounds"],
                      help=f"total C budget, never reset (default 2, at most {MAX_C_ROUNDS}; BC and M1 alike)")
    init.add_argument("--max-candidates", type=int, default=3)
    init.add_argument("--enable-capture", action="store_true",
                      help="experimental opt-in: allow capture_v1 beside hold_v1 (fresh cases only)")
    init.add_argument("--enable-prev", action="store_true",
                      help="experimental opt-in: allow prev_v1 beside hold_v1 and capture_v1 (fresh cases only)")
    init.add_argument("--enable-hist", action="store_true",
                      help="experimental opt-in: allow hist_v1 ($past depth 1..3) beside hold_v1, capture_v1 and "
                           "prev_v1 (fresh cases only)")
    init.add_argument("--goal-run-dir", help="Q=H: the runtime's global flow directory")
    init.add_argument("--goal-candidate", help="Q=H: the global helper's candidate id")
    init.add_argument("--goal-key", help="Q=H: the global helper's helper_key")
    init.add_argument("--forced-development", action="store_true",
                      help="Q=H only: explicitly forced development entry whatever the direct H outcome "
                           "(pending or proved); labelled route forced_development, never natural recovery")
    init.add_argument("--trigger-control-short-h-budget", action="store_true",
                      help="Q=H only: development control for an H natively pending under the labelled shorter "
                           "limit of serv_global h-proof --proof-seconds; route trigger_control_short_h_budget")
    init.add_argument("--enable-m1", action="store_true",
                      help="M1: one consumer-local helper batch under the explicit C/H threshold")
    init.add_argument("--h-after-c-rounds", type=int, help="M1 threshold (default 1)")
    init.add_argument("--max-helpers", type=int, help="M1 helpers in the batch (default 2)")
    init.add_argument("--m1-label", choices=M1_LABELS, help="M1 configuration label (default development_pilot)")
    init.add_argument("--repair-refuted", action="store_true",
                      help="M1 opt-in: one extra H batch on the same CTI after a batch whose candidates were all "
                           "refuted by initialized local proofs (with their traces) and no C step remains; its "
                           "helper turn counts toward civ.unattended --max-turns (default: off)")
    init.add_argument("--residual-depth", type=int, choices=RESIDUAL_DEPTHS,
                      help="M1 opt-in: one extra H batch at this SST depth after a productive batch whose retry "
                           "left the same driving target pending and no C step remains (default: off). Its "
                           "helper turn counts toward civ.unattended --max-turns (use --residual-turn for 4 C)")
    init.add_argument("--h-batch-cap", type=int, choices=BATCH_CAPS,
                      help="M1 opt-in (needs --residual-depth, excludes --repair-refuted): while no C step is "
                           "possible and the driving target is pending, keep requesting H batches, each from a new "
                           "SST CTI at the residual depth under every helper proved so far, up to N batches in total; "
                           "an unproductive batch does not end learning, a repeated CTI does (default: off)")
    init.add_argument("--goal-query-seconds", type=int,
                      help="opt-in, Q=H only: the native prove limit (61..300 s) of the loop's FIRST abstract "
                           "consumer (no C); every later consumer keeps the fixed 60 s budget")
    init.add_argument("--divergence-report", action="store_true",
                      help="opt-in: before each C request, one native call locates where the driving spurious "
                           "witness first becomes impossible for the real module in the provider scope, and on "
                           "which cut output(s); the request carries it as context.divergence (default: off)")
    init.add_argument("--divergence-admission", action="store_true",
                      help="opt-in, needs --divergence-report: admit only candidates that reference at least one "
                           "blamed output (when the report blames one); gate and proof unchanged (default: off)")
    init.add_argument("--divergence-relevance", action="store_true",
                      help="opt-in, needs --divergence-report: pin and examine only the cut outputs in the original "
                           "targets' cone of influence in the cut design (one native cone query per job); the "
                           "report's headline is the earliest horizon among them (default: off)")
    init.add_argument("--relevance-admission", action="store_true",
                      help="opt-in, needs --divergence-relevance: admit only candidates that reference at least one "
                           "relevant output; gate and proof unchanged; not with --divergence-admission (default: off)")
    init.add_argument("--divergence-feedback-inputs", action="store_true",
                      help="opt-in, needs --divergence-report: never pin the retained inputs that are driven inside "
                           "the provider scope (one native equivalence / fan-in query per job); the report lists them "
                           "with their drivers and the cut outputs in their fan-in (default: off)")
    init.add_argument("--consumer-context", action="store_true",
                      help="opt-in: every C request also carries the cut outputs' retained readers (source and "
                           "witness values) as consumer-side observations; C grammar and checks unchanged")
    init.add_argument("--seed-contracts", type=Path,
                      help="opt-in: a seed file (seed_builder) whose contracts are proved here before round 1")
    init.add_argument("--scope-sources", action="store_true",
                      help="opt-in: every C request's context.sources also holds the source of every other module "
                           "instantiated in the provider proof scope (never the cut-away side), with one neutral "
                           "sentence; H requests, gate, proofs and admission unchanged (default: off)")
    step.add_argument("--response", type=Path)
    step.add_argument("--request-sha256")
    step.add_argument("--response-origin")
    step.add_argument("--artifacts", type=Path, help="measured provider artifact directory")
    step.add_argument("--declared-model", help="helper response: the declared provider model")
    step.add_argument("--declared-effort", help="helper response: the declared provider effort")
    step.add_argument("--declared-session", help="helper response: the declared provider session id")
    args = parser.parse_args(argv)
    try:
        loop = Loop(args.loop, ops, args.workspace_root)
        if args.action == "init":
            parts = (args.goal_run_dir, args.goal_candidate, args.goal_key)
            if any(parts) and not all(parts):
                raise LoopRefused("Give all of --goal-run-dir, --goal-candidate and --goal-key, or none")
            goal = ({"global_run_dir": args.goal_run_dir, "candidate_id": args.goal_candidate,
                     "helper_key": args.goal_key} if all(parts) else None)
            routes = [r for r, on in ((FORCED_ROUTE, args.forced_development),
                                      (SHORT_H_ROUTE, args.trigger_control_short_h_budget)) if on]
            if len(routes) > 1:
                raise LoopRefused("--forced-development and --trigger-control-short-h-budget are separate routes")
            if routes:
                if goal is None:
                    raise LoopRefused("A goal route needs --goal-run-dir, --goal-candidate and --goal-key")
                goal["route"] = routes[0]
            settings = {"h_after_c_rounds": args.h_after_c_rounds, "max_helpers": args.max_helpers,
                        "label": args.m1_label, RESIDUAL_KEY: args.residual_depth,
                        REPAIR_KEY: True if args.repair_refuted else None, CAP_KEY: args.h_batch_cap}
            if not args.enable_m1 and any(v is not None for v in settings.values()):
                raise LoopRefused("M1 settings need --enable-m1")
            m1 = (dict(DEFAULT_M1, **{k: v for k, v in settings.items() if v is not None})
                  if args.enable_m1 else None)
            if args.divergence_admission and not args.divergence_report:
                raise LoopRefused("--divergence-admission needs --divergence-report")
            if args.divergence_relevance and not args.divergence_report:
                raise LoopRefused("--divergence-relevance needs --divergence-report")
            if args.relevance_admission and not args.divergence_relevance:
                raise LoopRefused("--relevance-admission needs --divergence-relevance")
            if args.relevance_admission and args.divergence_admission:
                raise LoopRefused("--relevance-admission and --divergence-admission are separate rules")
            divergence = ({"admission": "blamed_output_required" if args.divergence_admission else "all"}
                          if args.divergence_report else None)
            if args.divergence_relevance:
                divergence = {"admission": "relevant_output_required" if args.relevance_admission else "all",
                              "relevance": True}
            if args.divergence_feedback_inputs:
                if not args.divergence_report:
                    raise LoopRefused("--divergence-feedback-inputs needs --divergence-report")
                divergence = dict(divergence, **{FEEDBACK_SETTING: True})
            output = loop.init(args.job, goal, **({"m1": m1} if m1 is not None else {}),
                               **({"divergence": divergence} if divergence is not None else {}),
                               **({"consumer_context": True} if args.consumer_context else {}),
                               **({"scope_sources": True} if args.scope_sources else {}),
                               **({"seed_contracts": args.seed_contracts} if args.seed_contracts else {}),
                               **({"goal_query_seconds": args.goal_query_seconds}
                                  if args.goal_query_seconds is not None else {}),
                               max_c_rounds=args.max_c_rounds, max_candidates=args.max_candidates,
                               **({"shapes": list(HIST_SHAPES)} if args.enable_hist else
                                  {"shapes": list(PREV_SHAPES)} if args.enable_prev else
                                  {"shapes": list(CAPTURE_SHAPES)} if args.enable_capture else {}))
        elif args.action == "status":
            output = loop.status()
        else:
            parts = (args.declared_model, args.declared_effort, args.declared_session)
            if any(parts) and not all(parts):
                raise LoopRefused("Give all of --declared-model, --declared-effort and --declared-session, or none")
            declared = ({"model": args.declared_model, "effort": args.declared_effort,
                         "session_id": args.declared_session} if all(parts) else None)
            output = loop.step(args.response, args.request_sha256, args.response_origin, args.artifacts,
                               **({"declared": declared} if declared is not None else {}))
    except (OSError, ValueError) as error:
        parser.exit(1, f"SERV BC loop refused: {error}\n")
    print(json.dumps(output, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
