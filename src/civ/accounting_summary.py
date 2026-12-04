"""Offline summary of recorded experiment envelopes and task records.

Reads only files written by ``civ.accounting``. No Jasper, no model, no network.

What it reports, and what it refuses to compute:

* Case completion latency comes from the coordinator's own validated envelope.
  Without a trustworthy envelope it is ``unknown``; it is never rebuilt from
  task spans.
* Accumulated backend work time is the sum of leaf primary intervals only.
  Group spans are excluded, a group whose child relation is malformed makes both
  records untrusted, and secondary intervals that sit inside another are never
  added.
* One physical native run counts once even if two task records point at it.
  Duplicates that disagree make the affected totals untrusted rather than
  letting the first record stand for the run.
* A mixed-purpose invocation counts once, in a mixed bucket.
* Only evidenced launches are counted as calls; attempts with no launch and
  attempts whose launch is unknown keep their spent time in their own buckets.
* Token sides are counted independently, and unknown is never zero. Session cost
  snapshots stay ordered and raw: one clearly final complete dedicated snapshot
  may be attributed once, and anything else is ``unknown``. Nothing is summed or
  differenced.
* Malformed or conflicting records are listed and excluded, and a case says
  plainly whether its totals are trusted and complete.
"""

import argparse
import json
import math
from pathlib import Path
import re

from .accounting import EXECUTION_CLASSES, MIXED, PROCESS_STATUSES, PURPOSES


IDENTIFIER = re.compile(r"[0-9a-f]{32}")
UNKNOWN_LATENCY = "unknown_no_trustworthy_envelope"
START_SUFFIX = ".start.json"
MARKER_SUFFIX = ".marker.json"


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def is_identifier(value):
    return isinstance(value, str) and IDENTIFIER.fullmatch(value) is not None


def finite(value):
    return (
        not isinstance(value, bool) and isinstance(value, (int, float))
        and math.isfinite(value) and value >= 0
    )


def read_json(path):
    try:
        value = json.loads(Path(path).read_bytes())
    except (OSError, ValueError) as exc:
        return None, f"{path.name}: unreadable ({exc})"
    if not isinstance(value, dict):
        return None, f"{path.name}: not a JSON object"
    return value, None


def primary_seconds(record):
    name = record.get("primary_interval")
    for item in record.get("intervals") or ():
        if isinstance(item, dict) and item.get("name") == name:
            return item.get("seconds")
    return None


def validate_envelope(record):
    """An envelope is trustworthy only if it says who measured what, and how."""
    problems = []
    if record.get("schema_version") != 1 or record.get("kind") != "experiment":
        problems.append("unexpected schema version or record kind")
    if not is_identifier(record.get("experiment_id")):
        problems.append("experiment_id is not an opaque hex identifier")
    state = record.get("state")
    if state not in ("started", "finished"):
        problems.append(f"unknown envelope state {state!r}")
    for field in ("case_id", "arm", "execution_mode"):
        if not is_text(record.get(field)):
            problems.append(f"missing {field}")
    if record.get("execution_class") not in EXECUTION_CLASSES:
        problems.append("missing or unknown execution class")
    clock = record.get("clock")
    if not isinstance(clock, dict) or not is_text(clock.get("host")) \
            or clock.get("source") != "time.monotonic":
        problems.append("missing clock host or monotonic clock source")
    pause = record.get("declared_pause_seconds")
    if pause is not None and not finite(pause):
        problems.append("declared pause is not a finite nonnegative duration")
    unmatched = record.get("unmatched_pause_markers")
    if unmatched is not None and (isinstance(unmatched, bool)
                                  or not isinstance(unmatched, int) or unmatched < 0):
        problems.append("unmatched pause marker count is not a nonnegative integer")
    if state == "finished":
        if not is_text(record.get("outcome")):
            problems.append("finished envelope without an outcome")
        latency = record.get("case_latency_seconds")
        if latency is not None and not finite(latency):
            problems.append("case latency is not a finite nonnegative duration")
        if latency is not None and not is_text(record.get("case_latency_includes")):
            problems.append("case latency does not say what it includes")
    return problems


