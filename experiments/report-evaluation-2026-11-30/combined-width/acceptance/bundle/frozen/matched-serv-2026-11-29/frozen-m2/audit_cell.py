"""Independent READ-ONLY evidence audit of one matched SERV cell (calibration or formal). Fail closed.

Runs ON THE SERVER from the frozen worktree (`PYTHONPATH=.:src python3 - <server cell dir> < audit_cell.py`).
It launches nothing and writes nothing. It never trusts a stored classification: every verdict it reports
is re-derived from the retained native run with the frozen code, in the style of trial 109's audit:

  p0       g.p0_state re-derivation (script vs on-disk, native events -> target outcomes)
  gate     g.gate_state re-derivation (rows / eligibility)
  h-proof  g.proof_state per gate helper (script re-derived, native verdict)
  retry    every stored certificate re-verified (g.verify_certificate), helpers and p_script re-derived and
           compared with the on-disk script, the retained run re-read (cti.reread, connected_checks, rosters)
           and the target outcomes re-derived from its native events
  modular  every cert-modular-*.json: native.verify_modular identity -> digest == helper_key, and
           g.verify_certificate agrees
  loops    every loop-*: serv_bc_loop status (read-only) outcome and native calls
  runs     one native record per Jasper call (artifacts/runs/<run_id>/{manifest,result}.json)

A check that raises, or a re-derivation that differs from the stored classification, is a failure;
`audit_ok` is true only if no check failed. Stored values are reported beside re-derived ones.
"""

import hashlib
import json
from pathlib import Path
import sys
import traceback

PROVED = ("proved", "proved_under_certified_h")


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Audit:
    def __init__(self):
        self.report = {"checks": {}, "stages": {}, "runs": {}, "failures": []}

    def check(self, name, fn):
        """Run one check; an exception or a False/None result is a recorded failure (fail closed)."""
        try:
            value = fn()
        except Exception as exc:   # every failure mode is a failure, never a pass
            self.report["checks"][name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}",
                                           "trace": traceback.format_exc(limit=3)}
            self.report["failures"].append(name)
            return None
        ok = value is not False and value is not None
        self.report["checks"][name] = {"ok": ok} if not isinstance(value, dict) else dict(value, ok=ok)
        if not ok:
            self.report["failures"].append(name)
        return value

    def done(self):
        self.report["audit_ok"] = not self.report["failures"]
        return self.report


def targets_of(state):
    return {t: {"outcome": row.get("outcome"), "native_time": [e.get("time") for e in row.get("native_events") or []]}
            for t, row in (state.get("targets") or {}).items()}


def stored(out, stage):
    path = Path(out) / stage / "classification.json"
    return json.loads(path.read_bytes()) if path.is_file() else None


