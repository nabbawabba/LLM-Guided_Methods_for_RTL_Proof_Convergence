"""M1 on the reviewed shared Gray vector cut: outer contract, inner provider helpers.

This lane is the requirement-driven BC lane of :mod:`civ.shared_gray_contract_flow`
with exactly one added capability, and it reuses that controller's state
transitions rather than copying them. The start is unchanged: the same fixed
cut of the two provider outputs, the same reachable anchor control, the same
exact connected replay of the spurious prefix, and the same typed vector
contract requirement. The contract is still proved **standalone first** in the
grouped providers under the original environment.

The one new branch is the inner lane. When a standalone contract query is a
*legitimately stalled* result — a clean ordinary query of exactly that contract
target, with a verified provider-group inventory, whose own time limit expired —
this lane may open one bounded private helper attempt inside the provider group:

1. a separate native step query for a counterexample to induction, bound to that
   exact contract property and step trace;
2. one helper requirement carrying the literal contract, the pinned provider
   RTL, the environment, that CTI and the admitted provider vocabulary;
3. at most two returned helpers, each proved **independently** in its own
   ordinary provider session with no assumption of its own;
4. at most one contract retry that assumes only independently certified helpers
   of this same provider context, through the existing transfer gate.

What this lane never does: change the original property, the environment, the
cut, the contract policy or the native budgets of the BC lane; assume an
unproved, refuted or unknown helper; let a helper decide anything about the
original property; export a helper as the contract; or import a helper into the
cut host. Only the contract is ever transferred, and a contract proved with
helpers additionally needs a closed dependency chain to those independently
proved helpers, re-checked from durable bytes at every use.

On this fixed toy the contract usually proves directly. The lane then records
`helper_interaction: no_helper_needed`, which is not an interaction claim.
"""

from dataclasses import asdict
import json
from pathlib import Path

from . import helper_flow
from . import shared_gray_cut as gray
from .facts import FactStatus, ProofContext
from .generation import (
    ASSIGNMENT, CALL, CANDIDATE_PREFIXES, EXPRESSION, FORBIDDEN_TOKENS, HELPER_CANDIDATES,
    RESERVED, SIGNAL, GenerationRequest, digest, unique_object,
)
from .shared_gray_contract_flow import (
    AWAITING, CANDIDATE_KEYS, MAX_TRACE_BYTES, ORIGINAL_UNCHANGED_NOTE,
    PROPERTY_NAMESPACE_NOTE, RESPONSE_KEYS, USAGE_KEYS, VALIDATION_NOTE, ContractFlow, FlowError,
    contract_outcome, gray_events, lock_job, now, rehydrate_evidence, single_trace,
    trace_identity, TRACE_UNAVAILABLE,
)


LANE = "shared_gray_m1_contract_outer_helper_inner"
STATE_FILE = "m1-state.json"
ARTIFACT_PREFIX = "m1"
# The documented cap of the inner lane: one helper batch for one stalled
# contract, at most two helpers in it. The contract loop itself keeps the BC
# budget of two requirement rounds with one candidate each, so a job asks for at
# most two contracts and opens at most one helper batch per contract round.
MAX_HELPERS = 2
MAX_HELPER_BATCHES = 1
PENDING_REASONS = ("time_limit", "per_property_time_limit")
PENDING_STATUSES = ("undetermined", "unprocessed")

