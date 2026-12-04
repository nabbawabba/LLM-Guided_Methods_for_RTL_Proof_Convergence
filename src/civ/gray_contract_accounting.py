"""Declared accounting semantics for the shared Gray vector-cut BC and M1 lanes.

Both lanes make every external Jasper call through one boundary,
``examples.shared_gray.run_cut.GrayCutCase.launch``, so one injected metadata
factory describes every native task of either arm. The semantics are declared
here by the controller that owns them; they are never inferred from a script
label, and a phase this arm cannot run is refused before any launch rather than
guessed.

What each phase's one external call does, read from the generated command
sequences in ``run_cut.py``:

* ``cut`` audits the original roster and the tail inventory, cuts the two
  provider outputs, and proves the mapped original target on the retained
  vector cut, exporting the witness when the status is a counterexample.
* ``conditional`` is the same query with the transferred contract imported as
  an ordinary ``assume`` first. Importing an already proved contract is an
  operation of that one call, not a reproof and not a support purpose, so it is
  labelled ``assumption_import``.
* ``anchor`` and ``replay`` are cover queries on the uncut connected host. They
  share the ``replay`` purpose and are told apart by ``replay_role``: the
  anchor is the known reachable non-failing control, the replay is the exact
  witness prefix.
* ``provider``, ``provider-helper`` and ``provider-with-helpers`` create and
  prove exactly one assertion inside the grouped providers; the last one
  imports the independently certified helpers first.
* ``provider-sst`` creates the contract assertion and runs the step query
  without proving it. It mints no verdict, so its purpose is ``cti``.

No phase combines two proof purposes, so none is mixed. The operation list is
the declared plan of that script, not a record of what happened: a guarded
export may never run. The native events and the lane's own phase record remain
the only authority on outcomes.
"""

from pathlib import Path

from . import accounting, m2_accounting
from .generation import digest, json_bytes


