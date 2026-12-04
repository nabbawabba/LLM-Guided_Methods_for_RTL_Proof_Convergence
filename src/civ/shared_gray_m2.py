"""Normal shared-Gray M2 capability on the reviewed binary/Gray counter case.

Direct first: the exact expression the model returns is proved literally in the
connected design before any modular route, including a syntactically valid but
unrecognized formula. The fixed decomposition plan (provider B, provider C,
alignment, abstract bridge) is hand-authored and is only offered when the
returned expression is the reviewed Gray encoding modulo whitespace between
whole tokens. This adapter never invents, rewrites, substitutes or seeds a
helper expression, and it never asserts or assumes the historical template when
the model returned something else.

``--force-modular`` adds one separately labelled diagnostic control on this same
unseeded request: the direct connected attempt is skipped on purpose so the
pinned reviewed route can be exercised natively. It never skips, shortens or
fabricates initial P or the SST step, never forces a timeout, never assumes
anything without a complete certificate, and is reported as a control
everywhere. It establishes mechanism only; it is not evidence of benefit, and it
generates no plan.

``--generated-plan`` is a separate opt-in mode: the local guarantees of the same
**fixed** partition are asked for in one further real request instead of being
hand-authored. The partition, its projection and the alignment obligation stay
fixed and reviewed; only the two local guarantees are generated, each proved
alone in its own existing top, with the bridge proving the unchanged returned
expression from exactly those two proved guarantees. This is "generated local
guarantees on a fixed partition", not a discovered cut and not general
decomposition. Default behaviour, request bytes and the fixed control are
unchanged by it.

The legacy ``civ.m2_counter`` flow, which injects its answer into the prompt and
supports forced-modular diagnostics, is untouched and is not called from here.
"""

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Optional

from . import (
    accounting, facts, gate, generation, helper_flow, m2_accounting, m2_counter,
    modular_helpers, runner,
)
from .facts import FactStatus, ProofContext, ProofEvidence
from .generation import GenerationRequest, digest, interpret, json_bytes
from .helper_flow import lock_job, signal_naming
from .m2_counter import ALIGN, B, C, P, SOURCE_PINS, matches_template
from .modular_helpers import Attempt, Decision, Phase, pin_files, route_helper


