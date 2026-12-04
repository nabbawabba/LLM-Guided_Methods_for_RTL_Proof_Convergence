"""SERV helper request and textual admission, scope `global` or `consumer`. Data plumbing only.

No Jasper launch, no model call and no proof claim. The runtime validates its native records
(P0 or consumer, SST run and export, provider/gate C) and passes them here as one plain JSON
bundle (serv_helper_request_api32.md); this module re-checks the prepared pins with
`serv_hierarchy_request.load_job`, the VCD bytes and the bundle's own consistency, and builds
deterministic `helper_candidates` request bytes. `rebuild(bundle)` always yields the same bytes.

Scope is explicit and part of the request bytes:
  global    the original connected design (no cut, no contracts); every ordinary declared
            `wrapper.uut` DUT name of the export is vocabulary, the decode private body included.
  consumer  the abstract consumer (whole decode output cut, certified C); the cut instance's
            private body is excluded except its non-clock ports.
Both exclude checker/spec, testbench and wrapper harness nets, tool monitors, array elements
and their bases, and names declared more than once. A name the export does not declare is
`unknown_needs_native_readback`, never admitted.

Source packaging: every pinned .v/.sv file inlined in full and verbatim; every pinned .vh
support header bound by sha256, size and role, body not inlined; the full pin tables are kept.
Admission: the existing helper grammar gate (`generation.validate_response`) first, then the
name reader, scope, declared ranges and `signals`. Admitted means only "may be gated".

Global refinement (global-refinement-api81.md): a global child bundle may carry one `refinement`
object (batch 2, the parent retry, the parent's independently certified helpers). Its form, names
and predecessor binding are checked here; its bytes join the request identity; the child request
states that its SST and gate assumed those helpers while each new helper is proved under the
original assumptions only. It is metadata, not proof: the runtime's certificate re-derivation is
authoritative. Without it, every root and consumer request is byte-identical to before.

Helper objective (opt-in): a bundle of either scope may carry `helper_objective`, one of the
non-default names in HELPER_OBJECTIVES. Absent means the default objective and leaves the request
bytes unchanged. `strengthen` appends STRENGTHEN_INSTRUCTIONS to the scope's (or refinement's)
instructions and records context.helper_objective; the witness gate stays mandatory and the
candidate count, expression length, grammar and admission are unchanged.

SST depth (opt-in): a bundle may carry `sst_depth` k (3..6; absent means the default SST2). Its cti
must then declare k - 1 prefix frames and at least k frames; the request records context.sst_depth and
bindings.sst_depth and appends sst_depth_instructions(k). Absent, every request is byte-identical.

Anomaly listing (opt-in, Stage AP remedy R2): a bundle may carry `anomaly_listing: "every_anomaly"`. The request
then asks the model to list every prefix-frame value that looks unreachable and to propose one candidate per
distinct anomaly (ANOMALY_INSTRUCTIONS, appended last), and its candidate cap is ANOMALY_CANDIDATES (4) instead of
MAX_CANDIDATES (2) in the instructions, the request's max_candidates, context.rules and context.response_rules.
Absent, every request is byte-identical. The state export of Stage AP remedy R1 lives in serv_cti (state_flops);
this layer reads whatever the export declares, as before.
"""

import argparse
import json
from pathlib import Path, PurePosixPath
import re
import sys

from . import claude_provider, generation, helper_flow
from . import serv_hierarchy as h
from . import serv_hierarchy_request as bridge
from .generation import HELPER_CANDIDATES, GenerationRequest, digest, json_bytes, unique_object

LAYER = "serv_helper_request"
VERSION = 1
SCOPES = ("global", "consumer")
MAX_CANDIDATES = helper_flow.MAX_CANDIDATES        # the existing helper turn budget (2)
# helper_flow states no helper expression length; the SERV adapter's single-cycle bound.
MAX_EXPRESSION = 4000
ROOT = "wrapper.uut"
SST_PREFIX_FRAMES = 1
DEFAULT_SST_DEPTH = 2              # serv_cti.SST_DEPTH: `-sst 2`, one prefix frame
SST_DEPTHS = tuple(range(2, 7))    # serv_cti.SST_DEPTHS; only a non-default depth is ever written
INLINED_SUFFIXES = (".v", ".sv")
SUPPORT_HEADER_SUFFIXES = (".vh",)
SOURCE_SUFFIXES = INLINED_SUFFIXES + SUPPORT_HEADER_SUFFIXES
SUPPORT_ROLE = ("support_header_not_inlined: body omitted from this request by the packaging policy; "
                "bound by sha256 and size and still read by the tool from the prepared case")
SOURCE_PACKAGING = {
    "policy": "every pinned .v and .sv file is inlined in context.sources in full and verbatim (module "
              "bodies, checker, specification model, testbench, wrapper, defines and the include list); "
              "every pinned .vh support header is listed in context.omitted_support_headers by path, "
              "sha256 and byte size only",
    "omitted_means": "omitted from this request only: the prepared case, its hash table "
                     "(context.source_sha256) and the tool's analysis are unchanged, so the tool still reads "
                     "every omitted header",
    "not_expanded": "macros that the inlined sources use and that only an omitted header defines are not "
                    "expanded or described here; nothing about their bodies is stated or inferred",
    "names": "whether a name resolves is decided only by native elaboration; helper expressions have no "
             "macro syntax and admit only paths in context.vocabulary.allowed, whose widths and ranges come "
             "from the retained export",
    "target": "context.target.violation is the endpoint condition of this target's witness",
}
REQUIRED_BINDINGS = {
    "global": ("job", "prepared_case_sha256", "sst_run_id", "sst_script_sha256", "p0_run_id",
               "p0_script_sha256", "connected_context_sha256"),
    "consumer": ("job", "prepared_case_sha256", "sst_run_id", "sst_script_sha256", "consumer_phase",
                 "consumer_record_sha256", "consumer_run_id", "consumer_script_sha256", "contracts_sha256",
                 "provider_records_sha256", "sst_context_prefix_sha256"),
}
CTI_FIELDS = ("run_id", "label", "script_sha256", "trace_id", "length", "prefix_frames", "export_file",
              "export_sha256", "export_bytes", "selected_names")
CONTRACT_FIELDS = ("name", "expression", "shape", "assume", "consumer_expression", "provider_phase",
                   "provider_run_id", "provider_script_sha256", "gate_phase", "gate_run_id", "local_parameters")
ORDINARY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
RANGE = re.compile(r"\[(-?[0-9]+)(?::(-?[0-9]+))?\]")
MEANING = ("REQUEST/ADMISSION ONLY, NOT EVIDENCE OF ANY RESULT: a helper_candidates request built from a "
           "natively bound SST2 step trace of one original target. Nothing here is a gate result, a proof of a "
           "helper or of a target, or reachability evidence.")
TRUST = ("The runtime re-derived every native record in the bundle before calling this layer; this layer "
         "re-checked the prepared pins (serv_hierarchy_request.load_job), the export bytes and the bundle's "
         "bindings. Nothing in this request is proof.")

VERDICTS = {
    "inadmissible_grammar": "refused by the existing helper grammar gate or by the name/select reader; "
                            "never sent to any query",
    "inadmissible_scope": "references a name outside this request's vocabulary; never sent to any query",
    "signals_mismatch": "signals does not list exactly the referenced names; never sent to any query",
    "not_blocked": "witness gate: the candidate does not exclude the supplied step witness; not proved",
    "gate_inconclusive": "witness gate gave no decision (limit, error or invalid context); neither "
                         "blocking nor non-blocking",
    "local_refuted": "independent proof in this request's scope found a counterexample: the candidate is "
                     "false there and is never assumed",
    "local_pending": "independent proof reached its limit undecided; the candidate is never assumed",
    "proved_retry_open": "proved; the target retry with this helper did not close the target, or has not "
                         "run; the target stays open",
}
ADMISSION_VERDICTS = ("inadmissible_grammar", "inadmissible_scope", "signals_mismatch")
GATE_OR_PROOF_VERDICTS = tuple(v for v in VERDICTS if v not in ADMISSION_VERDICTS)
# Global refinement (API 81): prior-batch feedback in a child request uses global wording; the root
# table above (and every root/consumer request's bytes) is unchanged.
GLOBAL_VERDICTS = {
    "global_refuted": "independent proof in the original design (serv.init, original assumptions only) found a "
                      "counterexample: the candidate is false there and is never assumed",
    "global_pending": "independent direct proof in the original design reached its limit undecided; the "
                      "candidate is not assumed unless a closed modular proof certifies it",
}
CHILD_VERDICTS = {**{k: v for k, v in VERDICTS.items() if not k.startswith("local_")}, **GLOBAL_VERDICTS}
ALL_VERDICTS = {**VERDICTS, **GLOBAL_VERDICTS}
REFUTED_VERDICTS = ("local_refuted", "global_refuted")
REFINEMENT_KEYS = ("assumed_helpers", "batch", "parent_global_run_dir", "parent_retry_run_id",
                   "parent_retry_script_sha256")