# The original benchmark: the same pinned m2 counter RTL and the same original
# embedded assertion that the B0, BH and M2 arms report, reached here through
# the reviewed mapping into the cut host. The vector cut is a method of these
# arms, not another case, so the case identity is the existing one and only the
# arm, role scope, top and wrapper digests differ. Sharing the identity is what
# lets the records be grouped by case; it is not itself a claim that the arms
# were run as a matched performance comparison.
CASE_ID = m2_accounting.CASE_ID
BC = "BC"
M1 = "M1"
ORIGINAL = "original_property"
SUPPORT = "support_property"
CTI = "cti"
REPLAY = "replay"
ASSUMPTION = "assumption_import"
# Which elaboration one call actually runs in.
RETAINED_CUT = "retained_vector_cut"
CONNECTED_UNCUT = "connected_uncut"
PROVIDER_GROUP = "provider_group"
# phase -> (purpose, elaboration scope, planned operations with their roles)
PHASE_PLAN = {
    "cut": (ORIGINAL, RETAINED_CUT, (
        ("require_original_roster_and_tail_inventory", ORIGINAL),
        ("cut_provider_outputs", ORIGINAL),
        ("prove_mapped_original_target_initialized", ORIGINAL),
        ("export_cut_witness_if_counterexample", ORIGINAL),
    )),
    "conditional": (ORIGINAL, RETAINED_CUT, (
        ("require_original_roster_and_tail_inventory", ORIGINAL),
        ("cut_provider_outputs", ORIGINAL),
        ("assume_transferred_contract", ASSUMPTION),
        ("prove_mapped_original_target_under_contract", ORIGINAL),
    )),
    "anchor": (REPLAY, CONNECTED_UNCUT, (
        ("require_uncut_connected_host", REPLAY),
        ("cover_reachable_anchor_prefix", REPLAY),
        ("prove_anchor_cover", REPLAY),
    )),
    "replay": (REPLAY, CONNECTED_UNCUT, (
        ("require_uncut_connected_host", REPLAY),
        ("cover_exact_witness_prefix", REPLAY),
        ("prove_replay_cover", REPLAY),
    )),
    "provider": (SUPPORT, PROVIDER_GROUP, (
        ("create_contract_assertion", SUPPORT),
        ("prove_contract_independently", SUPPORT),
        ("export_group_counterexample_if_requested", SUPPORT),
    )),
    "provider-sst": (CTI, PROVIDER_GROUP, (
        ("create_contract_assertion_without_proving_it", CTI),
        ("run_provider_step_query", CTI),
        ("export_step_trace_if_one_is_tagged", CTI),
    )),
    "provider-helper": (SUPPORT, PROVIDER_GROUP, (
        ("create_helper_assertion", SUPPORT),
        ("prove_helper_independently", SUPPORT),
        ("export_helper_counterexample_if_requested", SUPPORT),
    )),
    "provider-with-helpers": (SUPPORT, PROVIDER_GROUP, (
        ("assume_certified_provider_helpers", ASSUMPTION),
        ("create_contract_assertion", SUPPORT),
        ("prove_contract_under_certified_helpers", SUPPORT),
        ("export_group_counterexample_if_requested", SUPPORT),
    )),
}
# The phases each arm's controller can actually launch. A BC job has no inner
# provider lane at all, so an M1-only phase is a metadata error, not a record.
ARM_PHASES = {
    BC: ("cut", "conditional", "anchor", "replay", "provider"),
    M1: ("cut", "conditional", "anchor", "replay", "provider",
         "provider-sst", "provider-helper", "provider-with-helpers"),
}
# Both cover queries carry the `replay` purpose; only this field says which
# control one call ran.
REPLAY_ROLES = {
    "anchor": "reachable_anchor_control",
    "replay": "exact_connected_failure_replay",
}
# What a support proof is about: the cut-interface contract, or one private
# helper inside the providers.
SUPPORT_KINDS = {
    "provider": "cut_interface_contract",
    "provider-with-helpers": "cut_interface_contract",
    "provider-helper": "private_provider_helper",
}
ATTEMPT_KINDS = {
    "conditional": "original_target_under_transferred_contract",
    "provider-with-helpers": "contract_retry_under_certified_helpers",
}
# Which operation of a phase the declared target belongs to. An import names
# what it imported, not the proved target.
ASSUMPTION_TARGETS = {
    "conditional": "transferred_provider_contract",
    "provider-with-helpers": "certified_provider_helpers",
}
DRIVER_FILES = (
    "run_cut.py", "run_bc.py", "run_m1.py", "shared_gray_contract_flow.py",
    "shared_gray_m1_flow.py", "shared_gray_cut.py", "runner.py", "gate.py",
)
OPERATIONS_BASIS = "declared_script_plan_not_observed_events"
OPERATIONS_NOTE = (
    "The declared plan of this call's generated script. Importing an already proved contract or "
    "helper as an assumption is not a reproof of it, a guarded witness or trace export may never "
    "have run, and the native events recorded with the run are the only authority on what "
    "happened."
)
ATTEMPT_NOTE = (
    "attempt is this job's durable native script sequence number, so every call of one job has a "
    "distinct attempt and a repeated phase stays visible. It is not a retry count and not a round "
    "or batch index: the controllers above this boundary do run contract rounds, and the M1 lane "
    "does run bounded helper batches, but neither number reaches this launch boundary, so none is "
    "recorded here and iteration stays unknown rather than being invented. The lane's own phase "
    "record, joined by run_id, is where a call's round and batch are kept."
)
CASE_IDENTITY_NOTE = (
    "case_id is the original benchmark shared with the B0, BH and M2 arms: the same pinned RTL "
    "digest and the same original embedded assertion, reached here through the reviewed target "
    "mapping into the cut host. The elaboration this arm actually ran is recorded apart, in arm, "
    "role_scope, top and the wrapper digest, and the job directory and declared run group are "
    "recorded apart from both. An arm is not a different case, and a shared case id is not a "
    "claim that the arms were run as a matched performance comparison."
)
CASE_CONFIG_NOTE = (
    "case_config_sha256 is the digest of this job's own context.json. That file includes the job "
    "path, the workspace path and the pinned support hashes, so it identifies this job's "
    "configuration and not a portable equivalence of the RTL or the case."
)
SUPPORT_PINS_NOTE = (
    "support_pins_sha256 is the digest of this job's pinned support map, the same digest its "
    "environment fingerprint is built from. driver_sha256 lists the controller and driver files "
    "of that map by name; a file the job does not pin is absent rather than null-filled."
)
CONTROLLER_MODEL_CALLS_NOTE = (
    "This controller launches no model. A resume reads one saved response file and a probe reads "
    "supplied fixtures, so the controller-side model call count of this native task is zero. That "
    "is the whole claim."
)
UPSTREAM_MODEL_NOTE = (
    "Nothing here is evidence about how that saved response was produced, so the upstream model "
    "calls behind it stay unknown. A declared origin is recorded as the literal text the operator "
    "passed and is not read as proof that no model ran, and the number of candidates in a batch "
    "is not a count of model calls."
)
ORIGIN_NOTE = (
    "The declared response origin of the invocation that launched this call: the text passed to "
    "this resume, or unknown when this invocation read no response at all, such as a start. Each "
    "phase binds the origin of its own invocation, so phases of one job may carry different "
    "declared origins."
)
GROUP_NOTE = (
    "A run group is declared by the caller with --group-id. It records which invocations the "
    "operator intends as one run of this lane; it is not a proof certificate, it joins nothing "
    "automatically, and the records present in one accounting directory are the only evidence of "
    "that run."
)
BINDING_NOTE = (
    "Standalone task: these drivers have no experiment envelope, so no case latency is claimed. "
    "The start, request, resume and probe steps are separate processes with operator gaps between "
    "them."
)
JOIN_NOTE = (
    "This task identifies its native run by run_id and run_dir. The lane's own phase record and "
    "the retained attestation of that same run are the authority on whether the result was "
    "accepted; nothing is joined automatically here and no proof verdict is recorded."
)
PUBLICATION_NOTE = (
    "One record per external call, published once and never republished. If publication fails the "
    "call still happened: the failure is raised, the call is not relaunched and no second record "
    "is written for it."
)
QUEUE_TIMEOUT_NOTE = (
    "These lanes pass no queue timeout, so the runner's own default applies and is recorded in the "
    "run manifest referenced by this task. No applied value is asserted here."
)
LAUNCH_REQUIRES = ("pinned_case_configuration", "shared_jasper_run_slot")


