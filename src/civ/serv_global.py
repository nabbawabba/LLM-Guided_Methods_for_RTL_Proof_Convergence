"""Connected (uncut) global helper flow on one prepared SERV hierarchy job: the BH foundation for M2.

One global run directory per job holds, each as a once-only stage the operator launches:

  init      bind the prepared job, workspace and code identity (no native call)
  p0        both original targets in the connected design (load, serv.init, 2P/5E, no cut,
            no C) with the consumer policy (60 s, jobs 2); strict per-target status
  sst       SST2 on the first natively pending target in the job's driving order (default RD before PC;
            a job started with --driving-property drives only that target); CTI and a usable
            same-trace export of that target's violation operands
  bundle    the validated record the request layer builds the global helper request from
  gate      bind the actual request (rebuilt by the request layer), the declared measured
            provider turn and the admission; one CTI gate in the empty-init connected context
            with its own baseline and one prefix-only cover per admitted helper (at most 2)
  h-proof   per gate-blocked helper: the initialized connected design, that expression asserted
            and proved alone (no P, no peer, no C, no assert -set_helper); `--proof-seconds N`
            (N < 60, opt-in development trigger control) shortens only this prove limit and labels
            the record `route: trigger_control_short_h_budget`; P0, SST, gate and retry keep 60 s
  retry     both original targets under only re-derived certified helpers

Optional second batch (decision 81): `init --parent <completed root run>` starts ONE child run in its own
directory. It re-derives the root retry and its certificates, runs no P0 (the root retry is its predecessor),
assumes exactly the root's certified H in its SST and gate (exact rosters), proves each new H independently
under the original init and 5E only, and retries both P under the parent-plus-new certificate union. No
grandchild; a run without `--parent` is byte-identical to the one-batch flow.

Optional batch cap (opt-in, `init --parent P --h-batch-cap N --batch n`, 2 <= n <= N <= 6): batch n of a chain of
at most N batches. Its parent P is the latest run whose retry holds every helper certified so far (the root, a
stock child or an earlier capped batch; ancestry walked raw and bounded by N, cycles refused); every parent
certificate must originate in that chain. A root that certified nothing (no retry) is a P0 basis instead: the
batch assumes no helper, its predecessor is the root's P0, and its bundle carries no refinement block. Batches
are presented to the request layer in the stock child form (refinement batch 2, more assumed helpers); the
true batch index is in flow.json and in each helper identity. Without the two flags nothing changes.

Optional helper objective: `init --helper-objective strengthen` pins a non-default request objective in
flow.json; every bundle (and so every rebuilt request) of that run carries it. A child batch states its
own objective at its own init. Without the flag, flow.json, the bundle and the request bytes are unchanged.

Optional anomaly listing (opt-in, `init --anomaly-listing every_anomaly`): pinned in flow.json; every bundle of the
run carries `anomaly_listing`, so the request layer builds its anomaly-listing variant (one candidate per distinct
anomaly, candidate cap serv_helper_request.ANOMALY_CANDIDATES = 4). A run so pinned admits, gates and proves up to
that many helpers per batch (max_helpers); a later batch must state the same setting as its parent. Without the
flag, flow.json, the bundle, the request bytes and every limit are unchanged.

Optional seed helpers (opt-in, `init --seed-helpers FILE`): FILE is JSON {"helpers": [{"expression", "source"}, ...],
"recertification": {...}}, helpers proved and assumed in one earlier session on this job's design (the caller's
evidence, bound by sha256, not re-derived here). They are pinned in flow.json and assumed, in order, as
civ_gh_seed_<i> in every native stage of the run: P0, SST, gate, each direct H proof and the retry (and so in the
retry basis of every later batch). They are never certificates, never part of a bundle, request or prior attempt,
and a later batch must state the same seed file content as its parent. Without the flag nothing changes.

Optional consumer width (opt-in, `init --consumer-jobs N`, N in CONSUMER_DECLARED): pinned in flow.json as
`consumer_jobs`; every consumer-budget stage of the run (P0, SST, gate and retry, and so the retry basis a later batch
reads) launches at N engine jobs and is re-derived against N by manifest and native readback, as `--h-proof-jobs` does
for the direct H proofs (which keep their own setting). A later batch must state its parent's setting. Without the
flag flow.json, every script, launch and record are unchanged.

Optional SST depth: `init --sst-depth k` (k in serv_cti.SST_DEPTHS, default 2) pins a non-default depth in
flow.json. The SST stage then runs `-sst k`, the bundle declares k - 1 prefix frames and carries `sst_depth`,
and the gate constrains each helper (and the target hypothesis) on exactly those prefix frames, with the
bad endpoint retained. A child batch states its own depth at its own init. Without the flag nothing changes.

Public API for the Q=H route: `revalidate_helper(job, workspace, global_run_dir, candidate_id)`
re-derives everything from the original artifacts and returns {identity, helper_key, direct};
`verify_certificate(job, workspace, cert)` returns the validated identity of a direct-global or
(through serv_hierarchy_native.verify_modular) a modular Q=H certificate.

A refuted helper is a false helper, never an original bug. A connected counterexample of an
original target under certified helpers is original behaviour when its native trace binds.
"""

import argparse
import importlib
import json
from pathlib import Path
import re
import sys

from . import blocking as blk
from . import experiments, helper_flow, model_evidence, runner, serv_cti as cti, serv_helper
from . import serv_hierarchy as h
from . import serv_hierarchy_native as native
from .generation import digest, json_bytes

PROBE = "serv_global"
VERSION = 1
SCOPE = "global"
P_KIND, SST_KIND, GATE_KIND, PROOF_KIND = "connected", "sst", "global_gate", "global_helper"
PREFIX, ASSERT_PREFIX = "GH", "civ_gh_"
MAX_HELPERS = 2
# Opt-in anomaly listing (`init --anomaly-listing every_anomaly`): the request layer's anomaly_listing value and its
# candidate cap (serv_helper_request.ANOMALY_LISTING / ANOMALY_CANDIDATES); absent: MAX_HELPERS and every byte unchanged.
ANOMALY_LISTINGS = ("every_anomaly",)
ANOMALY_KEY = "anomaly_listing"
ANOMALY_MAX_HELPERS = 4
H_BATCH_CAPS = tuple(range(2, 7))   # opt-in `--h-batch-cap N` (batches in total, root included); absent: stock
REQUEST_API = "civ.serv_helper_request"
# The request-layer calls this flow uses (serv_helper_request_api32.md):
#   rebuild(bundle) -> GenerationRequest; read_request(path) -> (request, context);
#   admit(request_path, response_path) -> admission; candidate(admission, id) -> identity material
REQUEST_CALLS = ("rebuild", "read_request", "admit", "candidate")
HELPER_OBJECTIVES = ("default", "strengthen")      # the request layer's names; "default" is never written
POLICY = {"prove_seconds": cti.LIMIT, "engine_jobs": cti.BUDGET["engine_jobs"],
          "watchdog_seconds": cti.BUDGET["watchdog_seconds"]}
# Opt-in direct H screen width (`init --h-proof-jobs N`): the engine jobs of this run's h-proof stages only, pinned in
# flow.json and bound to each receipt by manifest and native readback (absent: the default 2, every record unchanged).
H_PROOF_JOBS = (2, 4, 8)          # the supported direct-screen widths; 2 is the default and is never declared
H_PROOF_DECLARED = tuple(j for j in H_PROOF_JOBS if j != cti.BUDGET["engine_jobs"])
H_PROOF_JOBS_KEY = "h_proof_jobs"
# Opt-in consumer-stage width (`init --consumer-jobs N`): the engine jobs of this run's P0, SST, gate and retry, pinned
# in flow.json and bound to each stage's run by manifest and native readback (absent: the default 2, records unchanged).
CONSUMER_JOBS = (2, 4, 8)
CONSUMER_DECLARED = tuple(j for j in CONSUMER_JOBS if j != cti.BUDGET["engine_jobs"])
CONSUMER_JOBS_KEY = "consumer_jobs"
# opt-in, a child batch only (init --parent ... --drive-past-p0-proved): the child's driving target skips every original
# target the ROOT's own P0 proved (re-derived from the retained P0 run). A stock child (key absent) is unchanged: its
# driving target is the first pending target of the parent retry in the job's driving order.
DRIVE_PAST_P0_KEY = "drive_past_p0_proved"
# Opt-in development trigger control for the direct H proof only (never an evaluation result).
SHORT_H_ROUTE = native.SHORT_H_ROUTE
PROVE_LIMIT = re.compile(r"set_prove_time_limit ([0-9]+)s")


class GlobalRefused(ValueError):
    pass


def request_api(api=None):
    if api is not None:
        return api
    module = importlib.import_module(REQUEST_API)
    missing = [name for name in REQUEST_CALLS if not callable(getattr(module, name, None))]
    if missing:
        raise GlobalRefused(f"{REQUEST_API} lacks {missing}; the request API is not integrated")
    return module


