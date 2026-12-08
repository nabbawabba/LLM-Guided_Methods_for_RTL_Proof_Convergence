"""Run a bounded connected helper flow through isolated Jasper sessions."""

import argparse
from contextlib import contextmanager
from dataclasses import asdict
import fcntl
import json
from pathlib import Path
import re
import tempfile

from . import accounting, gate, generation, helper_feedback, runner, serv_helper
from .generation import GenerationRequest, digest, interpret, json_bytes, parse_candidate


MAX_ROUNDS = 2
MAX_CANDIDATES = 2
MAX_TRACE_BYTES = 65536
MAX_TRACE_NAMES = 128
IDENTIFIER = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")

NAMING_RULE = (
    "In expression and signals, name every signal by its path relative to the elaborated top: "
    "omit the top component itself and keep the remaining instance path, separated by periods. "
    "Constant bit or part selects of a declared vector are allowed."
)
PROPERTY_NAMESPACE_NOTE = (
    "The original target is a property identifier. Property identifiers live in a different "
    "namespace from signal expressions and can carry an <embedded>:: prefix and the top name. "
    "Never use a property identifier, an <embedded>:: prefix or the top name as a signal path."
)
TRACE_NAMESPACE_NOTE = (
    "The waveform declares full scope-qualified names so that trace rows can be identified. "
    "Those declaration names are not directly pasteable into a tool expression: the leading "
    "elaborated-top component must be removed first."
)
MAPPING_NOTE = (
    "Exact-prefix rewrites of names this waveform itself declares. The design can contain other "
    "legal signals, so this is neither a list of available signals nor a recommendation."
)
VALIDATION_NOTE = (
    "The tool elaborates the returned text unchanged; nothing is normalized or rewritten for "
    "you. A path the tool cannot resolve is a parse or elaboration error, for example ENL002 "
    "'Unable to find signal'. That is not a counterexample and does not refute the invariant."
)


def clean_result(result):
    return (
        result.get("outcome") == "completed" and result.get("returncode") == 0
        and not any(result.get(key) for key in ("error", "artifact_errors", "retained_slot", "sources_changed"))
        and all(isinstance(event, dict) and event.get("event") != "tool_error"
                for event in result["events"])
    )


def events_of(result, event_type):
    return [event for event in result["events"] if event.get("event") == event_type]


def verdict(result, target, kind, *, helper=False):
    if not clean_result(result):
        return "error"
    records = [event for event in events_of(result, "property")
               if event.get("property") == target and event.get("query_kind") == kind]
    if len(records) != 1:
        return "error"
    event = records[0]
    reason = event.get("raw_reason")
    if reason in {"overconstrained", "failed", "aborted", "no_properties"}:
        return "error"
    if (
        event.get("sst") != "0" or event.get("helper") != ("1" if helper else "0")
        or event.get("target_bound") != "0"
        or event.get("status") != event.get("validity_status")
        or event.get("raw_reason") not in {"proven", "cex", "determined", "time_limit", "per_property_time_limit"}
    ):
        return "inconclusive"
    status = event.get("status")
    if status == "proven" and reason in {"proven", "determined"}:
        return "proven"
    if (
        status == "cex" and reason in {"cex", "determined"} and event.get("trace_id")
        and re.fullmatch(r"[1-9][0-9]*", event.get("trace_length", ""))
    ):
        return "refuted"
    return "inconclusive"


def checked_selection(result, candidates):
    admitted = {candidate.id for candidate in candidates}
    selected = [event.get("property") for event in events_of(result, "selected_helper")]
    if (
        any(not isinstance(name, str) or name not in admitted for name in selected)
        or len(set(selected)) != len(selected)
        or any(verdict(result, name, "independent_recheck") != "proven" for name in selected)
    ):
        raise ValueError("Jasper selected a helper without independent fresh proof evidence")
    return selected