def validate_task(record, experiments):
    """Return the problems that make one task record untrustworthy."""
    problems = []
    if record.get("schema_version") != 1 or record.get("kind") != "task":
        problems.append("unexpected schema version or record kind")
    if not is_identifier(record.get("task_id")):
        problems.append("task_id is not an opaque hex identifier")
    if record.get("state") != "finished":
        problems.append("published record is not in the finished state")
    backend = record.get("backend")
    purposes = PURPOSES.get(backend) if isinstance(backend, str) else None
    if purposes is None:
        problems.append(f"unknown backend {backend!r}")
    else:
        purpose = record.get("purpose")
        if purpose == MIXED:
            mix = record.get("purpose_mix")
            if (not isinstance(mix, list) or len(mix) < 2
                    or any(not isinstance(item, str) for item in mix)
                    or not set(mix) <= set(purposes)):
                problems.append("mixed purpose without at least two declared purposes")
        elif not isinstance(purpose, str) or purpose not in purposes:
            problems.append(f"purpose {purpose!r} is not declared for {backend}")
    if record.get("process_status") not in PROCESS_STATUSES:
        problems.append(f"unknown process status {record.get('process_status')!r}")
    for field in ("case_id", "arm"):
        if not is_text(record.get(field)):
            problems.append(f"missing {field}")
    if not isinstance(record.get("leaf"), bool):
        problems.append("leaf must be exactly true or false")
    attempt = record.get("attempt")
    if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
        problems.append("attempt must be a positive integer")
    launch = record.get("launch")
    if not isinstance(launch, dict):
        problems.append("missing launch evidence")
    else:
        count = launch.get("count")
        if isinstance(count, bool) or count not in (0, 1, None):
            problems.append("launch count must be 0, 1 or null")
        if not isinstance(launch.get("basis"), list) or not launch["basis"]:
            problems.append("launch evidence without a basis")
    intervals = record.get("intervals")
    if not isinstance(intervals, list) or not intervals:
        problems.append("no intervals")
    else:
        names = []
        for item in intervals:
            if not isinstance(item, dict) or not is_text(item.get("name")):
                problems.append("malformed interval")
                continue
            names.append(item["name"])
            seconds = item.get("seconds")
            if seconds is not None and not finite(seconds):
                problems.append(f"interval {item['name']} is not a finite nonnegative duration")
        if len(set(names)) != len(names):
            problems.append("duplicate interval names")
        if record.get("primary_interval") not in names:
            problems.append("primary interval is not one of this task's intervals")
    owner = record.get("experiment_id")
    if owner is not None:
        if not is_identifier(owner):
            problems.append("experiment_id is not an opaque hex identifier")
        else:
            envelope = experiments.get(owner)
            if envelope is None:
                problems.append("experiment_id has no envelope in this directory")
            elif (envelope.get("case_id"), envelope.get("arm")) != (record.get("case_id"),
                                                                    record.get("arm")):
                problems.append("case identity differs from its experiment envelope")
    parent = record.get("parent_task_id")
    if parent is not None and not is_identifier(parent):
        problems.append("parent_task_id is not an opaque hex identifier")
    group = record.get("group_id")
    if group is not None and not is_text(group):
        problems.append("group_id must be nonempty text when present")
    return problems