def code_identity(api):
    files = [Path(__file__), Path(cti.__file__), Path(native.__file__), Path(h.__file__), Path(serv_helper.__file__),
             Path(runner.__file__), Path(experiments.__file__), Path(helper_flow.__file__), Path(blk.__file__),
             Path(model_evidence.__file__), Path(runner.__file__).with_name("generation.py"),
             Path(cti.bridge.__file__), Path(native.guards.__file__), native.EMPTY_INIT,
             Path(runner.__file__).resolve().parents[2] / "support" / "civ.tcl"]
    source = getattr(api, "__file__", None)
    files += [Path(source)] if source else []
    return {str(f.resolve()): cti.sha(f) for f in files}


def guard_pin(job):
    """The pinned RVFI header's default address guard that h.VIOLATIONS relies on (existing validator)."""
    try:
        return native.guards.macro_pin(job, native.guard_sources(job))
    except (OSError, ValueError) as exc:
        raise GlobalRefused(f"The original-target guard does not hold for this job: {exc}") from exc


def max_helpers(record):
    """Helpers one batch of this run may admit, gate and certify: the request's candidate cap."""
    return ANOMALY_MAX_HELPERS if ANOMALY_KEY in record else MAX_HELPERS


# Opt-in seed helpers (`init --seed-helpers FILE`); absent: every script, roster, identity and record unchanged.
SEED_KEY = "seed_helpers"
SEED_ASSUME = "civ_gh_seed_"
SEED_MAX = 64


def seed_spec(path):
    """The validated seed file: (record value, bytes). Expressions are plain, brace-free, non-empty, distinct."""
    data = Path(path).read_bytes()
    try:
        spec = json.loads(data)
    except ValueError as exc:
        raise GlobalRefused(f"The seed file is not JSON: {exc}") from exc
    helpers = spec.get("helpers") if isinstance(spec, dict) else None
    if not isinstance(helpers, list) or not 1 <= len(helpers) <= SEED_MAX:
        raise GlobalRefused(f"A seed file lists 1..{SEED_MAX} helpers under 'helpers'")
    exprs = []
    for x in helpers:
        e = x.get("expression") if isinstance(x, dict) else None
        if not isinstance(e, str) or not e.strip() or any(c in e for c in "{}\n\r;$\\"):
            raise GlobalRefused(f"A seed expression must be a non-empty single-line expression without braces, "
                                f"';', '$' or a backslash: {e!r}")
        if not isinstance(x.get("source"), str):
            raise GlobalRefused("Every seed helper names its source")
        exprs.append(e)
    if len(set(exprs)) != len(exprs):
        raise GlobalRefused("A seed expression appears twice")
    value = {"file": str(Path(path).resolve()), "sha256": digest(data),
             "helpers": [{"expression": x["expression"], "source": x["source"]} for x in helpers],
             "recertification": spec.get("recertification")}
    return value, data


def seeds_of(record):
    """The run's seed helpers in assume form ({assume, expression, kind: seed}); () without the flag."""
    seed = record.get(SEED_KEY)
    if not seed:
        return ()
    return tuple({"assume": f"{SEED_ASSUME}{i}", "expression": x["expression"], "kind": "seed",
                  "helper_key": None, "source": x["source"]} for i, x in enumerate(seed["helpers"], 1))


def run_seeds(out):
    """seeds_of the run at `out` (a run directory without flow.json, as in offline record tests, has none)."""
    path = Path(out) / "flow.json"
    return seeds_of(flow_record(out)) if path.is_file() else ()


def learned(helpers):
    """The non-seed (certified) helpers of a helper list."""
    return [x for x in helpers if x.get("kind") != "seed"]


def label(job, stage):
    return f"{native.phase_label(job, 'global')}_{stage}"


# --- connected context and scripts ---------------------------------------------------

def connected_tail():
    return ["if {[llength [stopat -list -silent]] || [llength [stopat -env -list -silent]]} {",
            '    error "The global flow must run without any cut"', "}",
            "civ::emit [dict create event h_rosters phase connected "
            "asserts [get_property_list -include {type assert}] assumes [get_property_list -include {type assume}]]"]


def load_lines(job):
    return list(serv_helper.tcl_load(Path(job), native.descriptor()))


def connected_context(job):
    """The original connected design: prepared load, serv.init, 2P/5E rosters, no cut, no C."""
    return load_lines(job) + connected_tail()


def effective_context(job):
    """The same connected context with ONLY the initial state replaced by the empty init."""
    return load_lines(job) + cti.override_lines() + connected_tail()


def p_script(job, helpers=()):
    """Both original targets in one prove with the consumer policy, plus assumed certified helpers."""
    lines = connected_context(job)
    if helpers:
        lines += [f"assume -name {x['assume']} {{{x['expression']}}}" for x in helpers] + [cti.ROSTER]
    lines += [*native.policy_line("consumer", cti.LIMIT),
              "set civ_reason [prove -property $original_targets]", "set civ_k 0",
              "foreach civ_t $original_targets {",
              f"    civ::record $civ_t {P_KIND} $civ_reason",
              "    set civ_ids {}",
              "    if {[get_property_info -list status $civ_t] eq {cex}} {",
              "        catch {set civ_ids [get_property_info -list trace_id $civ_t]}", "    }",
              "    if {[llength $civ_ids] == 1} {",
              "        set civ_vcd civ-trace-$civ_k.vcd",
              "        if {[catch {",
              "            visualize -violation -property $civ_t -trace_id [lindex $civ_ids 0]",
              "            visualize -save -vcd $civ_vcd -force",
              "            civ::emit [dict create event h_trace property $civ_t trace_id [lindex $civ_ids 0] "
              "waveform $civ_vcd]",
              "        } civ_msg]} {civ::emit [dict create event h_trace_error property $civ_t message $civ_msg]}",
              "    }", "    incr civ_k", "}", f"report -json -file {native.REPORT_FILE}"]
    return ("\n".join(lines) + "\n").encode()


def driving_of(job, outcomes):
    """The SST/H driving target: the first `pending` target in the job's driving order, or None.

    With a pinned job only that target can drive; when it is not pending the helper branch is unavailable."""
    return next((t for t in native.driving_order_of(job) if outcomes.get(t) == "pending"), None)


def depth_of(record):
    """The run's pinned SST depth; absent means the default `-sst 2`."""
    return record.get("sst_depth", cti.SST_DEPTH)


def sst_script(job, target, helpers=(), depth=cti.SST_DEPTH):
    """`helpers` (a child batch only): the parent retry's certified H, assumed exactly as it rendered them."""
    names = ["clock"] + cti.operands(target)
    assumed = assume_lines(helpers) + [cti.ROSTER] if helpers else []
    lines = (connected_context(job) + assumed + native.policy_line("consumer", cti.LIMIT)
             + cti.sst_lines(h.TARGETS[target], names, depth=depth) + [f"report -json -file {native.REPORT_FILE}"])
    return ("\n".join(lines) + "\n").encode()


def gate_context(job, helpers=()):
    """The gate's effective context; a child batch assumes the same parent H its SST trace was produced under."""
    return effective_context(job) + (assume_lines(helpers) + [cti.ROSTER] if helpers else [])


def helper_roster_problems(events, helpers):
    """Exactly 2P asserts and 5E plus these assumed H (child SST and gate)."""
    return cti.roster_problems(events, list(h.TARGETS.values()),
                               list(h.ASSUMPTIONS) + [cti.embedded(x["assume"]) for x in helpers])


def proof_script(job, helper, seconds=cti.LIMIT, seeds=()):
    """`seeds` (opt-in seed helpers only): assumed after the assert; without them the bytes are unchanged."""
    name = helper["assert"]
    lines = (connected_context(job) + [f"assert -name {name} {{{helper['expression']}}}", *assume_lines(seeds),
                                       cti.ROSTER,
                                       *native.policy_line("consumer", seconds), f"civ::prove {name} {PROOF_KIND}"]
             + cti.trace_export_lines(name, "gh-cex.vcd", "gh_trace") + [f"report -json -file {native.REPORT_FILE}"])
    return ("\n".join(lines) + "\n").encode()


def h_seconds(seconds):
    """The direct-H prove limit: the ordinary 60 s, or an opt-in short development limit 1..59 s."""
    if seconds is None:
        return cti.LIMIT
    if isinstance(seconds, bool) or not isinstance(seconds, int) or not (
            seconds == cti.LIMIT or seconds in native.SHORT_H_SECONDS):
        raise GlobalRefused(f"A direct H prove limit is {cti.LIMIT} s or a shorter 1..{cti.LIMIT - 1} s control")
    return seconds


