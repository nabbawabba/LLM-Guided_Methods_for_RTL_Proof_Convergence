"""Offline guards for the reviewed native instance cut adapter.

No test launches Jasper. Scripted native results exercise only the adapter's
boundary validation, trace projection, typed transfer and flow routing.
"""

from dataclasses import replace
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from civ.contract_flow import Candidate, Check, ProofLink, Query, Scope, Verdict
from civ.contracts import read_witness
from civ.facts import FactStatus, ProofContext, ProofEvidence
from civ.generation import digest
from civ.native_cut import (
    CLOCK_CONFIG, CUT_RATE, FREE_INPUTS, INPUTS, INSTANCE, NATIVE_SCOPE, OUTPUTS, TASK,
    BoundaryPort, NativeBoundary, NativeCutTransfer,
    normalized_trace, parse_boundary, reviewed_boundary, transfer_native,
)
from civ.structural_transfer import RESET, mint_transfer, sha
from examples.contracts.run_flow import digest as path_digest
from examples.native_cut.run_cut import CONTRACT, NativeBackend, run_cut
from test_contract_flow import RIGHT
from test_structural_transfer import ENV, verified_context


ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = {"m1_native": "sequential-provider-pair", "contracts": "stateless-provider-pair"}
LAST_SAMPLE = {"P_EQ": (b"1c", b"1d", b"1f"), "P_NO_BOTH": (b"1c", b"1d", b"1e")}
SEQUENTIAL_SOURCE = (ROOT / "examples" / "m1_native" / "shared_input.sv").read_bytes()


def port_rows():
    return [
        {
            "event": "native_port", "instance": INSTANCE, "name": name,
            "direction": "input" if name in INPUTS else "output",
            "width": "1", "parent_width": "1",
            "equivalent": f"{name} {INSTANCE}.{name}",
        }
        for name in INPUTS + OUTPUTS
    ]


def boundary_row(**changes):
    row = {
        "event": "native_boundary", "instance": INSTANCE, "module": "provider_pair",
        "task": TASK, "inputs": " ".join(INPUTS), "outputs": " ".join(OUTPUTS),
        "parameters": "", "clock_config": CLOCK_CONFIG, "task_clock": "",
        "fastest_clocks": "clk", "env_stopats": "", "stopats_before": "",
        "stopats_after": INSTANCE, "free_inputs": " ".join(FREE_INPUTS),
        "all_after": " ".join(FREE_INPUTS) + " " + INSTANCE,
    }
    row.update(changes)
    return row


def native_events(**changes):
    return [*port_rows(), boundary_row(**changes)]


def reviewed_native_boundary():
    return parse_boundary(native_events())


def property_event(target, kind, status="cex"):
    return {
        "event": "property", "property": target, "query_kind": kind,
        "status": status, "validity_status": status, "raw_reason": status,
        "sst": "0", "target_bound": "0", "helper": "0",
    }


def native_result(run_dir, target, kind, status="cex", events=None):
    return {
        "outcome": "completed", "run_id": "native-run", "run_dir": str(run_dir),
        "returncode": 0, "sources_changed": False, "artifact_errors": (),
        "retained_slot": None,
        "events": [property_event(target, kind, status), *(native_events() if events is None else events)],
    }


def scripted_evidence(context, kind, status):
    return ProofEvidence.from_run(
        native_result("run", context.target, kind, status), context, query_kind=kind,
    )


def connected_vcd(target="P_EQ", root=b"connected", nested=True):
    """A minimal Jasper-shaped connected-hierarchy trace with two samples."""
    lines = [
        b"$date Tue Nov 17 2026 $end", b"$version jasper-stub $end", b"$timescale 1ns $end",
        b"$scope module " + root + b" $end",
        b"$var wire 1 a clk $end", b"$var wire 1 b rst $end", b"$var wire 1 c tag $end",
        b"$var wire 1 d left $end", b"$var wire 1 e right $end", b"$var wire 1 f history $end",
    ]
    if nested:
        lines += [b"$scope module retained $end", b"$var wire 1 g left $end", b"$upscope $end"]
    lines += [
        b"$upscope $end", b"$enddefinitions $end",
        b"#0", b"0a", b"0b", b"0c", b"0d", b"0e", b"0f",
        b"#1", b"1a",
        b"#2", b"0a", *LAST_SAMPLE[target],
        b"#3", b"1a",
        b"#4", b"0a",
    ]
    return b"\n".join(lines) + b"\n"