ADAPTER = "shared-gray-m2-normal"
MODE = "normal"
FIXTURE = m2_counter.FIXTURE
PROMPT = m2_counter.PROMPT
TOP = "m2_connected"
TARGET_EXPRESSION = "!bad"
CLOCK = "posedge clk"
RESET = "positive synchronous rst; Jasper reset -expression rst"
BRIDGE_RESET = "none"
MAX_TRACE = m2_counter.MAX_TRACE
MAX_CANDIDATES = 1
WATCHDOG_SECONDS = 65
ENGINE_JOBS = 1
# The expression the model returned, substituted verbatim. Never the template.
SELECTED = "<selected-candidate-expression>"
HELPER_TARGET = "SGM2_HELPER"
FALLBACK_TARGET = "SGM2_HELPER_FALLBACK"
BRIDGE_TARGET = "SGM2_BRIDGE"
PROVIDER_B_TARGET = "SGM2_PROVIDER_B"
PROVIDER_C_TARGET = "SGM2_PROVIDER_C"
ALIGNMENT_TARGET = "SGM2_ALIGNMENT"
# name -> (top, native target, asserted expression, assumed expressions)
SPECS = {
    "initial_p": (TOP, P, "", ()),
    "sst_p": (TOP, P, "", ()),
    "direct": (TOP, HELPER_TARGET, SELECTED, ()),
    "provider_b": ("m2_binary_check", PROVIDER_B_TARGET, B, ()),
    "provider_c": ("m2_gray_check", PROVIDER_C_TARGET, C, ()),
    "alignment": (TOP, ALIGNMENT_TARGET, ALIGN, ()),
    "bridge": ("m2_abstract_bridge", BRIDGE_TARGET, SELECTED, (B, C)),
    "fallback": (TOP, FALLBACK_TARGET, SELECTED, ()),
    "original_conditional": (TOP, P, "", (SELECTED,)),
}
BUDGETS = {
    "initial_p": 5, "sst_p": 5, "direct": 5, "provider_b": 5, "provider_c": 15,
    "alignment": 5, "bridge": 5, "fallback": 10, "original_conditional": 5,
}
DYNAMIC_PHASES = ("direct", "bridge", "fallback", "original_conditional")
BUDGET_SCOPE = (
    "Plumbing capability budgets for one fixed case. They are not a fair "
    "whole-method budget and support no efficiency comparison."
)
CALL_ACCOUNTING = (
    "One accepted response batch is not evidence of one model call. Actual model "
    "calls are unknown on the server unless a local backend attestation is supplied."
)
INSTRUCTION_NOTE = (
    "\nThis request accepts at most one candidate for the connected original target above. "
    "Write every signal path exactly as context.signal_naming requires. "
    "The tool proves the exact expression you return, by itself, in the connected design "
    "before using it for anything; it rewrites nothing, normalizes nothing and substitutes "
    "nothing. An unprovable or unparseable expression is reported as such and is never "
    "assumed. Return an empty candidates array if the supplied evidence does not support a "
    "candidate.\n"
)
CANDIDATE_POLICY = {
    "max_candidates": MAX_CANDIDATES, "empty_batch_allowed": True,
    "independent_proof": "the returned expression is proved by itself in the "
                         "connected design before any other use",
    "no_rewriting": "the tool never edits, normalizes or substitutes an expression",
}
# --- labelled forced-modular diagnostic control --------------------------------
# The same unseeded request, the same fixed reviewed route, one difference: the
# direct connected attempt is deliberately not made, so the pinned local route
# can be exercised natively. The request wording and policy must say that
# plainly, because the normal promise ("proved by itself in the connected design
# first") is false here. Nothing below names a formula, a template, a
# decomposition or any property of a good candidate, and no route is promised.
FORCED_MODE = "forced_modular_control"
FORCED_INSTRUCTION_NOTE = (
    "\nThis request accepts at most one candidate for the connected original target above. "
    "Write every signal path exactly as context.signal_naming requires. "
    "This job is a labelled diagnostic control, so it does not attempt the direct proof of "
    "your expression in the connected design. It checks the expression you return only "
    "through a checking route that was fixed and reviewed before this request, and it assumes "
    "nothing anywhere unless that route completes in full. The route is fixed in advance and is "
    "not described here; no route is guaranteed for any particular expression, and an "
    "expression this route cannot check is reported unresolved and is never assumed. The tool "
    "uses your text exactly as returned: it rewrites nothing, normalizes nothing and "
    "substitutes nothing. Return an empty candidates array if the supplied evidence does not "
    "support a candidate.\n"
)
FORCED_CANDIDATE_POLICY = {
    "max_candidates": MAX_CANDIDATES, "empty_batch_allowed": True,
    "independent_proof": "this diagnostic job does not attempt the direct connected proof of "
                         "the returned expression; the expression is checked only through the "
                         "route fixed and reviewed before this request, and nothing is assumed "
                         "unless that route completes in full",
    "unsupported_expression": "an expression that route cannot check is reported unresolved, "
                              "never refuted and never assumed; no route is guaranteed for any "
                              "particular expression",
    "no_rewriting": "the tool never edits, normalizes or substitutes an expression",
}
FORCED_FALLBACK_NOTE = (
    "\nThis control also enables one explicitly identified global attempt, which amends the "
    "paragraph above: the fixed route is not the only check in this job. If that route does not "
    "close - because it does not cover your expression, or because it does not close for any "
    "other reason - the tool may attempt your expression, unchanged and by itself, in the "
    "connected design as one separately labelled global attempt. That attempt has exactly three "
    "possible outcomes: it proves the expression, which may then be used under a complete "
    "certificate; it returns an initialized counterexample, which makes the expression itself "
    "false, so the expression is discarded while the original target is neither proved nor "
    "refuted by that result; or it ends in a timeout, an error or an unknown result, which "
    "leaves the expression unresolved. The fixed route failing to close never makes your "
    "expression false by itself. The direct-first attempt of the normal mode is still not made, "
    "a global result is reported as a global result and never as the fixed route, and nothing "
    "is assumed anywhere without a complete certificate.\n"
)
FORCED_FALLBACK_CANDIDATE_POLICY = {
    **FORCED_CANDIDATE_POLICY,
    "independent_proof": "this diagnostic job does not attempt the direct connected proof of "
                         "the returned expression first; the expression is checked through the "
                         "route fixed and reviewed before this request or, when that route does "
                         "not close, through one separately labelled global attempt on the same "
                         "unchanged expression, and nothing is assumed unless one of those "
                         "completes under a full certificate",
    "unsupported_expression": "an expression the fixed route cannot check is not false on that "
                              "basis; it may still be attempted once, unchanged, as a "
                              "separately labelled global attempt",
    "global_fallback": "explicitly enabled for this job, and reachable both when the fixed "
                       "route does not cover the expression and when it does not close. Exactly "
                       "three outcomes: a proof, usable under a complete certificate; an "
                       "initialized counterexample, which makes the expression false and "
                       "refutes neither the original target nor anything else; or a timeout, "
                       "error or unknown result, which leaves the expression unresolved. A "
                       "global result is never reported as the fixed route",
}
NORMAL_MODE_NOTE = (
    "Normal mode: the returned expression is proved by itself in the connected design first."
)
FORCED_MODE_NOTE = (
    "Labelled diagnostic control. The direct connected attempt is skipped on purpose so the "
    "pinned reviewed route can be exercised natively. This establishes mechanism only: it is "
    "not evidence of any benefit, and a natural modular interaction has not been observed on "
    "this case."
)
FALLBACK_MODE_NOTE = (
    "The opt-in global fallback is enabled, so a separately labelled global attempt may follow "
    "the fixed route. A fallback proof is a global result and never a modular one."
)
NATURAL_ROUTE_NOTE = (
    "The direct global attempt was not made in this job because this is a forced control. "
    "Natural modular interaction remains unobserved on this case, and nothing here shows that "
    "the modular route would be selected or would help."
)
FORCED_UNRESOLVED_NOTE = (
    "The pinned reviewed route does not cover the returned expression, and this control "
    "deliberately skips the direct connected attempt, so no native phase was attempted, nothing "
    "was assumed and the original target was not queried. The helper is unresolved, not refuted."
)
FORCED_UNRESOLVED_AFTER_ATTEMPT_NOTE = (
    "Every phase this control attempted left the helper unresolved: nothing was assumed, the "
    "original target was not queried, and the helper is neither established nor refuted. A "
    "phase that did not close does not make the helper false."
)
NORMAL_INTERACTIONS = {
    "direct": "none_direct_global_proof", "modular": "fixed_plan_decomposition",
    "fallback": "none_global_fallback",
}
FORCED_INTERACTIONS = {
    "modular": "forced_fixed_plan_decomposition", "fallback": "none_global_fallback",
    "unrepresentable": "none_forced_modular_unsupported",
}
INITIAL_LABELS = {
    FactStatus.CONDITIONAL.value: "proved_before_any_helper",
    FactStatus.REJECTED.value: "refuted_before_any_helper",
    FactStatus.PENDING.value: "pending_before_any_helper",
}
FIXED_PLAN = {
    "kind": "hand_authored_fixed_decomposition",
    "provider_b": {"top": "m2_binary_check", "guarantee": B},
    "provider_c": {"top": "m2_gray_check", "guarantee": C},
    "alignment": {"top": TOP, "obligation": ALIGN},
    "bridge": {"top": "m2_abstract_bridge", "imports": [B, C],
               "concludes": "the returned expression, asserted literally"},
    "eligibility": "offered only for the reviewed Gray encoding modulo whitespace between whole tokens",
    "not_included": [
        "no LLM-generated contract", "no general or arbitrary decomposition search",
        "no automatic formula rewrite", "no alias synthesis", "no seed bank",
    ],
    "projection": {
        "clock_reset_step": "Direct same-net clk/rst/step aliases in connected and each projection",
        "initial": "Same positive synchronous reset to zero and Jasper reset expression",
        "step": "Unconstrained at both local provider inputs, covers all connected sequences",
        "counter_state": "Each local provider instantiates the identical connected provider module",
        "history": "Shadow clones have equal reset, modulo-2^24 increment, hold, and sampling",
        "passivity": "No shadow output feeds original provider transitions, bad, or P",
    },
}
# --- opt-in generated local guarantees on the same fixed partition ------------
# The partition, the local tops, the projection record and the alignment
# obligation stay exactly as reviewed. One further real request asks for the two
# local guarantees of that fixed partition; each is proved alone in its own
# existing local top before the bridge may assume it, and the bridge still
# asserts the returned expression literally. Nothing below names, hints at or
# scores a formula: the request carries the obligation the model itself
# returned, the declared local names and widths, and the bridge's goal.
GENERATED_MODE = "generated_local_guarantees"
GENERATED_SUPPORT = "generated_local_guarantees_on_fixed_partition"
UNSUPPORTED_SUPPORT = "unsupported_modular"
PLAN_CANDIDATES = 2
PLAN_REQUEST = "plan-request.json"
PLAN_ACCEPTED = "plan-response-accepted"
STAGE_RECORD = "stage1.json"
VECTOR_WIDTH = 24
BRIDGE_TOP = SPECS["bridge"][0]
BRIDGE_NAMES = ("binary_count", "gray_count", "shadow_count")
# declared role id -> (phase, that phase's local top, that top's vector names)
PLAN_ROLES = (
    ("h_g_b", "provider_b", SPECS["provider_b"][0], ("binary_count", "shadow_count")),
    ("h_g_c", "provider_c", SPECS["provider_c"][0], ("gray_count", "shadow_count")),
)
PLAN_INSTRUCTION_NOTE = (
    "\nThis is the second and last request of this job, and it does not ask for a property of "
    "the original target. The obligation is fixed: it is exactly the expression you returned "
    "earlier in this job, quoted verbatim in context.target.obligation, and the tool will not "
    "edit, weaken or substitute it. Return exactly one candidate for each declared role in "
    "context.fixed_partition.roles, using that role's declared id and nothing else; a batch that "
    "omits a role, repeats a role or adds any other id is refused in full before any proof. Each "
    "expression must be a single-cycle expression over exactly the names declared for its own "
    "role, written as plain top-level names: any other name, including a hierarchical or internal "
    "path, is refused. Each expression is then proved alone, asserted in its own declared local "
    "top with nothing assumed. Only expressions proved that way are assumed, together and only "
    "together, in the declared bridge top, where the quoted obligation is asserted literally. An "
    "expression not proved locally is reported unresolved and is never assumed; a local "
    "counterexample makes that one expression false and makes neither the obligation nor the "
    "original target false; and a proved pair that does not entail the obligation in the bridge is "
    "reported as an insufficient pair, which again refutes nothing. Return an empty candidates "
    "array if the supplied evidence does not support a pair.\n"
)
PLAN_POLICY = {
    "max_candidates": PLAN_CANDIDATES, "empty_batch_allowed": True,
    "exact_roles": "exactly one candidate per declared role id, no more and no fewer; any other "
                   "batch is refused in full before any native phase",
    "vocabulary": "each expression may name only the vector names declared for its own role",
    "independent_proof": "each returned expression is proved alone in its own declared local top, "
                         "with nothing assumed, before any other use",
    "bridge_use": "only the locally proved expressions are assumed, both together, in the declared "
                  "bridge top, where the quoted obligation is asserted literally",
    "no_rewriting": "the tool never edits, normalizes or substitutes an expression, including the "
                    "quoted obligation",
    "failure_semantics": "an unproved expression leaves the obligation unresolved; a local "
                         "counterexample makes that one expression false and nothing else; a "
                         "proved pair that does not entail the obligation is an insufficient "
                         "pair and refutes nothing",
}
# The first request of a generated-plan job must say what that job really does.
# The default promise ("proved by itself in the connected design first") still
# holds here, but it is no longer the whole story, and the forced control's
# "a route fixed and reviewed before this request" is only partly true once the
# local guarantees themselves are asked for. No wording below names a formula, a
# partition, a decomposition or any property of a good candidate.
GENERATED_INSTRUCTION_NOTE = (
    "\nThis request accepts at most one candidate for the connected original target above. "
    "Write every signal path exactly as context.signal_naming requires. "
    "The tool proves the exact expression you return, by itself, in the connected design first; "
    "it rewrites nothing, normalizes nothing and substitutes nothing. If that direct proof does "
    "not settle your expression, this job may ask you one further question in a second request: it "
    "will quote your expression back, unchanged, as a fixed obligation, and ask for local "
    "properties of parts of the same design that were fixed and reviewed before this request. Your "
    "expression is then either proved directly, or proved from local properties that are each "
    "proved on their own first, or reported unresolved. If the direct attempt instead returns an "
    "initialized counterexample, your expression itself is false: it is discarded, nothing further "
    "is asked, and the original target is neither proved nor refuted by that result. Nothing is "
    "ever assumed without a complete proof record, and a check that does not close never makes "
    "your expression false. Return an empty candidates array if the supplied evidence does not "
    "support a candidate.\n"
)
FORCED_GENERATED_INSTRUCTION_NOTE = (
    "\nThis request accepts at most one candidate for the connected original target above. "
    "Write every signal path exactly as context.signal_naming requires. "
    "This job is a labelled diagnostic control, so it does not attempt the direct proof of your "
    "expression in the connected design. Instead it will ask you one further question in a second "
    "request: it will quote your expression back, unchanged, as a fixed obligation, and ask for "
    "local properties of parts of the same design. Which parts those are, and how a local property "
    "is carried to the whole design, were fixed and reviewed before this request; the local "
    "properties themselves are not fixed, and they are what the second request asks for. Each "
    "local property is proved on its own before it is assumed anywhere, and your expression is "
    "then either proved from those local properties or reported unresolved. The tool uses your "
    "text exactly as returned: it rewrites nothing, normalizes nothing and substitutes nothing. "
    "Nothing is assumed without a complete proof record, and a check that does not close never "
    "makes your expression false. Return an empty candidates array if the supplied evidence does "
    "not support a candidate.\n"
)
GENERATED_SECOND_REQUEST = (
    "if the first check does not settle the expression, one further request may ask for local "
    "properties of parts of the same design, with the returned expression quoted back unchanged "
    "as the obligation"
)
GENERATED_DERIVED_PROOF = (
    "a local property is assumed only after being proved alone, and only in the declared local "
    "checking step; nothing is assumed anywhere without a complete proof record"
)
GENERATED_CANDIDATE_POLICY = {
    "max_candidates": MAX_CANDIDATES, "empty_batch_allowed": True,
    "independent_proof": "the returned expression is proved by itself in the connected design "
                         "first, before any other use",
    "second_request": GENERATED_SECOND_REQUEST,
    "derived_proof": GENERATED_DERIVED_PROOF,
    "initialized_counterexample": "an initialized counterexample to the returned expression makes "
                                  "that expression false, so it is discarded and nothing further "
                                  "is asked; the original target is neither proved nor refuted by "
                                  "that result",
    "no_rewriting": "the tool never edits, normalizes or substitutes an expression",
}
FORCED_GENERATED_CANDIDATE_POLICY = {
    "max_candidates": MAX_CANDIDATES, "empty_batch_allowed": True,
    "independent_proof": "this diagnostic job does not attempt the direct connected proof of the "
                         "returned expression; the expression is checked only through local "
                         "properties that are each proved on their own, and nothing is assumed "
                         "unless that check completes in full",
    "second_request": GENERATED_SECOND_REQUEST,
    "derived_proof": GENERATED_DERIVED_PROOF,
    "unsupported_expression": "an expression the declared local checking step cannot carry is "
                              "reported unresolved, never refuted and never assumed",
    "no_rewriting": "the tool never edits, normalizes or substitutes an expression",
}
GENERATED_FALLBACK_NOTE = (
    "\nThis job also enables one explicitly identified global attempt, which amends the paragraph "
    "above: the local route is not the only check here. If that route does not close - because the "
    "declared local checking step cannot carry your expression, because no local property is "
    "returned, or because one of those checks does not close - the tool may attempt your "
    "expression, unchanged and by itself, in the connected design as one separately labelled "
    "global attempt. That attempt has exactly three possible outcomes: it proves the expression, "
    "which may then be used under a complete certificate; it returns an initialized "
    "counterexample, which makes the expression itself false, so the expression is discarded while "
    "the original target is neither proved nor refuted by that result; or it ends in a timeout, an "
    "error or an unknown result, which leaves the expression unresolved. The local route failing "
    "to close never makes your expression false by itself, a global result is reported as a global "
    "result and never as the local route, and nothing is assumed without a complete certificate.\n"
)
GENERATED_FALLBACK_PROOF = (
    "the returned expression is proved by itself in the connected design first; if that does not "
    "settle it, it may be proved from local properties each proved on their own, or attempted "
    "once more, unchanged and by itself, as one separately labelled global attempt"
)
GENERATED_FORCED_FALLBACK_PROOF = (
    "this diagnostic job does not attempt the direct connected proof of the returned expression "
    "first; the expression is checked through local properties that are each proved on their own "
    "or, when that does not close, through one separately labelled global attempt on the same "
    "unchanged expression, and nothing is assumed unless one of those completes under a full "
    "certificate"
)
GENERATED_GLOBAL_FALLBACK_POLICY = (
    "explicitly enabled for this job, and reachable both when the declared local checking step "
    "cannot carry the expression and when the local route does not close. Exactly three outcomes: "
    "a proof, usable under a complete certificate; an initialized counterexample, which makes the "
    "expression false and refutes neither the original target nor anything else; or a timeout, "
    "error or unknown result, which leaves the expression unresolved. A global result is never "
    "reported as the local route"
)
GENERATED_MODE_NOTE = (
    "Opt-in generated-plan mode: the two local guarantees of the same fixed, reviewed partition "
    "are asked for in one further real request instead of being hand-authored, and each is proved "
    "alone before the bridge may assume it. The partition, the projection record and the alignment "
    "obligation are unchanged, and the returned expression is never rewritten. This is generated "
    "local guarantees on a fixed partition: it is not a discovered cut, not general decomposition "
    "and not evidence of any benefit."
)
DIRECT_REFUTED_NOTE = (
    "The direct attempt returned an initialized counterexample, so the returned expression is "
    "false and no local guarantee was asked for. The expression is discarded; the original target "
    "is neither proved nor refuted by that result."
)
GUARANTEE_REFUTED_NOTE = (
    "One returned guarantee has an initialized counterexample in its own local top, so that one "
    "text is false. The returned expression and the original target are untouched by that result, "
    "and nothing was assumed."
)
PLAN_INSUFFICIENT_NOTE = (
    "Both returned guarantees were proved, and the bridge found a counterexample to the obligation "
    "while assuming exactly those two guarantees over free vectors. That pair does not entail the "
    "returned expression. Neither the expression nor the original target is refuted by this result."
)
PLAN_REQUEST_MISMATCH = (
    "The saved generated-plan request is not the one this job's accepted expression and fixed "
    "partition imply"
)
GENERATED_UNSUPPORTED_NOTE = (
    "The returned expression is not representable in the declared bridge vocabulary, so no local "
    "guarantee was asked for and the plan stage never opened. The expression is unresolved on that "
    "basis, never refuted, and nothing was assumed."
)
PLAN_REFUSED_NOTE = (
    "The batch did not provide exactly the declared roles over their declared names, so it was "
    "refused in full before any native phase. Nothing was assumed and nothing is refuted."
)
PLAN_EMPTY_NOTE = (
    "The batch offered no local guarantee, which is a legitimate answer. No native phase ran, "
    "nothing was assumed, and the returned expression stays unresolved rather than refuted."
)
PLAN_PHASE_COUNTS = (
    "Native phases actually run by this job, each gated and budgeted: initial P, the SST step, the "
    "direct attempt unless this is the forced control, the two generated local guarantees, the "
    "fixed alignment obligation, the bridge, and the conditional original target only under a "
    "complete certificate. That is at most eight successful phases in the default mode and at most "
    "seven under the forced control; an explicitly enabled global fallback adds one further "
    "attempt, and any phase that does not close ends the sequence."
)
GENERATED_INTERACTIONS = {
    "modular": "generated_plan_decomposition", "fallback": "none_global_fallback",
    "direct": "none_direct_global_proof",
}
FALLBACK_OUTCOMES = {
    "certified": "global_proof_of_the_returned_expression",
    "refuted": "initialized_counterexample_the_returned_expression_is_false",
    "pending": "timeout_error_or_unknown_unresolved",
}