def h_jobs(record):
    """The run's direct-H screen width: its pinned non-default value, else the consumer budget's engine jobs."""
    if H_PROOF_JOBS_KEY not in record:                 # legacy / default run: every record unchanged
        return cti.BUDGET["engine_jobs"]
    jobs = record[H_PROOF_JOBS_KEY]
    if type(jobs) is not int or jobs not in H_PROOF_DECLARED:   # no bool, float (8.0) or written default
        raise GlobalRefused(f"{H_PROOF_JOBS_KEY} must be an int in {H_PROOF_DECLARED} when present, not {jobs!r}")
    return jobs


def c_jobs(record):
    """The run's declared consumer-stage width (P0, SST, gate, retry), or None (legacy / default run: 2, unchanged)."""
    if CONSUMER_JOBS_KEY not in record:
        return None
    jobs = record[CONSUMER_JOBS_KEY]
    if type(jobs) is not int or jobs not in CONSUMER_DECLARED:   # no bool, float (8.0) or written default
        raise GlobalRefused(f"{CONSUMER_JOBS_KEY} must be an int in {CONSUMER_DECLARED} when present, not {jobs!r}")
    return jobs


def run_c_jobs(out):
    """c_jobs of the run at `out` (a run directory without flow.json, as in offline record tests, has none)."""
    path = Path(out) / "flow.json"
    return c_jobs(flow_record(out)) if path.is_file() else None


def c_width(record):
    """cti.launch keywords of a consumer stage: {} for a default run (the historical call exactly)."""
    jobs = c_jobs(record)
    return {} if jobs is None else {"jobs": jobs}


def connected_checks(result, manifest, script_path, run_label, seconds=None, jobs=None):
    problems = cti.run_problems(result, manifest, script_path, run_label, jobs)
    if jobs is not None:   # a declared h-proof width only; every other stage and a default run are unchanged
        problems += cti.width_problems(result, manifest, jobs)
    events = result.get("events") or []
    for name, check in (("serv_context", lambda: serv_helper.check_native(result, native.descriptor(), "global")),
                        ("rosters", lambda: h.check_rosters(events, "connected"))):
        try:
            check()
        except (OSError, ValueError, KeyError) as exc:
            problems.append(f"{name}: {exc}")
    if not native.policy_ok(result, "consumer", seconds):
        problems.append("native proof policy did not match the fixed budget")
    try:
        version = native.jasper_version(result)
    except (OSError, ValueError, KeyError) as exc:
        version = None
        problems.append(f"jasper version: {exc}")
    return problems, version


def target_outcomes(events, problems, proved):
    traces = {}
    for e in events:
        if e.get("event") == "h_trace":
            traces.setdefault(e.get("property"), []).append(e)
    targets = {}
    for choice, prop in h.TARGETS.items():
        rows = cti.property_rows(events, P_KIND, (prop,))
        status, reason = cti.native_status(rows)
        trace = (traces.get(prop) or [None])[0]
        if status == "refuted" and not (len(traces.get(prop, [])) == 1 and trace.get("trace_id") == rows[0].get("trace_id")):
            status, reason = "error", "the counterexample trace was not exported for this record"
        outcome = "error" if problems else {"proven": proved, "refuted": "original_violation",
                                            "pending": "pending"}.get(status, "error")
        targets[choice] = {"property": prop, "status": status, "outcome": outcome, "native_events": rows,
                           "native_problem": reason, "trace": trace if outcome == "original_violation" else None}
    return targets


# --- stage state, each re-derived from its own retained run ---------------------------

def flow_record(out):
    return json.loads((Path(out) / "flow.json").read_bytes())


def checked(out, api):
    record = flow_record(out)
    if code_identity(api) != record["code"]:
        raise GlobalRefused("The code changed since this global run was initialized")
    job = Path(record["job"])
    native.load_case(job)
    if native.job_record(job)["prepared_case_sha256"] != record["prepared_case_sha256"]:
        raise GlobalRefused("The prepared job is not the one this global run was initialized on")
    if guard_pin(job) != record["guard"]:
        raise GlobalRefused("The RVFI address guard differs from the one pinned at init")
    if native.job_record(job).get(h.DRIVING_PROPERTY) != record.get(h.DRIVING_PROPERTY):
        raise GlobalRefused("The job's driving property differs from the one recorded at init")
    c_jobs(record)   # a declared consumer width must be valid (absent: nothing checked, unchanged)
    if "parent" in record:   # a child batch: its root must still re-derive to the same binding
        basis = parent_basis(record["parent"]["global_run_dir"], api, chain_of(record), past_p0_of(record))
        if (basis["binding"] != record["parent"] or basis["job"].resolve() != job.resolve()
                or basis["record"]["workspace"] != record["workspace"]):
            raise GlobalRefused("The parent batch no longer re-derives to the binding this child was initialized on")
    return record, job


# --- optional second batch (decision 81): one child of one completed root -------------------

def assume_lines(helpers):
    return [f"assume -name {x['assume']} {{{x['expression']}}}" for x in helpers]


def past_p0_of(record):
    """True iff this child batch was initialized with the opt-in --drive-past-p0-proved (exact True)."""
    return record.get(DRIVE_PAST_P0_KEY) is True


def p0_proved(root, job):
    """The original targets the root's own P0 proved, re-derived from its retained run (clean P0 only)."""
    state = p0_state(root, job)
    if state["problems"]:
        raise GlobalRefused(f"The root P0 does not re-derive cleanly: {state['problems']}")
    return sorted(t for t, row in state["targets"].items() if row["outcome"] == "proved")


def parent_basis(parent_dir, api, chain=None, past_p0=False):
    """The completed ROOT retry re-derived from its script, native run, rosters and verified certificates.

    `chain` (opt-in batch cap only, {cap, batch}): the basis of capped batch `batch` (chain_basis)."""
    out = Path(parent_dir).resolve()
    if chain is not None:
        if past_p0:
            raise GlobalRefused("--drive-past-p0-proved is a stock child batch option; it does not take a batch cap")
        return chain_basis(out, api, chain)
    if "parent" in flow_record(out):   # read raw, before checked(): a grandchild or a cycle stops here, bounded
        raise GlobalRefused("The parent is itself a child batch (a grandchild or a cycle): at most two batches")
    record, job = checked(out, api)
    if "parent" in record:
        raise GlobalRefused("The parent's flow record changed while it was being read")
    stage = out / "retry"
    certificates = json.loads((stage / "classification.json").read_bytes()).get("certificates")
    if not isinstance(certificates, list) or not certificates:
        raise GlobalRefused("The parent retry assumed no certified helper: there is no second batch")
    if len(certificates) > max_helpers(record):
        raise GlobalRefused(f"A child batch assumes 1..{max_helpers(record)} parent helpers; the parent retry has "
                            f"{len(certificates)}")
    if any(not isinstance(c, dict) or not isinstance(c.get("binding"), dict) for c in certificates) or \
            len({c.get("helper_key") for c in certificates}) != len(certificates):
        raise GlobalRefused("The parent retry lists a malformed certificate or one helper identity twice")
    for cert in certificates:   # preflight, before verify_certificate: no certificate may lead back into a child
        try:
            origin = flow_record(Path(cert["binding"]["global_run_dir"]).resolve())
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise GlobalRefused(f"A parent certificate's origin run cannot be read: {exc}") from exc
        if "parent" in origin:
            raise GlobalRefused("A parent certificate comes from a child batch; a child's parent helpers must "
                                "originate in root runs (no cycle through a certificate)")
    return retry_basis(out, record, job, api, certificates, past_p0)


def retry_basis(out, record, job, api, certificates, past_p0=False):
    """A parent's retry re-derived under its verified certificates (the shared tail of every retry basis)."""
    stage = out / "retry"
    helpers, assumed = list(seeds_of(record)), []
    for i, cert in enumerate(certificates, 1):
        identity = verify_certificate(job, record["workspace"], cert, api)     # re-derived, never trusted
        helpers.append({"assume": f"civ_gh_cert_{i}", "expression": identity["expression"],
                        "helper_key": cert["helper_key"], "kind": cert["kind"]})
        assumed.append({"candidate_id": identity["candidate_id"], "expression": identity["expression"],
                        "helper_key": cert["helper_key"],
                        "global_run_dir": str(Path(cert["binding"]["global_run_dir"]).resolve())})
    if cti.sha(stage / "script.tcl") != digest(p_script(job, helpers)):
        raise GlobalRefused("The parent retry script is not the one re-derived from its verified certificates")
    result, manifest = cti.reread(stage)
    problems, version = connected_checks(result, manifest, stage / "script.tcl", label(job, "retry"),
                                         jobs=c_jobs(record))
    events = result.get("events") or []
    problems += cti.roster_problems(events, list(h.TARGETS.values()),
                                    list(h.ASSUMPTIONS) + [cti.embedded(x["assume"]) for x in helpers])
    if problems:
        raise GlobalRefused(f"The parent retry does not re-derive cleanly: {problems}")
    targets = target_outcomes(events, problems, "proved_under_certified_h")
    outcomes = {t: row["outcome"] for t, row in targets.items()}
    if "original_violation" in outcomes.values() or "error" in outcomes.values():
        raise GlobalRefused(f"A parent retry target is a violation or an error: {outcomes}")
    skipped = p0_proved(out, job) if past_p0 else []
    driving = driving_of(job, {t: o for t, o in outcomes.items() if t not in skipped})
    if driving is None:
        raise GlobalRefused(f"No driving original target {native.driving_order_of(job)} is strictly pending after "
                            f"the parent retry: {outcomes}" + (f" (skipping {skipped}, proved in the root P0)"
                                                              if past_p0 else ""))
    binding = {"global_run_dir": str(out), "retry_run_id": result["run_id"],
               "retry_script_sha256": manifest["script_sha256"], "target": driving,
               "certificates": certificates, "assumed_helpers": assumed}
    if past_p0:   # opt-in only; a stock child's binding is unchanged
        binding[DRIVE_PAST_P0_KEY] = skipped
    predecessor = {"run_id": result["run_id"], "script_sha256": manifest["script_sha256"], "jasper_version": version,
                   "problems": [], "targets": targets, "driving": driving, "helpers": helpers}
    return {"record": record, "job": job, "binding": binding, "predecessor": predecessor}


