"""Four-cell serial diagnostic for the pending Gray M1 contract.

Question: in one fixed setting, do the two trace-oriented prove options
(`prefer_shortest` and trace dumping) correlate with the native engine path and
with the contract outcome? The cells are `prefer_shortest` on/off crossed with
dump on/off. Everything else is identical: the pinned Gray source and reviewed
loader, `provider_pair`, the original free `shared` input, the original clock and
reset, the same helper and contract expressions, the same 10 s budgets, the auto
engine portfolio and one engine job.

Each cell freshly proves the helper under no added assumptions, checks the actual
native status, and only then assumes exactly that helper and queries the
contract. The helper query is byte-identical in every cell; only the contract
prove line varies. A cell whose helper is not natively proved skips the contract
query and reports pending.

This is a diagnostic, not a scheduling benchmark: it changes no production BC/M1
default and no original RTL, and an all-pending outcome is a legitimate result.
"""

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
from uuid import uuid4

from civ import runner, structural_transfer
from civ.facts import FactStatus, ProofContext, ProofEvidence


FIXTURE = Path(__file__).resolve().parents[1] / "m1_native"
LOADER_CANDIDATES = ("fixture.tcl", "../contracts/fixture.tcl")
SOURCE_NAME = "gray_shared_input.sv"
TEMPLATE = "gray-counter-provider-pair"
SOURCE_PIN = structural_transfer.SOURCE_PINS[TEMPLATE]
LOADER_PIN = structural_transfer.LOADER_PIN
TOP = "provider_pair"
HELPER_TARGET = "GRAY_HELPER"
HELPER_SUPPORT = "GRAY_HELPER_SUPPORT"
CONTRACT_TARGET = "GRAY_CONTRACT"
HELPER_EXPRESSION = "rst || gray_matches_binary"
CONTRACT_EXPRESSION = "rst || (left == right)"
HELPER_KIND = "initialized_helper"
CONTRACT_KIND = "initialized_contract"
PROVE_LIMIT = "10s"
WATCHDOG_SECONDS = 60
ENGINE_JOBS = 1
# One constant native label: the proof script carries no cell identity, so the four
# scripts are identical apart from the contract prove line. Python binds each run to
# its cell through the run directory and the script hash.
SCRIPT_LABEL = "gray-proof-policy"
# Only a fresh successful initialized proof may enable the contract query.
ACCEPTED_REASONS = ("proven", "determined")
REJECTED_REASONS = (
    "overconstrained", "failed", "aborted", "time_limit", "undetermined",
    "cex", "error", "interrupted", "unknown",
)
# Same directory convention as the current M1 provider query.
DUMP_FLAGS = ("-dump_trace", "-dump_trace_type", "vcd", "-dump_trace_dir", "provider-cex")
PREFER_FLAG = "-prefer_shortest"
ENGINE_MARKERS = ("engine", "proofgrid", "max_jobs", "ignoring exceeding")
MAX_CONSOLE_LINES = 400
MAX_LINE_CHARS = 400


@dataclass(frozen=True)
class Cell:
    name: str
    prefer_shortest: bool
    dump_trace: bool

    def flags(self):
        """Contract-query tokens; the two varied groups are the only difference."""
        tokens = []
        if self.prefer_shortest:
            tokens.append(PREFER_FLAG)
        tokens.extend(["-time_limit", PROVE_LIMIT])
        if self.dump_trace:
            tokens.extend(DUMP_FLAGS)
        return tokens


