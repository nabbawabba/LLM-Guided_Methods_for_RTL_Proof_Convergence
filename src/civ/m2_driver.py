"""Thin resumable M2 sequencer over existing hierarchy_pilot commands (toy).

Natural route: P full -> (native pending) SST CTI -> helper request -> admitted H
-> candidate blocking gate -> short direct H -> (native pending) Q=H contract core,
started with `--direct-h-job` naming that direct attempt -> P under every
certified H, prior rounds retained. Forced diagnostic (explicit flag) also
continues after a proved P or a proved direct H, and every child and outcome
says so.

The driver proves nothing itself. Each step re-derives every routing fact from
the child jobs through hierarchy_pilot's own revalidation: `revalidate_full_verdict`
(native pending means reason `native:*`), `revalidate_cti` / `admitted_helpers`,
`certified_helper` and `audit`. It never edits child state. Child identities
(mode, arm, route, target, H binding, direct-H predecessor, settings,
predecessor, dependency list) are checked against the fixed policy. `m2.json`
holds only the policy and a timestamped request/response log; it is an index,
not evidence, and is not tamper-proof beyond these checks.

The candidate blocking gate runs once inside hp `resume-helper`; the driver never
launches another. `blocking_gate` reads each admitted helper's verdict through
hp's read-only `blocking_gate(cti_job, id, expression=text)`, which re-derives it
from the retained gate run (stored JSON verdicts are never used). Of the common
statuses (blocked, not_blocked, inconclusive, inconclusive_context) only an
`eligible` `blocked` makes a candidate eligible; any other or unknown value never
does. If hp lacks the function the driver stops at `awaiting_blocking_gate`.
"""

import argparse
import contextlib
from dataclasses import asdict
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import re

from . import hierarchy_pilot as hp

SCHEMA = 1
FILE = "m2.json"
CANDIDATE_ID = re.compile(r"[A-Za-z0-9_]{1,40}")
CHILD = re.compile(r"(p[1-3]|cti[12]|h[12]-[A-Za-z0-9_]{1,40}-(direct|core))")
# max_helpers bounds each helper batch (one CTI round); all certified H accumulate.
DEFAULT_POLICY = {"target": "P_TRUE", "forced_diagnostic": False, "p_limit": 20.0, "p_timeout": 120.0,
                  "h_direct_limit": 5.0, "h_direct_timeout": 35.0, "jobs": 1, "max_helper_rounds": 1,
                  "max_contract_rounds": 2, "max_helpers": hp.MAX_HELPERS}
BLOCKED = "blocked"
GATE_STATUSES = ("blocked", "not_blocked", "inconclusive", "inconclusive_context")
OUTCOMES = {"proved": {"proved_full", "p_proved_under_certified_h"},
            "refuted": {"original_target_refuted", "original_target_refuted_under_certified_h",
                        "helper_refuted_p_unaffected"},
            "pending": {"unresolved_full_pending"}}
MAX_ACTIONS = 64
# hp `full` imports at most this many distinct certified H (two rounds of one batch each).
IMPORT_CAP = hp.MAX_HELPERS * hp.MAX_HELPER_ROUNDS
CTI_GATED = ("helper_candidates_admitted", "no_blocking_helper")


class DriverRefused(ValueError):
    pass


class GateUnavailable(RuntimeError):
    pass


def blocking_gate(cti_job, record):
    """One admitted helper's gate verdict, re-derived read-only by hp (launches nothing).

    `record` is an `admitted_helpers()` entry: its `id` and exact `text` are passed as
    hp's candidate_id and expression, and hp's answer must echo both."""
    function = getattr(hp, "blocking_gate", None)
    if not callable(function):
        raise GateUnavailable("hierarchy_pilot has no blocking_gate")
    result = function(str(cti_job), record["id"], expression=record["text"])
    if (result.get("candidate_id"), result.get("expression")) != (record["id"], record["text"]):
        raise DriverRefused(f"The gate answered for another candidate than {record['id']}")
    return result