HELPER_POLICY = (
    "A provider helper is a private single-cycle invariant of the grouped providers. It is proved "
    "on its own, with no assumption of its own, inside the same provider context; it may then be "
    "assumed only there, only while closing the contract, and only as part of a closed dependency "
    "chain of independently proved helpers. A helper is never renamed into the cut host, never "
    "imported, never exported as the contract and never read as evidence about the original "
    "property. A refuted or unknown helper is discarded and assumed nowhere."
)
STALL_RULE = (
    "A bounded helper attempt may be opened only for a stalled contract: one clean ordinary "
    "provider query of exactly this contract target, with a verified provider-group inventory, "
    "whose own proof time limit expired. A refuted contract, an unusable result (dirty artifacts, "
    "changed sources, a retained slot, an incomplete run, a bounded, SST or helper-mode record, a "
    "foreign context or an unverified inventory) and any unrecognised shape are not stalls: they "
    "open nothing, and the contract stays exactly as the ordinary gate classified it."
)
SST_NOTE = (
    "The step query is read only to find one counterexample to induction. Its record is never a "
    "verdict in this lane: a step result is not a proof of the contract, and this lane asserts "
    "nothing general about what the installed step depth means. Whatever it reports, the contract "
    "keeps the classification its own ordinary standalone query produced."
)
STEP_PROVENANCE_RULE = (
    "A step record is read only from a clean run of this exact query: a completed run with a zero "
    "exit status where one is reported, unchanged sources, no artifact error, no retained slot, no "
    "native error event, a verified same-context provider inventory, and exactly one record whose "
    "property, query kind and step flag are this query's own with helper mode off. A dirty, "
    "incomplete or failing run that still carries a matching step event is unusable, and no "
    "generation is opened from it."
)
CTI_NOTE = (
    "A counterexample to induction of the provider step query: a finite step trace of the "
    "providers that the contract does not exclude by itself. Its length is whatever the tool "
    "exported and is preserved as reported; the step depth is a minimum, not an exact sample "
    "count. It is not a counterexample to the contract, not a counterexample to the original "
    "property, and no evidence about reachability either way."
)
CTI_VS_CEX_NOTE = (
    "This trace is the tool's SST-tagged step trace, not an initialized counterexample. An "
    "initialized counterexample of this lane is untagged and starts in the reset state; this one "
    "is tagged SST and starts in a state constrained only by the design and the step query. "
    "Nothing here may be read as a reachable failure, and nothing here establishes that this "
    "state is unreachable either: a failed induction step says only that the contract alone does "
    "not carry itself across one step."
)
CTI_UNAVAILABLE = (
    "No step trace bound to this exact contract query was retained, so no counterexample to "
    "induction is available. None is reconstructed or invented, no other trace's metadata is "
    "substituted, and the contract simply stays unknown."
)
STEP_UNUSABLE = (
    "the provider step query produced no usable step record for this contract target: it was not "
    "a clean completed run of this exact query with a verified provider inventory, or its record "
    "was not this query's own step record"
)
NO_USABLE_HELPER = (
    "The inner helper attempt produced nothing usable, so the contract stays unknown: not proved "
    "and not refuted. The original property is untouched, and the lane returns to the bounded "
    "contract loop or finishes pending."
)
CONDITIONAL_C_NOTE = (
    "A contract proved while assuming provider helpers is a conditional provider result. It is "
    "never relabelled as a standalone contract proof: it is imported only through the existing "
    "transfer gate, which re-checks that every assumption it used is one of the independently "
    "proved, same-context helpers recorded for this job."
)
RETRY_REFUTED_REASON = (
    "The contract did not hold in the grouped providers even with the certified helpers assumed: "
    "the ordinary native gate recorded an initialized counterexample for exactly this target in "
    "that conditional query. Every assumption it carried was independently proved true of these "
    "providers, so the contract is discarded as false rather than left unknown. This says nothing "
    "about the original property, which is closed only by its own proof or refuted only by an "
    "exact connected replay."
)
RETRY_UNKNOWN_REASON = (
    "The conditional query neither proved nor cleanly refuted the contract: it was pending, "
    "bounded, an SST result, unusable evidence, an unverified provider inventory or an ambiguous "
    "refutation. The contract stays unknown, and the original property is untouched."
)
RETRY_NOT_A_VERDICT = (
    "Only a clean ordinary initialized result of this conditional query is read as a verdict, and "
    "a refutation under certified helpers is a refutation of the contract alone. Any other retry "
    "outcome leaves the contract unknown. In every case the original property is untouched."
)
CERTIFICATE_RULE = (
    "This certificate is re-checked at every use, from these durable bytes plus one narrow "
    "server-side re-read: the candidate is re-admitted under the provider vocabulary; the "
    "recorded provider context must be this job's pinned provider context (whose environment "
    "fingerprint is the digest of the job's own source and controller pins) with that helper's "
    "own target; the recorded native result must be a completed ordinary initialized helper proof "
    "of exactly that target that declares no proof dependency; the recorded provider inventory "
    "must re-parse with an empty assumption roster; the recorded run directory must carry the "
    "recorded native run id; the retained attestation of that run must still exist, still hash to "
    "the recorded digest and still describe the same clean run; and the canonical proof summary "
    "recorded here - that same context, typed result and boundary inventory - must equal the "
    "projection captured inside those retained bytes, so a success-shaped result or inventory "
    "cannot be reused beside a run that produced neither. It is not a defence against an "
    "adversary who rewrites every artifact and every recorded digest together: ordinary stale, "
    "mismatched, swapped and missing records fail closed."
)
CLOSED_CHAIN_NOTE = (
    "The dependency chain of a contract proved with helpers is closed by construction: each helper "
    "was proved in its own session whose assumption roster was empty, so no helper can depend on "
    "the contract or on another helper, and the contract's own assumption roster must be exactly "
    "the certified helper set in the recorded order."
)
BATCH_CAP_NOTE = (
    f"This lane opens at most {MAX_HELPER_BATCHES} helper batch of at most {MAX_HELPERS} helpers "
    "for one stalled contract. There is no further search: after the cap the contract stays "
    "unknown and the bounded contract loop continues."
)
NO_HELPER_NEEDED = "no_helper_needed"
STANDALONE_AFTER_ATTEMPT = "contract_proved_standalone_after_helper_attempt"
INNER_COST_NOTE = (
    "The inner step, helper and retry budgets are recorded separately from the shared BC phase "
    "budgets, which are unchanged. They are a bounded capability setting, not a fairness "
    "measurement, and the number of inner queries is recorded per attempt."
)
DIALECT_FREE_NOTE = (
    "A helper requirement is a helper_candidates task over provider-internal names. It must not "
    "carry the vector contract dialect discriminator: that discriminator selects the grouped "
    "interface contract grammar and belongs only to a contract requirement."
)
GRAMMAR_PRECEDENCE = (
    "This request's own context decides what is legal. context.helper_interface is the complete "
    "list of legal signal names with their declared widths, and context.helper_grammar is the "
    "complete list of legal operators, literal forms and refused constructs. Where any other "
    "wording in this turn is broader — including a backend's generic helper syntax description "
    "that mentions bit or part selects, arithmetic, conditional expressions or function calls — "
    "the narrower rules here win. A candidate outside them is refused by this lane before any "
    "query, which costs a round and proves nothing."
)
HELPER_NAMESPACE_RULE = (
    "Name every signal exactly as context.helper_interface lists it: relative to the elaborated "
    "provider group top, keeping the provider instance path where one is listed, with no "
    "elaborated-top component and no <embedded>:: prefix. Those names are the only legal signals "
    "in a provider helper."
)
CONTRACT_OBLIGATION = (
    "This contract is the obligation being closed. It is already known to be neither proved nor "
    "refuted on its own within its budget in the grouped providers. Do not restate it, weaken it "
    "or propose a different contract: propose separate invariants of the providers that, assumed "
    "together with nothing else, would let this exact contract be proved."
)
HELPER_ACCUMULATION = (
    "Each helper is proved on its own and recorded as its own certificate. Helpers are never "
    "chained: no helper may be assumed while proving another helper."
)
HELPER_REASONS = {
    "proved": (
        "The helper held on its own in the grouped providers, with an empty assumption roster, so "
        "it is certified and may be assumed while closing the contract."
    ),
    "refuted": (
        "The helper did not hold in the grouped providers: the ordinary native gate recorded an "
        "initialized counterexample for exactly this helper, so it is discarded and assumed "
        "nowhere. This says nothing about the contract and nothing about the original property."
    ),
    "not_proved": (
        "The helper was neither proved nor cleanly refuted: pending, bounded, an SST result, "
        "helper-mode, unusable evidence or an unverified provider inventory. It is unknown and is "
        "never assumed."
    ),
}
HELPER_REFUTED_NOTE = (
    "A refuted provider helper refutes neither the contract nor the original property. It only "
    "removes that one candidate invariant."
)


# --- classification of a stalled contract and of one step query ----------------

def stall_classification(evidence, context, group, result):
    """Is this the one legitimate stall a bounded helper attempt may open?

    Only a clean ordinary provider query of exactly this contract target, with a
    verified provider-group inventory, whose own time limit expired, is a stall.
    Everything else is `unusable`: it opens nothing and claims nothing.
    """
    if group is None or not gray.clean_ordinary_result(evidence, context, gray.CONTRACT_KIND):
        return "unusable"
    if evidence.verdict() is not FactStatus.PENDING:
        return "unusable"
    record = gray.ordinary_property(result.get("events", ()), context, gray.CONTRACT_KIND) or {}
    if (
        evidence.raw_reason not in PENDING_REASONS
        or evidence.status not in PENDING_STATUSES
        or evidence.status != evidence.validity
        or record.get("status") != evidence.status
        # A query that expired reports no counterexample trace of its own.
        or record.get("trace_id")
    ):
        return "unusable"
    return "stalled"


