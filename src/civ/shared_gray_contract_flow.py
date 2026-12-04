"""Requirement-driven BC on the reviewed shared Gray vector cut.

The native boundary, witness sampling, anchor control, exact replay, provider
contract proof and structural transfer are the audited stages of
:mod:`civ.shared_gray_cut`. This module adds only the bounded requirement loop
around them: it asks for one interface contract **after** a spurious initialized
cut counterexample has been grounded by the reachable anchor control and an
unreachable exact replay, admits one returned candidate under the audited vector
vocabulary, proves it on its own in the grouped providers, imports only a proved
contract through the existing transfer, and records every rejection.

It starts no model call and contains no answer formula. A saved response file is
one candidate batch this controller admitted; the number of actual model
invocations is unknown here without the calling adapter's own attestation.
"""

from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path

from . import shared_gray_cut as gray
from .facts import ProofContext, ProofEvidence
from .generation import (
    ASSIGNMENT, CALL, CANDIDATE_PREFIXES, CONTRACT_CANDIDATES, EXPRESSION, FORBIDDEN_TOKENS,
    RESERVED, SIGNAL, Candidate, GenerationRequest, GenerationResult, digest, json_bytes,
    unique_object,
)


LANE = "shared_gray_bc_generated_contract"
STATE_FILE = "bc-state.json"
MAX_ROUNDS = 2
MAX_CANDIDATES = 1
MAX_TRACE_BYTES = 65536
# Agreed discriminator for the shared contract task: the generation provider
# validates this dialect and emits the matching namespace, schema and prompt
# instead of the one-bit scalar contract wrapping. An absent dialect keeps the
# old scalar contract behaviour; an unknown dialect is refused.
VECTOR_DIALECT = "vector_interface_v1"
CANDIDATE_KEYS = {"id", "expression", "rationale", "signals"}
RESPONSE_KEYS = {"candidates", "model_id", "backend_id", "usage"}
USAGE_KEYS = {"input_tokens", "output_tokens", "total_tokens"}

RUNNING = "running"
AWAITING = "awaiting_response"
PROCESSING = "processing_response"
FINISHED = "finished"

MODEL_CALL_NOTE = (
    "response_batches_admitted counts candidate batches this controller accepted, including "
    "offline fixtures and replayed files; requests_created counts the requirements this job "
    "wrote. The number of actual model invocations is unknown here: a saved response may "
    "represent no model call, one completed call, or one completed call preceded by failed "
    "attempts outside this controller. Any model_id or usage inside a response is self-reported "
    "by whatever produced that file and is never treated as an attested invocation count."
)
CONTRACT_RULE = (
    "A contract is one single-cycle Boolean expression over the declared provider-group "
    "interface. It is proved on its own in the grouped providers before anything is imported, "
    "and a contract that is not proved there is discarded rather than assumed."
)
NAMESPACE_RULE = (
    "Name every contract signal exactly as context.contract_interface lists it: the "
    "provider-group interface name with no instance path, no elaborated-top component and no "
    "<embedded>:: prefix. Those interface names are the only legal signals in a contract."
)
PROPERTY_NAMESPACE_NOTE = (
    "The original target is a property identifier in a different namespace from signal "
    "expressions. Never use it, an <embedded>:: prefix or a top name as a contract signal."
)
TRACE_NAMESPACE_NOTE = (
    "The waveform declares scope-qualified names of the cut host elaboration so its rows can be "
    "identified. Those declaration names are not pasteable into a contract: the contract is "
    "written in the provider-group namespace, which this mapping gives for the interface rows."
)
OBSERVATION_NOTE = (
    "Declared trace rows that are not provider-group interface signals. They explain the "
    "recorded failure and are not legal contract signals."
)
VALIDATION_NOTE = (
    "The tool elaborates the returned text unchanged; nothing is normalized or rewritten. A "
    "name or width the tool cannot resolve is a parse or elaboration error, which is not a "
    "counterexample and does not refute anything."
)
NO_ACCUMULATION_NOTE = (
    "Each admitted contract is proved and imported on its own. A later contract replaces the "
    "earlier one; this lane never assumes a conjunction of contracts."
)
HELPER_NOTE = (
    "This baseline generates no private helper and runs no SST or induction query; the only "
    "generated object is one interface contract."
)
# The request-level scope of one interface contract call. It is shared by every
# lane that reuses this outer generation policy, so it describes this call and
# the standalone provider check that follows it, and makes no claim about what
# the surrounding method may do afterwards. A lane's own durable state and
# report carry that lane's actual policy: HELPER_NOTE is the baseline's
# prohibition and is not a statement about every reuser of this request.
REQUEST_HELPER_SCOPE = (
    "This request asks for one interface contract and nothing else: no private helper is "
    "requested here, none may be returned here, and the contract you return is first proved on "
    "its own in the grouped providers with no assumption added. Whatever the surrounding method "
    "does after that standalone check is outside the scope of this request and is not described "
    "here."
)
ORIGIN_NOTE = (
    "response_origin is the label the operator supplied for this file. A response that parses is "
    "not evidence of a model call: a handwritten or replayed file stays labelled as what it is, "
    "and the candidate's own provenance fields name only the response channel."
)
ORIGINAL_UNCHANGED_NOTE = (
    "A contract outcome never refutes the original property. Neither a refuted contract nor an "
    "unusable contract result says anything about P, which is closed only by its own proof or by "
    "an exact connected replay of its own counterexample."
)
REFUTED_REASON = (
    "The contract did not hold in the grouped providers: the ordinary native gate recorded an "
    "initialized counterexample for exactly this target, so the contract was discarded and never "
    "imported."
)
AMBIGUOUS_REASON = (
    "The ordinary native gate recorded an initialized counterexample for this target, but no "
    "single integer trace identity was reported, so no counterexample values are available and "
    "none are reconstructed."
)
NOT_PROVED_REASON = (
    "The contract was not proved in the grouped providers, and the native result was not a usable "
    "initialized refutation either: it was pending, bounded, an SST result, unusable evidence or "
    "an unverified provider-group inventory. Nothing is claimed about whether the contract holds."
)
TRACE_UNAVAILABLE = (
    "No provider-group waveform matching this query's validated identity was retained for this "
    "result, so only the native trace identity is reported. No counterexample values are "
    "reconstructed or invented, and no other trace's metadata is substituted."
)
REFUTATION_INTACT = (
    "This record is about the counterexample metadata only. The contract refutation above was "
    "decided by the ordinary native property gate; missing or mismatched export metadata leaves "
    "the counterexample values unknown and does not make the contract outcome unknown."
)


