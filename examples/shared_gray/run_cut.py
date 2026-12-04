"""Native vector cut, exact anchored replay and contract transfer: shared Gray case.

Every Jasper session goes through the shared runner and gate with one engine job
and automatic engines. The per-query proof limits are declared and recorded with
each phase; they are a bounded capability setting, not a fairness measurement.
The process watchdog is reported separately from a native proof time limit.
"""

import argparse
from dataclasses import asdict
import json
from pathlib import Path

from civ import accounting, facts, gate, generation, helper_flow, modular_helpers, runner
from civ import shared_gray_cut as gray
from civ.generation import digest, json_bytes
from civ.modular_helpers import pin_files


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DESIGN_SOURCE = REPO / "examples" / "m2_counter" / gray.DESIGN
WRAPPERS_PATH = HERE / gray.WRAPPERS
LOADER_PATH = HERE / gray.LOADER
JOB_FILES = (gray.DESIGN, gray.WRAPPERS, gray.LOADER)
LIMITS = {
    "cut_seconds": 5, "anchor_seconds": 5, "replay_seconds": 5,
    "provider_seconds": 15, "conditional_seconds": 5,
}
WATCHDOG_MARGIN = 45
HELP_COMMANDS = (
    "stopat", "clock", "get_clock_info", "get_design_info", "get_signal_info",
    "get_property_list", "get_property_info", "cover", "visualize",
)
REPORT = "shared-gray-report.json"
WITNESS_STEM = "gray-cut"
GROUP_CEX_STEM = "gray-group-cex"
# The M1 inner lane keeps its own fixed artifact names, so a step trace can
# never be read out of a counterexample file or the reverse.
GROUP_CTI_STEM = "gray-group-cti"
HELPER_CEX_STEM = "gray-helper-cex"
BC_MODE = "bc"
M1_MODE = "m1"
# The requirement-driven lane's controller files decide its routing, admission
# and resume, so a BC job pins them too. Template jobs keep their old pin set
# and never depend on these files. An M1 job reuses the BC controller and adds
# its own, so it pins both sets plus its own CLI.
CONTROLLER_FILES = (
    Path(gray.__file__).with_name("shared_gray_contract_flow.py"),
    Path(__file__).resolve().with_name("run_bc.py"),
)
M1_CONTROLLER_FILES = (
    Path(gray.__file__).with_name("shared_gray_m1_flow.py"),
    Path(__file__).resolve().with_name("run_m1.py"),
)
# The M1 controller reads the accepted connected lane's signal-naming metadata
# builder for its helper requirement, so an M1 job pins that file too even
# though this lane never edits it.
M1_DEPENDENCY_FILES = (Path(helper_flow.__file__),)
# The inner M1 budgets are recorded separately: the shared BC phase budgets in
# LIMITS are unchanged, and no inner query borrows from them.
M1_LIMITS = {"sst_seconds": 15, "helper_seconds": 15, "contract_retry_seconds": 15}
# Property record modes for one launched query: the ordinary gate, no property
# record at all (a probe), or exactly one record that is deliberately not
# ordinary, such as the step query whose record is never read as a verdict.
ORDINARY_PROPERTY = True
NO_PROPERTY = False
RAW_PROPERTY = "raw_property_record"
MAX_CEX_PREVIEW = 4000
MAX_CEX_TAIL = 1000
GROUP_CEX_NOTE = (
    "A provider-group counterexample is a trace of the grouped b and c providers under the same "
    "clock and reset as the contract query. It is not projected into the cut witness format, it "
    "is not a counterexample to the original property, and a missing, mismatched or failed export "
    "licenses nothing. An export is only retained when its property, chosen integer trace id, "
    "untagged initialized trace, waveform filename and length artifact all match the validated "
    "query identity."
)
GROUP_CTI_NOTE = (
    "A provider step trace is the tool's SST-tagged counterexample to induction for this exact "
    "contract property: a finite step trace of the providers that the property alone does not "
    "exclude. Its exported length is whatever the tool reports and is preserved as reported; the "
    "step depth is a minimum, not an exact sample count. It is not a counterexample to the "
    "property, not a counterexample to the original property, and no evidence about reachability "
    "either way: nothing here establishes that its first state is reachable from the initialized "
    "state, and nothing here establishes that it is not. A missing, mismatched or failed export "
    "licenses nothing. An export is only retained when its property, integer trace id reported by "
    "that same query, SST tag, waveform filename and length artifact all match the validated "
    "query identity. The recorded trace length is not compared with the property record's "
    "trace_length: this lane has not established that they are the same quantity."
)
HELPER_CEX_NOTE = (
    "A provider helper counterexample is an initialized, untagged counterexample of one private "
    "helper inside the grouped providers. It refutes that helper only: it is not a counterexample "
    "to the contract and not a counterexample to the original property."
)
GROUP_CEX_PREVIEW_NOTE = (
    f"The preview is the first {MAX_CEX_PREVIEW} characters of the retained waveform plus, when "
    f"the file is longer than that, its last {MAX_CEX_TAIL} characters. Both are raw file text: "
    "no part of the waveform is parsed, decoded into design state or ordered in time here, so the "
    "head may omit the later samples where the contract actually fails and the tail is not a "
    "claim about which sample failed. The full bytes and their hash stay in the job directory; "
    "nothing beyond these slices is summarised, reconstructed or inferred."
)