def validate_graph(tasks):
    """Check the parent relation, which decides what may be summed.

    A parent that is itself marked as a leaf would be counted twice, so both
    records are untrusted. Orphans, cross-case parents and cycles are refused
    the same way.
    """
    by_id = {record["task_id"]: record for record in tasks}
    problems = {}

    def note(task_id, problem):
        problems.setdefault(task_id, [])
        if problem not in problems[task_id]:
            problems[task_id].append(problem)

    for record in tasks:
        parent_id = record.get("parent_task_id")
        if parent_id is None:
            continue
        task_id = record["task_id"]
        parent = by_id.get(parent_id)
        if parent is None:
            note(task_id, "parent_task_id has no record in this directory")
            continue
        if parent.get("leaf") is not False:
            note(task_id, "parent task is itself marked as a leaf")
            note(parent_id, "this task is a parent while marked as a leaf")
        # Ownership includes the declared run group: a parent from another run of
        # the same case and arm is not this task's parent.
        if case_key(parent) != case_key(record):
            note(task_id, "parent task belongs to another case, arm, run group or experiment")
            note(parent_id, "child task belongs to another case, arm, run group or experiment")
        seen, cursor = {task_id}, parent_id
        while cursor is not None:
            if cursor in seen:
                note(task_id, "parent chain contains a cycle")
                note(cursor, "parent chain contains a cycle")
                break
            seen.add(cursor)
            ancestor = by_id.get(cursor)
            cursor = None if ancestor is None else ancestor.get("parent_task_id")
    return problems


def deduplicate_runs(tasks):
    """One physical native run counts once; disagreeing duplicates count never."""
    groups = {}
    for record in tasks:
        run_id = (record.get("artifacts") or {}).get("run_id")
        if record.get("backend") != "jasper" or not is_text(run_id):
            continue
        groups.setdefault(run_id, []).append(record)
    excluded, conflicting, reports = set(), set(), []
    for run_id in sorted(groups):
        members = sorted(groups[run_id], key=lambda record: record["task_id"])
        if len(members) < 2:
            continue
        signature = {
            # Ownership is part of the identity: one physical run claimed by two
            # runs or cases is a conflict, not a first-wins attribution.
            (repr(primary_seconds(record)), (record.get("launch") or {}).get("count"),
             record.get("process_status"), record.get("purpose"), case_key(record))
            for record in members
        }
        identifiers = [record["task_id"] for record in members]
        if len(signature) == 1:
            excluded.update(identifiers[1:])
            reports.append({"run_id": run_id, "task_ids": identifiers,
                            "resolution": "identical_duplicate_counted_once"})
        else:
            excluded.update(identifiers)
            conflicting.update(identifiers)
            reports.append({"run_id": run_id, "task_ids": identifiers,
                            "resolution": "conflicting_duplicate_excluded_totals_untrusted"})
    return excluded, conflicting, reports


def load(directory):
    """Load published records, keeping starts of unfinished tasks and markers."""
    directory = Path(directory)
    experiments, tasks, starts, markers, problems = {}, [], {}, {}, []
    for kind in ("experiments", "tasks"):
        folder = directory / kind
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if path.name.startswith(".") or not path.name.endswith(".json"):
                continue
            record, problem = read_json(path)
            if problem:
                problems.append(problem)
                continue
            if kind == "experiments" and path.name.endswith(MARKER_SUFFIX):
                owner = record.get("experiment_id")
                if not is_identifier(owner) or record.get("kind") != "marker":
                    problems.append(f"{path.name}: marker without a valid experiment identity")
                    continue
                markers.setdefault(owner, []).append(record)
                continue
            field = "experiment_id" if kind == "experiments" else "task_id"
            identifier = record.get(field)
            if not is_identifier(identifier):
                problems.append(f"{path.name}: missing or malformed {field}")
                continue
            started = path.name.endswith(START_SUFFIX)
            stem = path.name[: -len(START_SUFFIX)] if started else path.stem
            if stem != identifier:
                problems.append(f"{path.name}: filename does not match its {field}")
                continue
            if kind == "experiments":
                if identifier in experiments and not started:
                    problems.append(f"duplicate experiment record {identifier}")
                    continue
                if started and identifier in experiments:
                    continue
                experiments[identifier] = record
            elif started:
                starts[identifier] = record
            else:
                tasks.append(record)
    seen, unique = set(), []
    for record in tasks:
        identifier = record["task_id"]
        if identifier in seen:
            problems.append(f"duplicate task record {identifier}")
            continue
        seen.add(identifier)
        unique.append(record)
    incomplete = [record for identifier, record in sorted(starts.items()) if identifier not in seen]
    return experiments, unique, incomplete, markers, problems


