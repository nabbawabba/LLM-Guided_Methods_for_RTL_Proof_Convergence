"""Shared SERV CTI/helper native operations: SST query, selected projection, CTI witness,
empty-init gate context checks, strict native status, provider binding and once-only stages.

Extracted once from the natively accepted external probes (SST 15, projection 18, gate 21,
local-helper 24/26) so that the M1 consumer and the connected global flows share one
implementation. Everything here renders Tcl text or reads native records; nothing launches
except `launch`, which makes one runner call with a fixed budget.
"""

import hashlib
import json
import os
from pathlib import Path
import re

from . import blocking as blk
from . import experiments, helper_flow, model_evidence, runner
from . import serv_hierarchy as h
from . import serv_hierarchy_native as native
from . import serv_hierarchy_request as bridge
from .generation import HELPER_CANDIDATES, digest, json_bytes

PENDING_REASONS = ("time_limit", "per_property_time_limit")
SST_ERRORS = ("overconstrained", "failed", "aborted", "no_properties")
SST_PREFIX_FRAMES = 1        # SST2: the induction hypothesis holds on frame 0 only
SST_DEPTH = 2                # the shared query's `-sst 2`; an opt-in depth k has prefix frames 0..k-2
SST_DEPTHS = tuple(range(2, 7))
SST_FLAG = "-sst 2 "


def sst_depth(depth):
    """A supported SST depth (an int in SST_DEPTHS); its induction prefix is depth - 1 frames."""
    if type(depth) is not int or depth not in SST_DEPTHS:
        raise Refused(f"SST depth must be an int in {SST_DEPTHS[0]}..{SST_DEPTHS[-1]}, not {depth!r}")
    return depth


def prefix_frames_of(depth):
    return sst_depth(depth) - 1
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")
TESTBENCH_BIT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\[[0-9]+\])?")
READBACKS = ("loaded", "effective", "final")
BUDGET = native.BUDGETS["consumer"]           # 60 s prove limit, jobs 2, watchdog 150 s
LIMIT = BUDGET["limits"]["consumer"]
ROSTER = ("civ::emit [dict create event cti_rosters asserts [get_property_list -include {type assert}] "
          "assumes [get_property_list -include {type assume}]]")
INIT_PROC = [
    "proc civ_cti_init {phase} {",
    "    foreach {civ_cmd civ_list} {{-x_value -bit_blast} x {-all -bit_blast} all} {",
    "        foreach civ_entry [get_reset_info {*}$civ_cmd] {",
    "            lassign $civ_entry civ_s civ_v",
    "            civ::emit [dict create event cti_init phase $phase list $civ_list signal $civ_s value $civ_v]",
    "        }",
    "    }",
    "}",
]


class Refused(ValueError):
    pass


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def embedded(name):
    return f"{native.NATIVE_TASK}::{name}"


def operands(target):
    """Top-relative signal names of one original target's guarded violation."""
    return list(dict.fromkeys(IDENT.findall(h.VIOLATIONS[target])))


# --- SST query and its exports ------------------------------------------------------

def sst_query(depth=SST_DEPTH):
    """The shared SST step query; a non-default depth changes only its `-sst` argument."""
    query = helper_flow.SST_QUERY
    if sst_depth(depth) == SST_DEPTH:
        return query
    if query.count(SST_FLAG) != 1:
        raise Refused("The shared SST query does not carry exactly one -sst 2 argument")
    return query.replace(SST_FLAG, f"-sst {depth} ")


STATE_INSTANCE = "wrapper.uut"   # the DUT instance whose flops the opt-in state export adds (Stage AP remedy R1)


def state_flop_lines(instance=STATE_INSTANCE):
    """Opt-in (Stage AP R1): add every flop Jasper itself lists under `instance` to the open violation view.

    Why it is needed: `visualize -save -vcd` writes only the analysis region under the default trace optimization
    `ar` (Jasper command reference, set_trace_optimization and visualize -save -vcd), so a register outside the
    target's analysis region is neither shown nor, since the request vocabulary is read from the export, allowed.
    The list comes from `get_design_info -instance <instance> -list flop`; names with an index select (array
    elements, e.g. a register-file memory) are skipped because the request vocabulary never admits array elements.
    A flop that cannot be added is counted, never fatal. The trace and the SST query are unchanged."""
    return ["        set civ_state {}",
            f"        foreach civ_sig [get_design_info -instance {instance} -list flop -silent] {{",
            "            if {![regexp {\\[} $civ_sig]} {lappend civ_state $civ_sig}",
            "        }",
            "        set civ_state_failed {}",
            "        foreach civ_sig $civ_state {if {[catch {visualize -add_sig $civ_sig}]} "
            "{lappend civ_state_failed $civ_sig}}",
            f"        civ::emit [dict create event sst_state_flops instance {instance} added [llength $civ_state] "
            "failed [llength $civ_state_failed] first_failed [lrange $civ_state_failed 0 9]]"]


