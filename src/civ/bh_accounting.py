"""Declared accounting semantics for the normal Shared Gray BH helper flow.

The helper flow makes every Jasper call through one function, so one injected
metadata factory describes every BH native task. The semantics here are declared
by this controller, not inferred from a script label: an unrecognised phase is
refused rather than guessed.

What each phase's one external call actually does, from `helper_flow.script_for`:

* ``initial`` proves the unmodified original target.
* ``candidate`` asserts one returned candidate and proves it on its own, and may
  export its counterexample trace.
* ``sst`` independently **reproves** each already admitted helper, registers the
  ones that still hold, then runs the SST step on the original target and exports
  its trace. Registered helpers are passive there and the step query selects the
  original target only. With no admitted helpers the recheck loop does nothing
  and the call is purely a CTI query.
* ``final`` reproves and registers the admitted helpers the same way, then proves
  the original target together with the registered ones.

A call that performs several operations keeps one external interval with its
operation list; the interval is never split or repeated per purpose, and each
operation keeps its own target identity, so a helper proof is never reported as a
result about the original target.

The operation list is the **declared plan of the script**, not a record of what
happened: a recheck can fail, and then its registration and the guarded target
query do not run. Conditional steps say so in their own names, and the native
events in the run evidence remain the only authority on outcomes.
"""

from . import accounting


ARM = "BH"
ORIGINAL = "original_property"
SUPPORT = "support_property"
CTI = "cti"
MIXED = accounting.MIXED
PHASES = ("initial", "candidate", "sst", "final")
OPERATIONS_BASIS = "declared_script_plan_not_observed_events"
OPERATIONS_NOTE = (
    "The declared plan of this call's script. A conditional step names its condition and may not "
    "have run: a recheck can fail, and then the registration and the guarded target query are "
    "skipped. The native events recorded with the run are the only authority on what happened."
)
GROUP_NOTE = (
    "A run group is declared by the caller with --group-id. It records which invocations the "
    "operator intends as one BH run; it is not a proof certificate, and the records present in "
    "one accounting directory are the only evidence of that run. A phase with no record here is "
    "not evidence that the phase did not run."
)
BINDING_NOTE = (
    "Standalone task: no experiment envelope exists for this flow, so no case latency is claimed. "
    "The request and resume steps are separate processes with operator gaps between them."
)


def recheck_operations(candidates):
    """The reprove-and-register steps a step or final call's script declares."""
    return tuple(
        {"operation": "reprove_admitted_helper_independently", "target": candidate.id,
         "role": SUPPORT}
        for candidate in candidates
    ) + tuple(
        {"operation": "register_helper_if_its_reprove_succeeded", "target": candidate.id,
         "role": SUPPORT}
        for candidate in candidates
    )


def phase_semantics(phase, candidates, target):
    """Purpose, mix and per-operation identity for one BH native call."""
    if phase not in PHASES:
        raise ValueError(f"Unknown BH proof phase: {phase!r}")
    rechecks = recheck_operations(candidates)
    if phase == "initial":
        return ORIGINAL, (), (
            {"operation": "prove_original_target_initialized", "target": target,
             "role": ORIGINAL},
        )
    if phase == "candidate":
        candidate, = candidates
        return SUPPORT, (), (
            {"operation": "assert_candidate", "target": candidate.id, "role": SUPPORT},
            {"operation": "prove_candidate_independently", "target": candidate.id,
             "role": SUPPORT},
            {"operation": "export_candidate_counterexample_trace_if_any",
             "target": candidate.id, "role": SUPPORT},
        )
    if phase == "sst":
        step = (
            {"operation": "sst_step_on_original_target", "target": target, "role": CTI},
            {"operation": "export_sst_trace_if_one_is_tagged", "target": target, "role": CTI},
        )
        if not rechecks:
            return CTI, (), step
        return MIXED, (CTI, SUPPORT), rechecks + step
    if not rechecks:
        # The final query is guarded by a registered helper, so with none this
        # call proves nothing at all.
        return ORIGINAL, (), (
            {"operation": "final_query_skipped_without_registered_helpers", "target": target,
             "role": ORIGINAL},
        )
    return MIXED, (ORIGINAL, SUPPORT), rechecks + (
        {"operation": "prove_original_target_if_any_helper_was_registered", "target": target,
         "role": ORIGINAL},
    )


def task_factory(case_id, group_id, *, note=None):
    """Build the narrowly typed metadata factory the helper flow will call.

    The factory validates its own metadata, so an impossible phase or a missing
    identity is refused before any native launch.
    """
    if not isinstance(case_id, str) or not case_id.strip():
        raise ValueError("Accounting needs a case id for this BH flow")
    if not isinstance(group_id, str) or not group_id.strip():
        raise ValueError("Accounting needs an explicit run group id for this BH flow")

    def build(*, phase, candidates, state, script_sha256, target):
        context = state.get("context") or {}
        case = context.get("case") or {}
        settings = case.get("settings", {})
        purpose, mix, operations = phase_semantics(phase, tuple(candidates), target)
        current_round = state.get("round") or None
        return accounting.TaskMeta(
            backend="jasper", purpose=purpose, purpose_mix=mix,
            case_id=case_id, arm=ARM, group_id=group_id,
            # One task per external call, numbered by the calls this job made.
            attempt=len(state.get("queries") or ()) + 1,
            iteration=current_round,
            operations=tuple(item["operation"] for item in operations),
            role_scope="global",
            targets=(target,) if purpose != SUPPORT else tuple(
                candidate.id for candidate in candidates),
            qualifiers={
                "phase": phase, "round": current_round,
                "candidate_ids": [candidate.id for candidate in candidates],
                "operations_basis": OPERATIONS_BASIS,
                "operations_note": OPERATIONS_NOTE,
                "operation_targets": list(operations),
                "context_sha256": state.get("context_sha256"),
                "source_sha256": context.get("source_sha256"),
                "script_sha256": script_sha256,
                "engine_jobs_requested": settings.get("engine_jobs", 1),
                "binding": "unbound_standalone",
                "binding_note": BINDING_NOTE,
                "group_ownership": GROUP_NOTE,
                "note": note,
            },
            launch_requires=("pinned_proof_context", "shared_jasper_run_slot"),
            accept_requires=(),
        )

    return build
