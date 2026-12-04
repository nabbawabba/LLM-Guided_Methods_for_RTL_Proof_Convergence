"""Reviewed vector native cut, exact replay and contract transfer: shared Gray case.

Everything here is fixed to the audited `examples/m2_counter/design.sv` and to the
pinned wrapper text below. There is no HDL parsing, no cut search, no observer
synthesis and no general contract language: the admitted vocabulary, the two
reviewed contract templates, the two cut instances, the sampled signal roster and
the replay anchor are specific to that one elaborated case.

Replay anchoring follows the installed tool semantics. In Jasper 2024.12 a
`reset -expression` constraint is asserted only while the tool resets the design
and is de-asserted during formal verification, so a cover frame requiring `rst`
can never match and its UNSAT would be vacuous rather than evidence about the
candidate trace. This lane therefore anchors on a passive first-sample monitor,
the same strategy the existing connected toy already uses, and refuses any cover
frame that does not keep `!rst`.
"""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re

from .contracts import replay_outcome
from .facts import FactStatus, ProofContext, ProofEvidence
from .generation import (
    ASSIGNMENT, CALL, CANDIDATE_PREFIXES, CONTRACT_CANDIDATES, EXPRESSION, FORBIDDEN_TOKENS,
    HELPER_CANDIDATES, RESERVED, digest, json_bytes,
)
from .m2_counter import P as ORIGINAL_TARGET, SOURCE_PINS as COUNTER_SOURCE_PINS


DESIGN = "design.sv"
WRAPPERS = "wrappers.sv"
LOADER = "native.tcl"
DESIGN_SHA256 = COUNTER_SOURCE_PINS[DESIGN]
CONNECTED_TOP = "m2_connected"
CUT_HOST = "m2_cut_host"
GROUP_TOP = "m2_provider_group"
DUT = "dut"
OBSERVER_INSTANCE = "anchor"
OBSERVER_MODULE = "m2_first_sample"
OBSERVER_NET = "first_sample"
OBSERVER_INPUTS = ("clk", "rst")
TASK = "<embedded>"
WIDTH = 24
MODULUS = 1 << WIDTH
GRAY_FAILURE = 0x800000
BINARY_LIMIT = 0xFFFFFF
BINARY_MODULE = "m2_binary_provider"
GRAY_MODULE = "m2_gray_provider"
# The original free primary inputs, established by the verified instance port
# rosters rather than by any stopat inventory.
FREE_INPUTS = ("clk", "rst", "step")
CUT_INSTANCES = (f"{DUT}.b", f"{DUT}.c")
GROUP_INSTANCES = ("b", "c")
# instance, module, parent net: the explicit projection between the two contexts.
CUT_PORTS = (
    (CUT_INSTANCES[0], BINARY_MODULE, f"{DUT}.binary_count"),
    (CUT_INSTANCES[1], GRAY_MODULE, f"{DUT}.gray_count"),
)
GROUP_PORTS = (
    (GROUP_INSTANCES[0], BINARY_MODULE, "binary_count"),
    (GROUP_INSTANCES[1], GRAY_MODULE, "gray_count"),
)
PORT_MAPPING = tuple(
    (cut[0], group[0], cut[2], group[2]) for cut, group in zip(CUT_PORTS, GROUP_PORTS)
)
# Jasper 2024.12 `stopat -list` reports stopats on driven nets, `-list_user`
# the user-defined stopats and `-list_all` everything including undriven
# signals, so the all-stopat list is not the original free input roster. The
# pinned source retains exactly one undriven elaboration signal: the
# SystemVerilog for-loop automatic variable `bit_index` inside the unchanged
# m2_gray_provider instance. It was observed in the first native probe as
# `dut.c.bit_index` under the host and `c.bit_index` under the provider group.
UNDRIVEN_LEAF = "bit_index"
UNDRIVEN_SIGNALS = {
    CUT_HOST: (f"{CUT_INSTANCES[1]}.{UNDRIVEN_LEAF}",),
    GROUP_TOP: (f"{GROUP_INSTANCES[1]}.{UNDRIVEN_LEAF}",),
}
# host name, group name, host instance, group instance, module, leaf: the same
# module-internal signal under the already verified instance mapping.
UNDRIVEN_MAPPING = ((
    f"{CUT_INSTANCES[1]}.{UNDRIVEN_LEAF}", f"{GROUP_INSTANCES[1]}.{UNDRIVEN_LEAF}",
    CUT_INSTANCES[1], GROUP_INSTANCES[1], GRAY_MODULE, UNDRIVEN_LEAF,
),)
UNDRIVEN_JUSTIFICATION = (
    "bit_index is the for-loop automatic variable of the unchanged m2_gray_provider. It is "
    "listed only by stopat -list_all, which includes undriven signals, and never by stopat "
    "-list or -list_user. The host and group names denote the same signal inside the same "
    "verified instance of the same pinned module (dut.c and c), elaborated from the same source "
    "with the same clock and reset declarations, so the signal and whatever semantics the tool "
    "gives it are identical on both sides of the projection. Soundness rests on that source and "
    "instance identity together with an independent proof of C that holds for every trace of "
    "that same elaboration under the same native semantics. This lane makes no claim that the "
    "signal is outside the provider output cone, and no prediction about whether any query "
    "would be proved, refuted or left undetermined."
)
# The pre-cut roster was observed in the first native probe and is compared
# exactly. The post-cut roster was observed in the proof run as
# `clk dut.b dut.c dut.c.bit_index rst step`; it is still classified entry by
# entry rather than compared with one literal, so an unreviewed name is refused
# while either recognized naming of an applied cut is accepted.
PRECUT_INVENTORY = {
    top: tuple(sorted(FREE_INPUTS + names)) for top, names in UNDRIVEN_SIGNALS.items()
}
CONTRACT_VOCABULARY = ("binary_count", "gray_count", "rst", "step")
HOST_VOCABULARY = (f"{DUT}.binary_count", f"{DUT}.gray_count", "rst", "step")
HOST_RENAMING = {"binary_count": f"{DUT}.binary_count", "gray_count": f"{DUT}.gray_count"}
WITNESS_SIGNALS = {
    "clk": 1, "rst": 1, "step": 1, OBSERVER_NET: 1,
    "binary_count": WIDTH, "gray_count": WIDTH, "shadow_count": WIDTH, "bad": 1,
}
# Scope paths below the host top where each sampled signal may be declared.
WITNESS_SCOPES = {
    "clk": ((),), "rst": ((),), "step": ((),), OBSERVER_NET: ((),),
    "binary_count": ((DUT,), ()), "gray_count": ((DUT,), ()),
    "shadow_count": ((DUT,), ()), "bad": ((DUT,), ()),
}
DUT_SIGNALS = tuple(name for name, scopes in WITNESS_SCOPES.items() if (DUT,) in scopes)
EXPORT_SIGNALS = tuple(
    f"{DUT}.{name}" if name in DUT_SIGNALS else name for name in WITNESS_SIGNALS
)
CLOCK_CONFIG_PREFIX = "clocks clk configuration "
CLOCK_RATE = "clk clk 1 1"
RESET = "posedge clk; positive synchronous rst; Jasper reset -expression rst"
BASE_ENVIRONMENT = "shared-gray-original-E:free-step"
CUT_SCOPE = "shared_gray_native_stopat:" + ",".join(CUT_INSTANCES)
REPLAY_SCOPE = "shared_gray_uncut_connected_replay"
GROUP_SCOPE = "shared_gray_provider_group:" + ",".join(net for _, _, net in GROUP_PORTS)
CUT_KIND = "initialized_gray_cut"
CONDITIONAL_KIND = "initialized_gray_cut_conditional"
REPLAY_KIND = "initialized_gray_replay"
ANCHOR_KIND = "initialized_gray_anchor"
CONTRACT_KIND = "initialized_gray_contract"
HELPER_KIND = "initialized_gray_helper"
# The provider step query of the M1 inner lane. Its record is never a verdict
# here: it is read only to find one counterexample to induction, and the lane
# makes no claim that a step result of depth 2 is a general induction proof.
SST_KIND = "sst_gray_contract"
CONTRACT_PREFIX = "GRAY_CONTRACT_"
HELPER_PREFIX = "GRAY_HELPER_"
REPLAY_PREFIX = "GRAY_REPLAY_"
ANCHOR_PREFIX = "GRAY_ANCHOR_"
SUPPORT_PREFIX = "DEPENDENCY_"
MAX_EXPRESSION = 220
FAILURE_PREFIX = "expected_failure_prefix"
ANCHOR_PREFIX_KIND = "nonfailing_anchor_prefix"
ANCHOR_STEPS = (1, 1, 0)