def sst_lines(property_name, signals, seconds=LIMIT, depth=SST_DEPTH, state_flops=False):
    """The shared SST step query (unchanged at the default depth), then the same SST trace with `signals` added.

    `state_flops` (opt-in, default off: the lines are then byte-identical) also adds every non-array flop of the
    DUT instance to that export (state_flop_lines)."""
    return [f"set target {{{property_name}}}", f"set sst_seconds {seconds:g}",
            *sst_query(depth).strip("\n").splitlines(),
            "foreach civ_id [get_property_info -list trace_id $target] {",
            "    if {![string is integer -strict $civ_id]} {continue}",
            "    set civ_info [get_trace_info $civ_id]",
            '    if {[dict get $civ_info tag] ne "SST"} {continue}',
            "    civ::emit [dict create event sst_trace_info trace_id $civ_id length [dict get $civ_info length]]",
            "    if {[catch {",
            "        visualize -violation -property $target -trace_id $civ_id",
            f"        foreach civ_sig {{{' '.join(signals)}}} {{visualize -add_sig $civ_sig}}",
            *(state_flop_lines() if state_flops else []),
            "        visualize -save -vcd cti-signals.vcd -force",
            "        civ::emit [dict create event sst_signals trace_id $civ_id waveform cti-signals.vcd]",
            "    } civ_msg]} {",
            "        civ::emit [dict create event sst_signals_error trace_id $civ_id message $civ_msg]",
            "    }",
            "    break", "}"]


def sst_verdict(events, property_name, depth=SST_DEPTH):
    """(cti | no_cti | sst_pending | error | unknown, reason, trace) of one SST record; no export read.

    At a non-default depth k the trace must have at least k frames (k - 1 declared prefix frames)."""
    prefix = prefix_frames_of(depth)
    rows = property_rows(events, "sst", (property_name,))
    if len(rows) != 1:
        return "error", f"expected one SST record, saw {len(rows)}", None
    record, traces = rows[0], helper_flow.events_of({"events": events}, "trace")
    raw = record.get("raw_reason")
    if raw in SST_ERRORS or record.get("helper") != "0" or record.get("target_bound") != "0":
        return "error", f"native SST failure or non-ordinary record ({raw!r})", None
    if not traces:
        if raw in ("proven", "determined"):
            return "no_cti", "no SST-tagged trace; NOT a proof of the target", None
        if raw in PENDING_REASONS:
            return "sst_pending", "SST reached its limit without a trace", None
        return "unknown", f"no trace and unrecognized raw reason {raw!r}", None
    trace = traces[0]
    infos = [e for e in events if e.get("event") == "sst_trace_info" and e.get("trace_id") == trace.get("trace_id")]
    length = infos[0].get("length") if len(infos) == 1 else None
    if (len(traces) != 1 or trace.get("tag") != "SST" or trace.get("waveform") != "cti.vcd"
            or record.get("sst") != "1" or not trace.get("trace_id")
            or trace["trace_id"] not in str(record.get("trace_id", "")).split()):
        return "error", "the exported trace is not the single SST-tagged trace of this target", None
    if not (isinstance(length, str) and length.isdigit() and int(length) >= 2):
        return "error", f"SST trace length {length!r} is missing or shorter than two frames", None
    if int(length) < depth:
        return "error", f"SST trace length {length!r} is shorter than the declared depth {depth}", None
    return "cti", None, {"trace_id": trace["trace_id"], "length": int(length), "record_trace_ids": record["trace_id"],
                         "declared_prefix_frames": prefix}