def native_context(source, goal="P_EQ", **changes):
    context = ProofContext(
        "sha256:" + sha(source) + ":connected", ENV, RESET, NATIVE_SCOPE,
        "connected.check_targets." + goal,
    )
    return replace(context, **changes) if changes else context


def minted(directory="m1_native", goal="P_EQ", source_name="shared_input.sv"):
    source, loader, provider, consumer = verified_context(directory, goal, source_name)
    certificate = mint_transfer(
        template=TEMPLATES[directory], source=source, loader=loader,
        query=Query(Scope.PROVIDER, goal, RIGHT),
        proof=Check(Verdict.PROVED, "provider-run", provider), consumer=consumer,
    )
    return certificate, native_context(source, goal)


class BoundaryParsingTests(unittest.TestCase):
    def test_reviewed_metadata_yields_the_single_audited_instance_cut(self):
        boundary = parse_boundary([{"event": "property"}, *reversed(native_events())])
        self.assertEqual(boundary.instance, INSTANCE)
        self.assertEqual(boundary.task, TASK)
        self.assertEqual(boundary.cut_stopats, (INSTANCE,))
        self.assertEqual(boundary.clock_configuration, CLOCK_CONFIG)
        self.assertEqual(boundary.cut_rate, CUT_RATE)
        self.assertEqual(boundary.original_free_inputs, FREE_INPUTS)
        self.assertEqual(tuple(port.name for port in boundary.ports), INPUTS + OUTPUTS)
        self.assertEqual([port.width for port in boundary.ports], [1] * 5)
        self.assertTrue(reviewed_boundary(boundary))

    def test_only_the_reviewed_instance_may_be_cut(self):
        with self.assertRaises(ValueError):
            parse_boundary(native_events(), instance="retained")

    def test_missing_or_repeated_boundary_record_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_boundary(port_rows())
        with self.assertRaises(ValueError):
            parse_boundary([*port_rows(), boundary_row(), boundary_row()])

    def test_unreviewed_task_clock_parameter_or_extra_cut_is_rejected(self):
        for field, value in (
            ("instance", "retained"),
            ("module", "other_pair"),
            ("task", "another_task"),
            ("parameters", "W"),
            ("clock_config", CLOCK_CONFIG.replace("clk clk 1 1", "clk clk 2 1")),
            ("task_clock", "clk clk 1 1"),
            ("fastest_clocks", "other_clk"),
            ("env_stopats", "shared"),
            ("stopats_before", INSTANCE),
            ("stopats_after", INSTANCE + " retained"),
            ("stopats_after", ""),
        ):
            with self.subTest(field=field, value=value):
                with self.assertRaises(ValueError):
                    parse_boundary(native_events(**{field: value}))
        for field in boundary_row():
            if field == "event":
                continue
            with self.subTest(missing=field):
                row = boundary_row()
                row.pop(field)
                with self.assertRaises(ValueError):
                    parse_boundary([*port_rows(), row])

    def test_changed_port_or_free_input_roster_is_rejected(self):
        for field, value in (
            ("inputs", "clk rst shared extra"),
            ("inputs", "clk rst"),
            ("outputs", "left right history"),
            ("outputs", "left"),
            ("free_inputs", "clk rst shared"),
            ("free_inputs", "clk rst shared tag extra"),
            ("all_after", " ".join(FREE_INPUTS)),
            ("all_after", " ".join(FREE_INPUTS) + " " + INSTANCE + " retained"),
        ):
            with self.subTest(field=field, value=value):
                with self.assertRaises(ValueError):
                    parse_boundary(native_events(**{field: value}))

    def test_port_metadata_must_match_the_reviewed_scalar_boundary(self):
        for name, field, value in (
            ("left", "width", "2"),
            ("left", "parent_width", "2"),
            ("shared", "width", "24"),
            ("left", "direction", "input"),
            ("clk", "direction", "output"),
            ("left", "instance", "retained"),
            ("left", "equivalent", "left"),
            ("left", "equivalent", f"{INSTANCE}.left"),
            ("shared", "equivalent", f"{INSTANCE}.shared"),
            ("left", "equivalent", f"left {INSTANCE}.left clk"),
            ("right", "equivalent", f"right {INSTANCE}.right rst"),
            ("left", "name", "history"),
        ):
            with self.subTest(name=name, field=field, value=value):
                rows = [dict(row) for row in port_rows()]
                for row in rows:
                    if row["name"] == name:
                        row[field] = value
                with self.assertRaises(ValueError):
                    parse_boundary([*rows, boundary_row()])

    def test_duplicate_or_hidden_extra_boundary_signal_is_rejected(self):
        rows = port_rows()
        with self.assertRaises(ValueError):
            parse_boundary([*rows, rows[0], boundary_row()])
        hidden = {
            "event": "native_port", "instance": INSTANCE, "name": "q_high",
            "direction": "output", "width": "1", "parent_width": "1",
            "equivalent": f"q_high {INSTANCE}.q_high",
        }
        with self.assertRaises(ValueError):
            parse_boundary([*rows, hidden, boundary_row()])


class TraceProjectionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def written(self, data, name="trace.vcd"):
        path = self.root / name
        path.write_bytes(data)
        return path

    def test_raw_connected_trace_is_unreadable_and_the_derivative_reads_exactly(self):
        raw = connected_vcd()
        with self.assertRaises(ValueError):
            read_witness(self.written(raw), "P_EQ", 2)
        projected = normalized_trace(raw)
        samples = read_witness(self.written(projected, "projected.vcd"), "P_EQ", 2)
        self.assertEqual([sample.tag for sample in samples], [0, 1])
        self.assertEqual(
            [(sample.left, sample.right, sample.history) for sample in samples],
            [(0, 0, 0), (1, 0, 1)],
        )
        self.assertTrue(samples[-1].fails("P_EQ"))
        self.assertNotEqual(digest(raw), digest(projected))

    def test_projection_retargets_only_the_connected_root_line(self):
        raw = connected_vcd()
        projected = normalized_trace(raw)
        before = raw.splitlines()
        after = projected.splitlines()
        self.assertEqual(len(before), len(after))
        changed = [(old, new) for old, new in zip(before, after) if old != new]
        self.assertEqual(changed, [(b"$scope module connected $end", b"$scope module local_cut $end")])
        self.assertIn(b"$scope module retained $end", projected)

    def test_unexpected_trace_roots_are_refused(self):
        for raw in (
            b"$date only $end\n",
            connected_vcd(root=b"provider_pair"),
            connected_vcd(root=b"local_cut"),
            connected_vcd() + connected_vcd(),
            connected_vcd().replace(
                b"$scope module retained $end", b"$scope module local_cut $end", 1,
            ),
        ):
            with self.subTest(raw=raw[:64]):
                with self.assertRaises(ValueError):
                    normalized_trace(raw)

    def test_partial_or_mislabeled_sample_counts_stay_pending(self):
        projected = self.written(normalized_trace(connected_vcd()), "projected.vcd")
        for target, length in (("P_EQ", 1), ("P_EQ", 3), ("P_NO_BOTH", 2)):
            with self.subTest(target=target, length=length):
                with self.assertRaises(ValueError):
                    read_witness(projected, target, length)
        truncated = normalized_trace(connected_vcd()).split(b"$enddefinitions $end")[0]
        with self.assertRaises(ValueError):
            read_witness(self.written(truncated, "truncated.vcd"), "P_EQ", 2)