# The only new RTL in this lane. Both the repository file and the job copy must
# equal these bytes, so the wrappers need no separate hash literal.
WRAPPERS_SOURCE = """// Reviewed wrappers for the shared Gray native cut lane.
// examples/m2_counter/design.sv is unchanged and is analyzed together with this
// file. The connected design, its retained state and its original assertion are
// instantiated exactly as elaborated in m2_connected.

// Passive first-sample monitor. It latches the original reset expression on the
// original clock, so the initialized sample is the only sample with
// first_sample high. Its output is read only at the host boundary: the
// connected design under verification has no input other than clk, rst and
// step, so this monitor cannot feed it.
module m2_first_sample(input logic clk, rst, output logic first_sample);
  always_ff @(posedge clk) first_sample <= rst;
endmodule

// Cut and replay host. The cut, the exact replay and the conditional retry all
// elaborate this same top, so the monitor is present identically in each.
module m2_cut_host(input logic clk, rst, step, output logic first_sample);
  m2_connected dut(.clk(clk), .rst(rst), .step(step));
  m2_first_sample anchor(.clk(clk), .rst(rst), .first_sample(first_sample));
endmodule

// Provider-group proof wrapper: only the unchanged reviewed providers with the
// same free clk/rst/step and the same connected output net names. No shadow, no
// retained bad, no original assertion, no monitor and no added assumption.
module m2_provider_group(input logic clk, rst, step);
  localparam W = 24;
  wire [W-1:0] binary_count, gray_count;
  m2_binary_provider b(.clk(clk), .rst(rst), .step(step), .count(binary_count));
  m2_gray_provider c(.clk(clk), .rst(rst), .step(step), .count(gray_count));
endmodule
"""
WRAPPERS_SHA256 = digest(WRAPPERS_SOURCE.encode())

RESET_ANCHOR_REFUSED = (
    "Jasper 2024.12 asserts a reset -expression constraint only while it resets the design and "
    "de-asserts it during formal verification, so a cover frame requiring rst cannot match. Such "
    "an UNSAT would be vacuous by construction instead of evidence that the candidate prefix is "
    "unreachable, so this lane refuses any frame that does not keep !rst."
)
ANCHOR_RULE = (
    "The passive m2_first_sample monitor latches the original reset expression on the original "
    "clock. The tool's reset computation asserts rst, so first_sample is high in the initialized "
    "state and low at every later sample once rst is de-asserted for verification. Every cover "
    "frame keeps !rst, the first frame requires first_sample and all later frames require "
    "!first_sample, which anchors the prefix at the initialized sample without constraining the "
    "design, without reset -none and without any runtime reset."
)
PROJECTION_RULES = (
    ("case", "Unmodified examples/m2_counter/design.sv with the original assertion "
             + ORIGINAL_TARGET + " asserting !bad at every posedge clk"),
    ("target_mapping", f"The same embedded assertion is {ORIGINAL_TARGET} under {CONNECTED_TOP} "
                       f"and {TASK}::{CUT_HOST}.{DUT}.P under the reviewed host; no assertion is "
                       "added, replaced or guarded"),
    ("host", f"{CUT_HOST} instantiates the unchanged {CONNECTED_TOP} as {DUT} with the same free "
             f"clk/rst/step and adds only the passive {OBSERVER_MODULE} monitor"),
    ("observer", "The monitor is clocked by the original clk, initialized through the original "
                 "reset expression, falls after the initialized sample, drives only the host "
                 "boundary net and appears in the cut, anchor-control and replay contexts alike"),
    ("cut", "Task-local stopat on dut.b and dut.c, each declaring exactly one 24-bit output "
            "count, so the effective cut is exactly dut.b.count and dut.c.count"),
    ("retained", "The checker, the bad register and the passive m2_shadow instance stay in the "
                 "connected model and are never cut"),
    ("clock_reset", "Every context declares clock clk and reset -expression rst over the same RTL "
                    "synchronous reset to zero; no context uses reset -none"),
    ("inputs", "clk, rst and step are the same free primary inputs of each top, established by the "
               "verified instance port rosters rather than by any stopat inventory, and wired to "
               "the same ports of both provider instances"),
    ("native_inventory", "stopat -list, -list_user and -list_all are recorded raw for every "
                         "context; -list_all also lists undriven signals, so each entry must be a "
                         "reviewed primary input, the reviewed undriven elaboration signal of this "
                         "exact source, or a cut actually applied"),
    ("undriven_signal", UNDRIVEN_JUSTIFICATION),
    ("ports", "dut.b.count and dut.c.count bind dut.binary_count and dut.gray_count bit for bit "
              "at width 24, with native port metadata identical to b.count and c.count in the "
              "provider group"),
    ("providers", "The provider group elaborates the identical unchanged provider modules with no "
                  "shadow, no retained bad, no monitor and no original assertion"),
    ("contract", "C is a one-cycle Boolean over the declared group interface, renamed token by "
                 "token into the host nets and assumed at every sample of the cut query; it is "
                 "never reproved on the connected model"),
    ("replay", "Exact concrete prefix replay on a clean uncut host keeps the original environment, "
               "both module correlations, the retained history and the retained failure timing"),
    ("anchor_control", "A known reachable non-failing prefix computed from the pinned RTL must be "
                       "covered under the same anchor, loader and environment before any "
                       "unreachable replay is read as a spurious witness"),
)


# --- candidate admission -------------------------------------------------------

GRAY_RELATION = "gray_count == (binary_count ^ (binary_count >> 1))"
BAD_EXCLUSION = "!(step && gray_count == 24'h800000 && binary_count != 24'hffffff)"
STAGE_TEMPLATES = {"gray_relation": GRAY_RELATION, "bad_exclusion": BAD_EXCLUSION}
REVIEWED_ORIGIN = "reviewed-template"
OFFLINE_ORIGIN = "offline-fixture"
HANDWRITTEN = "handwritten-reviewed-template"
# The requirement-driven lane admits any safe single-cycle Boolean over the
# verified interface, so its candidates carry their own provenance and are never
# admitted by matching a reviewed template. These two values name the channel a
# candidate arrived through, not a claim about how it was produced: a response
# file may be handwritten, replayed or offline, and parsing it establishes no
# model call. The operator's own response-origin label is recorded separately.
RESPONSE_ORIGIN = "contract-response"
RESPONSE_DISCOVERY = "contract-response-candidate"
ARTIFACT_KEYS = {
    "schema_version", "origin", "discovery", "model_id", "id", "expression", "rationale", "signals",
}
_TOKEN = re.compile(
    r"(?P<space>[ \t]+)"
    r"|(?P<paren>[()])"
    r"|(?P<operator>&&|\|\||==|!=|>>|<<|\^|&|\||~|!)"
    r"|(?P<vector>24'(?:[hH][0-9a-fA-F]{1,6}|[bB][01]{1,24}))"
    r"|(?P<bit>1'[bB][01])"
    r"|(?P<shift>(?:[1-9]|1[0-9]|2[0-3])(?![0-9']))"
    r"|(?P<name>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)",
    flags=re.ASCII,
)


@dataclass(frozen=True)
class VectorCandidate:
    """One admitted interface contract over the declared provider vectors."""

    candidate_id: str
    expression: str
    template: str
    signals: tuple[str, ...]
    origin: str
    discovery: str
    rationale: str


def vector_tokens(expression, vocabulary=CONTRACT_VOCABULARY):
    """Tokenize one cycle of the audited vector vocabulary, refusing anything else."""
    if not isinstance(expression, str) or not expression.strip():
        raise ValueError("A contract must be nonempty text")
    if len(expression) > MAX_EXPRESSION:
        raise ValueError("A contract must stay within the reviewed expression length")
    if (
        EXPRESSION.fullmatch(expression) is None or RESERVED.search(expression)
        or CALL.search(expression) or ASSIGNMENT.search(expression)
        or any(token in expression for token in FORBIDDEN_TOKENS)
    ):
        raise ValueError("Expression is outside the shared single-cycle generation grammar")
    tokens = []
    depth = 0
    position = 0
    while position < len(expression):
        match = _TOKEN.match(expression, position)
        if match is None:
            raise ValueError(f"Unsupported contract token at offset {position}")
        position = match.end()
        text = match.group()
        kind = match.lastgroup
        if kind == "space":
            continue
        if kind == "name" and text not in vocabulary:
            raise ValueError(f"Signal {text} is outside the declared interface")
        if kind == "paren":
            depth += 1 if text == "(" else -1
            if depth < 0:
                raise ValueError("Unbalanced parentheses in the contract expression")
        tokens.append(text)
    if depth:
        raise ValueError("Unbalanced parentheses in the contract expression")
    if not tokens:
        raise ValueError("Empty contract expression")
    return tuple(tokens)


_TEMPLATE_TOKENS = {name: vector_tokens(text) for name, text in STAGE_TEMPLATES.items()}


def contract_signals(tokens, vocabulary=CONTRACT_VOCABULARY):
    return tuple(sorted({token for token in tokens if token in vocabulary}))


def classify(expression):
    """Name the reviewed template an admitted expression matches, token by token."""
    tokens = vector_tokens(expression)
    for name, expected in _TEMPLATE_TOKENS.items():
        if tokens == expected:
            return name
    return None


def admit_contract(
    expression, *, candidate_id=None, rationale="", origin=REVIEWED_ORIGIN, discovery=HANDWRITTEN,
):
    """Admit one contract: audited vocabulary plus one reviewed template of this stage."""
    tokens = vector_tokens(expression)
    template = classify(expression)
    if template is None:
        raise ValueError("This stage admits only the reviewed vector contract templates")
    identifier = candidate_id if candidate_id is not None else "c_" + template
    prefix = CANDIDATE_PREFIXES[CONTRACT_CANDIDATES]
    if re.fullmatch(prefix + r"[A-Za-z0-9_]+", identifier) is None:
        raise ValueError(f"A contract candidate id must start with {prefix}")
    if origin not in (REVIEWED_ORIGIN, OFFLINE_ORIGIN) or discovery != HANDWRITTEN:
        raise ValueError("This stage accepts only reviewed or explicitly offline contract origins")
    if not isinstance(rationale, str):
        raise ValueError("A contract rationale must be text")
    return VectorCandidate(
        identifier, expression, template, contract_signals(tokens), origin, discovery,
        rationale or f"Reviewed {template} template for the audited shared Gray case.",
    )