# --- opt-in batch cap: batch n of at most N, chained through the latest productive retry -------------

def chain_of(record):
    """{cap, batch} of a capped batch run, or None (root, stock child: unchanged)."""
    if "h_batch_cap" not in record:
        return None
    return {"cap": record["h_batch_cap"], "batch": record["batch"]}


def batch_of(record):
    """A run's 1-based batch index: root 1, stock child 2, a capped batch its recorded index."""
    if "batch" in record:
        return record["batch"]
    return 2 if "parent" in record else 1


def check_chain(cap, batch):
    if type(cap) is not int or cap not in H_BATCH_CAPS:
        raise GlobalRefused(f"h_batch_cap must be an int in {H_BATCH_CAPS[0]}..{H_BATCH_CAPS[-1]}, not {cap!r}")
    if type(batch) is not int or not 2 <= batch <= cap:
        raise GlobalRefused(f"A capped batch index must be an int in 2..{cap}, not {batch!r}")


def chain_lineage(out, cap):
    """The parent run and its ancestors up to the root, read raw (before any checked()), bounded by the cap."""
    lineage, record = [Path(out).resolve()], flow_record(out)
    while "parent" in record:
        if len(lineage) >= cap:
            raise GlobalRefused(f"The parent chain is longer than {cap} batches (or a cycle)")
        nxt = Path(record["parent"]["global_run_dir"]).resolve()
        if nxt in lineage:
            raise GlobalRefused("The parent chain has a cycle")
        lineage.append(nxt)
        record = flow_record(nxt)
    return lineage


def chain_basis(out, api, chain):
    """The basis of capped batch n: the parent's retry (every helper certified so far), or the P0 basis of a root
    that certified nothing. Every parent certificate must originate in the parent's own chain."""
    check_chain(chain.get("cap"), chain.get("batch"))
    cap, batch = chain["cap"], chain["batch"]
    lineage = chain_lineage(out, cap)
    raw = [flow_record(d) for d in lineage]
    indices = [batch_of(r) for r in raw]
    if indices != sorted(indices, reverse=True) or len(set(indices)) != len(indices) or indices[-1] != 1:
        raise GlobalRefused(f"The parent chain's batch indices {indices} are not strictly decreasing to the root")
    if any(chain_of(r) not in (None, {"cap": cap, "batch": r.get("batch")}) for r in raw):
        raise GlobalRefused("A parent chain member was capped with another batch cap")
    if indices[0] >= batch:
        raise GlobalRefused(f"Batch {batch} must follow its parent's batch {indices[0]}")
    record, job = checked(out, api)
    stage = out / "retry"
    if not (stage / "classification.json").is_file():
        return p0_basis(out, record, job, api)
    certificates = json.loads((stage / "classification.json").read_bytes()).get("certificates")
    if not isinstance(certificates, list) or not certificates:
        raise GlobalRefused("The parent retry assumed no certified helper: there is no later batch from it")
    if len(certificates) > max_helpers(record) * (batch - 1):
        raise GlobalRefused(f"Batch {batch} assumes at most {max_helpers(record) * (batch - 1)} earlier helpers; the "
                            f"parent retry has {len(certificates)}")
    if any(not isinstance(c, dict) or not isinstance(c.get("binding"), dict) for c in certificates) or \
            len({c.get("helper_key") for c in certificates}) != len(certificates):
        raise GlobalRefused("The parent retry lists a malformed certificate or one helper identity twice")
    for cert in certificates:   # before verify_certificate: every origin is a member of this chain
        try:
            origin = Path(cert["binding"]["global_run_dir"]).resolve()
        except (KeyError, TypeError) as exc:
            raise GlobalRefused(f"A parent certificate's origin run cannot be read: {exc}") from exc
        if origin not in lineage:
            raise GlobalRefused("A parent certificate originates outside this batch chain")
    return retry_basis(out, record, job, api, certificates)


def p0_basis(out, record, job, api):
    """A root that certified nothing (no retry, no directly proved eligible helper): the next batch assumes no
    helper and its predecessor is the root's own P0."""
    if "parent" in record:
        raise GlobalRefused("A child without a retry is not a basis; its own parent is")
    if (out / "gate" / "call.json").is_file():
        gate = gate_state(out, job, record, api)
        proved = [x["id"] for x in gate["helpers"] if gate["rows"][x["id"]]["eligible"]
                  and (proof_state(out, job, x) or {}).get("verdict") == "proved_global"]
        if proved:
            raise GlobalRefused(f"The root certified {proved}; its retry, not its P0, is the basis")
    state = p0_state(out, job)
    outcomes = {t: row["outcome"] for t, row in state["targets"].items()}
    if state["problems"] or "original_violation" in outcomes.values() or "error" in outcomes.values():
        raise GlobalRefused(f"The root P0 is not a clean basis: {state['problems'] or outcomes}")
    if state["driving"] is None:
        raise GlobalRefused(f"No driving original target {native.driving_order_of(job)} is strictly pending at the "
                            f"root P0: {outcomes}")
    binding = {"global_run_dir": str(out), "basis": "p0", "p0_run_id": state["run_id"],
               "p0_script_sha256": state["script_sha256"], "target": state["driving"], "certificates": [],
               "assumed_helpers": []}
    return {"record": record, "job": job, "binding": binding, "predecessor": state}


def assumes_parent(record):
    """A child whose predecessor is a parent retry with assumed helpers (stock child or a capped retry basis)."""
    return "parent" in record and record["parent"].get("basis") != "p0"


def predecessor(out, job, record, api):
    """A root's own P0; a child's parent retry (re-derived), never a second P0."""
    if "parent" in record:
        return parent_basis(record["parent"]["global_run_dir"], api, chain_of(record),
                            past_p0_of(record))["predecessor"]
    return p0_state(out, job)


def refinement_of(record):
    """The `refinement` object of a child bundle (exact fields)."""
    p = record["parent"]
    return {"batch": 2, "parent_global_run_dir": p["global_run_dir"], "parent_retry_run_id": p["retry_run_id"],
            "parent_retry_script_sha256": p["retry_script_sha256"], "assumed_helpers": p["assumed_helpers"]}


def p0_state(out, job):
    stage_dir = Path(out) / "p0"
    seeds = run_seeds(out)
    if cti.sha(stage_dir / "script.tcl") != digest(p_script(job, seeds)):
        raise GlobalRefused("The P0 script differs from the one re-derived now")
    result, manifest = cti.reread(stage_dir)
    problems, version = connected_checks(result, manifest, stage_dir / "script.tcl", label(job, "p0"),
                                         jobs=run_c_jobs(out))
    if seeds:   # opt-in seed helpers only: the exact assumed roster; a default P0 record is unchanged
        problems += helper_roster_problems(result.get("events") or [], seeds)
    targets = target_outcomes(result.get("events") or [], problems, "proved")
    driving = driving_of(job, {t: row["outcome"] for t, row in targets.items()})
    state = {"run_id": result["run_id"], "script_sha256": manifest["script_sha256"], "jasper_version": version,
             "problems": problems, "targets": targets, "driving": driving}
    if seeds:   # the SST and gate of this run (and of a P0-basis batch) assume them
        state["helpers"] = list(seeds)
    pin = native.job_record(job).get(h.DRIVING_PROPERTY)
    if pin is not None:   # evidence of a pinned job only; a default P0 record is unchanged
        state[h.DRIVING_PROPERTY] = pin
    return state