def clean_native_run(result):
    """Result-level cleanliness every record this lane reads must have.

    The typed ordinary gate of `civ.shared_gray_cut` applies the same
    requirements to a verdict; a step record carries no typed evidence, so the
    same cleanliness is required here before it is read at all.
    """
    if not isinstance(result, dict):
        return False
    events = result.get("events", ())
    return (
        result.get("outcome") == "completed"
        # A zero exit status is required wherever the runner reports one.
        and result.get("returncode", 0) == 0
        and not result.get("error")
        and not result.get("artifact_errors")
        and result.get("retained_slot") is None
        and result.get("sources_changed") is False
        and all(
            isinstance(event, dict) and event.get("event") != "tool_error" for event in events
        )
    )


def sst_record(result, context, kind=gray.SST_KIND):
    """The one step record of this clean provider query, or None.

    A step record is never a verdict here, and it is only read from a clean run
    of this exact query: a dirty, incomplete or failing run that still carries a
    matching step event is unusable. The tool's own step flag must be set and
    the helper flag clear, so an ordinary or helper-mode record can never be
    read as a step record, and a step record can never be read as a verdict.
    """
    if not clean_native_run(result):
        return None
    records = [
        event for event in result.get("events", ())
        if isinstance(event, dict) and event.get("event") == "property"
        and event.get("property") == context.target and event.get("query_kind") == kind
    ]
    if len(records) != 1:
        return None
    record = records[0]
    if record.get("sst") != "1" or record.get("helper") != "0":
        return None
    return record


def cti_identity(context, record):
    """The export identity this step query licenses, or None.

    A step query may report several traces, so no single trace id is required
    here; the chosen one must be an integer the query itself reported. The
    recorded trace length is deliberately not compared: this lane has not
    established that the step trace length and the property record's
    trace_length are the same quantity.
    """
    ids = str(record.get("trace_id", "")).split()
    if not ids or any(not identifier.isdigit() for identifier in ids):
        return None
    return {
        "property": context.target, "trace_id": None, "query_trace_ids": ids,
        "query_trace_length": None, "query_kind": gray.SST_KIND, "expected_tag": "SST",
        "step_reason": record.get("raw_reason"),
    }


def readable_trace(record, limit=MAX_TRACE_BYTES):
    """The exact retained trace text of a bound export, or None and a reason."""
    try:
        raw = Path(record["waveform_path"]).read_bytes()
    except (OSError, KeyError, TypeError) as error:
        return None, f"the retained step trace could not be read: {error}"
    if digest(raw) != record.get("waveform_sha256"):
        return None, "the retained step trace changed after it was recorded"
    if len(raw) > limit:
        return None, f"the retained step trace is larger than the {limit} byte request limit"
    try:
        return raw.decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "the retained step trace is not decodable text"


def cti_summary(record):
    """A compact summary of one step-trace record for prompt feedback.

    The full record, including the bounded preview and the retained waveform
    identity, stays in the durable attempt. Nothing is summarised beyond these
    recorded fields.
    """
    if not record:
        return None
    return {
        key: record[key] for key in (
            "availability", "reason", "error", "native_trace_id", "native_length",
            "waveform_sha256", "step_reason", "note", "provenance",
        ) if key in record
    }


def helper_outcome(evidence, context, group):
    """Classify one independent helper query through the ordinary native gate."""
    # An inventory with any assumption roster is not an independent proof. The
    # inventory parser already refuses it, so `group` is None in that case; the
    # explicit check keeps the requirement visible here.
    if group is None or group.assume_tails:
        return "not_proved"
    if gray.proved(evidence, context, gray.HELPER_KIND):
        return "proved"
    if gray.cut_classification(evidence, context, gray.HELPER_KIND) == "cex":
        return "refuted"
    return "not_proved"


# --- the helper requirement ----------------------------------------------------

def helper_interface():
    """The exact legal helper vocabulary of this pinned provider elaboration."""
    return {
        "namespace": "provider_group_internal_names",
        "elaborated_group_top": gray.GROUP_TOP,
        "provider_instances": [
            {"instance": instance, "module": module, "output_net": net}
            for instance, module, net in gray.GROUP_PORTS
        ],
        "signals": [
            {"name": name, "width": width, "signedness": "unsigned", "kind": kind}
            for name, width, kind in gray.HELPER_SIGNALS
        ],
        "refused": [{"name": name, "reason": reason} for name, reason in gray.HELPER_REFUSED],
        "no_alias": gray.HELPER_NO_ALIAS_NOTE,
        "rule": HELPER_NAMESPACE_RULE,
        "precedence": GRAMMAR_PRECEDENCE,
        "property_namespace": {
            "original_target": gray.ORIGINAL_TARGET,
            "note": PROPERTY_NAMESPACE_NOTE,
        },
        "validation": VALIDATION_NOTE,
    }


def helper_grammar():
    """State the admitted helper token vocabulary without naming any invariant."""
    return {
        "shape": "one single-cycle Boolean expression, no temporal or sequence operators",
        "max_characters": gray.MAX_EXPRESSION,
        "operators": ["==", "!=", "&&", "||", "!", "~", "^", "&", "|", ">>", "<<", "(", ")"],
        "literals": [
            "24-bit vector constants written 24'h<hex> or 24'b<bits>",
            "one-bit constants written 1'b0 or 1'b1",
            "a bare shift amount from 1 to 23",
        ],
        "refused": [
            "any signal outside context.helper_interface", "bit or part selects",
            "function calls", "assignments", "comments", "implication or sequence operators",
            "SVA properties, assertions, assumptions and any Tcl",
        ],
        "sampling": (
            "A helper is checked at every posedge clk sample of the provider group under the "
            "original reset expression, exactly like the contract."
        ),
        "rule": HELPER_POLICY,
        "precedence": GRAMMAR_PRECEDENCE,
    }