def stage_candidate(name):
    if name not in STAGE_TEMPLATES:
        raise ValueError("Unknown reviewed contract template: " + str(name))
    return admit_contract(STAGE_TEMPLATES[name])


def admit_generated(
    expression, *, candidate_id, rationale, signals=None, origin=RESPONSE_ORIGIN,
    discovery=RESPONSE_DISCOVERY,
):
    """Admit one returned contract over the verified provider interface.

    Admission is the audited vector vocabulary of that interface, not a match
    against any known answer: a reviewed template name is recorded only as
    information. The expression text is kept exactly as returned, and the
    provenance fields name the response channel rather than any producer.
    """
    tokens = vector_tokens(expression)
    prefix = CANDIDATE_PREFIXES[CONTRACT_CANDIDATES]
    if not isinstance(candidate_id, str) or re.fullmatch(
        prefix + r"[A-Za-z0-9_]+", candidate_id,
    ) is None:
        raise ValueError(f"A contract candidate id must start with {prefix}")
    if origin != RESPONSE_ORIGIN or discovery != RESPONSE_DISCOVERY:
        raise ValueError("A returned contract must declare the contract-response channel")
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValueError("A generated contract must carry a nonempty rationale")
    referenced = contract_signals(tokens)
    if signals is not None and tuple(sorted(signals)) != referenced:
        raise ValueError("Declared candidate signals differ from the admitted expression")
    return VectorCandidate(
        candidate_id, expression, classify(expression), referenced, origin, discovery, rationale,
    )


def readmit_candidate(candidate):
    """Re-admit a recorded candidate under its own declared provenance."""
    if not isinstance(candidate, VectorCandidate):
        raise ValueError("A typed admitted candidate is required")
    if candidate.origin == RESPONSE_ORIGIN:
        return admit_generated(
            candidate.expression, candidate_id=candidate.candidate_id,
            rationale=candidate.rationale, signals=candidate.signals,
            origin=candidate.origin, discovery=candidate.discovery,
        )
    return admit_contract(
        candidate.expression, candidate_id=candidate.candidate_id,
        rationale=candidate.rationale, origin=candidate.origin, discovery=candidate.discovery,
    )


# --- provider helper admission (the M1 inner lane) -----------------------------
# A provider helper is a private single-cycle invariant of the grouped providers.
# It is proved on its own inside m2_provider_group and may be assumed only there,
# while closing the contract; it is never renamed into the cut host, never
# imported, and never read as evidence about the original property. The admitted
# roster is the fixed set of signals this exact elaboration declares inside the
# two unchanged provider instances, plus the original free inputs. Nothing here
# names, abbreviates or precomputes the relation between the providers.
HELPER_RESPONSE_ORIGIN = "helper-response"
HELPER_RESPONSE_DISCOVERY = "helper-response-candidate"
# name, width, kind
HELPER_SIGNALS = (
    ("rst", 1, "free_primary_input"),
    ("step", 1, "free_primary_input"),
    ("binary_count", WIDTH, "provider_group_output_vector"),
    ("gray_count", WIDTH, "provider_group_output_vector"),
    (f"{GROUP_INSTANCES[0]}.count", WIDTH, "provider_internal_state_vector"),
    (f"{GROUP_INSTANCES[1]}.count", WIDTH, "provider_internal_state_vector"),
    (f"{GROUP_INSTANCES[1]}.flip_mask", WIDTH, "provider_internal_combinational_vector"),
    (f"{GROUP_INSTANCES[1]}.lower_one_seen", 1, "provider_internal_combinational_bit"),
)
HELPER_VOCABULARY = tuple(name for name, _, _ in HELPER_SIGNALS)
HELPER_REFUSED = (
    ("clk", "the sampling clock itself, which is not a data signal of a single-cycle predicate"),
    (f"{GROUP_INSTANCES[1]}.{UNDRIVEN_LEAF}",
     "the undriven for-loop automatic variable of the unchanged gray provider, listed only by "
     "stopat -list_all and given no reviewed semantics in this lane"),
    ("shadow_count", "a consumer-side retained observer that the provider group does not elaborate"),
    ("bad", "the consumer's retained failure register; the original property is never rewritten"),
    ("s.count", "the consumer's passive shadow instance, absent from the provider group"),
    (OBSERVER_NET, "the cut host's anchor monitor, absent from the provider group"),
    (f"{DUT}.<any>", "cut-host hierarchy names; a provider helper is written in the group namespace"),
    (ORIGINAL_TARGET, "a property identifier, which is never a signal path"),
)
HELPER_NO_ALIAS_NOTE = (
    "Every admitted name is a signal this exact provider elaboration declares. No alias, "
    "abbreviation or precomputed relation is declared for you, and nothing in this request names "
    "the intended relation between the two providers."
)
HELPER_RECORD_KEYS = {
    "candidate_id", "expression", "signals", "origin", "discovery", "rationale",
}


@dataclass(frozen=True)
class HelperCandidate:
    """One admitted private invariant over the declared provider internals."""

    candidate_id: str
    expression: str
    signals: tuple[str, ...]
    origin: str
    discovery: str
    rationale: str


def helper_signals(tokens, vocabulary=HELPER_VOCABULARY):
    return tuple(sorted({token for token in tokens if token in vocabulary}))


def admit_helper(
    expression, *, candidate_id, rationale, signals=None, origin=HELPER_RESPONSE_ORIGIN,
    discovery=HELPER_RESPONSE_DISCOVERY,
):
    """Admit one returned provider helper over the declared provider internals.

    The same audited single-cycle grammar as a contract, over the provider
    vocabulary instead of the cut interface. Admission is vocabulary and shape
    only: it is not a proof, not a claim that the invariant holds, and not a
    match against any known answer.
    """
    tokens = vector_tokens(expression, HELPER_VOCABULARY)
    prefix = CANDIDATE_PREFIXES[HELPER_CANDIDATES]
    if not isinstance(candidate_id, str) or re.fullmatch(
        prefix + r"[A-Za-z0-9_]+", candidate_id,
    ) is None:
        raise ValueError(f"A provider helper candidate id must start with {prefix}")
    if origin != HELPER_RESPONSE_ORIGIN or discovery != HELPER_RESPONSE_DISCOVERY:
        raise ValueError("A returned provider helper must declare the helper-response channel")
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValueError("A generated provider helper must carry a nonempty rationale")
    referenced = helper_signals(tokens)
    if not referenced:
        raise ValueError("A provider helper must reference at least one declared signal")
    if signals is not None and tuple(sorted(signals)) != referenced:
        raise ValueError("Declared helper signals differ from the admitted expression")
    return HelperCandidate(candidate_id, expression, referenced, origin, discovery, rationale)


def readmit_helper(candidate):
    """Re-admit a typed provider helper under its own declared provenance."""
    if not isinstance(candidate, HelperCandidate):
        raise ValueError("A typed admitted provider helper is required")
    return admit_helper(
        candidate.expression, candidate_id=candidate.candidate_id,
        rationale=candidate.rationale, signals=candidate.signals,
        origin=candidate.origin, discovery=candidate.discovery,
    )


def readmit_helper_record(record):
    """Re-admit one durable provider helper record, field by field."""
    if not isinstance(record, dict) or record.keys() != HELPER_RECORD_KEYS:
        raise ValueError(
            "A recorded provider helper needs exactly " + ", ".join(sorted(HELPER_RECORD_KEYS))
        )
    signals = record["signals"]
    if not isinstance(signals, (list, tuple)):
        raise ValueError("A recorded provider helper must list its signals")
    return admit_helper(
        record["expression"], candidate_id=record["candidate_id"],
        rationale=record["rationale"], signals=list(signals), origin=record["origin"],
        discovery=record["discovery"],
    )


def trace_declared_paths(text):
    """Scope-qualified `$var` names of one VCD header, for namespace metadata only."""
    scope = []
    paths = []
    for line in text.splitlines():
        words = line.strip().split()
        if not words:
            continue
        head = words[0]
        if head == "$scope":
            if len(words) < 3:
                raise ValueError("Malformed trace scope")
            scope.append(words[2])
        elif head == "$upscope":
            if not scope:
                raise ValueError("Unbalanced trace scope")
            scope.pop()
        elif head == "$var":
            if len(words) < 6:
                raise ValueError("Malformed trace declaration")
            paths.append(".".join(scope + [words[4]]))
        elif head == "$enddefinitions":
            return tuple(paths)
    raise ValueError("Trace declarations are incomplete")


def read_candidate_artifact(data):
    """Read a strict, explicitly labeled offline candidate artifact.

    This is plumbing for a later typed vector-contract exchange. It is not a
    generation lane: a record claiming a model origin or model discovery is
    refused, and nothing here is routed through the one-bit helper or contract
    candidate tasks.
    """
    try:
        record = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise ValueError(f"Candidate artifact is not valid JSON: {error}") from error
    if not isinstance(record, dict) or record.keys() != ARTIFACT_KEYS:
        raise ValueError("A candidate artifact needs exactly " + ", ".join(sorted(ARTIFACT_KEYS)))
    if record["schema_version"] != 1:
        raise ValueError("Unsupported candidate artifact schema")
    if record["origin"] != OFFLINE_ORIGIN or record["discovery"] != HANDWRITTEN:
        raise ValueError("Only an explicitly labeled offline fixture candidate is accepted here")
    if record["model_id"] is not None:
        raise ValueError("A model-discovered contract requires the separate typed exchange step")
    candidate = admit_contract(
        record["expression"], candidate_id=record["id"], rationale=record["rationale"],
        origin=record["origin"], discovery=record["discovery"],
    )
    signals = record["signals"]
    if not isinstance(signals, list) or tuple(sorted(signals)) != candidate.signals:
        raise ValueError("Declared candidate signals differ from the admitted expression")
    return candidate