class NativeTransferTests(unittest.TestCase):
    def test_reviewed_provider_projection_binds_the_connected_target(self):
        for directory in TEMPLATES:
            with self.subTest(directory=directory):
                certificate, context = minted(directory)
                boundary = reviewed_native_boundary()
                transfer = transfer_native(certificate, boundary, context)
                self.assertIsInstance(transfer, NativeCutTransfer)
                self.assertEqual(transfer.kind, "native_cut_structural_transfer")
                self.assertIs(transfer.provider_projection, certificate)
                self.assertEqual(transfer.native_context, context)
                self.assertEqual(transfer.boundary, boundary)
                self.assertEqual(len(transfer.structural_rules), 4)
                self.assertEqual(transfer.provider_projection.contract.candidate, CONTRACT)

    def test_native_context_must_be_the_same_source_environment_and_target(self):
        certificate, context = minted()
        boundary = reviewed_native_boundary()
        for changes in (
            {"environment": ENV + ":extra-assume"},
            {"reset": "another-reset"},
            {"model": "sha256:" + "0" * 64 + ":connected"},
            {"model": "sha256:" + sha(SEQUENTIAL_SOURCE) + ":local_cut"},
            {"scope": "altered_native_stopat:" + INSTANCE},
            {"target": "connected.other_checker.P_EQ"},
            {"target": "local_cut.check_targets.P_EQ"},
            {"target": "connected.check_targets.P_NO_BOTH"},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    transfer_native(certificate, boundary, replace(context, **changes))
        with self.assertRaises(ValueError):
            transfer_native(certificate, boundary, "connected.check_targets.P_EQ")

    def test_goal_specific_cut_cannot_import_another_target_projection(self):
        certificate, _ = minted(goal="P_NO_BOTH")
        with self.assertRaises(ValueError):
            transfer_native(certificate, reviewed_native_boundary(), minted()[1])

    def test_unpinned_template_source_loader_or_kind_is_refused(self):
        certificate, context = minted()
        boundary = reviewed_native_boundary()
        for broken in (
            replace(certificate, template="gray-counter-provider-pair"),
            replace(certificate, template="unreviewed-pair"),
            replace(certificate, kind="global_reproof"),
            replace(certificate, loader_sha256="0" * 64),
            replace(certificate, contract=replace(certificate.contract, run="")),
            replace(certificate, private_helpers=(
                ProofLink(Candidate("!q_high"), "helper-run", certificate.contract.context),
            )),
            None,
            "structural_transfer",
        ):
            with self.subTest(broken=broken):
                with self.assertRaises(ValueError):
                    transfer_native(broken, boundary, context)
        tampered = replace(certificate, source_sha256="0" * 64)
        with self.assertRaises(ValueError):
            transfer_native(tampered, boundary, replace(context, model="sha256:" + "0" * 64 + ":connected"))

    def test_gray_stress_fixture_is_outside_the_native_cut_scope(self):
        source, loader, provider, consumer = verified_context(
            "m1_native", "P_EQ", "gray_shared_input.sv",
        )
        certificate = mint_transfer(
            template="gray-counter-provider-pair", source=source, loader=loader,
            query=Query(Scope.PROVIDER, "P_EQ", RIGHT),
            proof=Check(Verdict.PROVED, "provider-run", provider), consumer=consumer,
        )
        self.assertIsNotNone(certificate)
        with self.assertRaises(ValueError):
            transfer_native(certificate, reviewed_native_boundary(), native_context(source))

    def test_unverified_boundary_object_cannot_be_certified(self):
        certificate, context = minted()
        boundary = reviewed_native_boundary()
        ports = boundary.ports
        flipped = replace(ports[3], direction="input")
        wide = replace(ports[3], width=2)
        aliased = replace(ports[4], equivalent_nets=ports[4].equivalent_nets + ("clk",))
        for broken in (
            None, "original_providers",
            replace(boundary, instance="retained"),
            replace(boundary, task="another_task"),
            replace(boundary, clock_configuration=CLOCK_CONFIG + " extra"),
            replace(boundary, cut_rate="unreviewed rate"),
            replace(boundary, cut_stopats=(INSTANCE, "retained")),
            replace(boundary, cut_stopats=()),
            replace(boundary, original_free_inputs=INPUTS),
            replace(boundary, ports=ports[:-1]),
            replace(boundary, ports=ports + (ports[-1],)),
            replace(boundary, ports=(ports[3], *ports[:3], ports[4])),
            replace(boundary, ports=list(ports)),
            replace(boundary, ports=(*ports[:3], flipped, ports[4])),
            replace(boundary, ports=(*ports[:3], wide, ports[4])),
            replace(boundary, ports=(*ports[:4], aliased)),
            replace(boundary, ports=(*ports[:4], BoundaryPort("right", "output", 1, ("right",)))),
            NativeBoundary(
                INSTANCE, TASK, ("left", "right"), CLOCK_CONFIG, CUT_RATE, FREE_INPUTS, (INSTANCE,),
            ),
        ):
            with self.subTest(broken=broken):
                self.assertFalse(reviewed_boundary(broken))
                with self.assertRaises(ValueError):
                    transfer_native(certificate, broken, context)


class AdapterQueryTests(unittest.TestCase):
    """Exercise the real adapter query builder with a stubbed native launch."""

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.backend = self.adapter()
        self.captured = []

    def adapter(self, directory="m1_native"):
        output = self.root / "output"
        output.mkdir(exist_ok=True)
        for name in ("shared_input.sv", "fixture.tcl"):
            shutil.copyfile(ROOT / "examples" / directory / name, output / name)
        backend = object.__new__(NativeBackend)
        backend.output = output
        backend.environment = ENV
        backend.transfer_template = TEMPLATES[directory]
        backend.snapshots = {output / name: path_digest(output / name)
                             for name in ("shared_input.sv", "fixture.tcl")}
        backend.setup = {}
        backend.sequence = 0
        backend.jasper_version = None
        backend.version_mismatch = False
        return backend

    def stub_launch(self, status="cex", events=None):
        def launch(top, commands, query, context):
            run = self.root / f"run-{len(self.captured)}"
            run.mkdir()
            self.captured.append({"top": top, "commands": commands, "query": query,
                                  "context": context, "run": run})
            return native_result(run, context.target, self.kind(commands), status, events)
        return launch

    @staticmethod
    def kind(commands):
        prove = [line for line in commands if line.startswith("civ::prove ")]
        return prove[0].split()[2]

    def certified(self, goal="P_EQ"):
        provider = Check(
            Verdict.PROVED, "provider-run",
            self.backend.expected_context(Query(Scope.PROVIDER, goal, CONTRACT)),
        )
        return self.backend.projection(
            goal, provider, reviewed_native_boundary(), self.backend.context_for_cut(goal),
        )

    def test_cut_context_is_the_connected_original_target(self):
        context = self.backend.context_for_cut("P_EQ")
        expected = native_context((self.backend.output / "shared_input.sv").read_bytes())
        self.assertEqual(context, expected)
        self.assertEqual(context.scope, NATIVE_SCOPE)
        self.assertEqual(
            context.environment,
            self.backend.expected_context(Query(Scope.CONSUMER, "P_EQ")).environment,
        )

    def test_unconditional_cut_adds_no_assumption_and_exports_the_witness(self):
        self.backend.launch = self.stub_launch()
        evidence, boundary, run = self.backend.cut("P_EQ")
        commands = self.captured[0]["commands"]
        self.assertEqual(self.captured[0]["top"], "connected")
        self.assertEqual(commands[0], "native_cut_boundary")
        self.assertEqual([line for line in commands if line.startswith("assume ")], [])
        self.assertIn("[lsort {}]", "\n".join(commands))
        self.assertIn(
            "civ::prove connected.check_targets.P_EQ initialized_native_cut "
            "-prefer_shortest -time_limit 5s", commands,
        )
        self.assertIn("contract_export_witness connected.check_targets.P_EQ native-cut",
                      "\n".join(commands))
        self.assertIs(evidence.verdict(), FactStatus.REJECTED)
        self.assertEqual(boundary, reviewed_native_boundary())
        self.assertEqual(run, self.captured[0]["run"])

    def test_conditional_cut_assumes_exactly_the_certified_guard_after_the_cut(self):
        certificate = self.certified()
        self.backend.launch = self.stub_launch(status="proven")
        evidence, boundary, _ = self.backend.cut("P_EQ", certificate)
        commands = self.captured[-1]["commands"]
        self.assertEqual(commands[0], "native_cut_boundary")
        self.assertEqual(commands[1], "assume -name SUPPORT_0 {rst || (left == right)}")
        self.assertIn("[lsort {SUPPORT_0}]", "\n".join(commands))
        self.assertIn(
            "civ::prove connected.check_targets.P_EQ initialized_native_cut_conditional "
            "-prefer_shortest -time_limit 5s", commands,
        )
        self.assertNotIn("contract_export_witness", "\n".join(commands))
        self.assertIs(evidence.verdict(), FactStatus.CONDITIONAL)
        self.assertEqual(boundary, certificate.boundary)

    def test_conditional_cut_requires_the_matching_certificate_and_boundary(self):
        certificate = self.certified()
        link = replace(certificate.provider_projection.contract, candidate=Candidate("!right"))
        for broken in (
            certificate.provider_projection,
            replace(certificate, native_context=self.backend.context_for_cut("P_NO_BOTH")),
            replace(certificate, provider_projection=replace(
                certificate.provider_projection, contract=link)),
        ):
            with self.subTest(broken=type(broken).__name__):
                self.backend.launch = self.stub_launch(status="proven")
                with self.assertRaises(ValueError):
                    self.backend.cut("P_EQ", broken)
        self.backend.launch = self.stub_launch(
            status="proven", events=native_events(stopats_after=INSTANCE + " retained"),
        )
        evidence, boundary, _ = self.backend.cut("P_EQ", certificate)
        self.assertIs(evidence.verdict(), FactStatus.CONDITIONAL)
        self.assertIsNone(boundary)

    def test_projection_refuses_other_goals_contexts_or_changed_sources(self):
        provider = Check(
            Verdict.PROVED, "provider-run",
            self.backend.expected_context(Query(Scope.PROVIDER, "P_EQ", CONTRACT)),
        )
        boundary = reviewed_native_boundary()
        with self.assertRaises(ValueError):
            self.backend.projection("P_EQ", provider, boundary,
                                    self.backend.context_for_cut("P_NO_BOTH"))
        with self.assertRaises(ValueError):
            self.backend.projection(
                "P_EQ", replace(provider, verdict=Verdict.PENDING), boundary,
                self.backend.context_for_cut("P_EQ"),
            )
        with self.assertRaises(ValueError):
            self.backend.projection(
                "P_EQ", replace(provider, context=replace(provider.context, environment="other")),
                boundary, self.backend.context_for_cut("P_EQ"),
            )
        source = self.backend.output / "shared_input.sv"
        source.write_bytes(source.read_bytes() + b"\n// edited after the snapshot\n")
        self.assertFalse(self.backend.inputs_intact())
        with self.assertRaises(ValueError):
            self.backend.projection("P_EQ", provider, boundary,
                                    self.backend.context_for_cut("P_EQ"))


class StubNativeBackend:
    """Scripted cut/replay/provider results for flow routing only."""

    def __init__(self, root, goal="P_EQ", **script):
        self.root = root
        self.goal = goal
        self.output = root / "output"
        self.output.mkdir()
        self.script = {
            "initial": "cex", "conditional": "proven", "replay": Verdict.UNSAT,
            "provider": Verdict.PROVED, "boundary": True, "conditional_boundary": True,
            "intact": True, "trace": "valid", "native": None,
        }
        self.script.update(script)
        self.calls = []
        self.runs = 0
        source, loader, provider, consumer = verified_context("m1_native", goal)
        self.source, self.loader = source, loader
        self.provider_context, self.consumer_context = provider, consumer
        self.native = self.script["native"] or native_context(source, goal)

    def cut(self, goal, certificate=None):
        conditional = certificate is not None
        self.calls.append(("conditional_cut" if conditional else "cut", certificate))
        self.runs += 1
        run = self.root / f"cut-{self.runs}"
        run.mkdir()
        if not conditional and self.script["trace"] != "missing":
            root = b"local_cut" if self.script["trace"] == "wrong_root" else b"connected"
            (run / "native-cut.vcd").write_bytes(connected_vcd(self.goal, root=root))
            (run / "native-cut.length").write_text("2\n")
        boundary = reviewed_native_boundary() if self.script["boundary"] else None
        if conditional and not self.script["conditional_boundary"]:
            boundary = None
        kind = "initialized_native_cut_conditional" if conditional else "initialized_native_cut"
        status = self.script["conditional" if conditional else "initial"]
        return scripted_evidence(self.native, kind, status), boundary, run

    def replay(self, query, witness):
        self.calls.append(("replay", witness))
        return Check(self.script["replay"], "replay-run",
                     replace(self.consumer_context, target="CONNECTED_REPLAY"))

    def check(self, query):
        self.calls.append(("provider", query))
        return Check(self.script["provider"], "provider-run", self.provider_context)

    def projection(self, goal, provider, boundary, context):
        self.calls.append(("projection", context))
        structural = mint_transfer(
            template="sequential-provider-pair", source=self.source, loader=self.loader,
            query=Query(Scope.PROVIDER, goal, CONTRACT), proof=provider,
            consumer=self.consumer_context,
        )
        return transfer_native(structural, boundary, context)

    def inputs_intact(self):
        return self.script["intact"]


class CutFlowTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cases = 0

    def run_flow(self, goal="P_EQ", **script):
        self.cases += 1
        root = self.root / f"case-{self.cases}"
        root.mkdir()
        backend = StubNativeBackend(root, goal, **script)
        return backend, run_cut(backend, goal)

    def actions(self, backend):
        return [action for action, _ in backend.calls]

    def test_covered_connected_replay_refutes_the_original_target(self):
        backend, summary = self.run_flow("P_NO_BOTH", replay=Verdict.SAT)
        self.assertEqual((summary["outcome"], summary["reason"]),
                         ("refuted", "exact_connected_replay"))
        self.assertEqual(self.actions(backend), ["cut", "replay"])
        witness = summary["witness"]
        self.assertNotEqual(witness["raw_sha256"], witness["projection"]["sha256"])
        self.assertEqual(witness["projection"]["length"], 2)
        self.assertEqual(len(witness["samples"]), 2)
        raw = Path(witness["raw_path"]).read_bytes()
        self.assertEqual(digest(raw), witness["raw_sha256"])
        self.assertEqual(
            digest(Path(witness["projection"]["artifact"]).read_bytes()),
            witness["projection"]["sha256"],
        )
        self.assertEqual(normalized_trace(raw), Path(witness["projection"]["artifact"]).read_bytes())

    def test_inconclusive_replay_never_starts_a_contract_search(self):
        backend, summary = self.run_flow(replay=Verdict.PENDING)
        self.assertEqual((summary["outcome"], summary["reason"]),
                         ("pending", "connected_replay_pending"))
        self.assertEqual(self.actions(backend), ["cut", "replay"])

    def test_unsat_replay_proves_the_original_target_through_the_transfer(self):
        backend, summary = self.run_flow()
        self.assertEqual((summary["outcome"], summary["reason"]),
                         ("proved", "native_cut_with_structural_transfer"))
        self.assertEqual(self.actions(backend),
                         ["cut", "replay", "provider", "projection", "conditional_cut"])
        certificate = backend.calls[-1][1]
        self.assertIsInstance(certificate, NativeCutTransfer)
        self.assertEqual(certificate.provider_projection.template, "sequential-provider-pair")
        self.assertEqual(certificate.provider_projection.private_helpers, ())
        self.assertEqual(certificate.native_context, backend.native)
        artifact = Path(summary["transfer"])
        self.assertEqual(path_digest(artifact), summary["required_transfer_sha256"])
        self.assertEqual(summary["boundary"]["instance"], INSTANCE)

    def test_pending_provider_contract_leaves_the_target_pending(self):
        backend, summary = self.run_flow(provider=Verdict.PENDING)
        self.assertEqual((summary["outcome"], summary["reason"]), ("pending", "provider_pending"))
        self.assertEqual(self.actions(backend), ["cut", "replay", "provider"])

    def test_uncertified_projection_is_reported_instead_of_raising(self):
        backend, summary = self.run_flow(
            native=native_context(SEQUENTIAL_SOURCE, scope="altered_stopat"),
        )
        self.assertEqual((summary["outcome"], summary["reason"]), ("pending", "transfer_pending"))
        self.assertIn("do not bind", summary["error"])
        self.assertEqual(self.actions(backend), ["cut", "replay", "provider", "projection"])

    def test_conditional_cut_must_keep_the_boundary_verdict_and_setup(self):
        for script, reason in (
            ({"conditional": "undetermined"}, "conditional_cut_pending"),
            ({"conditional": "cex"}, "conditional_cut_pending"),
            ({"conditional_boundary": False}, "conditional_cut_pending"),
            ({"intact": False}, "conditional_cut_pending"),
        ):
            with self.subTest(script=script):
                _, summary = self.run_flow(**script)
                self.assertEqual((summary["outcome"], summary["reason"]), ("pending", reason))

    def test_unconditional_cut_proof_requires_a_verified_boundary_and_setup(self):
        _, summary = self.run_flow(initial="proven")
        self.assertEqual((summary["outcome"], summary["reason"]),
                         ("proved", "unconditional_native_cut"))
        for script in ({"initial": "proven", "boundary": False},
                       {"initial": "proven", "intact": False},
                       {"initial": "undetermined"},
                       {"initial": "cex", "boundary": False}):
            with self.subTest(script=script):
                backend, summary = self.run_flow(**script)
                self.assertEqual((summary["outcome"], summary["reason"]),
                                 ("pending", "native_cut_pending"))
                self.assertEqual(self.actions(backend), ["cut"])

    def test_unusable_cut_witness_stays_pending_without_replay(self):
        for trace in ("missing", "wrong_root"):
            with self.subTest(trace=trace):
                backend, summary = self.run_flow(trace=trace)
                self.assertEqual((summary["outcome"], summary["reason"]),
                                 ("pending", "invalid_cut_witness"))
                self.assertEqual(self.actions(backend), ["cut"])
                self.assertIn("error", summary)


if __name__ == "__main__":
    unittest.main()