def select_frames(text, paths, length):
    """Rising-edge raw values of exactly `paths` (testbench-qualified) with the existing reader.

    Unrequested declarations (for example RAM elements that share a base name) are never read;
    a requested duplicate, a missing or unresolved clock or another frame count still refuses.
    """
    return [{p: frame[p] for p in paths} for frame in h.vcd_samples(text, set(paths), length)]


def export_attribution(events, trace_id):
    """{export file: None when bound to this SST trace's own export event, else the reason}.

    cti-signals.vcd needs exactly one sst_signals event, of this trace and that file, and no
    sst_signals_error; cti.vcd needs this trace's own (single) trace event.
    """
    added = [e for e in events if e.get("event") == "sst_signals"]
    failed = [e for e in events if e.get("event") == "sst_signals_error"]
    bound = [e for e in events if e.get("event") == "trace" and e.get("trace_id") == trace_id
             and e.get("waveform") == "cti.vcd"]
    signals = None
    if failed:
        signals = f"the added-signal export failed natively: {[e.get('message') for e in failed]}"
    elif len(added) != 1 or added[0].get("trace_id") != trace_id or added[0].get("waveform") != "cti-signals.vcd":
        signals = f"not exactly one sst_signals event of trace {trace_id} for cti-signals.vcd: {added}"
    return {"cti-signals.vcd": signals,
            "cti.vcd": None if len(bound) == 1 else f"no single trace event of trace {trace_id} for cti.vcd"}


def usable_export(run_dir, stage_dir, length, paths, attribution, retain=False):
    """The first usable attributed export (second export preferred) for `paths`, or problems.

    An export is used only when `attribution` binds it to the SST trace and every requested
    path is declared exactly once in it (the existing header reader); a declared all-x value
    stays free, an undeclared one makes the file unusable. An unattributed file is never read.
    Only the stage's first classification passes `retain`: the chosen export is then copied,
    never over an existing file. Every other call is read-only: the chosen export must be
    retained and byte-identical to its native file; a missing or drifted copy, a retained copy
    whose native file is gone, or a retained copy no longer usable refuses, never repaired.
    """
    problems = []
    for name in ("cti-signals.vcd", "cti.vcd"):
        source, kept = Path(run_dir) / name, Path(stage_dir) / name
        if attribution.get(name) is not None:
            problems.append(f"{name}: {attribution[name]}")
            continue
        try:
            data = source.read_bytes()
        except OSError as exc:
            if not retain and kept.exists():
                raise Refused(f"{kept} is retained but its native export is gone")
            problems.append(f"{name}: {exc}")
            continue
        try:
            text = data.decode()
            declared = bridge.vcd_declarations(text, set(paths))
            undeclared = sorted(p for p in paths if not declared.get(p) or "problem" in declared[p])
            if undeclared:
                raise ValueError(f"not declared exactly once: {undeclared}")
            frames = select_frames(text, paths, length)
        except (UnicodeDecodeError, ValueError, KeyError, IndexError) as exc:
            if not retain and kept.exists():
                raise Refused(f"{kept} is retained but no longer a usable export: {exc}")
            problems.append(f"{name}: {exc}")
            continue
        if retain:
            native.write_new(kept, data)
        elif not kept.is_file():
            raise Refused(f"{kept} is not retained; a native export is never copied again")
        elif kept.read_bytes() != data:
            raise Refused(f"{kept} differs from its native export; it is never overwritten")
        return {"file": name, "sha256": digest(data), "bytes": len(data), "frames": frames}, problems
    return None, problems


# --- CTI witness ---------------------------------------------------------------------

def export_declarations(text, names):
    """{top-relative name: {width, range} or {problem}} from the export's own header (existing reader)."""
    found = bridge.vcd_declarations(text, {f"{h.TOP}.{n}" for n in names})
    return {n: found.get(f"{h.TOP}.{n}") for n in names}


def resolved(value):
    """A raw MSB-first value with at least one 0/1 bit, else None (all x/z pins nothing)."""
    return value if value is not None and set(value) & {"0", "1"} else None


def signal_for(path, known, width, declared=None):
    """A witness signal. Fully resolved values need no bit index; a partly resolved vector needs
    the export's own verified descending [msb:lsb] declaration, else it refuses (never guessed)."""
    rng = (declared or {}).get("range")
    descending = (rng is not None and (declared or {}).get("width") == width
                  and rng[0] >= rng[1] >= 0 and rng[0] - rng[1] + 1 == width)
    if width > 1 and any(set(v) - {"0", "1"} for v in known) and not descending:
        raise Refused(f"{path} is partly unknown without a verified descending declared range "
                      f"({declared}); no bit index is guessed")
    return blk.Signal(path, width, rng[1] if descending else 0)