@dataclass(frozen=True)
class Selection:
    """The exact texts one job uses, each in its own slot, never substituted.

    ``h`` is the returned expression. ``g_b`` and ``g_c`` are present only in the
    generated-plan mode, where they are the two admitted local guarantees in
    their recorded role order.
    """

    h: Optional[str] = None
    g_b: Optional[str] = None
    g_c: Optional[str] = None

    @property
    def generated(self):
        return bool(self.g_b) and bool(self.g_c)


def selection_of(value):
    """Read a phase argument as a selection: bare text is the returned H."""
    if isinstance(value, Selection) or value is None:
        return value if value is not None else Selection()
    return Selection(h=value)


def specs_for(selection):
    """The phase specs of one job: the fixed partition, with the generated local
    guarantees substituted into their own two slots once a plan is admitted.

    The tops, targets, alignment obligation and bridge goal are the reviewed
    ones in every mode. Only the two provider assertions and the bridge's two
    imports differ, and they are the admitted texts verbatim.
    """
    selection = selection_of(selection)
    if not selection.generated:
        return SPECS
    specs = dict(SPECS)
    for role_id, phase, top, _ in PLAN_ROLES:
        guarantee = selection.g_b if phase == "provider_b" else selection.g_c
        specs[phase] = (top, SPECS[phase][1], guarantee, ())
    bridge_top, bridge_target, bridge_assertion, _ = SPECS["bridge"]
    specs["bridge"] = (bridge_top, bridge_target, bridge_assertion,
                       (selection.g_b, selection.g_c))
    return specs


def selected_text(name, expression):
    """Resolve one SELECTED placeholder to the model's own text, verbatim.

    Each placeholder slot resolves on its own: an assumption slot must never
    borrow the assertion slot's value, which is empty wherever the original
    target is already embedded in the RTL.
    """
    if not isinstance(expression, str) or not expression.strip():
        raise ValueError(f"Phase {name} requires the selected candidate expression")
    return expression


def expression_for(name, expression):
    """Return the asserted text for one phase, substituting the model's own text."""
    selection = selection_of(expression)
    assertion = specs_for(selection)[name][2]
    if assertion == SELECTED:
        return selected_text(name, selection.h)
    return assertion


def assumptions_for(name, expression):
    selection = selection_of(expression)
    return tuple(
        selected_text(name, selection.h) if item == SELECTED else item
        for item in specs_for(selection)[name][3]
    )


def declared_interface(names, top):
    """One declared 24-bit local interface, validated by the shared vector reader.

    This reuses the audited transport vocabulary rather than inventing a second
    one. It admits only plain top-level names of that interface, which is also
    what makes a locally proved guarantee assumable over the bridge's free
    vectors of the same names.
    """
    return generation.vector_interface({
        "namespace": generation.VECTOR_NAMESPACE,
        "elaborated_group_top": top, "cut_host_top": TOP,
        "signals": [
            {"name": name, "width": VECTOR_WIDTH, "signedness": "unsigned",
             "kind": "declared_module_vector", "cut_boundary_net": name}
            for name in names
        ],
    })


def referenced_names(expression, interface):
    """The declared names one expression actually references, by tokenization.

    A role is checked against what the expression says, never against returned
    metadata, and anything outside the declared interface raises.
    """
    tokens = generation.vector_tokens(expression, interface)
    return tuple(sorted({token for token in tokens if token in interface.names}))


def representable_in_bridge(expression):
    """Can the declared bridge carry this exact expression as its assertion?"""
    try:
        return bool(referenced_names(expression, declared_interface(BRIDGE_NAMES, BRIDGE_TOP)))
    except (ValueError, TypeError):
        return False


def admit_plan(candidates):
    """Map one returned batch onto the two declared roles, by declared id.

    The role comes from the id the request asked for, not from a guess about
    which signals an expression uses; the expression is then tokenized against
    that role's own declared names. A batch that omits, repeats or adds a role
    is refused in full, before any native phase.
    """
    if not candidates:
        raise ValueError("The batch offered no local guarantee")
    seen = {}
    for candidate in candidates:
        if candidate.id in seen:
            raise ValueError(f"Duplicate local guarantee id {candidate.id}")
        seen[candidate.id] = candidate
    expected = {role_id for role_id, _, _, _ in PLAN_ROLES}
    if set(seen) != expected:
        raise ValueError(
            "A plan batch needs exactly the declared role ids " + ", ".join(sorted(expected))
        )
    admitted = {}
    for role_id, phase, top, names in PLAN_ROLES:
        candidate = seen[role_id]
        used = referenced_names(candidate.expression, declared_interface(names, top))
        if not used:
            raise ValueError(f"{role_id} references none of its declared names")
        admitted[phase] = candidate
    return admitted


def plan_selection(expression, admitted):
    """Bind the returned expression and the two admitted guarantees in role order."""
    return Selection(
        h=expression, g_b=admitted["provider_b"].expression,
        g_c=admitted["provider_c"].expression,
    )


def generated_plan_template():
    """The job record of the same fixed plan with its two guarantee slots open.

    The hand-authored guarantees are not this job's plan, so they are not
    recorded as if they were, and the honest list of what is excluded no longer
    claims that nothing was generated.
    """
    asked = "asked for in this job's second request and proved alone in its own top before any use"
    return {
        **FIXED_PLAN,
        "kind": "fixed_partition_with_generated_local_guarantees",
        "provider_b": {"top": SPECS["provider_b"][0], "guarantee": asked},
        "provider_c": {"top": SPECS["provider_c"][0], "guarantee": asked},
        "bridge": {"top": BRIDGE_TOP, "imports": asked,
                   "concludes": "the returned expression, asserted literally"},
        "generated": "the two local guarantees are generated in this job; the partition, the "
                     "local tops, the projection record and the alignment obligation are the "
                     "reviewed ones and are not generated",
        "eligibility": "offered when the returned expression is representable in the declared "
                       "bridge vocabulary; no formula is recognised and nothing is rewritten",
        "not_included": [
            "no general or arbitrary decomposition search", "no automatic formula rewrite",
            "no alias synthesis", "no seed bank",
            "no refinement round, no third guarantee and no nested helper",
        ],
    }


def plan_partition():
    """The fixed, reviewed partition this request asks local guarantees for."""
    return {
        "kind": "fixed_reviewed_partition_with_generated_local_guarantees",
        "authored": "The partition, the local tops, the projection record and the alignment "
                    "obligation were fixed and reviewed before this request and are not open to "
                    "choice here. Only the two local guarantees are asked for.",
        "roles": [
            {
                "id": role_id, "local_top": top,
                "declared_names": [
                    {"name": name, "width": VECTOR_WIDTH, "signedness": "unsigned"}
                    for name in names
                ],
                "query": "this expression is asserted in this top, with nothing assumed, under "
                         "the same clock and reset as the original target",
            }
            for role_id, _, top, names in PLAN_ROLES
        ],
        "bridge": {
            "top": BRIDGE_TOP,
            "declared_names": [
                {"name": name, "width": VECTOR_WIDTH, "signedness": "unsigned"}
                for name in BRIDGE_NAMES
            ],
            "inputs": "every declared name is a free vector with no sequential behaviour",
            "reset": BRIDGE_RESET,
            "goal": "assuming both returned expressions, the quoted obligation is asserted on the "
                    "same sample: a per-sample implication over free vectors",
        },
        "alignment": {
            "top": TOP,
            "status": "a fixed reviewed obligation, proved as its own phase in this job and not "
                      "part of this request",
        },
        "not_included": [
            "no third guarantee and no nested helper", "no refinement round",
            "no change to the partition, the tops, the original target or the environment",
            "no search over cuts or decompositions",
        ],
    }