def declared_trace_paths(text):
    """Collect scope-qualified $var names from a VCD declaration header only."""
    scope = []
    paths = []
    for line in text.splitlines():
        words = line.strip().split()
        if not words:
            continue
        if words[0] == "$scope":
            # Exactly "$scope <type> <name> $end"; any other shape stays unread.
            if len(words) != 4 or words[3] != "$end":
                raise ValueError("malformed VCD scope declaration")
            scope.append(words[2])
        elif words[0] == "$upscope":
            if not scope:
                raise ValueError("unbalanced VCD scope declaration")
            scope.pop()
        elif words[0] == "$var":
            # "$var <type> <size> <id> <name> [<range>] $end" only.
            if len(words) not in (6, 7) or words[-1] != "$end":
                raise ValueError("malformed VCD variable declaration")
            paths.append(".".join(scope + [words[4]]))
        elif words[0] == "$enddefinitions":
            return paths
    raise ValueError("VCD declarations are incomplete")


def expression_name_map(paths, top):
    """Rewrite declared trace names only where one exact top prefix is unambiguous."""
    unique = sorted(set(paths))
    prefix = top + "."
    if not unique:
        return None, "omitted_no_declarations"
    if len(unique) > MAX_TRACE_NAMES:
        return None, "omitted_more_declarations_than_the_metadata_limit"
    if any(not path.startswith(prefix) for path in unique):
        return None, "omitted_declarations_outside_the_elaborated_top"
    mapping = {path: path[len(prefix):] for path in unique}
    if len(set(mapping.values())) != len(mapping) or not all(mapping.values()):
        return None, "omitted_ambiguous_relative_names"
    return mapping, "exact_prefix_verified"


def signal_naming(top, target, trace_text):
    """State the exact expression namespace for one connected elaboration.

    Declarative metadata only: it adds no example invariant, synthesizes no
    alias, parses no RTL and never rewrites a candidate.
    """
    try:
        mapping, status = expression_name_map(declared_trace_paths(trace_text), top)
    except ValueError as problem:
        mapping, status = None, "omitted_unreadable_declarations: %s" % problem
    return {
        "elaborated_top": top,
        "expression_namespace": "top_relative_signal_paths",
        "rule": NAMING_RULE,
        "property_namespace": {"original_target": target, "note": PROPERTY_NAMESPACE_NOTE},
        "trace_names": {
            "kind": "vcd_declaration_scopes",
            "note": TRACE_NAMESPACE_NOTE,
            "remove_leading_prefix": top + ".",
            "trace_to_expression_names": mapping,
            "mapping_status": status,
            "mapping_note": MAPPING_NOTE,
        },
        "validation": VALIDATION_NOTE,
    }


SST_QUERY = """
set reason [prove -property $target -force -sst 2 -time_limit ${sst_seconds}s]
civ::record $target sst $reason
foreach id [get_property_info -list trace_id $target] {
    if {![string is integer -strict $id]} {continue}
    set info [get_trace_info $id]
    if {[dict get $info tag] ne "SST"} {continue}
    visualize -violation -property $target -trace_id $id
    visualize -save -vcd cti.vcd -force
    civ::emit [dict create event trace trace_id $id tag SST waveform cti.vcd]
    break
}
"""

RECHECK_HELPERS = """
set selected {}
foreach candidate $candidates {
    lassign $candidate name expression
    assert -name $name $expression
    set reason [prove -property $name -time_limit ${recheck_seconds}s]
    civ::record $name independent_recheck $reason
    set info [get_property_info $name]
    if {($reason ne "proven") || ([dict get $info validity_status] ne "proven")
        || ([dict get $info target_bound] ne "0")
        || ([dict get $info sst] ne "0") || ([dict get $info helper] ne "0")} {continue}
    lappend selected $name
}
if {[llength $selected]} {
    foreach name $selected {
        assert -set_helper $name
        if {[get_property_info -list status $name] ne "proven"} {
            error "Registering $name invalidated its proof"
        }
        civ::emit [dict create event selected_helper property $name]
    }
}
"""

FINAL_QUERY = """
if {[llength $selected]} {
    set_prove_time_limit ${target_retry_seconds}s
    civ::emit [dict create event proof_policy prove_time_limit [get_prove_time_limit] engine_mode [get_engine_mode]]
    set reason [prove -property [list $target {*}$selected]]
    civ::record $target initialized_with_helpers $reason
}
"""