class FlowError(ValueError):
    """A refused start, resume or binding; never a proof outcome."""


@contextmanager
def lock_job(job):
    """Refuse a concurrent start or resume on the same job directory."""
    with (Path(job) / ".bc-lock").open("a") as stream:
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise FlowError("Another shared Gray BC command holds this job") from error
        yield


def now():
    return datetime.now(timezone.utc).isoformat()


def rehydrate_evidence(record):
    """Rebuild one typed native evidence record from its durable form.

    A declared dependency is never dropped. Every native result this lane mints
    carries no ledger dependency, so a record that declares one is either a
    different kind of evidence or a tampered record; either way it is refused
    here rather than silently rebuilt as an independent result. Dependency
    closure is not part of `ProofEvidence.verdict`, so a dropped dependency
    would make a conditional or cyclic result look independent.
    """
    data = dict(record)
    context = ProofContext(**data.pop("context"))
    declared = data.pop("dependencies", ())
    if declared:
        raise FlowError(
            "A recorded native result declares proof dependencies, which this lane never mints "
            "and never discharges: " + str(declared)
        )
    data["artifact_errors"] = tuple(data.get("artifact_errors", ()))
    return ProofEvidence(context=context, dependencies=(), **data)


def gray_events(result):
    """The reviewed native boundary records of one result, as the lane stores them."""
    return gray.boundary_events(result.get("events", ()))


# --- requirement request -------------------------------------------------------

def contract_interface(cut_boundary):
    """The exact legal contract vocabulary, from the verified cut boundary.

    Widths come from the native port metadata of the cut this job just made;
    the transfer validator later re-checks them against the provider group.
    """
    vectors = {row[3]: (row[2], row[0]) for row in gray.PORT_MAPPING}
    widths = {port.parent_net: port.width for port in cut_boundary.ports}
    signals = []
    for name in gray.CONTRACT_VOCABULARY:
        if name in vectors:
            net, instance = vectors[name]
            signals.append({
                "name": name, "width": widths[net], "signedness": "unsigned",
                "kind": "provider_group_output_vector",
                "cut_boundary_net": net, "cut_instance": instance,
            })
        else:
            signals.append({
                "name": name, "width": 1, "signedness": "unsigned",
                "kind": "free_primary_input", "cut_boundary_net": name,
            })
    return {
        "namespace": "provider_group_interface_names",
        "elaborated_group_top": gray.GROUP_TOP,
        "cut_host_top": cut_boundary.top,
        "signals": signals,
        "rule": NAMESPACE_RULE,
        "property_namespace": {
            "original_target": gray.ORIGINAL_TARGET,
            "mapped_host_target": gray.HOST_ORIGINAL_TARGET,
            "note": PROPERTY_NAMESPACE_NOTE,
        },
        "validation": VALIDATION_NOTE,
    }


def contract_grammar():
    """State the admitted token vocabulary without naming any expression."""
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
            "any signal outside context.contract_interface", "bit or part selects",
            "function calls", "assignments", "comments", "implication or sequence operators",
            "SVA properties, assertions, assumptions and any Tcl",
        ],
        "sampling": (
            "The contract is checked at every posedge clk sample of the provider group under the "
            "original reset expression, exactly like the original property."
        ),
        "rule": CONTRACT_RULE,
    }