def interaction_label(route, forced):
    """Name the observed interaction, keeping a forced control clearly separate."""
    if forced:
        return FORCED_INTERACTIONS.get(route, "none_forced_modular_unestablished")
    return NORMAL_INTERACTIONS.get(route, "none_helper_unestablished")


def generated_interaction(route, forced):
    """Label a generated-plan interaction, never reusing the fixed-plan label."""
    label = GENERATED_INTERACTIONS.get(route)
    if label is None:
        return "none_generated_plan_unestablished"
    if label == "generated_plan_decomposition" and forced:
        return "forced_generated_plan_decomposition"
    return label


def plan_outcome(decision):
    """Name what one generated-plan attempt established, and nothing further."""
    if decision.route == "modular" and decision.certified:
        return "obligation_proved_from_generated_guarantees"
    if decision.route == "fallback":
        return "global_fallback_" + FALLBACK_OUTCOMES.get(decision.helper_status, "unresolved")
    if decision.route in ("provider_b_refuted", "provider_c_refuted"):
        return "local_guarantee_refuted_obligation_untouched"
    if decision.route == "alignment_refuted":
        return "fixed_alignment_obligation_refuted"
    if decision.route == "bridge_refuted":
        return "guarantee_pair_insufficient_for_the_obligation"
    return "unresolved_no_phase_closed"


def generated_policy(forced, fallback):
    """The stated policy of one generated-mode request, built from what it does.

    With the opt-in global attempt enabled, "checked only through the local
    route" is false, so that clause is replaced rather than left standing beside
    a contradicting one.
    """
    policy = dict(FORCED_GENERATED_CANDIDATE_POLICY if forced else GENERATED_CANDIDATE_POLICY)
    if fallback:
        policy["independent_proof"] = (
            GENERATED_FORCED_FALLBACK_PROOF if forced else GENERATED_FALLBACK_PROOF
        )
        if forced:
            policy["unsupported_expression"] = (
                "an expression the declared local checking step cannot carry is not false on that "
                "basis; it may still be attempted once, unchanged, as a separately labelled "
                "global attempt"
            )
        policy["global_fallback"] = GENERATED_GLOBAL_FALLBACK_POLICY
    return policy


def job_mode(forced, fallback=False, generated=False):
    """The diagnostic mode metadata the request, state and summary all repeat.

    Skipping the direct-first attempt, allowing a later separately labelled
    global attempt, and asking for the local guarantees instead of using the
    hand-authored ones are three different decisions, so each is reported on its
    own rather than folded into one mode word.
    """
    return {
        "mode": FORCED_MODE if forced else MODE,
        "diagnostic_control": bool(forced),
        "direct_connected_attempt": not forced,
        "global_fallback_allowed": bool(fallback),
        "generated_local_guarantees": bool(generated),
        "forced_timeout": False,
        "note": (FORCED_MODE_NOTE if forced else NORMAL_MODE_NOTE)
        + (" " + FALLBACK_MODE_NOTE if fallback else "")
        + (" " + GENERATED_MODE_NOTE if generated else ""),
    }


def modular_support(expression, allowed=True):
    if not allowed:
        return "modular_route_disabled"
    if isinstance(expression, str) and matches_template(expression):
        return "reviewed_gray_encoding_template"
    return "unsupported_modular"


def naming_metadata():
    """Pin the helper-naming module actually used to build the request."""
    module = Path(helper_flow.__file__).resolve()
    rules = json_bytes({
        "naming_rule": helper_flow.NAMING_RULE,
        "property_namespace": helper_flow.PROPERTY_NAMESPACE_NOTE,
        "trace_names": helper_flow.TRACE_NAMESPACE_NOTE,
        "mapping_note": helper_flow.MAPPING_NOTE,
        "validation": helper_flow.VALIDATION_NOTE,
    })
    return {
        "module": "civ.helper_flow", "path": str(module),
        "module_sha256": digest(module.read_bytes()), "rule_sha256": digest(rules),
    }


def support_pins(workspace, job):
    support = (
        workspace / "cadencerc", m2_counter.REPO / "support" / "civ.tcl",
        Path(runner.__file__), Path(gate.__file__), Path(generation.__file__),
        Path(facts.__file__), Path(modular_helpers.__file__), Path(helper_flow.__file__),
        Path(m2_counter.__file__), Path(__file__),
        job / "design.sv", job / "phase.tcl", job / "prompt.md",
    )
    return pin_files(support)


@dataclass(frozen=True)
class GeneratedPlan:
    """The role-labelled local guarantees one modular route was closed with.

    Both texts, both digests, the role each one was proved in, and the exact
    bytes of the request and response they came from are bound here, so the
    certificate cannot be read without them.
    """

    provider_b_id: str
    provider_b_expression: str
    provider_b_sha256: str
    provider_c_id: str
    provider_c_expression: str
    provider_c_sha256: str
    plan_request_sha256: str
    plan_response_sha256: str
    kind: str = GENERATED_SUPPORT


def generated_plan_record(admitted, plan_request_sha256, plan_response_sha256):
    guarantee_b, guarantee_c = admitted["provider_b"], admitted["provider_c"]
    return GeneratedPlan(
        guarantee_b.id, guarantee_b.expression,
        digest(guarantee_b.expression.encode("utf-8")),
        guarantee_c.id, guarantee_c.expression,
        digest(guarantee_c.expression.encode("utf-8")),
        plan_request_sha256, plan_response_sha256,
    )


@dataclass(frozen=True)
class SharedCertificate:
    """Derived support for the returned expression, bound to that exact text."""

    base: m2_counter.HelperCertificate
    selected_expression: str
    expression_sha256: str
    modular_support: str
    adapter: str = ADAPTER
    plan: Optional[GeneratedPlan] = None


def certify(decision, phases, case_hash, request_hash, response_hash, candidate, plan=None):
    """Reuse the reviewed structural gate, then bind the selected expression.

    Exactly one licence may stand behind a modular route: either the reviewed
    hand-authored plan, which covers only the reviewed encoding, or a generated
    plan whose two guarantees were proved alone in this job. A generated plan is
    never recorded beside any other route.
    """
    base = m2_counter.certify(
        decision, phases, case_hash, request_hash, response_hash, candidate.id,
    )
    if base is None:
        return None
    if plan is not None and decision.route != "modular":
        # A global or direct proof is its own licence and carries no plan.
        return None
    if decision.route == "modular" and plan is None and not matches_template(candidate.expression):
        # The reviewed bridge argument covers only the reviewed encoding.
        return None
    return SharedCertificate(
        base, candidate.expression, digest(candidate.expression.encode("utf-8")),
        GENERATED_SUPPORT if plan is not None else modular_support(candidate.expression),
        plan=plan,
    )


def script_text(phase, expression):
    """Build one launcher for the unchanged, pinned m2_counter phase.tcl."""
    assertion = expression_for(phase.name, expression)
    assumptions = assumptions_for(phase.name, expression)
    values = {
        "phase": phase.name, "top": phase.top, "target": phase.context.target,
        "budget": f"{phase.budget_seconds}s",
        "context_key": digest(json_bytes(asdict(phase.context))), "assertion": assertion,
    }
    lines = [f"set {key} {runner.tcl_string(value)}" for key, value in values.items()]
    lines.append("set assumptions [list " + " ".join(map(runner.tcl_string, assumptions)) + "]")
    lines.append(
        "source [file join [file dirname [file normalize [info script]]] phase.tcl]"
    )
    return ("\n".join(lines) + "\n").encode("utf-8"), values["context_key"]


def native_errors(result, phase, script, script_sha256, context_key, kind):
    """Classify one native run. A zero exit status is not a proof."""
    errors = list(result.get("artifact_errors", ()))
    version = None
    marker = {
        "event": "m2_phase", "phase": phase.name, "context": context_key,
        "target": phase.context.target,
    }
    events = [event for event in result.get("events", ()) if isinstance(event, dict)]
    properties = [
        event for event in events
        if event.get("event") == "property" and event.get("property") == phase.context.target
        and event.get("query_kind") == kind
    ]
    if result.get("outcome") == "completed":
        try:
            path = Path(result["run_dir"])
            manifest = json.loads((path / "manifest.json").read_bytes())
            if (
                manifest["script"] != str(Path(script).resolve())
                or manifest["script_sha256"] != script_sha256
                or digest(Path(script).read_bytes()) != script_sha256
            ):
                errors.append("Script identity mismatch")
            report = json.loads((path / "m2-counter-report.json").read_bytes())
            version = report["version"]
            if not isinstance(version, str) or not version:
                raise ValueError("Missing Jasper version")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            errors.append(str(exc))
            version = None
        if (
            result.get("returncode") != 0 or result.get("error")
            or sum(event == marker for event in events) != 1
            or any(event.get("event") == "tool_error" for event in events)
            or len(properties) != 1 or properties[0].get("helper") != "0"
            or properties[0].get("target_bound") != "0"
        ):
            errors.append("Native query evidence did not match the requested phase")
        elif properties[0].get("status") == "cex" and not properties[0].get("trace_id"):
            errors.append("Native CEX has no trace identity")
    return errors, properties, version


def record_fallback(final, decision):
    """Record whether the opt-in global attempt ran, and what it left behind.

    An enabled attempt that ends unknown is still reported as having run: the
    route label may keep naming the local step that did not close, which is not
    a statement about the global attempt.
    """
    attempted = [attempt for attempt in decision.attempts if attempt.phase.name == "fallback"]
    final["global_fallback_attempted"] = bool(attempted)
    if not attempted:
        return
    final["global_fallback_run"] = attempted[-1].evidence.run_id
    final["global_fallback_outcome"] = (
        FALLBACK_OUTCOMES.get(decision.helper_status, "unresolved")
        if decision.route == "fallback" else FALLBACK_OUTCOMES["pending"]
    )


def attempt_records(attempts):
    """Report every native attempt a route made, with its own run identity."""
    return [
        {"phase": attempt.phase.name, "verdict": attempt.verdict.value,
         "run_id": attempt.evidence.run_id, "status": attempt.evidence.status,
         "raw_reason": attempt.evidence.raw_reason,
         "artifact_errors": list(attempt.evidence.artifact_errors)}
        for attempt in attempts
    ]


def cex_trace(result, phase):
    """Report the trace identity of the one gated counterexample event, or nothing.

    The native gate already refuses a counterexample without trace identity, so
    this only copies what the tool reported. Absent evidence stays absent.
    """
    events = [
        event for event in result.get("events", ()) if isinstance(event, dict)
        and event.get("event") == "property" and event.get("property") == phase.context.target
        and event.get("query_kind") == "initialized" and event.get("status") == "cex"
    ]
    if len(events) != 1 or not events[0].get("trace_id"):
        return None
    return {key: events[0].get(key) for key in ("trace_id", "trace_length")}