CANDIDATE_CEX = """
if {$reason eq "cex"} {
    set ids [get_property_info -list trace_id $candidate_name]
    if {[llength $ids] == 1 && [string is integer -strict [lindex $ids 0]]} {
        set id [lindex $ids 0]
        if {[catch {
            set info [get_trace_info $id]
            if {[dict exists $info tag] && [dict get $info tag] eq ""} {
                visualize -violation -property $candidate_name -trace_id $id
                visualize -save -vcd helper-cex.vcd -force
                civ::emit [dict create event helper_cex_trace property $candidate_name query_kind independent trace_id $id tag "" waveform helper-cex.vcd]
            }
        } problem]} {
            civ::emit [dict create event helper_cex_export_error property $candidate_name message $problem]
        }
    }
}
"""


def support_fingerprints(workspace, prepared_serv=False):
    support = Path(__file__).resolve().parents[2] / "support/civ.tcl"
    launchers = [Path(module.__file__).resolve() for module in (runner, gate, generation, helper_feedback)]
    paths = (workspace / "cadencerc", support, Path(__file__).resolve(), *launchers)
    if prepared_serv:
        paths += serv_helper.support_paths()
    return {str(path): digest(path.read_bytes()) for path in paths}


# independent: each helper alone. assume_proven: earlier-round helpers re-proved and
# registered first. joint: also try the conjunction of admitted + undetermined helpers.
HELPER_MODES = frozenset({"independent", "assume_proven", "joint"})

PRIOR_HELPERS = """
foreach prior $prior_helpers {
    lassign $prior name expression
    assert -name $name $expression
    set reason [prove -property $name -time_limit ${recheck_seconds}s]
    civ::emit [dict create event assumed_helper property $name reason $reason]
    if {($reason ne "proven") || ([get_property_info -list status $name] ne "proven")} {
        error "Prior helper $name did not re-prove; refusing to assume it"
    }
    assert -set_helper $name
}
"""

RECHECK_HELPERS_INCREMENTAL = """
set selected {}
foreach candidate $candidates {
    lassign $candidate name expression
    assert -name $name $expression
    set reason [prove -property $name -time_limit ${recheck_seconds}s]
    civ::record $name independent_recheck $reason
    set info [get_property_info $name]
    if {($reason ne "proven") || ([dict get $info validity_status] ne "proven")
        || ([dict get $info target_bound] ne "0")
        || ([dict get $info sst] ne "0") || ([dict get $info helper] ne "0")} {continue}
    lappend selected $name
    assert -set_helper $name
    if {[get_property_info -list status $name] ne "proven"} {
        error "Registering $name invalidated its proof"
    }
    civ::emit [dict create event selected_helper property $name]
}
"""

CASE_BUDGET_KEYS = frozenset({"candidate", "recheck", "sst", "target_retry"})
CASE_SETTING_LIMITS = {"watchdog_seconds": 3600, "engine_jobs": 8, "queue_timeout_seconds": 3600}


def check_case_limits(case):
    budgets = case.get("budgets", {})
    if not isinstance(budgets, dict) or budgets.keys() - CASE_BUDGET_KEYS or any(
        type(value) is not int or not 1 <= value <= 1800 for value in budgets.values()
    ):
        raise ValueError("Case budgets must map candidate/recheck/sst/target_retry to 1..1800 seconds")
    settings = case.get("settings", {})
    if not isinstance(settings, dict) or settings.keys() - CASE_SETTING_LIMITS.keys() or any(
        type(value) is not int or not 1 <= value <= CASE_SETTING_LIMITS[key] for key, value in settings.items()
    ):
        raise ValueError("Case settings must be watchdog_seconds, engine_jobs (1..8) or queue_timeout_seconds")