def contract_target(candidate):
    return CONTRACT_PREFIX + digest(candidate.expression.encode())


def helper_target(expression):
    return HELPER_PREFIX + digest(expression.encode())


def host_target(original=ORIGINAL_TARGET):
    """Map the original embedded assertion name into the reviewed host hierarchy."""
    prefix = f"{TASK}::{CONNECTED_TOP}."
    if not isinstance(original, str) or not original.startswith(prefix):
        raise ValueError("Expected the original embedded connected assertion name")
    label = original[len(prefix):]
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", label) is None:
        raise ValueError("Expected a simple original assertion label")
    return f"{TASK}::{CUT_HOST}.{DUT}.{label}"


HOST_ORIGINAL_TARGET = host_target()
HOST_ROSTER = (HOST_ORIGINAL_TARGET,)
TARGET_MAPPING = ((ORIGINAL_TARGET, HOST_ORIGINAL_TARGET),)


def host_predicate(expression):
    """Rename an admitted group contract into the reviewed host nets, token by token."""
    tokens = vector_tokens(expression)
    renamed = tuple(HOST_RENAMING.get(token, token) for token in tokens)
    predicate = " ".join(renamed)
    if vector_tokens(predicate, HOST_VOCABULARY) != renamed:
        raise ValueError("Host renaming did not preserve the admitted contract tokens")
    return predicate


# --- witness sampling and exact replay ----------------------------------------

_BIT = re.compile(r"\[([0-9]+)\]")
_RANGE = re.compile(r"\[([0-9]+):0\]")


@dataclass(frozen=True)
class VectorSample:
    first_sample: int
    rst: int
    step: int
    binary_count: int
    gray_count: int
    shadow_count: int
    bad: int


def flip_mask(count):
    """The pinned m2_gray_provider combinational mask, bit for bit."""
    if bin(count).count("1") % 2 == 0:
        return 1
    mask = 0
    lower_one_seen = False
    for index in range(1, WIDTH):
        bit = (count >> (index - 1)) & 1
        if bit and not lower_one_seen:
            mask |= 1 << index
        lower_one_seen = lower_one_seen or bool(bit)
    if not lower_one_seen:
        mask |= 1 << (WIDTH - 1)
    return mask


def expected_bad(sample):
    """The pinned connected bad update evaluated on one sampled boundary value."""
    return int(bool(
        sample.step and sample.gray_count == GRAY_FAILURE and sample.binary_count != BINARY_LIMIT
    ))


def anchor_control_samples(steps=ANCHOR_STEPS):
    """A known reachable non-failing prefix computed from the pinned RTL updates."""
    if not steps or any(step not in (0, 1) for step in steps):
        raise ValueError("The anchor control needs a nonempty binary step pattern")
    binary = gray = shadow = 0
    samples = []
    for index, step in enumerate(steps):
        samples.append(VectorSample(int(index == 0), 0, step, binary, gray, shadow, 0))
        if step:
            binary = (binary + 1) % MODULUS
            gray = (gray ^ flip_mask(gray)) % MODULUS
            shadow = (shadow + 1) % MODULUS
    return validate_anchor_samples(tuple(samples))


def _reference(words, width):
    """Return the declared signal name and bit index, or None for a whole signal."""
    name = words[4]
    suffix = ""
    if "[" in name:
        name, rest = name.split("[", 1)
        suffix = "[" + rest
    elif len(words) > 6:
        suffix = words[5]
    if not suffix or suffix == "$end":
        return name, None
    bit = _BIT.fullmatch(suffix)
    if bit is not None:
        return name, int(bit.group(1))
    span = _RANGE.fullmatch(suffix)
    if span is not None and int(span.group(1)) + 1 == width:
        return name, None
    raise ValueError(f"Unsupported trace reference {suffix} for {name}")


def _declarations(lines, top):
    """Collect one declaration per reviewed signal, vector or fully bit-blasted."""
    scope = []
    found = {}
    for line in lines:
        words = line.strip().split()
        if not words:
            continue
        head = words[0]
        if head == "$scope":
            if len(words) < 3:
                raise ValueError("Malformed trace scope")
            scope.append(words[2])
        elif head == "$upscope":
            if not scope:
                raise ValueError("Unbalanced trace scope")
            scope.pop()
        elif head == "$enddefinitions":
            break
        elif head == "$var":
            if len(words) < 6:
                raise ValueError("Malformed trace declaration")
            if not scope or scope[0] != top:
                continue
            try:
                width = int(words[2])
            except ValueError:
                raise ValueError("Malformed trace declaration width") from None
            identifier = words[3]
            name, bit = _reference(words, width)
            path = tuple(scope[1:])
            if path == () and name.startswith(f"{DUT}."):
                name = name[len(DUT) + 1:]
            if name not in WITNESS_SIGNALS or path not in WITNESS_SCOPES[name]:
                continue
            expected = WITNESS_SIGNALS[name]
            entry = found.get(name)
            if bit is None:
                if entry is not None or width != expected:
                    raise ValueError(f"Unexpected declaration for {name}")
                found[name] = ("vector", identifier)
                continue
            if width != 1 or not 0 <= bit < expected:
                raise ValueError(f"Unexpected bit declaration for {name}")
            if entry is None:
                entry = ("bits", {})
                found[name] = entry
            if entry[0] != "bits" or bit in entry[1]:
                raise ValueError(f"Unexpected bit declaration for {name}")
            entry[1][bit] = identifier
    missing = set(WITNESS_SIGNALS) - found.keys()
    if missing:
        raise ValueError("Missing native trace signals: " + ", ".join(sorted(missing)))
    for name, width in WITNESS_SIGNALS.items():
        kind, data = found[name]
        if kind == "bits" and sorted(data) != list(range(width)):
            raise ValueError(f"Partial bit declarations for {name}")
    return found


def _value(entry, width, frame):
    """Resolve one concrete sampled value, or None when nothing was dumped yet."""
    kind, data = entry
    if kind == "vector":
        bits = frame.get(data)
        if bits is None:
            return None
    else:
        chars = []
        for index in range(width - 1, -1, -1):
            char = frame.get(data[index])
            if char is None:
                return None
            chars.append(char)
        bits = "".join(chars)
    if not bits or len(bits) > width or any(char not in "01" for char in bits):
        raise ValueError("Native trace sample is unresolved, partial, or wider than declared")
    return int(bits, 2)


def read_vector_witness(path, trace_length, top=CUT_HOST):
    """Read concrete rising-edge samples of the reviewed host signal roster."""
    lines = iter(Path(path).read_text(encoding="utf-8").splitlines())
    declarations = _declarations(lines, top)
    frames = []
    pending = {}
    for line in lines:
        token = line.strip()
        if not token:
            continue
        if token.startswith("#"):
            frames.append(dict(pending))
        elif token[0] in "01xXzZ":
            pending[token[1:]] = token[0]
        elif token[0] in "bB":
            bits, _, identifier = token[1:].partition(" ")
            identifier = identifier.strip()
            if not bits or not identifier:
                raise ValueError("Malformed vector value change")
            pending[identifier] = bits
        elif token[0] in "rR":
            raise ValueError("Unsupported real value in the native trace")
    frames.append(dict(pending))

    samples = []
    previous = 0
    for frame in frames:
        clock = _value(declarations["clk"], 1, frame)
        level = 0 if clock is None else clock
        if level == 1 and previous == 0:
            values = {}
            for name, width in WITNESS_SIGNALS.items():
                if name == "clk":
                    continue
                value = _value(declarations[name], width, frame)
                if value is None:
                    raise ValueError(f"Missing concrete sample for {name}")
                values[name] = value
            samples.append(VectorSample(**values))
        previous = level
    return validate_failure_samples(tuple(samples), trace_length)


def _validate_common(samples, trace_length=None):
    """Shared sampling, anchoring and retained-history checks; never repair."""
    if not samples or any(not isinstance(sample, VectorSample) for sample in samples):
        raise ValueError("Expected concrete initialized rising-edge samples")
    if trace_length is not None and (trace_length < 1 or len(samples) != trace_length):
        raise ValueError(f"Expected {trace_length} samples, found {len(samples)}")
    for name, width in WITNESS_SIGNALS.items():
        if name == "clk":
            continue
        limit = MODULUS if width == WIDTH else 2
        if any(not 0 <= getattr(sample, name) < limit for sample in samples):
            raise ValueError(f"Sampled {name} is outside its declared width")
    if any(sample.rst for sample in samples):
        raise ValueError("A verified sample cannot assert the de-asserted original reset")
    if samples[0].first_sample != 1 or any(sample.first_sample for sample in samples[1:]):
        raise ValueError("The anchor monitor does not mark exactly the initialized first sample")
    if samples[0].shadow_count or samples[0].bad:
        raise ValueError("Expected the initialized reset state in the first sample")
    for index, sample in enumerate(samples[:-1]):
        following = samples[index + 1]
        if following.shadow_count != (sample.shadow_count + sample.step) % MODULUS:
            raise ValueError("Retained shadow history is not sampled on consecutive edges")
        if following.bad != expected_bad(sample):
            raise ValueError("Retained failure register does not follow the sampled values")
    return samples