def sst_state(out, job, p0, retain=False, depth=cti.SST_DEPTH):
    """The SST record; `retain` only at the stage's first classification, every later read is read-only."""
    stage_dir = Path(out) / "sst"
    target, helpers = p0["driving"], p0.get("helpers", ())
    if target is None or cti.sha(stage_dir / "script.tcl") != digest(sst_script(job, target, helpers, depth)):
        raise GlobalRefused("The SST script does not belong to the P0 driving target")
    result, manifest = cti.reread(stage_dir)
    problems, version = connected_checks(result, manifest, stage_dir / "script.tcl", label(job, "sst"),
                                         jobs=run_c_jobs(out))
    if helpers:
        problems += helper_roster_problems(result.get("events") or [], helpers)
    verdict, reason, trace = cti.sst_verdict(result.get("events") or [], h.TARGETS[target], depth)
    record = {"run_id": result["run_id"], "script_sha256": manifest["script_sha256"], "target": target,
              "problems": problems, "verdict": "error" if problems else verdict, "reason": reason, "trace": trace,
              "export": None}
    if record["verdict"] == "cti":
        paths = [f"{h.TOP}.{n}" for n in ["clock"] + cti.operands(target)]
        attribution = cti.export_attribution(result.get("events") or [], trace["trace_id"])
        export, export_problems = cti.usable_export(result["run_dir"], stage_dir, trace["length"], paths,
                                                    attribution, retain)
        record["export_problems"] = export_problems
        if export is None:
            record["verdict"] = "cti_unusable"
        else:
            record["export"] = {k: export[k] for k in ("file", "sha256", "bytes")}
            record["operand_frames"] = export["frames"]
    return record


def parent_feedback(record, p0, api):
    """A child's prior attempts: each re-derived parent H, certified yet the parent retry left a target pending.

    Built with the request layer's own `feedback` (verdict `proved_retry_open`, its table meaning) from the
    re-derived parent retry only; the request layer never certifies these records.
    """
    feedback = getattr(api, "feedback", None)
    if not callable(feedback):
        raise GlobalRefused(f"{REQUEST_API} lacks feedback(); a child bundle cannot state its prior helpers")
    pending = [t for t, row in p0["targets"].items() if row["outcome"] == "pending"]
    rows, certified = [], learned(p0["helpers"])     # seed helpers are never prior attempts
    if len(certified) != len(record["parent"]["assumed_helpers"]):
        raise GlobalRefused("The re-derived parent helpers differ from this child's binding")
    for helper, assumed in zip(certified, record["parent"]["assumed_helpers"]):
        if helper["helper_key"] != assumed["helper_key"] or helper["expression"] != assumed["expression"]:
            raise GlobalRefused("The re-derived parent helpers differ from this child's binding")
        rows.append(feedback(assumed["candidate_id"], assumed["expression"], "proved_retry_open", stage="parent_retry",
                             reason="independently certified in the original design; the parent retry assuming it "
                                    f"left {pending} strictly pending",
                             evidence={"run_id": p0["run_id"], "retry_script_sha256": p0["script_sha256"],
                                       "helper_key": assumed["helper_key"], "certificate_kind": helper["kind"],
                                       "global_run_dir": assumed["global_run_dir"], "pending_targets": pending}))
    return rows


def bundle_of(record, job, p0, sst, api=None):
    """The api32 global bundle, built only from the re-derived P0 and SST records."""
    if sst["verdict"] != "cti":
        raise GlobalRefused(f"No usable CTI ({sst['verdict']}): no helper request")
    choice = sst["target"]
    verdicts = {}
    for name, row in p0["targets"].items():
        event = row["native_events"][0] if len(row["native_events"]) == 1 else {}
        verdicts[name] = {"verdict": row["outcome"], "raw_reason": event.get("raw_reason"), "status": event.get("status")}
    job_dir = str(Path(job).resolve())
    extra = {"refinement": refinement_of(record)} if assumes_parent(record) else {}   # child only; root bytes unchanged
    if "helper_objective" in record:   # opt-in only; a default run's bundle bytes are unchanged
        extra["helper_objective"] = record["helper_objective"]
    if "sst_depth" in record:          # opt-in only; a default run's bundle bytes are unchanged
        extra["sst_depth"] = record["sst_depth"]
    if ANOMALY_KEY in record:          # opt-in only; a default run's bundle bytes are unchanged
        extra[ANOMALY_KEY] = record[ANOMALY_KEY]
    prior = parent_feedback(record, p0, api) if assumes_parent(record) else []
    return {**extra, "scope": SCOPE, "job_dir": job_dir,
            "target": {"choice": choice, "verdicts": verdicts,
                       "predecessor_native": p0["targets"][choice]["native_events"][0]},
            "cti": {"run_id": sst["run_id"], "label": label(job, "sst"), "script_sha256": sst["script_sha256"],
                    "trace_id": sst["trace"]["trace_id"], "length": sst["trace"]["length"],
                    "prefix_frames": cti.prefix_frames_of(depth_of(record)),
                    "export_file": str(Path(record["out"]) / "sst" / sst["export"]["file"]),
                    "export_sha256": sst["export"]["sha256"], "export_bytes": sst["export"]["bytes"],
                    "selected_names": cti.operands(choice)},
            "bindings": {"job": job_dir, "prepared_case_sha256": record["prepared_case_sha256"],
                         "sst_run_id": sst["run_id"], "sst_script_sha256": sst["script_sha256"],
                         "p0_run_id": p0["run_id"], "p0_script_sha256": p0["script_sha256"],
                         "connected_context_sha256": digest("\n".join(connected_context(job)).encode())},
            "prior_attempts": prior}


def admitted_gate(out, job, record, api, binding):
    """Rebuilt request, the declared provider turn, admission, witness and the gate script."""
    p0 = predecessor(out, job, record, api)
    sst = sst_state(out, job, p0, depth=depth_of(record))
    bundle = bundle_of(record, job, p0, sst, api)
    request_bytes, response_bytes = Path(binding["request"]).read_bytes(), Path(binding["response"]).read_bytes()
    if api.rebuild(bundle).payload != request_bytes:
        raise GlobalRefused("The supplied request is not the one rebuilt from the validated bundle")
    provider = cti.provider_binding(binding["artifacts"], request_bytes, response_bytes, binding["declared"])
    _, context = api.read_request(binding["request"])
    if (context.get("vocabulary") or {}).get("scope") != SCOPE:
        raise GlobalRefused("The request is not a global-scope helper request")
    admission = api.admit(binding["request"], binding["response"])
    if admission.get("request_sha256") != digest(request_bytes) or \
            admission.get("response_sha256") != digest(response_bytes):
        raise GlobalRefused("The admission is not of this request and response")
    if len(admission.get("admitted_for_gate") or []) > max_helpers(record):
        raise GlobalRefused(f"At most {max_helpers(record)} helpers in one batch")
    admitted = [api.candidate(admission, i) for i in admission.get("admitted_for_gate") or []]
    text = (Path(out) / "sst" / sst["export"]["file"]).read_text()       # verified read-only by sst_state
    source = {"sst_run_id": sst["run_id"], "trace_id": sst["trace"]["trace_id"],
              "export_sha256": sst["export"]["sha256"], "request_sha256": digest(request_bytes)}
    parts = cti.gate_parts_at(sst["target"], sst["operand_frames"], text, sst["trace"]["length"],
                              context["vocabulary"]["allowed"], admitted, PREFIX, source, ASSERT_PREFIX,
                              cti.prefix_frames_of(depth_of(record)))
    helpers, witness, plan = parts["helpers"], parts["witness"], parts["plan"]
    effective = gate_context(job, p0.get("helpers", ()))
    script = ("\n".join(cti.gate_lines(effective, witness, plan, GATE_KIND)) + "\n").encode()
    return {"p0": p0, "sst": sst, "bundle": bundle, "request_bytes": request_bytes, "response_bytes": response_bytes,
            "context": context, "provider": provider, "admission": admission, "helpers": helpers,
            "witness": witness, "plan": plan,
            "script": script, "effective_sha256": digest("\n".join(effective).encode())}


def gate_state(out, job, record, api):
    binding = json.loads((Path(out) / "gate" / "binding.json").read_bytes())
    gate = admitted_gate(out, job, record, api, binding)
    stage_dir = Path(out) / "gate"
    if cti.sha(stage_dir / "script.tcl") != digest(gate["script"]):
        raise GlobalRefused("The gate script differs from the one re-derived now")
    result, manifest = cti.reread(stage_dir)
    problems, version = connected_checks(result, manifest, stage_dir / "script.tcl", label(job, "gate"),
                                         jobs=c_jobs(record))
    events = result.get("events") or []
    init_problems, init = cti.init_check(events)
    problems += init_problems + cti.width_check(events, gate["witness"].signals)
    if gate["p0"].get("helpers"):
        problems += helper_roster_problems(events, gate["p0"]["helpers"])
    verdicts = blk.classify(events, gate["plan"], kind=GATE_KIND)
    base = blk.baseline_of(gate["plan"])
    clean = not problems and verdicts[base]["status"] == "covered"
    rows = {}
    for x in gate["helpers"]:
        verdict = verdicts[f"{blk.COVER_PREFIX}{PREFIX}_{x['query']}"]["verdict"]
        rows[x["id"]] = {"query": x["query"], "gate_verdict": verdict, "eligible": clean and verdict == "blocked",
                         "feedback": None if clean and verdict == "blocked" else
                         ("not_blocked" if clean and verdict == "not_blocked" else "gate_inconclusive")}
    gate_record = blk.gate_record(gate["witness"], gate["plan"], verdicts, context_sha256=gate["effective_sha256"],
                                  context_pins={"request_sha256": digest(gate["request_bytes"])}, kind=GATE_KIND)
    gate.update(run_id=result["run_id"], script_sha256=manifest["script_sha256"], jasper_version=version,
                problems=problems, init=init, baseline=verdicts[base]["status"], verdicts=verdicts, rows=rows,
                gate_record=gate_record)
    return gate


