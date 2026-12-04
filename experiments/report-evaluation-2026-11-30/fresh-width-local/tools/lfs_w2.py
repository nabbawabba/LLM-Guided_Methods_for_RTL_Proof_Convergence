#!/usr/bin/env python3
"""Connected final solve for one finished BC/M1 cell: every re-derived C and lifted local H, assumed.

Run on the EDA server from the frozen worktree (never edited):

  WS=$CIV_SITE_ROOT
  cd $WS/worktrees/flow-integration125 && source $WS/cadencerc >/dev/null 2>&1
  PYTHONPATH=.:src python3 -B /outside/final_solve.py plan $WS formal-m1-add            # zero Jasper, writes nothing
  PYTHONPATH=.:src python3 -B /outside/final_solve.py run  $WS formal-m1-add --seconds 300

Nothing saved by the cell is trusted as text. Every assumption is re-derived by the frozen revalidators:

  C  each round's provider phase -> native.load_certified(require_gate=True): the contract file is
     re-rendered into the provider script that the runner executed, the proved verdicts are re-read
     from that run, and the provider is bound to its round's own blocking gate. The connected form is
     the frozen h.bind(..., "consumer") text: only `<alu instance>.<port>` names, checked again here
     against the port readback (width, direction) of the cell's last revalidated consumer.
     Transfer to the uncut design is the frozen native.transfer_check over that consumer's connected
     readbacks (same module, same parameters, instance clock equivalent to the testbench clock): a C
     proved on the isolated module (all state X, free inputs, no reset port) holds on every connected
     cycle. Not closed -> every C is excluded and reported.
  H  each proof phase of the loop's H batch -> native.load_local(job, ws, [proof], included C): the
     proof re-derives back through its gate, admission, request, SST and a revalidated consumer whose
     cut is valid, must be proved_local, and may depend only on C that are included here. Lifting: the
     consumer is the connected design with the two ALU outputs freed plus true C, so every connected
     trace is a consumer trace and a safety helper proved there holds connected. Anything that does
     not re-derive (not gate eligible, not proved, depends on an excluded C) is reported, not used.
  P  serv_global.p_script(job, assumptions) (plain when empty): original load, serv.init, 2P/5E, no
     cut; the single `set_prove_time_limit 60s` line becomes --seconds (exactly one line differs).

Output: $WS/artifacts/serv-proof-pilot-20261129/local/<cell>-<seconds>s/ (fresh, exclusive):
result.json, solve/{script.tcl,call.json,launch.marker}. The original cell tree is hashed before and
after. Exit 0 = plan_ok or completed (any verdict), 2 = refused. One native call; never retried.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from types import SimpleNamespace

COMMIT = "caa0b0d"
WORKTREE = "worktrees/flow-integration125"
CELL_AREA = "artifacts/matched-serv-20261129"
OUT_AREA = "artifacts/serv-proof-pilot-20261129/local"
# fresh-width-local (report-evaluation-2026-11-30/fresh-width-local): this generated copy's fixed final width;
# fwwidth.py (fresh-width tools) must be staged beside it.
FINAL_JOBS, WIDTH_READBACK = 2, True
ORIGINAL_SECONDS = 60
CELL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
# Identifiers only: not after a digit/quote (3'b100), `$` (system calls) or `.`; dotted paths kept whole.
IDENT = re.compile(r"(?<![\w'$.])[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
KEYWORDS = {"posedge", "negedge"}


class Refused(Exception):
    def __init__(self, where, reason):
        super().__init__(f"{where}: {reason}")
        self.where, self.reason = where, str(reason)


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def tree_digest(root):
    root, files = Path(root), {}
    for p in sorted(root.rglob("*")):
        if p.is_symlink():
            files[str(p.relative_to(root))] = "link:" + os.readlink(p)
        elif p.is_file():
            files[str(p.relative_to(root))] = sha_bytes(p.read_bytes())
    return {"sha256": sha_bytes(json.dumps(files, sort_keys=True).encode()), "files": len(files)}


def identifiers(expression):
    return [t for t in IDENT.findall(expression) if t not in KEYWORDS]


def frozen():
    """The frozen civ modules (imported from the cwd worktree's src)."""
    from civ import serv_global as sg, serv_cti as cti, serv_hierarchy_native as native
    from civ import serv_hierarchy as h, serv_helper, runner, helper_flow
    from civ.generation import json_bytes
    return SimpleNamespace(sg=sg, cti=cti, native=native, h=h, serv_helper=serv_helper, runner=runner,
                           helper_flow=helper_flow, json_bytes=json_bytes)


# --- 1. collect and validate the assumptions (pure over the frozen API; unit-tested with fakes) ----

def port_map(events, boundary):
    """{port: readback} of the consumer's own elaborated `before` port records (exact, not the table)."""
    rows = {e.get("port"): e for e in events if e.get("event") == "h_port" and e.get("phase") == "before"}
    out = {}
    for port in boundary.ports:
        row = rows.get(port.name)
        if row is None or row.get("width") != str(port.width) or row.get("port_type") != port.direction:
            raise Refused("ports", f"{port.name} readback {row} differs from the boundary table")
        out[port.name] = {"path": f"{boundary.instance}.{port.name}", "width": port.width,
                          "direction": port.direction, "equiv": (row.get("equiv") or "").split()}
    return out


def contract_scope(expression, boundary, ports):
    """Problems if a connected C names anything but a non-clock port path of the cut instance."""
    allowed = {v["path"] for k, v in ports.items() if k != boundary.clock}
    bad = sorted({t for t in identifiers(expression) if t not in allowed})
    return [f"names outside the instance's non-clock ports: {bad}"] if bad else []


def collect(d, cell, ws):
    """The mapping: included C and H (each re-derived), everything excluded with its reason."""
    native, h, sg = d.native, d.h, d.sg
    loop = json.loads((cell / "loop" / "loop.json").read_bytes())
    job = Path(loop["job"])
    if loop.get("loop") != "serv_bc_loop" or job.resolve() != (cell / "job").resolve():
        raise Refused("cell", f"{cell}/loop is not the serv_bc_loop of {cell}/job")
    if loop.get("goal_binding"):
        raise Refused("cell", "a Q=H loop is not a BC/M1 cell")
    boundary = native.boundary_of(job)
    rounds = loop.get("rounds") or []
    consumers = [r["consumer"] for r in rounds if r.get("consumer")]
    if not consumers:
        raise Refused("cell", "no consumer was run")
    excluded, contracts, providers = [], [], []

    for k, entry in enumerate(rounds, 1):
        phase = entry.get("provider")
        if not phase:
            continue
        try:
            certified = native.load_certified(job, [phase], boundary, ws, require_gate=True)
        except (native.Refused, OSError, ValueError, KeyError) as exc:
            excluded.append({"kind": "contract_provider", "round": k, "phase": phase, "reason": str(exc)})
            continue
        gate = str(Path(entry.get("blocking") or "").resolve())
        for c in certified:
            if c.get("gate_phase") != gate:
                excluded.append({"kind": "contract", "round": k, "name": c["name"],
                                 "reason": f"bound to gate {c.get('gate_phase')}, not its round's {gate}"})
            elif any(x["assume"] == c["assume"] for x in contracts):
                same = next(x for x in contracts if x["assume"] == c["assume"])
                if same["consumer_expression"] != c["consumer_expression"]:
                    raise Refused("contracts", f"{c['assume']} certified twice with different text")
                excluded.append({"kind": "contract", "round": k, "name": c["name"], "reason": "duplicate of round "
                                 f"{same['round']} (identical text), assumed once"})
            else:
                contracts.append(dict(c, round=k))
        providers.append(phase)
        try:   # report the provider's other candidates (refuted / pending / unsupported), never assumed
            record = json.loads((Path(phase) / "record.json").read_bytes())
            ev = native.provider_evidence(job, phase, ws, record.get("call"))
            for row in ev["contracts"]:
                if row.get("verdict") != "proved":
                    excluded.append({"kind": "contract", "round": k, "name": row.get("name"),
                                     "reason": f"provider verdict {row.get('verdict') or 'unsupported'}"})
        except (native.Refused, OSError, ValueError, KeyError) as exc:
            excluded.append({"kind": "contract_report", "round": k, "phase": phase, "reason": str(exc)})

    last = consumers[-1]
    evidence = native.revalidate_consumer(job, last, ws)
    if not evidence.get("cut_valid"):
        raise Refused("consumer", f"{last} cut does not re-derive valid: {evidence.get('problems')}")
    record = json.loads((Path(last) / "record.json").read_bytes())
    events, errors = d.runner.read_events(Path(record["call"]["run_dir"]) / "events.jsonl")
    if errors or record["call"]["run_id"] != evidence["run_id"]:
        raise Refused("consumer", f"{last} events do not re-read")
    ports = port_map(events, boundary)
    for c in list(contracts):
        problems = contract_scope(c["consumer_expression"], boundary, ports)
        if c["consumer_expression"] != h.bind(c["expression"], boundary, "consumer", c.get("shape")):
            problems.append("connected text is not the frozen binding of the provider text")
        if problems:
            contracts.remove(c)
            excluded.append({"kind": "contract", "round": c["round"], "name": c["name"], "reason": problems})
    transfer = native.transfer_check(evidence["checks"], contracts, boundary) if contracts else None
    if transfer is not None and not transfer["closed"]:
        excluded += [{"kind": "contract", "round": c["round"], "name": c["name"],
                      "reason": f"structural transfer not closed: {transfer['missing']}"} for c in contracts]
        contracts = []

    helpers = []
    for k, entry in enumerate(rounds, 1):
        batch = entry.get("helper") or {}
        if not batch:
            continue
        if batch.get("gate"):
            try:
                gate = native.revalidate_helper_gate(job, ws, batch["gate"])
                for cid, row in sorted(gate["candidates"].items()):
                    if not row.get("eligible"):
                        excluded.append({"kind": "local_helper", "round": k, "candidate_id": cid,
                                         "reason": f"not gate eligible ({row.get('feedback')})"})
            except (native.Refused, OSError, ValueError, KeyError) as exc:
                excluded.append({"kind": "local_helper_gate", "round": k, "phase": batch["gate"], "reason": str(exc)})
        proofs = batch.get("proofs") or {}
        order = [c for c in (batch.get("gate_summary") or {}).get("eligible", []) if c in proofs]
        order += sorted(set(proofs) - set(order))          # never lose one; order only names assumptions
        for cid in order:
            try:
                [lifted] = native.load_local(job, ws, [proofs[cid]], contracts)
            except (native.Refused, OSError, ValueError, KeyError) as exc:
                excluded.append({"kind": "local_helper", "round": k, "candidate_id": cid, "phase": proofs[cid],
                                 "reason": str(exc)})
                continue
            if any(x["assume"] == lifted["assume"] for x in helpers):
                raise Refused("helpers", f"duplicate local helper {lifted['assume']}")
            cut_names = sorted({t for t in identifiers(lifted["expression"])
                                if t == boundary.instance or t.startswith(boundary.instance + ".")})
            helpers.append(dict(lifted, round=k, names_in_cut_instance=cut_names))

    assumptions = ([{"assume": c["assume"], "expression": c["consumer_expression"]} for c in contracts]
                   + [{"assume": x["assume"], "expression": x["expression"]} for x in helpers])
    if len({a["assume"] for a in assumptions}) != len(assumptions):
        raise Refused("assumptions", "duplicate assumption name")
    version = native.jasper_version({"run_dir": record["call"]["run_dir"]})
    return {
        "job": str(job), "case_id": native.job_record(job)["case_id"], "boundary": boundary.key,
        "instance": boundary.instance, "guard": sg.guard_pin(job), "jasper_version": version,
        "last_consumer": {"phase": last, "run_id": evidence["run_id"],
                          "targets": {t: v.get("verdict") for t, v in evidence["targets"].items()},
                          "imports": [c.get("provider_phase") for c in record.get("contracts") or []]},
        "port_map": ports, "transfer": transfer,
        "contracts": [{k: c.get(k) for k in ("round", "name", "assume", "shape", "expression",
                                             "consumer_expression", "provider_phase", "provider_run_id",
                                             "gate_phase", "gate_run_id", "local_parameters")} for c in contracts],
        "local_helpers": [{k: x.get(k) for k in ("round", "candidate_id", "assume", "expression", "proof_phase",
                                                 "proof_run_id", "consumer_phase", "contracts_used",
                                                 "names_in_cut_instance")} for x in helpers],
        "excluded": excluded, "assumptions": assumptions,
        "basis": {"contracts": "frozen load_certified (gate-bound provider re-derivation) + transfer_check over "
                               "the last consumer's connected module/parameter/clock readbacks",
                  "local_helpers": "frozen load_local re-derivation (proved_local in a valid-cut consumer) with "
                                   "every contract it used included here; connected traces are consumer traces"},
    }


# --- 2. the connected script --------------------------------------------------------------------

def derive_script(d, job, assumptions, seconds):
    base = d.sg.p_script(job, assumptions)
    old = "\n".join(d.native.policy_line("consumer", ORIGINAL_SECONDS)) + "\n"
    new = "\n".join(d.native.policy_line("consumer", seconds)) + "\n"
    text = base.decode()
    if text.count(old) != 1 or len(d.sg.PROVE_LIMIT.findall(text)) != 1:
        raise Refused("script", "the consumer policy block is not unique")
    script = text.replace(old, new)
    a, b = text.split("\n"), script.split("\n")
    diff = [{"line": i + 1, "before": x, "after": y} for i, (x, y) in enumerate(zip(a, b)) if x != y]
    if seconds == ORIGINAL_SECONDS:
        ok = diff == []
    else:
        ok = (len(a) == len(b) and len(diff) == 1 and diff[0]["before"] == f"set_prove_time_limit {ORIGINAL_SECONDS}s"
              and diff[0]["after"] == f"set_prove_time_limit {seconds}s")
    if not ok or d.sg.PROVE_LIMIT.findall(script) != [str(seconds)]:
        raise Refused("script", f"policy substitution is not the single prove-limit line: {diff}")
    for x in assumptions:
        if f"assume -name {x['assume']} {{{x['expression']}}}" not in a:
            raise Refused("script", f"assumption {x['assume']} not rendered verbatim")
    return script.encode(), {"base_sha256": sha_bytes(base), "sha256": sha_bytes(script.encode()), "diff": diff}


# --- 3. re-read and classify the one native run --------------------------------------------------

def classify(d, stage_dir, script, label, watchdog, seconds, assumptions, version):
    sg, cti, native, h = d.sg, d.cti, d.native, d.h
    result, manifest = cti.reread(stage_dir)
    problems = []
    if (manifest.get("label") != label or manifest.get("script_sha256") != sha_bytes(script)
            or manifest.get("engine_jobs") != FINAL_JOBS or float(manifest.get("watchdog_seconds", -1)) != float(watchdog)):
        problems.append(f"run manifest is not bound to this script, label, jobs {FINAL_JOBS} and watchdog")
    events = result.get("events") or []
    for name, check in (("serv_context", lambda: d.serv_helper.check_native(result, native.descriptor(), "global")),
                        ("rosters", lambda: h.check_rosters(events, "connected"))):
        try:
            check()
        except (OSError, ValueError, KeyError) as exc:
            problems.append(f"{name}: {exc}")
    if not native.policy_ok(result, "consumer", seconds):
        problems.append(f"proof policy is not one consumer record at {seconds} s, engine auto")
    if any(e.get("event") in ("tool_error", "h_trace_error") for e in events):
        problems.append("native tool or trace-export error event")
    if assumptions:
        problems += cti.roster_problems(events, list(h.TARGETS.values()),
                                        list(h.ASSUMPTIONS) + [cti.embedded(x["assume"]) for x in assumptions])
    elif any(e.get("event") == "cti_rosters" for e in events):
        problems.append("a plain solve carries an assumption roster")
    rows = [e for e in events if e.get("event") == "property"]
    if sorted(e.get("property") for e in rows) != sorted(h.TARGETS.values()) or \
            any(e.get("query_kind") != sg.P_KIND for e in rows):
        problems.append("property records are not exactly one connected record per original target")
    try:
        got = native.jasper_version(result)
    except (OSError, ValueError, KeyError) as exc:
        got = None
        problems.append(f"jasper version: {exc}")
    if got != version:
        problems.append(f"Jasper version {got!r} differs from the cell's {version!r}")
    proved = "proved_under_mapped_assumptions" if assumptions else "proved"
    targets = sg.target_outcomes(events, problems, proved)
    return problems, {t: {"property": r["property"], "status": r["status"], "outcome": r["outcome"],
                          "native_problem": r["native_problem"],
                          **{k: (r["native_events"] or [{}])[0].get(k) for k in ("raw_reason", "time", "engine")}}
                      for t, r in targets.items()}


# --- driver ------------------------------------------------------------------------------------------

def git_state(wt):
    head = subprocess.run(["git", "-C", str(wt), "rev-parse", "HEAD"], capture_output=True, text=True)
    status = subprocess.run(["git", "-C", str(wt), "status", "--porcelain"], capture_output=True, text=True)
    if head.returncode or status.returncode:
        raise Refused("source", "git rev-parse/status failed")
    return {"head": head.stdout.strip(), "clean": status.stdout == ""}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("mode", choices=("plan", "run"))
    p.add_argument("ws", help="server workspace root (final_project)")
    p.add_argument("cell", help="finished BC/M1 cell id under --cell-area")
    p.add_argument("--seconds", type=int, default=300, help="connected prove limit (default 300)")
    p.add_argument("--watchdog", type=float, help="runner watchdog (default seconds + 120)")
    p.add_argument("--cell-area", default=CELL_AREA)
    p.add_argument("--out-area", default=OUT_AREA)
    p.add_argument("--worktree", default=WORKTREE)
    p.add_argument("--commit", default=COMMIT, help="required HEAD prefix: the source the cell ran on")
    a = p.parse_args(argv)
    watchdog = a.watchdog if a.watchdog is not None else a.seconds + 120.0
    if not CELL.fullmatch(a.cell) or not 1 <= a.seconds <= 3600 or watchdog < a.seconds + 60:
        p.error("bad cell id, --seconds (1..3600) or --watchdog (>= seconds + 60)")
    ws = Path(a.ws).resolve()
    wt, cell = (ws / a.worktree).resolve(), ws / a.cell_area / a.cell
    out = ws / a.out_area / f"{a.cell}-{a.seconds}s"
    report = {"adapter": "serv-proof-pilot local final solve", "cell": a.cell, "mode": a.mode,
              "seconds": a.seconds, "watchdog_seconds": watchdog, "original_cell": str(cell),
              "final_jobs": FINAL_JOBS, "width_readback": WIDTH_READBACK,
              "out": None if a.mode == "plan" else str(out), "launched": False, "status": None}
    started, before, d, created = time.monotonic(), None, None, False
    try:
        if Path.cwd().resolve() != wt:
            raise Refused("source", f"run from {wt} with PYTHONPATH=.:src")
        report["source"] = git_state(wt)
        if not report["source"]["head"].startswith(a.commit) or not report["source"]["clean"]:
            raise Refused("source", f"worktree is not clean {a.commit}: {report['source']}")
        d = frozen()
        if not Path(d.sg.__file__).resolve().is_relative_to(wt / "src"):
            raise Refused("source", "civ is not imported from the frozen worktree")
        if out.resolve().is_relative_to(cell.resolve()):
            raise Refused("output", "output inside the original cell")
        before = tree_digest(cell)
        mapping = collect(d, cell, str(ws))
        report["mapping"] = {k: v for k, v in mapping.items() if k != "assumptions"}
        script, report["script"] = derive_script(d, Path(mapping["job"]), mapping["assumptions"], a.seconds)
        label = d.sg.label(Path(mapping["job"]), f"final_local_{a.seconds}s")
        report["script"]["label"] = label
        report["condition"] = "mapped" if mapping["assumptions"] else "plain"
        report["timing"] = {"prelaunch_validation_seconds": time.monotonic() - started}
        if a.mode == "plan":
            report["status"] = "plan_ok"
        else:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.mkdir()                                       # exclusive: every final solve runs once
            created = True
            stage = out / "solve"
            stage.mkdir()
            d.native.write_new(stage / "script.tcl", script)
            os.close(os.open(stage / "launch.marker", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            report["launched"] = True
            t = time.monotonic()
            result = d.runner.run(stage / "script.tcl", label, timeout=watchdog, jobs=FINAL_JOBS,
                                  workspace_root=str(ws), queue_timeout=d.native.QUEUE_TIMEOUT_SECONDS,
                                  width_readback=WIDTH_READBACK)
            manifest = json.loads((Path(result["run_dir"]) / "manifest.json").read_bytes())
            call = {"run_id": result["run_id"], "run_dir": result["run_dir"], "label": manifest.get("label"),
                    "outcome": result["outcome"], "returncode": result["returncode"], "error": result.get("error"),
                    "elapsed_seconds_including_queue": result["elapsed_seconds"],
                    "queue_seconds": manifest.get("queue_seconds"), "drain_seconds": result.get("drain_seconds"),
                    "engine_jobs": manifest.get("engine_jobs"), "watchdog_seconds": manifest.get("watchdog_seconds"),
                    "prove_limit_seconds": a.seconds, "script_sha256": manifest.get("script_sha256"),
                    "sources_changed": result.get("sources_changed"), "clean": d.helper_flow.clean_result(result)}
            d.native.write_new(stage / "call.json", d.json_bytes(call))
            report["native"] = {"call": call, "wall_seconds": time.monotonic() - t, "hostname": manifest.get("hostname")}
            problems, report["targets"] = classify(d, stage, script, label, watchdog, a.seconds,
                                                   mapping["assumptions"], mapping["jasper_version"])
            import fwwidth        # fresh-width-local: launch.tcl, Jasper readback and jg.log agree with FINAL_JOBS
            report["width"] = fwwidth.evidence(result["run_dir"], FINAL_JOBS, require_readback=WIDTH_READBACK)
            problems += report["width"]["problems"]
            report["native"]["problems"] = problems
            report["whole_case_proved"] = not problems and all(
                r["outcome"].startswith("proved") for r in report["targets"].values())
            if problems:
                raise Refused("verify", f"native run does not verify: {problems}")
            report["status"] = "completed"
    except FileExistsError as exc:
        report["status"], report["refusal"] = "refused", {"where": "output", "reason": f"exists: {exc}"}
    except Refused as exc:
        report["status"], report["refusal"] = "refused", {"where": exc.where, "reason": exc.reason}
    except Exception as exc:          # any frozen refusal or I/O error: recorded, never retried
        report["status"] = "refused"
        report["refusal"] = {"where": "exception", "reason": f"{type(exc).__name__}: {exc}"}
    finally:
        if before is not None:
            after = tree_digest(cell)
            report["immutability"] = {"before": before, "after": after, "unchanged": before == after}
            if before != after:
                report["status"] = "refused"
                report["refusal"] = {"where": "immutability", "reason": "original cell tree changed"}
        if "source" in report:
            try:
                end = git_state(wt)
                report["source_after"] = end
                if end != report["source"]:
                    report["status"], report["refusal"] = "refused", {"where": "source", "reason": "worktree changed"}
            except Refused as exc:
                report["source_after"] = {"error": exc.reason}
        report.setdefault("timing", {})["total_seconds"] = time.monotonic() - started
        data = json.dumps(report, indent=2, sort_keys=True, default=str) + "\n"
        if created:
            with (out / "result.json").open("x") as f:
                f.write(data)
        sys.stdout.write(data)
    return 0 if report["status"] in ("plan_ok", "completed") else 2


if __name__ == "__main__":
    raise SystemExit(main())