def build_helper_request(
    state, sources, candidate, context, cti, trace_text, prior_helpers, prior_contracts,
):
    """Build one helper requirement. It carries no candidate invariant at all."""
    request_context = {
        "sources": sources,
        "target": {
            "kind": "provider_interface_contract",
            "contract_property": context.target,
            "contract_expression": candidate.expression,
            "contract_candidate_id": candidate.candidate_id,
            "contract_signals": list(candidate.signals),
            "obligation": CONTRACT_OBLIGATION,
            "original_property": "@(posedge clk) !bad",
            "original_target": gray.ORIGINAL_TARGET,
            "original_target_status": ORIGINAL_UNCHANGED_NOTE,
        },
        "environment": {
            "fingerprint": state["environment"],
            "elaborated_top": gray.GROUP_TOP,
            "free_primary_inputs": list(gray.FREE_INPUTS),
            "reset_semantics": gray.RESET,
            "reset_during_verification": gray.RESET_ANCHOR_REFUSED,
            "sampling": "every posedge clk sample of the initialized provider group",
            "added_assumptions": "none",
        },
        "clock": "posedge clk",
        "reset": gray.RESET,
        "trace": {
            "kind": "provider_step_counterexample_to_induction",
            "tag": "SST",
            "note": CTI_NOTE,
            "distinction": CTI_VS_CEX_NOTE,
            "trace_id": cti.get("native_trace_id"),
            "trace_length": cti.get("native_length"),
            "trace_length_note": (
                "The exported length as the tool reported it. The step depth is a minimum, so "
                "this trace is not guaranteed to be any particular number of samples."
            ),
            "step_query": {"query_kind": gray.SST_KIND, "reason": cti.get("step_reason"),
                           "note": SST_NOTE, "provenance": STEP_PROVENANCE_RULE},
            "waveform_sha256": cti.get("waveform_sha256"),
            "vcd": trace_text,
        },
        "helper_interface": helper_interface(),
        "helper_grammar": helper_grammar(),
        "signal_naming": helper_flow.signal_naming(gray.GROUP_TOP, context.target, trace_text),
        "prior_helper_checks": prior_helpers,
        "prior_contract_attempts": prior_contracts,
        "response_rules": {
            "candidates": f"zero to {MAX_HELPERS}: an empty candidates array is a valid answer",
            "max_candidates": MAX_HELPERS,
            "candidate_id_prefix": CANDIDATE_PREFIXES[HELPER_CANDIDATES],
            "fields": sorted(CANDIDATE_KEYS),
            "signals": "exactly the interface names your expression references",
        },
        "helper_policy": HELPER_POLICY,
        "accumulation": HELPER_ACCUMULATION,
    }
    return GenerationRequest.create(
        instructions=(
            "The interface contract above is being proved in the grouped providers on its own. It "
            "was neither proved nor refuted within its budget, and the step query returned the "
            "counterexample to induction in context.trace: a finite step trace of these providers "
            "that the contract alone does not exclude, of whatever length the tool exported. It "
            "is not known to be reachable from the initialized state, and it is not known to be "
            "unreachable either. Propose at most two unproved single-cycle invariants of these "
            "providers that would block that step while remaining true of every reachable "
            "provider state. Each invariant will be proved on its own in the provider group, with "
            "no other invariant assumed, before anything is used; one that does not hold there is "
            "discarded, and one that is left unknown is never assumed. Use only the names, widths "
            "and operators given in context.helper_interface and context.helper_grammar, which "
            "override any broader syntax described elsewhere in this turn; keep the contract, the "
            "environment, the reset and the original property unchanged; and return zero to two "
            "candidates, each with an h_ id, the expression, a rationale and the signals it "
            "references. The tool elaborates your text unchanged."
        ),
        context=request_context,
        max_candidates=MAX_HELPERS,
        task=HELPER_CANDIDATES,
    )


# --- helper response admission -------------------------------------------------

def audit_helper_request_payload(payload):
    """Re-read the helper request bytes themselves, not the in-memory label."""
    try:
        record = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise FlowError(f"The recorded request is not readable JSON: {error}") from error
    if not isinstance(record, dict) or record.get("schema_version") != 1:
        raise FlowError("The recorded request has an unsupported schema")
    if record.get("task") != HELPER_CANDIDATES:
        raise FlowError("The recorded request is not a provider helper requirement")
    if record.get("max_candidates") != MAX_HELPERS:
        raise FlowError("The recorded request does not carry this lane's helper budget")
    context = record.get("context")
    if not isinstance(context, dict) or "helper_interface" not in context:
        raise FlowError("The recorded request does not declare the provider helper interface")
    if "contract_dialect" in context:
        raise FlowError(
            "A helper requirement must not declare the vector contract dialect: " + DIALECT_FREE_NOTE
        )
    return record


def admit_helper_response(request, payload):
    """Admit at most two provider helpers under the audited provider vocabulary.

    The shared safety floor, envelope and identifier rules of the generation
    task are applied here, followed by this lane's own provider vocabulary. The
    task and budget are re-read from the request bytes first, so a relabelled
    request cannot route a contract answer into the helper lane or the reverse.
    """
    if request.task != HELPER_CANDIDATES or request.max_candidates != MAX_HELPERS:
        raise FlowError("A helper response must answer one provider helper requirement")
    audit_helper_request_payload(request.payload)
    record = json.loads(payload.decode("utf-8"), object_pairs_hook=unique_object)
    if (
        not isinstance(record, dict) or "candidates" not in record
        or record.keys() - RESPONSE_KEYS
    ):
        raise FlowError("Response must contain candidates and only documented metadata")
    metadata = {}
    for key, field in (("model_id", "model_id"), ("backend_id", "reported_backend_id")):
        if key in record:
            value = record[key]
            if not isinstance(value, str) or not value.strip():
                raise FlowError(f"{key} must be nonempty text")
            metadata[field] = value
    if "usage" in record:
        usage = record["usage"]
        if (
            not isinstance(usage, dict) or usage.keys() - USAGE_KEYS
            or any(type(count) is not int or count < 0 for count in usage.values())
        ):
            raise FlowError("Usage must contain only nonnegative integer token counts")
        metadata["usage"] = tuple(sorted(usage.items()))
    records = record["candidates"]
    if not isinstance(records, list) or len(records) > MAX_HELPERS:
        raise FlowError(f"Response must contain at most {MAX_HELPERS} helpers")
    candidates = []
    for entry in records:
        if not isinstance(entry, dict) or entry.keys() != CANDIDATE_KEYS:
            raise FlowError(
                "A helper candidate must contain exactly " + ", ".join(sorted(CANDIDATE_KEYS))
            )
        expression, signals = entry["expression"], entry["signals"]
        if (
            not isinstance(expression, str) or not expression.strip()
            or EXPRESSION.fullmatch(expression) is None or RESERVED.search(expression)
            or CALL.search(expression) or ASSIGNMENT.search(expression)
            or any(token in expression for token in FORBIDDEN_TOKENS)
        ):
            raise FlowError("Expression is outside the shared single-cycle generation grammar")
        if (
            not isinstance(signals, list) or not signals
            or any(not isinstance(name, str) or SIGNAL.fullmatch(name) is None for name in signals)
            or len(set(signals)) != len(signals)
        ):
            raise FlowError("Signals must be unique hierarchical names")
        try:
            candidates.append(gray.admit_helper(
                expression, candidate_id=entry["id"], rationale=entry["rationale"],
                signals=signals,
            ))
        except ValueError as error:
            raise FlowError(str(error)) from error
    if len({item.candidate_id for item in candidates}) != len(candidates):
        raise FlowError("Duplicate helper candidate ids in one response")
    if len({item.expression for item in candidates}) != len(candidates):
        raise FlowError("Duplicate helper expressions in one response")
    return tuple(candidates), metadata