def identity_of(record, job, gate, helper):
    row = gate["rows"][helper["id"]]
    query = f"{blk.COVER_PREFIX}{PREFIX}_{helper['query']}"
    bindings, cti_record = gate["bundle"]["bindings"], gate["bundle"]["cti"]
    extra = {}
    if "parent" in record:   # child only; a root identity (and its key) is unchanged
        p = record["parent"]
        extra["refinement"] = {"batch": batch_of(record), "parent_global_run_dir": p["global_run_dir"],
                               "parent_retry_run_id": p.get("retry_run_id"),
                               "assumed_helper_keys": [x["helper_key"] for x in p["assumed_helpers"]]}
    if record.get(SEED_KEY):   # opt-in seed helpers only; a default identity (and its key) is unchanged
        extra["seed_helpers"] = {"sha256": record[SEED_KEY]["sha256"],
                                 "expressions": [x["expression"] for x in record[SEED_KEY]["helpers"]]}
    return {**extra, "scope": SCOPE, "candidate_id": helper["id"], "expression": helper["expression"],
            "expression_sha256": helper["expression_sha256"], "referenced": helper["referenced"],
            "request_sha256": digest(gate["request_bytes"]), "response_sha256": digest(gate["response_bytes"]),
            "request_context_sha256": gate["context"]["context_sha256"],
            "provider": {"declared": gate["provider"]["declared"], "artifact_sha256": gate["provider"]["artifact_sha256"]},
            "context": {"job": str(Path(job).resolve()), "prepared_case_sha256": record["prepared_case_sha256"],
                        "connected_context_sha256": bindings["connected_context_sha256"], "init": "serv.init",
                        "guard_sha256": digest(json_bytes(record["guard"])),
                        "assumptions": list(h.ASSUMPTIONS), "asserts": list(h.TARGETS.values())},
            "source_sha256": gate["context"]["source_sha256"], "code_sha256": digest(json_bytes(record["code"])),
            "p0": {"run_id": bindings["p0_run_id"], "script_sha256": bindings["p0_script_sha256"]},
            "sst": {k: cti_record[k] for k in ("run_id", "trace_id", "length", "export_sha256")},
            "gate": {"run_id": gate["run_id"], "script_sha256": gate["script_sha256"],
                     "witness_sha256": gate["witness"].key(), "check_key": gate["gate_record"]["queries"][query]["check_key"],
                     "effective_context_sha256": gate["effective_sha256"], "baseline": gate["baseline"],
                     "verdict": row["gate_verdict"]}}


def proof_state(out, job, helper):
    stage_dir = Path(out) / f"h-proof-{helper['id']}"
    if not (stage_dir / "call.json").is_file():
        return None
    limits = PROVE_LIMIT.findall((stage_dir / "script.tcl").read_text())
    seconds = h_seconds(int(limits[0])) if len(limits) == 1 else cti.LIMIT
    seeds = run_seeds(out)
    if cti.sha(stage_dir / "script.tcl") != digest(proof_script(job, helper, seconds, seeds)):
        raise GlobalRefused("The helper proof script differs from the one re-derived now")
    result, manifest = cti.reread(stage_dir)
    jobs = h_jobs(flow_record(out))
    problems, version = connected_checks(result, manifest, stage_dir / "script.tcl",
                                         label(job, f"h_proof_{helper['query']}"),
                                         None if seconds == cti.LIMIT else seconds,
                                         None if jobs == cti.BUDGET["engine_jobs"] else jobs)
    events = result.get("events") or []
    problems += cti.roster_problems(events, list(h.TARGETS.values()) + [cti.embedded(helper["assert"])],
                                    list(h.ASSUMPTIONS) + [cti.embedded(x["assume"]) for x in seeds])
    rows = cti.property_rows(events, PROOF_KIND, (helper["assert"], cti.embedded(helper["assert"])))
    status, reason = cti.native_status(rows)
    verdict = "error" if problems else {"proven": "proved_global", "refuted": "refuted_global",
                                        "pending": "pending_global"}.get(status, "error")
    trace = next((e for e in events if e.get("event") == "gh_trace"), None)
    state = {"run_id": result["run_id"], "script_sha256": manifest["script_sha256"], "jasper_version": version,
             "policy": dict(POLICY, prove_seconds=seconds, engine_jobs=jobs),
             "problems": problems, "verdict": verdict, "native_events": rows, "native_problem": reason,
             "trace": trace if verdict == "refuted_global" else None,
             "meaning": "refuted_global: the helper is false in the original design, never an original bug"}
    if seconds != cti.LIMIT:   # opt-in development trigger control only; the default record is unchanged
        state["route"] = SHORT_H_ROUTE
    return state


# --- public API ----------------------------------------------------------------------

def _helper_key(job, workspace, global_run_dir, candidate_id, api=None):
    if api is not None:
        raise TypeError("only the default request API is memoized")
    return (str(Path(job).resolve()), str(Path(workspace).resolve()), str(Path(global_run_dir).resolve()),
            json_bytes(candidate_id), digest((Path(global_run_dir) / "flow.json").read_bytes()))


@native.memoized_revalidation(_helper_key)
def revalidate_helper(job, workspace, global_run_dir, candidate_id, api=None):
    """{identity, helper_key, direct} of one gate-blocked helper, re-derived from original artifacts."""
    api = request_api(api)
    record, flow_job = checked(global_run_dir, api)
    if Path(job).resolve() != flow_job.resolve() or str(Path(workspace).resolve()) != record["workspace"]:
        raise GlobalRefused("The global run belongs to another job or workspace")
    gate = gate_state(global_run_dir, flow_job, record, api)
    helper = next((x for x in gate["helpers"] if x["id"] == candidate_id), None)
    if helper is None or not gate["rows"][candidate_id]["eligible"]:
        raise GlobalRefused(f"{candidate_id} is not an individually blocked helper with a covered baseline")
    identity = identity_of(record, flow_job, gate, helper)
    key = digest(json_bytes(identity))
    direct = proof_state(global_run_dir, flow_job, helper)
    return {"identity": identity, "helper_key": key, "direct": None if direct is None else dict(direct, helper_key=key)}


def certificate(kind, global_run_dir, candidate_id, helper_key, **extra):
    binding = {"global_run_dir": str(global_run_dir), "candidate_id": candidate_id, "helper_key": helper_key}
    return {"kind": kind, "helper_key": helper_key, "binding": binding, **extra}


def verify_certificate(job, workspace, cert, api=None):
    """The validated identity of a direct-global or modular Q=H certificate; refused otherwise."""
    binding = cert.get("binding") or {}
    if binding.get("helper_key") != cert.get("helper_key"):
        raise GlobalRefused("The certificate and its binding name different helper keys")
    revalidated = revalidate_helper(job, workspace, binding["global_run_dir"], binding["candidate_id"], api)
    if revalidated["helper_key"] != cert.get("helper_key"):
        raise GlobalRefused("The certificate names another helper identity")
    if cert.get("kind") == "direct_global":
        if (revalidated["direct"] or {}).get("verdict") != "proved_global":
            raise GlobalRefused("The helper has no direct global proof")
        if "route" in cert and cert["route"] != revalidated["direct"].get("route"):
            raise GlobalRefused("The direct certificate's route differs from its direct proof record")
        return revalidated["identity"]
    if cert.get("kind") == "modular_q_eq_h":
        verify_modular = getattr(native, "verify_modular", None)
        if not callable(verify_modular):
            raise GlobalRefused("serv_hierarchy_native.verify_modular is not integrated")
        if verify_modular(job, workspace, cert) != revalidated["identity"]:
            raise GlobalRefused("The modular certificate does not return this helper identity")
        return revalidated["identity"]
    raise GlobalRefused(f"Unknown certificate kind {cert.get('kind')!r}")


# --- verbs ---------------------------------------------------------------------------