def script_for(job, case, phase, candidates=(), prior=()):
    prepared_serv = case.get("adapter") == serv_helper.ADAPTER
    if prepared_serv:
        target = case["target"]
        lines = serv_helper.tcl_load(job, case)
    else:
        target = f"{case['top']}.{case['target']}"
        lines = [
            "analyze -sv " + runner.tcl_string(job / "rtl.sv"),
            "elaborate -top " + case["top"],
            "clock " + case["clock"],
            "reset -expression " + case["reset"],
            f"set expected {{<embedded>::{target}}}",
            'if {[get_property_list -include {type assert}] ne $expected} {',
            '    error "Unexpected connected assertion inventory"',
            '}',
        ]
    lines.extend([
        'set_proven_directive true',
        'set_engine_mode auto',
        'civ::limits',
        'civ::emit [dict create event helper_flow_policy engine_mode [get_engine_mode]]',
        "set target " + runner.tcl_string(target),
    ])
    budgets = case.get("budgets", {})
    lines.extend(
        f"set {phase_name}_seconds {budgets.get(phase_name, 5):g}"
        for phase_name in ("candidate", "recheck", "sst", "target_retry")
    )
    if phase == "initial":
        budget = budgets.get("initial", case.get("initial_prove_seconds", 5))
        if prepared_serv:
            lines.extend([
                f"set_prove_time_limit {budget:g}s",
                'civ::emit [dict create event proof_policy prove_time_limit [get_prove_time_limit] '
                'engine_mode [get_engine_mode]]',
                "civ::prove $target initialized",
            ])
        else:
            lines.append(f"civ::prove $target initialized -time_limit {budget}s")
    elif phase == "candidate":
        candidate, = candidates
        if prior:
            lines.append("set prior_helpers {}")
            for helper in prior:
                lines.append(f"lappend prior_helpers [list {helper.id} {{{helper.expression}}}]")
            lines.append(PRIOR_HELPERS)
        lines.extend([
            f"set candidate_name {candidate.id}",
            f"assert -name $candidate_name {{{candidate.expression}}}",
            "set reason [civ::prove $candidate_name independent -time_limit ${candidate_seconds}s]",
            CANDIDATE_CEX,
        ])
    elif phase in {"sst", "final"}:
        lines.append("set candidates {}")
        for candidate in candidates:
            lines.append(f"lappend candidates [list {candidate.id} {{{candidate.expression}}}]")
        incremental = case.get("helper_mode") == "assume_proven" and phase == "final"
        lines.append(RECHECK_HELPERS_INCREMENTAL if incremental else RECHECK_HELPERS)
        # SST selects P only. Registered helpers are passive during the step query.
        lines.append(SST_QUERY if phase == "sst" else FINAL_QUERY)
    else:
        raise ValueError(f"Unknown proof phase: {phase}")
    if prepared_serv:
        lines.append("report -json -file helper-native.json")
    return "\n".join(lines) + "\n"


@contextmanager
def lock_job(job):
    with (job / ".lock").open("a") as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


