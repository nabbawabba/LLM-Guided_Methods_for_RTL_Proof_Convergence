"""Budgeted B0 for one SERV hierarchy case: one prove of both original targets under one case clock.

    python3 -m civ.serv_b0 run --case serv_insn_add --workspace W --cill-exp C --out OUT --jobs 2 --seconds 900
    python3 -m civ.serv_b0 audit --out OUT

`run` makes OUT (a fresh directory) and writes:

  prepared/   the case written by benchmarks/pilot/serv_hierarchy/prepare.py of this checkout: original
              testbench, the two original targets, the five original assumptions, clock and serv.init
  b0.tcl      the only proof script: sources prepared/load.tcl unchanged and runs ONE prove of both targets
  launch.json every parameter, the source identity and the case-clock anchor, written before the native call
  b0.json     the classified record, written after the runner returns

The native call goes through civ.runner (shared ten-slot gate, `--jobs` engine jobs, process-group drain,
width readback). The raw run stays in <workspace>/artifacts/runs/<run_id>; b0.json hashes it, and `audit`
re-derives the whole classification from the retained files without a native call.

Case clock. t0 is taken when `run` starts, before preparation. The deadline is t0 + --seconds. Preparation,
gate queue, Jasper start-up, elaboration and the proof all count. The prove limit is the time left at prove
start (minus --tail-seconds, default 0). Jasper replaces Tcl `clock`, so the script reads `date +%s%3N`.

Credit. A target counts as proven or refuted only when Jasper determined it by the deadline. Its time comes
from the -on_determined callback when that agrees with the final record, else from prove end (an upper bound).
A verdict determined after the deadline is `<verdict>_after_deadline` and not credited. Exit, report writing
and process-group drain after the deadline are reported as overrun; they do not change a verdict that the
callback placed inside the deadline.

Status and exit code (run and audit):
  0 admissible       clean run, every binding, policy and width check holds; labels are evidence
  1 inadmissible     the run is clean but a binding, policy, width or input check failed
  3 infrastructure   the run itself was not clean (watchdog, tool error, drain, ...); consistently recorded
  4 audit_failed     audit only: retained files are missing, altered or no longer re-derive
  2 refused          bad arguments or a refusal before any record exists
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import socket
import subprocess
import sys
import time

from . import experiments, helper_flow, runner

REPO = Path(__file__).resolve().parents[2]
SUITE = REPO / "benchmarks" / "pilot" / "serv_hierarchy"
SCRIPT, LAUNCH, RECORD, REPORT = "b0.tcl", "launch.json", "b0.json", "b0-report.json"
WIDTHS = (2, 4, 8)
ANCHOR_KIND = "run_start_before_prepare"
KIND = "serv_b0"

PROVEN, REFUTED = "proven", "refuted"
AT_DEADLINE = "censored_at_deadline"
BEFORE_PROVE = "censored_before_prove"
INFRASTRUCTURE = "censored_infrastructure"
INCONCLUSIVE = "inconclusive"
LATE = {"proven_after_deadline", "refuted_after_deadline"}
ADMISSIBLE, INADMISSIBLE, INFRASTRUCTURE_STATUS, AUDIT_FAILED = "admissible", "inadmissible", "infrastructure", "audit_failed"
EXIT = {ADMISSIBLE: 0, INADMISSIBLE: 1, INFRASTRUCTURE_STATUS: 3, AUDIT_FAILED: 4}


class Refused(Exception):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def write_new(path, data):
    with Path(path).open("xb") as stream:
        stream.write(data)


def number(value):
    try:
        found = float(value)
    except (TypeError, ValueError):
        return None
    return found if found == found else None


def epoch(event, key="epoch_ms"):
    try:
        return int(event[key])
    except (KeyError, TypeError, ValueError):
        return None


def plain(name):
    return str(name).removeprefix("<embedded>::")


def source_identity():
    def git(*args):
        found = subprocess.run(["git", "-C", str(REPO), *args], text=True, capture_output=True)
        return found.stdout.strip() if found.returncode == 0 else None
    status = git("status", "--porcelain")
    return {"repository": str(REPO), "commit": git("rev-parse", "HEAD"),
            "porcelain_lines": None if status is None else len(status.splitlines())}


# --- script -----------------------------------------------------------------------------------

def render_script(load_tcl, launch_epoch_ms, wall_ms, tail_ms, quote=runner.tcl_string):
    """The complete B0 script. Every parameter is a literal so `audit` can re-render it byte for byte."""
    return "\n".join([
        "# Budgeted B0 rendered by civ.serv_b0: the prepared load.tcl (original testbench, targets, five",
        "# assumptions, clock, serv.init) is sourced unchanged; both original targets share ONE prove and the",
        "# case deadline. No per-property limit is set. Jasper replaces Tcl `clock`; GNU date is used instead.",
        "proc civ_b0_now {} {return [exec date +%s%3N]}",
        "proc civ_b0_mark {mark args} {",
        "    civ::emit [dict create event b0_mark mark $mark epoch_ms [civ_b0_now] {*}$args]",
        "}",
        "proc civ_b0_try {args} {",
        "    if {[catch {uplevel #0 $args} value]} {return unavailable}",
        "    return $value",
        "}",
        "civ_b0_mark script_start",
        f"set civ_b0_launch_ms {int(launch_epoch_ms)}",
        f"set civ_b0_wall_ms {int(wall_ms)}",
        f"set civ_b0_tail_ms {int(tail_ms)}",
        "set civ_b0_deadline_ms [expr {$civ_b0_launch_ms + $civ_b0_wall_ms}]",
        f"civ_b0_mark anchor anchor_kind {ANCHOR_KIND} anchor_ms $civ_b0_launch_ms deadline_ms $civ_b0_deadline_ms",
        "source " + quote(load_tcl),
        "civ_b0_mark loaded load_tcl [file normalize " + quote(load_tcl) + "]",
        "set_engine_mode auto",
        "civ::limits",
        "set civ_b0_policy_ms [civ_b0_now]",
        "set civ_b0_limit_s [expr {($civ_b0_deadline_ms - $civ_b0_policy_ms - $civ_b0_tail_ms) / 1000}]",
        "if {$civ_b0_limit_s < 1} {",
        "    civ_b0_mark budget_exhausted limit_s $civ_b0_limit_s",
        "} else {",
        "    set_prove_time_limit ${civ_b0_limit_s}s",
        "    civ::emit [dict create event proof_policy purpose b0 epoch_ms $civ_b0_policy_ms \\",
        "        requested_limit_seconds $civ_b0_limit_s prove_time_limit [get_prove_time_limit] \\",
        "        engine_mode [get_engine_mode] \\",
        "        per_property_time_limit [civ_b0_try get_prove_per_property_time_limit] \\",
        "        per_property_time_limit_factor [civ_b0_try get_prove_per_property_time_limit_factor] \\",
        "        proofgrid_max_jobs [civ_b0_try get_proofgrid_max_jobs] \\",
        "        proofgrid_max_local_jobs [civ_b0_try get_proofgrid_max_local_jobs]]",
        "    # Persist each determined status when Jasper reports it; never raises into prove.",
        "    proc civ_b0_determined {args} {",
        "        catch {",
        "            set property [lindex $args 1]",
        "            set record [dict create event b0_determined arguments $args property $property epoch_ms [civ_b0_now]]",
        "            if {[catch {get_property_info $property} info]} {",
        "                dict set record info_error $info",
        "            } else {",
        "                foreach key {status validity_status time engine trace_length} {",
        "                    if {[dict exists $info $key]} {dict set record $key [dict get $info $key]}",
        "                }",
        "            }",
        "            civ::emit $record",
        "        }",
        "    }",
        "    civ_b0_mark prove_start",
        "    set civ_b0_result [prove -property $original_targets -on_determined civ_b0_determined]",
        "    civ_b0_mark prove_end result $civ_b0_result",
        "    foreach civ_b0_target $original_targets {civ::record $civ_b0_target initialized $civ_b0_result}",
        "    civ_b0_mark recorded",
        "    if {[catch {report -json -file " + REPORT + "} civ_b0_message]} {",
        "        civ_b0_mark report_error message $civ_b0_message",
        "    }",
        "}",
        "civ_b0_mark script_end",
        "",
    ]).encode()


# --- classification (pure) ----------------------------------------------------------------------

def width_problems(readback_text, policy, jobs):
    """Jasper's own proofgrid caps must equal the requested width: runner readback (start and end) and policy."""
    problems = []
    rows = re.findall(r"^at=(\S+) requested=(\S+) max_jobs=(\S+) max_local_jobs=(\S+)$", readback_text or "", re.M)
    if [r[0] for r in rows] != ["start", "end"]:
        problems.append(f"width readback rows {[r[0] for r in rows]}, expected start and end")
    for at, requested, max_jobs, max_local in rows:
        if any(not value.isdigit() or int(value) != jobs for value in (requested, max_jobs, max_local)):
            problems.append(f"width readback at {at} is not numerically {jobs}: {requested}/{max_jobs}/{max_local}")
    if policy is not None:
        for key in ("proofgrid_max_jobs", "proofgrid_max_local_jobs"):
            if not str(policy.get(key, "")).isdigit() or int(policy[key]) != jobs:
                problems.append(f"policy readback {key}={policy.get(key)!r}, not {jobs}")
    return problems