def init(job, workspace, out, api=None, parent=None, helper_objective="default", sst_depth=cti.SST_DEPTH,
         h_proof_jobs=None, h_batch_cap=None, batch=None, anomaly_listing=None, seed_helpers=None,
         consumer_jobs=None, drive_past_p0=False):
    """A root run, or (`parent`) the one child batch of a completed root run, in its own fresh directory.

    `helper_objective` other than "default" and `sst_depth` other than 2 are pinned in flow.json and
    carried by this run's SST, bundle and gate. `h_batch_cap` with `batch` (opt-in, both or neither, with
    `parent`): batch `batch` of at most `h_batch_cap`, pinned in flow.json (chain_basis). `anomaly_listing`
    (opt-in, one of ANOMALY_LISTINGS) is pinned in flow.json; a later batch must state its parent's setting.
    `seed_helpers` (opt-in, a seed file path) is pinned in flow.json; a later batch must state the same content.
    `consumer_jobs` (opt-in, one of CONSUMER_JOBS; 2 is the default and writes nothing) is pinned in flow.json; a later
    batch must state its parent's setting. `drive_past_p0` (opt-in, with `parent` only): the child's driving target
    skips the targets the root's P0 proved (DRIVE_PAST_P0_KEY, pinned in flow.json)."""
    api = request_api(api)
    if drive_past_p0 is not False and (drive_past_p0 is not True or parent is None):
        raise GlobalRefused("--drive-past-p0-proved starts a child batch: it needs --parent")
    chain = None
    if h_batch_cap is not None or batch is not None:
        if parent is None:
            raise GlobalRefused("--h-batch-cap and --batch start a later batch: they need --parent")
        check_chain(h_batch_cap, batch)
        chain = {"cap": h_batch_cap, "batch": batch}
    if helper_objective not in HELPER_OBJECTIVES:
        raise GlobalRefused(f"helper_objective must be one of {HELPER_OBJECTIVES}, not {helper_objective!r}")
    try:
        cti.sst_depth(sst_depth)
    except cti.Refused as exc:
        raise GlobalRefused(str(exc)) from exc
    # exact type before coalescing: an int 2 is the default (no key written below); 2.0, 8.0 and bools refuse
    if h_proof_jobs is not None and (type(h_proof_jobs) is not int or h_proof_jobs not in H_PROOF_JOBS):
        raise GlobalRefused(f"h_proof_jobs must be an int in {H_PROOF_JOBS}, not {h_proof_jobs!r}")
    if consumer_jobs is not None and (type(consumer_jobs) is not int or consumer_jobs not in CONSUMER_JOBS):
        raise GlobalRefused(f"consumer_jobs must be an int in {CONSUMER_JOBS}, not {consumer_jobs!r}")
    declared_jobs = None if consumer_jobs in (None, cti.BUDGET["engine_jobs"]) else consumer_jobs
    if anomaly_listing is not None and anomaly_listing not in ANOMALY_LISTINGS:
        raise GlobalRefused(f"anomaly_listing must be one of {ANOMALY_LISTINGS} when given, not {anomaly_listing!r}")
    seed = seed_spec(seed_helpers)[0] if seed_helpers is not None else None
    job, out = Path(job).resolve(), Path(out).resolve()
    native.load_case(job)
    if out.exists() or out.is_relative_to(job):
        raise GlobalRefused(f"Use a fresh global run directory outside the job, not {out}")
    basis = None
    if parent is not None:
        basis = parent_basis(parent, api, chain, drive_past_p0)   # every refusal before any write
        parent_dir = Path(basis["binding"]["global_run_dir"])
        if (basis["job"].resolve() != job or basis["record"]["workspace"] != str(Path(workspace).resolve())
                or out.is_relative_to(parent_dir) or parent_dir.is_relative_to(out)):
            raise GlobalRefused("A child batch needs the parent's job and workspace and its own separate directory")
        if basis["record"].get(ANOMALY_KEY) != anomaly_listing:
            raise GlobalRefused(f"A later batch states the parent's anomaly listing "
                                f"({basis['record'].get(ANOMALY_KEY)!r}), not {anomaly_listing!r}")
        if basis["record"].get(CONSUMER_JOBS_KEY) != declared_jobs:
            raise GlobalRefused(f"A later batch states the parent's consumer width "
                                f"({basis['record'].get(CONSUMER_JOBS_KEY)!r}), not {declared_jobs!r}")
        theirs = basis["record"].get(SEED_KEY)
        if (theirs or {}).get("sha256") != (seed or {}).get("sha256"):
            raise GlobalRefused("A later batch states the parent's seed helpers (the same seed file content)")
    guard = guard_pin(job)
    out.mkdir(parents=True)
    record = {"probe": PROBE, "version": VERSION, "scope": SCOPE, "out": str(out), "job": str(job),
              "workspace": str(Path(workspace).resolve()),
              "prepared_case_sha256": native.job_record(job)["prepared_case_sha256"], "guard": guard,
              "code": code_identity(api)}
    if basis is not None:
        record["parent"] = basis["binding"]
    if chain is not None:   # opt-in batch cap only; a stock child's flow.json is unchanged
        record["h_batch_cap"], record["batch"] = chain["cap"], chain["batch"]
    if helper_objective != "default":
        record["helper_objective"] = helper_objective
    if sst_depth != cti.SST_DEPTH:
        record["sst_depth"] = sst_depth
    if h_proof_jobs not in (None, cti.BUDGET["engine_jobs"]):   # opt-in only; a default flow.json is unchanged
        record[H_PROOF_JOBS_KEY] = h_proof_jobs
    if declared_jobs is not None:     # opt-in only; a default flow.json is unchanged
        record[CONSUMER_JOBS_KEY] = declared_jobs
    if anomaly_listing is not None:   # opt-in only; a default flow.json is unchanged
        record[ANOMALY_KEY] = anomaly_listing
    if seed is not None:              # opt-in only; a default flow.json is unchanged
        record[SEED_KEY] = seed
    if drive_past_p0:                 # opt-in only; a stock child's flow.json is unchanged
        record[DRIVE_PAST_P0_KEY] = True
    pin = native.job_record(job).get(h.DRIVING_PROPERTY)
    if pin is not None:   # the job's pin, recorded as evidence and re-checked by checked(); default unchanged
        h.driving_order({h.DRIVING_PROPERTY: pin})
        record[h.DRIVING_PROPERTY] = pin
    native.write_new(out / "flow.json", json_bytes(record))
    return record


def _finish(stage_dir, report):
    native.write_new(Path(stage_dir) / "classification.json", json_bytes(report))
    return report


def p0(out, api=None):
    api = request_api(api)
    record, job = checked(out, api)
    if "parent" in record:
        raise GlobalRefused("A child batch uses its parent's retry as predecessor; it runs no P0")
    stage_dir = cti.stage_path(out, "p0")
    cti.launch(stage_dir, p_script(job, seeds_of(record)), label(job, "p0"), record["workspace"], **c_width(record))
    return _finish(stage_dir, p0_state(out, job))


def sst(out, api=None):
    api = request_api(api)
    record, job = checked(out, api)
    stage_dir = cti.stage_path(out, "sst")
    state = predecessor(out, job, record, api)
    if state["problems"] or state["driving"] is None:
        raise GlobalRefused(f"No natively pending driving target {native.driving_order_of(job)} to query: "
                            f"{state['problems']}")
    depth = depth_of(record)
    cti.launch(stage_dir, sst_script(job, state["driving"], state.get("helpers", ()), depth), label(job, "sst"),
               record["workspace"], **c_width(record))
    return _finish(stage_dir, sst_state(out, job, state, retain=True, depth=depth))


def bundle(out, api=None):
    api = request_api(api)
    record, job = checked(out, api)
    state = predecessor(out, job, record, api)
    result = bundle_of(record, job, state, sst_state(out, job, state, depth=depth_of(record)), api)
    path, data = Path(out) / "request-bundle.json", json_bytes(result)
    if not path.exists():
        native.write_new(path, data)
    elif path.read_bytes() != data:
        raise GlobalRefused("request-bundle.json differs from the bundle re-derived now")
    return result


def gate(out, request, response, artifacts, declared, api=None):
    api = request_api(api)
    record, job = checked(out, api)
    stage_dir = cti.stage_path(out, "gate")
    binding = {"request": str(Path(request).resolve()), "response": str(Path(response).resolve()),
               "artifacts": str(Path(artifacts).resolve()), "declared": dict(declared)}
    prepared = admitted_gate(out, job, record, api, binding)
    if not prepared["helpers"]:
        raise GlobalRefused("No admitted helper: nothing to gate")
    cti.launch(stage_dir, prepared["script"], label(job, "gate"), record["workspace"], **c_width(record))
    native.write_new(stage_dir / "binding.json", json_bytes(binding))
    state = gate_state(out, job, record, api)
    return _finish(stage_dir, {k: state[k] for k in ("run_id", "problems", "init", "baseline", "verdicts", "rows",
                                                     "gate_record", "admission", "provider")})