def validate_failure_samples(samples, trace_length=None):
    """The actual cut counterexample: the original failure holds only at the end."""
    _validate_common(samples, trace_length)
    if any(sample.bad for sample in samples[:-1]):
        raise ValueError("Expected the original failure only in the last sample")
    if not samples[-1].bad:
        raise ValueError("Expected the original failure in the last sample")
    return samples


def validate_anchor_samples(samples, trace_length=None):
    """The non-failing feasibility control: a reachable prefix with no failure."""
    _validate_common(samples, trace_length)
    if any(sample.bad for sample in samples):
        raise ValueError("The anchor control prefix must not contain the original failure")
    binary = gray = shadow = 0
    for sample in samples:
        if (sample.binary_count, sample.gray_count, sample.shadow_count) != (binary, gray, shadow):
            raise ValueError("The anchor control prefix is not the computed reachable prefix")
        if sample.step:
            binary = (binary + 1) % MODULUS
            gray = (gray ^ flip_mask(gray)) % MODULUS
            shadow = (shadow + 1) % MODULUS
    return samples


def _frames(samples):
    frames = []
    for index, sample in enumerate(samples):
        frames.append("(" + " && ".join([
            "!rst",
            OBSERVER_NET if index == 0 else "!" + OBSERVER_NET,
            f"step == 1'b{sample.step}",
            f"{DUT}.binary_count == 24'h{sample.binary_count:06x}",
            f"{DUT}.gray_count == 24'h{sample.gray_count:06x}",
            f"{DUT}.shadow_count == 24'h{sample.shadow_count:06x}",
            f"{DUT}.bad" if sample.bad else f"!{DUT}.bad",
        ]) + ")")
    return _reject_reset_anchor(" ##1 ".join(frames))


def _reject_reset_anchor(sequence):
    """Refuse any cover frame that requires the de-asserted original reset."""
    for frame in sequence.split(" ##1 "):
        if "!rst" not in frame:
            raise ValueError(RESET_ANCHOR_REFUSED)
    return sequence


def failure_cover(samples):
    """Pin the exact witness prefix, anchored at the initialized sample."""
    return _frames(validate_failure_samples(samples))


def anchor_cover(samples):
    """Pin the known reachable non-failing control prefix under the same anchor."""
    return _frames(validate_anchor_samples(samples))


def replay_target(samples):
    return REPLAY_PREFIX + digest(failure_cover(samples).encode())


def anchor_target(samples):
    return ANCHOR_PREFIX + digest(anchor_cover(samples).encode())


def witness_projection(samples, trace_length, raw_sha256, kind=FAILURE_PREFIX):
    """The hashed derivative of the native trace or control prefix used as a cover."""
    if kind == FAILURE_PREFIX:
        cover, target = failure_cover(samples), replay_target(samples)
    elif kind == ANCHOR_PREFIX_KIND:
        cover, target = anchor_cover(samples), anchor_target(samples)
    else:
        raise ValueError("Unknown replay prefix kind: " + str(kind))
    return {
        "schema_version": 1, "prefix_kind": kind, "top": CUT_HOST, "trace_length": trace_length,
        "raw_sha256": raw_sha256, "signal_widths": dict(sorted(WITNESS_SIGNALS.items())),
        "samples": [
            {
                "first_sample": sample.first_sample, "rst": sample.rst, "step": sample.step,
                "binary_count": sample.binary_count, "gray_count": sample.gray_count,
                "shadow_count": sample.shadow_count, "bad": sample.bad,
            }
            for sample in samples
        ],
        "cover": cover, "cover_target": target, "anchor": ANCHOR_RULE,
        "refused_anchor": RESET_ANCHOR_REFUSED,
    }


# --- native boundary metadata --------------------------------------------------

PORT_KEYS = {
    "event", "instance", "module", "name", "direction", "width", "parent_net", "parent_width",
    "equivalent", "inputs", "outputs", "parameters",
}
HOST_KEYS = {
    "event", "top", "dut_instance", "dut_module", "dut_inputs", "dut_outputs",
    "observer_instance", "observer_module", "observer_inputs", "observer_outputs",
    "observer_net", "observer_width", "observer_equivalent",
    "dut_clk_equivalent", "dut_rst_equivalent", "dut_step_equivalent",
}
INVENTORY_KEYS = {"stopats", "stopats_user", "env_stopats", "all_stopats"}
CONTEXT_KEYS = {
    "event", "top", "target", "clock_config", "task_clock", "fastest_clocks", "assert_roster",
}
PRECUT_KEYS = CONTEXT_KEYS | INVENTORY_KEYS
BOUNDARY_KEYS = CONTEXT_KEYS | INVENTORY_KEYS
UNCUT_KEYS = CONTEXT_KEYS | INVENTORY_KEYS | {"cover_tails", "assume_tails"}
GROUP_KEYS = CONTEXT_KEYS | INVENTORY_KEYS | {"assert_tails", "assume_tails"}


@dataclass(frozen=True)
class GrayPort:
    instance: str
    module: str
    name: str
    direction: str
    width: int
    parent_net: str
    parent_width: int
    equivalent_nets: tuple[str, ...]
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    parameters: str

    def projection(self):
        """The context-independent identity compared across the two elaborations."""
        return (
            self.module, self.name, self.direction, self.width, self.parent_width,
            self.inputs, self.outputs, self.parameters,
        )


@dataclass(frozen=True)
class HostObserver:
    top: str
    dut_instance: str
    dut_module: str
    dut_inputs: tuple[str, ...]
    dut_outputs: tuple[str, ...]
    observer_instance: str
    observer_module: str
    observer_inputs: tuple[str, ...]
    observer_outputs: tuple[str, ...]
    observer_net: str
    observer_width: int
    observer_equivalent: tuple[str, ...]
    dut_input_equivalents: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True)
class NativeInventory:
    """The raw documented stopat inventories plus their reviewed classification."""

    stopats: tuple[str, ...]
    stopats_user: tuple[str, ...]
    env_stopats: tuple[str, ...]
    all_stopats: tuple[str, ...]
    classified: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class GrayCutBoundary:
    top: str
    task: str
    target: str
    observer: HostObserver
    ports: tuple[GrayPort, ...]
    clock_configuration: str
    task_clock: str
    fastest_clocks: str
    primary_inputs: tuple[str, ...]
    undriven_signals: tuple[str, ...]
    undriven_mapping: tuple[tuple[str, ...], ...]
    before: NativeInventory
    after: NativeInventory
    assert_roster: tuple[str, ...]


@dataclass(frozen=True)
class UncutBoundary:
    top: str
    task: str
    target: str
    observer: HostObserver
    clock_configuration: str
    task_clock: str
    fastest_clocks: str
    primary_inputs: tuple[str, ...]
    undriven_signals: tuple[str, ...]
    inventory: NativeInventory
    assert_roster: tuple[str, ...]
    cover_tails: tuple[str, ...]
    assume_tails: tuple[str, ...]

    def anchor_identity(self):
        """Everything except the cover target: the shared anchor/loader context."""
        return (
            self.top, self.task, self.observer, self.clock_configuration, self.task_clock,
            self.fastest_clocks, self.primary_inputs, self.undriven_signals, self.inventory,
            self.assert_roster, self.assume_tails,
        )


@dataclass(frozen=True)
class GroupBoundary:
    top: str
    target: str
    ports: tuple[GrayPort, ...]
    clock_configuration: str
    task_clock: str
    fastest_clocks: str
    primary_inputs: tuple[str, ...]
    undriven_signals: tuple[str, ...]
    inventory: NativeInventory
    assert_roster: tuple[str, ...]
    assert_tails: tuple[str, ...]
    assume_tails: tuple[str, ...]


def classify_inventory(top, raw, cut_instances=()):
    """Classify a raw `stopat -list_all` inventory, refusing any unreviewed entry.

    `-list_all` includes undriven signals, so the reviewed roster is the original
    free primary inputs plus the reviewed undriven elaboration signals of this
    exact source, plus the cuts actually applied. Before any cut the roster is
    compared with the inventory observed natively. After a cut every entry must
    be a recognized reviewed name and each applied cut must appear, named either
    by its instance or by its single verified output; the proof run reported the
    instance form.
    """
    if top not in UNDRIVEN_SIGNALS:
        raise ValueError("Unknown reviewed top for a native inventory: " + str(top))
    names = tuple(raw.split())
    if len(set(names)) != len(names):
        raise ValueError("Duplicate native stopat inventory entry")
    recognized = {name: "primary_input" for name in FREE_INPUTS}
    for name in UNDRIVEN_SIGNALS[top]:
        recognized[name] = "undriven_elaboration_signal"
    for instance in cut_instances:
        recognized[instance] = "applied_cut"
        recognized[f"{instance}.count"] = "applied_cut"
    classified = []
    for name in names:
        if name not in recognized:
            raise ValueError(f"Unrecognized native stopat inventory entry: {name}")
        classified.append((name, recognized[name]))
    covered = set(names)
    if not set(FREE_INPUTS) | set(UNDRIVEN_SIGNALS[top]) <= covered:
        raise ValueError("Native inventory lost a reviewed primary input or undriven signal")
    for instance in cut_instances:
        if not {instance, f"{instance}.count"} & covered:
            raise ValueError(f"Native inventory does not list the applied cut {instance}")
    if not cut_instances and tuple(sorted(names)) != PRECUT_INVENTORY[top]:
        raise ValueError("Pre-cut native inventory differs from the observed reviewed roster")
    return tuple(classified)