def check_policy(policy):
    if not isinstance(policy, dict) or set(policy) != set(DEFAULT_POLICY):
        raise DriverRefused("Policy keys differ from the driver's fixed policy")
    p = policy
    if p["target"] not in hp.ORIGINAL_TARGETS or not isinstance(p["forced_diagnostic"], bool):
        raise DriverRefused("Unknown target or non-boolean forced_diagnostic")
    if not (1 <= p["max_helper_rounds"] <= hp.MAX_HELPER_ROUNDS and 1 <= p["max_contract_rounds"] <= 2
            and 1 <= p["max_helpers"] <= hp.MAX_HELPERS and p["jobs"] in (1, 2)):
        raise DriverRefused("Round, helper or jobs bound out of range")
    for limit, timeout in (("p_limit", "p_timeout"), ("h_direct_limit", "h_direct_timeout")):
        if not (0 < p[limit] <= 120 and p[limit] + 30 <= p[timeout] <= 600):
            raise DriverRefused(f"{limit}/{timeout} out of range")
    if p["h_direct_limit"] >= p["p_limit"]:
        raise DriverRefused("The direct H proof must be shorter than the P proof")
    return p


def hp_call(argv, launcher):
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            hp.main(argv, launcher=launcher)
    except SystemExit as error:
        raise DriverRefused(f"hierarchy_pilot {argv[0]} refused: {err.getvalue().strip()}") from error


def now():
    return datetime.now(timezone.utc).isoformat()


def number(value):
    return format(value, "g")


