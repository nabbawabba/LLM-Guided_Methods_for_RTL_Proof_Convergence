"""Run the requirement-driven BC fixture with Jasper and an offline generator."""

import argparse
from dataclasses import asdict, replace
import hashlib
import json
import math
from pathlib import Path
import shutil
from uuid import uuid4

from civ.contract_flow import (
    Candidate, Check, Limits, Outcome, Scope, Verdict, Witness, run_flow,
)
from civ.contracts import TARGETS, read_witness, replay_sequence
from civ.facts import FactStatus, ProofContext, ProofEvidence
from civ import contract_candidates, contract_flow, facts, runner, structural_transfer
from civ.structural_transfer import BASE_ENVIRONMENT, MAPPING, RESET, expression


FIXTURE = Path(__file__).resolve().parent
TOPS = {Scope.CONSUMER: "local_cut", Scope.PROVIDER: "provider_pair", Scope.BRIDGE: "connected"}
EXPECTED = {"P_EQ": Outcome.PROVED, "P_NO_BOTH": Outcome.REFUTED}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class OfflineCandidates:
    """Repeatable hand-written candidates, proposed only after an UNSAT replay."""

    def __call__(self, request):
        candidates = (Candidate("!right"), Candidate("left == right"))
        index = len(request.rejected) + len(request.accepted)
        return candidates[index] if index < len(candidates) else None