def trace_namespace(raw_trace):
    """Map declared waveform rows to the contract namespace, or record why not."""
    record = {"kind": "vcd_declaration_scopes", "note": TRACE_NAMESPACE_NOTE}
    try:
        paths = gray.trace_declared_paths(raw_trace)
    except ValueError as error:
        record["mapping_status"] = f"omitted_unreadable_declarations: {error}"
        return record
    host_to_group = {
        f"{gray.CUT_HOST}.{row[2]}": row[3] for row in gray.PORT_MAPPING
    }
    host_to_group.update({f"{gray.CUT_HOST}.{name}": name for name in ("rst", "step")})
    mapping = {path: host_to_group[path] for path in paths if path in host_to_group}
    record.update(
        declared_paths=list(paths),
        trace_to_contract_names=mapping,
        observation_only_paths=[path for path in paths if path not in host_to_group],
        observation_note=OBSERVATION_NOTE,
        mapping_status="exact_declared_interface_rows" if mapping else "omitted_no_interface_rows",
    )
    return record


def trace_identity(result, context, kind):
    """The native trace identity of one query, or None when there is no record."""
    record = gray.ordinary_property(result.get("events", ()), context, kind)
    if record is None:
        return None
    return {
        key: record.get(key) for key in ("trace_id", "trace_length", "num_traces")
        if record.get(key) is not None
    } or None


def single_trace(identity):
    """The one integer trace id of a refutation, or None when it is ambiguous."""
    if not identity:
        return None
    ids = str(identity.get("trace_id", "")).split()
    if len(ids) != 1 or not ids[0].isdigit():
        return None
    return ids[0]


def expected_identity(context, identity):
    """The exact export identity this validated provider query licenses.

    An export reader is given the contract property of this very query, the one
    integer trace id the gate accepted, every trace id that query reported, and
    the trace length it recorded. Nothing here is derived from the export.
    """
    chosen = single_trace(identity)
    if chosen is None:
        raise FlowError("A counterexample export needs one validated integer trace id")
    return {
        "property": context.target,
        "trace_id": chosen,
        "query_trace_ids": str(identity.get("trace_id", "")).split(),
        "query_trace_length": identity.get("trace_length"),
    }


def contract_outcome(evidence, context, group, result):
    """Classify one provider contract query through the ordinary native gate.

    Only a clean initialized refutation of exactly this target, with a verified
    provider-group inventory, counts as the contract being false. Pending,
    bounded, SST, artifact-dirty, context-mismatched or unverified results are
    `not_proved`: unknown, never false.
    """
    if group is not None and gray.proved(evidence, context, gray.CONTRACT_KIND):
        return "proved", None
    if group is not None and gray.cut_classification(
        evidence, context, gray.CONTRACT_KIND,
    ) == "cex":
        identity = trace_identity(result, context, gray.CONTRACT_KIND)
        return ("refuted" if single_trace(identity) else "refuted_trace_ambiguous"), identity
    return "not_proved", None


def build_request(state, sources, raw_trace, witness, cut_boundary, group, feedback):
    """Build one requirement request; it carries no candidate expression at all."""
    if len(raw_trace) > MAX_TRACE_BYTES:
        raise FlowError("The recorded spurious waveform is larger than the request limit")
    context = {
        "contract_dialect": VECTOR_DIALECT,
        "sources": sources,
        "target": {
            "original_property": "@(posedge clk) !bad",
            "original_target": gray.ORIGINAL_TARGET,
            "mapped_host_target": gray.HOST_ORIGINAL_TARGET,
            "status": "unchanged; the contract is a separate obligation and never replaces it",
        },
        "environment": {
            "fingerprint": state["environment"],
            "free_primary_inputs": list(gray.FREE_INPUTS),
            "reset_semantics": gray.RESET,
            "reset_during_verification": gray.RESET_ANCHOR_REFUSED,
            "sampling": "every posedge clk sample of the initialized model",
            "added_assumptions": "none",
        },
        "clock": "posedge clk",
        "reset": gray.RESET,
        "trace": {
            "kind": "initialized_cut_counterexample",
            "why_spurious": (
                "Exact replay of this concrete prefix on the unmodified connected design under "
                "the same anchor and environment was unreachable, after a known reachable "
                "control prefix was covered in that same context."
            ),
            "cut_instances": list(gray.CUT_INSTANCES),
            "trace_length": witness["trace_length"],
            "samples": witness["samples"],
            "cover": witness["cover"],
            "projection_sha256": witness["projection_sha256"],
            "raw_sha256": witness["raw_sha256"],
            "vcd": raw_trace,
        },
        "native_boundary": {
            "cut": asdict(cut_boundary),
            "provider_group": None if group is None else asdict(group),
            "port_mapping": [list(row) for row in gray.PORT_MAPPING],
            "undriven_mapping": [list(row) for row in gray.UNDRIVEN_MAPPING],
        },
        "contract_interface": contract_interface(cut_boundary),
        "contract_grammar": contract_grammar(),
        "trace_names": trace_namespace(raw_trace),
        "prior_attempts": feedback,
        "response_rules": {
            "candidates": "zero or one: an empty candidates array is a valid answer",
            "max_candidates": MAX_CANDIDATES,
            "candidate_id_prefix": CANDIDATE_PREFIXES[CONTRACT_CANDIDATES],
            "fields": sorted(CANDIDATE_KEYS),
            "signals": "exactly the interface names your expression references",
        },
        "accumulation": NO_ACCUMULATION_NOTE,
        # Request scope, not a lane verdict: see REQUEST_HELPER_SCOPE.
        "helper_policy": REQUEST_HELPER_SCOPE,
    }
    return GenerationRequest.create(
        instructions=(
            "The original safety property above failed in a model where the two provider output "
            "vectors were cut free. Exact replay of that concrete failure prefix on the "
            "unmodified connected design was unreachable, so the failure is an artifact of the "
            "cut rather than a design bug. Propose at most one unproved constraint on the cut "
            "interface that excludes this spurious behaviour without excluding behaviour the "
            "real providers can produce. Your constraint will be proved on its own in the "
            "provider group before anything is imported, and a constraint that does not hold "
            "there is discarded. Use only the names, widths and operators given in "
            "context.contract_interface and context.contract_grammar, keep the original "
            "property, environment and reset unchanged, and return zero or one candidate: either "
            "an empty candidates array, or exactly one candidate with a c_ id, the expression, a "
            "rationale and the signals it references. The tool elaborates your text unchanged."
        ),
        context=context,
        max_candidates=MAX_CANDIDATES,
        task=CONTRACT_CANDIDATES,
    )


