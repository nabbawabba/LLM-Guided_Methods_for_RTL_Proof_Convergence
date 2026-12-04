"""Adapter from the pinned SERV ADD preparation to one-target BH queries."""

from dataclasses import asdict
import json
from pathlib import Path
import runpy

from . import experiments, runner
from .experiments import Case
from .generation import digest


PILOT = Path(__file__).resolve().parents[2] / "benchmarks/pilot/serv_insn_add"
ADAPTER = "pinned_serv_insn_add"
REPLAY_MODE = "replay_generated_candidates"
SOURCE_TEXT_CAP = 256 * 1024
SETUP_ALLOWANCE_SECONDS = 30
TARGETS = {
    "rd": "<embedded>::testbench.checker_inst.o_rd_wdata_match",
    "pc": "<embedded>::testbench.checker_inst.o_pc_wdata_match",
}
ASSUMPTIONS = (
    "<embedded>::testbench._assume_0",
    "<embedded>::testbench.wrapper._assume_0",
    "<embedded>::testbench.wrapper._assume_0_1",
    "<embedded>::testbench.wrapper._assume_0_2",
    "<embedded>::testbench.wrapper._assume_0_3",
)


def support_paths():
    return (
        Path(__file__).resolve(), Path(__file__).with_name("serv_helper_replay.py").resolve(),
        Path(experiments.__file__).resolve(),
        PILOT / "prepare.py", PILOT / "manifest.json", PILOT / "load.tcl",
        PILOT / "serv.init", PILOT / "b0.tcl", PILOT / "diagnose.tcl",
        *(sorted((PILOT / "vendor").iterdir())),
    )


def read_prepared(directory):
    case_path = directory / "case.json"
    manifest_path = directory / "prepared.json"
    case = Case.load(case_path)
    case.verify_inputs()
    inputs = dict(case.inputs)
    expected = set(inputs) | {"case.json", "prepared.json"}
    if set(path.name for path in directory.iterdir()) != expected:
        raise ValueError("Unexpected file in the SERV preparation")
    if (
        case.case_id != "serv_insn_add"
        or case.targets != tuple(TARGETS.values())
        or case.script != "b0.tcl"
        or "load.tcl" not in case.environment or "serv.init" not in case.environment
    ):
        raise ValueError("Unexpected original SERV case inventory")
    if json.loads(manifest_path.read_bytes()) != {"case_id": case.case_id, "sha256": inputs}:
        raise ValueError("Prepared SERV manifest and case inputs differ")
    return case


def phase_budgets(settings, max_fresh_helpers):
    budgets = {
        "initial": settings.prove_limit_seconds,
        "target_retry": settings.prove_limit_seconds,
        "candidate": 5, "recheck": 5, "sst": 5,
    }
    longest_phase = max(
        budgets["initial"], budgets["candidate"],
        max_fresh_helpers * budgets["recheck"] + max(budgets["target_retry"], budgets["sst"]),
    )
    if settings.watchdog_seconds <= longest_phase + SETUP_ALLOWANCE_SECONDS:
        raise ValueError("SERV watchdog must cover the longest proof phase plus setup")
    return budgets


def prepare(job, cill_exp, choice, *, max_fresh_helpers):
    target = TARGETS[choice]
    directory = job / "prepared"
    prepare_pinned = runpy.run_path(str(PILOT / "prepare.py"))["prepare"]
    prepare_pinned(Path(cill_exp).resolve(strict=True), directory)
    case = read_prepared(directory)
    provenance = case.provenance()
    return {
        "adapter": ADAPTER, "top": "testbench", "target": target,
        "clock": "clock", "reset": "serv.init",
        "original_targets": list(case.targets), "original_assumptions": list(ASSUMPTIONS),
        "prepared_case_sha256": digest((directory / "case.json").read_bytes()),
        "prepared_manifest_sha256": digest((directory / "prepared.json").read_bytes()),
        "source_sha256": provenance["source_sha256"],
        "environment_sha256": provenance["environment_sha256"],
        "settings": asdict(case.settings),
        "budgets": phase_budgets(case.settings, max_fresh_helpers),
    }


def check_prepared(job, descriptor):
    directory = job / "prepared"
    case = read_prepared(directory)
    provenance = case.provenance()
    if (
        digest((directory / "case.json").read_bytes()) != descriptor["prepared_case_sha256"]
        or digest((directory / "prepared.json").read_bytes()) != descriptor["prepared_manifest_sha256"]
        or provenance["source_sha256"] != descriptor["source_sha256"]
        or provenance["environment_sha256"] != descriptor["environment_sha256"]
        or list(case.targets) != descriptor["original_targets"]
        or descriptor["target"] not in case.targets
        or list(ASSUMPTIONS) != descriptor["original_assumptions"]
    ):
        raise ValueError("The prepared SERV proof context changed")
    return case