def cti_witness(target, columns, rows, source, declarations, prefix_frames=SST_PREFIX_FRAMES):
    """uninitialized_cti over `columns` {top-relative name: [value per frame]}: `prefix_frames`
    (1 at the default SST depth; k - 1 at depth k) hypothesis frames, no anchors.

    An all-x/z value is existential and left free; a name with no resolved bit is omitted.
    `rows` (the request vocabulary) only cross-checks widths; bit indices come from
    `declarations`, the export's own header, so checker/spec operands are handled alike.
    """
    signals, unknown = [], []
    lengths = {len(col) for col in columns.values()}
    if len(lengths) != 1:
        raise Refused("Witness columns have different frame counts")
    columns = {name: [resolved(v) for v in column] for name, column in columns.items()}
    for name, column in columns.items():
        known = [v for v in column if v is not None]
        if not known:
            unknown.append(name)
            continue
        width = len(known[0])
        row = rows.get(name)
        if any(len(v) != width for v in known) or (row is not None and row.get("width") != width):
            raise Refused(f"{name} values do not match one declared width")
        signals.append(signal_for(name, known, width, declarations.get(name)))
    count = lengths.pop()
    frames = tuple({s.path: columns[s.path][i] for s in signals} for i in range(count))
    violation = h.VIOLATIONS[target]
    return blk.Witness("uninitialized_cti", tuple(signals), frames, ("",) * count, violation,
                       hypothesis=f"!({violation})", prefix_frames=prefix_frames,
                       source=dict(source, unknown=sorted(unknown)))


def helper_gate_parts(target, operand_frames, export_text, length, allowed, admitted, prefix, source,
                      assert_prefix):
    """The published (m1-shared-gate-api51) gate assembly at the default SST depth (one prefix frame)."""
    return gate_parts_at(target, operand_frames, export_text, length, allowed, admitted, prefix, source,
                         assert_prefix, SST_PREFIX_FRAMES)


def gate_parts_at(target, operand_frames, export_text, length, allowed, admitted, prefix, source,
                  assert_prefix, prefix_frames):
    """{helpers, witness, plan} of one helper CTI gate, shared by the global and the consumer gate.

    `prefix_frames` is the declared induction prefix (1 at SST2, k - 1 at an opt-in depth k).

    `operand_frames` are the attributed export's frames of the clock and target operands;
    referenced internals that are not operands must be request vocabulary (`allowed`) and declared
    exactly once in the same `export_text`, and are read from it. Context and native call stay
    with the caller.
    """
    rows = {row["path"]: row for row in allowed}
    columns = {n: [f[f"{h.TOP}.{n}"] for f in operand_frames] for n in operands(target)}
    referenced = sorted({p for c in admitted for p in c["referenced"]} - set(columns))
    if any(p not in rows for p in referenced):
        raise Refused("An admitted helper references a name outside the request vocabulary")
    if referenced:
        declared = export_declarations(export_text, referenced)
        undeclared = [p for p in referenced if not declared[p] or "problem" in declared[p]]
        if undeclared:
            raise Refused(f"Referenced names not declared exactly once in the export: {undeclared}")
        frames = select_frames(export_text, [f"{h.TOP}.{p}" for p in referenced], length)
        columns.update({p: [f[f"{h.TOP}.{p}"] for f in frames] for p in referenced})
    witness = cti_witness(target, columns, rows, source, export_declarations(export_text, columns), prefix_frames)
    helpers = [{"id": c["candidate_id"], "expression": c["expression"], "expression_sha256": c["expression_sha256"],
                "referenced": list(c["referenced"]), "query": f"H{i}", "assert": f"{assert_prefix}{i}"}
               for i, c in enumerate(admitted, 1)]
    plan = blk.queries(prefix, [blk.Candidate(x["query"], "helper", x["expression"]) for x in helpers], joint=False)
    return {"helpers": helpers, "witness": witness, "plan": plan}


# --- empty-init gate context ---------------------------------------------------------