# --- response admission --------------------------------------------------------

def audit_request_payload(payload):
    """Re-read the request bytes themselves, not just the in-memory label.

    An in-memory request can be relabelled without touching its payload, so the
    task, the candidate budget and the dialect discriminator are checked against
    the bytes a response claims to answer.
    """
    try:
        record = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise FlowError(f"The recorded request is not readable JSON: {error}") from error
    if not isinstance(record, dict) or record.get("schema_version") != 1:
        raise FlowError("The recorded request has an unsupported schema")
    if record.get("task") != CONTRACT_CANDIDATES:
        raise FlowError("The recorded request is not a contract requirement")
    if record.get("max_candidates") != MAX_CANDIDATES:
        raise FlowError("The recorded request does not carry this lane's candidate budget")
    context = record.get("context")
    if not isinstance(context, dict) or context.get("contract_dialect") != VECTOR_DIALECT:
        raise FlowError("The recorded request does not declare the vector contract dialect")
    return record


def admit_response(request, payload):
    """Admit at most one contract candidate under the audited vector vocabulary.

    `generation.interpret` is deliberately not used: its contract task is fixed
    to the one-bit left/right ports of the other fixture and would reject every
    expression over this 24-bit interface. The same safety floor, envelope and
    identifier rules are applied here, followed by this lane's own vocabulary.
    """
    if request.task != CONTRACT_CANDIDATES or request.max_candidates != MAX_CANDIDATES:
        raise FlowError("A contract response must answer one contract requirement")
    audit_request_payload(request.payload)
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
    if not isinstance(records, list) or len(records) > MAX_CANDIDATES:
        raise FlowError(f"Response must contain at most {MAX_CANDIDATES} candidate")
    if not records:
        return None, metadata
    entry = records[0]
    if not isinstance(entry, dict) or entry.keys() != CANDIDATE_KEYS:
        raise FlowError("A candidate must contain exactly " + ", ".join(sorted(CANDIDATE_KEYS)))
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
        candidate = gray.admit_generated(
            expression, candidate_id=entry["id"], rationale=entry["rationale"], signals=signals,
        )
    except ValueError as error:
        raise FlowError(str(error)) from error
    return candidate, metadata


def admitted_batch(candidates):
    """One admitted candidate, a tuple of them, or none, as a uniform tuple."""
    if candidates is None:
        return ()
    return tuple(candidates) if isinstance(candidates, tuple) else (candidates,)


def write_generation_evidence(directory, request, payload, origin, candidates, metadata, error):
    """Record exact request and response bytes through the shared evidence writer."""
    result = GenerationResult(
        request=request, stdout=payload, backend_id=origin, elapsed_seconds=0.0,
        outcome="invalid_response" if error else "generated",
        candidates=tuple(
            Candidate(
                candidate.candidate_id, candidate.expression, candidate.rationale,
                candidate.signals,
            )
            for candidate in admitted_batch(candidates)
        ),
        error=error, **metadata,
    )
    result.write_evidence(directory)
    return result


# --- the bounded requirement loop ----------------------------------------------