CELLS = (
    Cell("prefer_off_dump_off", False, False),
    Cell("prefer_off_dump_on", False, True),
    Cell("prefer_on_dump_off", True, False),
    Cell("prefer_on_dump_on", True, True),
)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def pinned_inputs(fixture, output):
    """Copy the reviewed Gray source and loader, selecting the loader by its pin.

    The loader is identified by the reviewed `LOADER_PIN` hash rather than by a
    path, because the fixture directories hold identical reviewed copies.
    """
    fixture = Path(fixture)
    source = fixture / SOURCE_NAME
    if digest(source) != SOURCE_PIN:
        raise ValueError(f"Gray source differs from the reviewed {TEMPLATE} pin: {source}")
    selected = None
    inspected = []
    for name in LOADER_CANDIDATES:
        candidate = (fixture / name).resolve()
        if not candidate.is_file():
            continue
        inspected.append({"path": str(candidate), "sha256": digest(candidate)})
        if selected is None and inspected[-1]["sha256"] == LOADER_PIN:
            selected = candidate
    if selected is None:
        raise ValueError(f"No fixture loader matches the reviewed loader pin: {inspected}")
    # contract_setup analyzes shared_input.sv beside the loader, so both copies
    # must land in the same directory as the generated scripts.
    shutil.copyfile(source, output / "shared_input.sv")
    shutil.copyfile(selected, output / "fixture.tcl")
    copies = {
        "shared_input.sv": digest(output / "shared_input.sv"),
        "fixture.tcl": digest(output / "fixture.tcl"),
    }
    if copies["shared_input.sv"] != SOURCE_PIN or copies["fixture.tcl"] != LOADER_PIN:
        raise ValueError("Copied proof inputs do not match the reviewed pins")
    return {
        "template": TEMPLATE,
        "source": {"origin": str(source.resolve()), "sha256": SOURCE_PIN},
        "loader": {"origin": str(selected), "sha256": LOADER_PIN,
                   "selection_policy": "first fixture loader whose sha256 equals structural_transfer.LOADER_PIN",
                   "inspected": inspected},
        "copies": copies,
    }


def active_files(output, script):
    """The exact bytes that decide this query: proof inputs, the script, the active driver.

    The runner fingerprints only the launched script plus the course setup and the
    shared Tcl support, so the sibling proof inputs under `artifacts/` are checked
    here with the same hash-pinning pattern the contract fixtures use.
    """
    support = Path(runner.__file__).resolve().parents[2] / "support" / "civ.tcl"
    paths = [
        Path(script), output / "shared_input.sv", output / "fixture.tcl", support,
        Path(runner.__file__), Path(structural_transfer.__file__), Path(__file__),
    ]
    digests = {}
    for path in paths:
        try:
            digests[str(path)] = digest(path)
        except OSError as exc:
            digests[str(path)] = f"unreadable: {exc}"
    return digests


def verify_active_files(baseline, output, script, phase):
    """Compare the active bytes against the preparation baseline."""
    current = active_files(output, script)
    mismatches = [
        {"path": path, "expected": baseline.get(path), "observed": current.get(path)}
        for path in sorted(set(baseline) | set(current))
        if baseline.get(path) != current.get(path)
    ]
    expected_pins = {
        str(output / "shared_input.sv"): SOURCE_PIN,
        str(output / "fixture.tcl"): LOADER_PIN,
    }
    for path, pin in expected_pins.items():
        if current.get(path) != pin:
            mismatches.append({"path": path, "expected": pin, "observed": current.get(path),
                               "reviewed_pin": True})
    return {"phase": phase, "digests": current, "mismatches": mismatches}


UNVERIFIED = {"phase": "unverified", "digests": {}, "mismatches": [],
              "note": "no before/after verification was supplied"}