def override_lines():
    """Loaded readback, the empty initial state, effective readback, constant registers."""
    if native.EMPTY_INIT.stat().st_size != 0:
        raise Refused(f"{native.EMPTY_INIT} must stay empty")
    path = runner.tcl_string(native.EMPTY_INIT)
    return [*INIT_PROC, "civ_cti_init loaded", f"reset -init_state {path}",
            f"civ::emit [dict create event cti_init_override init_state {path}]", "civ_cti_init effective",
            "civ::emit [dict create event cti_constants registers [get_reset_info -constant_registers]]"]


def is_x(value):
    return isinstance(value, str) and value.strip().upper() == "X"


def init_check(events):
    """The tool's own loaded/effective/final readbacks; any inconsistency or restriction is a problem."""
    problems, tables = [], {(p, l): {} for p in READBACKS for l in ("x", "all")}
    for e in events:
        if e.get("event") != "cti_init":
            continue
        key = (e.get("phase"), e.get("list"))
        if key not in tables:
            problems.append(f"unexpected init readback row {key}")
            continue
        if e.get("signal") in tables[key]:
            problems.append(f"the {key[0]} {key[1]} readback lists {e.get('signal')} more than once")
        tables[key][e.get("signal")] = e.get("value")
    full = {p: tables[(p, "all")] for p in READBACKS}
    xs = {p: tables[(p, "x")] for p in READBACKS}
    for phase in READBACKS:
        if not full[phase]:
            problems.append(f"the {phase} init readback is empty")
        if set(xs[phase]) - set(full[phase]):
            problems.append(f"the {phase} X list names bits absent from its full list")
        if any(not is_x(v) or (s in full[phase] and not is_x(full[phase][s])) for s, v in xs[phase].items()):
            problems.append(f"the {phase} X list has non-X entries")
    restricted = {}
    for phase in ("effective", "final"):
        restricted[phase] = sorted(s for s, v in full[phase].items() if not is_x(v) or s not in xs[phase])
        if restricted[phase]:
            problems.append(f"{len(restricted[phase])} {phase} state bits are not X, e.g. {restricted[phase][:8]}")
    initialized = sorted(s for s, v in full["loaded"].items() if not is_x(v))
    if full["loaded"] and not initialized:
        problems.append("the loaded readback shows no initialized bit, so the override is not observable")
    if set(full["loaded"]) != set(full["effective"]):
        problems.append("the state map differs before and after the override")
    if set(full["effective"]) - set(full["final"]):
        problems.append("the final readback drops effective state bits")
    overrides = [e for e in events if e.get("event") == "cti_init_override"]
    if len(overrides) != 1 or overrides[0].get("init_state") != str(native.EMPTY_INIT):
        problems.append(f"expected one override to {native.EMPTY_INIT}")
    other = sorted(s for s in full["final"] if not (str(s).startswith(("wrapper.", "checker_inst."))
                                                    or TESTBENCH_BIT.fullmatch(str(s))))
    constants = [e.get("registers") for e in events if e.get("event") == "cti_constants"]
    return problems, {"effective_state_bits": len(full["effective"]), "final_state_bits": len(full["final"]),
                      "loaded_initialized_bits": len(initialized),
                      "added_after_properties": sorted(set(full["final"]) - set(full["effective"])),
                      "other_state_names": other, "constant_registers": constants[0] if len(constants) == 1 else None,
                      "note": "readbacks may not enumerate all property-monitor state; reported, not interpreted"}


def width_queries(signals):
    return [f"set civ_w {{}}; catch {{set civ_w [get_signal_info -width {s.path}]}}; "
            f"civ::emit [dict create event cti_width path {s.path} width $civ_w]" for s in signals]


def width_check(events, signals):
    found = {}
    for e in events:
        if e.get("event") == "cti_width":
            found.setdefault(e.get("path"), []).append(str(e.get("width", "")).strip())
    return [f"native width of {s.path} is {found.get(s.path)}, expected {s.width}"
            for s in signals if found.get(s.path) != [str(s.width)]]