ASSUMED_HELPER_KEYS = ("candidate_id", "expression", "global_run_dir", "helper_key")
REFINEMENT_BATCH = 2               # a child of exactly one root global run; no grandchild
# A stock child assumes the 1..2 helpers of its root; an opt-in capped later batch (serv_global `h_batch_cap`, at
# most 6 batches) is presented in the same child form and assumes those of every earlier batch: 5 x MAX_CANDIDATES.
MAX_ASSUMED_GLOBAL = 5 * MAX_CANDIDATES
SHA256 = re.compile(r"[0-9a-f]{64}")
RUN_ID = re.compile(r"[A-Za-z0-9_.-]+")

_SHARED_TAIL = (
    "So each helper must hold in every behaviour from cycle 0, as a general relation over the design "
    "rather than a restatement of one witness frame or of the target assertion. Prefer few signals "
    "over large conjunctions. A null witness value is unknown, not zero. An empty candidates "
    "array is a valid answer."
)
INSTRUCTIONS = {
    "consumer": (
        f"Propose at most {MAX_CANDIDATES} small, unproved single-cycle helper invariants with h_ identifiers "
        "for the abstract consumer described in context.consumer, aimed at the original target in "
        "context.target. Use only the signal paths listed in context.vocabulary.allowed, written as "
        "context.naming states; every other name, including checker, specification-model and testbench "
        "names, the cut instance's internal body and RAM array elements, is refused before any query. "
        "Each helper should exclude the step witness in context.trace, that is, be false on its "
        "prefix frame, where the induction hypothesis holds and from which this step reaches the "
        "recorded endpoint violation. Before any proof each candidate is checked on its own against "
        "that witness in this same consumer, and a candidate that does not exclude it is not proved. "
        "A candidate that does exclude it is then proved alone, from the original initial state, "
        "with the original assumptions and the certified contracts in context.certified_contracts "
        "assumed, and never with the original targets or another helper assumed. Only a proved "
        "helper is later assumed in a retry of the target. " + _SHARED_TAIL
    ),
    "global": (
        f"Propose at most {MAX_CANDIDATES} small, unproved single-cycle helper invariants with h_ identifiers "
        "for the original connected design described in context.design, aimed at the original target "
        "in context.target. Use only the signal paths listed in context.vocabulary.allowed, written as "
        "context.naming states; every other name, including checker, specification-model and testbench "
        "names and RAM array elements, is refused before any query. Each helper should exclude the step "
        "witness in context.trace, that is, be false on its prefix frame, where the induction hypothesis "
        "holds and from which this step reaches the recorded endpoint violation. Before any proof each "
        "candidate is checked on its own against that witness in this same design, and a candidate that "
        "does not exclude it is not proved. A candidate that does exclude it is then proved alone in the "
        "original design, from the original initial state with the original assumptions, and never with "
        "the original targets or another helper assumed. Only a helper that is independently certified, "
        "directly by that proof or through a closed modular proof, is later assumed in a retry of the "
        "original targets. " + _SHARED_TAIL
    ),
}
# A global child request (context.refinement) only: the global instructions plus one sentence stating
# the exact assumption distinction. Root and consumer instructions are unchanged.
REFINEMENT_INSTRUCTIONS = INSTRUCTIONS["global"] + (
    " This is a second helper batch (context.refinement): the step witness in context.trace was found, and "
    "each candidate is checked against it, with the earlier independently certified helpers listed in "
    "context.refinement.metadata.assumed_helpers assumed in addition to the original assumptions. Each new "
    "candidate is still proved alone with the original assumptions only, never with those earlier helpers "
    "assumed, and only a newly certified helper is added to them in the retry."
)
# Opt-in helper objective: the default adds nothing to any request. `strengthen` keeps the witness gate
# mandatory and asks for sufficiency (strengthening) on top of blocking; limits and grammar are unchanged.
DEFAULT_OBJECTIVE = "default"
HELPER_OBJECTIVES = (DEFAULT_OBJECTIVE, "strengthen")
STRENGTHEN_INSTRUCTIONS = (
    " Helper objective strengthen (context.helper_objective): each candidate must still exclude the step "
    "witness in context.trace, and the witness gate described above is unchanged; a candidate that does not "
    "exclude the witness is not proved. Beyond blocking, prefer a candidate that is sufficient: an invariant "
    "that, together with the original assumptions and everything this request lists as already certified "
    "(context.certified_contracts or context.refinement.metadata.assumed_helpers, when present), would make "
    "the pending original target in context.target inductive, so that it also excludes the other states "
    "from which that target can fail, not only this witness frame. Such a candidate may relate datapath, "
    "register and program-counter state across modules and may be larger than a single control fact, "
    "within the stated character limit; it may be harder to prove, and that is acceptable. This objective "
    "takes precedence over the preference for small candidates with few signals. Do not restate an already "
    "certified helper or a prior attempt, or propose a trivial consequence of one. In each rationale, state "
    "which part of the witness's prefix-frame state the candidate rules out and why it is plausibly "
    "inductive together with the original target."
)
OBJECTIVE_CONTEXT = {
    "strengthen": {
        "name": "strengthen",
        "instructions_addendum": STRENGTHEN_INSTRUCTIONS.strip(),
        "gate": "unchanged and mandatory: each candidate alone must exclude context.trace's prefix frame "
                "before any proof",
        "proof": "unchanged: each gate-blocking candidate is proved alone as context.rules.proof states",
        "limits": f"unchanged: at most {MAX_CANDIDATES} candidates, at most {MAX_EXPRESSION} characters each, "
                  "the same helper grammar and admission",
        "meaning": "a request-wording variant only; it is not evidence of any result",
    },
}
OBJECTIVE_INSTRUCTIONS = {"strengthen": STRENGTHEN_INSTRUCTIONS}
GATE_PREFIX_PHRASE = "context.trace's prefix frame "


def sst_depth_instructions(depth):
    """The sentence a non-default SST depth appends to the instructions (before any objective addendum)."""
    return (f" SST depth {depth} (context.sst_depth): context.trace has {depth - 1} prefix frames, frames 0 to "
            f"{depth - 2}, and the original assumptions and the target hold on each of them before the endpoint "
            "frame shows the recorded violation. The witness gate assumes each candidate on every one of these "
            "prefix frames, so a candidate excludes the witness when it cannot hold on all of them together.")


def sst_depth_block(depth):
    return {"depth": depth, "prefix_frames": depth - 1, "query": f"prove -force -sst {depth}",
            "gate": f"each candidate alone is assumed on every prefix frame 0..{depth - 2} together with the target "
                    "hypothesis; the endpoint frame keeps the recorded violation",
            "instructions_addendum": sst_depth_instructions(depth).strip(),
            "meaning": "an opt-in SST depth of this run; it is not evidence of any result"}
OBJECTIVE_SHAPES = {"strengthen": "single-cycle relations, no temporal syntax; may be larger than a single control "
                                  "fact within helper_grammar.max_characters"}