def per_property(policy, console_text, prove_reason):
    """Can a per-property limit have stopped a target? True, False, or None when unknown.

    Jasper's default per-property limit grows by a factor on every scan and is then never a stop reason;
    a factor of 0 makes it one.
    """
    factor = number(policy.get("per_property_time_limit_factor")) if policy else None
    lines = re.findall(r"per_property_time_limit\s*=\s*(.+)", console_text or "")
    setting = lines[-1].strip() if lines else None
    if prove_reason == "per_property_time_limit" or factor == 0:
        possible = True
    elif factor is not None:
        possible = False
    elif setting is not None:
        possible = not re.search(r"\^\s*scan", setting)
    else:
        possible = None
    return {"readback_limit": policy.get("per_property_time_limit") if policy else None,
            "readback_factor": policy.get("per_property_time_limit_factor") if policy else None,
            "console_setting": setting, "per_property_stop_possible": possible}


class Policy:
    """policy_matches(limit, event) and classify(event) from civ.experiments at this run's width."""

    def __init__(self, jobs, watchdog, queue_timeout):
        self.jobs, self.watchdog, self.queue_timeout = jobs, watchdog, queue_timeout

    def __call__(self, limit_s, event):
        settings = experiments.Settings("serial", "auto", self.jobs, float(limit_s), float(self.watchdog),
                                        float(self.queue_timeout))
        return experiments.policy_matches(settings, [event])

    def classify(self, event):
        return experiments.classify(event)