def render_script(cell, output):
    """One session: pinned setup, identical helper query, then the varied contract query."""
    contract_call = "    civ::prove {} {} {}".format(
        CONTRACT_TARGET, CONTRACT_KIND, " ".join(cell.flags()),
    )
    lines = [
        f"source {runner.tcl_string(output / 'fixture.tcl')}",
        f"contract_setup {TOP}",
        # Explicitly establish the documented default before any query; only the
        # prefer cells add the per-query flag, and never to the helper query.
        "set_prove_prefer_shortest off",
        "civ::limits",
        # Constant label: no cell identity enters the proof script.
        f"set cell {runner.tcl_string(SCRIPT_LABEL)}",
        "set pre_asserts {}",
        "foreach name [get_property_list -include {type assert}] {lappend pre_asserts [namespace tail $name]}",
        "set pre_assumes {}",
        "foreach name [get_property_list -include {type assume}] {lappend pre_assumes [namespace tail $name]}",
        "civ::emit [dict create event inventory cell $cell phase pre"
        " asserts [join $pre_asserts] assumes [join $pre_assumes]]",
        "if {[llength $pre_asserts] != 0 || [llength $pre_assumes] != 0} {",
        '    error "Unexpected pre-existing native property inventory"',
        "}",
        f"assert -name {HELPER_TARGET} {{{HELPER_EXPRESSION}}}",
        # Identical helper query in every cell: no prefer flag, no dump flags.
        f"set helper_reason [civ::prove {HELPER_TARGET} {HELPER_KIND} -time_limit {PROVE_LIMIT}]",
        f"set helper_info [get_property_info {HELPER_TARGET}]",
        # The reason of this call is part of the gate: a stale proven flag must not
        # enable the contract query after an overconstrained, failed, aborted or
        # time-limited attempt. Accept only a fresh successful initialized proof.
        f"set accepted_reasons {{{' '.join(ACCEPTED_REASONS)}}}",
        f"set rejected_reasons {{{' '.join(REJECTED_REASONS)}}}",
        "set helper_ok [expr {[lsearch -exact $rejected_reasons $helper_reason] < 0"
        " && [lsearch -exact $accepted_reasons $helper_reason] >= 0"
        " && [dict get $helper_info status] eq \"proven\""
        " && [dict get $helper_info validity_status] eq \"proven\""
        " && [dict get $helper_info target_bound] == 0"
        " && [dict get $helper_info sst] == 0"
        " && [dict get $helper_info helper] == 0}]",
        "civ::emit [dict create event helper_gate cell $cell accepted $helper_ok"
        " reason $helper_reason]",
        "if {!$helper_ok} {",
        "    civ::emit [dict create event contract_skipped cell $cell reason helper_not_proved]",
        "} else {",
        f"    assume -name {HELPER_SUPPORT} {{{HELPER_EXPRESSION}}}",
        "    set observed_assumes {}",
        "    foreach name [get_property_list -include {type assume}] {lappend observed_assumes [namespace tail $name]}",
        f"    if {{[lsort $observed_assumes] ne [lsort {{{HELPER_SUPPORT}}}]}} {{",
        '        error "Unexpected native assume inventory: $observed_assumes"',
        "    }",
        f"    assert -name {CONTRACT_TARGET} {{{CONTRACT_EXPRESSION}}}",
        "    set query_asserts {}",
        "    foreach name [get_property_list -include {type assert}] {lappend query_asserts [namespace tail $name]}",
        "    civ::emit [dict create event inventory cell $cell phase contract"
        " asserts [join $query_asserts] assumes [join $observed_assumes]]",
        contract_call,
        "}",
        "report -json -file gray-proof-policy-report.json",
        "",
    ]
    return "\n".join(lines).encode("utf-8"), contract_call


def context_for(target, source_sha256):
    return ProofContext(
        f"sha256:{source_sha256}:{TOP}",
        f"gray-m1-provider:free-shared-input:{TEMPLATE}",
        structural_transfer.RESET,
        f"{structural_transfer.MAPPING}:{TOP}",
        target,
    )


def target_outcome(result, target, kind, source_sha256):
    """Derive the per-target verdict from emitted native evidence only.

    A zero native exit status is not a proof; the verdict comes from the
    property event's own status, validity, bound and SST fields.
    """
    record = {"target": target, "query_kind": kind, "queried": False,
              "verdict": FactStatus.PENDING.value, "natively_proved": False, "errors": []}
    try:
        evidence = ProofEvidence.from_run(result, context_for(target, source_sha256), (), kind)
    except ValueError as exc:
        record["errors"].append(str(exc))
        return record
    events = [
        event for event in result.get("events", ())
        if isinstance(event, dict) and event.get("event") == "property"
        and event.get("property") == target and event.get("query_kind") == kind
    ]
    record["queried"] = bool(events)
    verdict = evidence.verdict() if events else FactStatus.PENDING
    if events and events[0].get("helper") != "0":
        record["errors"].append("Unexpected native helper flag on the queried target")
        verdict = FactStatus.PENDING
    record["verdict"] = verdict.value
    record["natively_proved"] = verdict is FactStatus.CONDITIONAL and not record["errors"]
    if events:
        record["native"] = {
            key: events[0][key] for key in sorted(events[0])
            if key not in {"event", "property", "query_kind"}
        }
    return record