# Opt-in anomaly listing (Stage AP remedy R2). Absent, every request is byte-identical (cap MAX_CANDIDATES, the same
# instructions and context). Present (bundle key `anomaly_listing`, value ANOMALY_LISTING), the candidate cap is
# ANOMALY_CANDIDATES, "Propose at most N" states that cap, and ANOMALY_INSTRUCTIONS is appended last. The wording is
# generic: it names no signal, instruction, design fact or result. Gate, proof, grammar and admission are unchanged.
ANOMALY_LISTING = "every_anomaly"
ANOMALY_CANDIDATES = 4
ANOMALY_INSTRUCTIONS = (
    " Anomaly listing (context.anomaly_listing): before proposing, examine every prefix frame of context.trace and "
    "list for yourself every value, or combination of values, that looks unreachable in normal operation of the "
    "design, not only the one that explains how this step reaches the endpoint violation. Then propose one candidate "
    f"per distinct anomaly, up to {ANOMALY_CANDIDATES} candidates: each candidate is a separate fact that is false on "
    "the prefix frames because of its own anomaly, and no candidate combines several anomalies. When there are more "
    "distinct anomalies than candidates, prefer those that no certified helper or prior attempt already excludes. "
    "Every candidate must still exclude the step witness on its own, as stated above. In each rationale, name the "
    "anomaly the candidate excludes and the prefix-frame values that show it."
)


def anomaly(value):
    """A written anomaly listing; absent means the stock request, so its bytes stay unchanged."""
    if value != ANOMALY_LISTING:
        raise Refused(f"anomaly_listing must be {ANOMALY_LISTING!r} when present, not {value!r}")
    return value


def anomaly_block():
    return {"name": ANOMALY_LISTING, "max_candidates": ANOMALY_CANDIDATES,
            "instructions_addendum": ANOMALY_INSTRUCTIONS.strip(),
            "gate": "unchanged and mandatory: each candidate alone must exclude context.trace's prefix frame(s) "
                    "before any proof",
            "proof": "unchanged: each gate-blocking candidate is proved alone as context.rules.proof states",
            "meaning": "a request-wording variant with a larger candidate cap; it is not evidence of any result"}


def candidate_cap(context):
    """The request's candidate cap: MAX_CANDIDATES unless the context carries the opt-in anomaly listing."""
    return ANOMALY_CANDIDATES if "anomaly_listing" in context else MAX_CANDIDATES


def objective_block(name, cap=MAX_CANDIDATES):
    """The objective's context block; at the stock cap it is OBJECTIVE_CONTEXT[name] exactly."""
    block = dict(OBJECTIVE_CONTEXT[name])
    if cap != MAX_CANDIDATES:
        block["limits"] = (f"at most {cap} candidates (context.anomaly_listing), at most {MAX_EXPRESSION} characters "
                           "each, the same helper grammar and admission")
    return block


class Refused(ValueError):
    """The request layer refused to build or to admit."""


class Unsupported(ValueError):
    """An expression form the name reader does not decide; refused, never guessed."""


def _scope(scope):
    if scope not in SCOPES:
        raise Refused(f"Scope must be one of {SCOPES}, not {scope!r}")
    return scope


def sst_depth(depth):
    """A written (non-default) SST depth; the default is never written, so its bytes stay unchanged."""
    if type(depth) is not int or depth not in SST_DEPTHS or depth == DEFAULT_SST_DEPTH:
        raise Refused(f"sst_depth must be an int in {SST_DEPTHS[1]}..{SST_DEPTHS[-1]} when present (absent means "
                      f"{DEFAULT_SST_DEPTH}), not {depth!r}")
    return depth


def objective(name):
    """A written (non-default) helper objective; the default is never written, so its bytes stay unchanged."""
    if name not in OBJECTIVE_CONTEXT:
        raise Refused(f"helper_objective must be one of {sorted(OBJECTIVE_CONTEXT)} when present (absent means "
                      f"{DEFAULT_OBJECTIVE!r}), not {name!r}")
    return name


# --- vocabulary from the retained export ---------------------------------------------

def declarations(text):
    """(path, scope, var_type, width, range text) per $var, via the existing declaration reader."""
    paths = helper_flow.declared_trace_paths(text)
    rows = []
    for line in text.splitlines():
        words = line.strip().split()
        if not words:
            continue
        if words[0] == "$enddefinitions":
            break
        if words[0] == "$var":
            if not words[2].isdigit():
                raise Refused(f"Unreadable $var size in {line.strip()!r}")
            rows.append((words[1], int(words[2]), words[4], words[5] if len(words) == 7 else None))
    if len(rows) != len(paths) or any(not p.endswith("." + r[2]) for p, r in zip(paths, rows)):
        raise Refused("The $var metadata does not line up with the declared paths")
    return [(path, path[:-len(name) - 1], kind, width, rng)
            for path, (kind, width, name, rng) in zip(paths, rows)]


def parse_range(text, width):
    """(msb, lsb) of a declared range consistent with its width; None when absent or inconsistent."""
    if text is None:
        return None
    match = RANGE.fullmatch(text)
    if match is None:
        return None
    msb = int(match.group(1))
    lsb = int(match.group(2)) if match.group(2) is not None else msb
    return (msb, lsb) if abs(msb - lsb) + 1 == width else None


def vocabulary(vcd_text, boundary, scope):
    """Explicit allowlist for one scope, every omission recorded with its reason."""
    _scope(scope)
    top = h.TOP + "."
    ports = {f"{boundary.instance}.{p.name}": p for p in boundary.ports if p.name != boundary.clock}
    rows = declarations(vcd_text)
    bases = {}
    for path, *_ in rows:
        bases.setdefault(h._base(path), []).append(path)
    allowed, excluded, arrays = [], [], {}
    for path, scope_path, kind, width, rng in rows:
        name = path[len(top):] if path.startswith(top) else None
        base = h._base(name) if name else None
        reason = None
        if name is None:
            reason = "outside_elaborated_top"
        elif any(part.startswith(":") for part in name.split(".")):
            reason = "tool_monitor"
        elif name != base:
            arrays[base] = arrays.get(base, 0) + 1
            continue
        elif not name.startswith(ROOT + "."):
            reason = ("checker_or_spec_description_only" if name.split(".")[0] == "checker_inst"
                      else "harness_outside_dut_description_only")
        elif ORDINARY.fullmatch(name) is None:
            reason = "not_an_ordinary_name"
        elif len(bases[h._base(path)]) > 1:
            reason = "declared_more_than_once"
        elif scope == "consumer" and name.startswith(boundary.instance + ".") and name not in ports:
            reason = "private_cut_body"
        if reason:
            excluded.append({"path": name or path, "reason": reason})
            continue
        bounds = parse_range(rng, width)
        port = ports.get(name) if scope == "consumer" else None
        allowed.append({
            "path": name, "var_type": kind, "width": width, "declared_range": rng,
            "msb": bounds[0] if bounds else None, "lsb": bounds[1] if bounds else None,
            "scope_path": scope_path[len(top):],
            "role": ("connected_dut_signal" if scope == "global"
                     else "cut_output_free_in_consumer" if port is not None and port.direction == "output"
                     else "cut_input_retained" if port is not None else "retained"),
        })
    for base, count in sorted(arrays.items()):
        excluded.append({"path": base, "reason": "array_unsupported", "declared_elements": count})
    if scope == "consumer":
        present = {row["path"] for row in allowed}
        excluded += [{"path": n, "reason": "cut_port_not_in_export"} for n in sorted(ports) if n not in present]
    allowed.sort(key=lambda row: row["path"])
    excluded.sort(key=lambda row: (row["path"], row["reason"]))
    return {"scope": scope, "allowed": allowed, "excluded": excluded,
            "allowlist_sha256": digest(json_bytes(allowed))}


# --- hierarchical name reader ------------------------------------------------------------

_LEX = re.compile(
    r"(?P<space>\s+)"
    r"|(?P<based>[0-9]*'[sS]?[bBoOdDhH][0-9A-Za-z_?]*)"
    r"|(?P<unbased>'[01xXzZ])"
    r"|(?P<decimal>[0-9][0-9_]*)"
    r"|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<op>===|!==|==|!=|<=|>=|&&|\|\||<<<|>>>|<<|>>|\*\*|~&|~\||~\^|\^~|[!~&|^+\-*/%<>?:()\[\].])"
)
_DIGITS = {"b": r"[01xXzZ?][01xXzZ?_]*", "o": r"[0-7xXzZ?][0-7xXzZ?_]*",
           "d": r"(?:[0-9][0-9_]*|[xXzZ?]_*)", "h": r"[0-9a-fA-FxXzZ?][0-9a-fA-FxXzZ?_]*"}