def cut_inventory(raw, cut_instances):
    """Classify a stopat list that must contain exactly the applied reviewed cuts.

    Each reviewed cut must appear exactly once, named either by its instance or
    by its single verified output. Unlike `-list_all` this list carries the
    authoritative statement of which cuts are in effect.
    """
    names = tuple(raw.split())
    if len(set(names)) != len(names):
        raise ValueError("Duplicate native stopat entry")
    recognized = {}
    for instance in cut_instances:
        recognized[instance] = instance
        recognized[f"{instance}.count"] = instance
    mapped = []
    for name in names:
        if name not in recognized:
            raise ValueError(f"Unexpected native stopat entry: {name}")
        mapped.append(recognized[name])
    if sorted(mapped) != sorted(cut_instances):
        raise ValueError("Native stopat list is not exactly the reviewed cut")
    return names


def _inventory(row, top, cut_instances=()):
    """Validate and record one context's documented stopat inventories."""
    if row["env_stopats"].split():
        raise ValueError("Unexpected native environment cut")
    return NativeInventory(
        cut_inventory(row["stopats"], cut_instances),
        cut_inventory(row["stopats_user"], cut_instances),
        (),
        tuple(row["all_stopats"].split()),
        classify_inventory(top, row["all_stopats"], cut_instances),
    )


def _rows(events, name, keys):
    rows = [event for event in events if isinstance(event, dict) and event.get("event") == name]
    for row in rows:
        if row.keys() != keys:
            raise ValueError(f"Unexpected native {name} record fields")
    return rows


def _clock_configuration(value):
    if not value.startswith(CLOCK_CONFIG_PREFIX) or CLOCK_RATE not in value:
        raise ValueError("Unexpected native clock configuration or rate")
    return value


def _ports(events, spec):
    """Parse exactly the two reviewed provider output boundaries of one context."""
    rows = _rows(events, "gray_port", PORT_KEYS)
    ports = []
    for instance, module, net in spec:
        matching = [row for row in rows if row.get("instance") == instance]
        if len(matching) != 1:
            raise ValueError(f"Expected one native port record for {instance}")
        row = matching[0]
        full = f"{instance}.count"
        equivalent = tuple(sorted(row["equivalent"].split()))
        if (
            row["module"] != module or row["name"] != "count" or row["direction"] != "output"
            or row["width"] != str(WIDTH) or row["parent_net"] != net
            or row["parent_width"] != str(WIDTH)
            or not {net, full} <= set(equivalent)
            or set(FREE_INPUTS) & set(equivalent)
            or OBSERVER_NET in set(equivalent)
            or tuple(sorted(row["inputs"].split())) != FREE_INPUTS
            or tuple(row["outputs"].split()) != ("count",)
        ):
            raise ValueError(f"Unreviewed provider boundary metadata for {instance}")
        ports.append(GrayPort(
            instance, module, "count", "output", WIDTH, net, WIDTH, equivalent,
            FREE_INPUTS, ("count",), row["parameters"],
        ))
    if len(rows) != len(ports):
        raise ValueError("Unexpected extra native port record")
    return tuple(ports)


def _observer(events):
    """Parse the passive monitor and the unchanged connected instantiation."""
    rows = _rows(events, "gray_host", HOST_KEYS)
    if len(rows) != 1:
        raise ValueError("Expected exactly one native host record")
    row = rows[0]
    observer_equivalent = tuple(sorted(row["observer_equivalent"].split()))
    inputs = []
    for name in FREE_INPUTS:
        equivalent = tuple(sorted(row[f"dut_{name}_equivalent"].split()))
        if (
            not {name, f"{DUT}.{name}"} <= set(equivalent)
            or OBSERVER_NET in set(equivalent)
        ):
            raise ValueError(f"The connected input {name} is not the original free parent net")
        inputs.append((name, equivalent))
    if (
        row["top"] != CUT_HOST or row["dut_instance"] != DUT or row["dut_module"] != CONNECTED_TOP
        or tuple(sorted(row["dut_inputs"].split())) != FREE_INPUTS
        or row["dut_outputs"] != ""
        or row["observer_instance"] != OBSERVER_INSTANCE
        or row["observer_module"] != OBSERVER_MODULE
        or tuple(sorted(row["observer_inputs"].split())) != OBSERVER_INPUTS
        or tuple(row["observer_outputs"].split()) != (OBSERVER_NET,)
        or row["observer_net"] != OBSERVER_NET or row["observer_width"] != "1"
        or not {OBSERVER_NET, f"{OBSERVER_INSTANCE}.{OBSERVER_NET}"} <= set(observer_equivalent)
        or set(FREE_INPUTS) & set(observer_equivalent)
    ):
        raise ValueError("Unreviewed host, connected instance, or monitor metadata")
    return HostObserver(
        CUT_HOST, DUT, CONNECTED_TOP, FREE_INPUTS, (), OBSERVER_INSTANCE, OBSERVER_MODULE,
        OBSERVER_INPUTS, (OBSERVER_NET,), OBSERVER_NET, 1, observer_equivalent, tuple(inputs),
    )


def parse_cut_boundary(events, target=HOST_ORIGINAL_TARGET):
    """Validate the pre-cut and post-cut inventories of the reviewed vector cut."""
    precut = _rows(events, "gray_precut", PRECUT_KEYS)
    boundary = _rows(events, "gray_boundary", BOUNDARY_KEYS)
    if len(precut) != 1 or len(boundary) != 1:
        raise ValueError("Expected exactly one native pre-cut and one post-cut record")
    before, after = precut[0], boundary[0]
    clocks = _clock_configuration(before["clock_config"])
    for row in (before, after):
        if (
            row["top"] != CUT_HOST or row["target"] != target or row["task_clock"] != ""
            or row["fastest_clocks"] != "clk" or row["clock_config"] != clocks
            or row["env_stopats"] != "" or tuple(row["assert_roster"].split()) != HOST_ROSTER
        ):
            raise ValueError("Native cut changed the original top, target, roster, or clocking")
    return GrayCutBoundary(
        CUT_HOST, TASK, target, _observer(events), _ports(events, CUT_PORTS), clocks, "", "clk",
        FREE_INPUTS, UNDRIVEN_SIGNALS[CUT_HOST], UNDRIVEN_MAPPING,
        _inventory(before, CUT_HOST), _inventory(after, CUT_HOST, CUT_INSTANCES), HOST_ROSTER,
    )


def parse_uncut_boundary(events, target):
    """Validate a clean uncut host context carrying exactly one cover."""
    rows = _rows(events, "gray_uncut", UNCUT_KEYS)
    if len(rows) != 1:
        raise ValueError("Expected exactly one native uncut record")
    row = rows[0]
    if (
        row["top"] != CUT_HOST or row["target"] != target or row["task_clock"] != ""
        or row["fastest_clocks"] != "clk"
        or tuple(row["assert_roster"].split()) != HOST_ROSTER
        or tuple(row["cover_tails"].split()) != (target,)
        or row["assume_tails"] != ""
    ):
        raise ValueError("Unexpected native uncut replay context or property inventory")
    return UncutBoundary(
        CUT_HOST, TASK, target, _observer(events), _clock_configuration(row["clock_config"]),
        "", "clk", FREE_INPUTS, UNDRIVEN_SIGNALS[CUT_HOST], _inventory(row, CUT_HOST),
        HOST_ROSTER, (target,), (),
    )


def parse_group_boundary(events, target, support=()):
    """Validate the provider-group proof context and its exact property inventory."""
    rows = _rows(events, "gray_group", GROUP_KEYS)
    if len(rows) != 1:
        raise ValueError("Expected exactly one native provider-group record")
    row = rows[0]
    expected_assumes = tuple(sorted(support))
    roster = tuple(row["assert_roster"].split())
    if (
        row["top"] != GROUP_TOP or row["target"] != target or row["task_clock"] != ""
        or row["fastest_clocks"] != "clk"
        or tuple(row["assert_tails"].split()) != (target,)
        or tuple(sorted(row["assume_tails"].split())) != expected_assumes
        # The raw roster is recorded; its namespace tails must be the same
        # single created assertion, so no other assertion is present.
        or tuple(sorted(name.rsplit("::", 1)[-1] for name in roster)) != (target,)
    ):
        raise ValueError("Unexpected native provider-group context or property inventory")
    return GroupBoundary(
        GROUP_TOP, target, _ports(events, GROUP_PORTS),
        _clock_configuration(row["clock_config"]), "", "clk", FREE_INPUTS,
        UNDRIVEN_SIGNALS[GROUP_TOP], _inventory(row, GROUP_TOP), roster, (target,),
        expected_assumes,
    )


# --- proof contexts ------------------------------------------------------------

def environment(setup_sha256):
    if re.fullmatch(r"[0-9a-f]{64}", str(setup_sha256)) is None:
        raise ValueError("A proof setup fingerprint is required")
    return f"{BASE_ENVIRONMENT}:setup-sha256:{setup_sha256}"


def host_model(wrappers_sha256=WRAPPERS_SHA256):
    return f"sha256:{DESIGN_SHA256}:{wrappers_sha256}:{CUT_HOST}"


def group_model(wrappers_sha256=WRAPPERS_SHA256):
    return f"sha256:{DESIGN_SHA256}:{wrappers_sha256}:{GROUP_TOP}"


def cut_context(fingerprint, target=HOST_ORIGINAL_TARGET, wrappers_sha256=WRAPPERS_SHA256):
    return ProofContext(host_model(wrappers_sha256), fingerprint, RESET, CUT_SCOPE, target)