def phase_plan(arm, phase):
    """Purpose, elaboration scope and planned operations of one native call."""
    allowed = ARM_PHASES.get(arm)
    if allowed is None:
        raise ValueError(f"Unknown shared Gray contract arm: {arm!r}")
    plan = PHASE_PLAN.get(phase)
    if plan is None:
        raise ValueError(f"Unknown shared Gray contract proof phase: {phase!r}")
    if phase not in allowed:
        raise ValueError(f"The {arm} lane does not run the {phase!r} proof phase")
    purpose, scope, operations = plan
    return purpose, scope, operations


def driver_pins(pins):
    """The controller and driver hashes this job already pinned, by file name."""
    chosen = {}
    for path, pin in (pins or {}).items():
        name = Path(path).name
        if name in DRIVER_FILES and isinstance(pin, dict):
            chosen[name] = pin.get("sha256")
    return chosen


def phase_facts(phase):
    """The declared distinctions that one purpose alone does not carry."""
    facts = {}
    if phase in REPLAY_ROLES:
        facts["replay_role"] = REPLAY_ROLES[phase]
    if phase in SUPPORT_KINDS:
        facts["support_kind"] = SUPPORT_KINDS[phase]
    if phase in ATTEMPT_KINDS:
        facts["attempt_kind"] = ATTEMPT_KINDS[phase]
    return facts


def case_facts(config):
    """Pre-launch identity of the pinned case and of this job's configuration."""
    case = dict(config.get("case") or {})
    return {
        "case_identity": {
            key: case.get(key) for key in (
                "design_sha256", "wrappers_sha256", "original_target", "host_target",
            )
        },
        # The reviewed mapping from the original embedded assertion of the shared
        # benchmark to the target this arm's elaboration actually proves.
        "original_target_mapping": case.get("target_mapping"),
        "case_identity_note": CASE_IDENTITY_NOTE,
        "case_config_sha256": config.get("case_config_sha256"),
        "case_config_note": CASE_CONFIG_NOTE,
        "job": config.get("job"),
        "lane_mode": config.get("mode"),
        "loader_sha256": config.get("loader_sha256"),
        "support_pins_sha256": digest(json_bytes(config.get("support_pins") or {})),
        "driver_sha256": driver_pins(config.get("support_pins")),
        "support_pins_note": SUPPORT_PINS_NOTE,
    }


def model_facts(origin, fixtures):
    """What this controller can honestly say about model calls: little."""
    return {
        "controller_model_calls": 0,
        "controller_model_calls_note": CONTROLLER_MODEL_CALLS_NOTE,
        "upstream_model_calls": "unknown",
        "upstream_model_calls_note": UPSTREAM_MODEL_NOTE,
        "declared_response_origin": origin,
        "declared_response_origin_note": ORIGIN_NOTE,
        "declared_probe_fixtures": list(fixtures),
    }