def backend_totals(records):
    """Sum leaf primary intervals per backend, keeping launch states apart."""
    totals = {}
    for record in records:
        backend = record["backend"]
        bucket = totals.setdefault(backend, {
            "evidenced_calls": 0, "work_seconds": 0.0,
            "not_launched_attempts": 0, "not_launched_seconds": 0.0,
            "uncertain_launch_attempts": 0, "uncertain_launch_seconds": 0.0,
            "unknown_duration_tasks": 0, "group_tasks_excluded": 0,
        })
        if not record["leaf"]:
            bucket["group_tasks_excluded"] += 1
            continue
        seconds = primary_seconds(record)
        count = (record.get("launch") or {}).get("count")
        if count == 1:
            bucket["evidenced_calls"] += 1
            key = "work_seconds"
        elif count == 0:
            bucket["not_launched_attempts"] += 1
            key = "not_launched_seconds"
        else:
            bucket["uncertain_launch_attempts"] += 1
            key = "uncertain_launch_seconds"
        if seconds is None:
            bucket["unknown_duration_tasks"] += 1
        else:
            bucket[key] += seconds
    return totals


def purpose_totals(records):
    """Per-purpose sums, with one mixed bucket instead of multiplied spans."""
    totals = {}
    for record in records:
        if not record["leaf"] or (record.get("launch") or {}).get("count") != 1:
            continue
        seconds = primary_seconds(record)
        purpose = record["purpose"]
        bucket = totals.setdefault(f"{record['backend']}:{purpose}",
                                   {"tasks": 0, "seconds": 0.0, "unknown_duration": 0})
        bucket["tasks"] += 1
        if seconds is None:
            bucket["unknown_duration"] += 1
        else:
            bucket["seconds"] += seconds
        if purpose == MIXED:
            bucket.setdefault("covers", [])
            for name in record.get("purpose_mix") or ():
                if name not in bucket["covers"]:
                    bucket["covers"].append(name)
            bucket["note"] = ("One invocation covering several purposes. Counted once here and "
                              "not added to any single purpose.")
    return totals


def token_totals(records):
    """Count each token side on its own; absent counts are never zero-filled."""
    totals = {
        "input_tokens": 0, "output_tokens": 0,
        "fully_known_calls": 0, "partially_known_calls": 0, "unknown_calls": 0,
        "calls_missing_input_tokens": 0, "calls_missing_output_tokens": 0,
        "note": "Reported counts only. A missing side is counted as missing on that side, so "
                "these sums never pretend to be complete.",
    }
    for record in records:
        if record["backend"] != "llm" or not record["leaf"]:
            continue
        usage = (record.get("model") or {}).get("usage")
        if record.get("evidence_trusted") is False:
            usage = None
        known = {}
        if isinstance(usage, dict):
            for key in ("input_tokens", "output_tokens"):
                value = usage.get(key)
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    known[key] = value
        for key in ("input_tokens", "output_tokens"):
            if key in known:
                totals[key] += known[key]
            else:
                totals[f"calls_missing_{key}"] += 1
        if len(known) == 2:
            totals["fully_known_calls"] += 1
        elif known:
            totals["partially_known_calls"] += 1
        else:
            totals["unknown_calls"] += 1
    return totals