def replay_context(fingerprint, samples, wrappers_sha256=WRAPPERS_SHA256):
    return ProofContext(
        host_model(wrappers_sha256), fingerprint, RESET, REPLAY_SCOPE, replay_target(samples),
    )


def anchor_context(fingerprint, samples, wrappers_sha256=WRAPPERS_SHA256):
    return ProofContext(
        host_model(wrappers_sha256), fingerprint, RESET, REPLAY_SCOPE, anchor_target(samples),
    )


def group_context(fingerprint, target, wrappers_sha256=WRAPPERS_SHA256):
    return ProofContext(group_model(wrappers_sha256), fingerprint, RESET, GROUP_SCOPE, target)


# --- native result admission and verdict classification ------------------------

# `facts.ProofEvidence` keeps the general fact model and does not carry the
# native helper flag, so this adapter states its own requirement here: every
# verdict it reads must come from one ordinary-assertion property record.
ORDINARY_FLAGS = (("helper", "0"), ("target_bound", "0"), ("sst", "0"))
ORDINARY_REQUIRED = "Native result is not a single ordinary-assertion property record"


def ordinary_property(events, context, kind):
    """Return the one ordinary-assertion record for this query, else None.

    Helper-mode, bounded and SST records are refused here rather than later: a
    verdict in this lane is only read from an ordinary assertion or cover result
    for the exact target of the exact query kind.
    """
    records = [
        event for event in events
        if isinstance(event, dict) and event.get("event") == "property"
        and event.get("property") == context.target and event.get("query_kind") == kind
    ]
    if len(records) != 1:
        return None
    record = records[0]
    if any(record.get(flag) != value for flag, value in ORDINARY_FLAGS):
        return None
    return record


def native_evidence(result, context, kind):
    """Mint this lane's evidence, keeping only one ordinary-assertion record."""
    record = ordinary_property(result.get("events", ()), context, kind)
    errors = tuple(result.get("artifact_errors", ()))
    if record is None and result.get("outcome") == "completed" and ORDINARY_REQUIRED not in errors:
        errors = errors + (ORDINARY_REQUIRED,)
    return ProofEvidence.from_run(
        dict(result, events=[] if record is None else [record], artifact_errors=errors),
        context, query_kind=kind,
    )


def _clean_native_result(evidence, context, kind):
    """The requirements shared by every verdict this lane reads."""
    return (
        isinstance(evidence, ProofEvidence) and evidence.context == context
        and evidence.query_kind == kind and evidence.native_target == context.target
        and bool(evidence.run_id) and evidence.outcome == "completed"
        and not evidence.artifact_errors and evidence.retained_slot is None
        and evidence.sources_changed is False and evidence.sst == "0"
        and evidence.target_bound in (0, "0")
    )


# --- the canonical proof summary of one native result --------------------------
# A later reuse of a recorded proof needs more than the identity of the run it
# came from: the typed result and the reviewed boundary records it is reused
# with must be the ones that run actually produced. This projection is what a
# driver captures immutably beside the run and what a reuse re-checks against,
# normalised through the shared JSON encoder so a record that has travelled
# through a state file (tuples become lists) compares equal to the captured one.
PROOF_SUMMARY_SCHEMA = 1


def boundary_events(events):
    """The reviewed native boundary records of one result, in order."""
    return [
        dict(event) for event in events
        if isinstance(event, dict) and str(event.get("event", "")).startswith("gray_")
    ]


def proof_summary(evidence, events, context=None):
    """The canonical projection of one native proof: context, result, boundary.

    This is a projection of records this lane already produced, not a new proof
    object: nothing here decides a verdict, and the existing gates still read
    the typed evidence and parse the boundary themselves.
    """
    if not isinstance(evidence, ProofEvidence):
        raise ValueError("A typed native result is required for a proof summary")
    context = context or evidence.context
    if not isinstance(context, ProofContext):
        raise ValueError("A typed proof context is required for a proof summary")
    record = {
        "schema_version": PROOF_SUMMARY_SCHEMA,
        "context": asdict(context),
        "evidence": asdict(evidence),
        "events": boundary_events(events),
    }
    # Round-trip through the shared encoder so tuples and lists cannot differ.
    return json.loads(json_bytes(record).decode("utf-8"))


def proof_summary_digest(summary):
    return digest(json_bytes(summary))


def clean_ordinary_result(evidence, context, kind):
    """The shared cleanliness gate, for a caller that must classify a non-verdict.

    A result that fails this is unusable: dirty artifacts, a changed source, a
    retained slot, an incomplete run, a bounded or SST record or a foreign
    context. It says nothing about the property either way.
    """
    return _clean_native_result(evidence, context, kind)


def proved(evidence, context, kind):
    """A real completed ordinary native proof event for exactly this query."""
    return (
        _clean_native_result(evidence, context, kind)
        and evidence.verdict() is FactStatus.CONDITIONAL
    )


def cut_classification(evidence, context, kind):
    """Route the initialized cut query without turning unknown into a result."""
    if not _clean_native_result(evidence, context, kind):
        return "pending"
    verdict = evidence.verdict()
    if verdict is FactStatus.CONDITIONAL:
        return "proved"
    if verdict is FactStatus.REJECTED:
        return "cex"
    return "pending"


def cover_classification(evidence, context, kind):
    """SAT only for a completed covered query; bounded or unknown stays pending."""
    if not (
        _clean_native_result(evidence, context, kind)
        and evidence.status == evidence.validity == evidence.raw_reason
    ):
        return "pending"
    return {"sat": "sat", "unsat": "unsat"}.get(replay_outcome(evidence.status), "pending")


def same_anchor_context(control, replay):
    """The feasibility control and the actual replay must share the anchor context."""
    return (
        isinstance(control, UncutBoundary) and isinstance(replay, UncutBoundary)
        and control.anchor_identity() == replay.anchor_identity()
        and control.target != replay.target
    )


def anchor_control_admitted(evidence, context, boundary, samples):
    """Only a covered control under a verified anchor context licenses replay reading."""
    if not isinstance(boundary, UncutBoundary) or boundary.target != context.target:
        return False
    try:
        validate_anchor_samples(samples)
        if anchor_target(samples) != context.target:
            return False
    except ValueError:
        return False
    return cover_classification(evidence, context, ANCHOR_KIND) == "sat"


# --- independently checked contract transfer -----------------------------------

@dataclass(frozen=True)
class HelperLink:
    """One independently proved, same-context provider helper. Never exported as C.

    A reviewed-template link carries its template name; a generated link carries
    the admitted candidate instead, so it can be re-admitted under its own
    provenance at every use. One of the two is required: an expression with
    neither is not an admitted provider helper.
    """

    expression: str
    template: str
    run: str
    context: ProofContext
    evidence: ProofEvidence
    candidate: "HelperCandidate | None" = None


@dataclass(frozen=True)
class ContractProof:
    candidate: VectorCandidate
    context: ProofContext
    run: str
    evidence: ProofEvidence
    group: GroupBoundary
    support: tuple[HelperLink, ...] = ()


@dataclass(frozen=True)
class GrayCutTransfer:
    contract: ContractProof
    cut_boundary: GrayCutBoundary
    native_context: ProofContext
    host_predicate: str
    target_mapping: tuple[tuple[str, str], ...]
    port_mapping: tuple[tuple[str, str, str, str], ...]
    undriven_mapping: tuple[tuple[str, ...], ...]
    undriven_justification: str
    design_sha256: str
    wrappers_sha256: str
    loader_sha256: str
    support_pins: tuple[tuple[str, str], ...]
    anchor: str
    projection: tuple[tuple[str, str], ...]
    kind: str = "shared_gray_vector_transfer"


def support_names(count):
    return tuple(f"{SUPPORT_PREFIX}{index}" for index in range(count))


def projected_contexts_agree(cut_boundary, group):
    """Both elaborations must show the same reviewed boundary and the same clocking.

    Each primary input roster is compared with the reviewed roster separately,
    so a boundary that drifts from it is rejected even when both sides drift the
    same way.
    """
    if not isinstance(cut_boundary, GrayCutBoundary) or not isinstance(group, GroupBoundary):
        return False
    return (
        tuple(port.projection() for port in cut_boundary.ports)
        == tuple(port.projection() for port in group.ports)
        and cut_boundary.primary_inputs == FREE_INPUTS
        and group.primary_inputs == FREE_INPUTS
        and cut_boundary.clock_configuration == group.clock_configuration
        and cut_boundary.task_clock == group.task_clock
        and cut_boundary.fastest_clocks == group.fastest_clocks
    )


def helper_assumptions(links):
    """The exact assumption names and predicates one conditional C query imports.

    Provider helpers are assumed only inside the provider-group context where
    each was independently proved, in this recorded order, and are never renamed
    into the cut host. Every generated helper is re-admitted here, so a recorded
    expression that no longer admits cannot become an assumption.
    """
    if not links:
        raise ValueError("A conditional provider query needs at least one proved helper")
    pairs = []
    for name, link in zip(support_names(len(links)), links):
        if not isinstance(link, HelperLink):
            raise ValueError("Provider support must be a typed helper link")
        if link.candidate is not None and (
            readmit_helper(link.candidate) != link.candidate
            or link.candidate.expression != link.expression
        ):
            raise ValueError("A recorded provider helper is not an admitted expression")
        pairs.append((name, link.expression))
    return tuple(pairs)