def audit(cell):
    from civ import serv_bc_loop as bc
    from civ import serv_cti as cti
    from civ import serv_global as g
    from civ import serv_hierarchy as h
    from civ import serv_hierarchy_native as native
    from civ.generation import digest, json_bytes

    a = Audit()
    cell = Path(cell).resolve()
    out = cell / "root"
    api = g.request_api()
    flow = a.check("flow_checked", lambda: dict(zip(("record", "job"), g.checked(out, api))))
    if not flow:
        return a.done()
    record, job = flow["record"], flow["job"]
    ws = record["workspace"]
    a.report["checks"]["flow_checked"] = {"ok": True, "job": str(job), "workspace": ws,
                                         "helper_objective": record.get("helper_objective"),
                                         "sst_depth": record.get("sst_depth"), "parent": "parent" in record}
    if "parent" in record:
        a.check("root_run_only", lambda: False)

    def stage_p0():
        state, kept = g.p0_state(out, job), stored(out, "p0")
        agree = kept is not None and targets_of(state) == targets_of(kept) and state["run_id"] == kept["run_id"]
        a.report["stages"]["p0"] = {"run_id": state["run_id"], "targets": targets_of(state),
                                    "problems": state["problems"], "stored_agrees": agree}
        return agree and not state["problems"]
    if (out / "p0" / "call.json").is_file():
        a.check("p0_rederived", stage_p0)

    gate = None
    if (out / "gate" / "call.json").is_file():
        def stage_gate():
            state, kept = g.gate_state(out, job, record, api), stored(out, "gate")
            rows = {k: bool(v.get("eligible")) for k, v in state["rows"].items()}
            agree = kept is not None and rows == {k: bool(v.get("eligible")) for k, v in kept["rows"].items()} \
                and state["run_id"] == kept["run_id"]
            a.report["stages"]["gate"] = {"run_id": state["run_id"], "eligible": rows, "baseline": state["baseline"],
                                          "problems": state["problems"], "stored_agrees": agree}
            return state if agree and not state["problems"] else False
        gate = a.check("gate_rederived", stage_gate)

    for helper in (gate or {}).get("helpers") or []:
        cid = helper["id"]
        if not (out / f"h-proof-{cid}" / "call.json").is_file():
            continue

        def stage_proof(helper=helper, cid=cid):
            state, kept = g.proof_state(out, job, helper), stored(out, f"h-proof-{cid}")
            on_disk = sha((out / f"h-proof-{cid}" / "script.tcl").read_bytes())
            agree = kept is not None and state["verdict"] == kept["verdict"] and state["run_id"] == kept["run_id"]
            a.report["stages"][f"h-proof-{cid}"] = {
                "run_id": state["run_id"], "verdict": state["verdict"], "script_sha256": on_disk,
                "native_time": [e.get("time") for e in state["native_events"]], "problems": state["problems"],
                "stored_agrees": agree}
            return agree and not state["problems"]
        a.check(f"h_proof_{cid}_rederived", stage_proof)

    for path in sorted(cell.glob("cert-modular-*.json")):
        def modular(path=path):
            cert = json.loads(path.read_bytes())
            identity = native.verify_modular(job, ws, cert)
            again = g.verify_certificate(job, ws, cert, api)
            ok = cert.get("kind") == "modular_q_eq_h" and digest(json_bytes(identity)) == cert.get("helper_key") \
                and again == identity
            return {"file": path.name, "helper_key": cert.get("helper_key"),
                    "candidate_id": identity.get("candidate_id"), "verified": ok} if ok else False
        a.check(f"modular_{path.stem}", modular)

    if (out / "retry" / "call.json").is_file():
        def stage_retry():
            kept = stored(out, "retry")
            if kept is None:
                return False
            helpers = []
            for i, cert in enumerate(kept["certificates"], 1):
                identity = g.verify_certificate(job, ws, cert, api)          # raises on any mismatch
                helpers.append({"assume": f"civ_gh_cert_{i}", "expression": identity["expression"],
                                "helper_key": cert["helper_key"], "kind": cert["kind"]})
            script = g.p_script(job, helpers)
            on_disk = (out / "retry" / "script.tcl").read_bytes()
            result, manifest = cti.reread(out / "retry")
            problems, version = g.connected_checks(result, manifest, out / "retry" / "script.tcl", g.label(job, "retry"))
            events = result.get("events") or []
            problems += cti.roster_problems(events, list(h.TARGETS.values()),
                                            list(h.ASSUMPTIONS) + [cti.embedded(x["assume"]) for x in helpers])
            targets = g.target_outcomes(events, problems, "proved_under_certified_h")
            whole = not problems and all(t["outcome"] == "proved_under_certified_h" for t in targets.values())
            agree = (helpers == kept["helpers"] and sha(script) == sha(on_disk) and result["run_id"] == kept["run_id"]
                     and targets_of({"targets": targets}) == targets_of(kept) and whole == kept["whole_case_proved"])
            a.report["stages"]["retry"] = {
                "run_id": result["run_id"], "targets": targets_of({"targets": targets}), "problems": problems,
                "whole_case_proved": whole, "certificate_kinds": [c["kind"] for c in kept["certificates"]],
                "helper_keys": [c["helper_key"] for c in kept["certificates"]],
                "script_sha256": sha(on_disk), "script_rederived": sha(script) == sha(on_disk), "stored_agrees": agree}
            return agree
        a.check("retry_rederived", stage_retry)

    loop_calls = []
    for loop in sorted(p for p in cell.glob("loop-*") if p.is_dir()):
        def loop_status(loop=loop):
            status = bc.Loop(loop, workspace_root=ws).status()
            loop_calls.extend(c.get("run_id") for c in status.get("native_calls") or [] if c.get("run_id"))
            a.report["stages"][loop.name] = {"status": status.get("status"), "outcome": status.get("outcome"),
                                             "round": status.get("round"),
                                             "native_calls": status.get("native_calls"),
                                             "external_call_seconds": status.get("external_call_seconds")}
            return {"outcome": status.get("outcome")}
        a.check(f"{loop.name}_status", loop_status)

    # One native record per Jasper call: every stage call.json plus every loop native call.
    run_ids = {}
    for call in sorted(out.glob("*/call.json")):
        run_ids[json.loads(call.read_bytes())["run_id"]] = call.parent.name
    for rid in loop_calls:
        run_ids.setdefault(rid, "loop")

    def runs():
        missing = []
        for rid, where in run_ids.items():
            rd = Path(ws) / "artifacts" / "runs" / rid
            try:
                res, man = json.loads((rd / "result.json").read_bytes()), json.loads((rd / "manifest.json").read_bytes())
            except (OSError, ValueError):
                missing.append(rid)
                continue
            a.report["runs"][rid] = {"stage": where, "label": man.get("label"), "outcome": res.get("outcome"),
                                     "returncode": res.get("returncode"), "error": res.get("error"),
                                     "elapsed_seconds": res.get("elapsed_seconds"),
                                     "queue_seconds": man.get("queue_seconds"), "drain_seconds": res.get("drain_seconds"),
                                     "engine_jobs": man.get("engine_jobs"), "watchdog_seconds": man.get("watchdog_seconds"),
                                     "hostname": man.get("hostname"), "retained_slot": res.get("retained_slot")}
        return {"count": len(run_ids), "missing": missing} if not missing else False
    a.check("native_records", runs)
    return a.done()


if __name__ == "__main__":
    print(json.dumps(audit(sys.argv[1]), indent=2, sort_keys=True, default=str))