class Driver:
    def __init__(self, directory, launcher=None, workspace_root=None, gate=blocking_gate):
        self.dir = Path(directory)
        if not self.dir.is_absolute():
            raise DriverRefused("Use an absolute driver directory")
        self.launcher, self.workspace_root, self.gate = launcher, workspace_root, gate
        self.data, self.gates = None, []

    # index ------------------------------------------------------------------
    def init(self, **overrides):
        policy = check_policy(dict(DEFAULT_POLICY, **overrides))
        self.dir.mkdir(parents=True, exist_ok=False)
        (self.dir / "jobs").mkdir()
        self.data = {"schema": SCHEMA, "driver": "m2_driver", "policy": policy, "log": []}
        self.save()
        return self.data

    def load(self):
        self.data = json.loads((self.dir / FILE).read_bytes())
        if self.data.get("schema") != SCHEMA or self.data.get("driver") != "m2_driver":
            raise DriverRefused("Not an M2 driver directory")
        check_policy(self.data["policy"])
        for entry in (self.dir / "jobs").iterdir():
            name = entry.name[1:-5] if entry.name.startswith(".") and entry.name.endswith(".lock") else entry.name
            if not CHILD.fullmatch(name):
                raise DriverRefused(f"Unexpected entry in the driver's jobs: {entry.name}")
        return self.data

    def save(self):
        tmp = self.dir / (FILE + ".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, sort_keys=True) + "\n")
        tmp.replace(self.dir / FILE)

    @property
    def policy(self):
        return self.data["policy"]

    @property
    def route(self):
        return "forced_diagnostic" if self.policy["forced_diagnostic"] else "natural"

    def path(self, name):
        if not CHILD.fullmatch(name):
            raise DriverRefused(f"Child name out of bounds: {name}")
        return self.dir / "jobs" / name

    # children -----------------------------------------------------------------
    def child(self, name, mode):
        path = self.path(name)
        if not path.exists():
            return None, None
        pilot = hp.Pilot(path)
        state = pilot.load()
        if (state.get("mode"), state.get("arm"), state.get("route")) != (mode, "M2", self.route):
            raise DriverRefused(f"{name} is not an M2 {mode} job on route {self.route}")
        return pilot, state

    def settings_match(self, state, limit, timeout, name):
        s = state["settings"]
        if (s["time_limit"], s["timeout"], s["jobs"]) != (limit, timeout, self.policy["jobs"]):
            raise DriverRefused(f"{name} was launched with other settings")

    def full_verdict(self, pilot, state, name):
        """proved | refuted | native_pending | unresolved, re-derived from the linked run."""
        if state["phase"] != "done":
            raise DriverRefused(f"{name} is incomplete; inspect it before continuing")
        task = pilot.revalidate_full_verdict()
        if state["outcome"] not in OUTCOMES.get(task.verdict, ()):
            raise DriverRefused(f"{name} outcome {state['outcome']} disagrees with its revalidated run")
        if task.verdict == "pending":
            return "native_pending" if task.reason.startswith("native:") else "unresolved"
        return task.verdict

    def binding_match(self, state, cti_path, cid, name):
        b = state.get("h_binding") or {}
        if (b.get("cti_job"), b.get("candidate_id")) != (str(cti_path), cid):
            raise DriverRefused(f"{name} is not bound to {cti_path}#{cid}")

    # argv -------------------------------------------------------------------------
    def common(self, limit, timeout):
        argv = ["--time-limit", number(limit), "--timeout", number(timeout), "--jobs", str(self.policy["jobs"])]
        return argv + (["--workspace-root", str(self.workspace_root)] if self.workspace_root else [])

    def full_argv(self, name, deps):
        p = self.policy
        argv = ["full", "--job", str(self.path(name)), "--target", p["target"], "--route", self.route,
                "--arm", "M2", *self.common(p["p_limit"], p["p_timeout"])]
        for dep in deps:
            argv += ["--assume-h-job", str(dep)]
        return argv

    def helper_argv(self, verb, name, cti, cid, direct=None):
        p = self.policy
        limits = (p["h_direct_limit"], p["h_direct_timeout"]) if verb == "full" else (p["p_limit"], p["p_timeout"])
        argv = [verb, "--job", str(self.path(name)), "--target", "H", "--h-from", str(cti), "--h-id", cid,
                "--route", self.route, "--arm", "M2", *self.common(*limits)]
        if verb == "start":
            argv += ["--max-rounds", str(p["max_contract_rounds"])]
            # Natural core: name the natively pending direct attempt (the toy's hp option).
            if not p["forced_diagnostic"]:
                argv += ["--direct-h-job", str(direct)]
        return argv

    # routing ------------------------------------------------------------------------
    def finish(self, outcome, **details):
        prefix = "diagnostic_" if self.policy["forced_diagnostic"] else ""
        return {"status": "finished", "outcome": prefix + outcome, **details}

    def advance(self):
        """The next action, re-derived from the children. Launches nothing itself."""
        p, deps, routes = self.policy, [], []
        self.gates = []  # re-derived gate reads of this pass, reported, never stored
        for r in range(1, p["max_helper_rounds"] + 2):
            name = f"p{r}"
            pilot, state = self.child(name, "full")
            if pilot is None:
                return {"status": "launch", "argv": self.full_argv(name, deps)}
            self.settings_match(state, p["p_limit"], p["p_timeout"], name)
            if (state["target"] != asdict(hp.make_target(p["target"]))
                    or [d["job"] for d in state.get("dependencies") or []] != [str(d) for d in deps]):
                raise DriverRefused(f"{name} has another target or dependency list")
            verdict = self.full_verdict(pilot, state, name)
            if verdict == "proved":
                hp.audit(self.path(name))
                if deps or not p["forced_diagnostic"]:
                    if not deps and self.path("cti1").exists():
                        raise DriverRefused("A natural CTI exists after a directly proved P")
                    return self.finish("p_proved_under_certified_h" if deps else "p_proved_directly",
                                       helpers=routes)
            elif verdict == "refuted":
                return self.finish("p_refuted_under_certified_h" if deps else "p_refuted", helpers=routes)
            elif verdict == "unresolved":
                return self.finish("unresolved_p_evidence_refused", helpers=routes)
            if r > p["max_helper_rounds"]:
                return self.finish("unresolved_p_pending_under_certified_h", helpers=routes)
            if len(deps) >= IMPORT_CAP:
                # No import headroom left in hp `full`: stop before spending another CTI round.
                return self.finish("unresolved_helper_import_limit", helpers=routes, import_limit=IMPORT_CAP)
            role = "diagnostic_after_proved" if verdict == "proved" else "after_natural_pending"
            result = self.helper_round(r, self.path(name), role)
            if isinstance(result, dict):
                return result
            if not result:
                return self.finish("unresolved_no_new_certified_helper", helpers=routes)
            for job, how in result:  # prior rounds retained; this batch appended
                deps.append(job)
                routes.append({"job": str(job), "certified_via": how, "round": r})
            if len(deps) > IMPORT_CAP:
                # hp `full` imports at most IMPORT_CAP H; stop explicitly, drop nothing silently.
                return self.finish("unresolved_helper_import_limit", helpers=routes, import_limit=IMPORT_CAP)
        raise DriverRefused("Helper round bound exceeded")

    def helper_round(self, r, p_path, role):
        p = self.policy
        cti_name = f"cti{r}"
        cti, state = self.child(cti_name, "cti")
        cti_path = self.path(cti_name)
        if cti is None:
            argv = ["cti", "--job", str(cti_path), "--after-job", str(p_path),
                    *self.common(p["p_limit"], p["p_timeout"])]
            return {"status": "launch", "argv": argv}
        self.settings_match(state, p["p_limit"], p["p_timeout"], cti_name)
        if (state["after"]["job"], state.get("context"), state.get("sst_role")) != (str(p_path), "full", role):
            raise DriverRefused(f"{cti_name} has another predecessor, context or SST role")
        if state["phase"] == "awaiting_helper":
            pending = state["pending"]
            return {"status": "awaiting_response", "kind": "helper", "job": str(cti_path),
                    "request_path": pending["path"], "request_sha256": pending["sha256"]}
        if state["outcome"] in ("no_usable_cti", "unresolved_sst_error", "no_admissible_helper"):
            return self.finish("unresolved_" + state["outcome"].removeprefix("unresolved_"), round=r)
        if state["outcome"] not in CTI_GATED:
            raise DriverRefused(f"{cti_name} is in an unexpected state")
        cti.revalidate_cti()
        admitted = cti.admitted_helpers()
        eligible, gate_log, runs = [], [], set()
        for index, record in enumerate(admitted):  # every admitted H is read; only the batch is proved
            if not CANDIDATE_ID.fullmatch(record["id"]):
                raise DriverRefused(f"Candidate id out of bounds: {record['id']!r}")
            try:
                gate = self.gate(cti_path, record)  # re-derived read-only; resume-helper ran the one gate call
            except GateUnavailable as error:
                return {"status": "stopped", "stage": "awaiting_blocking_gate", "reason": str(error),
                        "job": str(cti_path), "candidates": [item["id"] for item in admitted]}
            status = gate.get("status")
            if gate.get("eligible") is True and status != BLOCKED:
                raise DriverRefused(f"{record['id']} is eligible with status {status!r}")
            runs.add(gate.get("gate_run_id"))
            gate_log.append({"id": record["id"], "expression": record["text"], "blocking": status,
                             "known_status": status in GATE_STATUSES, "eligible": gate.get("eligible") is True,
                             "check_key": gate.get("check_key"), "gate_run_id": gate.get("gate_run_id"),
                             "in_batch": index < p["max_helpers"]})
            if status == BLOCKED and gate.get("eligible") is True and index < p["max_helpers"]:  # per-batch bound
                eligible.append(record)
        self.gates.append({"round": r, "job": str(cti_path), "candidates": gate_log})
        if len(runs) != 1:
            raise DriverRefused(f"{cti_name} helpers were not judged by one gate run: {sorted(map(str, runs))}")
        if any(g["eligible"] for g in gate_log) != (state["outcome"] == "helper_candidates_admitted"):
            raise DriverRefused(f"{cti_name} outcome {state['outcome']} disagrees with its re-derived gate")
        if not eligible:
            return self.finish("unresolved_no_blocking_helper", round=r, gate=gate_log)
        certified = []
        for record in eligible:
            step = self.candidate(r, cti_path, record["id"])
            if isinstance(step, dict):
                return step
            certified += step
        return certified

    def candidate(self, r, cti_path, cid):
        p = self.policy
        d_name, c_name = f"h{r}-{cid}-direct", f"h{r}-{cid}-core"
        d_path = self.path(d_name)
        direct, state = self.child(d_name, "full")
        if direct is None:
            return {"status": "launch", "argv": self.helper_argv("full", d_name, cti_path, cid)}
        self.settings_match(state, p["h_direct_limit"], p["h_direct_timeout"], d_name)
        self.binding_match(state, cti_path, cid, d_name)
        verdict = self.full_verdict(direct, state, d_name)
        if verdict == "proved":
            hp.certified_helper(d_path, "M2")
        needs_core = verdict == "native_pending" or (verdict == "proved" and p["forced_diagnostic"])
        if not needs_core:
            if self.path(c_name).exists():
                raise DriverRefused(f"{c_name} exists although its direct H was {verdict}")
            return [(d_path, "direct")] if verdict == "proved" else []
        core, cstate = self.child(c_name, "core")
        if core is None:
            return {"status": "launch", "argv": self.helper_argv("start", c_name, cti_path, cid, d_path)}
        self.settings_match(cstate, p["p_limit"], p["p_timeout"], c_name)
        self.binding_match(cstate, cti_path, cid, c_name)
        if cstate["settings"]["max_rounds"] != p["max_contract_rounds"]:
            raise DriverRefused(f"{c_name} has another contract-round bound")
        recorded = (cstate.get("direct_h") or {}).get("job")
        if recorded != (None if p["forced_diagnostic"] else str(d_path)):
            raise DriverRefused(f"{c_name} records direct-H predecessor {recorded!r}, not {d_name}")
        if cstate["phase"] == "awaiting_contract":
            pending = cstate["pending"]
            return {"status": "awaiting_response", "kind": "contract", "job": str(self.path(c_name)),
                    "request_path": pending["path"], "request_sha256": pending["sha256"]}
        if cstate["phase"] != "done":
            raise DriverRefused(f"{c_name} is incomplete; inspect it before continuing")
        if cstate["outcome"] in hp.PROVED:
            hp.certified_helper(self.path(c_name), "M2")
            return [(self.path(c_name), "modular")]
        # Core did not certify H; in forced mode the direct proof still stands.
        return [(d_path, "direct")] if verdict == "proved" else []

    # step --------------------------------------------------------------------------
    def step(self, response=None, request_sha256=None, origin=None):
        self.load()
        used = response is None
        for _ in range(MAX_ACTIONS):
            action = self.advance()
            if action["status"] == "launch":
                hp_call(action["argv"], self.launcher)
                continue
            if action["status"] == "awaiting_response":
                self.log("request_emitted", action)
                if used:
                    return self.report(action)
                if request_sha256 != action["request_sha256"] or not origin or not origin.strip():
                    raise DriverRefused("The response does not answer the current request, or has no origin")
                verb = "resume-helper" if action["kind"] == "helper" else "resume"
                argv = [verb, "--job", action["job"], "--response", str(response),
                        "--request-sha256", request_sha256, "--response-origin", origin]
                argv += ["--workspace-root", str(self.workspace_root)] if self.workspace_root else []
                self.log("response_submitted", action, origin=origin)
                hp_call(argv, self.launcher)
                used = True
                continue
            if not used:
                raise DriverRefused("A response was given but no request is awaiting one")
            return self.report(action)
        raise DriverRefused("Action bound exceeded")

    def log(self, kind, action, **extra):
        key = (kind, action["request_sha256"])
        if kind == "request_emitted" and any((e["kind"], e["request_sha256"]) == key for e in self.data["log"]):
            return
        self.data["log"].append({"kind": kind, "time_utc": now(), "request_kind": action["kind"],
                                 "job": action["job"], "request_sha256": action["request_sha256"], **extra})
        self.save()

    def report(self, action):
        calls, unknown = 0.0, False
        for entry in sorted((self.dir / "jobs").iterdir()):
            if entry.is_dir():
                seconds = hp.report(entry)["accumulated_call_seconds"]
                unknown = unknown or seconds is None
                calls += seconds or 0.0
        pauses = []
        for event in self.data["log"]:
            if event["kind"] == "response_submitted":
                emitted = [e for e in self.data["log"] if e["kind"] == "request_emitted"
                           and e["request_sha256"] == event["request_sha256"]][0]
                pauses.append({"request_kind": event["request_kind"],
                               "manual_request_pause_seconds": (datetime.fromisoformat(event["time_utc"])
                                                                - datetime.fromisoformat(emitted["time_utc"])
                                                                ).total_seconds()})
        return dict(action, route=self.route, policy=self.policy, gates=self.gates, import_cap=IMPORT_CAP,
                    accumulated_external_call_seconds=None if unknown else calls, manual_pauses=pauses,
                    timing_note="sum of child runner call spans and manual request pauses, recorded "
                                "separately; neither is case wall time")


def main(argv=None, launcher=None, gate=blocking_gate):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    actions = parser.add_subparsers(dest="action", required=True)
    init = actions.add_parser("init", help="create a driver directory with a fixed policy")
    step = actions.add_parser("step", help="advance to the next stop (request, gate, or end)")
    status = actions.add_parser("status", help="re-derive the next action without launching")
    for command in (init, step, status):
        command.add_argument("--driver", type=Path, required=True)
        command.add_argument("--workspace-root")
    init.add_argument("--target", choices=sorted(hp.ORIGINAL_TARGETS), default="P_TRUE")
    init.add_argument("--forced-diagnostic", action="store_true")
    init.add_argument("--max-helper-rounds", type=int, default=1)
    init.add_argument("--max-contract-rounds", type=int, default=2)
    init.add_argument("--jobs", type=int, default=1)
    step.add_argument("--response", type=Path)
    step.add_argument("--request-sha256")
    step.add_argument("--response-origin")
    args = parser.parse_args(argv)
    try:
        driver = Driver(args.driver, launcher, args.workspace_root, gate)
        if args.action == "init":
            output = driver.init(target=args.target, forced_diagnostic=args.forced_diagnostic,
                                 max_helper_rounds=args.max_helper_rounds,
                                 max_contract_rounds=args.max_contract_rounds, jobs=args.jobs)
        elif args.action == "status":
            driver.load()
            output = driver.report(driver.advance())
        else:
            output = driver.step(args.response, args.request_sha256, args.response_origin)
    except (OSError, ValueError) as error:
        parser.exit(1, f"M2 driver refused: {error}\n")
    print(json.dumps(output, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