def tcl_load(job, descriptor):
    """Source only the load script minted by the pinned preparation."""
    targets = " ".join(descriptor["original_targets"])
    assumptions = " ".join(descriptor["original_assumptions"])
    return [
        "source " + runner.tcl_string(job / "prepared" / "load.tcl"),
        f"set expected_targets {{{targets}}}",
        f"set expected_assumptions {{{assumptions}}}",
        "if {[lsort $original_targets] ne [lsort $expected_targets]} {",
        '    error "SERV original assertion roster changed"',
        "}",
        "if {[lsort $original_assumptions] ne [lsort $expected_assumptions]} {",
        '    error "SERV original environment assumption roster changed"',
        "}",
        "civ::emit [dict create event serv_context original_targets $original_targets "
        "original_assumptions $original_assumptions init_state serv.init]",
    ]


def generation_context(job, descriptor):
    case = check_prepared(job, descriptor)
    sources = {}
    omitted = []
    used = 0
    priority = (
        "design.sv", "defines.sv", "rvfi_macros.vh", "rvfi_insn_check.sv",
        "tb.sv", "wrapper.sv", "insn_add.v", "serv_top.v", "serv_state.v",
        "serv_rf_top.v", "serv_alu.v",
    )
    hdl = {name for name, _ in case.inputs if Path(name).suffix in {".sv", ".v", ".vh"}}
    names = [name for name in priority if name in hdl] + sorted(hdl - set(priority))
    for name in names:
        data = (case.directory / name).read_bytes()
        if used + len(data) > SOURCE_TEXT_CAP:
            omitted.append(name)
            continue
        used += len(data)
        sources[name] = data.decode("utf-8")
    return {
        "sources": sources,
        "source_selection": {
            "text_bytes": used, "text_cap_bytes": SOURCE_TEXT_CAP,
            "supplied": list(sources), "omitted": omitted,
        },
        "benchmark": {
            "pin_manifest": json.loads((PILOT / "manifest.json").read_bytes()),
            "prepared_case_manifest": json.loads((case.directory / "case.json").read_bytes()),
            "original_targets": list(case.targets),
            "selected_target": descriptor["target"],
        },
        "environment": {
            "original_assumptions": list(ASSUMPTIONS),
            "fingerprint": descriptor["environment_sha256"],
            "hierarchical_names": "For Jasper candidate expressions, use top-relative internal signal paths.",
        },
        "reset": {
            "signal": "reset", "sequence": [1, 0], "hold_last_value": True,
            "initial_state_file": "serv.init",
            "initial_state": (case.directory / "serv.init").read_text(encoding="utf-8"),
            "diagnostic": "SST is a step query. Its waveform is not initialized reachability evidence.",
        },
    }


def check_native(result, descriptor, phase):
    records = [event for event in result["events"] if event.get("event") == "serv_context"]
    if (
        len(records) != 1
        or records[0].get("original_targets", "").split() != descriptor["original_targets"]
        or sorted(records[0].get("original_assumptions", "").split()) != sorted(ASSUMPTIONS)
        or records[0].get("init_state") != "serv.init"
    ):
        raise ValueError("Missing or incompatible native SERV context record")
    phase_kind = {"initial": "initialized", "final": "initialized_with_helpers"}.get(phase)
    if phase_kind is not None:
        settings = experiments.Settings.from_json(descriptor["settings"])
        target = [
            index for index, event in enumerate(result["events"])
            if event.get("event") == "property" and event.get("property") == descriptor["target"]
            and event.get("query_kind") == phase_kind
        ]
        policies = [
            (index, event) for index, event in enumerate(result["events"])
            if event.get("event") == "proof_policy"
        ]
        proof_expected = phase == "initial" or any(
            event.get("event") == "selected_helper" for event in result["events"]
        )
        if proof_expected or target or policies:
            if (
                len(target) != 1 or len(policies) != 1 or policies[0][0] >= target[0]
                or not experiments.policy_matches(settings, [policies[0][1]])
            ):
                raise ValueError(f"Jasper did not confirm the native SERV {phase} proof policy")
    report_path = Path(result["run_dir"]) / "helper-native.json"
    report = json.loads(report_path.read_bytes())
    version = report.get("version") if isinstance(report, dict) else None
    if not isinstance(version, str) or not version.strip():
        raise ValueError("Missing Jasper version in native SERV proof report")
    return version


def target_status(descriptor, state):
    target = descriptor["target"]
    mode = state.get("mode")
    selected = state.get("verdict") if mode in {"normal", REPLAY_MODE} else state.get("initial_verdict")
    selected = selected if selected in {"proven", "refuted", "error"} else "pending"
    return {
        "arm": "BH",
        "scope": "selected_original_target_only",
        "original_targets": descriptor["original_targets"],
        "selected_target": target,
        "target_statuses": {
            name: selected if name == target else "unattempted" for name in descriptor["original_targets"]
        },
        "whole_case_proved": False,
    }