def _validate_support(contract):
    """Each helper must be independently proved in the same provider context."""
    if not isinstance(contract.group, GroupBoundary):
        raise ValueError("A typed provider-group inventory is required")
    runs = set()
    for link in contract.support:
        if not isinstance(link, HelperLink):
            raise ValueError("Provider support must be a typed helper link")
        if link.candidate is not None:
            # A generated provider helper matches no reviewed template and is
            # re-admitted under the helper-response channel instead.
            if link.template is not None:
                raise ValueError("A generated provider helper matches no reviewed template")
            if (
                readmit_helper(link.candidate) != link.candidate
                or link.candidate.expression != link.expression
            ):
                raise ValueError("A recorded provider helper is not an admitted expression")
        elif link.template is None or classify(link.expression) != link.template:
            raise ValueError("A provider helper must be an admitted reviewed expression")
        # Dependency closure is not part of ProofEvidence.verdict, so a helper
        # whose own result declares dependencies is not an independent proof
        # here, whatever that verdict says.
        if link.evidence.dependencies:
            raise ValueError("A provider helper result must not declare proof dependencies")
        if not link.evidence.run_id or Path(link.run).name != link.evidence.run_id:
            raise ValueError("A provider helper run directory does not carry its native run id")
        if link.expression == contract.candidate.expression:
            raise ValueError("A private helper must not be exported as the contract")
        if link.context != ProofContext(
            contract.context.model, contract.context.environment, contract.context.reset,
            contract.context.scope, helper_target(link.expression),
        ):
            raise ValueError("A provider helper was not proved in this provider context")
        if not proved(link.evidence, link.context, HELPER_KIND):
            raise ValueError("A provider helper has no completed native proof event")
        if not link.run or link.run in runs or link.run == contract.run:
            raise ValueError("Each provider helper needs its own native run")
        runs.add(link.run)
    if contract.group.assume_tails != support_names(len(contract.support)):
        raise ValueError("Provider assumption inventory does not match the proved support")
    if contract.evidence.dependencies:
        raise ValueError("Native contract evidence must not declare ledger dependencies here")


def transfer_contract(
    contract, cut_boundary, native_context, *, design_sha256, wrappers_sha256, loader_sha256,
    support_pins,
):
    """Bind one independently proved provider contract to the verified vector cut.

    This never proves C on the connected model, never accepts a fabricated native
    event, and refuses changed RTL, wrappers, loader, widths, clocking or foreign
    proof contexts.
    """
    if (
        not isinstance(contract, ContractProof)
        or not isinstance(contract.candidate, VectorCandidate)
        or not isinstance(native_context, ProofContext)
    ):
        raise ValueError("A typed contract proof, candidate and native cut context are required")
    if design_sha256 != DESIGN_SHA256 or wrappers_sha256 != WRAPPERS_SHA256:
        raise ValueError("Pinned case RTL or reviewed wrapper text changed")
    if re.fullmatch(r"[0-9a-f]{64}", str(loader_sha256)) is None:
        raise ValueError("The recorded native loader digest is required")
    pins = tuple(tuple(pin) for pin in support_pins)
    if not pins or any(
        len(pin) != 2 or not pin[0] or re.fullmatch(r"[0-9a-f]{64}", str(pin[1])) is None
        for pin in pins
    ):
        raise ValueError("Recorded support script pins are required")
    # Re-admit under the candidate's own provenance: a generated contract is
    # re-checked against the audited interface vocabulary, never against the
    # reviewed template list.
    if readmit_candidate(contract.candidate) != contract.candidate:
        raise ValueError("The recorded contract candidate is not an admitted expression")
    fingerprint = native_context.environment
    if native_context != cut_context(fingerprint, wrappers_sha256=wrappers_sha256):
        raise ValueError("The native cut context is not the original connected obligation")
    if contract.context != group_context(
        fingerprint, contract_target(contract.candidate), wrappers_sha256,
    ):
        raise ValueError("The contract was not proved in the pinned provider-group context")
    if contract.context.model == native_context.model:
        raise ValueError("A connected reproof of C is neither required nor accepted")
    if not contract.run or not proved(contract.evidence, contract.context, CONTRACT_KIND):
        raise ValueError("The contract has no completed native proof event for this context")
    # The run identity is one directory whose basename is the native run id, so
    # the recorded run and the recorded result cannot name different runs.
    if Path(contract.run).name != contract.evidence.run_id:
        raise ValueError("The contract run directory does not carry its native run id")
    _validate_support(contract)
    if not isinstance(cut_boundary, GrayCutBoundary) or cut_boundary != parse_cut_boundary(
        _boundary_events(cut_boundary), cut_boundary.target,
    ):
        raise ValueError("The native cut boundary is not the reviewed verified inventory")
    if cut_boundary.target != native_context.target or cut_boundary.target != HOST_ORIGINAL_TARGET:
        raise ValueError("The native cut did not keep the original single mapped target")
    group = contract.group
    if not isinstance(group, GroupBoundary) or group.target != contract.context.target:
        raise ValueError("The provider-group inventory does not bind the contract target")
    if not projected_contexts_agree(cut_boundary, group):
        raise ValueError("Provider-group and connected boundary metadata differ")
    if tuple(
        (cut.instance, group_port.instance, cut.parent_net, group_port.parent_net)
        for cut, group_port in zip(cut_boundary.ports, group.ports)
    ) != PORT_MAPPING:
        raise ValueError("The recorded instance and net mapping is not the reviewed projection")
    # The reviewed undriven elaboration signal is bound through the explicit
    # instance mapping, never by comparing host and group names literally.
    instances = dict(zip(CUT_INSTANCES, GROUP_INSTANCES))
    if (
        cut_boundary.undriven_mapping != UNDRIVEN_MAPPING
        or cut_boundary.undriven_signals != UNDRIVEN_SIGNALS[CUT_HOST]
        or group.undriven_signals != UNDRIVEN_SIGNALS[GROUP_TOP]
        or any(
            instances.get(host_instance) != group_instance
            or host_name != f"{host_instance}.{leaf}"
            or group_name != f"{group_instance}.{leaf}"
            or module != GRAY_MODULE
            or host_name not in cut_boundary.undriven_signals
            or group_name not in group.undriven_signals
            for host_name, group_name, host_instance, group_instance, module, leaf
            in UNDRIVEN_MAPPING
        )
    ):
        raise ValueError("The reviewed undriven signal mapping does not bind both contexts")
    vectors = {port.parent_net for port in group.ports}
    for signal in contract.candidate.signals:
        if signal not in vectors and signal not in group.primary_inputs:
            raise ValueError(f"Contract signal {signal} is not a verified boundary net or input")
    return GrayCutTransfer(
        contract, cut_boundary, native_context, host_predicate(contract.candidate.expression),
        TARGET_MAPPING, PORT_MAPPING, UNDRIVEN_MAPPING, UNDRIVEN_JUSTIFICATION,
        design_sha256, wrappers_sha256, loader_sha256, pins, ANCHOR_RULE, PROJECTION_RULES,
    )


def _boundary_events(boundary):
    """Re-emit the recorded inventory so a transfer re-runs the exact parser."""
    observer = boundary.observer
    events = [
        {
            "event": "gray_port", "instance": port.instance, "module": port.module,
            "name": port.name, "direction": port.direction, "width": str(port.width),
            "parent_net": port.parent_net, "parent_width": str(port.parent_width),
            "equivalent": " ".join(port.equivalent_nets), "inputs": " ".join(port.inputs),
            "outputs": " ".join(port.outputs), "parameters": port.parameters,
        }
        for port in boundary.ports
    ]
    host = {
        "event": "gray_host", "top": observer.top, "dut_instance": observer.dut_instance,
        "dut_module": observer.dut_module, "dut_inputs": " ".join(observer.dut_inputs),
        "dut_outputs": " ".join(observer.dut_outputs),
        "observer_instance": observer.observer_instance,
        "observer_module": observer.observer_module,
        "observer_inputs": " ".join(observer.observer_inputs),
        "observer_outputs": " ".join(observer.observer_outputs),
        "observer_net": observer.observer_net, "observer_width": str(observer.observer_width),
        "observer_equivalent": " ".join(observer.observer_equivalent),
    }
    for name, equivalent in observer.dut_input_equivalents:
        host[f"dut_{name}_equivalent"] = " ".join(equivalent)
    events.append(host)
    shared = {
        "top": boundary.top, "target": boundary.target,
        "clock_config": boundary.clock_configuration, "task_clock": boundary.task_clock,
        "fastest_clocks": boundary.fastest_clocks,
        "assert_roster": " ".join(boundary.assert_roster),
    }
    events.append({"event": "gray_precut", **shared, **_inventory_fields(boundary.before)})
    events.append({"event": "gray_boundary", **shared, **_inventory_fields(boundary.after)})
    return events


def _inventory_fields(inventory):
    return {
        "stopats": " ".join(inventory.stopats),
        "stopats_user": " ".join(inventory.stopats_user),
        "env_stopats": " ".join(inventory.env_stopats),
        "all_stopats": " ".join(inventory.all_stopats),
    }


def support_assumption(transfer):
    """The exact name and host predicate imported into the conditional cut query."""
    if not isinstance(transfer, GrayCutTransfer):
        raise ValueError("A validated transfer is required before importing support")
    predicate = host_predicate(transfer.contract.candidate.expression)
    if predicate != transfer.host_predicate:
        raise ValueError("The recorded host predicate is not the admitted contract renaming")
    return support_names(1)[0], predicate


def transfer_digest(record):
    return digest(json_bytes(record))