def h_proof(out, candidate_id, api=None, proof_seconds=None):
    """One direct H proof; `proof_seconds` < 60 is the opt-in labelled short-budget trigger control."""
    seconds = h_seconds(proof_seconds)
    api = request_api(api)
    record, job = checked(out, api)
    stage_dir = cti.stage_path(out, f"h-proof-{candidate_id}")
    state = gate_state(out, job, record, api)
    helper = next((x for x in state["helpers"] if x["id"] == candidate_id), None)
    if helper is None or not state["rows"][candidate_id]["eligible"]:
        raise GlobalRefused(f"{candidate_id} is not a gate-blocked helper; it is not proved")
    script = proof_script(job, helper, seconds, seeds_of(record))
    jobs = h_jobs(record)
    width = {} if jobs == cti.BUDGET["engine_jobs"] else {"jobs": jobs}   # default: the historical call exactly
    if seconds == cti.LIMIT:
        cti.launch(stage_dir, script, label(job, f"h_proof_{helper['query']}"), record["workspace"], **width)
    else:
        cti.launch(stage_dir, script, label(job, f"h_proof_{helper['query']}"), record["workspace"], limit=seconds,
                   **width)
    return _finish(stage_dir, proof_state(out, job, helper))


def retry(out, certificates=(), api=None):
    """Both original targets under certified helpers only; default: this run's direct proofs."""
    api = request_api(api)
    record, job = checked(out, api)
    stage_dir = cti.stage_path(out, "retry")
    if not certificates:
        state = gate_state(out, job, record, api)
        certificates = []
        for x in state["helpers"]:
            if not state["rows"][x["id"]]["eligible"]:
                continue
            revalidated = revalidate_helper(job, record["workspace"], out, x["id"], api)
            if revalidated["direct"] is None:
                raise GlobalRefused(f"Eligible {x['id']} has no direct proof run yet")
            if revalidated["direct"]["verdict"] == "proved_global":
                route = revalidated["direct"].get("route")
                certificates.append(certificate("direct_global", out, x["id"], revalidated["helper_key"],
                                                **({"route": route} if route else {})))
    if "parent" in record:   # a child retry: the parent's certified H first, then this batch's new ones
        if not certificates:
            raise GlobalRefused("No newly certified helper in this batch: the parent retry stands")
        here = Path(out).resolve()
        if any(not isinstance(c, dict) or not isinstance(c.get("binding"), dict)
               or Path(str(c["binding"].get("global_run_dir", ""))).resolve() != here for c in certificates):
            raise GlobalRefused("A child retry adds only this batch's own certificates (root + this one batch)")
        certificates = list(record["parent"]["certificates"]) + list(certificates)
        keys = [c.get("helper_key") for c in certificates]
        if len(set(keys)) != len(keys):
            raise GlobalRefused("A helper identity appears twice in the parent-plus-child certificate union")
    helpers, routes = list(seeds_of(record)), set()   # opt-in seed helpers first; none by default
    for i, cert in enumerate(certificates, 1):
        identity = verify_certificate(job, record["workspace"], cert, api)
        helpers.append({"assume": f"civ_gh_cert_{i}", "expression": identity["expression"],
                        "helper_key": cert["helper_key"], "kind": cert["kind"]})
        binding = cert.get("binding") or {}
        routes.add(binding.get("route"))
        if cert["kind"] == "direct_global":   # a short-budget direct proof is labelled on its own record
            direct = revalidate_helper(job, record["workspace"], binding["global_run_dir"],
                                       binding["candidate_id"], api)["direct"]
            routes.add(direct.get("route"))
    if not learned(helpers):
        raise GlobalRefused("No certified helper: the retry is not launched")
    script = p_script(job, helpers)
    cti.launch(stage_dir, script, label(job, "retry"), record["workspace"], **c_width(record))
    result, manifest = cti.reread(stage_dir)
    problems, version = connected_checks(result, manifest, stage_dir / "script.tcl", label(job, "retry"),
                                         jobs=c_jobs(record))
    events = result.get("events") or []
    problems += cti.roster_problems(events, list(h.TARGETS.values()),
                                    list(h.ASSUMPTIONS) + [cti.embedded(x["assume"]) for x in helpers])
    targets = target_outcomes(events, problems, "proved_under_certified_h")
    report = {
        "run_id": result["run_id"], "jasper_version": version, "problems": problems, "targets": targets,
        "helpers": helpers, "certificates": list(certificates),
        "whole_case_proved": not problems and all(t["outcome"] == "proved_under_certified_h" for t in targets.values()),
        "note": "original_violation: a connected counterexample of an original target under certified helpers, "
                "with its native trace; a pending target stays open"}
    routes = sorted(r for r in routes if r)
    if routes:   # forced development / short-budget trigger control: never natural M2 or evaluation evidence
        report["route"] = routes[0] if len(routes) == 1 else routes
    return _finish(stage_dir, report)


def summary(out):
    out = Path(out)
    report = {"flow": flow_record(out)}
    for path in sorted(out.glob("*/classification.json")):
        report[path.parent.name] = json.loads(path.read_bytes())
    return report


def main(argv=None, api=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    verbs = {name: commands.add_parser(name) for name in ("init", "p0", "sst", "bundle", "gate", "h-proof", "retry",
                                                          "summary")}
    verbs["init"].add_argument("--job", required=True)
    verbs["init"].add_argument("--workspace-root", required=True)
    verbs["init"].add_argument("--parent", help="a completed root global run: start its one second batch")
    verbs["init"].add_argument("--helper-objective", choices=HELPER_OBJECTIVES, default="default",
                               help="helper request objective pinned for this run (default: unchanged requests)")
    verbs["init"].add_argument("--sst-depth", type=int, choices=cti.SST_DEPTHS, default=cti.SST_DEPTH,
                               help="SST depth k pinned for this run: `-sst k`, k - 1 prefix frames (default 2)")
    verbs["init"].add_argument("--h-proof-jobs", type=int, choices=H_PROOF_JOBS,
                               help="engine jobs of this run's direct H proofs only (default 2, unchanged)")
    verbs["init"].add_argument("--consumer-jobs", type=int, choices=CONSUMER_JOBS,
                               help="opt-in: engine jobs of this run's P0, SST, gate and retry (default 2, unchanged)")
    verbs["init"].add_argument("--drive-past-p0-proved", action="store_true",
                               help="opt-in, with --parent: the child's driving target skips targets the root P0 proved")
    verbs["init"].add_argument("--h-batch-cap", type=int, choices=H_BATCH_CAPS,
                               help="opt-in: batches in total (root included); with --parent and --batch")
    verbs["init"].add_argument("--batch", type=int, help="opt-in: this later batch's 1-based index (2..cap)")
    verbs["init"].add_argument("--anomaly-listing", choices=ANOMALY_LISTINGS,
                               help="opt-in: anomaly-listing helper requests (one candidate per anomaly, cap "
                                    f"{ANOMALY_MAX_HELPERS}); a later batch states its parent's setting")
    verbs["init"].add_argument("--seed-helpers", help="opt-in: a seed file of helpers assumed in every native stage "
                                                      "(see the module text); a later batch states the same file")
    for flag in ("request", "response", "artifacts", "model", "effort", "session-id"):
        verbs["gate"].add_argument(f"--{flag}", required=True)
    verbs["h-proof"].add_argument("--candidate", required=True)
    verbs["h-proof"].add_argument("--proof-seconds", type=int,
                                  help="development trigger control only: a shorter direct-H prove limit "
                                       "(1..59 s; default the ordinary 60 s), labelled trigger_control_short_h_budget")
    verbs["retry"].add_argument("--certificate", action="append", default=[], help="certificate JSON file")
    for sub in verbs.values():
        sub.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            output = init(args.job, args.workspace_root, args.out, api, args.parent, args.helper_objective,
                          args.sst_depth, **({"h_proof_jobs": args.h_proof_jobs}
                                             if args.h_proof_jobs is not None else {}),
                          **({"h_batch_cap": args.h_batch_cap, "batch": args.batch}
                             if args.h_batch_cap is not None or args.batch is not None else {}),
                          **({"anomaly_listing": args.anomaly_listing} if args.anomaly_listing is not None else {}),
                          **({"seed_helpers": args.seed_helpers} if args.seed_helpers is not None else {}),
                          **({"consumer_jobs": args.consumer_jobs} if args.consumer_jobs is not None else {}),
                          **({"drive_past_p0": True} if args.drive_past_p0_proved else {}))
        elif args.command == "gate":
            output = gate(args.out, args.request, args.response, args.artifacts,
                          {"model": args.model, "effort": args.effort, "session_id": args.session_id}, api)
        elif args.command == "h-proof":
            output = h_proof(args.out, args.candidate, api,
                             **({"proof_seconds": args.proof_seconds} if args.proof_seconds is not None else {}))
        elif args.command == "retry":
            output = retry(args.out, [json.loads(Path(c).read_bytes()) for c in args.certificate], api)
        elif args.command == "summary":
            output = summary(args.out)
        else:
            output = {"p0": p0, "sst": sst, "bundle": bundle}[args.command](args.out, api)
    except (OSError, ValueError, KeyError) as error:
        print(f"{PROBE} refused: {error}", file=sys.stderr)
        return 1
    print(json.dumps(output, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