# --- certified helper links ----------------------------------------------------

def recorded_contract(record):
    """Rebuild and re-admit one recorded contract candidate."""
    try:
        data = dict(record)
        data["signals"] = tuple(data.get("signals", ()))
        candidate = gray.VectorCandidate(**data)
    except TypeError as error:
        raise FlowError(f"The recorded contract candidate is unreadable: {error}") from error
    if gray.readmit_candidate(candidate) != candidate:
        raise FlowError("The recorded contract candidate is not an admitted expression")
    return candidate


NATIVE_IDENTITY_KEYS = {
    "run_id", "run_dir", "query_kind", "target", "script_sha256", "attestation_path",
    "attestation_sha256",
}


def native_identity(record, target, kind):
    """The exact native run identity one certificate pins, from a phase record.

    The run directory and the run id are different fields of the same run, so
    they are bound by the directory basename rather than compared as equals.
    """
    identity = {
        "run_id": record.get("run_id"), "run_dir": record.get("run_dir"),
        "query_kind": record.get("query_kind"), "target": record.get("target"),
        "script_sha256": record.get("expected_script_sha256"),
        "attestation_path": record.get("attestation_path"),
        "attestation_sha256": record.get("attestation_sha256"),
    }
    missing = sorted(
        key for key, value in identity.items() if not isinstance(value, str) or not value
    )
    if missing:
        raise FlowError("The native record is missing its " + ", ".join(missing))
    if identity["query_kind"] != kind or identity["target"] != target:
        raise FlowError("The native record is not this query's own result")
    if Path(identity["run_dir"]).name != identity["run_id"]:
        raise FlowError("The native run directory does not carry its own run id")
    return identity


def checked_identity(record, target, evidence, kind=gray.HELPER_KIND):
    """Re-check one recorded native identity against its own stored result."""
    identity = record.get("native")
    if not isinstance(identity, dict) or set(identity) != NATIVE_IDENTITY_KEYS:
        raise FlowError("A recorded certificate carries no native run identity")
    if any(not isinstance(value, str) or not value for value in identity.values()):
        raise FlowError("A recorded native run identity is incomplete")
    if identity["query_kind"] != kind or identity["target"] != target:
        raise FlowError("A recorded native run is not this helper's own query")
    if identity["run_id"] != evidence.run_id:
        raise FlowError("A recorded native run id differs from the recorded result")
    if Path(identity["run_dir"]).name != evidence.run_id:
        raise FlowError("A recorded native run directory does not carry its own run id")
    if record.get("run") != identity["run_dir"]:
        raise FlowError("A recorded helper run differs from its own native run directory")
    return identity


def certified_links(records, environment, *, exclude_expression, recheck):
    """Rebuild typed helper links from durable certificates, re-checking each.

    A certificate is usable only when its candidate re-admits under the provider
    vocabulary, its recorded provider context is this job's pinned provider
    context with that helper's own target, its recorded native result is a clean
    completed ordinary initialized helper proof of exactly that target that
    declares no proof dependency, its recorded provider inventory re-parses with
    an empty assumption roster, its recorded run directory carries its recorded
    native run id, `recheck` still finds that retained native run, and the
    canonical proof summary it was recorded with equals the one that run
    captured. A certificate that fails any of these is refused outright rather
    than skipped: a job may not quietly proceed with a subset it could not
    re-check.
    """
    links, runs, targets = [], set(), set()
    for record in records:
        if not isinstance(record, dict):
            raise FlowError("A recorded helper certificate is not a record")
        candidate = gray.readmit_helper_record(record.get("candidate"))
        target = gray.helper_target(candidate.expression)
        context = gray.group_context(environment, target)
        if record.get("target") != target:
            raise FlowError("A recorded helper certificate names a different native target")
        try:
            recorded_context = ProofContext(**record.get("context", {}))
        except (TypeError, KeyError, ValueError) as error:
            raise FlowError(f"A recorded helper context is unreadable: {error}") from error
        if recorded_context != context:
            raise FlowError("A recorded helper was not proved in this provider context")
        if candidate.expression == exclude_expression:
            raise FlowError("A private helper must not be the contract itself")
        stored = record.get("evidence")
        # An explicitly conditional or cyclic result must never be rebuilt as an
        # independent one, so the declaration is refused before rehydration.
        if not isinstance(stored, dict) or stored.get("dependencies"):
            raise FlowError(
                "A recorded helper result declares proof dependencies, so it is not an "
                "independent helper proof"
            )
        try:
            evidence = rehydrate_evidence(stored)
        except (TypeError, KeyError, ValueError) as error:
            raise FlowError(f"A recorded helper result is unreadable: {error}") from error
        if evidence.dependencies:
            raise FlowError("A recorded helper result declares proof dependencies")
        if not gray.proved(evidence, context, gray.HELPER_KIND):
            raise FlowError("A recorded helper has no completed ordinary native proof event")
        identity = checked_identity(record, target, evidence)
        try:
            retained = recheck(dict(identity))
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise FlowError(
                f"A recorded helper native run no longer re-checks: {error}"
            ) from error
        # The run identity alone would let a success-shaped result and boundary
        # be reused beside a retained run that produced neither, so the stored
        # projection must equal the one captured with that run's own bytes.
        summary = gray.proof_summary(evidence, record.get("events", ()), context)
        captured = (retained or {}).get("proof_summary")
        if not isinstance(captured, dict):
            raise FlowError(
                "The retained native run carries no proof summary to re-check this "
                "certificate against"
            )
        if captured != summary:
            raise FlowError(
                "The recorded proof summary is not the one the retained native run "
                "captured: its context, typed result or boundary records differ"
            )
        group = gray.parse_group_boundary(record.get("events", ()), target)
        if group.assume_tails:
            raise FlowError("A recorded helper proof assumed something of its own")
        run = record.get("run")
        if not run or not isinstance(run, str):
            raise FlowError("A recorded helper certificate has no native run")
        if run in runs or target in targets:
            raise FlowError("A certified provider helper is recorded more than once")
        runs.add(run)
        targets.add(target)
        links.append(gray.HelperLink(
            candidate.expression, None, run, context, evidence, candidate,
        ))
    return tuple(links)


# --- the lane ------------------------------------------------------------------