_BASED = re.compile(r"(?P<size>[0-9]*)'(?P<signed>[sS]?)(?P<base>[bBoOdDhH])(?P<digits>.*)")


def _lex(expression):
    tokens, position = [], 0
    while position < len(expression):
        match = _LEX.match(expression, position)
        if match is None:
            raise Unsupported(f"unsupported character {expression[position]!r}")
        kind, text = match.lastgroup, match.group()
        if kind == "based":
            parts = _BASED.fullmatch(text)
            size = parts.group("size")
            if (size and (size.startswith("0") or int(size) == 0)) or re.fullmatch(
                    _DIGITS[parts.group("base").lower()], parts.group("digits")) is None:
                raise Unsupported(f"malformed literal {text!r}")
        if kind != "space":
            tokens.append((kind, text, match.start(), match.end()))
        position = match.end()
    return tokens


def references(expression):
    """Every referenced name as (base path, select or None), in order of appearance.

    A name is a dotted identifier chain with no whitespace inside it, optionally followed by
    exactly one constant select `[n]` or `[m:n]` with plain decimal indices. Literals are
    skipped. Indexed scopes, repeated selects, non-constant or indexed (+:/-:) selects, selects
    on anything but a name, stray dots or brackets, unbalanced parentheses and two adjacent operands are
    refused.
    """
    tokens = _lex(expression)
    depth = 0
    for _, text, start, _ in tokens:     # nesting first: a stray or missing ')' refuses this candidate only
        if text in ("(", ")"):
            depth += 1 if text == "(" else -1
            if depth < 0:
                raise Unsupported(f"unbalanced parentheses: ')' at offset {start} closes nothing")
    if depth:
        raise Unsupported(f"unbalanced parentheses: {depth} '(' left open")
    found, index, operand_end = [], 0, False
    literal = ("based", "unbased", "decimal")
    while index < len(tokens):
        kind, text, start, end = tokens[index]
        if (kind in literal or kind == "ident" or text == "(") and operand_end:
            raise Unsupported(f"adjacent operands at {text!r}")
        if kind in literal:
            following = tokens[index + 1] if index + 1 < len(tokens) else None
            if following is not None and following[2] == end and following[0] in literal + ("ident",):
                raise Unsupported(f"malformed literal near {text!r}")
            index, operand_end = index + 1, True
            continue
        if kind == "ident":
            name, cursor = text, index + 1
            while (cursor + 1 < len(tokens) and tokens[cursor][1] == "." and tokens[cursor][2] == end
                   and tokens[cursor + 1][0] == "ident" and tokens[cursor + 1][2] == tokens[cursor][3]):
                name += "." + tokens[cursor + 1][1]
                end = tokens[cursor + 1][3]
                cursor += 2
            select = None
            if cursor < len(tokens) and tokens[cursor][1] == "[":
                parts = [t[1] for t in tokens[cursor + 1:cursor + 5]]
                kinds = [t[0] for t in tokens[cursor + 1:cursor + 5]]
                if len(parts) >= 2 and kinds[0] == "decimal" and parts[1] == "]":
                    indices, cursor = [parts[0]], cursor + 3
                elif (len(parts) == 4 and kinds[0] == "decimal" and parts[1] == ":"
                      and kinds[2] == "decimal" and parts[3] == "]"):
                    indices, cursor = [parts[0], parts[2]], cursor + 5
                else:
                    raise Unsupported(f"non-constant or unsupported select after {name}")
                if any("_" in i for i in indices):
                    raise Unsupported(f"unsupported select index form after {name}")
                select = tuple(int(i) for i in indices)
                if cursor < len(tokens) and tokens[cursor][1] in ("[", "."):
                    raise Unsupported(f"indexed scope or repeated select after {name}")
            elif cursor < len(tokens) and tokens[cursor][1] == ".":
                raise Unsupported(f"unsupported hierarchical form after {name}")
            found.append((name, select))
            index, operand_end = cursor, True
            continue
        if text in (".", "[", "]"):
            raise Unsupported(f"{text!r} outside a hierarchical name or constant select")
        operand_end = text == ")"
        index += 1
    return found


def referenced_bases(expression):
    """Sorted distinct base paths of an expression; Unsupported if the reader refuses it."""
    return sorted({name for name, _ in references(expression)})


def _select_ok(select, row):
    if select is None:
        return True
    if row["msb"] is None:
        return False
    low, high = sorted((row["msb"], row["lsb"]))
    if not all(low <= i <= high for i in select):
        return False
    if len(select) == 2:
        descending = row["msb"] >= row["lsb"]
        return select[0] >= select[1] if descending else select[0] <= select[1]
    return True


def _scope_reason(name, allowed, excluded, boundary, scope):
    if name in allowed:
        return None
    if name in excluded:
        return excluded[name]
    if scope == "consumer" and name.startswith(boundary.instance + "."):
        return "private_cut_body"
    if name.split(".")[0] == "checker_inst":
        return "checker_or_spec_description_only"
    return "unknown_needs_native_readback"


def admit_candidate(candidate, vocab, boundary):
    """One grammar-valid candidate against the request's vocabulary: (verdict, details)."""
    scope = _scope(vocab.get("scope"))
    # The response parser admits any h_ id; every later native/certificate step (local proof,
    # Q=H goal, refinement) requires h.HELPER_ID. Refuse only this candidate, id kept verbatim.
    if not h.HELPER_ID.fullmatch(candidate.id):
        return "inadmissible_grammar", {"reason": f"candidate id ({len(candidate.id)} characters) does not "
                                                  f"match the native helper id {h.HELPER_ID.pattern}"}
    if len(candidate.expression) > MAX_EXPRESSION:
        return "inadmissible_grammar", {"reason": f"expression longer than {MAX_EXPRESSION} characters"}
    try:
        found = references(candidate.expression)
        listed = [references(signal) for signal in candidate.signals]
    except Unsupported as exc:
        return "inadmissible_grammar", {"reason": f"unsupported_form: {exc}"}
    if not found:
        return "inadmissible_grammar", {"reason": "the expression references no signal"}
    allowed = {row["path"]: row for row in vocab["allowed"]}
    excluded = {row["path"]: row["reason"] for row in vocab["excluded"]}
    refused = {name: reason for name, _ in found
               if (reason := _scope_reason(name, allowed, excluded, boundary, scope))}
    if refused:
        return "inadmissible_scope", {"names": dict(sorted(refused.items()))}
    bad = sorted({f"{n}{list(s)}" for n, s in found if not _select_ok(s, allowed[n])})
    if bad:
        return "inadmissible_grammar", {"reason": "select_outside_declared_range", "selects": bad}
    bases = {name for name, _ in found}
    entries = [entry[0] if len(entry) == 1 else None for entry in listed]
    if (None in entries or any(s is not None and len(s) != 1 for _, s in entries)
            or {n for n, _ in entries} != bases
            or any(s is not None and (n, s) not in found for n, s in entries)):
        return "signals_mismatch", {"referenced": sorted(bases), "signals": list(candidate.signals)}
    return "admitted_for_gate", {"referenced": sorted(bases)}


RESIDUAL_HELPER_KEYS = ("expression", "gate_run_id", "id", "proof_run_id")
RESIDUAL_TRACE = ("context.trace prefix frames are each constrained by the original assumptions, the certified "
                  "contracts AND the assumed_local_helpers above (each independently proved in this consumer); "
                  "the last frame shows the target's violation")
RESIDUAL_GATE = ("each new candidate alone must be unable to hold on all of context.trace's prefix frames together "
                 "with the certified contracts and assumed_local_helpers; it is then proved alone as the "
                 "instructions state (certified contracts only; never the target, the assumed_local_helpers or "
                 "another candidate)")


# A stock residual batch assumes the 1..2 helpers of its one ordinary batch; an opt-in extended later batch (M1
# `h_batch_cap`, at most 6 batches) assumes those of every earlier batch, so at most 5 x MAX_CANDIDATES.
MAX_ASSUMED_LOCAL = 5 * MAX_CANDIDATES