def console_engine_lines(run_dir):
    """Keep the native engine launch and warning lines verbatim, without querying settings."""
    path = Path(run_dir) / "console.log"
    try:
        text = path.read_text(errors="replace")
    except OSError as exc:
        return {"path": str(path), "error": str(exc), "lines": []}
    lines = []
    for number, line in enumerate(text.splitlines(), 1):
        if any(marker in line.lower() for marker in ENGINE_MARKERS):
            lines.append({"line": number, "text": line.strip()[:MAX_LINE_CHARS]})
        if len(lines) >= MAX_CONSOLE_LINES:
            break
    return {"path": str(path), "truncated": len(lines) >= MAX_CONSOLE_LINES, "lines": lines}


def cell_record(cell, script, script_sha256, result, source_sha256,
                pins_before=None, pins_after=None):
    """Summarize one launch attempt: inventories, gate, per-target verdicts, engine lines."""
    pins_before = UNVERIFIED if pins_before is None else pins_before
    pins_after = UNVERIFIED if pins_after is None else pins_after
    events = [event for event in result.get("events", ()) if isinstance(event, dict)]
    gates = [event for event in events if event.get("event") == "helper_gate"]
    skips = [event for event in events if event.get("event") == "contract_skipped"]
    helper = target_outcome(result, HELPER_TARGET, HELPER_KIND, source_sha256)
    contract = target_outcome(result, CONTRACT_TARGET, CONTRACT_KIND, source_sha256)
    errors = list(result.get("artifact_errors", ()))
    if result.get("error"):
        errors.append(str(result["error"]))
    if pins_before is UNVERIFIED or pins_after is UNVERIFIED:
        errors.append("Pinned proof inputs were not verified around the run")
    for pins in (pins_before, pins_after):
        if pins["mismatches"]:
            errors.append(f"Pinned proof inputs or script changed {pins['phase']} the run")
    if errors:
        # Without intact pinned inputs the native result does not bind this query.
        for outcome in (helper, contract):
            outcome["verdict"] = FactStatus.PENDING.value
            outcome["natively_proved"] = False
    if contract["queried"] and not helper["natively_proved"]:
        errors.append("Contract was queried without an independently proved helper")
    if helper["natively_proved"] and skips:
        errors.append("Helper was proved yet the contract query was skipped")
    tcl_gate = gates[0].get("accepted") if gates else None
    gate_reason = gates[0].get("reason") if gates else None
    if gates and (tcl_gate in ("1", 1)) != helper["natively_proved"]:
        errors.append("Native helper gate disagrees with the recorded evidence")
    if tcl_gate in ("1", 1) and gate_reason not in ACCEPTED_REASONS:
        errors.append(f"Native helper gate accepted the reason {gate_reason!r}")
    return {
        "cell": cell.name,
        "prefer_shortest": cell.prefer_shortest,
        "dump_trace": cell.dump_trace,
        "contract_flags": cell.flags(),
        "helper_flags": ["-time_limit", PROVE_LIMIT],
        "script": str(script),
        "script_sha256": script_sha256,
        "launch_attempts": 1,
        "native_exit_zero_is_not_proof": True,
        "runner_outcome_completed": result.get("outcome") == "completed",
        "runner": {key: result.get(key) for key in
                   ("run_id", "run_dir", "outcome", "returncode", "elapsed_seconds",
                    "sources_changed", "retained_slot")},
        "helper": helper,
        "contract": contract,
        "contract_queried": contract["queried"],
        "contract_skipped_reason": skips[0].get("reason") if skips else None,
        "tcl_helper_gate": tcl_gate,
        "tcl_helper_gate_reason": gate_reason,
        "pins_before": pins_before,
        "pins_after": pins_after,
        "pins_intact": not (pins_before["mismatches"] or pins_after["mismatches"]),
        "inventories": [event for event in events if event.get("event") == "inventory"],
        "events": events,
        "engine": console_engine_lines(result.get("run_dir", "")),
        "dump_directory": dump_directory(result.get("run_dir", ""), cell),
        "integrity_errors": errors,
        "usable_for_correlation": not errors and result.get("outcome") == "completed",
    }