def classify(launch, result, manifest, console_text, readback_text, integrity_errors=()):
    """Per-target and case labels from one retained run. Pure: no file or native access."""
    targets = list(launch["original_targets"])
    render = launch["render"]
    wall_ms, tail_ms, jobs = int(render["wall_ms"]), int(render["tail_ms"]), int(launch["jobs"])
    policy_check = Policy(jobs, launch["watchdog_seconds"], launch["queue_timeout_seconds"])
    events = [e for e in result.get("events") or [] if isinstance(e, dict)]
    problems = list(integrity_errors)

    marks = {}
    for event in events:
        if event.get("event") == "b0_mark":
            if event.get("mark") in marks:
                problems.append(f"repeated mark {event.get('mark')}")
            marks.setdefault(event.get("mark"), event)
    policies = [e for e in events if e.get("event") == "proof_policy"]
    finals, unexpected = {}, set()
    for event in events:
        if event.get("event") != "property" or event.get("query_kind") != "initialized":
            continue
        name = event.get("property")
        if name not in targets:
            unexpected.add(str(name))
        elif name in finals:
            problems.append(f"repeated final record for {name}")
        else:
            finals[name] = event
    callbacks = {}
    for event in events:
        if event.get("event") == "b0_determined":
            for target in targets:
                if plain(event.get("property")) == plain(target):
                    callbacks.setdefault(target, event)
    if unexpected:
        problems.append("unexpected initialized targets: " + ", ".join(sorted(unexpected)))

    anchor = marks.get("anchor") or {}
    anchor_ms, deadline_ms = epoch(anchor, "anchor_ms"), epoch(anchor, "deadline_ms")
    if (anchor.get("anchor_kind") != ANCHOR_KIND or anchor_ms != int(render["launch_epoch_ms"])
            or deadline_ms is None or deadline_ms != anchor_ms + wall_ms):
        problems.append("missing or inconsistent deadline anchor")
    if (marks.get("loaded") or {}).get("load_tcl") != render["load_tcl"]:
        problems.append("the run did not record loading this directory's prepared load.tcl")

    exhausted = "budget_exhausted" in marks
    prove_start, prove_end = epoch(marks.get("prove_start")), epoch(marks.get("prove_end"))
    prove_reason = (marks.get("prove_end") or {}).get("result")
    policy = policies[0] if len(policies) == 1 else None
    limit_s = None
    fair = {"single_prove_of_both_targets": False, "native_time_limit_matches": False,
            "requested_limit_consistent": False}
    if policy is not None:
        limit_s = number(policy.get("requested_limit_seconds"))
        policy_ms = epoch(policy)
        fair["single_prove_of_both_targets"] = (
            prove_start is not None and prove_end is not None and set(finals) == set(targets))
        fair["native_time_limit_matches"] = limit_s is not None and policy_check(limit_s, policy)
        fair["requested_limit_consistent"] = (
            limit_s is not None and policy_ms is not None and deadline_ms is not None
            and int(limit_s) == (deadline_ms - policy_ms - tail_ms) // 1000)
    fair.update(per_property(policy, console_text, prove_reason))
    width = width_problems(readback_text, policy, jobs)
    fair["width_readback_matches"] = not width
    if not exhausted:
        if policy is None:
            problems.append("expected exactly one proof_policy event")
        elif not all(fair[key] for key in ("single_prove_of_both_targets", "native_time_limit_matches",
                                           "requested_limit_consistent")):
            problems.append("prove policy not verified")
        if fair["per_property_stop_possible"] is True:
            problems.append("a per-property limit could stop a target")
    problems += width

    clean = helper_flow.clean_result(result)
    usable = clean and not problems
    per_target = {}
    for target in targets:
        final, callback = finals.get(target), callbacks.get(target)
        entry = {"label": None, "jasper_final": final, "on_determined": callback,
                 "jasper_time_seconds": None if final is None else number(final.get("time")),
                 "determined_epoch_ms": None, "determined_time_source": None, "determined_seconds_from_anchor": None}
        if not clean:
            entry["label"] = INFRASTRUCTURE
            entry["native_status_before_failure"] = None if callback is None else callback.get("status")
        elif problems:
            entry["label"] = INCONCLUSIVE
        elif exhausted:
            entry["label"] = BEFORE_PROVE
        else:
            verdict = policy_check.classify(final)
            if verdict in (PROVEN, REFUTED):
                agrees = callback is not None and callback.get("status") in (None, final.get("status"))
                at = epoch(callback) if agrees else prove_end
                entry["determined_epoch_ms"] = at
                entry["determined_time_source"] = "on_determined" if agrees else "prove_end_upper_bound"
                entry["determined_seconds_from_anchor"] = (at - anchor_ms) / 1000
                entry["label"] = verdict if at <= deadline_ms else verdict + "_after_deadline"
            elif final.get("status") == "undetermined" and final.get("raw_reason") == "time_limit":
                entry["label"] = AT_DEADLINE
            else:
                entry["label"] = INCONCLUSIVE
        per_target[target] = entry

    labels = {entry["label"] for entry in per_target.values()}
    if labels == {PROVEN}:
        case = PROVEN
    elif REFUTED in labels:
        case = REFUTED
    elif labels <= {PROVEN, AT_DEADLINE} | LATE:
        case = AT_DEADLINE
    elif labels == {INFRASTRUCTURE}:
        case = INFRASTRUCTURE
    elif labels == {BEFORE_PROVE}:
        case = BEFORE_PROVE
    else:
        case = INCONCLUSIVE
    determined = [e["determined_seconds_from_anchor"] for e in per_target.values() if e["label"] == PROVEN]

    def since(a, b):
        return None if a is None or b is None else (b - a) / 1000

    script_start, script_end = epoch(marks.get("script_start")), epoch(marks.get("script_end"))
    timing = {
        "case_seconds": wall_ms / 1000, "tail_reserve_seconds": tail_ms / 1000,
        "anchor_kind": anchor.get("anchor_kind"),
        "queue_seconds": number(manifest.get("queue_seconds")),
        "runner_elapsed_seconds": number(result.get("elapsed_seconds")),
        "anchor_to_script_start_seconds": since(anchor_ms, script_start),
        "load_seconds": since(script_start, epoch(marks.get("loaded"))),
        "requested_prove_limit_seconds": limit_s,
        "prove_wall_seconds": since(prove_start, prove_end),
        "record_and_report_seconds": since(prove_end, script_end),
        "script_end_after_deadline_seconds": None if script_end is None or deadline_ms is None
        else max(0.0, (script_end - deadline_ms) / 1000),
        "drain_seconds": result.get("drain_seconds"),
    }
    return {
        "case_label": case,
        "case_seconds_from_anchor": max(determined) if case == PROVEN else None,
        "censored_at_seconds": wall_ms / 1000 if case == AT_DEADLINE else None,
        "proven_within_deadline": sorted(t for t, e in per_target.items() if e["label"] == PROVEN),
        "evidence_usable": usable, "run_clean": clean, "run_outcome": result.get("outcome"),
        "prove_result": prove_reason, "engine_jobs": jobs, "problems": problems, "fairness": fair,
        "targets": per_target, "timing": timing,
    }


def status_of(classification):
    if classification["evidence_usable"]:
        return ADMISSIBLE
    return INADMISSIBLE if classification["run_clean"] else INFRASTRUCTURE_STATUS


# --- retained inputs and run ---------------------------------------------------------------------

def prepared_problems(out, launch):
    """The prepared case as launch.json bound it: case.json digest, every pinned input, identity, targets,
    provenance and the exact load.tcl path the script sources. Never raises; returns problems."""
    prepared = Path(out) / "prepared"
    try:
        data = (prepared / "case.json").read_bytes()
    except OSError as error:
        return [f"prepared case.json unreadable: {error}"]
    problems = []
    if digest(data) != launch.get("prepared_case_sha256"):
        problems.append("prepared case.json digest differs from launch.json")
    try:
        case = experiments.Case.load(prepared / "case.json")
        case.verify_inputs()
    except (OSError, ValueError) as error:
        return problems + [f"prepared case does not verify: {error}"]
    if case.case_id != launch.get("case_id") or list(case.targets) != launch.get("original_targets"):
        problems.append("prepared case identity or targets differ from launch.json")
    if case.provenance() != launch.get("prepared_case"):
        problems.append("prepared case provenance differs from launch.json")
    if launch.get("render", {}).get("load_tcl") != str((prepared / "load.tcl").resolve()):
        problems.append("launch.json does not bind this directory's prepared load.tcl")
    return problems


def read_run(run_dir):
    run_dir = Path(run_dir)
    result = json.loads((run_dir / "result.json").read_bytes())
    manifest = json.loads((run_dir / "manifest.json").read_bytes())
    events, errors = runner.read_events(run_dir / "events.jsonl")
    problems = [] if not errors and events == result.get("events") else ["events.jsonl and result.json disagree"]
    texts = {}
    for name in ("console.log", runner.WIDTH_READBACK_FILE):
        path = run_dir / name
        texts[name] = path.read_text(errors="replace") if path.is_file() else ""
    return result, manifest, texts["console.log"], texts[runner.WIDTH_READBACK_FILE], problems


def artifact_hashes(run_dir):
    names = ("manifest.json", "result.json", "events.jsonl", "console.log", runner.WIDTH_READBACK_FILE, REPORT)
    return {name: digest((Path(run_dir) / name).read_bytes()) if (Path(run_dir) / name).is_file() else None
            for name in names}


def binding_errors(out, launch, manifest, result):
    """The retained run must be this cell's script, width, watchdog and readback."""
    errors = []
    if Path(str(manifest.get("script", ""))).resolve() != (Path(out) / SCRIPT).resolve():
        errors.append("runner manifest names another script")
    if manifest.get("script_sha256") != launch["script_sha256"]:
        errors.append("runner manifest script digest differs from launch.json")
    if manifest.get("engine_jobs") != launch["jobs"]:
        errors.append(f"runner engine_jobs is not {launch['jobs']}")
    if number(manifest.get("watchdog_seconds")) != float(launch["watchdog_seconds"]):
        errors.append("runner watchdog differs from launch.json")
    if manifest.get("width_readback") != runner.WIDTH_READBACK_FILE:
        errors.append("runner width readback was not enabled")
    if manifest.get("run_id") != result.get("run_id"):
        errors.append("manifest and result name different runs")
    return errors


# --- commands ------------------------------------------------------------------------------------

def prepare_case(cill_exp, case_id, prepared):
    """This checkout's own serv_hierarchy preparation (hash-checked CIll sources)."""
    runpy.run_path(str(SUITE / "prepare.py"))["prepare"](Path(cill_exp).resolve(strict=True), case_id, prepared)


def run(args):
    t0_ms, t0 = int(time.time() * 1000), time.monotonic()      # the case clock starts here, before preparation
    if args.jobs not in WIDTHS:
        raise Refused(f"--jobs must be one of {WIDTHS}")
    if args.tail_seconds < 0 or not args.seconds > args.tail_seconds + 1 or args.grace_seconds <= 0:
        raise Refused("need --seconds > --tail-seconds + 1, --tail-seconds >= 0 and --grace-seconds > 0")
    suite = json.loads((SUITE / "manifest.json").read_text())
    if args.case not in {c["case_id"] for c in suite["cases"]}:
        raise Refused(f"{args.case} is not a serv_hierarchy case of this checkout")
    workspace, out = Path(args.workspace).resolve(), Path(args.out).resolve()
    if not args.dry_run and not (workspace / "cadencerc").is_file():
        raise Refused(f"{workspace} has no cadencerc")
    out.mkdir()                                                  # refuses an existing directory
    prepare_case(args.cill_exp, args.case, out / "prepared")
    case = experiments.Case.load(out / "prepared" / "case.json")
    case.verify_inputs()
    if case.case_id != args.case or list(case.targets) != suite["original_targets"] or len(case.targets) != 2:
        raise Refused("the prepared case does not carry exactly the two original targets")
    if not {"load.tcl", "serv.init"} <= set(case.environment):
        raise Refused("the prepared case does not pin load.tcl and serv.init")
    watchdog = args.seconds + args.grace_seconds
    launch = {
        "schema_version": 1, "kind": KIND, "case_id": case.case_id, "host": socket.getfqdn(),
        "source": source_identity(), "workspace": str(workspace), "cill_exp": str(Path(args.cill_exp).resolve()),
        "out": str(out), "original_targets": list(case.targets), "prepared_case": case.provenance(),
        "prepared_case_sha256": digest((out / "prepared" / "case.json").read_bytes()),
        "jobs": args.jobs, "watchdog_seconds": watchdog, "queue_timeout_seconds": args.queue_timeout_seconds,
        "prepare_seconds": time.monotonic() - t0, "load_average": list(os.getloadavg()),
        "dry_run": args.dry_run,
        "render": {"load_tcl": str((out / "prepared" / "load.tcl").resolve()), "launch_epoch_ms": t0_ms,
                   "wall_ms": int(round(args.seconds * 1000)), "tail_ms": int(round(args.tail_seconds * 1000))},
    }
    script = render_script(**launch["render"])
    write_new(out / SCRIPT, script)
    launch["script_sha256"] = digest(script)
    write_new(out / LAUNCH, json_bytes(launch))
    if args.dry_run:
        print(json.dumps({"out": str(out), "script": str(out / SCRIPT), "launched": False}))
        return 0
    try:
        result = runner.run(out / SCRIPT, f"serv-b0-{case.case_id}", timeout=watchdog, jobs=args.jobs,
                            workspace_root=str(workspace), queue_timeout=args.queue_timeout_seconds,
                            width_readback=True)
    except Exception as error:
        write_new(out / RECORD, json_bytes({"schema_version": 1, "kind": KIND,
                                            "launcher_error": f"{type(error).__name__}: {error}",
                                            "case_wall_seconds": time.monotonic() - t0}))
        raise
    case_wall = time.monotonic() - t0
    # The prepared inputs and script after the run, exactly as audit re-checks them later.
    launch_time = prepared_problems(out, launch)
    if (out / SCRIPT).read_bytes() != script:
        launch_time.append(f"{SCRIPT} changed")
    result, manifest, console, readback, read_problems = read_run(result["run_dir"])
    integrity = launch_time + read_problems + binding_errors(out, launch, manifest, result)
    classification = classify(launch, result, manifest, console, readback, integrity)
    status = status_of(classification)
    record = {
        "schema_version": 1, "kind": KIND, "case_id": case.case_id, "status": status,
        "launch_sha256": digest((out / LAUNCH).read_bytes()),
        "run": {"run_id": result["run_id"], "run_dir": result["run_dir"],
                "artifact_sha256": artifact_hashes(result["run_dir"])},
        "launch_time_integrity_errors": launch_time,
        "case_wall_seconds": case_wall,
        "deadline_overrun_seconds": max(0.0, case_wall - args.seconds),
        "load_average_after": list(os.getloadavg()),
        "classification": classification,
    }
    write_new(out / RECORD, json_bytes(record))
    print(json.dumps({"out": str(out), "status": status, "case_label": classification["case_label"],
                      "jobs": args.jobs, "targets": {t: e["label"] for t, e in classification["targets"].items()},
                      "evidence_usable": classification["evidence_usable"], "problems": classification["problems"],
                      "case_wall_seconds": case_wall}))
    return EXIT[status]


def audit(args):
    """Re-derive a finished directory from retained files only. Never raises on missing or altered files: every
    such defect is an audit problem (status audit_failed, exit 4)."""
    out = Path(args.out).resolve()
    report = {"out": str(out), "status": AUDIT_FAILED, "audit_problems": [], "classification_matches": False,
              "differing_keys": [], "case_label": None, "evidence_usable": None, "problems": None, "targets": None}

    def finish():
        print(json.dumps(report))
        return EXIT[report["status"]]
    problems = report["audit_problems"]
    try:
        launch_bytes = (out / LAUNCH).read_bytes()
        launch, record = json.loads(launch_bytes), json.loads((out / RECORD).read_bytes())
    except (OSError, ValueError) as error:
        problems.append(f"cannot read {LAUNCH} / {RECORD}: {error}")
        return finish()
    if "classification" not in record:
        problems.append(f"{RECORD} carries no classification: {record.get('launcher_error')}")
        return finish()
    if record.get("launch_sha256") != digest(launch_bytes):
        problems.append("launch.json changed after the run")
    try:
        script = (out / SCRIPT).read_bytes()
        if script != render_script(**launch["render"]) or digest(script) != launch["script_sha256"]:
            problems.append(f"{SCRIPT} is not the script re-rendered from launch.json")
    except (OSError, KeyError, TypeError) as error:
        problems.append(f"{SCRIPT} cannot be re-rendered: {error}")
    problems += prepared_problems(out, launch)                  # digest, Case.load + verify_inputs, identity, path
    run_dir = (record.get("run") or {}).get("run_dir")
    if not isinstance(run_dir, str):
        problems.append(f"{RECORD} names no retained run")
        return finish()
    if artifact_hashes(run_dir) != record["run"].get("artifact_sha256"):
        problems.append("retained run artifacts changed")
    try:
        result, manifest, console, readback, read_problems = read_run(run_dir)
    except (OSError, ValueError) as error:
        problems.append(f"retained run unreadable: {error}")
        return finish()
    integrity = list(record.get("launch_time_integrity_errors", [])) + read_problems + \
        binding_errors(out, launch, manifest, result)
    again, stored = classify(launch, result, manifest, console, readback, integrity), record["classification"]
    report["differing_keys"] = sorted(k for k in set(again) | set(stored) if again.get(k) != stored.get(k))
    report["classification_matches"] = not report["differing_keys"]
    report.update(case_label=again["case_label"], evidence_usable=again["evidence_usable"],
                  problems=again["problems"], targets={t: e["label"] for t, e in again["targets"].items()})
    if record.get("status") != status_of(again):
        problems.append("recorded status differs from the re-derived status")
    if not problems and report["classification_matches"]:
        report["status"] = status_of(again)
    return finish()


def parser():
    top = argparse.ArgumentParser(prog="python3 -m civ.serv_b0", description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = top.add_subparsers(dest="command", required=True)
    go = commands.add_parser("run", help="prepare a fresh case directory and run its one B0 call")
    go.add_argument("--case", required=True, help="serv_hierarchy case id, e.g. serv_insn_add")
    go.add_argument("--workspace", required=True, help="shared workspace root (cadencerc, run gate, artifacts/runs)")
    go.add_argument("--cill-exp", required=True, help="upstream CIll checkout used by prepare.py")
    go.add_argument("--out", required=True, help="fresh output directory (must not exist)")
    go.add_argument("--jobs", required=True, type=int, choices=WIDTHS, help="engine jobs (Jasper width) per call")
    go.add_argument("--seconds", required=True, type=float, help="case clock from run start, e.g. 900")
    go.add_argument("--tail-seconds", type=float, default=0.0, help="kept back from the prove limit (default 0)")
    go.add_argument("--grace-seconds", type=float, default=180.0, help="runner watchdog = seconds + grace")
    go.add_argument("--queue-timeout-seconds", type=float, default=300.0)
    go.add_argument("--dry-run", action="store_true", help="prepare and render only; no native call")
    check = commands.add_parser("audit", help="re-derive a finished run directory; no native call")
    check.add_argument("--out", required=True)
    return top


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return run(args) if args.command == "run" else audit(args)
    except (Refused, OSError, ValueError) as error:
        print(f"serv_b0: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