def turn_counts(records):
    """Launch attempts and completed model turns, counted only where evidence says so.

    Both come from the provider's own artifacts. A task without that evidence is
    counted as unknown rather than as zero, and the CLI's `num_turns` is never
    counted here.
    """
    counts = {
        "launch_attempts": 0, "completed_turns": 0,
        "tasks_with_attempt_evidence": 0, "tasks_with_completion_evidence": 0,
        "attempts_unknown": 0, "completed_turns_unknown": 0,
        "note": "From provider turn evidence only; a CLI-internal turn counter is not a call.",
    }
    for record in records:
        if record["backend"] != "llm" or not record["leaf"]:
            continue
        if record.get("evidence_trusted") is False:
            # Untrusted artifacts are evidence, not counts.
            counts["attempts_unknown"] += 1
            counts["completed_turns_unknown"] += 1
            continue
        for field, key, total, known, unknown in (
            ("launch_attempts", "command_launch_attempts", "launch_attempts",
             "tasks_with_attempt_evidence", "attempts_unknown"),
            ("completed_turns", "count", "completed_turns",
             "tasks_with_completion_evidence", "completed_turns_unknown"),
        ):
            block = record.get(field)
            value = block.get(key) if isinstance(block, dict) else None
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                counts[total] += value
                counts[known] += 1
            else:
                counts[unknown] += 1
    return counts


def cross_case_sessions(records):
    """Session identities seen under more than one experiment, case or arm.

    A model session that spans cases cannot be attributed to any one of them,
    and the check has to look across the whole directory to see that.
    """
    owners = {}
    for record in records:
        if not record["leaf"]:
            continue
        for snapshot in record.get("session_cost_snapshots") or ():
            if not isinstance(snapshot, dict):
                continue
            identity = snapshot.get("session_id")
            if not is_text(identity):
                continue
            # A session seen under two runs belongs to neither on its own.
            owners.setdefault(identity, set()).add(case_key(record))
    return {identity for identity, seen in owners.items() if len(seen) > 1}


def session_costs(records, shared=()):
    """Group ordered raw snapshots by session and attribute only one final total."""
    sessions = {}
    for record in records:
        if not record["leaf"]:
            continue
        for order, snapshot in enumerate(record.get("session_cost_snapshots") or ()):
            if not isinstance(snapshot, dict):
                continue
            identity = snapshot.get("session_id")
            key = identity if is_text(identity) else None
            entry = sessions.setdefault(key, {
                "session_id": identity if is_text(identity) else None,
                "snapshots": [], "owners": set(), "cases": set(), "untrusted": False,
            })
            entry["snapshots"].append({
                "order": order, "task_id": record["task_id"], "snapshot": dict(snapshot),
            })
            entry["owners"].add(record.get("experiment_id"))
            entry["cases"].add(case_key(record))
            if record.get("evidence_trusted") is False:
                entry["untrusted"] = True
    grouped = []
    for key in sorted(sessions, key=lambda value: (value is None, value)):
        entry = sessions[key]
        # Deterministic, and deliberately not chronological: the order within one
        # task is the order that task recorded, and the order across tasks is by
        # task identity. No time order is claimed or inferred.
        entry["snapshots"].sort(key=lambda item: (item["task_id"], item["order"]))
        raw = [item["snapshot"] for item in entry["snapshots"]]
        reasons = []
        if entry["untrusted"]:
            reasons.append("untrusted_turn_evidence")
        if key is None:
            reasons.append("missing_session_identity")
        if key in shared or len(entry["owners"]) > 1 or len(entry["cases"]) > 1:
            reasons.append("session_spans_more_than_one_experiment_or_case")
        flags = ("session_complete", "dedicated_session")
        # Absent flags are an unknown, which is what a single turn can honestly
        # report; a present flag of the wrong type is still a malformed record.
        if any(key not in snapshot for snapshot in raw for key in flags):
            reasons.append("session_completeness_unknown")
        if any(key in snapshot and not isinstance(snapshot[key], bool)
               for snapshot in raw for key in flags):
            reasons.append("non_boolean_session_flags")
        finals = [snapshot for snapshot in raw
                  if snapshot.get("session_complete") is True
                  and snapshot.get("dedicated_session") is True]
        total = finals[0].get("cumulative_total_cost_usd") if finals else None
        if not finals:
            reasons.append("no_final_complete_dedicated_snapshot")
        elif len({repr(snapshot.get("cumulative_total_cost_usd")) for snapshot in finals}) > 1:
            reasons.append("conflicting_final_snapshots")
        elif not finite(total):
            reasons.append("final_cost_is_not_a_finite_number")
        attributable = not reasons
        grouped.append({
            "session_id": entry["session_id"], "snapshot_count": len(raw),
            "snapshots": entry["snapshots"],
            "cost_attribution": "single_dedicated_session_total" if attributable else "unknown",
            "attributed_total_cost_usd": total if attributable else None,
            "unknown_reasons": reasons,
            "ordering": "within_task_only",
            "note": "Cumulative snapshots kept raw, ordered within each task and grouped by "
                    "task identity across tasks; no chronological order is claimed. One clearly "
                    "final complete dedicated snapshot may be attributed once; snapshots are "
                    "never summed or differenced.",
        })
    return grouped