def residual_helpers(helpers, scope):
    """The residual (or opt-in extended) batch's assumed local helpers: consumer scope, 1..10 plain records."""
    if scope != "consumer" or not isinstance(helpers, list) or not 1 <= len(helpers) <= MAX_ASSUMED_LOCAL or not all(
            isinstance(x, dict) and tuple(sorted(x)) == RESIDUAL_HELPER_KEYS
            and all(isinstance(v, str) and v.strip() for v in x.values()) for x in helpers):
        raise Refused(f"assumed_local_helpers is a consumer-scope list of 1..{MAX_ASSUMED_LOCAL} records "
                      f"{list(RESIDUAL_HELPER_KEYS)}")
    return helpers


def residual_block(helpers, retry_run_id):
    """The one added context block of a residual batch: facts only, no formula and no hint."""
    return {"assumed_local_helpers": [dict(x) for x in helpers], "trace_constraints": RESIDUAL_TRACE,
            "retries_with_assumed_helpers": [retry_run_id], "gate_and_proof": RESIDUAL_GATE}


def feedback(candidate_id, expression, verdict, *, stage, reason, evidence=None):
    """One plain prior-attempt record; distinct verdicts, never merged, none a proof of P.

    `global_refuted` / `global_pending` are the global-wording verdicts of a refinement child's
    prior batch (API 81); a root or consumer request keeps the original table."""
    if verdict not in ALL_VERDICTS:
        raise Refused(f"Unknown feedback verdict {verdict!r}")
    if (verdict in GATE_OR_PROOF_VERDICTS or verdict in GLOBAL_VERDICTS) and not (
            isinstance(evidence, dict) and evidence.get("run_id")):
        raise Refused(f"{verdict} feedback needs the native run_id it came from")
    if verdict in REFUTED_VERDICTS and not evidence.get("trace"):
        raise Refused(f"{verdict} feedback needs its counterexample trace reference")
    if not isinstance(reason, str) or not reason.strip():
        raise Refused("Feedback needs a nonempty reason")
    return {"id": candidate_id, "expression": expression, "verdict": verdict, "meaning": ALL_VERDICTS[verdict],
            "stage": stage, "reason": reason, "evidence": evidence}


# --- sources and witness -----------------------------------------------------------------

def _pinned(job, name, expected):
    data = (Path(job["dir"]) / "prepared" / name).read_bytes()
    if digest(data) != expected:
        raise Refused(f"Source drift: prepared {name}")
    return data


def sources(job):
    """(texts, roles, hashed, digests_only) of the prepared case, packaged by file kind.

    `texts`: every pinned .v/.sv file in full; `roles` and `hashed` cover every pinned
    .v/.sv/.vh file; `digests_only` the other pins. Every file is re-read and checked.
    """
    texts, roles, hashed, digests_only = {}, {}, {}, {}
    describe = {job["spec"], "rvfi_insn_check.sv"}
    for name, expected in sorted(job["pins"].items()):
        data = _pinned(job, name, expected)
        if not name.endswith(SOURCE_SUFFIXES):
            digests_only[name] = expected
            continue
        hashed[name] = expected
        if name.endswith(SUPPORT_HEADER_SUFFIXES):
            roles[name] = SUPPORT_ROLE
            continue
        texts[name] = data.decode("utf-8")
        roles[name] = ("checker_or_spec_description_only: its names are not helper vocabulary"
                       if name in describe else "design_or_harness_source")
    return texts, roles, hashed, digests_only


def support_headers(job, texts):
    """Every pinned support header that is not inlined: sha256, byte size, role, literal include sites."""
    rows = {}
    for name, expected in sorted(job["pins"].items()):
        if not name.endswith(SUPPORT_HEADER_SUFFIXES):
            continue
        data = _pinned(job, name, expected)
        directive = f'`include "{name}"'
        rows[name] = {"sha256": expected, "bytes": len(data), "role": SUPPORT_ROLE,
                      "textual_include_occurrences": sorted(n for n, t in texts.items() if directive in t)}
    return rows


def frame_roles(length, prefix_frames):
    return ["prefix"] * prefix_frames + ["step"] * (length - prefix_frames - 1) + ["endpoint"]


def witness(cti, vcd_text, vocab):
    """The SST frames read by the unchanged `h.vcd_samples`: selected names plus vocabulary values."""
    length = cti["length"]
    selected = list(cti["selected_names"])
    internal = sorted(row["path"] for row in vocab["allowed"] if row["path"] not in set(selected))
    paths = {f"{h.TOP}.{p}" for p in selected + internal}
    samples = h.vcd_samples(vcd_text, paths, length)
    roles = frame_roles(length, cti["prefix_frames"])
    frames, missing = [], set()
    for number, (role, sample) in enumerate(zip(roles, samples)):
        chosen = {n: sample[f"{h.TOP}.{n}"] for n in selected}
        missing |= {n for n, v in chosen.items() if v is None}
        frames.append({"frame": number, "role": role, "target_and_boundary": chosen,
                       "dut_internal": {p: sample[f"{h.TOP}.{p}"] for p in internal}})
    return {
        "kind": "sst2_step_trace", "run_id": cti["run_id"], "label": cti["label"],
        "script_sha256": cti["script_sha256"], "trace_id": cti["trace_id"], "length": length,
        "declared_prefix_frames": cti["prefix_frames"], "frame_roles": roles,
        "export_sha256": cti["export_sha256"], "export_bytes": cti["export_bytes"],
        "selected_names": selected, "selected_unknown_or_absent": sorted(missing),
        "meaning": "a step (induction) trace, not reachability: frame 0 is an arbitrary state constrained only "
                   "by the assumptions (and, in consumer scope, the certified contracts) and the target holding "
                   "there; the last frame shows the target's violation",
        "values": "raw MSB-first over each declared range as exported; null = unknown or absent; x/z kept",
        "description_only": "checker_inst.*, reset, check and testbench nets in target_and_boundary are shown "
                            "to explain the endpoint; they are not helper vocabulary",
        "raw_export": "the full retained VCD stays with the native run; arrays in it are not projected",
        "frames": frames,
    }


# --- bundle and context ---------------------------------------------------------------------