def support_pins(workspace, job, mode=None):
    paths = (
        workspace / "cadencerc", REPO / "support" / "civ.tcl", Path(runner.__file__),
        Path(gate.__file__), Path(facts.__file__), Path(generation.__file__),
        Path(modular_helpers.__file__), Path(gray.__file__), Path(__file__),
        *(job / name for name in JOB_FILES),
    )
    if mode in (BC_MODE, M1_MODE):
        paths += tuple(CONTROLLER_FILES)
    if mode == M1_MODE:
        paths += tuple(M1_CONTROLLER_FILES) + tuple(M1_DEPENDENCY_FILES)
    return pin_files(paths)


class GrayCutCase:
    """One job directory with pinned sources, recorded limits and sequenced queries."""

    # Opt-in accounting only, and never pinned as proof support: these are class
    # defaults, so a job opened without them - or built by a test harness - runs
    # exactly as it always did and launches the same unchanged runner call.
    recorder = None
    task_factory = None

    def __init__(self, job, recorder=None, task_factory=None):
        self.recorder = recorder
        self.task_factory = task_factory
        self.job = Path(job).resolve()
        self.workspace = runner.find_workspace(self.job / gray.DESIGN)
        self.config_bytes = (self.job / "context.json").read_bytes()
        self.config = json.loads(self.config_bytes)
        self.environment = self.config["environment"]
        self.version = None
        # Scripts are numbered durably so a later command in the same job never
        # reuses a phase filename it already wrote.
        self.sequence = max(
            (int(path.name[:2]) for path in self.job.glob("[0-9][0-9]-*.tcl")), default=0,
        )
        self.verify()

    @classmethod
    def create(cls, job, candidate, mode, recorder=None, task_factory=None):
        design = DESIGN_SOURCE.read_bytes()
        if digest(design) != gray.DESIGN_SHA256:
            raise ValueError("The shared counter RTL differs from the reviewed case identity")
        wrappers = WRAPPERS_PATH.read_bytes()
        if wrappers != gray.WRAPPERS_SOURCE.encode():
            raise ValueError("The reviewed wrapper file differs from the audited text")
        loader = LOADER_PATH.read_bytes()
        workspace = runner.find_workspace(LOADER_PATH)
        job = Path(job).resolve()
        if runner.find_workspace(job / gray.DESIGN) != workspace:
            raise ValueError("Place the job beneath the same shared Jasper workspace")
        job.mkdir(parents=True, exist_ok=False)
        for name, data in zip(JOB_FILES, (design, wrappers, loader)):
            (job / name).write_bytes(data)
        pins = support_pins(workspace, job, mode)
        config = {
            "schema_version": 1, "mode": mode, "job": str(job), "workspace": str(workspace),
            "case": {
                "design": str(DESIGN_SOURCE), "design_sha256": gray.DESIGN_SHA256,
                "wrappers_sha256": gray.WRAPPERS_SHA256, "original_target": gray.ORIGINAL_TARGET,
                "host_target": gray.HOST_ORIGINAL_TARGET,
                "target_mapping": [list(pair) for pair in gray.TARGET_MAPPING],
                "port_mapping": [list(row) for row in gray.PORT_MAPPING],
                "cut_instances": list(gray.CUT_INSTANCES),
                "exported_signals": list(gray.EXPORT_SIGNALS),
            },
            # The requirement-driven lane has no candidate before the cut.
            "candidate": None if candidate is None else asdict(candidate), "limits": LIMITS,
            "engine_jobs": 1, "engine_mode": "auto",
            "process_watchdog_margin_seconds": WATCHDOG_MARGIN,
            "anchor": gray.ANCHOR_RULE, "refused_anchor": gray.RESET_ANCHOR_REFUSED,
            "helper_lane": (
                "The private provider helper lane is the separate M1 mode of run_m1.py. This job "
                "mode never generates, proves or assumes a helper."
                if mode != M1_MODE else
                "This job is an M1 job: its inner provider helper attempt is bounded, recorded "
                "and assumed only inside the provider group while closing the contract."
            ),
            "loader_sha256": digest(loader), "support_pins": pins,
            "environment": gray.environment(digest(json_bytes(pins))),
        }
        (job / "context.json").write_bytes(json_bytes(config))
        return cls(job, recorder=recorder, task_factory=task_factory)

    def verify(self):
        pins = support_pins(self.workspace, self.job, self.config.get("mode"))
        if (
            self.config["job"] != str(self.job) or self.config["workspace"] != str(self.workspace)
            or (self.job / "context.json").read_bytes() != self.config_bytes
            or digest((self.job / gray.DESIGN).read_bytes()) != gray.DESIGN_SHA256
            or (self.job / gray.WRAPPERS).read_bytes() != gray.WRAPPERS_SOURCE.encode()
            or digest((self.job / gray.LOADER).read_bytes()) != self.config["loader_sha256"]
            or pins != self.config["support_pins"]
            or self.config["environment"] != gray.environment(digest(json_bytes(pins)))
        ):
            raise ValueError("The shared Gray proof context changed")

    def pin_pairs(self):
        return tuple(sorted(
            (path, pin["sha256"]) for path, pin in self.config["support_pins"].items()
        ))

    # --- native queries --------------------------------------------------------

    def inspect(self, result, script, script_sha256, context, kind, expect_property):
        """Bind one native outcome to the exact generated query and installed report."""
        errors = list(result.get("artifact_errors", ()))
        record = {
            "query_kind": kind, "target": context.target, "expected_script_sha256": script_sha256,
            "run_dir": result["run_dir"], "run_id": result.get("run_id"),
            "outcome": result["outcome"], "process_timeout": result["outcome"] == "watchdog_timeout",
        }
        events = [event for event in result.get("events", ()) if isinstance(event, dict)]
        properties = [
            event for event in events
            if event.get("event") == "property" and event.get("property") == context.target
            and event.get("query_kind") == kind
        ]
        if result["outcome"] == "completed":
            path = Path(result["run_dir"])
            if type(result.get("returncode")) is not int or result["returncode"] != 0:
                errors.append("Completed native run lacks a zero exit status")
            if result.get("error"):
                errors.append("Runner reported a native error")
            if len(events) != len(result.get("events", ())) or any(
                event.get("event") == "tool_error" for event in events
            ):
                errors.append("Native tool emitted an error or malformed event")
            try:
                manifest = json.loads((path / "manifest.json").read_bytes())
                record["runner_script_sha256"] = manifest["script_sha256"]
                if (
                    manifest["script"] != str(script.resolve(strict=True))
                    or manifest["script_sha256"] != script_sha256
                    or digest(script.read_bytes()) != script_sha256
                ):
                    errors.append("Generated proof script differs from the manifest or final bytes")
            except (OSError, ValueError, TypeError, KeyError):
                errors.append("Missing or invalid native script identity")
            try:
                report = json.loads((path / REPORT).read_bytes())
                version = report["version"]
                if not isinstance(version, str) or not version.strip():
                    raise ValueError("Missing version")
                record["jasper_report_version"] = version
                if self.version is None and not errors:
                    self.version = version
                elif self.version is not None and self.version != version:
                    errors.append("Jasper report version changed across phases")
            except (OSError, ValueError, TypeError, KeyError):
                errors.append("Missing or invalid Jasper version report")
            if expect_property is ORDINARY_PROPERTY and gray.ordinary_property(
                events, context, kind,
            ) is None:
                errors.append(gray.ORDINARY_REQUIRED)
            if expect_property is NO_PROPERTY and properties:
                errors.append("A probe must not record a native property result")
            if expect_property == RAW_PROPERTY and len(properties) != 1:
                # A deliberately non-ordinary query, such as the step query,
                # still has to produce exactly one record of its own kind. No
                # verdict is read from it here or anywhere else.
                errors.append("Expected exactly one native record for this non-ordinary query")
        record["artifact_errors"] = errors
        return errors, record, properties

    def task_metadata(self, name, top, context, kind, budget, watchdog, script_sha256):
        """Build and validate this call's metadata before any native launch.

        The semantics belong to the controller that owns them, so this case
        declares none of them and supplies only information it holds before the
        launch. Without an enabled recorder nothing here runs at all.
        """
        if self.recorder is None or not self.recorder.enabled:
            return None
        if self.task_factory is None:
            raise ValueError("Accounting needs a task metadata factory for this job")
        meta = self.task_factory(
            phase=name, top=top, query_kind=kind, target=context.target,
            budget_seconds=budget, watchdog_seconds=watchdog, script_sha256=script_sha256,
            sequence=self.sequence,
            config=dict(self.config, case_config_sha256=digest(self.config_bytes)),
        )
        if not isinstance(meta, accounting.TaskMeta) or meta.backend != "jasper":
            raise ValueError("A task metadata factory must return a Jasper TaskMeta")
        return meta

    def launch(self, name, top, commands, context, kind, budget,
               expect_property=ORDINARY_PROPERTY):
        self.verify()
        self.sequence += 1
        prefix = f"{self.sequence:02d}-{name}"
        script = self.job / f"{prefix}.tcl"
        body = ("\n".join([
            f"source {runner.tcl_string(self.job / gray.LOADER)}",
            f"gray_setup {runner.tcl_string(top)}",
            *commands,
            f"report -json -file {REPORT}",
        ]) + "\n").encode()
        with script.open("xb") as stream:
            stream.write(body)
        script_sha256 = digest(body)
        watchdog = WATCHDOG_MARGIN + budget
        (self.job / f"{prefix}.json").write_bytes(json_bytes({
            "phase": name, "top": top, "query_kind": kind, "context": asdict(context),
            "script_sha256": script_sha256, "proof_time_limit_seconds": budget,
            "process_watchdog_seconds": watchdog, "engine_jobs": 1, "engine_mode": "auto",
            "commands": list(commands),
        }))
        if digest(script.read_bytes()) != script_sha256:
            raise ValueError("The generated proof script changed before launch")
        # Typed, validated metadata before the launch, or no measurement at all.
        meta = self.task_metadata(name, top, context, kind, budget, watchdog, script_sha256)
        if meta is None:
            result = runner.run(
                script, f"shared-gray-{name}", timeout=watchdog, jobs=1,
                workspace_root=self.workspace,
            )
        else:
            # The same arguments, including the omitted queue timeout: the
            # measured path only wraps this one call and changes nothing in it.
            result, _ = accounting.record_native(
                self.recorder, runner.run, meta,
                script=script, label=f"shared-gray-{name}", timeout=watchdog, jobs=1,
                workspace_root=self.workspace,
            )
        self.verify()
        errors, record, _ = self.inspect(
            result, script, script_sha256, context, kind, expect_property,
        )
        record.update(proof_time_limit_seconds=budget, process_watchdog_seconds=watchdog)
        result = dict(result, artifact_errors=errors)
        evidence = None
        if expect_property is ORDINARY_PROPERTY:
            evidence = gray.native_evidence(result, context, kind)
            record["proof_timeout"] = evidence.raw_reason == "time_limit"
            # The canonical projection of this result travels inside the
            # attestation, so the bytes a later reuse re-reads carry the typed
            # result and the reviewed boundary of this run, not only its name.
            record["proof_summary"] = gray.proof_summary(
                evidence, result.get("events", ()), context,
            )
        # The attestation is the retained, re-readable identity and proof
        # summary of this one native query. Its own digest is reported with the
        # record rather than written inside it, so a later re-check can read the
        # exact bytes back.
        attestation = self.job / f"{prefix}-attestation.json"
        payload = json_bytes(record)
        attestation.write_bytes(payload)
        record = dict(record, attestation_path=str(attestation), attestation_sha256=digest(payload))
        return evidence, result, record

    @staticmethod
    def diagnostic_command(top):
        """Probe-only inventory record, emitted before and after the strict guards."""
        undriven = " ".join(gray.UNDRIVEN_SIGNALS[top])
        return f"gray_diagnostic {runner.tcl_string(top)} {{{undriven}}}"

    def roster_commands(self):
        return [
            f"gray_require_original_roster {runner.tcl_string(gray.HOST_ORIGINAL_TARGET)}",
            "gray_require_tails assume {}",
            "gray_require_tails cover {}",
        ]

    def cut_commands(self, target, kind, budget, transfer, export):
        commands = [
            *self.roster_commands(),
            f"gray_cut {runner.tcl_string(gray.CUT_HOST)} {target}",
        ]
        if transfer is not None:
            name, predicate = gray.support_assumption(transfer)
            commands.append(f"assume -name {name} {{{predicate}}}")
            commands.append(f"gray_require_tails assume {{{name}}}")
        else:
            commands.append("gray_require_tails assume {}")
        commands.append(f"gray_require_original_roster {target}")
        if kind is None:
            return commands
        commands.append(f"civ::prove {target} {kind} -prefer_shortest -time_limit {budget}s")
        if export:
            commands.append(
                f'if {{[get_property_info -list status {target}] eq "cex"}} '
                f'{{ gray_export_witness {target} {WITNESS_STEM} }}'
            )
        return commands

    def cut(self, transfer=None):
        context = gray.cut_context(self.environment)
        conditional = transfer is not None
        kind = gray.CONDITIONAL_KIND if conditional else gray.CUT_KIND
        budget = LIMITS["conditional_seconds"] if conditional else LIMITS["cut_seconds"]
        target = runner.tcl_string(context.target)
        commands = self.cut_commands(target, kind, budget, transfer, export=not conditional)
        evidence, result, record = self.launch(
            "conditional" if conditional else "cut", gray.CUT_HOST, commands, context, kind, budget,
        )
        return (evidence, *self.boundary(result, record, gray.parse_cut_boundary))

    def cover_phase(self, name, context, sequence, kind, budget):
        target = runner.tcl_string(context.target)
        commands = [
            *self.roster_commands(),
            "gray_require_uncut",
            f"cover -name {target} {{{sequence}}}",
            f"gray_require_tails cover {{{context.target}}}",
            "gray_require_tails assume {}",
            f"gray_require_original_roster {runner.tcl_string(gray.HOST_ORIGINAL_TARGET)}",
            f"gray_uncut {runner.tcl_string(gray.CUT_HOST)} {target}",
            f"civ::prove {target} {kind} -time_limit {budget}s",
        ]
        evidence, result, record = self.launch(
            name, gray.CUT_HOST, commands, context, kind, budget,
        )
        return (evidence, *self.boundary(
            result, record, lambda events: gray.parse_uncut_boundary(events, context.target),
        ))

    def anchor_control(self, samples):
        return self.cover_phase(
            "anchor", gray.anchor_context(self.environment, samples), gray.anchor_cover(samples),
            gray.ANCHOR_KIND, LIMITS["anchor_seconds"],
        )

    def replay(self, samples):
        return self.cover_phase(
            "replay", gray.replay_context(self.environment, samples), gray.failure_cover(samples),
            gray.REPLAY_KIND, LIMITS["replay_seconds"],
        )

    def group_commands(self, expression, target, quoted, kind, budget, export=None, support=()):
        """One provider-group property query: create exactly one assertion, prove it.

        `support` is the recorded roster of independently proved provider
        helpers this query may assume. Without it the emitted commands are the
        original standalone sequence, and the inventory guards state the empty
        assumption roster both before and after the assertion is created.
        """
        names = " ".join(name for name, _ in support)
        commands = [
            "gray_require_original_roster {}",
            "gray_require_tails assume {}",
            "gray_require_uncut",
        ]
        # Certified provider helpers are assumed only here, inside the provider
        # group where each was independently proved, and never in the host.
        commands.extend(f"assume -name {name} {{{predicate}}}" for name, predicate in support)
        if support:
            commands.append(f"gray_require_tails assume {{{names}}}")
        commands.extend([
            f"set created [assert -name {quoted} {{{expression}}}]",
            f'if {{$created ne {quoted}}} {{ error "Unexpected native target: $created" }}',
            f"gray_require_tails assert {{{target}}}",
            f"gray_require_tails assume {{{names}}}",
            f"gray_group {runner.tcl_string(gray.GROUP_TOP)} {quoted}",
        ])
        if kind is not None:
            commands.append(f"civ::prove {quoted} {kind} -time_limit {budget}s")
        if export is not None:
            # Only a counterexample status reaches the export, and the export
            # itself refuses anything but one untagged integer trace.
            commands.append(
                f'if {{[get_property_info -list status {quoted}] eq "cex"}} '
                f'{{ gray_save_group_cex {quoted} {export} }}'
            )
        return commands

    def contract_commands(self, candidate, target, quoted, kind, budget, export=False,
                          support=()):
        return self.group_commands(
            candidate.expression, target, quoted, kind, budget,
            GROUP_CEX_STEM if export else None, support,
        )

    def contract(self, candidate, export=False, support=(), name="provider", budget=None):
        target = gray.contract_target(candidate)
        context = gray.group_context(self.environment, target)
        quoted = runner.tcl_string(target)
        budget = LIMITS["provider_seconds"] if budget is None else budget
        commands = self.contract_commands(
            candidate, target, quoted, gray.CONTRACT_KIND, budget, export, support,
        )
        evidence, result, record = self.launch(
            name, gray.GROUP_TOP, commands, context, gray.CONTRACT_KIND, budget,
        )
        assumed = tuple(assumption for assumption, _ in support)
        return (evidence, *self.boundary(
            result, record, lambda events: gray.parse_group_boundary(events, target, assumed),
        ))

    def contract_with_support(self, candidate, support, budget=None, export=True):
        """One conditional contract query that assumes the certified helpers.

        It exports its own counterexample like the standalone query, so a
        conditional refutation can be fed back with its own bound values.
        """
        if not support:
            raise ValueError("A conditional contract query needs at least one proved helper")
        return self.contract(
            candidate, export=export, support=support, name="provider-with-helpers",
            budget=M1_LIMITS["contract_retry_seconds"] if budget is None else budget,
        )

    def recheck_native_run(self, identity):
        """Re-read one retained native attestation and confirm it is still that run.

        This is the narrow server-side boundary a certificate re-check crosses:
        the attestation file must still be there, still hash to the digest
        recorded with the certificate, and still describe the same run id, run
        directory, query kind, target and generated script, with no artifact
        error. It fails closed on a missing, stale, truncated or mismatched
        record. It is not a defence against an adversary who rewrites the
        attestation and the recorded digest together.
        """
        raw = Path(identity["attestation_path"]).read_bytes()
        if digest(raw) != identity["attestation_sha256"]:
            raise ValueError("The retained native attestation no longer matches its digest")
        stored = json.loads(raw.decode("utf-8"))
        if (
            stored.get("run_id") != identity["run_id"]
            or stored.get("run_dir") != identity["run_dir"]
            or stored.get("query_kind") != identity["query_kind"]
            or stored.get("target") != identity["target"]
            or stored.get("expected_script_sha256") != identity["script_sha256"]
            or stored.get("artifact_errors")
        ):
            raise ValueError("The retained native attestation describes a different clean run")
        return stored

    def helper(self, candidate, export=True, budget=None):
        """One independent ordinary proof of a provider helper: no assumptions."""
        target = gray.helper_target(candidate.expression)
        context = gray.group_context(self.environment, target)
        quoted = runner.tcl_string(target)
        budget = M1_LIMITS["helper_seconds"] if budget is None else budget
        commands = self.group_commands(
            candidate.expression, target, quoted, gray.HELPER_KIND, budget,
            HELPER_CEX_STEM if export else None,
        )
        evidence, result, record = self.launch(
            "provider-helper", gray.GROUP_TOP, commands, context, gray.HELPER_KIND, budget,
        )
        return (evidence, *self.boundary(
            result, record, lambda events: gray.parse_group_boundary(events, target),
        ))

    def provider_sst(self, candidate, budget=None):
        """One separate provider step query. It records no verdict about C.

        The contract is created exactly as in its standalone query, the
        inventory is verified the same way, and then the step query runs. No
        typed proof evidence is minted here: the step record is read only to
        find one counterexample to induction.
        """
        target = gray.contract_target(candidate)
        context = gray.group_context(self.environment, target)
        quoted = runner.tcl_string(target)
        budget = M1_LIMITS["sst_seconds"] if budget is None else budget
        commands = [
            *self.group_commands(candidate.expression, target, quoted, None, 0),
            f"gray_group_sst {quoted} {runner.tcl_string(gray.SST_KIND)} {GROUP_CTI_STEM} {budget}",
        ]
        _, result, record = self.launch(
            "provider-sst", gray.GROUP_TOP, commands, context, gray.SST_KIND, budget,
            expect_property=RAW_PROPERTY,
        )
        boundary, result, record = self.boundary(
            result, record, lambda events: gray.parse_group_boundary(events, target),
        )
        return result, boundary, record

    @staticmethod
    def boundary(result, record, parse):
        try:
            return parse(result.get("events", ())), result, record
        except ValueError as error:
            return None, result, dict(record, boundary_error=str(error))

    # --- recorded artifacts ----------------------------------------------------

    def retained_export(self, result, name, expected, stem, *, event, refused, label,
                        mismatch, note):
        """Retain one exported provider trace bound to this exact native query.

        `expected` carries the validated query identity: the property, the one
        trace id the gate chose when there is one, the trace ids that query
        reported and its recorded trace length. An export only becomes a record
        when it names that property, an accepted integer trace id out of that
        query's own list, the expected trace tag and the fixed artifact
        filenames. Anything else is recorded as mismatched metadata and never
        attached to any verdict. The full waveform bytes and their hash stay in
        the job; only a bounded preview reaches a request. These are
        provider-group traces under the same clock and reset as the query and
        are never projected into the cut witness format.
        """
        events = [row for row in result.get("events", ()) if isinstance(row, dict)]
        exported = [row for row in events if row.get("event") == event]
        skipped = [row for row in events if row.get("event") in refused]
        base = {"expected_identity": dict(expected), "note": note}
        if not exported:
            return {
                **base, "availability": "unavailable", "native_records": skipped or None,
                "reason": f"the provider query recorded no {label}",
            }
        if len(exported) != 1:
            return {
                **base, "availability": "mismatched", "native_records": exported,
                "reason": f"{len(exported)} {label}s for one provider query",
            }
        record = exported[0]
        problem = mismatch(record, expected, stem)
        if problem is not None:
            return {**base, "availability": "mismatched", "native_records": [record],
                    "reason": problem}
        path = self.job / f"{name}.vcd"
        run_dir = Path(result["run_dir"])
        try:
            raw = (run_dir / f"{stem}.vcd").read_bytes()
            artifact_length = (run_dir / f"{stem}.length").read_text().strip()
            with path.open("xb") as stream:
                stream.write(raw)
        except OSError as error:
            return {**base, "availability": "export_unreadable", "error": str(error),
                    "native_records": [record]}
        if artifact_length != record["length"]:
            return {
                **base, "availability": "mismatched", "native_records": [record],
                "reason": (
                    f"the retained length artifact {artifact_length!r} differs from the exported "
                    f"record length {record['length']!r}"
                ),
            }
        text = raw.decode("utf-8", errors="replace")
        head = text[:MAX_CEX_PREVIEW]
        tail = text[-MAX_CEX_TAIL:] if len(text) > MAX_CEX_PREVIEW + MAX_CEX_TAIL else ""
        return {
            **base, "availability": "exported", "waveform_path": str(path),
            "waveform_sha256": digest(raw), "waveform_bytes": len(raw),
            "native_trace_id": record["trace_id"], "native_length": record["length"],
            "length_agreement": "equal_to_recorded_query_trace_length"
            if record["length"] == str(expected.get("query_trace_length")) else "not_compared",
            "preview": head, "preview_truncated": len(text) > len(head),
            "preview_tail": tail, "preview_note": GROUP_CEX_PREVIEW_NOTE,
        }

    def group_counterexample(self, result, name, expected, stem=GROUP_CEX_STEM):
        """Retain one initialized provider counterexample of this exact query."""
        return self.retained_export(
            result, name, expected, stem, event="gray_group_cex",
            refused=("gray_group_cex_skipped", "gray_group_cex_error"),
            label="counterexample export", mismatch=self.export_mismatch, note=GROUP_CEX_NOTE,
        )

    def helper_counterexample(self, result, name, expected, stem=HELPER_CEX_STEM):
        """Retain one refuted provider helper's own initialized counterexample."""
        return self.retained_export(
            result, name, expected, stem, event="gray_group_cex",
            refused=("gray_group_cex_skipped", "gray_group_cex_error"),
            label="counterexample export", mismatch=self.export_mismatch, note=HELPER_CEX_NOTE,
        )

    def group_cti(self, result, name, expected, stem=GROUP_CTI_STEM):
        """Retain one SST-tagged step trace of this exact contract query."""
        return self.retained_export(
            result, name, expected, stem, event="gray_group_sst_cti",
            refused=("gray_group_sst_skipped", "gray_group_sst_error"),
            label="step trace export", mismatch=self.cti_mismatch, note=GROUP_CTI_NOTE,
        )

    @staticmethod
    def export_mismatch(record, expected, stem, label="counterexample export", tag="",
                        tag_description="initialized"):
        """Why this export does not belong to the validated query, or None."""
        for field in ("property", "trace_id", "tag", "waveform", "length"):
            if not isinstance(record.get(field), str):
                return f"the {label} has no {field} field"
        if record["property"] != expected["property"]:
            return (
                f"the export names property {record['property']!r} instead of the validated "
                f"{expected['property']!r}"
            )
        if record["waveform"] != f"{stem}.vcd":
            return f"the export names waveform {record['waveform']!r} instead of {stem}.vcd"
        if record["tag"] != tag:
            return f"the exported trace is tagged {record['tag']!r} rather than {tag_description}"
        if not record["trace_id"].isdigit():
            return f"the exported trace id {record['trace_id']!r} is not an integer"
        # A query that reports exactly one trace pins the id the gate validated;
        # a step query may report several, and then only membership is required.
        if expected.get("trace_id") is not None and record["trace_id"] != expected["trace_id"]:
            return (
                f"the exported trace id {record['trace_id']!r} is not the validated "
                f"{expected['trace_id']!r}"
            )
        if record["trace_id"] not in expected["query_trace_ids"]:
            return (
                f"the exported trace id {record['trace_id']!r} is not one of the ids "
                f"{expected['query_trace_ids']} this provider query reported"
            )
        if not record["length"].isdigit() or int(record["length"]) < 1:
            return f"the exported trace length {record['length']!r} is not a positive integer"
        recorded = expected.get("query_trace_length")
        if isinstance(recorded, str) and recorded.isdigit() and record["length"] != recorded:
            # The two commands may define length differently; this lane refuses
            # the metadata instead of attaching a possibly wrong number.
            return (
                f"the exported trace length {record['length']!r} differs from the length "
                f"{recorded!r} this provider query recorded"
            )
        return None

    @staticmethod
    def cti_mismatch(record, expected, stem):
        """Why this step export does not belong to the validated step query, or None."""
        problem = GrayCutCase.export_mismatch(
            record, expected, stem, label="step trace export", tag="SST",
            tag_description="the SST step trace of this query",
        )
        if problem is not None:
            return problem
        if tuple(str(record.get("reported_ids", "")).split()) != tuple(
            expected["query_trace_ids"],
        ):
            return (
                f"the export reports trace ids {record.get('reported_ids')!r} instead of the ids "
                f"{expected['query_trace_ids']} this step query recorded"
            )
        return None

    def witness_samples(self, result):
        """Read the exported counterexample of one cut run, validating as it reads."""
        run_dir = Path(result["run_dir"])
        raw = (run_dir / f"{WITNESS_STEM}.vcd").read_bytes()
        length = int((run_dir / f"{WITNESS_STEM}.length").read_text())
        return gray.read_vector_witness(run_dir / f"{WITNESS_STEM}.vcd", length), length, raw

    def record_prefix(self, name, samples, length, raw_sha256, kind, raw=None):
        projection = gray.witness_projection(samples, length, raw_sha256, kind)
        payload = json_bytes(projection)
        path = self.job / f"{name}-projection.json"
        path.write_bytes(payload)
        entry = {
            "prefix_kind": kind, "trace_length": length, "raw_sha256": raw_sha256,
            "projection_path": str(path), "projection_sha256": digest(payload),
            "cover_target": projection["cover_target"], "cover": projection["cover"],
        }
        if raw is not None:
            raw_path = self.job / f"{name}.vcd"
            raw_path.write_bytes(raw)
            entry["raw_path"] = str(raw_path)
            entry["raw_copy_sha256"] = digest(raw_path.read_bytes())
        return entry

    def finish(self, summary, outcome, reason, **extra):
        summary.update(outcome=outcome, reason=reason, **extra)
        try:
            self.verify()
            summary["proof_setup_intact"] = True
        except (OSError, ValueError) as error:
            summary.update(
                proof_setup_intact=False, outcome="pending", reason="proof_setup_changed",
                setup_error=str(error),
            )
        summary["jasper_report_version"] = self.version
        (self.job / "summary.json").write_bytes(json_bytes(summary))
        return summary

    # --- flows -----------------------------------------------------------------

    def probe(self, with_help=False):
        """Inspect both reviewed boundaries and the recorded clocking without proving."""
        summary = {
            "schema_version": 1, "mode": "probe", "job": str(self.job),
            "case": self.config["case"], "anchor": gray.ANCHOR_RULE,
            "refused_anchor": gray.RESET_ANCHOR_REFUSED, "phases": [],
        }
        target = runner.tcl_string(gray.HOST_ORIGINAL_TARGET)
        help_commands = [f"catch {{help {name}}}" for name in HELP_COMMANDS] if with_help else []
        _, result, record = self.launch(
            "probe-cut", gray.CUT_HOST,
            [*help_commands, self.diagnostic_command(gray.CUT_HOST),
             *self.cut_commands(target, None, 0, None, export=False),
             self.diagnostic_command(gray.CUT_HOST)],
            gray.cut_context(self.environment), "probe", 0, expect_property=False,
        )
        cut_boundary, _, record = self.boundary(result, record, gray.parse_cut_boundary)
        summary["phases"].append({
            "phase": "probe-cut", "record": record,
            "boundary": asdict(cut_boundary) if cut_boundary else None,
            "events": [event for event in result.get("events", ())
                       if isinstance(event, dict) and event.get("event", "").startswith("gray_")],
        })
        candidate = gray.stage_candidate("gray_relation")
        contract_target = gray.contract_target(candidate)
        quoted = runner.tcl_string(contract_target)
        _, group_result, group_record = self.launch(
            "probe-group", gray.GROUP_TOP,
            [self.diagnostic_command(gray.GROUP_TOP),
             *self.contract_commands(candidate, contract_target, quoted, None, 0)],
            gray.group_context(self.environment, contract_target), "probe", 0,
            expect_property=False,
        )
        group, _, group_record = self.boundary(
            group_result, group_record,
            lambda events: gray.parse_group_boundary(events, contract_target),
        )
        summary["phases"].append({
            "phase": "probe-group", "record": group_record,
            "boundary": asdict(group) if group else None,
            "events": [event for event in group_result.get("events", ())
                       if isinstance(event, dict) and event.get("event", "").startswith("gray_")],
        })
        complete = cut_boundary is not None and group is not None and not any(
            phase["record"]["artifact_errors"] for phase in summary["phases"]
        )
        return self.finish(summary, "probed" if complete else "pending",
                           "boundaries_recorded" if complete else "probe_pending",
                           probe_complete=complete)

    def run(self, candidate):
        """Cut, control the anchor, replay exactly, prove C and import only C."""
        summary = {
            "schema_version": 1, "mode": "prove", "job": str(self.job),
            "case": self.config["case"], "candidate": asdict(candidate), "limits": LIMITS,
            "anchor": gray.ANCHOR_RULE, "refused_anchor": gray.RESET_ANCHOR_REFUSED,
            "outcome": "pending", "reason": "not_started", "phases": [],
        }

        def phase(name, evidence, record, **extra):
            entry = {"phase": name, "record": record, **extra}
            if evidence is not None:
                entry["evidence"] = asdict(evidence)
            summary["phases"].append(entry)

        cut_context = gray.cut_context(self.environment)
        cut_evidence, cut_boundary, cut_result, cut_record = self.cut()
        route = gray.cut_classification(cut_evidence, cut_context, gray.CUT_KIND)
        phase("cut", cut_evidence, cut_record, route=route,
              boundary=asdict(cut_boundary) if cut_boundary else None)
        if cut_boundary is None or route == "pending":
            return self.finish(summary, "pending", "native_cut_pending")
        if route == "proved":
            return self.finish(summary, "proved", "unconditional_native_cut")

        try:
            samples, length, raw = self.witness_samples(cut_result)
        except (OSError, ValueError) as error:
            return self.finish(summary, "pending", "invalid_cut_witness", error=str(error))
        summary["witness"] = self.record_prefix(
            "witness", samples, length, digest(raw), gray.FAILURE_PREFIX, raw,
        )

        control = gray.anchor_control_samples()
        summary["anchor_control"] = self.record_prefix(
            "anchor-control", control, len(control), None, gray.ANCHOR_PREFIX_KIND,
        )
        control_context = gray.anchor_context(self.environment, control)
        control_evidence, control_boundary, _, control_record = self.anchor_control(control)
        admitted = gray.anchor_control_admitted(
            control_evidence, control_context, control_boundary, control,
        )
        phase("anchor_control", control_evidence, control_record, admitted=admitted,
              classification=gray.cover_classification(
                  control_evidence, control_context, gray.ANCHOR_KIND),
              boundary=asdict(control_boundary) if control_boundary else None)
        if not admitted:
            # Without a covered reachable control the replay result says nothing
            # about the candidate prefix, so no replay query is issued at all.
            return self.finish(summary, "pending", "anchor_control_pending")

        replay_context = gray.replay_context(self.environment, samples)
        replay_evidence, replay_boundary, _, replay_record = self.replay(samples)
        classification = gray.cover_classification(
            replay_evidence, replay_context, gray.REPLAY_KIND,
        )
        anchored = gray.same_anchor_context(control_boundary, replay_boundary)
        phase("replay", replay_evidence, replay_record, classification=classification,
              same_anchor_context=anchored,
              boundary=asdict(replay_boundary) if replay_boundary else None)
        if not anchored:
            return self.finish(summary, "pending", "replay_anchor_mismatch")
        if classification == "sat":
            return self.finish(summary, "refuted", "exact_connected_replay")
        if classification != "unsat":
            return self.finish(summary, "pending", "connected_replay_pending")

        contract_context = gray.group_context(
            self.environment, gray.contract_target(candidate),
        )
        contract_evidence, group, _, contract_record = self.contract(candidate)
        contract_proved = gray.proved(contract_evidence, contract_context, gray.CONTRACT_KIND)
        phase("provider_contract", contract_evidence, contract_record, proved=contract_proved,
              boundary=asdict(group) if group else None)
        if group is None or not contract_proved:
            return self.finish(summary, "pending", "provider_contract_pending")

        try:
            proof = gray.ContractProof(
                candidate, contract_context, contract_record["run_dir"], contract_evidence, group,
            )
            transfer = gray.transfer_contract(
                proof, cut_boundary, cut_context, design_sha256=gray.DESIGN_SHA256,
                wrappers_sha256=gray.WRAPPERS_SHA256, loader_sha256=self.config["loader_sha256"],
                support_pins=self.pin_pairs(),
            )
        except ValueError as error:
            return self.finish(summary, "pending", "transfer_pending", error=str(error))
        payload = json_bytes(asdict(transfer))
        artifact = self.job / "vector-transfer.json"
        artifact.write_bytes(payload)
        summary["transfer"] = {
            "path": str(artifact), "sha256": digest(payload),
            "host_predicate": transfer.host_predicate,
            "imported_support": gray.support_assumption(transfer)[0],
        }

        conditional_evidence, conditional_boundary, _, conditional_record = self.cut(transfer)
        conditional_route = gray.cut_classification(
            conditional_evidence, cut_context, gray.CONDITIONAL_KIND,
        )
        phase("conditional", conditional_evidence, conditional_record, route=conditional_route,
              boundary=asdict(conditional_boundary) if conditional_boundary else None)
        if (
            conditional_route == "proved" and conditional_boundary == cut_boundary
            and artifact.read_bytes() == payload
        ):
            return self.finish(summary, "proved", "native_cut_with_vector_transfer")
        return self.finish(summary, "pending", "conditional_cut_pending")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    probe = actions.add_parser("probe", help="record both boundaries without any proof")
    probe.add_argument("--with-help", action="store_true", help="log installed command help first")
    prove = actions.add_parser("prove", help="run the bounded cut, replay and transfer chain")
    prove.add_argument("--candidate", choices=tuple(gray.STAGE_TEMPLATES), default="gray_relation")
    prove.add_argument("--candidate-file", type=Path, help="strict offline candidate artifact")
    prove.add_argument("--expect", choices=("proved", "refuted", "pending", "any"),
                       default="proved")
    prove.add_argument("--helper", action="store_true",
                       help="refused here; the provider helper lane is run_m1.py")
    for command in (probe, prove):
        command.add_argument("--job", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "probe":
        case = GrayCutCase.create(args.job, gray.stage_candidate("gray_relation"), "probe")
        summary = case.probe(args.with_help)
    else:
        if args.helper:
            parser.error(
                "This template lane never generates, proves or assumes a private helper; the "
                "bounded provider helper lane is the separate M1 mode of run_m1.py"
            )
        candidate = (
            gray.read_candidate_artifact(args.candidate_file.read_bytes())
            if args.candidate_file else gray.stage_candidate(args.candidate)
        )
        case = GrayCutCase.create(args.job, candidate, "prove")
        summary = case.run(candidate)
    print(json.dumps(summary, indent=2, sort_keys=True))
    if args.action == "probe":
        return 0 if summary.get("probe_complete") else 1
    return 0 if args.expect == "any" or summary["outcome"] == args.expect else 1


if __name__ == "__main__":
    raise SystemExit(main())