class SharedGrayCase:
    """One durable job on the shared Gray case, bound to one exported request."""

    # Opt-in accounting only. Class defaults, so a job opened without them - or
    # built by a test harness - behaves exactly as it always did.
    recorder = None
    task_factory = None
    entry_point = None

    def __init__(self, job, recorder=None, task_factory=None):
        self.recorder = recorder
        self.task_factory = task_factory
        self.job = Path(job).resolve()
        self.workspace = runner.find_workspace(self.job / "design.sv")
        self.config_path = self.job / "context.json"
        self.config_bytes = self.config_path.read_bytes()
        self.config = json.loads(self.config_bytes)
        self.case_hash = digest(self.config_bytes)
        self.version = None
        if self.config.get("adapter") != ADAPTER or self.config.get("mode") != MODE:
            raise ValueError("This job was not created by the normal shared-Gray M2 adapter")
        if not self.consistent_mode():
            raise ValueError("This job carries inconsistent diagnostic mode metadata")
        self.verify()

    def consistent_mode(self):
        """Refuse contradictory or malformed diagnostic metadata before any phase.

        A forced control needs the modular route, never forces a timeout, and
        must carry the same label and mode record the request, state and summary
        report. The generated-plan mode needs the modular route too, since that
        is the only route its guarantees can be used on. `job_mode` and
        `generated_plan` are validated whenever they are present; a historical
        normal job that predates either field is still accepted.
        """
        forced = self.config.get("forced_modular")
        allowed = self.config.get("allow_modular_route")
        fallback = self.config.get("allow_global_fallback")
        if not (isinstance(forced, bool) and isinstance(allowed, bool)
                and isinstance(fallback, bool)):
            return False
        if self.config.get("forced_timeout") is not False:
            return False
        if forced and not allowed:
            return False
        if self.config.get("diagnostic_control") != (FORCED_MODE if forced else None):
            return False
        # Key presence, not truthiness: an absent field is a historical job, an
        # explicit null is a malformed record.
        generated = False
        if "generated_plan" in self.config:
            generated = self.config["generated_plan"]
            if not isinstance(generated, bool) or (generated and not allowed):
                return False
        if "job_mode" in self.config:
            return self.config["job_mode"] == job_mode(forced, fallback, generated)
        return not generated

    def consistent_state_mode(self, state):
        """The saved start state must carry this job's own mode metadata.

        Every mode field the state does carry is compared on its own, and a
        present mode flag that is not a boolean - including an explicit null -
        is refused rather than coerced. Only an absent field is treated as a
        start record written before that field existed, which still resumes.
        """
        if not isinstance(state, dict):
            return False
        if "forced_modular" in state and not isinstance(state["forced_modular"], bool):
            return False
        if bool(state.get("forced_modular")) != self.forced:
            return False
        if "forced_timeout" in state and state["forced_timeout"] is not False:
            return False
        if (
            "diagnostic_control" in state
            and state["diagnostic_control"] != self.config.get("diagnostic_control")
        ):
            return False
        if "generated_plan" in state and not isinstance(state["generated_plan"], bool):
            return False
        if bool(state.get("generated_plan")) != self.generated:
            return False
        return "job_mode" not in state or state["job_mode"] == self.expected_job_mode()

    def expected_job_mode(self):
        """This job's own mode record: the pinned one, or the value it implies."""
        return self.config.get("job_mode") or job_mode(
            self.forced, self.fallback, self.generated,
        )

    @property
    def forced(self):
        return bool(self.config.get("forced_modular"))

    @property
    def fallback(self):
        return bool(self.config.get("allow_global_fallback"))

    @property
    def generated(self):
        return bool(self.config.get("generated_plan"))

    @classmethod
    def create(cls, job, *, allow_fallback=False, allow_modular=True, force_modular=False,
               generated_plan=False, recorder=None, task_factory=None):
        if force_modular and not allow_modular:
            raise ValueError(
                "The forced-modular control needs the modular route: --force-modular and "
                "--no-modular are contradictory"
            )
        if generated_plan and not allow_modular:
            raise ValueError(
                "Generated local guarantees are only usable on the modular route: "
                "--generated-plan and --no-modular are contradictory"
            )
        files = {name: (FIXTURE / name).read_bytes() for name in SOURCE_PINS}
        if {name: digest(data) for name, data in files.items()} != SOURCE_PINS:
            raise ValueError("Counter RTL or loader differs from the reviewed template")
        workspace = runner.find_workspace(FIXTURE / "phase.tcl")
        if runner.find_workspace(job / "design.sv") != workspace:
            raise ValueError("Place the job beneath the same shared Jasper workspace as the fixture")
        job.mkdir(parents=True, exist_ok=False)
        for name, data in files.items():
            (job / name).write_bytes(data)
        (job / "prompt.md").write_bytes(PROMPT.read_bytes())
        config = {
            "schema_version": 1, "adapter": ADAPTER, "mode": MODE,
            "job": str(job.resolve()), "workspace": str(workspace),
            "allow_global_fallback": bool(allow_fallback),
            "allow_modular_route": bool(allow_modular),
            # A forced control never forces a timeout and never skips initial P.
            "forced_modular": bool(force_modular), "forced_timeout": False,
            "diagnostic_control": FORCED_MODE if force_modular else None,
            "generated_plan": bool(generated_plan),
            "job_mode": job_mode(
                bool(force_modular), bool(allow_fallback), bool(generated_plan),
            ),
            "rtl_sha256": SOURCE_PINS["design.sv"], "loader_sha256": SOURCE_PINS["phase.tcl"],
            "original_roster": [P], "original_expression": TARGET_EXPRESSION,
            "elaborated_top": TOP, "clock": CLOCK, "reset": RESET,
            "environment": {
                "inputs": "free step; original clk and rst",
                "added_assumptions": [],
                "shadow": "passive observer s; no fanout into the providers, bad or P",
            },
            "settings": {"engine_mode": "auto", "engine_jobs": ENGINE_JOBS,
                         "watchdog_seconds": WATCHDOG_SECONDS,
                         "max_candidates": MAX_CANDIDATES, "max_response_batches": 1},
            "budgets": dict(BUDGETS), "budget_scope": BUDGET_SCOPE,
            "fixed_plan": generated_plan_template() if generated_plan else FIXED_PLAN,
            "naming_metadata": naming_metadata(),
            "support_pins": support_pins(workspace, job),
            "call_accounting": CALL_ACCOUNTING,
        }
        (job / "context.json").write_bytes(json_bytes(config))
        return cls(job, recorder=recorder, task_factory=task_factory)

    def verify(self):
        if (
            self.config.get("job") != str(self.job)
            or self.config.get("workspace") != str(self.workspace)
            or self.config_path.read_bytes() != self.config_bytes
            or any(digest((self.job / name).read_bytes()) != expected
                   for name, expected in SOURCE_PINS.items())
        ):
            raise ValueError("Shared Gray proof context changed")
        if support_pins(self.workspace, self.job) != self.config["support_pins"]:
            raise ValueError("Active checkout or pinned proof support changed")
        if self.config["naming_metadata"] != naming_metadata():
            raise ValueError("Helper naming metadata changed after the request was pinned")

    def context(self, name, expression=None):
        top, target, _, _ = specs_for(expression)[name]
        assertion = expression_for(name, expression)
        environment = {
            "inputs": "free vectors" if top == BRIDGE_TOP else "free step, original clk/rst",
            "assumptions": assumptions_for(name, expression),
        }
        return ProofContext(
            f"sha256:{SOURCE_PINS['design.sv']}:{top}",
            json.dumps(environment, sort_keys=True),
            BRIDGE_RESET if top == BRIDGE_TOP else RESET,
            f"{self.case_hash}:{CLOCK}:{digest(assertion.encode('utf-8')) if assertion else P}",
            target,
        )

    def phases(self, expression=None):
        specs = specs_for(expression)
        names = specs if expression is not None else ("initial_p", "sst_p")
        return {
            name: Phase(name, self.context(name, expression), specs[name][0], BUDGETS[name])
            for name in names
        }

    def task_metadata(self, phase, selection, script_sha256, context_key):
        """Build and validate this call's metadata before any native launch.

        The factory belongs to the controller that owns the semantics, so this
        adapter declares none of them. Without an enabled recorder nothing here
        runs at all.
        """
        if self.recorder is None or not self.recorder.enabled:
            return None
        if self.task_factory is None:
            raise ValueError("Accounting needs a task metadata factory for this job")
        meta = self.task_factory(
            phase=phase.name, selection=selection, script_sha256=script_sha256,
            context={
                "target": phase.context.target, "top": phase.top,
                "prove_budget_seconds": phase.budget_seconds,
                "job_limit_requested": ENGINE_JOBS, "watchdog_seconds": WATCHDOG_SECONDS,
                "case_sha256": self.case_hash, "context_sha256": context_key,
                "entry_point": self.entry_point,
                "generated_plan": self.generated, "forced_modular": self.forced,
                "global_fallback_allowed": self.fallback,
            },
        )
        if not isinstance(meta, accounting.TaskMeta) or meta.backend != "jasper":
            raise ValueError("A task metadata factory must return a Jasper TaskMeta")
        return meta

    def launch(self, phase, expression=None, certificate=None):
        self.verify()
        if self.phases(expression).get(phase.name) != phase:
            raise ValueError("Requested proof phase differs from the pinned shared Gray case")
        if phase.name == "original_conditional" and not self.certificate_valid(certificate, expression):
            raise ValueError("Conditional P requires an exact, closed certificate for this expression")
        script_bytes, context_key = script_text(phase, expression)
        script = self.job / f"{phase.name}.tcl"
        with script.open("xb") as out:
            out.write(script_bytes)
        script_sha = digest(script_bytes)
        if digest(script.read_bytes()) != script_sha:
            raise ValueError("Generated proof script changed")
        selection = selection_of(expression)
        # Refused before the launch when the declared metadata is impossible.
        meta = self.task_metadata(phase, selection, script_sha, context_key)
        # The same call, the same values and the same defaults in both modes:
        # no queue timeout is passed, so the runner's own default applies.
        arguments = {
            "script": script, "label": f"shared-gray-m2-{phase.name}",
            "timeout": WATCHDOG_SECONDS, "jobs": ENGINE_JOBS,
            "workspace_root": self.workspace,
        }
        if meta is None:
            result = runner.run(**arguments)
        else:
            result, _ = accounting.record_native(
                self.recorder, runner.run, meta, **arguments)
        self.verify()
        kind = "sst" if phase.name == "sst_p" else "initialized"
        errors, properties, version = native_errors(
            result, phase, script, script_sha, context_key, kind,
        )
        if version is not None:
            if self.version is not None and version != self.version:
                errors.append("Jasper version changed across phases")
            else:
                self.version = version
        checked = dict(result, artifact_errors=errors,
                       events=properties if len(properties) == 1 else [])
        attempt = Attempt(phase, ProofEvidence.from_run(checked, phase.context, query_kind=kind), version)
        (self.job / f"{phase.name}.json").write_bytes(json_bytes({
            "adapter": ADAPTER, "attempt": asdict(attempt), "run_dir": result.get("run_dir"),
            "script_sha256": script_sha, "context_sha256": context_key,
            "selected_expression": selection.h if phase.name in DYNAMIC_PHASES else None,
            "required_certificate_sha256":
                digest(json_bytes(asdict(certificate))) if certificate else None,
            # Only a generated plan adds its own two texts to the phase record.
            **({"generated_guarantees": [selection.g_b, selection.g_c]}
               if selection.generated else {}),
        }))
        return attempt, dict(result, artifact_errors=errors)

    def start(self):
        self.entry_point = "start"
        with lock_job(self.job):
            phases = self.phases()
            initial, _ = self.launch(phases["initial_p"])
            state = {
                "adapter": ADAPTER, "mode": MODE, "case_sha256": self.case_hash,
                "forced_modular": self.forced, "forced_timeout": False,
                "diagnostic_control": self.config.get("diagnostic_control"),
                "generated_plan": self.generated,
                "job_mode": self.expected_job_mode(),
                "allow_global_fallback": self.config["allow_global_fallback"],
                "allow_modular_route": self.config["allow_modular_route"],
                "initial_verdict": initial.verdict.value,
                "initial_run": initial.evidence.run_id,
                "initial_original_status": INITIAL_LABELS.get(
                    initial.verdict.value, "unclassified_initial_result"),
                "budget_scope": BUDGET_SCOPE,
            }
            # A forced control never skips, shortens or fabricates initial P: a
            # proved or refuted original finishes here with no candidate request.
            if initial.verdict is FactStatus.REJECTED:
                state["status"] = "original_refuted"
                state["m2_interaction"] = "none_original_refuted_without_a_helper"
            elif initial.verdict is FactStatus.CONDITIONAL:
                state["status"] = "original_proved"
                state["m2_interaction"] = "none_original_proved_without_a_helper"
            else:
                state["status"] = self.prepare_request(state)
            state["jasper_version"] = self.version
            (self.job / "start.json").write_bytes(json_bytes(state))
            return state

    def request_wording(self):
        """The task note and stated policy of this job's own first request.

        Each mode says what this job actually does. The forced control cannot
        keep the normal promise of a direct connected proof first; with the
        opt-in fallback enabled, "checked only by the pinned route" is false as
        well; and in the generated-plan mode the route's parts are fixed but its
        local properties are asked for, which the wording states rather than
        hides. The default mode keeps its exact bytes.
        """
        if self.generated:
            note = FORCED_GENERATED_INSTRUCTION_NOTE if self.forced else GENERATED_INSTRUCTION_NOTE
            return (
                note + (GENERATED_FALLBACK_NOTE if self.fallback else ""),
                generated_policy(self.forced, self.fallback),
            )
        if self.forced:
            return (
                FORCED_INSTRUCTION_NOTE + (FORCED_FALLBACK_NOTE if self.fallback else ""),
                FORCED_FALLBACK_CANDIDATE_POLICY if self.fallback else FORCED_CANDIDATE_POLICY,
            )
        return INSTRUCTION_NOTE, CANDIDATE_POLICY

    def prepare_request(self, state):
        _, result = self.launch(self.phases()["sst_p"])
        if (
            result.get("outcome") != "completed" or result.get("sources_changed")
            or result.get("artifact_errors") or result.get("retained_slot") is not None
        ):
            return "sst_unavailable"
        events = [event for event in result.get("events", ()) if isinstance(event, dict)]
        traces = [event for event in events if event.get("event") == "m2_trace"]
        targets = [event for event in events if event.get("query_kind") == "sst"
                   and event.get("property") == P and event.get("sst") == "1"]
        if len(traces) != 1 or len(targets) != 1:
            return "sst_unavailable"
        trace = traces[0]
        if (
            trace.get("tag") != "SST" or trace.get("target") != P
            or trace.get("waveform") != "m2-sst.vcd"
            or trace.get("trace_id") not in targets[0].get("trace_id", "").split()
        ):
            return "sst_unavailable"
        with (Path(result["run_dir"]) / trace["waveform"]).open("rb") as stream:
            wave = stream.read(MAX_TRACE + 1)
        if not wave or len(wave) > MAX_TRACE:
            state["trace_issue"] = {
                "kind": "waveform_too_large" if wave else "empty_waveform",
                "limit_bytes": MAX_TRACE,
            }
            return "sst_unavailable"
        trace_text = wave.decode("utf-8")
        # Only a real usable SST after a pending P reaches this point.
        forced = self.forced
        note, policy = self.request_wording()
        package = GenerationRequest.create(
            instructions=(self.job / "prompt.md").read_text(encoding="utf-8") + note,
            context={
                "sources": {"design.sv": (self.job / "design.sv").read_text(encoding="utf-8")},
                "target": {"native": P, "expression": TARGET_EXPRESSION, "top": TOP,
                           "roster": [P], "kind": "original_embedded_assertion"},
                "environment": self.config["environment"],
                "clock": CLOCK, "reset": RESET,
                "trace": {**trace, "run_id": result["run_id"], "kind": "sst_induction_gap",
                          "vcd": trace_text, "vcd_sha256": digest(wave)},
                "signal_naming": signal_naming(TOP, P, trace_text),
                "naming_metadata": self.config["naming_metadata"],
                "candidate_policy": policy,
                # The default request keeps its exact fields; only a job that
                # departs from it adds the mode metadata explaining its own task.
                **({"job_mode": self.expected_job_mode()}
                   if forced or self.generated else {}),
                "case_sha256": self.case_hash,
            },
            max_candidates=MAX_CANDIDATES,
            task=generation.HELPER_CANDIDATES,
        )
        self.verify()
        (self.job / "request.json").write_bytes(package.payload)
        state.update(request_path=str(self.job / "request.json"),
                     request_sha256=digest(package.payload))
        return "awaiting_response"

    def saved_request(self, request_sha256, name="request.json", budget=MAX_CANDIDATES):
        payload = (self.job / name).read_bytes()
        record = json.loads(payload)
        if (
            digest(payload) != request_sha256
            or record.get("task") != generation.HELPER_CANDIDATES
            or record.get("max_candidates") != budget
            or record.get("context", {}).get("case_sha256") != self.case_hash
        ):
            raise ValueError("Response must bind to the exact saved shared Gray request")
        return GenerationRequest(payload, budget, generation.HELPER_CANDIDATES)

    def accepted_batch(self, request_sha256, name="request.json", accepted="response-accepted",
                       budget=MAX_CANDIDATES):
        """Re-read one accepted batch from the exact bytes this job retained."""
        request = self.saved_request(request_sha256, name, budget)
        response = (self.job / accepted / "generation" / "response.raw").read_bytes()
        batch = interpret(request, response, "certificate-check", 0.0)
        if batch.outcome != "generated":
            raise ValueError("The accepted response batch is no longer readable")
        return batch, response

    def plan_request_matches(self, selected, payload):
        """Is this saved plan request the one this job's own accepted H implies?

        The request is recomputed from the accepted first-stage candidate and
        this job's pinned context, then compared byte for byte, so a refreshed
        hash over an edited obligation, role set, partition or policy cannot
        pass: the saved bytes must be the bytes this job would export again.
        """
        try:
            expected = self.plan_request(selected).payload
        except (OSError, ValueError, KeyError, TypeError):
            return False
        return payload == expected

    def plan_matches(self, plan, selection, selected):
        """Re-derive one generated plan from the retained plan request and response.

        Nothing here trusts the recorded texts: the request is recomputed from
        the accepted expression, the batch is read again from the retained bytes
        and re-admitted by role, and only then is the record compared with the
        guarantees these phases actually asserted.
        """
        if not isinstance(plan, GeneratedPlan) or plan.kind != GENERATED_SUPPORT:
            return False
        try:
            payload = (self.job / PLAN_REQUEST).read_bytes()
            batch, response = self.accepted_batch(
                plan.plan_request_sha256, PLAN_REQUEST, PLAN_ACCEPTED, PLAN_CANDIDATES,
            )
            admitted = admit_plan(batch.candidates)
        except (OSError, ValueError):
            return False
        if digest(response) != plan.plan_response_sha256:
            return False
        if not self.plan_request_matches(selected, payload):
            return False
        guarantee_b, guarantee_c = admitted["provider_b"], admitted["provider_c"]
        return (
            generated_plan_record(admitted, plan.plan_request_sha256, plan.plan_response_sha256)
            == plan
            and selection.g_b == guarantee_b.expression
            and selection.g_c == guarantee_c.expression
        )

    def certificate_valid(self, certificate, expression):
        selection = selection_of(expression)
        if (
            not isinstance(certificate, SharedCertificate)
            or certificate.adapter != ADAPTER
            or certificate.selected_expression != selection.h
            or certificate.expression_sha256 != digest(str(selection.h).encode("utf-8"))
            or certificate.base.case_sha256 != self.case_hash
            or certificate.base.jasper_version != self.version
            or certificate.base.helper_context != self.phases(selection)["direct"].context
        ):
            return False
        # A generated modular route carries its plan; no other route or mode may,
        # so an old fixed-plan certificate cannot stand in for a generated one.
        if (certificate.plan is not None) != (
            self.generated and certificate.base.route == "modular"
        ):
            return False
        try:
            batch, response = self.accepted_batch(certificate.base.request_sha256)
        except (OSError, ValueError):
            return False
        if digest(response) != certificate.base.response_sha256 or len(batch.candidates) != 1:
            return False
        candidate = batch.candidates[0]
        if (
            candidate.id != certificate.base.selected_id
            or candidate.expression != certificate.selected_expression
        ):
            return False
        # The plan is checked against the accepted expression it was asked for,
        # not against the text the certificate carries.
        if certificate.plan is not None and not self.plan_matches(
            certificate.plan, selection, candidate,
        ):
            return False
        closed = Decision(certificate.base.route, "certified", certificate.base.dependencies)
        return certify(
            closed, self.phases(selection), self.case_hash,
            certificate.base.request_sha256, certificate.base.response_sha256, candidate,
            plan=certificate.plan,
        ) == certificate

    def resume(self, response, request_sha256, origin):
        self.entry_point = "resume"
        with lock_job(self.job):
            self.verify()
            state = json.loads((self.job / "start.json").read_bytes())
            if state.get("status") != "awaiting_response" or state.get("case_sha256") != self.case_hash \
                    or state.get("request_sha256") != request_sha256:
                raise ValueError("Response must bind to the exact saved shared Gray request")
            if not self.consistent_state_mode(state):
                raise ValueError("The recorded diagnostic mode differs from this job's context")
            request = self.saved_request(request_sha256)
            self.version = state.get("jasper_version")
            if not isinstance(self.version, str) or not self.version:
                raise ValueError("Missing Jasper version in the saved request state")
            try:
                accepted = self.job / "response-accepted"
                accepted.mkdir()
            except FileExistsError as exc:
                raise ValueError("This job already accepted a response batch") from exc
            generated = interpret(request, response, origin, 0.0)
            generated.write_evidence(accepted / "generation")
            final = {
                **state, "status": "finished", "response_origin": origin,
                "response_sha256": digest(response),
                "response_outcome": generated.outcome,
                "candidate_count": len(generated.candidates),
                "model_call_accounting": {
                    "response_batches_accepted": 1,
                    "actual_model_calls": "unknown_on_server_without_local_attestation",
                    "note": CALL_ACCOUNTING,
                },
                "original_status": "proved" if state.get("initial_verdict") == FactStatus.CONDITIONAL.value
                else "pending",
                "integrity_notes": [],
            }
            if generated.outcome != "generated" or len(generated.candidates) != 1:
                final["route"] = "no_valid_candidate"
                final["helper_status"] = "none"
                final["m2_interaction"] = "none_no_candidate"
                final["generation_error"] = generated.error
            else:
                self.route_candidate(final, generated.candidates[0], request_sha256, response)
            self.verify()
            (self.job / "summary.json").write_bytes(json_bytes(final))
            return final

    def route_candidate(self, final, selected, request_sha256, response):
        """Direct literal proof first; the fixed plan only for the reviewed template.

        In the labelled forced control the direct connected attempt is skipped on
        purpose, so an expression the pinned route does not cover resolves to no
        native phase at all unless the explicit global fallback is enabled. The
        opt-in generated-plan mode has its own two-stage route.
        """
        expression = selected.expression
        phases = self.phases(expression)
        allowed = bool(self.config["allow_modular_route"])
        forced = self.forced
        support = modular_support(expression, allowed)
        final.update(
            selected_id=selected.id, selected_expression=expression,
            selected_expression_sha256=digest(expression.encode("utf-8")),
            applied_expression=expression, modular_route_support=support,
            forced_diagnostic=forced, job_mode=self.expected_job_mode(),
        )
        if forced:
            final["diagnostic_control"] = FORCED_MODE
            final["natural_route"] = NATURAL_ROUTE_NOTE
        if self.generated:
            return self.route_generated(final, selected, request_sha256, response, allowed)
        decision = route_helper(
            phases, lambda phase: self.launch(phase, expression)[0],
            representable=support == "reviewed_gray_encoding_template",
            force_modular=forced, allow_fallback=bool(self.config["allow_global_fallback"]),
        )
        final["decision_route"] = decision.route
        final["route"] = "unsupported_modular" if decision.route == "unrepresentable" else decision.route
        final["helper_status"] = decision.helper_status
        final["attempts"] = attempt_records(decision.attempts)
        final["helper_refuted_does_not_refute_original"] = decision.helper_status == "refuted"
        final["m2_interaction"] = interaction_label(decision.route, forced)
        if forced and decision.helper_status == "pending":
            # Nothing is established either way, whether or not a phase ran.
            final["forced_unresolved"] = (
                FORCED_UNRESOLVED_NOTE if not decision.attempts
                else FORCED_UNRESOLVED_AFTER_ATTEMPT_NOTE
            )
        self.close_with_certificate(
            final, decision, phases, expression, selected, request_sha256, digest(response),
        )

    def close_with_certificate(self, final, decision, phases, expression, selected,
                               request_sha256, response_sha256, plan=None):
        """Bind the certificate for one closed route, then query the original.

        Nothing is assumed without the complete record this builds, and the
        conditional query refuses any certificate it cannot re-derive.
        """
        certificate = certify(
            decision, phases, self.case_hash, request_sha256, response_sha256, selected,
            plan=plan,
        )
        if certificate is None:
            return
        self.verify()
        path = self.job / "helper-certificate.json"
        path.write_bytes(json_bytes(asdict(certificate)))
        original, result = self.launch(phases["original_conditional"], expression, certificate)
        final["certificate"] = str(path)
        final["certificate_sha256"] = digest(json_bytes(asdict(certificate)))
        final["original_conditional_run"] = original.evidence.run_id
        if original.verdict is FactStatus.CONDITIONAL:
            final["original_status"] = "proved_with_certified_h"
        elif original.verdict is FactStatus.REJECTED:
            # A natively proved assumption only restricts traces; it cannot create
            # one. A gated initialized counterexample found with that helper assumed
            # is therefore a trace of the original design under the original
            # environment, and the earlier pending P was never a proof. A true helper
            # may exclude one induction gap while an initialized bug remains.
            final["original_status"] = "refuted"
            final["original_refutation"] = {
                "phase": "original_conditional",
                "query": "connected initialized original target with exactly the certified "
                         "helper assumed",
                "support_route": certificate.base.route,
                "support_expression": certificate.selected_expression,
                "support_kind": certificate.modular_support,
                "certificate_sha256": final["certificate_sha256"],
                "run_id": original.evidence.run_id,
                "trace": cex_trace(result, phases["original_conditional"]),
                "soundness": "A natively proved assumption restricts traces and cannot invent "
                             "one, so this initialized counterexample is an original-environment "
                             "trace of the unchanged target.",
            }

    # --- opt-in generated local guarantees ------------------------------------

    def route_generated(self, final, selected, request_sha256, response, allowed):
        """Stage one of the generated-plan mode: the direct attempt, then the ask.

        Only a genuinely unresolved direct attempt opens the plan stage. An
        initialized direct counterexample rejects the returned expression here
        and no plan is asked for. The forced control may skip the direct attempt,
        but never initial P or the SST step, which have already run.
        """
        expression = selected.expression
        selection = Selection(h=expression)
        phases = self.phases(selection)
        forced = self.forced
        representable = allowed and representable_in_bridge(expression)
        final.update(
            modular_route_support=(
                GENERATED_SUPPORT if representable
                else ("modular_route_disabled" if not allowed else UNSUPPORTED_SUPPORT)
            ),
            generated_plan_mode=True, plan_stage="none",
            native_phase_scope=PLAN_PHASE_COUNTS,
        )
        # Stage one never runs a modular phase: there is no plan to run yet.
        decision = route_helper(
            phases, lambda phase: self.launch(phase, selection)[0],
            representable=False, force_modular=forced, allow_fallback=False,
        )
        # Stage one reports only what it attempted. "unrepresentable" from this
        # call means "no plan to run yet", so it is never copied as a verdict on
        # the expression; the branches below say what actually happened.
        final["stage_one_route"] = "direct" if decision.attempts else "no_phase_attempted"
        final["helper_status"] = decision.helper_status
        final["attempts"] = attempt_records(decision.attempts)
        final["helper_refuted_does_not_refute_original"] = decision.helper_status == "refuted"
        if decision.route == "direct" and decision.certified:
            final["decision_route"] = decision.route
            final["route"] = "direct"
            final["m2_interaction"] = generated_interaction("direct", forced)
            final["plan_stage"] = "not_needed_direct_proof"
            self.close_with_certificate(
                final, decision, phases, selection, selected, request_sha256, digest(response),
            )
            return
        if decision.helper_status == "refuted":
            final["decision_route"] = decision.route
            final["route"] = "direct"
            final["m2_interaction"] = "none_direct_initialized_counterexample"
            final["plan_stage"] = "not_asked_expression_refuted"
            final["generated_plan_not_asked"] = DIRECT_REFUTED_NOTE
            return
        if not representable:
            final["decision_route"] = "unrepresentable"
            final["route"] = UNSUPPORTED_SUPPORT
            final["m2_interaction"] = "none_generated_plan_unsupported_expression"
            final["plan_stage"] = "not_asked_unsupported_expression"
            final["generated_plan_not_asked"] = GENERATED_UNSUPPORTED_NOTE
            if self.fallback:
                self.run_fallback(
                    final, phases, selection, selected, request_sha256, digest(response),
                )
            return
        self.open_plan_stage(final, selected)

    def run_fallback(self, final, phases, selection, selected, request_sha256, response_sha256):
        """One explicitly enabled global attempt on the unchanged expression.

        It has exactly three outcomes, and each is reported as a global result:
        a proof usable under a complete certificate, an initialized
        counterexample that makes the expression itself false and refutes
        nothing else, or a timeout, error or unknown result that resolves
        nothing.
        """
        decision = route_helper(
            phases, lambda phase: self.launch(phase, selection)[0],
            representable=False, force_modular=True, allow_fallback=True,
        )
        final["attempts"] = list(final.get("attempts") or []) + attempt_records(decision.attempts)
        final["fallback_route"] = decision.route
        record_fallback(final, decision)
        if decision.route != "fallback":
            return
        final["helper_status"] = decision.helper_status
        final["helper_refuted_does_not_refute_original"] = decision.helper_status == "refuted"
        if not decision.certified:
            return
        final["route"] = "fallback"
        final["m2_interaction"] = generated_interaction("fallback", self.forced)
        self.close_with_certificate(
            final, decision, phases, selection, selected, request_sha256, response_sha256,
        )

    def plan_request(self, selected):
        """Export the one local-guarantee request of this job.

        It quotes the returned expression back as the fixed obligation, declares
        each role's own names and widths and the bridge's goal, and reuses this
        job's own saved induction-gap trace. It carries no formula, no
        hand-authored guarantee and no expected answer.
        """
        saved = json.loads((self.job / "request.json").read_bytes())
        return GenerationRequest.create(
            instructions=(self.job / "prompt.md").read_text(encoding="utf-8")
            + PLAN_INSTRUCTION_NOTE,
            context={
                "sources": {"design.sv": (self.job / "design.sv").read_text(encoding="utf-8")},
                "target": {
                    "kind": "local_guarantees_for_the_returned_expression",
                    "obligation": selected.expression,
                    "obligation_id": selected.id,
                    "obligation_sha256": digest(selected.expression.encode("utf-8")),
                    "obligation_origin": "returned by this same job's first request, quoted "
                                         "verbatim and never edited",
                    "original_target": {"native": P, "expression": TARGET_EXPRESSION, "top": TOP},
                    "original_target_status": "unchanged and not part of this request",
                },
                "environment": self.config["environment"],
                "clock": CLOCK, "reset": RESET,
                "trace": saved["context"]["trace"],
                "fixed_partition": plan_partition(),
                "candidate_policy": PLAN_POLICY,
                "naming_metadata": self.config["naming_metadata"],
                "job_mode": self.expected_job_mode(),
                "case_sha256": self.case_hash,
            },
            max_candidates=PLAN_CANDIDATES,
            task=generation.HELPER_CANDIDATES,
        )

    def open_plan_stage(self, final, selected):
        """Suspend this job on its one local-guarantee request.

        The stage-one record is written once, under the job lock, and is what
        the plan response must later bind to.
        """
        package = self.plan_request(selected)
        self.verify()
        path = self.job / PLAN_REQUEST
        with path.open("xb") as out:
            out.write(package.payload)
        final.update(
            status="awaiting_plan_response", plan_stage="awaiting_plan_response",
            route="awaiting_generated_plan", helper_status="pending",
            m2_interaction="none_generated_plan_requested",
            plan_request_path=str(path), plan_request_sha256=digest(package.payload),
            plan_roles=[
                {"id": role_id, "phase": phase, "local_top": top, "declared_names": list(names)}
                for role_id, phase, top, names in PLAN_ROLES
            ],
        )
        with (self.job / STAGE_RECORD).open("xb") as out:
            out.write(json_bytes(final))

    def saved_stage(self, plan_request_sha256):
        """The stage-one record this plan response must bind to, or nothing."""
        try:
            state = json.loads((self.job / STAGE_RECORD).read_bytes())
        except (OSError, ValueError) as exc:
            raise ValueError("This job has no saved generated-plan request") from exc
        if (
            not isinstance(state, dict)
            or state.get("status") != "awaiting_plan_response"
            or state.get("case_sha256") != self.case_hash
            or state.get("plan_request_sha256") != plan_request_sha256
            or not self.generated
            or not self.consistent_state_mode(state)
        ):
            raise ValueError("Response must bind to the exact saved generated-plan request")
        return state

    def resume_plan(self, response, plan_request_sha256, origin):
        """Bind one local-guarantee batch to this job and run the fixed partition."""
        self.entry_point = "resume_plan"
        with lock_job(self.job):
            self.verify()
            state = self.saved_stage(plan_request_sha256)
            self.version = state.get("jasper_version")
            if not isinstance(self.version, str) or not self.version:
                raise ValueError("Missing Jasper version in the saved request state")
            request = self.saved_request(plan_request_sha256, PLAN_REQUEST, PLAN_CANDIDATES)
            # The returned expression is re-read from the retained bytes of stage
            # one, never taken from the mutable stage record.
            batch, first_response = self.accepted_batch(state["request_sha256"])
            if len(batch.candidates) != 1:
                raise ValueError("The accepted response batch is no longer readable")
            selected = batch.candidates[0]
            if (
                digest(first_response) != state.get("response_sha256")
                or selected.expression != state.get("selected_expression")
                or selected.id != state.get("selected_id")
            ):
                raise ValueError("The accepted expression differs from the saved stage record")
            # The saved request must be the one this accepted expression and this
            # pinned partition imply, before any phase runs on its answer.
            if not self.plan_request_matches(selected, request.payload):
                raise ValueError(PLAN_REQUEST_MISMATCH)
            try:
                accepted = self.job / PLAN_ACCEPTED
                accepted.mkdir()
            except FileExistsError as exc:
                raise ValueError("This job already accepted a plan batch") from exc
            generated = interpret(request, response, origin, 0.0)
            generated.write_evidence(accepted / "generation")
            final = {
                **state, "status": "finished", "plan_stage": "finished",
                "plan_response_origin": origin, "plan_response_sha256": digest(response),
                "plan_response_outcome": generated.outcome,
                "plan_candidate_count": len(generated.candidates),
                "model_call_accounting": {
                    "response_batches_accepted": 2,
                    "actual_model_calls": "unknown_on_server_without_local_attestation",
                    "note": CALL_ACCOUNTING,
                },
            }
            admitted = None
            if generated.outcome == "generated":
                try:
                    admitted = admit_plan(generated.candidates)
                except ValueError as exc:
                    final["plan_refusal"] = str(exc)
            else:
                final["plan_generation_error"] = generated.error
            if admitted is None:
                final["route"] = "plan_refused"
                final["helper_status"] = "pending"
                final["m2_interaction"] = "none_generated_plan_refused"
                final["plan_outcome"] = "unresolved_no_phase_ran"
                final["plan_refusal_note"] = (
                    PLAN_EMPTY_NOTE if generated.outcome == "generated"
                    and not generated.candidates else PLAN_REFUSED_NOTE
                )
                if self.fallback:
                    # The stated policy allows the global attempt exactly here too.
                    selection = Selection(h=selected.expression)
                    self.run_fallback(
                        final, self.phases(selection), selection, selected,
                        state["request_sha256"], digest(first_response),
                    )
            else:
                self.prove_plan(final, state, selected, admitted, digest(first_response))
            self.verify()
            (self.job / "summary.json").write_bytes(json_bytes(final))
            return final

    def prove_plan(self, final, state, selected, admitted, response_sha256):
        """Run the fixed partition with the two admitted guarantees.

        Each guarantee is asserted alone in its own local top with nothing
        assumed; the fixed alignment obligation is unchanged; the bridge assumes
        exactly those two texts, in their recorded role order, and asserts the
        returned expression literally.
        """
        selection = plan_selection(selected.expression, admitted)
        phases = self.phases(selection)
        plan = generated_plan_record(
            admitted, state["plan_request_sha256"], final["plan_response_sha256"],
        )
        # A distinct key: `generated_plan` is this job's mode flag, which every
        # later mode check reads, and must not be overwritten by the record.
        final["generated_plan_record"] = asdict(plan)
        final["generated_guarantees"] = [
            {"id": admitted[phase].id, "phase": phase, "local_top": phases[phase].top,
             "expression": admitted[phase].expression,
             "declared_names": list(names),
             "referenced_names": list(referenced_names(
                 admitted[phase].expression, declared_interface(names, top))),
             "rationale": admitted[phase].rationale}
            for _, phase, top, names in PLAN_ROLES
        ]
        decision = route_helper(
            phases, lambda phase: self.launch(phase, selection)[0],
            representable=True, force_modular=True, allow_fallback=self.fallback,
        )
        final["decision_route"] = decision.route
        final["route"] = (
            UNSUPPORTED_SUPPORT if decision.route == "unrepresentable" else decision.route
        )
        final["helper_status"] = decision.helper_status
        final["attempts"] = list(state.get("attempts") or []) + attempt_records(decision.attempts)
        final["plan_outcome"] = plan_outcome(decision)
        final["m2_interaction"] = generated_interaction(decision.route, self.forced)
        final["helper_refuted_does_not_refute_original"] = decision.helper_status == "refuted"
        if self.fallback:
            record_fallback(final, decision)
        if decision.route == "bridge_refuted":
            final["plan_insufficient"] = PLAN_INSUFFICIENT_NOTE
        if decision.route in ("provider_b_refuted", "provider_c_refuted"):
            final["guarantee_refuted"] = GUARANTEE_REFUTED_NOTE
        if not decision.certified:
            return
        self.close_with_certificate(
            final, decision, phases, selection, selected, state["request_sha256"], response_sha256,
            plan=plan if decision.route == "modular" else None,
        )