def check_bundle(bundle, job):
    """Consistency of one runtime bundle with the prepared job and itself; Refused otherwise."""
    if not isinstance(bundle, dict):
        raise Refused("The bundle must be a JSON object")
    scope = _scope(bundle.get("scope"))
    allowed_keys = {"scope", "job_dir", "target", "cti", "bindings", "contracts", "prior_attempts", "refinement",
                    "helper_objective", "sst_depth", "assumed_local_helpers", "residual_retry_run_id",
                    "anomaly_listing"}
    if set(bundle) - allowed_keys:
        raise Refused(f"Unknown bundle keys {sorted(set(bundle) - allowed_keys)}")
    if ("assumed_local_helpers" in bundle) != ("residual_retry_run_id" in bundle):
        raise Refused("A residual bundle carries both assumed_local_helpers and residual_retry_run_id")
    if "assumed_local_helpers" in bundle:
        residual_helpers(bundle["assumed_local_helpers"], scope)
    if "helper_objective" in bundle:
        objective(bundle["helper_objective"])
    if "anomaly_listing" in bundle:
        anomaly(bundle["anomaly_listing"])
    bindings, cti, target = bundle.get("bindings"), bundle.get("cti"), bundle.get("target")
    if not isinstance(bindings, dict) or [k for k in REQUIRED_BINDINGS[scope] if k not in bindings]:
        raise Refused(f"{scope} bindings need {list(REQUIRED_BINDINGS[scope])}")
    if not isinstance(cti, dict) or set(cti) != set(CTI_FIELDS):
        raise Refused(f"cti must carry exactly {list(CTI_FIELDS)}")
    depth = sst_depth(bundle["sst_depth"]) if "sst_depth" in bundle else DEFAULT_SST_DEPTH
    if (type(cti["length"]) is not int or cti["length"] < 2 or cti["prefix_frames"] != depth - 1
            or cti["length"] < depth
            or not isinstance(cti["selected_names"], list)
            or not all(isinstance(n, str) for n in cti["selected_names"])
            or len(set(cti["selected_names"])) != len(cti["selected_names"])):
        if depth == DEFAULT_SST_DEPTH:
            raise Refused("cti needs an SST2 trace (length >= 2, one prefix frame) and unique selected names")
        raise Refused(f"cti needs an SST{depth} trace (length >= {depth}, {depth - 1} prefix frames) and unique "
                      "selected names")
    if not isinstance(target, dict) or target.get("choice") not in h.TARGETS \
            or not isinstance(target.get("verdicts"), dict) or not isinstance(target.get("predecessor_native"), dict):
        raise Refused("target needs an original choice, per-target verdicts and the chosen native event")
    if target["predecessor_native"].get("property") != h.TARGETS[target["choice"]]:
        raise Refused("The predecessor native event is not of the chosen target")
    expected = {"job": str(Path(job["dir"]).resolve()), "prepared_case_sha256": job["record"]["prepared_case_sha256"],
                "sst_run_id": cti["run_id"], "sst_script_sha256": cti["script_sha256"]}
    wrong = sorted(k for k, v in expected.items() if bindings.get(k) != v)
    if wrong:
        raise Refused(f"Bundle bindings disagree with the job or the cti: {wrong}")
    contracts = bundle.get("contracts") or []
    if scope == "global" and contracts:
        raise Refused("A global request carries no contracts")
    if scope == "consumer" and digest(json_bytes(contracts)) != bindings["contracts_sha256"]:
        raise Refused("contracts do not hash to bindings.contracts_sha256")
    prior = bundle.get("prior_attempts") or []
    if "refinement" not in bundle:   # root and consumer bundles: unchanged
        if not isinstance(prior, list) or any(not isinstance(r, dict) or r.get("verdict") not in VERDICTS
                                              for r in prior):
            raise Refused("Prior attempts must be feedback records with a known verdict")
        return scope, contracts, prior
    check_refinement(bundle["refinement"], scope, bindings)
    if not isinstance(prior, list) or any(not isinstance(r, dict) or r.get("verdict") not in CHILD_VERDICTS
                                          or r.get("meaning") != CHILD_VERDICTS[r["verdict"]] for r in prior):
        raise Refused("A refinement child's prior attempts must be feedback records with a global-wording "
                      f"verdict and its meaning ({sorted(CHILD_VERDICTS)})")
    return scope, contracts, prior


def _absolute(value, name):
    path = PurePosixPath(value) if isinstance(value, str) else None
    if path is None or not path.is_absolute() or str(path) != value or ".." in path.parts:
        raise Refused(f"refinement {name} must be an absolute, normalized server path")
    return value


def check_refinement(refinement, scope, bindings):
    """Form of a global child's refinement metadata (API 81); never a certificate check.

    The runtime re-derives the parent retry and every assumed helper's certificate before it builds
    the bundle; this layer checks only fields, types, duplicates and the predecessor binding.
    """
    if scope != "global":
        raise Refused("Only a global bundle may carry refinement metadata")
    if not isinstance(refinement, dict) or tuple(sorted(refinement)) != REFINEMENT_KEYS:
        raise Refused(f"refinement must carry exactly {list(REFINEMENT_KEYS)}")
    if type(refinement["batch"]) is not int or refinement["batch"] != REFINEMENT_BATCH:
        raise Refused(f"refinement.batch must be exactly {REFINEMENT_BATCH} (a child of one root global run)")
    _absolute(refinement["parent_global_run_dir"], "parent_global_run_dir")
    run_id, script = refinement["parent_retry_run_id"], refinement["parent_retry_script_sha256"]
    if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
        raise Refused("refinement.parent_retry_run_id must be a native run id")
    if not isinstance(script, str) or not SHA256.fullmatch(script):
        raise Refused("refinement.parent_retry_script_sha256 must be 64 lowercase hex")
    helpers = refinement["assumed_helpers"]
    if not isinstance(helpers, list) or not 1 <= len(helpers) <= MAX_ASSUMED_GLOBAL:
        raise Refused(f"refinement.assumed_helpers must list 1..{MAX_ASSUMED_GLOBAL} certified helpers")
    seen = {"helper_key": set(), "identity": set(), "expression": set()}
    for row in helpers:
        if not isinstance(row, dict) or tuple(sorted(row)) != ASSUMED_HELPER_KEYS:
            raise Refused(f"Each assumed helper carries exactly {list(ASSUMED_HELPER_KEYS)}")
        if not isinstance(row["candidate_id"], str) or not h.HELPER_ID.fullmatch(row["candidate_id"]):
            raise Refused("An assumed helper's candidate_id is not an h_ identifier")
        if not isinstance(row["expression"], str) or not row["expression"].strip() \
                or len(row["expression"]) > MAX_EXPRESSION:
            raise Refused(f"An assumed helper's expression must be nonempty text of at most {MAX_EXPRESSION} "
                          "characters")
        if not isinstance(row["helper_key"], str) or not SHA256.fullmatch(row["helper_key"]):
            raise Refused("An assumed helper's helper_key must be 64 lowercase hex")
        _absolute(row["global_run_dir"], "assumed_helpers.global_run_dir")
        for kind, value in (("helper_key", row["helper_key"]), ("identity", (row["global_run_dir"], row["candidate_id"])),
                            ("expression", row["expression"])):
            if value in seen[kind]:
                raise Refused(f"Duplicate assumed helper ({kind})")
            seen[kind].add(value)
    if (bindings.get("p0_run_id"), bindings.get("p0_script_sha256")) != (run_id, script):
        raise Refused("A refinement child's p0 predecessor bindings must name exactly the parent retry")
    return refinement


def check_refinement_names(refinement, vocab):
    """Every assumed helper reads with the name reader and uses only this child's global vocabulary."""
    allowed = {row["path"]: row for row in vocab["allowed"]}
    for row in refinement["assumed_helpers"]:
        try:
            found = references(row["expression"])
        except Unsupported as exc:
            raise Refused(f"Assumed helper {row['candidate_id']} is not readable: {exc}") from None
        unknown = sorted({n for n, _ in found if n not in allowed})
        if not found or unknown:
            raise Refused(f"Assumed helper {row['candidate_id']} references an unknown signal of this export: "
                          f"{unknown}")
        if any(not _select_ok(s, allowed[n]) for n, s in found):
            raise Refused(f"Assumed helper {row['candidate_id']} selects outside a declared range")


def read_export(cti):
    raw = Path(cti["export_file"]).read_bytes()
    if digest(raw) != cti["export_sha256"] or len(raw) != cti["export_bytes"]:
        raise Refused("The export file differs from the cti's recorded sha256/size")
    return raw.decode("utf-8")