def gate_lines(effective_context, witness, plan, kind):
    """Effective context, widths, policy, covers, the final readback, then the proofs."""
    lines = blk.cover_lines(witness, plan, kind=kind, seconds=LIMIT)
    covers = [line for line in lines if line.startswith("cover ")]
    proves = [line for line in lines if not line.startswith("cover ")]
    if covers + proves != lines:
        raise Refused("The common cover lines are not declarations followed by proofs")
    return (effective_context + width_queries(witness.signals) + native.policy_line("consumer", LIMIT) + covers
            + ["civ_cti_init final"] + proves + [f"report -json -file {native.REPORT_FILE}"])


# --- native records ------------------------------------------------------------------

def property_rows(events, kind, names):
    return [e for e in events if e.get("event") == "property" and e.get("query_kind") == kind
            and e.get("property") in names]


def native_status(rows):
    """(proven | refuted | pending | error, reason) from the records of ONE property.

    Only one ordinary undetermined record with a supported limit reason and no trace is pending;
    missing, duplicate, flagged, mismatched or unrecognized records are errors.
    """
    if len(rows) != 1:
        return "error", f"expected exactly one native record, saw {len(rows)}"
    event = rows[0]
    status = experiments.classify(event)
    if status in ("proven", "refuted"):
        return status, None
    if (all(event.get(k) == "0" for k in ("helper", "sst", "target_bound"))
            and event.get("status") == event.get("validity_status") == "undetermined"
            and event.get("raw_reason") in PENDING_REASONS and not event.get("trace_id")):
        return "pending", None
    fields = {k: event.get(k) for k in ("status", "validity_status", "raw_reason", "helper", "sst",
                                        "target_bound", "trace_id", "trace_length")}
    return "error", f"not an ordinary proven/refuted/limit-pending record: {fields}"


def roster_problems(events, asserts, assumes):
    rows = [e for e in events if e.get("event") == "cti_rosters"]
    if len(rows) != 1:
        return ["expected one roster record after the support lines"]
    problems = []
    if sorted(rows[0].get("asserts", "").split()) != sorted(asserts):
        problems.append(f"assert roster is not exactly {sorted(asserts)}")
    if sorted(rows[0].get("assumes", "").split()) != sorted(assumes):
        problems.append(f"assume roster is not exactly {sorted(assumes)}")
    return problems


def provider_binding(artifacts, request_bytes, response_bytes, declared):
    """The declared measured turn (model, effort, session) that produced this exact response."""
    artifacts = Path(artifacts)
    if (artifacts / "request.json").read_bytes() != request_bytes:
        raise Refused("Provider artifacts carry different request bytes")
    if (artifacts / "normalized-response.json").read_bytes() != response_bytes:
        raise Refused("Provider artifacts carry a different normalized response")
    if any(not isinstance(declared.get(k), str) or not declared[k] for k in ("model", "effort", "session_id")):
        raise Refused("The provider turn must be declared with model, effort and session_id")
    evidence = model_evidence.read_turn_evidence(artifacts, expected={
        "request_sha256": digest(request_bytes), "response_sha256": digest(response_bytes),
        "task": HELPER_CANDIDATES, "model": declared["model"], "effort": declared["effort"],
        "session_id": declared["session_id"]})
    if not evidence["evidence_trusted"] or not evidence["completion_usable"] or \
            (evidence["completed_turns"] or {}).get("count") != 1:
        raise Refused(f"Provider evidence is not the declared trusted completed turn: "
                      f"{evidence['problems'] + evidence['conflicts']}")
    return {"artifacts": str(artifacts.resolve()), "declared": dict(declared), "model": evidence["model"],
            "artifact_sha256": evidence["artifacts"]["sha256"]}


def trace_export_lines(name, waveform, event):
    """Export the single counterexample trace of `name`, if any, with the existing visualize idiom."""
    return [f"if {{[get_property_info -list status {name}] eq {{cex}}}} {{",
            f"    set civ_ids [get_property_info -list trace_id {name}]",
            "    if {[llength $civ_ids] == 1} {",
            "        if {[catch {",
            f"            visualize -violation -property {name} -trace_id [lindex $civ_ids 0]",
            f"            visualize -save -vcd {waveform} -force",
            f"            civ::emit [dict create event {event} property {name} trace_id [lindex $civ_ids 0] "
            f"waveform {waveform}]",
            f"        }} civ_msg]}} {{civ::emit [dict create event {event}_error message $civ_msg]}}",
            "    }", "}"]


# --- once-only stages ----------------------------------------------------------------