def status_of(job):
    job = Path(job).resolve()
    record = {"job_dir": str(job), "adapter": ADAPTER}
    for name in ("start", "stage1", "summary"):
        path = job / f"{name}.json"
        if path.is_file():
            record[name] = json.loads(path.read_bytes())
    return record


def measured_arguments(parser, args):
    """The opt-in accounting constructor arguments, validated before anything runs.

    The three flags are all or none, and they are checked before a job is
    created or a phase is launched. The caller must pass the same directory and
    the same group to start, resume and resume-plan of one run: this metadata
    declares run ownership, it joins nothing automatically, and it is not an
    experiment envelope.
    """
    flags = (args.accounting_dir, args.execution_class, args.group_id)
    if all(flag is None for flag in flags):
        return {}
    if not all(flags) or not str(args.group_id).strip():
        parser.error(
            "Measured runs need --accounting-dir, --execution-class and a nonempty --group-id"
        )
    try:
        recorder = accounting.recorder_for(args.accounting_dir, args.execution_class)
        factory = m2_accounting.task_factory(args.group_id)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return {"recorder": recorder, "task_factory": factory}


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    start = actions.add_parser("start", help="Prove P, then export one candidate request")
    start.add_argument("--allow-fallback", action="store_true",
                       help="Enable the separately identified global fallback attempt")
    start.add_argument("--no-modular", action="store_true",
                       help="Keep the direct literal proof only")
    start.add_argument("--force-modular", action="store_true",
                       help="Labelled diagnostic control: skip the direct connected attempt and "
                            "exercise the pinned reviewed route natively. Mechanism only; never "
                            "evidence of benefit. Refused together with --no-modular")
    start.add_argument("--generated-plan", action="store_true",
                       help="Opt in to generated local guarantees on the same fixed partition: a "
                            "genuinely unresolved expression opens one further request for the "
                            "two local guarantees, each proved alone before the bridge may assume "
                            "it. Refused together with --no-modular")
    resume = actions.add_parser("resume", help="Bind one real response batch to this job")
    resume.add_argument("--response", type=Path, required=True)
    resume.add_argument("--request-sha256", required=True)
    resume.add_argument("--response-origin", required=True)
    resume_plan = actions.add_parser(
        "resume-plan", help="Bind one local-guarantee batch to a suspended generated-plan job",
    )
    resume_plan.add_argument("--response", type=Path, required=True)
    resume_plan.add_argument("--plan-request-sha256", required=True)
    resume_plan.add_argument("--response-origin", required=True)
    status = actions.add_parser("status")
    # Opt-in per-call accounting on the three actions that run Jasper. `status`
    # stays a read-only report and takes no accounting flag.
    for command in (start, resume, resume_plan):
        command.add_argument("--accounting-dir", type=Path,
                            help="Publish one task per external Jasper call under this directory")
        command.add_argument("--execution-class", choices=accounting.EXECUTION_CLASSES,
                            help="Declare how this invocation was executed")
        command.add_argument("--group-id",
                             help="Caller-declared run group; required with --accounting-dir and "
                                  "must be the same text for every action of one run")
    for command in (start, resume, resume_plan, status):
        command.add_argument("--job", type=Path, required=True)
    args = parser.parse_args(argv)
    measured = {} if args.action == "status" else measured_arguments(parser, args)
    try:
        if args.action == "start":
            case = SharedGrayCase.create(
                args.job.resolve(), allow_fallback=args.allow_fallback,
                allow_modular=not args.no_modular, force_modular=args.force_modular,
                generated_plan=args.generated_plan, **measured,
            )
            result = case.start()
        elif args.action == "resume":
            case = SharedGrayCase(args.job, **measured)
            result = case.resume(
                args.response.read_bytes(), args.request_sha256, args.response_origin,
            )
        elif args.action == "resume-plan":
            case = SharedGrayCase(args.job, **measured)
            result = case.resume_plan(
                args.response.read_bytes(), args.plan_request_sha256, args.response_origin,
            )
        else:
            result = status_of(args.job)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Shared Gray M2 stopped: {exc}\n")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
