"""Declared accounting semantics for the normal shared-Gray M2 adapter.

The adapter makes every Jasper call through one function, so one injected
metadata factory describes every M2 native task. The semantics here are declared
by this controller, not inferred from a script label, and an unrecognised phase
is refused rather than guessed.

What each phase's one external call does, from the reviewed
``examples/m2_counter/phase.tcl`` and the adapter's phase specs: the loader
registers each declared dependency with ``assume``, audits the exact assumption
inventory, then runs exactly **one** ``prove`` on **one** target, and in the SST
phase exports the step trace. No M2 phase combines two proof purposes, so none
is mixed. Registering an already proved dependency as an assumption is an
operation of that one call: it is not a reproof and not a support purpose, and it
is labelled ``assumption_registration`` so no record can read as a second proof.

The operation list is the declared plan of that script, not a record of what
happened: a guarded export or a query can be skipped. The native events kept
with the run remain the only authority on outcomes.
"""

from . import accounting
from .generation import digest


# The same pinned Gray-counter case the BH arm reports, measured on its own arm.
CASE_ID = "shared_gray_m2_connected"
ARM = "M2"
ORIGINAL = "original_property"
SUPPORT = "support_property"
CTI = "cti"
ALIGNMENT = "alignment"
BRIDGE = "bridge"
ASSUMPTION = "assumption_registration"
# phase -> (purpose, planned operations, role of each operation)
PHASE_PLAN = {
    "initial_p": (ORIGINAL, (("prove_original_target_initialized", ORIGINAL),)),
    "sst_p": (CTI, (("prove_original_target_sst_step", CTI),
                    ("export_sst_trace_if_one_is_tagged", CTI))),
    "direct": (SUPPORT, (("assert_returned_expression", SUPPORT),
                         ("prove_returned_expression_alone", SUPPORT))),
    "provider_b": (SUPPORT, (("assert_local_guarantee", SUPPORT),
                             ("prove_local_guarantee_alone", SUPPORT))),
    "provider_c": (SUPPORT, (("assert_local_guarantee", SUPPORT),
                             ("prove_local_guarantee_alone", SUPPORT))),
    "alignment": (ALIGNMENT, (("prove_fixed_alignment_obligation", ALIGNMENT),)),
    "bridge": (BRIDGE, (("assume_declared_proved_guarantees", ASSUMPTION),
                        ("prove_returned_expression_over_free_vectors", BRIDGE))),
    "fallback": (SUPPORT, (("assert_returned_expression", SUPPORT),
                           ("prove_returned_expression_alone", SUPPORT))),
    "original_conditional": (ORIGINAL, (("assume_certified_support", ASSUMPTION),
                                        ("prove_original_target_initialized", ORIGINAL))),
}
LOCAL_PHASES = ("provider_b", "provider_c")
SELECTION_PHASES = ("direct", "bridge", "fallback", "original_conditional")
# Which elaboration one call actually runs in. The bridge is the abstract
# free-vector top, not the connected design.
PHASE_SCOPE = {
    "initial_p": "connected", "sst_p": "connected", "direct": "connected",
    "provider_b": "provider_local", "provider_c": "provider_local",
    "alignment": "connected", "bridge": "free_vector_abstract_bridge",
    "fallback": "connected", "original_conditional": "connected",
}
OPERATIONS_BASIS = "declared_script_plan_not_observed_events"
OPERATIONS_NOTE = (
    "The declared plan of this call's script. Registering an already proved dependency as an "
    "assumption is not a reproof of it, a guarded trace export may not have run, and the native "
    "events recorded with the run are the only authority on what happened."
)
GROUP_NOTE = (
    "A run group is declared by the caller with --group-id. It records which invocations the "
    "operator intends as one M2 run; it is not a proof certificate, it joins nothing "
    "automatically, and the records present in one accounting directory are the only evidence of "
    "that run."
)
BINDING_NOTE = (
    "Standalone task: no experiment envelope exists for this adapter, so no case latency is "
    "claimed. The start, resume and resume-plan steps are separate processes with operator gaps."
)
JOB_IDENTITY_NOTE = (
    "case_sha256 is the digest of this job's own context.json, which includes its path and "
    "configuration. It identifies this job's configuration, not a portable equivalence of the "
    "RTL or the case."
)
QUEUE_TIMEOUT_NOTE = (
    "This adapter passes no queue timeout, so the runner's own default applies and is recorded in "
    "the run manifest referenced by this task. No applied value is asserted here."
)