def dump_directory(run_dir, cell):
    """Record whether the dump flag group produced its directory; absence is not an error."""
    if not cell.dump_trace or not run_dir:
        return {"requested": cell.dump_trace, "present": False, "entries": []}
    path = Path(run_dir) / DUMP_FLAGS[-1]
    entries = sorted(item.name for item in path.iterdir()) if path.is_dir() else []
    return {"requested": True, "present": path.is_dir(), "path": str(path), "entries": entries[:50]}


def script_difference(baseline, other):
    """Line-level difference used to prove only the intended line varies."""
    left, right = baseline.decode("utf-8").splitlines(), other.decode("utf-8").splitlines()
    if len(left) != len(right):
        return [{"line": None, "baseline": None, "cell": None, "error": "line count differs"}]
    return [
        {"line": number, "baseline": a, "cell": b}
        for number, (a, b) in enumerate(zip(left, right), 1) if a != b
    ]


def prepare(output, fixture):
    output.mkdir(parents=True, exist_ok=False)
    inputs = pinned_inputs(fixture, output)
    scripts = {}
    for index, cell in enumerate(CELLS, 1):
        contents, contract_call = render_script(cell, output)
        path = output / f"cell-{index:02d}-{cell.name}.tcl"
        path.write_bytes(contents)
        scripts[cell.name] = {
            "path": path, "bytes": contents, "sha256": hashlib.sha256(contents).hexdigest(),
            "contract_call": contract_call, "pins": active_files(output, path),
        }
    baseline = scripts[CELLS[0].name]["bytes"]
    pair_manifest = {
        "baseline_cell": CELLS[0].name,
        "varied_groups": ["prefer_shortest", "dump_trace"],
        "fixed": {
            "top": TOP, "helper_expression": HELPER_EXPRESSION,
            "contract_expression": CONTRACT_EXPRESSION,
            "helper_flags": ["-time_limit", PROVE_LIMIT],
            "prove_limit": PROVE_LIMIT, "engine_jobs": ENGINE_JOBS,
            "watchdog_seconds": WATCHDOG_SECONDS,
            "engine_portfolio": "auto (unset; no engine forcing in these scripts)",
            "global_setting": "set_prove_prefer_shortest off in every cell",
            "native_label": SCRIPT_LABEL,
            "script_identity": ("the four scripts are byte-identical apart from the contract "
                                "prove line; the native label is a constant, so no cell "
                                "identity enters the proof script"),
            "helper_gate": ("fresh reason in %s, rejected reasons %s, plus proven status and "
                            "validity, zero target bound, no SST and no helper flag"
                            % (list(ACCEPTED_REASONS), list(REJECTED_REASONS))),
        },
        "cells": {
            cell.name: {
                "contract_flags": cell.flags(),
                "script_sha256": scripts[cell.name]["sha256"],
                "difference_from_baseline": script_difference(baseline, scripts[cell.name]["bytes"]),
            }
            for cell in CELLS
        },
    }
    manifest = {
        "schema_version": 1,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "question": ("Do prefer_shortest and trace dumping correlate with the native engine path "
                     "and the Gray contract outcome in this fixed setting?"),
        "claims": ("Four serial cells, correlation only. No causal claim, no benchmark claim, "
                   "no production default changed. All cells pending is a legitimate result."),
        "inputs": inputs,
        "pin_verification": ("the proof inputs, the cell script and the active driver/support "
                             "files are hashed at preparation and re-verified immediately "
                             "before and after each run; a mismatch refuses the proof and "
                             "excludes the cell from the correlation"),
        "active_files": {name: value["pins"] for name, value in scripts.items()},
        "targets": {"helper": HELPER_TARGET, "contract": CONTRACT_TARGET},
        "pair_manifest": pair_manifest,
        "artifact_dir": str(output),
    }
    (output / "manifest.json").write_bytes(
        json.dumps(manifest, indent=2, sort_keys=True).encode() + b"\n")
    return manifest, scripts, inputs