def latency(envelope, trusted):
    """The coordinator's own validated envelope, or an explicit unknown."""
    envelope = envelope or {}
    seconds = envelope.get("case_latency_seconds")
    measured = trusted and envelope.get("state") == "finished" and finite(seconds)
    if not envelope:
        status = UNKNOWN_LATENCY
    elif not trusted:
        status = "untrusted_envelope"
    elif measured:
        status = envelope.get("case_latency_status", "measured")
    elif envelope.get("state") != "finished":
        status = "incomplete"
    else:
        status = UNKNOWN_LATENCY
    return {
        "case_latency_seconds": seconds if measured else None,
        "case_latency_status": status,
        "case_latency_includes": envelope.get("case_latency_includes"),
        "declared_pause_seconds": envelope.get("declared_pause_seconds"),
        "execution_class": envelope.get("execution_class"),
        "pause_policy": envelope.get("pause_policy"),
    }


def comparability(envelope, trusted, complete, markers_open):
    """Say plainly whether this case is a measured uninterrupted comparison."""
    if not envelope:
        return "no_envelope_not_a_measured_comparison"
    if not trusted:
        return "untrusted_envelope_not_a_measured_comparison"
    execution_class = envelope.get("execution_class")
    if execution_class != "uninterrupted_automatic":
        return f"{execution_class}_not_an_uninterrupted_measured_comparison"
    if envelope.get("declared_pause_seconds") or markers_open:
        return "declared_pause_present_not_an_uninterrupted_measured_comparison"
    if envelope.get("state") != "finished":
        return "unfinished_envelope_not_a_measured_comparison"
    if not complete:
        return "incomplete_records_not_a_measured_comparison"
    return "uninterrupted_automatic"


def as_key(value):
    return value if isinstance(value, str) else repr(value)


def case_key(record):
    """Group by envelope when there is one, otherwise by declared identity.

    Standalone tasks are keyed by case, arm and the caller-declared run group.
    Two runs of one case stay apart, the same group text under different cases
    stays apart, grouped and ungrouped records never merge, and a malformed
    identity is keyed by its own text rather than crashing.
    """
    owner = record.get("experiment_id")
    if is_identifier(owner):
        return ("experiment", owner)
    group = record.get("group_id")
    return ("standalone", as_key(record.get("case_id")), as_key(record.get("arm")),
            as_key(group) if group is not None else None)


def case_identity(key, source):
    """The identity and the honest grouping label of one reported case."""
    if key[0] == "experiment":
        return {"experiment_id": key[1], "group_id": None,
                "case_id": source.get("case_id"), "arm": source.get("arm"),
                "grouping": "experiment_envelope"}
    grouped = key[3] is not None
    return {
        "experiment_id": None, "group_id": key[3],
        "case_id": source.get("case_id"), "arm": source.get("arm"),
        "grouping": "standalone_tasks_by_case_arm_and_declared_group" if grouped
        else "standalone_tasks_by_case_and_arm_ungrouped",
    }