def phase_plan(phase):
    """Purpose, planned operations and elaboration scope for one M2 native call."""
    plan = PHASE_PLAN.get(phase)
    if plan is None or phase not in PHASE_SCOPE:
        raise ValueError(f"Unknown M2 proof phase: {phase!r}")
    return (*plan, PHASE_SCOPE[phase])


def guarantee_facts(phase, selection):
    """How this call's asserted or assumed support is identified, with no invention.

    A selection carries texts, not candidate ids, so only exact hashes and the
    declared role are recorded. Nothing is loaded from a mutable response file
    for a label.
    """
    facts = {}
    if phase in LOCAL_PHASES or phase == "bridge":
        facts["guarantee_source"] = ("generated_local_guarantee" if selection.generated
                                     else "reviewed_fixed_plan")
    if selection.generated:
        facts["guarantee_sha256"] = {
            "provider_b": digest(selection.g_b.encode("utf-8")),
            "provider_c": digest(selection.g_c.encode("utf-8")),
        }
    if phase in SELECTION_PHASES and isinstance(selection.h, str) and selection.h:
        facts["selection_sha256"] = digest(selection.h.encode("utf-8"))
    if phase == "fallback":
        facts["attempt_kind"] = "separately_labelled_global_attempt"
    if phase == "original_conditional":
        facts["assumed_support"] = "certified_support_for_the_returned_expression"
    return facts


def task_factory(group_id, *, case_id=CASE_ID, note=None):
    """Build the narrowly typed metadata factory the adapter will call.

    The factory validates its own metadata, so an impossible phase or a missing
    identity is refused before any native launch.
    """
    if not isinstance(case_id, str) or not case_id.strip():
        raise ValueError("Accounting needs a case id for this M2 adapter")
    if not isinstance(group_id, str) or not group_id.strip():
        raise ValueError("Accounting needs an explicit run group id for this M2 adapter")

    def build(*, phase, selection, script_sha256, context):
        purpose, operations, scope = phase_plan(phase)
        target = context.get("target")
        return accounting.TaskMeta(
            backend="jasper", purpose=purpose,
            case_id=case_id, arm=ARM, group_id=group_id,
            # A phase writes its script once, so it cannot repeat in one job.
            attempt=1, iteration=None,
            operations=tuple(name for name, _ in operations),
            role_scope=scope,
            targets=(target,) if target else (),
            qualifiers={
                "phase": phase, "entry_point": context.get("entry_point"),
                "generated_plan": bool(context.get("generated_plan")),
                "forced_modular": bool(context.get("forced_modular")),
                "global_fallback_allowed": bool(context.get("global_fallback_allowed")),
                **guarantee_facts(phase, selection),
                "operations_basis": OPERATIONS_BASIS,
                "operations_note": OPERATIONS_NOTE,
                "operation_targets": [
                    {"operation": name,
                     "target": "declared_dependencies" if role == ASSUMPTION else target,
                     "role": role}
                    for name, role in operations
                ],
                "top": context.get("top"),
                "case_sha256": context.get("case_sha256"),
                "job_identity_note": JOB_IDENTITY_NOTE,
                "context_sha256": context.get("context_sha256"),
                "script_sha256": script_sha256,
                "prove_budget_seconds": context.get("prove_budget_seconds"),
                "job_limit_requested": context.get("job_limit_requested"),
                "watchdog_seconds": context.get("watchdog_seconds"),
                "queue_timeout_passed": False,
                "queue_timeout_note": QUEUE_TIMEOUT_NOTE,
                "binding": "unbound_standalone",
                "binding_note": BINDING_NOTE,
                "group_ownership": GROUP_NOTE,
                "note": note,
            },
            launch_requires=("pinned_case_configuration", "shared_jasper_run_slot"),
            accept_requires=(),
        )

    return build