def context_for(bundle):
    """The request context, assembled only from the validated bundle and the prepared job."""
    job = bridge.load_job(bundle.get("job_dir"))
    scope, contracts, prior = check_bundle(bundle, job)
    boundary, cti, target = job["boundary"], bundle["cti"], bundle["target"]
    vcd_text = read_export(cti)
    vocab = vocabulary(vcd_text, boundary, scope)
    texts, roles, hashed, digests_only = sources(job)
    choice = target["choice"]
    verdicts = {name: {k: (row or {}).get(k) for k in ("verdict", "raw_reason", "status")}
                for name, row in sorted(target["verdicts"].items())}
    context = {
        "slice": {"name": LAYER, "version": VERSION, "scope": scope, "meaning": MEANING, "trust": TRUST},
        "case": {"case_id": job["record"]["case_id"], "insn": job["case"].get("insn"),
                 "boundary": boundary.key, "instance": boundary.instance, "module": boundary.module},
        "bindings": {
            **{k: bundle["bindings"][k] for k in sorted(bundle["bindings"])},
            **{f"{k}_sha256": v for k, v in job["digests"].items()},
            "sst_trace_id": cti["trace_id"], "sst_trace_length": cti["length"],
            "export_sha256": cti["export_sha256"], "allowlist_sha256": vocab["allowlist_sha256"],
            "helper_prompt_sha256": digest(claude_provider.HELPER_PROMPT),
        },
        "sources": texts, "source_roles": roles, "source_sha256": hashed,
        "pinned_not_inlined_sha256": digests_only,
        "omitted_support_headers": support_headers(job, texts),
        "source_packaging": SOURCE_PACKAGING,
        "target": {
            "choice": choice, "property": h.TARGETS[choice], "violation": h.VIOLATIONS[choice],
            "verdicts": verdicts, "predecessor_native": target["predecessor_native"],
            "status": "unchanged original assertion; a helper is a separate obligation and never replaces, "
                      "weakens or restates it. Each original target keeps its own status.",
        },
        "environment": {
            "original_assumptions": list(h.ASSUMPTIONS),
            **({"certified_contracts": [c["name"] for c in contracts]} if scope == "consumer" else {}),
            "note": "fixed: a helper may not add assumptions on the environment or primary inputs",
        },
        "clock": f"posedge {h.TOP}.{h.CONSUMER_CLOCK}",
        "reset": "reset -init_state serv.init (bytes in context.initial_state)",
        "initial_state": {"serv.init": job["texts"]["serv.init"]},
        "trace": witness(cti, vcd_text, vocab),
        "vocabulary": {
            "scope": scope, "namespace": "top-relative signal paths of the elaborated top " + h.TOP,
            "allowed": vocab["allowed"], "excluded": vocab["excluded"],
            "allowlist_sha256": vocab["allowlist_sha256"],
            "note": "taken from the retained export's declarations only; a design name that the export "
                    "does not declare is not admitted here",
        },
        "naming": {"rule": helper_flow.NAMING_RULE, "property_namespace": helper_flow.PROPERTY_NAMESPACE_NOTE,
                   "validation": helper_flow.VALIDATION_NOTE},
        "helper_grammar": {
            "prompt": "civ.claude_provider.HELPER_PROMPT, selected by the helper_candidates task",
            "max_characters": MAX_EXPRESSION,
            "selects": "constant decimal [n] or [m:n] inside the declared range of context.vocabulary",
            "signals": "exactly the referenced base paths; a constant bit select only where the "
                       "expression uses that bit select",
        },
        "prior_attempts": list(prior),
        "feedback_verdicts": VERDICTS,
        "response_rules": {"candidates": f"zero to {MAX_CANDIDATES}; an empty array is a valid answer",
                           "fields": ["id", "expression", "rationale", "signals"]},
    }
    if scope == "consumer":
        context["certified_contracts"] = [{k: c.get(k) for k in CONTRACT_FIELDS} for c in contracts]
        context["certified_contracts_note"] = ("independently certified by their providers and gates; assumed "
                                               "(verbatim consumer_expression) when a helper is proved, not "
                                               "proved again")
        context["consumer"] = {
            "kind": "abstract consumer: the original testbench with every output port of the cut instance "
                    "stopped (one free value per cycle), its inputs connected, all other RTL connected",
            "cut_instance": boundary.instance, "module": boundary.module,
            "cut_outputs": [{"name": p.name, "width": p.width} for p in boundary.outputs],
            "retained_inputs": [{"name": p.name, "width": p.width, "lsb": p.lsb}
                                for p in boundary.inputs if p.name != boundary.clock],
            "private_body": "not observable in this context; its internal names are not vocabulary",
            "parameters": dict(boundary.parameters),
        }
        context["rules"] = {
            "max_candidates": MAX_CANDIDATES, "shape": "small single-cycle relations; no temporal syntax",
            "gate": "each candidate alone must exclude context.trace's prefix frame in this consumer",
            "proof": "each gate-blocking candidate is then proved alone in this consumer from serv.init "
                     "with 5E and the certified contracts assumed; never with a target or another helper",
            "use": "only a proved helper is assumed in the retry of the target; it stays local to this "
                   "consumer and is never exported as a contract",
        }
    else:
        context["design"] = {
            "kind": "original connected design: the original testbench, original 2P/5E, serv.init, no cut "
                    "and no contracts",
            "private_bodies": "every declared ordinary DUT signal of the export is vocabulary, including "
                              "the internals of every instance",
        }
        context["rules"] = {
            "max_candidates": MAX_CANDIDATES, "shape": "small single-cycle relations; no temporal syntax",
            "gate": "each candidate alone must exclude context.trace's prefix frame in this design",
            "proof": "each gate-blocking candidate is then proved alone in this design from serv.init with "
                     "5E assumed; never with a target or another helper",
            "use": "only a helper independently certified, directly or through a closed modular proof, is "
                   "assumed in the retry of the original targets",
        }
    if "refinement" in bundle:   # a global child (API 81) only; root and consumer contexts are unchanged
        refine(context, bundle["refinement"], vocab)
    if "sst_depth" in bundle:          # opt-in only; a default bundle's context is unchanged
        depth = sst_depth(bundle["sst_depth"])
        if context["rules"]["gate"].count(GATE_PREFIX_PHRASE) != 1:
            raise Refused("The gate rule does not name exactly one prefix frame")
        context["sst_depth"] = sst_depth_block(depth)
        context["bindings"]["sst_depth"] = depth
        context["rules"]["gate"] = context["rules"]["gate"].replace(
            GATE_PREFIX_PHRASE, f"context.trace's {depth - 1} prefix frames (assumed on each of them) ")
        context["trace"]["meaning"] += (f"; with SST depth {depth}, frames 0 to {depth - 2} are the induction "
                                        "prefix and the same constraints and the target hold on each of them")
    if "assumed_local_helpers" in bundle:   # opt-in residual batch only; a default bundle's context is unchanged
        context["residual"] = residual_block(bundle["assumed_local_helpers"], bundle["residual_retry_run_id"])
        context["trace"]["meaning"] = context["residual"]["trace_constraints"]
    if "helper_objective" in bundle:   # opt-in only; a default bundle's context is unchanged
        name = objective(bundle["helper_objective"])
        context["helper_objective"] = dict(OBJECTIVE_CONTEXT[name])
        context["bindings"]["helper_objective"] = name
        context["rules"]["shape"] = OBJECTIVE_SHAPES[name]
    if "anomaly_listing" in bundle:    # opt-in only (Stage AP R2); a default bundle's context is unchanged
        anomaly(bundle["anomaly_listing"])
        context["anomaly_listing"] = anomaly_block()
        context["bindings"]["anomaly_listing"] = ANOMALY_LISTING
        context["rules"]["max_candidates"] = ANOMALY_CANDIDATES
        context["response_rules"]["candidates"] = f"zero to {ANOMALY_CANDIDATES}; an empty array is a valid answer"
        if "helper_objective" in context:
            context["helper_objective"] = objective_block(context["helper_objective"]["name"], ANOMALY_CANDIDATES)
    context["context_sha256"] = digest(json_bytes(context))
    return context


def refine(context, refinement, vocab):
    """Describe a global child request truthfully; the metadata bytes join the request identity."""
    check_refinement_names(refinement, vocab)
    keys = [row["helper_key"] for row in refinement["assumed_helpers"]]
    context["bindings"]["refinement_sha256"] = digest(json_bytes(refinement))
    context["refinement"] = {
        "metadata": refinement,
        "batch": "second global helper batch, a child of the root global run "
                 "metadata.parent_global_run_dir; no further batch follows",
        "predecessor": "context.bindings.p0_run_id and p0_script_sha256 name the parent global run's retry of "
                       "the original targets with metadata.assumed_helpers assumed (a parent retry, not an "
                       "unassisted baseline); context.target.predecessor_native is that retry's record",
        "trace_and_gate_context": "the SST step trace in context.trace, and each candidate's witness gate, assume "
                                  "exactly metadata.assumed_helpers in addition to the original assumptions",
        "new_helper_proof": "each new candidate is still proved alone in the original design from serv.init with "
                            "the original assumptions only; never with metadata.assumed_helpers, the original "
                            "targets or another candidate assumed",
        "retry": "the next retry assumes metadata.assumed_helpers together with every newly independently "
                 "certified helper (directly or through a closed modular proof)",
        "trust": "copied from the runtime bundle; this layer checked its form, its names against "
                 "context.vocabulary and the predecessor binding only. The runtime's re-derivation of every "
                 "certificate is authoritative; nothing here is proof.",
    }
    context["environment"]["refinement_assumed_helper_keys"] = keys
    context["environment"]["refinement_note"] = (
        "context.trace and the witness gate also assume the certified helpers in context.refinement; a new "
        "helper's own proof assumes only original_assumptions")
    context["trace"]["meaning"] = (
        "a step (induction) trace, not reachability: frame 0 is an arbitrary state constrained only by the "
        "original assumptions, the certified helpers in context.refinement and the target holding there; the "
        "last frame shows the target's violation")
    context["rules"]["gate"] = ("each candidate alone must exclude context.trace's prefix frame in this design, "
                                "with the certified helpers in context.refinement assumed")
    context["rules"]["use"] = ("only a helper independently certified, directly or through a closed modular "
                               "proof, is assumed, together with the helpers in context.refinement, in the retry "
                               "of the original targets")
    context["feedback_verdicts"] = CHILD_VERDICTS