def task_factory(arm, group_id, *, case_id=CASE_ID, origin=None, fixtures=(), note=None):
    """Build the narrowly typed metadata factory one driver invocation will call.

    The factory validates its own metadata, so an unknown phase, a phase of the
    other arm or a missing identity is refused before any native launch. The
    declared response origin and probe fixtures belong to this invocation: one
    process reads at most one saved batch, and every phase it launches binds
    that invocation's origin.
    """
    if arm not in ARM_PHASES:
        raise ValueError(f"Unknown shared Gray contract arm: {arm!r}")
    if not isinstance(case_id, str) or not case_id.strip():
        raise ValueError("Accounting needs a case id for this shared Gray lane")
    if not isinstance(group_id, str) or not group_id.strip():
        raise ValueError("Accounting needs an explicit run group id for this shared Gray lane")
    if origin is not None and not isinstance(origin, str):
        raise ValueError("A declared response origin must be the text the caller passed")
    fixtures = tuple(str(path) for path in fixtures)

    def build(*, phase, top, query_kind, target, budget_seconds, watchdog_seconds,
              script_sha256, sequence, config):
        purpose, scope, operations = phase_plan(arm, phase)
        assumption_target = ASSUMPTION_TARGETS.get(phase)
        return accounting.TaskMeta(
            backend="jasper", purpose=purpose,
            case_id=case_id, arm=arm, group_id=group_id,
            attempt=sequence, iteration=None,
            operations=tuple(name for name, _ in operations),
            role_scope=scope,
            targets=(target,) if target else (),
            qualifiers={
                "phase": phase,
                "native_sequence": sequence,
                "attempt_note": ATTEMPT_NOTE,
                **phase_facts(phase),
                "top": top,
                "query_kind": query_kind,
                "target": target,
                "script_sha256": script_sha256,
                "proof_time_limit_seconds": budget_seconds,
                "process_watchdog_seconds": watchdog_seconds,
                "engine_jobs_requested": config.get("engine_jobs"),
                "engine_mode_requested": config.get("engine_mode"),
                "queue_timeout_passed": False,
                "queue_timeout_note": QUEUE_TIMEOUT_NOTE,
                **case_facts(config),
                **model_facts(origin, fixtures),
                "operations_basis": OPERATIONS_BASIS,
                "operations_note": OPERATIONS_NOTE,
                "operation_targets": [
                    {"operation": name,
                     "target": assumption_target if role == ASSUMPTION else target,
                     "role": role}
                    for name, role in operations
                ],
                "binding": "unbound_standalone",
                "binding_note": BINDING_NOTE,
                "join_note": JOIN_NOTE,
                "publication_note": PUBLICATION_NOTE,
                "group_ownership": GROUP_NOTE,
                "note": note,
            },
            launch_requires=LAUNCH_REQUIRES,
            accept_requires=(),
        )

    return build


def add_flags(command):
    """The three opt-in accounting flags of one proof verb. All or none."""
    command.add_argument(
        "--accounting-dir", type=Path,
        help="Publish one task per external Jasper call under this directory",
    )
    command.add_argument(
        "--execution-class", choices=accounting.EXECUTION_CLASSES,
        help="Declare how this invocation was executed",
    )
    command.add_argument(
        "--group-id",
        help="Caller-declared run group; required with --accounting-dir and must be the same "
             "text for every invocation of one run",
    )


def measured_arguments(parser, args, arm, *, origin=None, fixtures=()):
    """The opt-in constructor arguments, validated before any job or launch.

    The flags are all or none and are checked before a job is created, so a
    measured run cannot start a proof it could not have recorded. Without them
    the driver builds no recorder at all and the native call is unchanged.
    """
    flags = (
        getattr(args, "accounting_dir", None),
        getattr(args, "execution_class", None),
        getattr(args, "group_id", None),
    )
    if all(flag is None for flag in flags):
        return {}
    if not all(flags) or not str(flags[2]).strip():
        parser.error(
            "Measured runs need --accounting-dir, --execution-class and a nonempty --group-id"
        )
    try:
        recorder = accounting.recorder_for(args.accounting_dir, args.execution_class)
        factory = task_factory(arm, args.group_id, origin=origin, fixtures=fixtures)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return {"recorder": recorder, "task_factory": factory}