class M1ContractFlow(ContractFlow):
    """The BC lane plus one bounded private provider-helper attempt."""

    lane = LANE
    state_file = STATE_FILE
    artifact_prefix = ARTIFACT_PREFIX
    phase_keys = ContractFlow.phase_keys + (
        "helper_status", "sst_reason", "clean_run", "assumed_support",
    )

    def extra_state(self):
        return {
            "helper_policy": HELPER_POLICY,
            "stall_rule": STALL_RULE,
            "max_helpers_per_batch": MAX_HELPERS,
            "max_helper_batches": MAX_HELPER_BATCHES,
            "batch_cap": BATCH_CAP_NOTE,
            "inner_limits": self.stages.inner_limits(),
            "inner_cost_note": INNER_COST_NOTE,
            "helper_interaction": "none_yet",
            "helper_rounds": [], "certified_helpers": [], "support_in_use": {},
        }

    # -- opening the inner attempt ---------------------------------------------

    def helper_attempt(self, state):
        """The helper attempt already opened for this contract round, or None."""
        for entry in state["helper_rounds"]:
            if entry["round"] == state["round"]:
                return entry
        return None

    def stalled_contract(
        self, state, candidate, context, evidence, group, result, record, status, feedback,
    ):
        """Only a legitimately stalled contract opens the bounded inner attempt."""
        classification = stall_classification(evidence, context, group, result)
        feedback.update(
            stall_classification=classification, stall_rule=STALL_RULE,
            helper_policy=HELPER_POLICY, helper_attempt=None,
        )
        if status != "not_proved" or classification != "stalled":
            return self.refine(state, "contract_not_proved", feedback)
        if self.helper_attempt(state) is not None:
            feedback["helper_attempt"] = {
                "status": "batch_cap_reached", "cap": MAX_HELPER_BATCHES, "note": BATCH_CAP_NOTE,
            }
            return self.refine(state, "contract_not_proved", feedback)
        attempt = {
            "round": state["round"], "contract_target": context.target,
            "candidate": asdict(candidate), "contract_run": record.get("run_id"),
            "stall": {
                "classification": classification, "native_status": evidence.status,
                "native_reason": evidence.raw_reason, "rule": STALL_RULE,
            },
            "status": "step_query", "batches": [], "cti": None,
        }
        state["helper_rounds"].append(attempt)
        state["helper_interaction"] = "helper_attempted"
        self.checkpoint(state)
        return self.step_query(state, candidate, context, attempt, feedback)

    def step_query(self, state, candidate, context, attempt, feedback):
        """One separate provider step query, read only for a bound CTI."""
        result, group, record = self.stages.provider_sst(candidate)
        step = sst_record(result, context)
        self.phase(state, "provider_sst", None, record, result,
                   sst_reason=None if step is None else step.get("raw_reason"),
                   sst_note=SST_NOTE, step_provenance=STEP_PROVENANCE_RULE,
                   clean_run=clean_native_run(result),
                   boundary=asdict(group) if group else None)
        if group is None or step is None:
            return self.abandon(state, attempt, feedback, "step_query_unusable", {
                "availability": "unavailable", "reason": STEP_UNUSABLE, "note": CTI_UNAVAILABLE,
                "provenance": STEP_PROVENANCE_RULE,
            })
        identity = cti_identity(context, step)
        if identity is None:
            return self.abandon(state, attempt, feedback, "cti_unavailable", {
                "availability": "unavailable", "note": CTI_UNAVAILABLE,
                "reason": "the step query reported no integer trace identity",
            })
        try:
            cti = self.stages.group_cti(
                result, f"provider-cti-round-{state['round']}", identity,
            )
        except (OSError, ValueError) as error:
            return self.abandon(state, attempt, feedback, "cti_unavailable", {
                "availability": "export_failed", "error": str(error), "note": CTI_UNAVAILABLE,
            })
        cti = dict(cti, trace_identity=identity, step_reason=step.get("raw_reason"),
                   step_note=SST_NOTE)
        attempt["cti"] = cti
        if cti.get("availability") != "exported":
            cti = dict(cti, note=CTI_UNAVAILABLE)
            attempt["cti"] = cti
            return self.abandon(state, attempt, feedback, "cti_unavailable", cti)
        text, problem = readable_trace(cti)
        if text is None:
            cti = dict(cti, availability="unavailable", reason=problem, note=CTI_UNAVAILABLE)
            attempt["cti"] = cti
            return self.abandon(state, attempt, feedback, "cti_unavailable", cti)
        return self.helper_requirement(state, candidate, context, attempt, cti, text, feedback)

    def abandon(self, state, attempt, feedback, status, record):
        """No usable inner attempt: stay unknown and return to the contract loop."""
        attempt["status"] = status
        feedback["helper_attempt"] = {
            "status": status, "cti": cti_summary(record), "note": NO_USABLE_HELPER,
        }
        self.checkpoint(state)
        return self.refine(state, "contract_not_proved", feedback)

    def prior_helpers(self, state):
        """Every helper this job already checked, for the next requirement."""
        return [
            {key: helper[key] for key in (
                "candidate", "status", "reason", "native_status", "native_reason",
                "counterexample", "certificate_error",
            ) if key in helper}
            for attempt in state["helper_rounds"]
            for batch in attempt["batches"]
            for helper in batch["helpers"]
        ]

    def helper_requirement(self, state, candidate, context, attempt, cti, text, feedback):
        """Write one bounded helper requirement and wait for exactly one batch."""
        batch = len(attempt["batches"]) + 1
        if batch > MAX_HELPER_BATCHES:
            return self.abandon(state, attempt, feedback, "batch_cap_reached", attempt["cti"])
        request = build_helper_request(
            state, self.stages.sources(), candidate, context, cti, text,
            self.prior_helpers(state), state["feedback"],
        )
        path = self.job / f"{self.artifact_prefix}-helper-request-{state['round']}-{batch}.json"
        with path.open("xb") as stream:
            stream.write(request.payload)
        sha256 = digest(request.payload)
        state["requests"].append({
            "round": state["round"], "path": str(path), "sha256": sha256,
            "task": HELPER_CANDIDATES, "reason": "contract_stalled", "created_utc": now(),
        })
        attempt["batches"].append({
            "batch": batch, "request_path": str(path), "request_sha256": sha256,
            "status": "awaiting_response", "helpers": [],
        })
        attempt["status"] = "awaiting_helpers"
        attempt["contract_feedback"] = feedback
        state.update(
            stage=AWAITING, request=str(path), request_sha256=sha256,
            pending_task=HELPER_CANDIDATES, pending_max_candidates=MAX_HELPERS,
            outcome="pending", reason="awaiting_helper_candidates",
        )
        return self.checkpoint(state)

    # -- resuming one helper batch ---------------------------------------------

    def resume(self, response_path, request_sha256, response_origin):
        """Dispatch on the task of the pending requirement, then bind it strictly."""
        if self.read_state().get("pending_task") == HELPER_CANDIDATES:
            return self.resume_helpers(response_path, request_sha256, response_origin)
        return super().resume(response_path, request_sha256, response_origin)

    def resume_helpers(self, response_path, request_sha256, response_origin):
        with lock_job(self.job):
            state = self.read_state()
            self.check_resumable(state)
            if state.get("pending_task") != HELPER_CANDIDATES:
                raise FlowError("This job is not awaiting provider helper candidates")
            attempt = self.helper_attempt(state)
            if attempt is None or not attempt["batches"]:
                raise FlowError("This job has no open provider helper batch")
            batch = attempt["batches"][-1]
            if (
                batch["status"] != "awaiting_response"
                or batch["request_sha256"] != state["request_sha256"]
                or batch["request_path"] != state["request"]
            ):
                raise FlowError("The open helper batch does not match the pending request")
            payload, response = self.bind_response(state, response_path, request_sha256)
            request = GenerationRequest(payload, MAX_HELPERS, HELPER_CANDIDATES)
            record = self.begin_attempt(
                state, response, response_origin,
                f"helper-round-{state['round']}-batch-{batch['batch']}",
            )
            candidates, metadata, error = (), {}, None
            try:
                candidates, metadata = admit_helper_response(request, response)
            except (FlowError, ValueError) as problem:
                error = str(problem)
            self.record_admission(
                state, record, request, response, response_origin, tuple(candidates), metadata,
                error,
            )
            batch.update(
                status="processing", response_origin=response_origin,
                response_sha256=record["response_sha256"], admission_error=error,
            )
            self.checkpoint(state)
            if error is not None:
                return self.close_batch(state, attempt, batch, "helper_batch_rejected", error)
            if not candidates:
                return self.close_batch(
                    state, attempt, batch, "empty_helper_batch",
                    "The response offered no provider helper",
                )
            return self.prove_helpers(state, attempt, batch, candidates)

    def close_batch(self, state, attempt, batch, status, reason):
        """Record why this batch produced nothing and return to the contract loop."""
        batch.update(status=status, reason=reason)
        attempt["status"] = status
        feedback = dict(attempt.get("contract_feedback") or {
            "round": state["round"], "status": "not_proved",
            "expression": attempt["candidate"]["expression"],
            "candidate_id": attempt["candidate"]["candidate_id"],
            "original_target": ORIGINAL_UNCHANGED_NOTE,
        })
        feedback["helper_attempt"] = {
            "status": status, "reason": reason, "cti": cti_summary(attempt["cti"]),
            "helpers": batch["helpers"], "note": NO_USABLE_HELPER,
        }
        self.checkpoint(state)
        return self.refine(state, "contract_not_proved", feedback)

    # -- independent helper proofs and the one bounded contract retry ----------

    def prove_helpers(self, state, attempt, batch, candidates):
        """Prove each returned helper on its own, then retry the contract once."""
        for index, candidate in enumerate(candidates):
            target = gray.helper_target(candidate.expression)
            context = gray.group_context(self.stages.environment, target)
            evidence, group, result, record = self.stages.helper(candidate)
            status = helper_outcome(evidence, context, group)
            self.phase(state, "provider_helper", evidence, record, result,
                       helper_status=status, candidate=asdict(candidate),
                       boundary=asdict(group) if group else None)
            entry = {
                "candidate": asdict(candidate), "target": target, "status": status,
                "native_run": record.get("run_id"),
                "native_status": None if evidence is None else evidence.status,
                "native_reason": None if evidence is None else evidence.raw_reason,
                "provider_group_verified": group is not None,
                "assumed_during_own_proof": list(group.assume_tails) if group else None,
                "reason": HELPER_REASONS[status], "counterexample": None,
            }
            if status == "refuted":
                entry["counterexample"] = self.helper_counterexample(
                    context, result, f"helper-cex-round-{state['round']}-{index + 1}",
                )
            if status == "proved":
                try:
                    identity = native_identity(record, target, gray.HELPER_KIND)
                except FlowError as problem:
                    # A proof whose own native identity cannot be pinned is not
                    # certified: it is recorded as unusable instead.
                    entry.update(status="not_proved", reason=HELPER_REASONS["not_proved"],
                                 certificate_error=str(problem))
                    batch["helpers"].append(entry)
                    self.checkpoint(state)
                    continue
                events = gray_events(result)
                state["certified_helpers"].append({
                    "round": state["round"], "batch": batch["batch"],
                    "candidate": asdict(candidate), "target": target,
                    "context": asdict(context), "run": identity["run_dir"],
                    "native": identity, "evidence": asdict(evidence),
                    "events": events,
                    "proof_summary_sha256": gray.proof_summary_digest(
                        gray.proof_summary(evidence, events, context),
                    ),
                    "certificate_rule": CERTIFICATE_RULE,
                })
            batch["helpers"].append(entry)
            self.checkpoint(state)
        batch["status"] = "checked"
        try:
            candidate = recorded_contract(attempt["candidate"])
            links = self.certified_links(state, candidate)
        except (FlowError, ValueError, KeyError) as problem:
            return self.close_batch(
                state, attempt, batch, "helper_certificate_refused", str(problem),
            )
        if not links:
            return self.close_batch(
                state, attempt, batch, "no_certified_helper",
                "No returned provider helper was independently proved",
            )
        return self.retry_contract(state, attempt, batch, candidate, links)

    def helper_counterexample(self, context, result, name):
        """Retain one refuted helper's own counterexample, bound to its own query."""
        identity = trace_identity(result, context, gray.HELPER_KIND)
        chosen = single_trace(identity)
        if chosen is None:
            return {
                "availability": "ambiguous_no_identifiable_trace", "trace_identity": identity,
                "trace_note": TRACE_UNAVAILABLE, "verdict_note": HELPER_REFUTED_NOTE,
            }
        expected = {
            "property": context.target, "trace_id": chosen,
            "query_trace_ids": str(identity.get("trace_id", "")).split(),
            "query_trace_length": identity.get("trace_length"),
        }
        try:
            export = self.stages.helper_counterexample(result, name, expected)
        except (OSError, ValueError) as error:
            return {
                "availability": "export_failed", "error": str(error),
                "trace_identity": identity, "trace_note": TRACE_UNAVAILABLE,
                "verdict_note": HELPER_REFUTED_NOTE,
            }
        export = dict(export, trace_identity=identity, verdict_note=HELPER_REFUTED_NOTE)
        if export.get("availability") != "exported":
            export["trace_note"] = TRACE_UNAVAILABLE
        return export

    def retry_contract(self, state, attempt, batch, candidate, links):
        """One conditional provider query assuming only certified helpers.

        The conditional query goes through the same ordinary gate as the
        standalone one. A clean initialized counterexample under assumptions
        that were each independently proved true of these providers refutes the
        contract itself, so it is fed back as a refutation with its own bound
        trace rather than as the earlier timeout. Any other outcome stays
        unknown. Neither result says anything about the original property.
        """
        target = gray.contract_target(candidate)
        context = gray.group_context(self.stages.environment, target)
        pairs = gray.helper_assumptions(links)
        evidence, group, result, record = self.stages.contract_with_support(candidate, pairs)
        status, identity = contract_outcome(evidence, context, group, result)
        self.phase(state, "provider_contract_with_helpers", evidence, record, result,
                   proved=status == "proved", contract_status=status,
                   assumed_support=[list(pair) for pair in pairs],
                   candidate=asdict(candidate), boundary=asdict(group) if group else None)
        attempt["retry"] = {
            "contract_status": status, "assumed_support": [list(pair) for pair in pairs],
            "native_run": record.get("run_id"), "note": CONDITIONAL_C_NOTE,
            "closed_chain": CLOSED_CHAIN_NOTE, "verdict_note": RETRY_NOT_A_VERDICT,
            "native_status": None if evidence is None else evidence.status,
            "native_reason": None if evidence is None else evidence.raw_reason,
        }
        if status == "proved":
            batch["status"] = "contract_proved_with_helpers"
            attempt["status"] = "contract_proved_with_helpers"
            state["support_in_use"] = {
                "contract_target": target, "pairs": [list(pair) for pair in pairs],
                "targets": [link.context.target for link in links],
            }
            state["helper_interaction"] = "contract_proved_with_certified_helpers"
            self.checkpoint(state)
            return self.import_contract(state, candidate, context, record, group, evidence)
        refuted = status == "refuted"
        batch["status"] = attempt["status"] = (
            "contract_refuted_with_helpers" if refuted else "contract_not_proved_with_helpers"
        )
        # The round's feedback is rebuilt from this latest result, so a later
        # requirement sees the conditional outcome and not the earlier timeout.
        standalone = dict(attempt.get("contract_feedback") or {})
        feedback = {
            "round": state["round"], "status": "refuted" if refuted else "not_proved",
            "expression": candidate.expression, "candidate_id": candidate.candidate_id,
            "native_status": attempt["retry"]["native_status"],
            "native_reason": attempt["retry"]["native_reason"],
            "native_run": record.get("run_id"),
            "provider_group_verified": group is not None,
            "counterexample": None,
            "reason": RETRY_REFUTED_REASON if refuted else RETRY_UNKNOWN_REASON,
            "original_target": ORIGINAL_UNCHANGED_NOTE,
            "stall_classification": standalone.get("stall_classification"),
            "standalone_result": {
                "status": standalone.get("status"), "reason": standalone.get("reason"),
                "native_status": standalone.get("native_status"),
                "native_reason": standalone.get("native_reason"),
                "native_run": standalone.get("native_run"),
            },
            "helper_attempt": {
                "status": attempt["status"],
                "contract_status_with_helpers": status,
                "assumed_support": [list(pair) for pair in pairs],
                "helpers": batch["helpers"], "cti": cti_summary(attempt["cti"]),
                "note": CONDITIONAL_C_NOTE, "verdict_note": RETRY_NOT_A_VERDICT,
            },
        }
        if refuted:
            feedback["counterexample"] = self.counterexample(
                state, context, result, identity,
                name=f"provider-cex-with-helpers-round-{state['round']}",
            )
        elif status == "refuted_trace_ambiguous":
            feedback["counterexample"] = {
                "availability": "ambiguous_no_identifiable_trace",
                "trace_identity": identity, "trace_note": TRACE_UNAVAILABLE,
            }
        self.checkpoint(state)
        return self.refine(state, "contract_refuted" if refuted else "contract_not_proved",
                           feedback)

    # -- the transfer gate ------------------------------------------------------

    def certified_links(self, state, candidate):
        """Rebuild this job's certificates, re-checking each through the stages."""
        return certified_links(
            state["certified_helpers"], self.stages.environment,
            exclude_expression=candidate.expression,
            recheck=self.stages.recheck_native_run,
        )

    def contract_support(self, state, candidate, group):
        """The certified helpers this proved contract actually assumed.

        The assumption names alone would not bind anything: a swapped
        certificate keeps `DEPENDENCY_0`. So the rebuilt name and predicate
        pairs, the helper targets and the contract target must all equal what
        the conditional query recorded when it ran.
        """
        if not group.assume_tails:
            return ()
        links = self.certified_links(state, candidate)
        pairs = gray.helper_assumptions(links)
        if tuple(name for name, _ in pairs) != tuple(group.assume_tails):
            raise FlowError(
                "The proved contract's assumption roster is not the certified helper set"
            )
        recorded = state.get("support_in_use")
        if not isinstance(recorded, dict):
            raise FlowError("This job recorded no assumption roster for a conditional proof")
        if (
            recorded.get("contract_target") != gray.contract_target(candidate)
            or recorded.get("pairs") != [list(pair) for pair in pairs]
            or recorded.get("targets") != [link.context.target for link in links]
        ):
            raise FlowError(
                "The certified helper set or its assumed predicates changed after the "
                "conditional query"
            )
        return links

    def import_contract(self, state, candidate, context, record, group, evidence):
        if not group.assume_tails:
            state["helper_interaction"] = (
                STANDALONE_AFTER_ATTEMPT if state["helper_rounds"] else NO_HELPER_NEEDED
            )
        return super().import_contract(state, candidate, context, record, group, evidence)

    # -- reporting -------------------------------------------------------------

    def report(self, state):
        report = super().report(state)
        report.update(
            helper_policy=HELPER_POLICY, stall_rule=STALL_RULE,
            helper_interaction=state.get("helper_interaction"),
            pending_task=state.get("pending_task"),
            inner_limits=state.get("inner_limits"), inner_cost_note=INNER_COST_NOTE,
            max_helpers_per_batch=MAX_HELPERS, max_helper_batches=MAX_HELPER_BATCHES,
            batch_cap=BATCH_CAP_NOTE, closed_chain=CLOSED_CHAIN_NOTE,
            helper_rounds=[
                {
                    "round": attempt["round"], "status": attempt["status"],
                    "contract_target": attempt["contract_target"],
                    "stall": attempt["stall"],
                    "cti_availability": None if not attempt["cti"]
                    else attempt["cti"].get("availability"),
                    "retry": attempt.get("retry"),
                    "helpers": [
                        {key: helper[key] for key in ("target", "status", "native_run")}
                        for batch in attempt["batches"] for helper in batch["helpers"]
                    ],
                }
                for attempt in state["helper_rounds"]
            ],
            certified_helpers=[
                {"round": record["round"], "target": record["target"], "run": record["run"]}
                for record in state["certified_helpers"]
            ],
        )
        return report