def instructions_for(context):
    scope = _scope((context.get("slice") or {}).get("scope"))
    if "refinement" in context:
        if scope != "global":
            raise Refused("Only a global request may carry refinement metadata")
        base = REFINEMENT_INSTRUCTIONS
    else:
        base = INSTRUCTIONS[scope]
    if "sst_depth" in context:
        block = context["sst_depth"]
        base += sst_depth_instructions(sst_depth(block.get("depth") if isinstance(block, dict) else None))
    if "helper_objective" in context:
        block = context["helper_objective"]
        name = objective(block.get("name") if isinstance(block, dict) else None)
        base += OBJECTIVE_INSTRUCTIONS[name]
    if "anomaly_listing" not in context:
        return base
    stock = f"Propose at most {MAX_CANDIDATES} "
    if base.count(stock) != 1:
        raise Refused("The instructions do not state the candidate cap exactly once")
    return base.replace(stock, f"Propose at most {ANOMALY_CANDIDATES} ") + ANOMALY_INSTRUCTIONS


def build(context):
    return GenerationRequest.create(instructions=instructions_for(context), context=context,
                                    max_candidates=candidate_cap(context), task=HELPER_CANDIDATES)


def rebuild(bundle):
    """The deterministic request of one bundle; the runtime compares these bytes with its stored file."""
    return build(context_for(bundle))


# --- admission ---------------------------------------------------------------------------------

def read_request(path):
    payload = Path(path).read_bytes()
    record = json.loads(payload.decode("utf-8"), object_pairs_hook=unique_object)
    context = record.get("context") if isinstance(record, dict) else None
    if (not isinstance(context, dict) or record.get("task") != HELPER_CANDIDATES
            or record.get("max_candidates") != candidate_cap(context)
            or (context.get("slice") or {}).get("name") != LAYER):
        raise Refused(f"{path} is not a {LAYER} request")
    if "anomaly_listing" in context:   # an opt-in anomaly listing: its exact block, binding and cap again
        if (context["anomaly_listing"] != anomaly_block()
                or (context.get("bindings") or {}).get("anomaly_listing") != ANOMALY_LISTING
                or (context.get("rules") or {}).get("max_candidates") != ANOMALY_CANDIDATES):
            raise Refused("Request anomaly_listing block, binding or cap is not the stated listing's")
    elif "anomaly_listing" in (context.get("bindings") or {}):
        raise Refused("Request binds an anomaly_listing without its context block")
    cap = candidate_cap(context)
    scope = _scope(context["slice"].get("scope"))
    if record.get("instructions") != instructions_for(context):
        raise Refused("Request instructions are not this scope's instructions")
    if digest(json_bytes({k: v for k, v in context.items() if k != "context_sha256"})) != context.get(
            "context_sha256"):
        raise Refused("Request context does not match its own context_sha256")
    if "refinement" in context:   # a global child: its metadata form and identity bytes again
        block = context["refinement"]
        metadata = block.get("metadata") if isinstance(block, dict) else None
        check_refinement(metadata, scope, context.get("bindings") or {})
        if context["bindings"].get("refinement_sha256") != digest(json_bytes(metadata)):
            raise Refused("Request refinement metadata does not match bindings.refinement_sha256")
    if "helper_objective" in context:   # an opt-in objective: its exact block and its binding again
        name = context["helper_objective"]["name"]
        if (context["helper_objective"] != objective_block(name, cap)
                or (context.get("bindings") or {}).get("helper_objective") != name
                or (context.get("rules") or {}).get("shape") != OBJECTIVE_SHAPES[name]):
            raise Refused("Request helper_objective block, binding or shape is not the stated objective's")
    elif "helper_objective" in (context.get("bindings") or {}):
        raise Refused("Request binds a helper_objective without its context block")
    declared = (context.get("trace") or {}).get("declared_prefix_frames")
    if "sst_depth" in context:         # an opt-in depth: its exact block, binding and declared prefix again
        depth = context["sst_depth"]["depth"]
        if (context["sst_depth"] != sst_depth_block(depth) or context["bindings"].get("sst_depth") != depth
                or declared != depth - 1):
            raise Refused("Request sst_depth block, binding or declared prefix is not the stated depth's")
    elif "sst_depth" in (context.get("bindings") or {}) or declared != SST_PREFIX_FRAMES:
        raise Refused("Request declares a non-default SST prefix without its sst_depth block")
    vocab = context.get("vocabulary") or {}
    if vocab.get("scope") != scope or digest(json_bytes(vocab.get("allowed"))) != vocab.get("allowlist_sha256"):
        raise Refused("Request vocabulary does not match its scope or allowlist digest")
    return GenerationRequest(payload, cap, HELPER_CANDIDATES), context


def admit(request_path, response_path):
    """Existing grammar gate first, then scope and signals; no proof claim of any kind."""
    request, context = read_request(request_path)
    boundary = h.BOUNDARIES[context["case"]["boundary"]]
    raw = Path(response_path).read_bytes()
    result = {"layer": LAYER, "version": VERSION, "scope": context["slice"]["scope"],
              "request_sha256": digest(request.payload), "response_sha256": digest(raw),
              "context_sha256": context["context_sha256"],
              "meaning": "textual admission only: admitted_for_gate may be sent to the witness gate; nothing "
                         "here is a gate result or a proof", "candidates": []}
    try:
        parsed = generation.validate_response(request, raw)
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        result.update(outcome="invalid_response", error=str(exc), admitted_for_gate=[])
        return result
    for item in parsed["candidates"]:
        verdict, details = admit_candidate(item, context["vocabulary"], boundary)
        result["candidates"].append({"id": item.id, "expression": item.expression,
                                     "signals": list(item.signals), "verdict": verdict, **details})
    result["outcome"] = "admitted" if result["candidates"] else "empty"
    result["admitted_for_gate"] = [c["id"] for c in result["candidates"] if c["verdict"] == "admitted_for_gate"]
    return result


def candidate(admission, candidate_id):
    """Identity material of one admitted candidate; the expression bytes are copied exactly."""
    rows = [c for c in admission.get("candidates") or [] if c.get("id") == candidate_id]
    if len(rows) != 1 or rows[0].get("verdict") != "admitted_for_gate":
        raise Refused(f"{candidate_id!r} is not exactly one admitted_for_gate candidate")
    row = rows[0]
    if referenced_bases(row["expression"]) != row["referenced"]:
        raise Refused("The admitted references do not re-derive from the expression")
    return {"candidate_id": candidate_id, "expression": row["expression"],
            "expression_sha256": digest(row["expression"].encode()), "signals": list(row["signals"]),
            "referenced": list(row["referenced"])}


def write_new(path, data):
    with Path(path).open("xb") as stream:
        stream.write(data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    b, a = commands.add_parser("build"), commands.add_parser("admit")
    b.add_argument("--bundle", required=True, help="the runtime's validated bundle JSON")
    b.add_argument("--out", required=True, help="fresh request.json")
    a.add_argument("--request", required=True)
    a.add_argument("--response", required=True)
    a.add_argument("--out", required=True, help="fresh admission JSON")
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            bundle = json.loads(Path(args.bundle).read_bytes(), object_pairs_hook=unique_object)
            request = rebuild(bundle)
            write_new(args.out, request.payload)
            output = {"request_sha256": digest(request.payload), "request_bytes": len(request.payload)}
        else:
            output = admit(args.request, args.response)
            write_new(args.out, json_bytes(output))
    except (OSError, ValueError, KeyError) as error:
        print(f"{LAYER} refused: {error}", file=sys.stderr)
        return 1
    print(json.dumps(output, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