class Flow:
    def __init__(self, job, workspace_root=None, recorder=None, task_factory=None):
        """One helper flow, optionally measured.

        ``recorder`` and ``task_factory`` are opt-in accounting only. Without an
        enabled recorder this flow behaves exactly as before: the same runner
        call with the same arguments, the same scripts, budgets, state and
        reports, and no accounting object, read or write. The factory is
        supplied by the controller that owns the semantics, so this generic flow
        hardcodes none; it is called with keywords ``phase``, ``candidates``,
        ``state``, ``script_sha256`` and ``target`` and must return a
        ``civ.accounting.TaskMeta`` for a Jasper task.
        """
        self.job = Path(job).resolve()
        self.workspace_root = workspace_root
        self.recorder = recorder
        self.task_factory = task_factory
        self.state = None

    def task_metadata(self, phase, candidates, script_sha256):
        """Build and validate this call's metadata before any native launch."""
        if self.recorder is None or not self.recorder.enabled:
            return None
        if self.task_factory is None:
            raise ValueError("Accounting needs a task metadata factory for this flow")
        meta = self.task_factory(
            phase=phase, candidates=tuple(candidates), state=self.state,
            script_sha256=script_sha256, target=self.target,
        )
        if not isinstance(meta, accounting.TaskMeta) or meta.backend != "jasper":
            raise ValueError("A task metadata factory must return a Jasper TaskMeta")
        return meta

    def checkpoint(self):
        path = self.job / "state.json"
        temporary = path.with_suffix(".tmp")
        temporary.write_bytes(json_bytes(self.state))
        temporary.replace(path)

    def check_snapshot(self):
        state = self.state
        context = state["context"]
        if self.workspace_root and Path(self.workspace_root).resolve() != Path(context["workspace_root"]):
            raise ValueError("Workspace does not match the pinned proof context")
        if digest(json_bytes(context)) != state["context_sha256"]:
            raise ValueError("The connected proof context or source changed")
        workspace = Path(context["workspace_root"])
        case = context["case"]
        prepared_serv = case.get("adapter") == serv_helper.ADAPTER
        if support_fingerprints(workspace, prepared_serv) != context["support_files"]:
            raise ValueError("Proof support file changed or the active checkout differs")
        if prepared_serv:
            return serv_helper.check_prepared(self.job, case)
        source = (self.job / "rtl.sv").read_bytes()
        if digest(source) != context["source_sha256"]:
            raise ValueError("The connected proof context or source changed")
        return source

    def query(self, phase, candidates=(), prior=()):
        self.check_snapshot()
        case = self.state["context"]["case"]
        query_dir = Path(tempfile.mkdtemp(prefix=f"{phase}-", dir=self.job))
        script = query_dir / "run.tcl"
        source = script_for(self.job, case, phase, candidates, prior)
        script.write_text(source, encoding="utf-8")
        settings = case.get("settings", {})
        # Refused before the launch when the declared metadata is impossible.
        meta = self.task_metadata(phase, candidates, digest(source.encode()))
        arguments = {
            "script": script, "label": f"helper-flow-{phase}",
            "timeout": settings.get("watchdog_seconds", 35),
            "jobs": settings.get("engine_jobs", 1),
            "workspace_root": self.state["context"]["workspace_root"],
            "queue_timeout": settings.get("queue_timeout_seconds", 300),
        }
        if meta is None:
            result = runner.run(**arguments)
        else:
            result, _ = accounting.record_native(
                self.recorder, runner.run, meta, **arguments)
        if case.get("adapter") == serv_helper.ADAPTER and clean_result(result):
            try:
                version = serv_helper.check_native(result, case, phase)
                pinned = self.state.setdefault("jasper_version", version)
                if version != pinned:
                    raise ValueError("Jasper version changed across SERV helper phases")
            except (OSError, ValueError) as exc:
                result = dict(result, artifact_errors=[str(exc)])
        evidence = dict(result)
        evidence["phase"] = phase
        evidence["context_sha256"] = self.state["context_sha256"]
        evidence["script"] = str(script)
        evidence["script_sha256"] = digest(source.encode())
        (query_dir / "result.json").write_bytes(json_bytes(evidence))
        self.state["queries"].append({"phase": phase, "record": str(query_dir / "result.json"),
                                      "run_id": result["run_id"]})
        self.check_snapshot()
        self.checkpoint()
        return result

    @property
    def target(self):
        case = self.state["context"]["case"]
        if case.get("adapter") == serv_helper.ADAPTER:
            return case["target"]
        return f"{case['top']}.{case['target']}"

    def finish(self, status):
        self.state.update(stage="finished", verdict=status)
        self.checkpoint()
        return self.state

    def try_joint(self, record, undetermined):
        state = self.state
        parts = self.admitted() + list(undetermined)
        if len(parts) < 2:
            return
        signals = sorted({name for part in parts for name in part.signals})
        try:
            joint = parse_candidate({
                "id": f"h_joint_{state['round']}",
                "expression": " && ".join(f"({part.expression})" for part in parts),
                "rationale": "Conjunction of " + ", ".join(part.id for part in parts),
                "signals": signals,
            })
        except ValueError as exc:
            record["helpers"].append({"id": f"h_joint_{state['round']}", "verdict": "not_formed", "error": str(exc)})
            return
        result = self.query("candidate", [joint])
        outcome = verdict(result, joint.id, "independent")
        record["helpers"].append({
            "id": joint.id, "expression": joint.expression, "verdict": outcome, "run_id": result["run_id"],
            "joint_of": [part.id for part in parts],
            "feedback": helper_feedback.read_candidate_feedback(result, joint.id),
        })
        if outcome == "proven":
            obj = asdict(joint)
            obj["signals"] = list(joint.signals)
            state["admitted_helpers"].append({
                "candidate": obj, "context_sha256": state["context_sha256"],
                "run_id": result["run_id"], "round": state["round"],
            })
        self.checkpoint()

    def admitted(self):
        records = self.state["admitted_helpers"]
        if any(record["context_sha256"] != self.state["context_sha256"] for record in records):
            raise ValueError("An admitted helper belongs to a different proof context")
        return [parse_candidate(record["candidate"]) for record in records]

    def request(self):
        state = self.state
        state["round"] += 1
        admitted = self.admitted()
        result = self.query("sst", admitted)
        if not clean_result(result):
            return self.finish("error")
        sst_helpers = checked_selection(result, admitted)
        traces = events_of(result, "trace")
        if len(traces) != 1 or traces[0].get("tag") != "SST":
            return self.finish("inconclusive")
        trace = traces[0]
        targets = [
            event for event in events_of(result, "property")
            if event.get("property") == self.target and event.get("query_kind") == "sst"
        ]
        if (
            len(targets) != 1 or targets[0].get("sst") != "1"
            or trace.get("waveform") != "cti.vcd" or not trace.get("trace_id")
            or trace["trace_id"] not in targets[0].get("trace_id", "").split()
        ):
            return self.finish("error")
        wave = Path(result["run_dir"]) / "cti.vcd"
        with wave.open("rb") as stream:
            data = stream.read(MAX_TRACE_BYTES + 1)
        if not data or len(data) > MAX_TRACE_BYTES:
            state["trace_issue"] = {
                "kind": "waveform_too_large" if data else "empty_waveform",
                "waveform": str(wave), "bytes": wave.stat().st_size,
                "limit_bytes": MAX_TRACE_BYTES,
            }
            return self.finish("inconclusive")
        context = state["context"]
        case = context["case"]
        snapshot = self.check_snapshot()
        if case.get("adapter") == serv_helper.ADAPTER:
            model_context = serv_helper.generation_context(self.job, case)
        else:
            model_context = {
                "sources": {"rtl.sv": snapshot.decode("utf-8")},
                "environment": "Embedded RTL assumptions and the declared Jasper reset expression",
                "reset": case["reset"],
            }
        trace_text = data.decode("utf-8")
        request = GenerationRequest.create(
            instructions=(
                "Suggest at most two unproved single-cycle invariants that might block the SST trace. "
                "Return JSON with a candidates array, each candidate containing id (h_ prefix), "
                "expression, rationale and signals. Keep the RTL, environment and original target fixed. "
                "Write every signal path exactly as context.signal_naming requires: relative to the "
                "elaborated top, keeping any nested instance path. Do not use a property identifier, "
                "an <embedded>:: prefix or the top name as a signal path. The tool checks the exact "
                "text you return and rewrites nothing."
            ),
            context={
                **model_context,
                "target": self.target,
                "clock": case["clock"],
                "signal_naming": signal_naming(case["top"], self.target, trace_text),
                "trace": {"vcd": trace_text, "trace_id": trace["trace_id"],
                          "tag": "SST", "run_id": result["run_id"]},
                "context_sha256": state["context_sha256"],
                "prior_helper_checks": [helper for attempt in state["attempts"] for helper in attempt["helpers"]],
                "sst_helpers": sst_helpers,
                "mode": state["mode"],
            },
            max_candidates=MAX_CANDIDATES,
        )
        request_path = self.job / f"request-{state['round']}.json"
        with request_path.open("xb") as stream:
            stream.write(request.payload)
        state.update(stage="awaiting_response", request=str(request_path), request_sha256=digest(request.payload))
        self.checkpoint()
        return state

    def start(self, case_file, diagnostic=False):
        path = Path(case_file).resolve(strict=True)
        case = json.loads(path.read_text(encoding="utf-8"))
        required = {"rtl", "top", "target", "clock", "reset"}
        if not isinstance(case, dict) or not required <= case.keys() or (
            case.keys() - required - {"initial_prove_seconds", "budgets", "settings", "helper_mode"}
        ):
            raise ValueError("Case requires rtl, top, target, clock and reset")
        budget = case.get("initial_prove_seconds", 5)
        if type(budget) is not int or not 1 <= budget <= 5:
            raise ValueError("Initial proof budget must be an integer from 1 to 5 seconds")
        check_case_limits(case)
        if case.get("helper_mode", "independent") not in HELPER_MODES:
            raise ValueError(f"helper_mode must be one of {sorted(HELPER_MODES)}")
        for key in required - {"rtl"}:
            if not isinstance(case[key], str) or IDENTIFIER.fullmatch(case[key]) is None:
                raise ValueError(f"Invalid {key} identifier")
        if not isinstance(case["rtl"], str) or Path(case["rtl"]).name != case["rtl"]:
            raise ValueError("Case RTL must name one self-contained file beside the manifest")
        rtl = (path.parent / case["rtl"]).read_bytes()
        if not rtl or re.search(rb"`include\b", rtl):
            raise ValueError("The helper flow requires one self-contained RTL source")
        workspace = Path(self.workspace_root).resolve() if self.workspace_root else runner.find_workspace(self.job / "rtl.sv")
        context = {"case": case, "source_sha256": digest(rtl), "workspace_root": str(workspace),
                   "support_files": support_fingerprints(workspace),
                   "environment": "embedded_assumes_positive_reset_expression",
                   "scope": "connected_unbounded_initialized"}
        self.job.mkdir(parents=True, exist_ok=False)
        with lock_job(self.job):
            (self.job / "rtl.sv").write_bytes(rtl)
            return self.start_proofs(context, diagnostic)

    def start_serv(self, cill_exp, selected, diagnostic=False):
        if selected not in serv_helper.TARGETS:
            raise ValueError("Select one SERV original target: rd or pc")
        self.job.mkdir(parents=True, exist_ok=False)
        with lock_job(self.job):
            return self.start_proofs(self.prepare_serv_context(cill_exp, selected), diagnostic)

    def prepare_serv_context(self, cill_exp, selected):
        workspace = (
            Path(self.workspace_root).resolve()
            if self.workspace_root else runner.find_workspace(self.job / "rtl.sv")
        )
        case = serv_helper.prepare(
            self.job, cill_exp, selected, max_fresh_helpers=MAX_ROUNDS * MAX_CANDIDATES,
        )
        return {
            "case": case, "source_sha256": case["source_sha256"],
            "workspace_root": str(workspace),
            "support_files": support_fingerprints(workspace, True),
            "environment": case["environment_sha256"],
            "scope": "connected_unbounded_initialized",
        }

    def initialize_state(self, context, mode):
        self.state = {
            "schema_version": 1, "stage": "running", "round": 0,
            "mode": mode, "context": context, "context_sha256": digest(json_bytes(context)),
            "queries": [], "attempts": [], "admitted_helpers": [],
        }
        self.checkpoint()

    def start_proofs(self, context, diagnostic):
        self.initialize_state(context, "capability_diagnostic" if diagnostic else "normal")
        initial = verdict(self.query("initial"), self.target, "initialized")
        self.state["initial_verdict"] = initial
        if initial in {"refuted", "error"} or (initial == "proven" and not diagnostic):
            return self.finish(initial)
        return self.request()

    def read_state(self):
        return json.loads((self.job / "state.json").read_text(encoding="utf-8"))

    def public_status(self, state=None):
        state = self.read_state() if state is None else state
        awaiting = state["stage"] == "awaiting_response"
        status = {
            "status": state["stage"],
            "job_dir": str(self.job),
            "request_path": state.get("request") if awaiting else None,
            "request_sha256": state.get("request_sha256") if awaiting else None,
            "round": state["round"],
            "mode": state["mode"],
            "case": state["context"]["case"],
            "context_sha256": state["context_sha256"],
            "initial_verdict": state.get("initial_verdict"),
            "verdict": state.get("verdict"),
        }
        if "trace_issue" in state:
            status["trace_issue"] = state["trace_issue"]
        case = state["context"]["case"]
        if case.get("adapter") == serv_helper.ADAPTER:
            status.update(serv_helper.target_status(case, state))
        return status

    def resume(self, response_file, request_sha256, response_origin="offline-fixture"):
        with lock_job(self.job):
            self.state = self.read_state()
            self.check_snapshot()
            state = self.state
            if state["stage"] != "awaiting_response" or not 1 <= state["round"] <= MAX_ROUNDS:
                raise ValueError("The job is not waiting for a candidate response")
            payload = Path(state["request"]).read_bytes()
            if digest(payload) != state["request_sha256"] or request_sha256 != state["request_sha256"]:
                raise ValueError("Response must bind to the exact current generation request hash")
            request = GenerationRequest(payload, MAX_CANDIDATES)
            response = Path(response_file).read_bytes()
            generated = interpret(request, response, "persisted-response", 0.0)
            attempt = Path(tempfile.mkdtemp(prefix=f"round-{state['round']}-", dir=self.job))
            generated.write_evidence(attempt / "generation")
            record = {"round": state["round"], "generation": str(attempt / "generation"),
                      "response_origin": response_origin, "helpers": [], "selected": []}
            state["attempts"].append(record)
            state["stage"] = "processing_response"
            self.checkpoint()
            if generated.outcome != "generated":
                return self.finish("inconclusive")

            # A process failure leaves this round in processing_response for inspection.
            existing = {candidate.id: candidate for candidate in self.admitted()}
            undetermined = []
            for candidate in generated.candidates:
                helper = {"id": candidate.id, "expression": candidate.expression}
                if candidate.id in existing:
                    same = existing[candidate.id].expression == candidate.expression
                    helper["verdict"] = "already_proven" if same else "conflicting_id"
                    record["helpers"].append(helper)
                    continue
                prior = ()
                if self.state["context"]["case"].get("helper_mode") == "assume_proven":
                    prior = tuple(
                        parse_candidate(entry["candidate"]) for entry in state["admitted_helpers"]
                        if entry.get("round", 0) < state["round"]
                    )
                result = self.query("candidate", [candidate], prior)
                outcome = verdict(result, candidate.id, "independent")
                helper.update(
                    verdict=outcome, run_id=result["run_id"],
                    feedback=helper_feedback.read_candidate_feedback(result, candidate.id),
                )
                record["helpers"].append(helper)
                if outcome == "inconclusive":
                    undetermined.append(candidate)
                if outcome == "proven":
                    obj = asdict(candidate)
                    obj["signals"] = list(candidate.signals)
                    state["admitted_helpers"].append({
                        "candidate": obj, "context_sha256": state["context_sha256"],
                        "run_id": result["run_id"], "round": state["round"],
                    })
                self.checkpoint()

            if self.state["context"]["case"].get("helper_mode") == "joint" and undetermined:
                self.try_joint(record, undetermined)

            admitted = self.admitted()
            if admitted:
                result = self.query("final", admitted)
                if not clean_result(result):
                    return self.finish("error")
                selected = checked_selection(result, admitted)
                record["selected"] = selected
                if selected:
                    outcome = verdict(result, self.target, "initialized_with_helpers")
                    if outcome in {"proven", "refuted", "error"}:
                        return self.finish(outcome)
            if state["round"] < MAX_ROUNDS and state["mode"] == "normal":
                return self.request()
            return self.finish("inconclusive")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    start = subparsers.add_parser("start")
    sources = start.add_mutually_exclusive_group(required=True)
    sources.add_argument("--case")
    sources.add_argument("--serv-cill-exp", help="Existing CIll Git clone for the pinned SERV ADD")
    start.add_argument("--target", choices=sorted(serv_helper.TARGETS))
    start.add_argument("--diagnostic", action="store_true")
    resume = subparsers.add_parser("resume")
    resume.add_argument("--response", required=True)
    resume.add_argument("--request-sha256", required=True)
    resume.add_argument("--response-origin", default="offline-fixture")
    status = subparsers.add_parser("status")
    for subparser in (start, resume, status):
        subparser.add_argument("--job", required=True)
        subparser.add_argument("--workspace-root")
    args = parser.parse_args()
    flow = Flow(args.job, args.workspace_root)
    try:
        if args.command == "start":
            if args.serv_cill_exp:
                state = flow.start_serv(args.serv_cill_exp, args.target, args.diagnostic)
            elif args.target:
                raise ValueError("--target is only used with --serv-cill-exp")
            else:
                state = flow.start(args.case, args.diagnostic)
        elif args.command == "resume":
            state = flow.resume(args.response, args.request_sha256, args.response_origin)
        else:
            print(json.dumps(flow.public_status()))
            return 0
    except (ValueError, OSError) as error:
        parser.exit(1, f"Helper flow failed: {error}\n")
    print(json.dumps(flow.public_status(state)))
    return int(state.get("verdict") == "error")


if __name__ == "__main__":
    raise SystemExit(main())