class ContractFlow:
    """One durable requirement-driven job over the reviewed native stages.

    The lane identity, the durable state file and the artifact prefix are class
    attributes so a separate audited lane can reuse these exact state
    transitions under its own identity without copying them. The four hooks
    below (`extra_state`, `stalled_contract`, `contract_support` and the
    decomposed resume steps) have deliberately inert defaults: this class alone
    behaves exactly as the reviewed BC lane, with no helper, SST or induction
    query anywhere.
    """

    lane = LANE
    state_file = STATE_FILE
    artifact_prefix = "bc"
    # The routing decisions a public report repeats for each recorded phase.
    phase_keys = (
        "phase", "round", "route", "classification", "admitted", "proved", "contract_status",
        "same_boundary",
    )

    def __init__(self, job, stages):
        self.job = Path(job).resolve()
        self.stages = stages

    # -- durable state ---------------------------------------------------------

    @property
    def path(self):
        return self.job / self.state_file

    def read_state(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise FlowError(f"This job has no readable {self.state_file}: {error}") from error

    def checkpoint(self, state):
        temporary = self.path.with_suffix(".tmp")
        temporary.write_bytes(json_bytes(state))
        temporary.replace(self.path)
        return state

    def finish(self, state, outcome, reason, **extra):
        state.update(stage=FINISHED, outcome=outcome, reason=reason, finished_utc=now(), **extra)
        return self.checkpoint(state)

    def phase(self, state, name, evidence, record, result, **extra):
        entry = {
            "phase": name, "round": state["round"], "record": record,
            "events": gray_events(result), **extra,
        }
        if evidence is not None:
            entry["evidence"] = asdict(evidence)
        state["phases"].append(entry)
        state["jasper_version"] = self.stages.version
        return entry

    # -- native stage routing --------------------------------------------------

    def extra_state(self):
        """Lane-specific durable state. The reviewed BC lane adds nothing."""
        return {}

    def start(self):
        if self.path.exists():
            raise FlowError("This job already carries a BC state file")
        with lock_job(self.job):
            self.stages.verify()
            state = {
                "schema_version": 1, "lane": self.lane, "stage": RUNNING, "round": 0,
                "job": str(self.job), "case": self.stages.case_record(),
                "limits": self.stages.limits(), "environment": self.stages.environment,
                "engine_jobs": 1, "engine_mode": "auto",
                "max_rounds": MAX_ROUNDS, "max_candidates": MAX_CANDIDATES,
                "loader_sha256": self.stages.loader_sha256(),
                "accumulation": NO_ACCUMULATION_NOTE, "helper_policy": HELPER_NOTE,
                "model_call_accounting": MODEL_CALL_NOTE,
                "outcome": "pending", "reason": "not_started",
                "phases": [], "requests": [], "attempts": [], "feedback": [],
                "contract": None, "started_utc": now(),
                "pending_task": CONTRACT_CANDIDATES, "pending_max_candidates": MAX_CANDIDATES,
                **self.extra_state(),
            }
            self.checkpoint(state)
            return self.ground_witness(state)

    def ground_witness(self, state):
        """Cut, sample, control the anchor and replay before any requirement."""
        cut_context = gray.cut_context(self.stages.environment)
        evidence, boundary, result, record = self.stages.cut()
        route = gray.cut_classification(evidence, cut_context, gray.CUT_KIND)
        self.phase(state, "cut", evidence, record, result, route=route,
                   boundary=asdict(boundary) if boundary else None)
        if boundary is None or route == "pending":
            return self.finish(state, "pending", "native_cut_pending")
        if route == "proved":
            return self.finish(state, "proved", "unconditional_native_cut")
        try:
            samples, length, raw = self.stages.witness_samples(result)
        except (OSError, ValueError) as error:
            return self.finish(state, "pending", "invalid_cut_witness", error=str(error))
        state["witness"] = self.stages.record_prefix(
            "witness", samples, length, digest(raw), gray.FAILURE_PREFIX, raw,
        )
        state["witness"]["samples"] = [
            {field: getattr(sample, field) for field in (
                "first_sample", "rst", "step", "binary_count", "gray_count", "shadow_count", "bad",
            )}
            for sample in samples
        ]
        control = gray.anchor_control_samples()
        state["anchor_control"] = self.stages.record_prefix(
            "anchor-control", control, len(control), None, gray.ANCHOR_PREFIX_KIND,
        )
        control_context = gray.anchor_context(self.stages.environment, control)
        control_evidence, control_boundary, control_result, control_record = (
            self.stages.anchor_control(control)
        )
        admitted = gray.anchor_control_admitted(
            control_evidence, control_context, control_boundary, control,
        )
        self.phase(state, "anchor_control", control_evidence, control_record, control_result,
                   admitted=admitted,
                   boundary=asdict(control_boundary) if control_boundary else None)
        if not admitted:
            return self.finish(state, "pending", "anchor_control_pending")
        return self.replay_witness(state, samples, "first_requirement")

    def replay_witness(self, state, samples, reason):
        """Replay one concrete prefix; only a grounded UNSAT asks for a contract."""
        context = gray.replay_context(self.stages.environment, samples)
        evidence, boundary, result, record = self.stages.replay(samples)
        classification = gray.cover_classification(evidence, context, gray.REPLAY_KIND)
        anchored = gray.same_anchor_context(self.admitted_control(state), boundary)
        self.phase(state, "replay", evidence, record, result,
                   classification=classification, same_anchor_context=anchored,
                   boundary=asdict(boundary) if boundary else None)
        if not anchored:
            return self.finish(state, "pending", "replay_anchor_mismatch")
        if classification == "sat":
            return self.finish(state, "refuted", "exact_connected_replay")
        if classification != "unsat":
            return self.finish(state, "pending", "connected_replay_pending")
        return self.request(state, reason)

    def admitted_control(self, state):
        """Re-check the recorded anchor control from its durable bytes, not a flag.

        A replay is only read when this control still parses, still carries the
        computed reachable prefix and is still a covered result, which also holds
        for a replay issued by a later resume.
        """
        for entry in state["phases"]:
            if entry["phase"] == "anchor_control":
                evidence = rehydrate_evidence(entry["evidence"])
                boundary = gray.parse_uncut_boundary(entry["events"], evidence.context.target)
                if not gray.anchor_control_admitted(
                    evidence, evidence.context, boundary, gray.anchor_control_samples(),
                ):
                    raise FlowError("The recorded anchor control is not a covered control")
                return boundary
        raise FlowError("This job has no recorded anchor control")

    def cut_boundary(self, state):
        for entry in reversed(state["phases"]):
            if entry["phase"] == "cut":
                return gray.parse_cut_boundary(entry["events"])
        raise FlowError("This job has no recorded native cut")

    def witness_samples(self, state):
        """Re-read the retained raw waveform instead of trusting the stored values."""
        witness = state["witness"]
        raw = Path(witness["raw_path"]).read_bytes()
        if digest(raw) != witness["raw_sha256"]:
            raise FlowError("The retained spurious waveform changed")
        return gray.read_vector_witness(witness["raw_path"], witness["trace_length"]), raw

    # -- requirement request and resume ----------------------------------------

    def request(self, state, reason):
        if state["round"] >= MAX_ROUNDS:
            return self.finish(state, "pending", "requirement_budget_exhausted")
        state["round"] += 1
        _, raw = self.witness_samples(state)
        request = build_request(
            state, self.stages.sources(), raw.decode("utf-8"), state["witness"],
            self.cut_boundary(state), self.last_group(state), state["feedback"],
        )
        path = self.job / f"{self.artifact_prefix}-request-{state['round']}.json"
        with path.open("xb") as stream:
            stream.write(request.payload)
        state["requests"].append({
            "round": state["round"], "path": str(path), "sha256": digest(request.payload),
            "task": CONTRACT_CANDIDATES, "reason": reason, "created_utc": now(),
        })
        state.update(stage=AWAITING, request=str(path), request_sha256=digest(request.payload),
                     pending_task=CONTRACT_CANDIDATES, pending_max_candidates=MAX_CANDIDATES,
                     outcome="pending", reason="awaiting_contract_candidate")
        return self.checkpoint(state)

    def last_group(self, state):
        for entry in reversed(state["phases"]):
            if entry["phase"] == "provider_contract":
                target = entry["evidence"]["context"]["target"]
                try:
                    return gray.parse_group_boundary(entry["events"], target)
                except ValueError:
                    return None
        return None

    def pending_request(self, state=None):
        state = state or self.read_state()
        if state["stage"] != AWAITING:
            raise FlowError(f"No requirement is pending; the job is {state['stage']}")
        payload = Path(state["request"]).read_bytes()
        if digest(payload) != state["request_sha256"]:
            raise FlowError("The pending request bytes do not match the recorded hash")
        return {
            "job": str(self.job), "lane": self.lane, "round": state["round"],
            "max_rounds": MAX_ROUNDS,
            "max_candidates": state.get("pending_max_candidates", MAX_CANDIDATES),
            "request_path": state["request"], "request_sha256": state["request_sha256"],
            "request_bytes": len(payload),
            "task": state.get("pending_task", CONTRACT_CANDIDATES),
            "environment": state["environment"],
            "resume_hint": (
                "Feed request_path to the separately owned generation backend, save its stdout, "
                "then resume with --request-sha256 exactly as reported here."
            ),
        }

    def check_resumable(self, state):
        """Every refusal that must come before a saved response is even read."""
        if state["stage"] != AWAITING:
            raise FlowError(f"This job is {state['stage']}, not awaiting a response")
        if state["job"] != str(self.job) or state["lane"] != self.lane:
            raise FlowError("This response targets a different job")
        self.stages.verify()
        if state["environment"] != self.stages.environment:
            raise FlowError("The pinned proof environment changed")

    def bind_response(self, state, response_path, request_sha256):
        """Bind saved response bytes to the exact pending request bytes."""
        payload = Path(state["request"]).read_bytes()
        if digest(payload) != state["request_sha256"] or request_sha256 != state["request_sha256"]:
            raise FlowError("A response must bind to the exact pending request hash")
        return payload, Path(response_path).read_bytes()

    def begin_attempt(self, state, response, response_origin, label):
        """Claim this round and keep the accepted response bytes immutably.

        They stay beside the request they answer, so a second resume of the same
        round cannot overwrite them, and an interrupted resume is not replayed.
        """
        accepted = self.job / f"{self.artifact_prefix}-{label}-response.json"
        with accepted.open("xb") as stream:
            stream.write(response)
        state["stage"] = PROCESSING
        attempt = {
            "round": state["round"], "response_origin": response_origin,
            "origin_note": ORIGIN_NOTE,
            "request_path": state["request"], "request_sha256": state["request_sha256"],
            "response_path": str(accepted), "response_sha256": digest(response),
            "received_utc": now(),
            "generation": str(self.job / f"{self.artifact_prefix}-{label}-generation"),
        }
        state["attempts"].append(attempt)
        self.checkpoint(state)
        return attempt

    def record_admission(
        self, state, attempt, request, response, response_origin, candidates, metadata, error,
    ):
        """Write the exact request and response bytes and record what was admitted."""
        write_generation_evidence(
            Path(attempt["generation"]), request, response, response_origin, candidates,
            metadata, error,
        )
        admitted = admitted_batch(candidates)
        attempt.update(
            admitted=bool(admitted), admission_error=error,
            candidate=asdict(admitted[0]) if admitted else None,
            candidates=[asdict(item) for item in admitted],
            carries_model_metadata=bool(metadata),
            attested_model_calls=None, model_call_accounting=MODEL_CALL_NOTE,
        )
        self.checkpoint(state)
        return attempt

    def resume(self, response_path, request_sha256, response_origin):
        with lock_job(self.job):
            state = self.read_state()
            self.check_resumable(state)
            payload, response = self.bind_response(state, response_path, request_sha256)
            request = GenerationRequest(payload, MAX_CANDIDATES, CONTRACT_CANDIDATES)
            attempt = self.begin_attempt(
                state, response, response_origin, f"round-{state['round']}",
            )
            candidate, metadata, error = None, {}, None
            try:
                candidate, metadata = admit_response(request, response)
            except (FlowError, ValueError) as problem:
                error = str(problem)
            self.record_admission(
                state, attempt, request, response, response_origin, candidate, metadata, error,
            )
            if error is not None:
                return self.refine(state, "candidate_rejected", {
                    "round": state["round"], "status": "rejected_before_any_proof",
                    "reason": error, "expression": None,
                    "response_origin": response_origin,
                    "original_target": ORIGINAL_UNCHANGED_NOTE,
                })
            if candidate is None:
                return self.refine(state, "no_candidate_offered", {
                    "round": state["round"], "status": "empty_batch",
                    "reason": "The response offered no candidate", "expression": None,
                    "response_origin": response_origin,
                    "original_target": ORIGINAL_UNCHANGED_NOTE,
                })
            return self.prove_contract(state, candidate)

    def refine(self, state, reason, feedback):
        """Record why a round failed and ask once more while budget remains."""
        state["feedback"].append(feedback)
        if state["round"] >= MAX_ROUNDS:
            return self.finish(state, "pending", reason)
        return self.request(state, reason)

    # -- contract proof, transfer and the conditional original target ----------

    def prove_contract(self, state, candidate):
        target = gray.contract_target(candidate)
        context = gray.group_context(self.stages.environment, target)
        evidence, group, result, record = self.stages.contract(candidate)
        status, identity = contract_outcome(evidence, context, group, result)
        self.phase(state, "provider_contract", evidence, record, result,
                   proved=status == "proved", contract_status=status,
                   candidate=asdict(candidate),
                   boundary=asdict(group) if group else None)
        if status == "proved":
            return self.import_contract(state, candidate, context, record, group, evidence)
        feedback = {
            "round": state["round"], "status": status,
            "expression": candidate.expression, "candidate_id": candidate.candidate_id,
            "native_status": None if evidence is None else evidence.status,
            "native_reason": None if evidence is None else evidence.raw_reason,
            "native_run": record.get("run_id"),
            "provider_group_verified": group is not None,
            "counterexample": None,
            "reason": {
                "refuted": REFUTED_REASON, "refuted_trace_ambiguous": AMBIGUOUS_REASON,
            }.get(status, NOT_PROVED_REASON),
            "original_target": ORIGINAL_UNCHANGED_NOTE,
        }
        if status == "refuted":
            feedback["counterexample"] = self.counterexample(state, context, result, identity)
        elif status == "refuted_trace_ambiguous":
            feedback["counterexample"] = {
                "availability": "ambiguous_no_identifiable_trace",
                "trace_identity": identity, "trace_note": TRACE_UNAVAILABLE,
            }
        return self.stalled_contract(
            state, candidate, context, evidence, group, result, record, status, feedback,
        )

    def stalled_contract(
        self, state, candidate, context, evidence, group, result, record, status, feedback,
    ):
        """What to do when a standalone contract query did not prove.

        This lane always refines: a contract that is not proved is discarded and
        another requirement is asked while budget remains. A separate audited
        lane may override this to open its own bounded attempt; the override
        never changes the verdict that was already read here.
        """
        return self.refine(state, "contract_not_proved", feedback)

    def counterexample(self, state, context, result, identity, name=None):
        """Retain the exported provider counterexample, or record its absence.

        The expected identity is derived here, from the same validated ordinary
        query the refutation was read from, and the export reader must match it
        before any metadata is attached. Whatever this returns, the property
        verdict above is already decided: an unavailable or mismatched export
        means the counterexample values are unknown, not that the contract is
        unknown.
        """
        try:
            record = self.stages.group_counterexample(
                result, name or f"provider-cex-round-{state['round']}",
                expected_identity(context, identity),
            )
        except (OSError, ValueError) as error:
            return {"availability": "export_failed", "trace_identity": identity,
                    "error": str(error), "trace_note": TRACE_UNAVAILABLE}
        record = dict(record, trace_identity=identity, verdict_note=REFUTATION_INTACT)
        if record.get("availability") != "exported":
            record["trace_note"] = TRACE_UNAVAILABLE
        return record

    def contract_support(self, state, candidate, group):
        """The independently proved provider helpers this contract proof assumed.

        This lane proves every contract on its own and imports no assumption, so
        the answer is always none. A separate audited lane may override it; the
        existing transfer gate then re-checks each link before any import.
        """
        return ()

    def import_contract(self, state, candidate, context, record, group, evidence):
        cut_boundary = self.cut_boundary(state)
        cut_context = gray.cut_context(self.stages.environment)
        try:
            proof = gray.ContractProof(
                candidate, context, record["run_dir"], evidence, group,
                self.contract_support(state, candidate, group),
            )
            transfer = gray.transfer_contract(
                proof, cut_boundary, cut_context, design_sha256=gray.DESIGN_SHA256,
                wrappers_sha256=gray.WRAPPERS_SHA256,
                loader_sha256=state["loader_sha256"], support_pins=self.stages.pin_pairs(),
            )
        except (ValueError, KeyError) as error:
            return self.finish(state, "pending", "transfer_pending", error=str(error))
        payload = json_bytes(asdict(transfer))
        artifact = self.job / f"{self.artifact_prefix}-transfer-{state['round']}.json"
        artifact.write_bytes(payload)
        state["contract"] = {
            "round": state["round"], "candidate": asdict(candidate),
            "transfer_path": str(artifact), "transfer_sha256": digest(payload),
            "host_predicate": transfer.host_predicate,
            "imported_support": gray.support_assumption(transfer)[0],
            "replaces_previous": NO_ACCUMULATION_NOTE,
        }
        self.checkpoint(state)
        return self.conditional_target(state, transfer, cut_boundary, cut_context)

    def conditional_target(self, state, transfer, cut_boundary, cut_context):
        evidence, boundary, result, record = self.stages.cut(transfer)
        route = gray.cut_classification(evidence, cut_context, gray.CONDITIONAL_KIND)
        same = boundary == cut_boundary
        self.phase(state, "conditional", evidence, record, result, route=route,
                   same_boundary=same, boundary=asdict(boundary) if boundary else None)
        if route == "proved" and same:
            return self.finish(state, "proved", "native_cut_with_generated_contract")
        if route != "cex" or not same:
            return self.finish(state, "pending", "conditional_cut_pending")
        # A conditional counterexample is a new spurious witness candidate, not an
        # original design bug, until exact replay says otherwise.
        try:
            samples, length, raw = self.stages.witness_samples(result)
        except (OSError, ValueError) as error:
            return self.finish(state, "pending", "invalid_conditional_witness", error=str(error))
        state["witness"] = self.stages.record_prefix(
            f"witness-round-{state['round']}", samples, length, digest(raw),
            gray.FAILURE_PREFIX, raw,
        )
        state["witness"]["samples"] = [
            {field: getattr(sample, field) for field in (
                "first_sample", "rst", "step", "binary_count", "gray_count", "shadow_count", "bad",
            )}
            for sample in samples
        ]
        state["feedback"].append({
            "round": state["round"], "status": "proved_but_insufficient",
            "expression": state["contract"]["candidate"]["expression"],
            "candidate_id": state["contract"]["candidate"]["candidate_id"],
            "reason": (
                "The contract was proved in the provider group and imported, but the original "
                "target still failed under it with a new concrete prefix."
            ),
            "new_spurious_witness": state["witness"]["cover"],
        })
        self.checkpoint(state)
        return self.replay_witness(state, samples, "conditional_counterexample")

    # -- reporting -------------------------------------------------------------

    def status(self):
        state = self.read_state()
        return self.report(state)

    def report(self, state):
        return {
            "schema_version": 1, "lane": self.lane, "job": str(self.job),
            "stage": state["stage"], "outcome": state["outcome"], "reason": state["reason"],
            "round": state["round"], "max_rounds": MAX_ROUNDS,
            "case": state["case"], "limits": state["limits"],
            "environment": state["environment"],
            "jasper_report_version": state.get("jasper_version"),
            "request_path": state.get("request") if state["stage"] == AWAITING else None,
            "request_sha256": state.get("request_sha256") if state["stage"] == AWAITING else None,
            "contract": state.get("contract"),
            "phases": [
                {key: entry[key] for key in self.phase_keys if key in entry}
                for entry in state["phases"]
            ],
            "attempts": [
                {key: attempt[key] for key in (
                    "round", "response_origin", "origin_note", "request_sha256",
                    "response_sha256", "admitted", "admission_error",
                    "carries_model_metadata", "attested_model_calls",
                ) if key in attempt}
                for attempt in state["attempts"]
            ],
            "feedback": state["feedback"],
            "response_batches_admitted": sum(
                1 for attempt in state["attempts"] if attempt.get("admitted")
            ),
            "requests_created": len(state["requests"]),
            "actual_model_calls": None, "model_call_accounting": MODEL_CALL_NOTE,
            "accumulation": NO_ACCUMULATION_NOTE, "helper_policy": HELPER_NOTE,
        }