def refused_result(output, reason):
    return {"run_id": "", "run_dir": str(output), "outcome": "not_launched",
            "returncode": None, "error": reason, "elapsed_seconds": 0.0, "events": [],
            "sources_changed": True, "artifact_errors": [], "retained_slot": None}


def run_cells(output, scripts, inputs, workspace, queue_timeout):
    records = []
    for cell in CELLS:
        script = scripts[cell.name]
        before = verify_active_files(script["pins"], output, script["path"], "before")
        if before["mismatches"]:
            # Refuse to prove on changed inputs rather than record a bound result.
            result = refused_result(output, "Pinned proof inputs changed before the run")
            after = {"phase": "after", "digests": {}, "mismatches": [],
                     "note": "not re-verified: the run was refused before launch"}
        else:
            result = runner.run(
                script["path"], f"gray-proof-policy-{cell.name}", timeout=WATCHDOG_SECONDS,
                jobs=ENGINE_JOBS, workspace_root=workspace, queue_timeout=queue_timeout,
            )
            after = verify_active_files(script["pins"], output, script["path"], "after")
        record = cell_record(cell, script["path"], script["sha256"], result,
                             inputs["copies"]["shared_input.sv"], before, after)
        records.append(record)
        (output / f"{cell.name}.json").write_bytes(
            json.dumps(record, indent=2, sort_keys=True).encode() + b"\n")
    return records


def summarize(manifest, records):
    return {
        "schema_version": 1,
        "artifact_dir": manifest["artifact_dir"],
        "claims": manifest["claims"],
        "pair_manifest": manifest["pair_manifest"],
        "inputs": manifest["inputs"],
        "cells": records,
        "correlation": [
            {
                "cell": record["cell"],
                "prefer_shortest": record["prefer_shortest"],
                "dump_trace": record["dump_trace"],
                "helper_proved": record["helper"]["natively_proved"],
                "contract_queried": record["contract_queried"],
                "contract_verdict": record["contract"]["verdict"],
                "engine_lines": len(record["engine"]["lines"]),
                "pins_intact": record["pins_intact"],
                "usable_for_correlation": record["usable_for_correlation"],
            }
            for record in records
        ],
        "integrity_errors": {record["cell"]: record["integrity_errors"] for record in records},
        # Every cell ran cleanly and consistently. Pending verdicts are a legitimate
        # result and do not make the diagnostic incomplete.
        "diagnostic_completed": bool(records) and all(
            record["usable_for_correlation"] for record in records
        ),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument("--workspace-root")
    parser.add_argument("--queue-timeout", type=float, default=300)
    parser.add_argument("--dry-run", action="store_true",
                        help="Write the pinned inputs, scripts and manifest without launching Jasper")
    args = parser.parse_args(argv)
    workspace = Path(args.workspace_root).resolve() if args.workspace_root \
        else runner.find_workspace(args.fixture / SOURCE_NAME)
    output = workspace / "artifacts" / "gray-proof-policy" / uuid4().hex
    manifest, scripts, inputs = prepare(output, args.fixture)
    if args.dry_run:
        print(json.dumps({"event": "prepared", "artifact_dir": str(output),
                          "cells": [cell.name for cell in CELLS], "launched": False}))
        return 0
    records = run_cells(output, scripts, inputs, str(workspace), args.queue_timeout)
    summary = summarize(manifest, records)
    (output / "results.json").write_bytes(
        json.dumps(summary, indent=2, sort_keys=True).encode() + b"\n")
    print(json.dumps(summary["correlation"], indent=2))
    print(json.dumps({"artifact_dir": str(output),
                      "diagnostic_completed": summary["diagnostic_completed"],
                      "integrity_errors": summary["integrity_errors"]}))
    return 0 if summary["diagnostic_completed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