def stage_path(out, name):
    path = Path(out) / name
    if path.exists():
        raise Refused(f"{path} exists: every stage runs at most once and is never retried")
    return path


def launch(stage_dir, script, run_label, workspace, limit=LIMIT, jobs=None):
    """One runner call with the fixed budget; the stage is created here, after every check.

    `limit` only records a serv_global opt-in short direct-H prove limit already in `script`.
    """
    stage_dir = Path(stage_dir)
    stage_dir.mkdir()
    native.write_new(stage_dir / "script.tcl", script)
    fd = os.open(stage_dir / "launch.marker", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    width = {} if jobs is None else {"width_readback": True}   # a declared width is read back natively
    result = runner.run(stage_dir / "script.tcl", run_label, timeout=BUDGET["watchdog_seconds"],
                        jobs=BUDGET["engine_jobs"] if jobs is None else jobs, workspace_root=str(workspace),
                        queue_timeout=native.QUEUE_TIMEOUT_SECONDS, **width)
    manifest_path = Path(result["run_dir"]) / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes()) if manifest_path.is_file() else {}
    call = {"run_id": result["run_id"], "run_dir": result["run_dir"], "label": manifest.get("label"),
            "outcome": result["outcome"], "returncode": result["returncode"], "error": result.get("error"),
            "elapsed_seconds_including_queue": result["elapsed_seconds"], "queue_seconds": manifest.get("queue_seconds"),
            "engine_jobs": manifest.get("engine_jobs"), "watchdog_seconds": manifest.get("watchdog_seconds"),
            "prove_limit_seconds": limit, "script_sha256": manifest.get("script_sha256"),
            "sources_changed": result.get("sources_changed"), "clean": helper_flow.clean_result(result)}
    native.write_new(stage_dir / "call.json", json_bytes(call))
    return result, manifest


def reread(stage_dir):
    """A retained stage run, bound to its own script; refused unless clean and consistent."""
    stage_dir = Path(stage_dir)
    call = json.loads((stage_dir / "call.json").read_bytes())
    run_dir = Path(call["run_dir"])
    manifest = json.loads((run_dir / "manifest.json").read_bytes())
    result = json.loads((run_dir / "result.json").read_bytes())
    events, errors = runner.read_events(run_dir / "events.jsonl")
    if (manifest.get("script_sha256") != sha(stage_dir / "script.tcl") or manifest.get("run_id") != call["run_id"]
            or errors or events != result.get("events") or not helper_flow.clean_result(result)):
        raise Refused(f"{stage_dir} run is not bound to its script or is not clean")
    return result, manifest


def run_problems(result, manifest, script_path, run_label, jobs=None):
    """Run binding to this script, label and the fixed budget; clean; events consistent."""
    problems = []
    run_dir = Path(result["run_dir"]).resolve()
    if (manifest.get("run_id") != result.get("run_id") or manifest.get("label") != run_label
            or Path(str(manifest.get("script", ""))).resolve() != Path(script_path).resolve()
            or manifest.get("script_sha256") != sha(script_path)
            or manifest.get("engine_jobs") != (BUDGET["engine_jobs"] if jobs is None else jobs)
            or float(manifest.get("watchdog_seconds", -1)) != float(BUDGET["watchdog_seconds"])):
        problems.append("run manifest is not bound to this script, label and the fixed budget")
    events, errors = runner.read_events(run_dir / "events.jsonl")
    if errors or events != result.get("events"):
        problems.append("events.jsonl and result.json disagree")
    if not helper_flow.clean_result(result):
        problems.append(f"run was not clean (outcome {result.get('outcome')!r})")
    return problems


def width_problems(result, manifest, jobs):
    """A declared non-default width, bound to the run: the manifest names the runner's readback file and Jasper's own
    proofgrid caps, read back after civ::limits and after the script, equal `jobs` on both lines."""
    if manifest.get("width_readback") != runner.WIDTH_READBACK_FILE:
        return [f"run declares no native width readback for {jobs} engine jobs"]
    path = Path(result["run_dir"]) / runner.WIDTH_READBACK_FILE
    lines = path.read_text().splitlines() if path.is_file() else []
    want = [f"at={at} requested={jobs} max_jobs={jobs} max_local_jobs={jobs}" for at in ("start", "end")]
    return [] if lines == want else [f"native width readback {lines} is not {want}"]