class JasperBackend:
    def __init__(
        self, output, timeout, jobs, *, fixture=FIXTURE, extra_setup=(),
        transfer_template="stateless-provider-pair", source_name="shared_input.sv",
    ):
        self.output = output
        self.timeout = timeout
        self.jobs = jobs
        self.sequence = 0
        self.transfer_template = transfer_template
        self.jasper_version = None
        self.version_mismatch = False
        self.snapshots = {}
        for name in ("shared_input.sv", "fixture.tcl"):
            dst = output / name
            source = source_name if name == "shared_input.sv" else name
            shutil.copyfile(fixture / source, dst)
            self.snapshots[dst] = digest(dst)

        self.workspace = runner.find_workspace(fixture / "fixture.tcl")
        runner_path = Path(runner.__file__).resolve()
        setup_files = (
            self.workspace / "cadencerc", runner_path, runner_path.parents[2] / "support/civ.tcl",
            Path(facts.__file__), Path(contract_flow.__file__), Path(contract_candidates.__file__), Path(__file__),
            Path(structural_transfer.__file__), *extra_setup,
        )
        self.setup = {path.absolute(): (path.resolve(strict=True), digest(path)) for path in setup_files}
        setup_record = [(str(path), str(resolved), sha) for path, (resolved, sha) in self.setup.items()]
        setup_sha = hashlib.sha256(json.dumps(setup_record).encode()).hexdigest()
        self.environment = f"{BASE_ENVIRONMENT}:setup-sha256:{setup_sha}"

    def expected_context(self, query, witness=None):
        if query.scope is Scope.REPLAY:
            top = "connected"
            identity = f"{query.goal}:{witness.length}:{witness.sha256}"
            target = "CONNECTED_REPLAY_" + hashlib.sha256(identity.encode()).hexdigest()
        else:
            top = TOPS[query.scope]
            if query.candidate is None:
                target = f"local_cut.check_targets.{query.goal}"
            else:
                identity = query.candidate.expression
                target = "FLOW_TARGET_" + hashlib.sha256(identity.encode()).hexdigest()
        model = f"sha256:{self.snapshots[self.output / 'shared_input.sv']}:{top}"
        return ProofContext(model, self.environment, RESET, f"{MAPPING}:{top}", target)

    def inputs_intact(self):
        try:
            return (
                not self.version_mismatch
                and all(digest(path) == sha for path, sha in self.snapshots.items())
                and all(path.resolve(strict=True) == resolved and digest(path) == sha
                        for path, (resolved, sha) in self.setup.items())
            )
        except OSError:
            return False

    def attest_run(self, result, script, script_sha256):
        """Bind the native outcome to the exact generated query and installed report version."""
        errors = list(result.get("artifact_errors", ()))
        attestation = {"expected_script_sha256": script_sha256}
        if result["outcome"] == "completed":
            path = Path(result["run_dir"])
            if type(result.get("returncode")) is not int or result["returncode"] != 0:
                errors.append("Completed native run lacks a zero exit status")
            if result.get("error"):
                errors.append("Runner reported a native error")
            if any(not isinstance(event, dict) or event.get("event") == "tool_error"
                   for event in result.get("events", ())):
                errors.append("Native tool emitted an error or malformed event")
            try:
                manifest = json.loads((path / "manifest.json").read_bytes())
                attestation["runner_script_sha256"] = manifest["script_sha256"]
                if (
                    manifest["script"] != str(script.resolve(strict=True))
                    or manifest["script_sha256"] != script_sha256
                    or digest(script) != script_sha256
                ):
                    errors.append("Generated proof script differs from the runner manifest or final bytes")
            except (OSError, ValueError, TypeError, KeyError):
                errors.append("Missing or invalid native script identity")
            try:
                report = json.loads((path / "contract-flow-report.json").read_bytes())
                version = report["version"]
                if not isinstance(version, str) or not version.strip():
                    raise ValueError("Missing version")
                attestation["jasper_report_version"] = version
                if self.jasper_version is None and not errors:
                    self.jasper_version = version
                elif self.jasper_version is not None and self.jasper_version != version:
                    self.version_mismatch = True
                    errors.append("Jasper report version changed across proof phases")
            except (OSError, ValueError, TypeError, KeyError):
                errors.append("Missing or invalid Jasper version report")
        attestation["artifact_errors"] = errors
        return dict(result, artifact_errors=errors), attestation

    @staticmethod
    def native_evidence(result, context, query_kind):
        records = [
            event for event in result.get("events", ())
            if isinstance(event, dict) and event.get("event") == "property"
            and event.get("property") == context.target and event.get("query_kind") == query_kind
        ]
        evidence = ProofEvidence.from_run(
            dict(result, events=records if len(records) == 1 else []),
            context, query_kind=query_kind,
        )
        if result["outcome"] == "completed" and (
            len(records) != 1 or records[0].get("target_bound") != "0"
            or records[0].get("helper") != "0"
        ):
            return replace(
                evidence, artifact_errors=(*evidence.artifact_errors, "Unexpected target-bound or helper flag"),
            )
        return evidence

    def launch(self, top, commands, query, context):
        self.sequence += 1
        prefix = f"{self.sequence:03d}-{query.scope.value}"
        script = self.output / f"{prefix}.tcl"
        contents = "\n".join([
            f"source {runner.tcl_string(self.output / 'fixture.tcl')}", f"contract_setup {top}",
            *commands, "report -json -file contract-flow-report.json", "",
        ]).encode()
        script_sha256 = hashlib.sha256(contents).hexdigest()
        script.write_bytes(contents)
        (self.output / f"{prefix}.json").write_text(json.dumps({
            "query": asdict(query), "context": asdict(context), "script_sha256": script_sha256,
            "snapshot_sha256": {str(path): sha for path, sha in self.snapshots.items()},
            "proof_setup": {str(path): {"resolved": str(resolved), "sha256": sha}
                            for path, (resolved, sha) in self.setup.items()},
        }, indent=2) + "\n")
        if not self.inputs_intact() or digest(script) != script_sha256:
            return {"outcome": "source_changed", "sources_changed": True,
                    "run_dir": str(script), "events": []}
        result = runner.run(script, f"contract-flow-{query.goal}-{query.scope.value}",
                            timeout=self.timeout, jobs=self.jobs, workspace_root=self.workspace)
        if not self.inputs_intact():
            result = dict(result, sources_changed=True)
        result, attestation = self.attest_run(result, script, script_sha256)
        (self.output / f"{prefix}-attestation.json").write_text(
            json.dumps(attestation, indent=2) + "\n", encoding="utf-8",
        )
        return result

    def helper_names(self, top):
        if top == "provider_pair":
            return {"left", "right", "shared"}
        return {"left", "right", "tag", "history"}

    @staticmethod
    def assumption_inventory(count):
        names = " ".join(f"SUPPORT_{i}" for i in range(count))
        return [
            "set observed_assumes {}",
            "foreach name [get_property_list -include {type assume}] {",
            "    lappend observed_assumes [namespace tail $name]",
            "}",
            f"if {{[lsort $observed_assumes] ne [lsort {{{names}}}]}} {{",
            '    error "Unexpected native assume inventory: $observed_assumes"',
            "}",
        ]

    def require_transfer_template(self):
        expected = structural_transfer.SOURCE_PINS.get(self.transfer_template)
        if not (
            self.inputs_intact() and expected == self.snapshots[self.output / "shared_input.sv"]
            and structural_transfer.LOADER_PIN == self.snapshots[self.output / "fixture.tcl"]
        ):
            raise ValueError("The source or loader differs from the reviewed structural transfer template")

    def query_commands(self, query, target):
        interface = {"left", "right"}
        names = self.helper_names(TOPS[query.scope])
        allowed = names if query.helper else interface
        commands = [
            f"assume -name SUPPORT_{i} {{{expression(support.candidate, names)}}}"
            for i, support in enumerate(query.assumptions)
        ]
        commands.extend(self.assumption_inventory(len(query.assumptions)))
        if query.candidate is not None:
            predicate = expression(query.candidate, allowed)
            commands.append(f"assert -name {target} {{{predicate}}}")
        return commands

    def check(self, query):
        top = TOPS[query.scope]
        context = self.expected_context(query)
        target = context.target
        try:
            commands = self.query_commands(query, target)
        except ValueError as exc:
            # A rejected syntax proposal has no native theorem or simulation result.
            return Check(Verdict.INVALID, f"{self.output}#invalid-candidate", context, detail=str(exc))
        kind = f"initialized_{query.scope.value}"
        dump = (
            " -dump_trace -dump_trace_type vcd -dump_trace_dir provider-cex"
            if query.scope is Scope.PROVIDER else ""
        )
        commands.append(f"set reason [civ::prove {target} {kind} -prefer_shortest -time_limit 10s{dump}]")
        export = query.candidate is None
        if export:
            commands.append(f"if {{$reason eq \"cex\"}} {{ contract_export_witness {target} local }}")
        result = self.launch(top, commands, query, context)
        evidence = self.native_evidence(result, context, kind)
        path = Path(result["run_dir"])
        verdict = evidence.verdict()
        detail = f"{result['outcome']}:{evidence.status}:{evidence.raw_reason}"
        if verdict is FactStatus.CONDITIONAL:
            return Check(Verdict.PROVED, str(path), context, detail=detail)
        if verdict is FactStatus.REJECTED:
            witness = None
            if export:
                try:
                    length = int((path / "local.length").read_text())
                    vcd = path / "local.vcd"
                    read_witness(vcd, query.goal, length)
                    witness = Witness(str(vcd), length, digest(vcd))
                except (OSError, ValueError) as exc:
                    detail += f": {exc}"
            return Check(Verdict.CEX, str(path), context, witness, detail)
        return Check(Verdict.PENDING, str(path), context, detail=detail)

    def transfer(self, query, proof, consumer):
        if not self.inputs_intact():
            return None
        certificate = structural_transfer.mint_transfer(
            template=self.transfer_template,
            source=(self.output / "shared_input.sv").read_bytes(),
            loader=(self.output / "fixture.tcl").read_bytes(),
            query=query, proof=proof, consumer=consumer,
        )
        if certificate is not None:
            artifact = self.output / f"{self.sequence:03d}-structural-transfer.json"
            with artifact.open("x", encoding="utf-8") as stream:
                json.dump(
                    dict(asdict(certificate), jasper_report_version=self.jasper_version),
                    stream, indent=2,
                )
                stream.write("\n")
        return certificate

    def replay(self, query, witness):
        context = self.expected_context(query, witness)
        target = context.target
        kind = "initialized_replay"
        try:
            vcd = Path(witness.artifact)
            if digest(vcd) != witness.sha256:
                raise ValueError("Witness digest changed")
            samples = read_witness(vcd, query.goal, witness.length)
            sequence = replay_sequence(query.goal, samples)
        except (OSError, ValueError) as exc:
            return Check(Verdict.PENDING, f"{self.output}#invalid-witness", context, detail=str(exc))
        result = self.launch(
            "connected",
            [*self.assumption_inventory(0), f"cover -name {target} {{{sequence}}}",
             f"civ::prove {target} {kind} -time_limit 10s"],
            query, context,
        )
        evidence = self.native_evidence(result, context, kind)
        known = {"covered": Verdict.SAT, "unreachable": Verdict.UNSAT}
        outcome = Verdict.PENDING
        if (
            result["outcome"] == "completed" and not result.get("sources_changed", False)
            and not evidence.artifact_errors and result.get("retained_slot") is None
            and evidence.status == evidence.validity == evidence.raw_reason
            and evidence.sst == "0" and evidence.target_bound in (0, "0")
        ):
            outcome = known.get(evidence.status, Verdict.PENDING)
        return Check(
            outcome, result["run_dir"], context,
            detail=f"{result['outcome']}:{evidence.status}:{evidence.raw_reason}",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("goals", nargs="*", metavar="GOAL")
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--max-candidates", type=int, default=3)
    parser.add_argument("--max-checks", type=int, default=16)
    parser.add_argument("--transfer", choices=("structural", "global_reproof"), default="structural")
    parser.add_argument("--contract-provider", choices=("offline", "exchange"), default="offline")
    parser.add_argument("--exchange-timeout", type=float, default=180)
    args = parser.parse_args()
    if not math.isfinite(args.exchange_timeout) or not 0 < args.exchange_timeout <= 180:
        parser.error("--exchange-timeout must be finite and between 0 (exclusive) and 180 seconds")
    goals = args.goals or tuple(TARGETS)
    if set(goals) - TARGETS.keys() or len(goals) != len(set(goals)):
        parser.error("Choose distinct goals from " + ", ".join(TARGETS))
    limits = Limits(candidates=args.max_candidates, checks=args.max_checks)
    workspace = runner.find_workspace(__file__)
    root = workspace / "artifacts" / "contract-flows" / uuid4().hex
    root.mkdir(parents=True, exist_ok=False)
    summaries = {}
    for goal in goals:
        output = root / goal
        output.mkdir(exist_ok=False)
        backend = JasperBackend(output, args.timeout, args.jobs)
        backend.require_transfer_template()
        owner = f"{root.name}-{goal}" if args.contract_provider == "exchange" else None
        contracts = OfflineCandidates()
        if owner:
            from civ.exchange import ExchangeProvider
            contracts = contract_candidates.ExchangeContracts(backend, ExchangeProvider(
                workspace, owner=owner, timeout=args.exchange_timeout,
            ))
        (output / "config.json").write_text(json.dumps({
            "mode": "BC", "candidate_provider": "offline_fixture" if owner is None else "exchange", "transfer_policy": args.transfer,
            "exchange_owner": owner, "exchange_timeout_seconds": args.exchange_timeout,
            "goal": goal, "limits": asdict(limits), "timeout": args.timeout, "jobs": args.jobs,
        }, indent=2) + "\n")

        if owner:
            print(json.dumps({"event": "flow_started", "artifact_dir": str(output),
                              "exchange_owner": owner, "contract_provider": args.contract_provider}), flush=True)

        def record(step):
            with (output / "transitions.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(asdict(step)) + "\n")

        result = run_flow(
            goal, backend, contracts, limits, on_transition=record,
            transfer_contract=backend.transfer if args.transfer == "structural" else None,
        )
        summaries[goal] = {"outcome": result.outcome, "reason": result.reason,
                           "accepted": [asdict(support) for support in result.accepted],
                           "jasper_report_version": backend.jasper_version}
    passed = all(item["outcome"] == EXPECTED[goal] for goal, item in summaries.items())
    summary = {
        "artifact_dir": str(root), "transfer_policy": args.transfer, "contract_provider": args.contract_provider,
        "goals": summaries, "fixture_passed": passed,
    }
    (root / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