def summarize(directory):
    experiments, tasks, incomplete, marker_files, problems = load(directory)
    envelope_problems = {
        identifier: validate_envelope(record) for identifier, record in experiments.items()
    }
    trusted, untrusted = [], []
    for record in tasks:
        issues = validate_task(record, experiments)
        if issues:
            untrusted.append({"task_id": record.get("task_id"), "problems": issues})
        else:
            trusted.append(record)
    graph = validate_graph(trusted)
    remaining = []
    for record in trusted:
        issues = graph.get(record["task_id"])
        if issues:
            untrusted.append({"task_id": record["task_id"], "problems": issues})
        else:
            remaining.append(record)
    excluded, conflicting, duplicate_runs = deduplicate_runs(remaining)
    counted = [record for record in remaining if record["task_id"] not in excluded]
    shared_sessions = cross_case_sessions(counted)

    for record in remaining:
        if record["task_id"] in conflicting:
            untrusted.append({
                "task_id": record["task_id"],
                "problems": ["conflicting duplicate records for one physical native run"],
            })
    groups, untrusted_by_case, incomplete_by_case = {}, {}, {}
    for record in counted:
        groups.setdefault(case_key(record), []).append(record)
    identified = {item["task_id"] for item in untrusted}
    for record in tasks:
        if record.get("task_id") in identified:
            untrusted_by_case.setdefault(case_key(record), []).append(record.get("task_id"))
    for record in incomplete:
        incomplete_by_case.setdefault(case_key(record), []).append(record.get("task_id"))

    keys = list(groups) + [key for key in untrusted_by_case if key not in groups]
    keys += [key for key in incomplete_by_case if key not in groups and key not in untrusted_by_case]
    for identifier, envelope in experiments.items():
        key = ("experiment", identifier)
        if key not in keys:
            keys.append(key)
    cases = []
    for key in sorted(keys, key=lambda item: tuple("" if part is None else str(part)
                                                   for part in item)):
        members = groups.get(key, [])
        envelope = experiments.get(key[1]) if key[0] == "experiment" else None
        issues = envelope_problems.get(key[1], []) if envelope else []
        envelope_trusted = bool(envelope) and not issues
        declared = (envelope or {}).get("markers")
        markers = [item for item in declared if isinstance(item, dict)] \
            if isinstance(declared, list) else []
        from_files = marker_files.get(key[1], []) if key[0] == "experiment" else []
        if not markers and from_files:
            # A crash before `finish` leaves only the published marker files.
            markers = [dict(record) for record in sorted(
                from_files, key=lambda item: item.get("sequence") or 0)]
        markers_open = (envelope or {}).get("unmatched_pause_markers") or 0
        if not isinstance(markers_open, int) or isinstance(markers_open, bool):
            markers_open = 0
        if not envelope or envelope.get("state") != "finished":
            opened = sum(1 for item in markers if item.get("marker") == "pause_begin")
            closed = sum(1 for item in markers if item.get("marker") == "pause_end")
            markers_open = max(0, opened - closed)
        case_untrusted = sorted(set(untrusted_by_case.get(key, [])))
        case_incomplete = sorted(set(incomplete_by_case.get(key, [])))
        totals = backend_totals(members)
        unknown_durations = sum(bucket["unknown_duration_tasks"] for bucket in totals.values())
        untrusted_evidence = [record["task_id"] for record in members
                              if record.get("evidence_trusted") is False]
        reasons = []
        if case_untrusted:
            reasons.append("untrusted_task_records_excluded")
        if untrusted_evidence:
            # The record is well formed; its provider artifacts are not.
            reasons.append("tasks_with_untrusted_provider_evidence")
        if case_incomplete:
            reasons.append("tasks_started_without_a_published_finish")
        if unknown_durations:
            reasons.append("tasks_without_a_usable_duration")
        if not envelope:
            reasons.append("no_experiment_envelope")
        elif issues:
            reasons.append("envelope_failed_validation")
        elif envelope.get("state") != "finished":
            reasons.append("envelope_never_finished")
        elif envelope.get("outcome") != "completed":
            reasons.append("envelope_outcome_not_completed")
        if markers_open:
            reasons.append("declared_pause_never_closed")
        trusted_totals = not case_untrusted
        complete_totals = not reasons
        member_ids = {record["task_id"] for record in members}
        if envelope:
            source = envelope
        elif members:
            source = members[0]
        elif key[0] == "standalone":
            source = {"case_id": key[1], "arm": key[2]}
        else:
            source = {"case_id": None, "arm": None}
        identity = case_identity(key, source)
        cases.append({
            **identity,
            "repetition": (envelope or {}).get("repetition"),
            "outcome": (envelope or {}).get("outcome"),
            "case_verdict": (envelope or {}).get("case_verdict"),
            "implementation": (envelope or {}).get("implementation"),
            "envelope_trusted": envelope_trusted,
            "envelope_problems": issues,
            "totals_trusted": trusted_totals,
            "totals_complete": complete_totals,
            "totals_incomplete_reasons": reasons,
            "comparability": comparability(envelope, envelope_trusted,
                                           complete_totals and trusted_totals, markers_open),
            **latency(envelope, envelope_trusted),
            "accumulated_task_time": totals,
            "per_purpose": purpose_totals(members),
            "reported_tokens": token_totals(members),
            "model_turns": turn_counts(members),
            "session_costs": session_costs(members, shared_sessions),
            "task_count": len(members),
            "untrusted_evidence_task_ids": sorted(untrusted_evidence),
            "untrusted_task_ids": case_untrusted,
            "incomplete_task_ids": case_incomplete,
            "duplicate_runs": [
                report for report in duplicate_runs
                if not member_ids.isdisjoint(report["task_ids"])
                or not set(case_untrusted).isdisjoint(report["task_ids"])
            ],
            "markers": markers,
            "unmatched_pause_markers": markers_open,
        })
    return {
        "schema_version": 1,
        "directory": str(Path(directory).resolve()),
        "definitions": {
            "case_latency": "Validated coordinator envelope only; never a sum of task spans.",
            "accumulated_task_time": "Sum of leaf primary intervals; work time, not latency "
                                     "and not CPU time.",
            "mixed": "A mixed invocation is counted once in its own bucket.",
            "launch": "Only evidenced launches are counted as calls.",
            "duplicate_runs": "One physical native run counts once; disagreeing duplicates are "
                              "excluded and their case totals are untrusted.",
            "run_groups": "A standalone group is the caller's declared run ownership, not a "
                          "proof certificate. Only the records present in this directory are "
                          "reported: a missing phase is not evidence that it did not run, and "
                          "records under another directory or group are never joined.",
        },
        "cases": cases,
        "incomplete_tasks": [
            {"task_id": record.get("task_id"), "backend": record.get("backend"),
             "purpose": record.get("purpose"), "start_utc": record.get("start_utc"),
             "case_id": record.get("case_id"), "arm": record.get("arm"),
             "state": "started_without_published_finish"}
            for record in incomplete
        ],
        "untrusted_tasks": untrusted,
        "duplicate_runs": duplicate_runs,
        "file_problems": problems,
        "counts": {
            "experiments": len(experiments), "trusted_tasks": len(counted),
            "untrusted_tasks": len(untrusted), "incomplete_tasks": len(incomplete),
            "excluded_duplicate_tasks": len(excluded),
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, required=True, help="Accounting directory to read")
    parser.add_argument("--out", type=Path, help="Optional JSON output file")
    args = parser.parse_args(argv)
    try:
        summary = summarize(args.dir)
    except OSError as exc:
        parser.exit(1, f"Accounting summary failed: {exc}\n")
    text = json.dumps(summary, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
