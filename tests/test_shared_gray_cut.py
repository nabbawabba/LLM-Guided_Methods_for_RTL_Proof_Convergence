"""Offline guards for the shared Gray vector cut, anchored replay and transfer.

No test launches Jasper. Scripted native records exercise the pinned case
identity, the candidate vocabulary, witness sampling and time anchoring, the
mandatory positive replay feasibility control, the typed transfer and the
routing of SAT, UNSAT, bounded and pending outcomes.
"""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from civ import shared_gray_cut as gray
from civ.facts import Dependency, FactRef, FactStatus
from civ.generation import digest, json_bytes
from civ.m2_counter import P as COUNTER_TARGET
from examples.shared_gray import run_cut


ROOT = Path(__file__).resolve().parent.parent
DESIGN = ROOT / "examples" / "m2_counter" / "design.sv"
WRAPPERS = ROOT / "examples" / "shared_gray" / "wrappers.sv"
LOADER = ROOT / "examples" / "shared_gray" / "native.tcl"
ENV = gray.environment("5" * 64)
PINS = (("/workspace/cadencerc", "7" * 64),)
LOADER_SHA = "9" * 64
IDS = {
    "clk": "ck", "rst": "rs", "step": "sp", "first_sample": "fs", "bad": "bd",
    "binary_count": "bc", "gray_count": "gc", "shadow_count": "sc",
}
SCALARS = ("rst", "step", "first_sample", "bad")
VECTORS = ("binary_count", "gray_count", "shadow_count")


def failure_samples():
    """A short spurious cut witness: free counts reach the guarded failure state."""
    return (
        gray.VectorSample(1, 0, 1, 0x000000, gray.GRAY_FAILURE, 0x000000, 0),
        gray.VectorSample(0, 0, 0, 0x000001, 0x000001, 0x000001, 1),
    )


def native_result(context, kind, status="proven", event=None, run="native-run", **overrides):
    """One scripted native result whose run directory basename is its run id."""
    record = {
        "event": "property", "property": context.target, "query_kind": kind,
        "status": status, "validity_status": status, "raw_reason": status,
        "sst": "0", "target_bound": "0", "helper": "0",
    }
    record.update(event or {})
    result = {
        "outcome": "completed", "run_id": run, "run_dir": f"/runs/{run}",
        "returncode": 0, "sources_changed": False, "artifact_errors": (),
        "retained_slot": None, "events": [record],
    }
    result.update(overrides)
    return result


def evidence(context, kind, status="proven", event=None, run="native-run", **overrides):
    """Mint evidence exactly as the adapter does, through its own admission gate."""
    return gray.native_evidence(
        native_result(context, kind, status, event, run, **overrides), context, kind,
    )


def tcl_commands(text):
    """The loader's executable lines, with comments and blank lines removed."""
    return [
        line.strip() for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


MISSING = object()


def port_rows(spec, overrides=None):
    rows = []
    for instance, module, net in spec:
        row = {
            "event": "gray_port", "instance": instance, "module": module, "name": "count",
            "direction": "output", "width": "24", "parent_net": net, "parent_width": "24",
            "equivalent": f"{net} {instance}.count", "inputs": "clk rst step",
            "outputs": "count", "parameters": "",
        }
        row.update((overrides or {}).get(instance, {}))
        rows.append(row)
    return rows


def host_row(**changes):
    row = {
        "event": "gray_host", "top": gray.CUT_HOST, "dut_instance": "dut",
        "dut_module": "m2_connected", "dut_inputs": "clk rst step", "dut_outputs": "",
        "observer_instance": "anchor", "observer_module": "m2_first_sample",
        "observer_inputs": "clk rst", "observer_outputs": "first_sample",
        "observer_net": "first_sample", "observer_width": "1",
        "observer_equivalent": "anchor.first_sample first_sample",
        "dut_clk_equivalent": "clk dut.clk", "dut_rst_equivalent": "dut.rst rst",
        "dut_step_equivalent": "dut.step step",
    }
    row.update(changes)
    return row


CLOCK_CONFIG = gray.CLOCK_CONFIG_PREFIX + "{{clk clk 1 1}} none false clock_declared true"
# The inventories the installed tool actually reported: the pre-cut and group
# rosters in the first probe, the post-cut roster in the proof run.
HOST_PRECUT_ALL = "clk dut.c.bit_index rst step"
HOST_POSTCUT_ALL = "clk dut.b dut.c dut.c.bit_index rst step"
GROUP_ALL = "c.bit_index clk rst step"


def shared_context(target, top=None):
    """The reviewed context fields only; callers apply their overrides last."""
    return {
        "top": top or gray.CUT_HOST, "target": target, "clock_config": CLOCK_CONFIG,
        "task_clock": "", "fastest_clocks": "clk",
        "assert_roster": gray.HOST_ORIGINAL_TARGET,
    }


def inventory_fields(all_stopats, cuts=""):
    """The four documented stopat inventories as the loader records them."""
    return {
        "stopats": cuts, "stopats_user": cuts, "env_stopats": "", "all_stopats": all_stopats,
    }


def cut_events(target=None, *, host=None, ports=None, precut=None, boundary=None):
    """Build the reviewed records, applying every override last so none is reset."""
    target = target or gray.HOST_ORIGINAL_TARGET
    before = {
        "event": "gray_precut", **shared_context(target), **inventory_fields(HOST_PRECUT_ALL),
    }
    before.update(precut or {})
    cuts = " ".join(gray.CUT_INSTANCES)
    after = {
        "event": "gray_boundary", **shared_context(target),
        **inventory_fields(HOST_POSTCUT_ALL, cuts),
    }
    after.update(boundary or {})
    return [host_row(**(host or {})), *port_rows(gray.CUT_PORTS, ports), before, after]


def uncut_events(target, *, host=None, **changes):
    row = {
        "event": "gray_uncut", **shared_context(target), **inventory_fields(HOST_PRECUT_ALL),
        "cover_tails": target, "assume_tails": "",
    }
    row.update(changes)
    return [host_row(**(host or {})), row]


def group_events(target, *, ports=None, **changes):
    row = {
        "event": "gray_group", **shared_context(target, gray.GROUP_TOP),
        **inventory_fields(GROUP_ALL), "assert_roster": f"<embedded>::{target}",
        "assert_tails": target, "assume_tails": "",
    }
    row.update(changes)
    return [*port_rows(gray.GROUP_PORTS, ports), row]


def host_vcd(samples, *, blasted=False, top=gray.CUT_HOST, flatten=False, widths=None, drop=()):
    """Build a Jasper-shaped host trace for the reviewed sampled roster."""
    widths = widths or {}
    header = ["$date stub $end", "$version jasper-stub $end", "$timescale 1ns $end",
              f"$scope module {top} $end"]
    for name in ("clk",) + SCALARS:
        if name in drop:
            continue
        header.append(f"$var wire {widths.get(name, 1)} {IDS[name]} {name} $end"
                      if name != "bad" else f"$var reg {widths.get(name, 1)} {IDS[name]} bad $end")
    dut_header = []
    for name in VECTORS:
        if name in drop:
            continue
        label = f"{gray.DUT}.{name}" if flatten else name
        if blasted:
            for bit in range(widths.get(name, 24)):
                dut_header.append(f"$var wire 1 {IDS[name]}{bit} {label}[{bit}] $end")
        else:
            dut_header.append(
                f"$var wire {widths.get(name, 24)} {IDS[name]} {label} [23:0] $end"
            )
    if "bad" not in drop:
        dut_header.append(f"$var reg 1 {IDS['bad']} {'dut.bad' if flatten else 'bad'} $end")
    if flatten:
        header = [line for line in header if " bad " not in line] + dut_header
    else:
        header = [line for line in header if " bad " not in line]
        header += [f"$scope module {gray.DUT} $end", *dut_header, "$upscope $end"]
    header += ["$upscope $end", "$enddefinitions $end"]

    def values(sample, clock=None):
        lines = []
        if clock is not None:
            lines.append(f"{clock}{IDS['clk']}")
        for name in SCALARS:
            if name in drop:
                continue
            lines.append(f"{getattr(sample, name)}{IDS[name]}")
        for name in VECTORS:
            if name in drop:
                continue
            value = getattr(sample, name)
            if blasted:
                for bit in range(24):
                    lines.append(f"{(value >> bit) & 1}{IDS[name]}{bit}")
            else:
                lines.append(f"b{value:b} {IDS[name]}")
        return lines

    body = ["#0", *values(samples[0], clock=0)]
    for index, sample in enumerate(samples):
        body += [f"#{2 * index + 1}", f"1{IDS['clk']}", f"#{2 * index + 2}", f"0{IDS['clk']}"]
        if index + 1 < len(samples):
            body += values(samples[index + 1])
    return "\n".join(header + body) + "\n"


def written(root, text, name="trace.vcd"):
    path = Path(root) / name
    path.write_text(text, encoding="utf-8")
    return path


def contract_proof(candidate=None, *, support=(), target=None, context=None, group=MISSING,
                   **changes):
    candidate = candidate or gray.stage_candidate("gray_relation")
    target = target or gray.contract_target(candidate)
    context = context or gray.group_context(ENV, target)
    if group is MISSING:
        group = gray.parse_group_boundary(
            group_events(target, **({"assume_tails": " ".join(gray.support_names(len(support)))}
                                    if support else {})),
            target, gray.support_names(len(support)),
        )
    proof = gray.ContractProof(
        candidate, context, "/runs/provider-run",
        evidence(context, gray.CONTRACT_KIND, run="provider-run"), group, tuple(support),
    )
    return replace(proof, **changes) if changes else proof


def helper_link(expression=gray.BAD_EXCLUSION, *, run="/runs/helper-run", context=None,
                run_id=MISSING, dependencies=()):
    """One typed support link whose run directory basename is its native run id."""
    base = gray.group_context(ENV, gray.contract_target(gray.stage_candidate("gray_relation")))
    context = context or replace(base, target=gray.helper_target(expression))
    native = evidence(
        context, gray.HELPER_KIND,
        run=(Path(run).name or "helper-run") if run_id is MISSING else run_id,
    )
    if dependencies:
        native = replace(native, dependencies=tuple(dependencies))
    return gray.HelperLink(
        expression, gray.classify(expression), run, context, native,
    )


def transfer(**changes):
    arguments = {
        "contract": contract_proof(), "cut_boundary": gray.parse_cut_boundary(cut_events()),
        "native_context": gray.cut_context(ENV), "design_sha256": gray.DESIGN_SHA256,
        "wrappers_sha256": gray.WRAPPERS_SHA256, "loader_sha256": LOADER_SHA,
        "support_pins": PINS,
    }
    arguments.update(changes)
    positional = (arguments.pop("contract"), arguments.pop("cut_boundary"),
                  arguments.pop("native_context"))
    return gray.transfer_contract(*positional, **arguments)


class CaseIdentityTests(unittest.TestCase):
    def test_pinned_case_rtl_and_wrappers_match_the_audited_bytes(self):
        self.assertEqual(digest(DESIGN.read_bytes()), gray.DESIGN_SHA256)
        self.assertEqual(WRAPPERS.read_bytes(), gray.WRAPPERS_SOURCE.encode())
        self.assertEqual(digest(WRAPPERS.read_bytes()), gray.WRAPPERS_SHA256)
        self.assertEqual(gray.ORIGINAL_TARGET, COUNTER_TARGET)
        self.assertEqual(gray.HOST_ORIGINAL_TARGET, "<embedded>::m2_cut_host.dut.P")
        self.assertEqual(gray.TARGET_MAPPING, ((COUNTER_TARGET, gray.HOST_ORIGINAL_TARGET),))

    def test_original_design_is_untouched_by_this_lane(self):
        text = DESIGN.read_text(encoding="utf-8")
        self.assertIn("P: assert property (@(posedge clk) !bad);", text)
        self.assertNotIn("first_sample", text)
        self.assertNotIn("m2_cut_host", text)

    def test_loader_commands_declare_the_original_clock_reset_and_sampled_roster(self):
        """Check executable Tcl commands, not comments that merely mention a flag."""
        commands = tcl_commands(LOADER.read_text(encoding="utf-8"))
        self.assertEqual(
            [line for line in commands if line.split()[0] == "reset"],
            ["reset -expression rst"],
        )
        self.assertEqual(
            [line for line in commands if line.split()[0] == "clock"], ["clock clk"],
        )
        self.assertEqual([line for line in commands if "-none" in line], [])
        self.assertIn("analyze -sv [file join $here design.sv]", commands)
        self.assertIn("analyze -sv [file join $here wrappers.sv]", commands)
        self.assertIn("foreach signal {" + " ".join(gray.EXPORT_SIGNALS) + "} {", commands)
        for instance, module, net in gray.CUT_PORTS + gray.GROUP_PORTS:
            self.assertIn(f"gray_port_metadata {instance} {module} {net}", commands)

    def test_host_target_mapping_refuses_a_foreign_assertion_name(self):
        for name in ("<embedded>::other.P", "m2_connected.P", "<embedded>::m2_connected.a.b", ""):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    gray.host_target(name)


class ResetAnchorTests(unittest.TestCase):
    """The installed reset semantics make a reset-prefixed cover unusable."""

    def test_reset_prefix_anchor_is_refused_with_the_documented_reason(self):
        samples = failure_samples()
        sequence = "(rst) ##1 " + gray.failure_cover(samples)
        with self.assertRaises(ValueError) as caught:
            gray._reject_reset_anchor(sequence)
        self.assertIn("de-asserts", str(caught.exception))
        self.assertIn("vacuous", gray.RESET_ANCHOR_REFUSED)

    def test_every_generated_frame_keeps_the_de_asserted_reset(self):
        for cover in (gray.failure_cover(failure_samples()),
                      gray.anchor_cover(gray.anchor_control_samples())):
            frames = cover.split(" ##1 ")
            self.assertTrue(all(frame.startswith("(!rst && ") for frame in frames))
            self.assertNotIn("(rst)", cover)

    def test_the_monitor_anchors_the_first_sample_only(self):
        cover = gray.failure_cover(failure_samples())
        frames = cover.split(" ##1 ")
        self.assertIn("&& first_sample &&", frames[0])
        for frame in frames[1:]:
            self.assertIn("&& !first_sample &&", frame)

    def test_a_witness_that_asserts_reset_or_misses_the_anchor_is_refused(self):
        first, last = failure_samples()
        for broken in (
            (replace(first, rst=1), last),
            (replace(first, first_sample=0), last),
            (first, replace(last, first_sample=1)),
        ):
            with self.subTest(broken=broken[0]):
                with self.assertRaises(ValueError):
                    gray.failure_cover(broken)


class CandidateAdmissionTests(unittest.TestCase):
    def test_reviewed_templates_are_admitted_modulo_whitespace(self):
        for name, expression in gray.STAGE_TEMPLATES.items():
            with self.subTest(name=name):
                candidate = gray.stage_candidate(name)
                self.assertEqual(candidate.template, name)
                self.assertEqual(candidate.candidate_id, "c_" + name)
                self.assertEqual(candidate.origin, gray.REVIEWED_ORIGIN)
                spaced = expression.replace(" ", "  ").replace("(", " ( ")
                self.assertEqual(gray.classify(spaced), name)
        relation = gray.stage_candidate("gray_relation")
        self.assertEqual(relation.signals, ("binary_count", "gray_count"))
        self.assertEqual(
            gray.stage_candidate("bad_exclusion").signals,
            ("binary_count", "gray_count", "step"),
        )

    def test_foreign_signals_widths_and_injections_are_refused(self):
        for expression in (
            "shadow_count == binary_count",
            "dut.bad == 1'b0",
            "bad == 1'b0",
            "s.count == binary_count",
            "gray_count == (binary_count ^ (binary_count >> 25))",
            "gray_count == 23'h7fffff",
            "gray_count == 24'h1000000",
            "gray_count = binary_count",
            "assert property (gray_count == binary_count)",
            "gray_count == $past(binary_count)",
            "gray_count == binary_count ##1 step",
            "gray_count == binary_count; exec rm -rf /",
            "gray_count == f(binary_count)",
            "gray_count == (binary_count",
            "gray_count == binary_count)",
            "gray_count == binary_count[0]",
            "gray_count == binary_count // comment",
            "gray_count |-> binary_count",
            "",
            "   ",
            "a" * (gray.MAX_EXPRESSION + 1),
        ):
            with self.subTest(expression=expression):
                with self.assertRaises(ValueError):
                    gray.vector_tokens(expression)

    def test_token_valid_expressions_outside_the_reviewed_templates_stay_unadmitted(self):
        for expression in ("step && rst", "gray_count != binary_count",
                           "gray_count == (binary_count ^ (binary_count >> 2))"):
            with self.subTest(expression=expression):
                self.assertIsNotNone(gray.vector_tokens(expression))
                self.assertIsNone(gray.classify(expression))
                with self.assertRaises(ValueError):
                    gray.admit_contract(expression)

    def test_offline_artifact_is_accepted_only_when_explicitly_labeled(self):
        record = {
            "schema_version": 1, "origin": gray.OFFLINE_ORIGIN, "discovery": gray.HANDWRITTEN,
            "model_id": None, "id": "c_offline_relation", "expression": gray.GRAY_RELATION,
            "rationale": "Reviewed offline fixture for plumbing.",
            "signals": ["gray_count", "binary_count"],
        }
        candidate = gray.read_candidate_artifact(json_bytes(record))
        self.assertEqual(candidate.origin, gray.OFFLINE_ORIGIN)
        self.assertEqual(candidate.discovery, gray.HANDWRITTEN)
        self.assertEqual(candidate.candidate_id, "c_offline_relation")
        for change in (
            {"model_id": "claude-opus-5"},
            {"origin": "model-discovered"},
            {"discovery": "llm"},
            {"id": "h_offline_relation"},
            {"id": "offline_relation"},
            {"signals": ["gray_count"]},
            {"signals": ["gray_count", "binary_count", "step"]},
            {"expression": "step && rst"},
            {"schema_version": 2},
        ):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    gray.read_candidate_artifact(json_bytes({**record, **change}))
        extra = dict(record, task="helper_candidates")
        with self.assertRaises(ValueError):
            gray.read_candidate_artifact(json_bytes(extra))
        with self.assertRaises(ValueError):
            gray.read_candidate_artifact(b"not json")

    def test_host_renaming_keeps_the_admitted_tokens(self):
        self.assertEqual(
            gray.host_predicate(gray.GRAY_RELATION),
            "dut.gray_count == ( dut.binary_count ^ ( dut.binary_count >> 1 ) )",
        )
        predicate = gray.host_predicate(gray.BAD_EXCLUSION)
        self.assertIn("dut.gray_count == 24'h800000", predicate)
        self.assertIn("dut.binary_count != 24'hffffff", predicate)
        self.assertNotIn(" gray_count", " " + predicate)
        self.assertNotIn(" binary_count", " " + predicate)
        self.assertEqual(
            gray.vector_tokens(predicate, gray.HOST_VOCABULARY),
            tuple(gray.HOST_RENAMING.get(token, token)
                  for token in gray.vector_tokens(gray.BAD_EXCLUSION)),
        )


class WitnessSamplingTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_vector_and_bit_blasted_traces_read_the_same_samples(self):
        samples = failure_samples()
        for blasted in (False, True):
            for flatten in (False, True):
                with self.subTest(blasted=blasted, flatten=flatten):
                    path = written(
                        self.root, host_vcd(samples, blasted=blasted, flatten=flatten),
                        f"trace-{blasted}-{flatten}.vcd",
                    )
                    self.assertEqual(gray.read_vector_witness(path, 2), samples)

    def test_unresolved_partial_or_mismatched_traces_are_refused(self):
        samples = failure_samples()
        good = host_vcd(samples)
        cases = {
            "x_scalar": good.replace(f"0{IDS['step']}", f"x{IDS['step']}", 1),
            "z_vector": good.replace(f"b{gray.GRAY_FAILURE:b} {IDS['gray_count']}",
                                     f"bz {IDS['gray_count']}", 1),
            "real_value": good.replace(f"b{gray.GRAY_FAILURE:b} {IDS['gray_count']}",
                                       f"r1.5 {IDS['gray_count']}", 1),
            "wrong_width": host_vcd(samples, widths={"gray_count": 23}),
            "wrong_top": host_vcd(samples, top="m2_connected"),
            "duplicate": good.replace(
                f"$var wire 1 {IDS['step']} step $end",
                f"$var wire 1 {IDS['step']} step $end\n$var wire 1 zz first_sample $end", 1,
            ),
            "missing_signal": host_vcd(samples, drop=("shadow_count",)),
            "missing_anchor": host_vcd(samples, drop=("first_sample",)),
            "truncated": good.split("$enddefinitions $end")[0],
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    gray.read_vector_witness(written(self.root, text, f"{name}.vcd"), 2)
        partial = host_vcd(samples, blasted=True)
        partial = partial.replace(f"$var wire 1 {IDS['binary_count']}7 binary_count[7] $end\n", "")
        with self.assertRaises(ValueError):
            gray.read_vector_witness(written(self.root, partial, "partial.vcd"), 2)

    def test_declared_length_must_match_the_sampled_edges(self):
        path = written(self.root, host_vcd(failure_samples()))
        for length in (1, 3, 0, -1):
            with self.subTest(length=length):
                with self.assertRaises(ValueError):
                    gray.read_vector_witness(path, length)

    def test_time_anchoring_and_retained_history_are_checked(self):
        first, last = failure_samples()
        for name, samples in {
            "shadow_jump": (first, replace(last, shadow_count=5)),
            "bad_without_cause": (replace(first, gray_count=0), last),
            "bad_before_last": (replace(first, bad=1), last),
            "no_failure": (first, replace(last, bad=0)),
            "nonzero_initial_shadow": (replace(first, shadow_count=1), last),
            "reset_sample": (first, replace(last, rst=1)),
        }.items():
            with self.subTest(case=name):
                path = written(self.root, host_vcd(samples), f"{name}.vcd")
                with self.assertRaises(ValueError):
                    gray.read_vector_witness(path, 2)

    def test_single_sample_witness_cannot_hold_the_initialized_failure(self):
        with self.assertRaises(ValueError):
            gray.validate_failure_samples((gray.VectorSample(1, 0, 0, 0, 0, 0, 1),))

    def test_projection_derivative_records_hashes_cover_and_anchor(self):
        samples = failure_samples()
        raw = host_vcd(samples).encode()
        projection = gray.witness_projection(samples, 2, digest(raw))
        self.assertEqual(projection["prefix_kind"], gray.FAILURE_PREFIX)
        self.assertEqual(projection["raw_sha256"], digest(raw))
        self.assertEqual(projection["cover"], gray.failure_cover(samples))
        self.assertEqual(projection["cover_target"], gray.replay_target(samples))
        self.assertEqual(projection["anchor"], gray.ANCHOR_RULE)
        self.assertNotEqual(digest(json_bytes(projection)), digest(raw))
        control = gray.witness_projection(
            gray.anchor_control_samples(), 3, None, gray.ANCHOR_PREFIX_KIND,
        )
        self.assertEqual(control["prefix_kind"], gray.ANCHOR_PREFIX_KIND)
        self.assertIsNone(control["raw_sha256"])
        with self.assertRaises(ValueError):
            gray.witness_projection(samples, 2, digest(raw), "other")


class AnchorControlTests(unittest.TestCase):
    def test_control_prefix_is_a_computed_reachable_non_failing_prefix(self):
        samples = gray.anchor_control_samples()
        self.assertEqual(len(samples), len(gray.ANCHOR_STEPS))
        self.assertEqual([sample.step for sample in samples], list(gray.ANCHOR_STEPS))
        self.assertEqual([sample.bad for sample in samples], [0, 0, 0])
        self.assertEqual([sample.binary_count for sample in samples], [0, 1, 2])
        self.assertEqual([sample.gray_count for sample in samples], [0, 1, 3])
        self.assertEqual([sample.shadow_count for sample in samples], [0, 1, 2])
        self.assertEqual([sample.first_sample for sample in samples], [1, 0, 0])

    def test_flip_mask_matches_the_reflected_gray_successor(self):
        gray_value = 0
        for binary in range(1, 600):
            gray_value = gray_value ^ gray.flip_mask(gray_value)
            self.assertEqual(gray_value, binary ^ (binary >> 1))

    def test_failure_and_anchor_prefixes_are_distinct_obligations(self):
        control = gray.anchor_control_samples()
        with self.assertRaises(ValueError):
            gray.validate_failure_samples(control)
        with self.assertRaises(ValueError):
            gray.validate_anchor_samples(failure_samples())
        self.assertNotEqual(gray.anchor_target(control), gray.replay_target(failure_samples()))
        self.assertTrue(gray.anchor_target(control).startswith(gray.ANCHOR_PREFIX))
        self.assertTrue(gray.replay_target(failure_samples()).startswith(gray.REPLAY_PREFIX))

    def test_a_tampered_or_impossible_control_prefix_is_refused(self):
        control = list(gray.anchor_control_samples())
        for index, broken in (
            (1, replace(control[1], binary_count=7)),
            (2, replace(control[2], gray_count=2)),
            (1, replace(control[1], shadow_count=4)),
            (2, replace(control[2], bad=1)),
            (0, replace(control[0], first_sample=0)),
            (0, replace(control[0], rst=1)),
        ):
            samples = list(control)
            samples[index] = broken
            with self.subTest(index=index, broken=broken):
                with self.assertRaises(ValueError):
                    gray.anchor_cover(tuple(samples))
        with self.assertRaises(ValueError):
            gray.anchor_control_samples(steps=())
        with self.assertRaises(ValueError):
            gray.anchor_control_samples(steps=(2,))

    def test_only_a_covered_control_with_verified_metadata_admits_replay(self):
        control = gray.anchor_control_samples()
        context = gray.anchor_context(ENV, control)
        boundary = gray.parse_uncut_boundary(uncut_events(context.target), context.target)
        self.assertTrue(gray.anchor_control_admitted(
            evidence(context, gray.ANCHOR_KIND, "covered"), context, boundary, control,
        ))
        for status in ("unreachable", "undetermined", "time_limit", "proven"):
            with self.subTest(status=status):
                self.assertFalse(gray.anchor_control_admitted(
                    evidence(context, gray.ANCHOR_KIND, status), context, boundary, control,
                ))
        covered = evidence(context, gray.ANCHOR_KIND, "covered")
        self.assertFalse(gray.anchor_control_admitted(covered, context, None, control))
        self.assertFalse(gray.anchor_control_admitted(
            covered, context, boundary, failure_samples(),
        ))
        other = gray.anchor_context(ENV, gray.anchor_control_samples(steps=(1, 0)))
        self.assertFalse(gray.anchor_control_admitted(
            evidence(other, gray.ANCHOR_KIND, "covered"), context, boundary, control,
        ))

    def test_control_and_replay_must_share_the_anchor_context(self):
        control = gray.anchor_control_samples()
        samples = failure_samples()
        control_target = gray.anchor_target(control)
        replay_target = gray.replay_target(samples)
        control_boundary = gray.parse_uncut_boundary(
            uncut_events(control_target), control_target,
        )
        replay_boundary = gray.parse_uncut_boundary(uncut_events(replay_target), replay_target)
        self.assertTrue(gray.same_anchor_context(control_boundary, replay_boundary))
        self.assertFalse(gray.same_anchor_context(control_boundary, control_boundary))
        self.assertFalse(gray.same_anchor_context(control_boundary, None))
        self.assertFalse(gray.same_anchor_context(None, replay_boundary))
        drifted = gray.parse_uncut_boundary(
            uncut_events(
                replay_target,
                clock_config=gray.CLOCK_CONFIG_PREFIX
                + "{{clk clk 1 1}} none false clock_declared false",
            ),
            replay_target,
        )
        self.assertFalse(gray.same_anchor_context(control_boundary, drifted))


class NativeInventoryTests(unittest.TestCase):
    """`stopat -list_all` includes undriven signals, so the roster is classified.

    The first native probe refused the lane because the all-stopat list carries
    `dut.c.bit_index` (host) and `c.bit_index` (group) in addition to the three
    original free primary inputs.
    """

    def test_precut_roster_matches_the_inventory_observed_natively(self):
        self.assertEqual(
            gray.PRECUT_INVENTORY[gray.CUT_HOST], ("clk", "dut.c.bit_index", "rst", "step"),
        )
        self.assertEqual(
            gray.PRECUT_INVENTORY[gray.GROUP_TOP], ("c.bit_index", "clk", "rst", "step"),
        )
        self.assertEqual(
            gray.classify_inventory(gray.CUT_HOST, HOST_PRECUT_ALL),
            (("clk", "primary_input"), ("dut.c.bit_index", "undriven_elaboration_signal"),
             ("rst", "primary_input"), ("step", "primary_input")),
        )
        self.assertEqual(
            gray.classify_inventory(gray.GROUP_TOP, GROUP_ALL),
            (("c.bit_index", "undriven_elaboration_signal"), ("clk", "primary_input"),
             ("rst", "primary_input"), ("step", "primary_input")),
        )

    def test_primary_inputs_are_not_taken_from_the_all_stopat_list(self):
        self.assertEqual(gray.FREE_INPUTS, ("clk", "rst", "step"))
        for name in gray.UNDRIVEN_SIGNALS[gray.CUT_HOST] + gray.UNDRIVEN_SIGNALS[gray.GROUP_TOP]:
            self.assertNotIn(name, gray.FREE_INPUTS)
        with self.assertRaises(ValueError):
            gray.classify_inventory(gray.CONNECTED_TOP, HOST_PRECUT_ALL)

    def test_post_cut_inventory_accepts_either_recognized_cut_form(self):
        # Exactly the classification the proof run recorded for the post-cut list.
        self.assertEqual(
            gray.classify_inventory(gray.CUT_HOST, HOST_POSTCUT_ALL, gray.CUT_INSTANCES),
            (("clk", "primary_input"), ("dut.b", "applied_cut"), ("dut.c", "applied_cut"),
             ("dut.c.bit_index", "undriven_elaboration_signal"), ("rst", "primary_input"),
             ("step", "primary_input")),
        )
        for suffix in ("dut.b dut.c", "dut.b.count dut.c.count", "dut.b dut.c.count"):
            with self.subTest(suffix=suffix):
                classified = gray.classify_inventory(
                    gray.CUT_HOST, f"{HOST_PRECUT_ALL} {suffix}", gray.CUT_INSTANCES,
                )
                self.assertEqual(
                    [name for name, kind in classified if kind == "applied_cut"],
                    suffix.split(),
                )
        for broken in (HOST_PRECUT_ALL, f"{HOST_PRECUT_ALL} dut.b",
                       f"{HOST_PRECUT_ALL} dut.b dut.c dut.s",
                       f"{HOST_PRECUT_ALL} dut.b dut.c c.bit_index"):
            with self.subTest(broken=broken):
                with self.assertRaises(ValueError):
                    gray.classify_inventory(gray.CUT_HOST, broken, gray.CUT_INSTANCES)

    def test_driven_and_user_stopat_lists_must_be_exactly_the_reviewed_cuts(self):
        self.assertEqual(gray.cut_inventory("", ()), ())
        self.assertEqual(
            gray.cut_inventory("dut.b dut.c", gray.CUT_INSTANCES), ("dut.b", "dut.c"),
        )
        self.assertEqual(
            gray.cut_inventory("dut.b.count dut.c", gray.CUT_INSTANCES),
            ("dut.b.count", "dut.c"),
        )
        for raw, cuts in (
            ("dut.b", gray.CUT_INSTANCES),
            ("dut.b dut.b", gray.CUT_INSTANCES),
            ("dut.b dut.c dut.b.count", gray.CUT_INSTANCES),
            ("dut.b dut.c", ()),
            ("dut.s", gray.CUT_INSTANCES),
            ("dut.c.bit_index", gray.CUT_INSTANCES),
        ):
            with self.subTest(raw=raw, cuts=cuts):
                with self.assertRaises(ValueError):
                    gray.cut_inventory(raw, cuts)

    def test_the_undriven_claim_is_identity_based_not_a_solver_prediction(self):
        justification = gray.UNDRIVEN_JUSTIFICATION
        self.assertIn("stopat -list_all", justification)
        self.assertIn("same pinned module", justification)
        self.assertIn("independent proof of C that holds for every trace", justification)
        self.assertIn("makes no claim", justification)
        self.assertIn("no prediction", justification)
        for unjustified in (
            "would stay pending", "cannot turn into a false proof", "pending",
            "irrelevance", "cone irrelevant",
        ):
            with self.subTest(unjustified=unjustified):
                self.assertNotIn(unjustified, justification)
        rules = dict(gray.PROJECTION_RULES)
        self.assertEqual(rules["undriven_signal"], gray.UNDRIVEN_JUSTIFICATION)
        self.assertIn("undriven", rules["native_inventory"])
        self.assertIn("verified instance port rosters", rules["inputs"])
        self.assertEqual(
            gray.UNDRIVEN_MAPPING,
            (("dut.c.bit_index", "c.bit_index", "dut.c", "c", "m2_gray_provider", "bit_index"),),
        )


class BoundaryParsingTests(unittest.TestCase):
    def test_reviewed_cut_inventory_is_accepted(self):
        boundary = gray.parse_cut_boundary(cut_events())
        self.assertEqual(boundary.top, gray.CUT_HOST)
        self.assertEqual(boundary.target, gray.HOST_ORIGINAL_TARGET)
        self.assertEqual(boundary.before.stopats, ())
        self.assertEqual(boundary.before.all_stopats, tuple(HOST_PRECUT_ALL.split()))
        self.assertEqual(boundary.after.stopats, gray.CUT_INSTANCES)
        self.assertEqual(boundary.after.stopats_user, gray.CUT_INSTANCES)
        self.assertEqual(boundary.primary_inputs, gray.FREE_INPUTS)
        self.assertEqual(boundary.undriven_signals, ("dut.c.bit_index",))
        self.assertEqual(boundary.undriven_mapping, gray.UNDRIVEN_MAPPING)
        self.assertEqual(
            dict(boundary.before.classified)["dut.c.bit_index"], "undriven_elaboration_signal",
        )
        self.assertEqual(dict(boundary.after.classified)["dut.b"], "applied_cut")
        self.assertEqual(boundary.assert_roster, gray.HOST_ROSTER)
        self.assertEqual(boundary.observer.observer_module, gray.OBSERVER_MODULE)
        self.assertEqual(boundary.observer.dut_outputs, ())
        self.assertEqual([port.instance for port in boundary.ports], list(gray.CUT_INSTANCES))
        self.assertEqual([port.width for port in boundary.ports], [24, 24])

    def test_cut_inventory_mutations_are_refused(self):
        for name, events in {
            "foreign_top": cut_events(precut={"top": "m2_connected"}),
            "foreign_target": cut_events("<embedded>::m2_cut_host.dut.Q"),
            "roster_replaced": cut_events(precut={"assert_roster": "<embedded>::m2_cut_host.OTHER"}),
            "roster_extended": cut_events(
                boundary={"assert_roster": gray.HOST_ORIGINAL_TARGET + " <embedded>::X"}),
            "clock_rate": cut_events(precut={
                "clock_config": gray.CLOCK_CONFIG_PREFIX + "{{clk clk 2 1}} none false"}),
            "clock_drift": cut_events(boundary={
                "clock_config": gray.CLOCK_CONFIG_PREFIX + "{{clk clk 1 1}} other"}),
            "task_clock": cut_events(precut={"task_clock": "clk clk 1 1"}),
            "fastest": cut_events(boundary={"fastest_clocks": "other"}),
            "env_cut": cut_events(boundary={"env_stopats": "step"}),
            "pre_existing_cut": cut_events(precut={"stopats": "dut.b"}),
            "pre_existing_user_cut": cut_events(precut={"stopats_user": "dut.b"}),
            "extra_cut": cut_events(boundary={"stopats": "dut.b dut.c dut.s"}),
            "missing_cut": cut_events(boundary={"stopats": "dut.b"}),
            "extra_user_cut": cut_events(boundary={"stopats_user": "dut.b dut.c dut.s"}),
            "unrecognized_inventory_entry": cut_events(
                precut={"all_stopats": HOST_PRECUT_ALL + " tag"}),
            "unmapped_undriven_signal": cut_events(
                precut={"all_stopats": "clk dut.b.bit_index rst step"}),
            "group_undriven_in_host": cut_events(
                precut={"all_stopats": "c.bit_index clk rst step"}),
            "lost_primary_input": cut_events(
                precut={"all_stopats": "clk dut.c.bit_index step"}),
            "lost_undriven_signal": cut_events(precut={"all_stopats": "clk rst step"}),
            "duplicate_inventory_entry": cut_events(
                precut={"all_stopats": HOST_PRECUT_ALL + " clk"}),
            "unlisted_applied_cut": cut_events(boundary={"all_stopats": HOST_PRECUT_ALL}),
            "unrecognized_post_cut_entry": cut_events(
                boundary={"all_stopats": HOST_POSTCUT_ALL + " dut.s"}),
            "wrong_module": cut_events(ports={"dut.b": {"module": "m2_gray_provider"}}),
            "wrong_width": cut_events(ports={"dut.c": {"width": "23"}}),
            "wrong_parent_width": cut_events(ports={"dut.c": {"parent_width": "1"}}),
            "wrong_net": cut_events(ports={"dut.b": {"parent_net": "dut.gray_count"}}),
            "missing_alias": cut_events(ports={"dut.b": {"equivalent": "dut.binary_count"}}),
            "clock_alias": cut_events(
                ports={"dut.b": {"equivalent": "dut.binary_count dut.b.count clk"}}),
            "observer_alias": cut_events(
                ports={"dut.c": {"equivalent": "dut.gray_count dut.c.count first_sample"}}),
            "wrong_direction": cut_events(ports={"dut.b": {"direction": "input"}}),
            "extra_output": cut_events(ports={"dut.c": {"outputs": "count spare"}}),
            "wrong_inputs": cut_events(ports={"dut.c": {"inputs": "clk rst"}}),
            "foreign_dut": cut_events(host={"dut_module": "m2_provider_group"}),
            "dut_output": cut_events(host={"dut_outputs": "first_sample"}),
            "dut_inputs": cut_events(host={"dut_inputs": "clk rst step extra"}),
            "observer_module": cut_events(host={"observer_module": "m2_shadow"}),
            "observer_width": cut_events(host={"observer_width": "24"}),
            "observer_input": cut_events(host={"observer_inputs": "clk rst step"}),
            "observer_fanout": cut_events(host={"dut_step_equivalent": "dut.step step first_sample"}),
            "observer_net_alias": cut_events(host={"observer_equivalent": "first_sample"}),
            "observer_clock_alias": cut_events(
                host={"observer_equivalent": "first_sample anchor.first_sample clk"}),
        }.items():
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    gray.parse_cut_boundary(events)

    def test_duplicate_missing_or_extra_native_records_are_refused(self):
        rows = cut_events()
        with self.assertRaises(ValueError):
            gray.parse_cut_boundary([row for row in rows if row["event"] != "gray_boundary"])
        with self.assertRaises(ValueError):
            gray.parse_cut_boundary([row for row in rows if row["event"] != "gray_host"])
        with self.assertRaises(ValueError):
            gray.parse_cut_boundary(rows + [rows[-1]])
        with self.assertRaises(ValueError):
            gray.parse_cut_boundary(rows + [port_rows(gray.CUT_PORTS)[0]])
        hidden = dict(port_rows(gray.CUT_PORTS)[0], instance="dut.s")
        with self.assertRaises(ValueError):
            gray.parse_cut_boundary(rows + [hidden])
        trimmed = dict(rows[0])
        trimmed.pop("observer_net")
        with self.assertRaises(ValueError):
            gray.parse_cut_boundary([trimmed, *rows[1:]])

    def test_uncut_replay_inventory_requires_one_cover_and_no_assumption(self):
        target = gray.replay_target(failure_samples())
        self.assertEqual(
            gray.parse_uncut_boundary(uncut_events(target), target).cover_tails, (target,),
        )
        for change in (
            {"stopats": "dut.b"},
            {"stopats_user": "dut.b"},
            {"assume_tails": "DEPENDENCY_0"},
            {"cover_tails": f"{target} GRAY_ANCHOR_other"},
            {"cover_tails": ""},
            {"assert_roster": ""},
            {"all_stopats": "clk rst step"},
            {"all_stopats": HOST_PRECUT_ALL + " dut.b"},
            {"env_stopats": "step"},
        ):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    gray.parse_uncut_boundary(uncut_events(target, **change), target)
        with self.assertRaises(ValueError):
            gray.parse_uncut_boundary(uncut_events(target), "GRAY_REPLAY_other")

    def test_group_inventory_binds_exactly_the_contract_target(self):
        candidate = gray.stage_candidate("gray_relation")
        target = gray.contract_target(candidate)
        group = gray.parse_group_boundary(group_events(target), target)
        self.assertEqual(group.assert_tails, (target,))
        self.assertEqual(group.assume_tails, ())
        self.assertEqual([port.instance for port in group.ports], list(gray.GROUP_INSTANCES))
        self.assertEqual(group.undriven_signals, ("c.bit_index",))
        self.assertEqual(group.inventory.all_stopats, tuple(GROUP_ALL.split()))
        self.assertEqual(group.inventory.stopats, ())
        for change in (
            {"top": gray.CUT_HOST},
            {"assert_tails": f"{target} OTHER"},
            {"assert_tails": ""},
            {"assert_roster": f"<embedded>::{target} <embedded>::OTHER"},
            {"assert_roster": ""},
            {"assume_tails": "DEPENDENCY_0"},
            {"stopats": "b"},
            {"stopats_user": "b"},
            {"all_stopats": "clk rst step"},
            {"all_stopats": HOST_PRECUT_ALL},
            {"all_stopats": GROUP_ALL + " b"},
            {"fastest_clocks": "other"},
            {"task_clock": "clk clk 1 1"},
        ):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    gray.parse_group_boundary(group_events(target, **change), target)
        with self.assertRaises(ValueError):
            gray.parse_group_boundary(
                group_events(target, ports={"b": {"parent_net": "binary"}}), target,
            )
        self.assertEqual(
            gray.parse_group_boundary(
                group_events(target, assume_tails="DEPENDENCY_0"), target, ("DEPENDENCY_0",),
            ).assume_tails,
            ("DEPENDENCY_0",),
        )


class VerdictRoutingTests(unittest.TestCase):
    def test_only_one_ordinary_assertion_record_can_produce_a_verdict(self):
        """The general fact model allows helper mode, so this lane gates it itself."""
        cut = gray.cut_context(ENV)
        cover = gray.replay_context(ENV, failure_samples())
        group = gray.group_context(
            ENV, gray.contract_target(gray.stage_candidate("gray_relation")),
        )
        ordinary = native_result(cut, gray.CUT_KIND, "cex")["events"][0]
        self.assertEqual(gray.ordinary_property([ordinary], cut, gray.CUT_KIND), ordinary)
        for name, change in {
            "helper_mode": {"helper": "1"},
            "bounded": {"target_bound": "9"},
            "sst_trace": {"sst": "1"},
            "other_target": {"property": "OTHER"},
            "other_kind": {"query_kind": gray.CONDITIONAL_KIND},
        }.items():
            with self.subTest(case=name):
                self.assertIsNone(
                    gray.ordinary_property([{**ordinary, **change}], cut, gray.CUT_KIND),
                )
        for flag, _ in gray.ORDINARY_FLAGS:
            with self.subTest(missing=flag):
                record = {key: value for key, value in ordinary.items() if key != flag}
                self.assertIsNone(gray.ordinary_property([record], cut, gray.CUT_KIND))
        self.assertIsNone(gray.ordinary_property([ordinary, ordinary], cut, gray.CUT_KIND))
        self.assertIsNone(gray.ordinary_property([], cut, gray.CUT_KIND))

        helper = {"helper": "1"}
        refused = evidence(cut, gray.CUT_KIND, "cex", event=helper)
        self.assertIn(gray.ORDINARY_REQUIRED, refused.artifact_errors)
        self.assertEqual(gray.cut_classification(refused, cut, gray.CUT_KIND), "pending")
        self.assertEqual(
            gray.cover_classification(
                evidence(cover, gray.REPLAY_KIND, "covered", event=helper),
                cover, gray.REPLAY_KIND),
            "pending",
        )
        self.assertFalse(gray.proved(
            evidence(group, gray.CONTRACT_KIND, "proven", event=helper),
            group, gray.CONTRACT_KIND,
        ))

    def test_cut_routes_cex_proved_and_pending_without_guessing(self):
        context = gray.cut_context(ENV)
        for status, route in (("cex", "cex"), ("proven", "proved"), ("undetermined", "pending"),
                              ("time_limit", "pending")):
            with self.subTest(status=status):
                self.assertEqual(
                    gray.cut_classification(
                        evidence(context, gray.CUT_KIND, status), context, gray.CUT_KIND),
                    route,
                )
        bounded = evidence(context, gray.CUT_KIND, "proven", event={"target_bound": "5"})
        self.assertEqual(gray.cut_classification(bounded, context, gray.CUT_KIND), "pending")
        self.assertEqual(
            gray.cut_classification(
                evidence(context, gray.CONDITIONAL_KIND, "proven"), context, gray.CUT_KIND),
            "pending",
        )
        self.assertEqual(gray.cut_classification(None, context, gray.CUT_KIND), "pending")

    def test_cover_is_sat_only_for_a_clean_covered_result(self):
        samples = failure_samples()
        context = gray.replay_context(ENV, samples)
        self.assertEqual(
            gray.cover_classification(
                evidence(context, gray.REPLAY_KIND, "covered"), context, gray.REPLAY_KIND),
            "sat",
        )
        self.assertEqual(
            gray.cover_classification(
                evidence(context, gray.REPLAY_KIND, "unreachable"), context, gray.REPLAY_KIND),
            "unsat",
        )
        for overrides in (
            {"event": {"target_bound": "7"}},
            {"event": {"status": "covered", "validity_status": "undetermined"}},
            {"event": {"sst": "1"}},
            {"sources_changed": True},
            {"artifact_errors": ("missing report",)},
            {"retained_slot": "slot-1"},
            {"outcome": "watchdog_timeout"},
            {"run_id": ""},
        ):
            with self.subTest(overrides=overrides):
                self.assertEqual(
                    gray.cover_classification(
                        evidence(context, gray.REPLAY_KIND, "covered", **overrides),
                        context, gray.REPLAY_KIND),
                    "pending",
                )
        for status in ("undetermined", "time_limit", "max_length_reached"):
            with self.subTest(status=status):
                self.assertEqual(
                    gray.cover_classification(
                        evidence(context, gray.REPLAY_KIND, status), context, gray.REPLAY_KIND),
                    "pending",
                )

    def test_proved_requires_the_exact_context_target_and_kind(self):
        candidate = gray.stage_candidate("gray_relation")
        context = gray.group_context(ENV, gray.contract_target(candidate))
        self.assertTrue(gray.proved(evidence(context, gray.CONTRACT_KIND), context,
                                    gray.CONTRACT_KIND))
        self.assertFalse(gray.proved(evidence(context, gray.CONTRACT_KIND), context,
                                     gray.HELPER_KIND))
        self.assertFalse(gray.proved(
            evidence(context, gray.CONTRACT_KIND, event={"property": "OTHER"}),
            context, gray.CONTRACT_KIND,
        ))
        self.assertFalse(gray.proved(
            evidence(context, gray.CONTRACT_KIND, event={"helper": "1"}),
            context, gray.CONTRACT_KIND,
        ))
        self.assertFalse(gray.proved(
            evidence(replace(context, environment=ENV + ":other"), gray.CONTRACT_KIND),
            context, gray.CONTRACT_KIND,
        ))
        self.assertIs(
            evidence(context, gray.CONTRACT_KIND, "cex").verdict(), FactStatus.REJECTED,
        )


class TransferTests(unittest.TestCase):
    def test_reviewed_projection_binds_the_original_mapped_target(self):
        certificate = transfer()
        self.assertEqual(certificate.kind, "shared_gray_vector_transfer")
        self.assertEqual(certificate.native_context, gray.cut_context(ENV))
        self.assertEqual(certificate.native_context.target, gray.HOST_ORIGINAL_TARGET)
        self.assertEqual(certificate.target_mapping, gray.TARGET_MAPPING)
        self.assertEqual(certificate.port_mapping, gray.PORT_MAPPING)
        self.assertEqual(certificate.anchor, gray.ANCHOR_RULE)
        self.assertEqual(certificate.host_predicate, gray.host_predicate(gray.GRAY_RELATION))
        self.assertEqual(
            gray.support_assumption(certificate), ("DEPENDENCY_0", certificate.host_predicate),
        )
        rules = dict(certificate.projection)
        self.assertIn("reachable", rules["anchor_control"])
        self.assertIn("never cut", rules["retained"])
        self.assertNotEqual(certificate.contract.context.model, certificate.native_context.model)

    def test_each_primary_input_roster_is_checked_against_the_reviewed_roster(self):
        """A chained comparison would accept two boundaries that drift together."""
        certificate = transfer()
        cut_boundary = certificate.cut_boundary
        group = certificate.contract.group
        drifted = ("clk", "rst")
        self.assertTrue(gray.projected_contexts_agree(cut_boundary, group))
        for name, pair in {
            "both_rosters_drift_together": (
                replace(cut_boundary, primary_inputs=drifted),
                replace(group, primary_inputs=drifted),
            ),
            "cut_roster_drifts": (replace(cut_boundary, primary_inputs=drifted), group),
            "group_roster_drifts": (cut_boundary, replace(group, primary_inputs=drifted)),
            "ports_swapped": (cut_boundary, replace(group, ports=group.ports[::-1])),
            "clock_drift": (
                cut_boundary, replace(group, clock_configuration=CLOCK_CONFIG + " drift"),
            ),
            "task_clock_drift": (cut_boundary, replace(group, task_clock="clk clk 1 1")),
            "fastest_drift": (cut_boundary, replace(group, fastest_clocks="other")),
            "untyped_group": (cut_boundary, None),
            "untyped_cut": (None, group),
        }.items():
            with self.subTest(case=name):
                self.assertFalse(gray.projected_contexts_agree(*pair))
        with self.assertRaises(ValueError):
            transfer(
                cut_boundary=replace(cut_boundary, primary_inputs=drifted),
                contract=contract_proof(group=replace(group, primary_inputs=drifted)),
            )

    def test_the_undriven_signal_mapping_binds_both_contexts(self):
        """Host and group names are bound through the mapping, never compared literally."""
        certificate = transfer()
        self.assertEqual(certificate.undriven_mapping, gray.UNDRIVEN_MAPPING)
        self.assertEqual(certificate.undriven_justification, gray.UNDRIVEN_JUSTIFICATION)
        self.assertEqual(certificate.cut_boundary.undriven_signals, ("dut.c.bit_index",))
        self.assertEqual(certificate.contract.group.undriven_signals, ("c.bit_index",))
        self.assertEqual(
            certificate.cut_boundary.before.all_stopats, tuple(HOST_PRECUT_ALL.split()),
        )
        self.assertEqual(
            certificate.contract.group.inventory.all_stopats, tuple(GROUP_ALL.split()),
        )
        group = certificate.contract.group
        for broken in (
            replace(group, undriven_signals=("dut.c.bit_index",)),
            replace(group, undriven_signals=()),
            replace(group, undriven_signals=("c.bit_index", "c.lower_one_seen")),
            replace(group, primary_inputs=("clk", "rst")),
        ):
            with self.subTest(broken=broken.undriven_signals + broken.primary_inputs):
                with self.assertRaises(ValueError):
                    transfer(contract=contract_proof(group=broken))

    def test_changed_rtl_wrappers_loader_or_pins_are_refused(self):
        for change in (
            {"design_sha256": "0" * 64},
            {"wrappers_sha256": "0" * 64},
            {"loader_sha256": "not-a-digest"},
            {"loader_sha256": ""},
            {"support_pins": ()},
            {"support_pins": (("", "7" * 64),)},
            {"support_pins": (("/workspace/cadencerc", "short"),)},
            {"support_pins": (("/workspace/cadencerc",),)},
        ):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    transfer(**change)

    def test_foreign_or_connected_contract_contexts_are_refused(self):
        candidate = gray.stage_candidate("gray_relation")
        target = gray.contract_target(candidate)
        for name, context in {
            "connected_reproof": gray.cut_context(ENV),
            "other_environment": gray.group_context(gray.environment("1" * 64), target),
            "other_reset": replace(gray.group_context(ENV, target), reset="none"),
            "other_scope": replace(gray.group_context(ENV, target), scope="flat"),
            "other_target": gray.group_context(ENV, gray.CONTRACT_PREFIX + "0" * 64),
            "other_wrappers": gray.group_context(ENV, target, "0" * 64),
        }.items():
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    transfer(contract=contract_proof(context=context))
        with self.assertRaises(ValueError):
            transfer(native_context=replace(gray.cut_context(ENV), scope="flat"))
        with self.assertRaises(ValueError):
            transfer(native_context=gray.replay_context(ENV, failure_samples()))

    def test_a_fabricated_or_incomplete_native_event_cannot_close_the_transfer(self):
        candidate = gray.stage_candidate("gray_relation")
        context = gray.group_context(ENV, gray.contract_target(candidate))
        for name, broken in {
            "cex": evidence(context, gray.CONTRACT_KIND, "cex"),
            "undetermined": evidence(context, gray.CONTRACT_KIND, "undetermined"),
            "bounded": evidence(context, gray.CONTRACT_KIND, "proven",
                                event={"target_bound": "3"}),
            "helper_flag": evidence(context, gray.CONTRACT_KIND, "proven",
                                    event={"helper": "1"}),
            "sst": evidence(context, gray.CONTRACT_KIND, "proven", event={"sst": "1"}),
            "other_property": evidence(context, gray.CONTRACT_KIND, "proven",
                                       event={"property": "OTHER"}),
            "sources_changed": evidence(context, gray.CONTRACT_KIND, "proven",
                                        sources_changed=True),
            "artifact_errors": evidence(context, gray.CONTRACT_KIND, "proven",
                                        artifact_errors=("missing report",)),
            "retained_slot": evidence(context, gray.CONTRACT_KIND, "proven",
                                      retained_slot="slot-2"),
            "no_run": evidence(context, gray.CONTRACT_KIND, "proven", run_id=""),
            "wrong_kind": evidence(context, gray.HELPER_KIND, "proven"),
        }.items():
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    transfer(contract=contract_proof(evidence=broken))
        with self.assertRaises(ValueError):
            transfer(contract=contract_proof(run=""))

    def test_boundary_metadata_must_project_between_the_two_elaborations(self):
        candidate = gray.stage_candidate("gray_relation")
        target = gray.contract_target(candidate)
        self.assertIsNotNone(transfer())
        parameters = gray.parse_group_boundary(
            group_events(target, ports={"b": {"parameters": "W 24"}}), target,
        )
        with self.assertRaises(ValueError):
            transfer(contract=contract_proof(group=parameters))
        clocked = gray.parse_group_boundary(
            group_events(target, clock_config=gray.CLOCK_CONFIG_PREFIX + "{{clk clk 1 1}} other"),
            target,
        )
        with self.assertRaises(ValueError):
            transfer(contract=contract_proof(group=clocked))
        with self.assertRaises(ValueError):
            transfer(contract=contract_proof(group=None))
        other_target = gray.parse_group_boundary(
            group_events(gray.CONTRACT_PREFIX + "1" * 64), gray.CONTRACT_PREFIX + "1" * 64,
        )
        with self.assertRaises(ValueError):
            transfer(contract=contract_proof(group=other_target))

    def test_an_unverified_cut_boundary_is_refused(self):
        boundary = gray.parse_cut_boundary(cut_events())
        for broken in (
            None,
            "dut.b",
            replace(boundary, after=replace(boundary.after, stopats=("dut.b",))),
            replace(boundary, before=replace(
                boundary.before, all_stopats=tuple("clk rst step".split()))),
            replace(boundary, assert_roster=()),
            replace(boundary, target="<embedded>::m2_cut_host.dut.Q"),
            replace(boundary, primary_inputs=("clk", "rst")),
            replace(boundary, undriven_signals=()),
            replace(boundary, undriven_mapping=()),
            replace(boundary, observer=replace(boundary.observer, dut_outputs=("x",))),
            replace(boundary, ports=boundary.ports[:1]),
            replace(boundary, ports=(replace(boundary.ports[0], width=23), boundary.ports[1])),
        ):
            with self.subTest(broken=broken):
                with self.assertRaises(ValueError):
                    transfer(cut_boundary=broken)

    def test_candidate_must_stay_an_admitted_contract_over_boundary_signals(self):
        candidate = gray.stage_candidate("gray_relation")
        for broken in (
            replace(candidate, expression="step && rst"),
            replace(candidate, template="bad_exclusion"),
            replace(candidate, candidate_id="h_relation"),
            replace(candidate, origin="model-discovered"),
            replace(candidate, discovery="llm"),
            replace(candidate, signals=("gray_count",)),
        ):
            with self.subTest(broken=broken):
                with self.assertRaises(ValueError):
                    transfer(contract=contract_proof(broken))

    def test_independently_proved_support_is_typed_and_never_exported_as_the_contract(self):
        link = helper_link()
        certificate = transfer(contract=contract_proof(support=(link,)))
        self.assertEqual(certificate.contract.support, (link,))
        self.assertEqual(certificate.contract.group.assume_tails, ("DEPENDENCY_0",))
        self.assertEqual(certificate.contract.candidate.expression, gray.GRAY_RELATION)
        relation = gray.GRAY_RELATION
        for name, broken in {
            "exported_as_contract": helper_link(relation),
            "foreign_context": helper_link(context=gray.cut_context(ENV)),
            "same_run": helper_link(run="/runs/provider-run"),
            "no_run": helper_link(run=""),
            "run_is_not_its_own_result": helper_link(run="/runs/other-run",
                                                     run_id="helper-run"),
            "result_has_no_run_id": helper_link(run_id=""),
            "unadmitted": gray.HelperLink(
                "step && rst", None, "/runs/helper-run",
                replace(gray.group_context(ENV, gray.contract_target(
                    gray.stage_candidate("gray_relation"))),
                    target=gray.helper_target("step && rst")),
                evidence(gray.group_context(ENV, gray.helper_target("step && rst")),
                         gray.HELPER_KIND, run="helper-run"),
            ),
            "not_a_link": "h_relation",
        }.items():
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    transfer(contract=contract_proof(support=(broken,)))
        pending = replace(
            link, evidence=evidence(link.context, gray.HELPER_KIND, "undetermined"),
        )
        with self.assertRaises(ValueError):
            transfer(contract=contract_proof(support=(pending,)))
        unaccounted = contract_proof(support=(link,))
        unaccounted = replace(unaccounted, group=gray.parse_group_boundary(
            group_events(unaccounted.context.target), unaccounted.context.target,
        ))
        with self.assertRaises(ValueError):
            transfer(contract=unaccounted)
        declared = contract_proof()
        with self.assertRaises(ValueError):
            transfer(contract=replace(declared, group=gray.parse_group_boundary(
                group_events(declared.context.target, assume_tails="DEPENDENCY_0"),
                declared.context.target, ("DEPENDENCY_0",),
            )))

    def test_a_conditional_or_cyclic_support_result_is_never_independent(self):
        """Dependency closure is not part of a native verdict, so it is checked here."""
        link = helper_link()
        relation = gray.stage_candidate("gray_relation")
        contract_ref = FactRef(gray.contract_target(relation), link.context)
        for name, dependency in {
            "self": FactRef(link.context.target, link.context),
            "contract": contract_ref,
            "other_helper": FactRef(gray.helper_target(gray.GRAY_RELATION), link.context),
            "foreign": FactRef("SOME_OTHER_FACT", gray.cut_context(ENV)),
        }.items():
            with self.subTest(case=name):
                conditional = helper_link(dependencies=(Dependency(dependency),))
                # The native verdict itself still looks like a proof.
                self.assertIs(conditional.evidence.verdict(), FactStatus.CONDITIONAL)
                with self.assertRaises(ValueError) as caught:
                    transfer(contract=contract_proof(support=(conditional,)))
                self.assertIn("dependencies", str(caught.exception))
        dependent = replace(
            contract_proof(), evidence=replace(
                contract_proof().evidence, dependencies=(Dependency(contract_ref),),
            ),
        )
        with self.assertRaises(ValueError) as caught:
            transfer(contract=dependent)
        self.assertIn("dependencies", str(caught.exception))

    def test_a_contract_run_must_be_its_own_recorded_native_run(self):
        with self.assertRaises(ValueError) as caught:
            transfer(contract=contract_proof(run="/runs/some-other-run"))
        self.assertIn("run directory", str(caught.exception))
        self.assertEqual(
            transfer(contract=contract_proof()).contract.run, "/runs/provider-run",
        )

    def test_support_assumption_requires_a_validated_transfer(self):
        with self.assertRaises(ValueError):
            gray.support_assumption(None)
        certificate = transfer()
        with self.assertRaises(ValueError):
            gray.support_assumption(replace(certificate, host_predicate="dut.bad == 1'b0"))


class HelperAdmissionTests(unittest.TestCase):
    """The provider helper vocabulary of the M1 inner lane."""

    MASK = "c.flip_mask != 24'h000000"

    def admit(self, expression=None, **changes):
        arguments = {
            "candidate_id": "h_mask", "rationale": "Blocks the recorded step.",
            "signals": None,
        }
        arguments.update(changes)
        return gray.admit_helper(expression or self.MASK, **arguments)

    def test_a_provider_internal_invariant_is_admitted_with_its_own_channel(self):
        candidate = self.admit()
        self.assertEqual(candidate.expression, self.MASK)
        self.assertEqual(candidate.signals, ("c.flip_mask",))
        self.assertEqual(candidate.origin, gray.HELPER_RESPONSE_ORIGIN)
        self.assertEqual(candidate.discovery, gray.HELPER_RESPONSE_DISCOVERY)
        self.assertEqual(gray.readmit_helper(candidate), candidate)
        self.assertEqual(
            gray.readmit_helper_record({
                "candidate_id": candidate.candidate_id, "expression": candidate.expression,
                "signals": list(candidate.signals), "origin": candidate.origin,
                "discovery": candidate.discovery, "rationale": candidate.rationale,
            }),
            candidate,
        )
        self.assertNotEqual(candidate.origin, gray.RESPONSE_ORIGIN)

    def test_the_helper_roster_is_the_pinned_provider_interface(self):
        self.assertEqual(gray.HELPER_VOCABULARY, (
            "rst", "step", "binary_count", "gray_count", "b.count", "c.count",
            "c.flip_mask", "c.lower_one_seen",
        ))
        widths = {name: width for name, width, _ in gray.HELPER_SIGNALS}
        self.assertEqual(widths["c.flip_mask"], gray.WIDTH)
        self.assertEqual(widths["c.lower_one_seen"], 1)
        kinds = {name: kind for name, _, kind in gray.HELPER_SIGNALS}
        self.assertEqual(kinds["b.count"], "provider_internal_state_vector")
        self.assertEqual(kinds["rst"], "free_primary_input")
        refused = dict(gray.HELPER_REFUSED)
        for name in ("clk", "shadow_count", "bad", COUNTER_TARGET,
                     f"{gray.GROUP_INSTANCES[1]}.{gray.UNDRIVEN_LEAF}"):
            self.assertIn(name, refused)
        self.assertIn("No alias", gray.HELPER_NO_ALIAS_NOTE)

    def test_consumer_host_and_undriven_names_are_refused(self):
        for name, expression in {
            "host_path": "dut.binary_count == binary_count",
            "consumer_shadow": "shadow_count == binary_count",
            "consumer_failure": "!bad",
            "undriven": "c.bit_index == 24'h000000",
            "clock": "clk == 1'b1",
            "observer": "first_sample == 1'b0",
            "bit_select": "c.flip_mask[0] == 1'b1",
            "property_identifier": f"{COUNTER_TARGET} == 1'b1",
            "unknown_instance": "s.count == binary_count",
        }.items():
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    self.admit(expression)

    def test_a_forged_channel_id_or_signal_set_is_refused(self):
        with self.assertRaises(ValueError):
            self.admit(candidate_id="c_mask")
        with self.assertRaises(ValueError):
            self.admit(origin=gray.RESPONSE_ORIGIN)
        with self.assertRaises(ValueError):
            self.admit(discovery=gray.HANDWRITTEN)
        with self.assertRaises(ValueError):
            self.admit(rationale=" ")
        with self.assertRaises(ValueError):
            self.admit(signals=["c.count"])
        with self.assertRaises(ValueError):
            self.admit("24'h000001 != 24'h000000")
        with self.assertRaises(ValueError):
            gray.readmit_helper(gray.stage_candidate("gray_relation"))
        with self.assertRaises(ValueError):
            gray.readmit_helper_record({"expression": self.MASK})

    def test_a_generated_helper_link_transfers_only_under_its_own_provenance(self):
        candidate = self.admit()
        context = replace(
            gray.group_context(ENV, gray.contract_target(gray.stage_candidate("gray_relation"))),
            target=gray.helper_target(candidate.expression),
        )
        link = gray.HelperLink(
            candidate.expression, None, "/runs/helper-run", context,
            evidence(context, gray.HELPER_KIND, run="helper-run"), candidate,
        )
        certificate = transfer(contract=contract_proof(support=(link,)))
        self.assertEqual(certificate.contract.support, (link,))
        self.assertEqual(certificate.contract.group.assume_tails, ("DEPENDENCY_0",))
        self.assertEqual(gray.helper_assumptions((link,)),
                         (("DEPENDENCY_0", candidate.expression),))
        self.assertNotIn("flip_mask", certificate.host_predicate)
        for name, broken in {
            "claimed_template": replace(link, template="gray_relation"),
            "changed_expression": replace(link, expression="c.count == binary_count"),
            "forged_candidate": replace(
                link, candidate=replace(candidate, origin=gray.RESPONSE_ORIGIN)),
            "unadmitted_candidate": replace(
                link, candidate=replace(candidate, expression="shadow_count == 24'h000000")),
        }.items():
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    transfer(contract=contract_proof(support=(broken,)))
        with self.assertRaises(ValueError):
            gray.helper_assumptions(())
        with self.assertRaises(ValueError):
            gray.helper_assumptions(("DEPENDENCY_0",))


class DriverContractTests(unittest.TestCase):
    """The driver's declared limits and recorded commands, without any Jasper run."""

    def test_declared_per_query_limits_are_recorded_not_claimed_as_fairness(self):
        self.assertEqual(run_cut.LIMITS, {
            "cut_seconds": 5, "anchor_seconds": 5, "replay_seconds": 5,
            "provider_seconds": 15, "conditional_seconds": 5,
        })
        self.assertEqual(run_cut.M1_LIMITS, {
            "sst_seconds": 15, "helper_seconds": 15, "contract_retry_seconds": 15,
        })
        self.assertFalse(set(run_cut.LIMITS) & set(run_cut.M1_LIMITS))
        self.assertGreater(run_cut.WATCHDOG_MARGIN, max(run_cut.M1_LIMITS.values()))
        self.assertGreater(run_cut.WATCHDOG_MARGIN, max(run_cut.LIMITS.values()))
        self.assertIn("not a fairness measurement", run_cut.__doc__)

    def test_cut_commands_keep_the_original_roster_and_import_only_the_contract(self):
        case = object.__new__(run_cut.GrayCutCase)
        target = '"<embedded>::m2_cut_host.dut.P"'
        plain = case.cut_commands(target, gray.CUT_KIND, 5, None, export=True)
        self.assertEqual(plain[0], f"gray_require_original_roster {target}")
        self.assertIn("gray_require_tails assume {}", plain)
        self.assertEqual(plain[3], f"gray_cut \"m2_cut_host\" {target}")
        self.assertNotIn("assume -name", "\n".join(plain))
        self.assertIn(f"civ::prove {target} {gray.CUT_KIND} -prefer_shortest -time_limit 5s", plain)
        self.assertIn("gray_export_witness", "\n".join(plain))
        certificate = transfer()
        conditional = case.cut_commands(target, gray.CONDITIONAL_KIND, 5, certificate, export=False)
        self.assertIn(
            "assume -name DEPENDENCY_0 {" + certificate.host_predicate + "}", conditional,
        )
        self.assertIn("gray_require_tails assume {DEPENDENCY_0}", conditional)
        self.assertNotIn("gray_export_witness", "\n".join(conditional))
        self.assertNotIn("(rst)", "\n".join(conditional))

    def test_contract_commands_create_exactly_one_assert_in_the_group(self):
        case = object.__new__(run_cut.GrayCutCase)
        candidate = gray.stage_candidate("gray_relation")
        target = gray.contract_target(candidate)
        commands = case.contract_commands(candidate, target, f'"{target}"', gray.CONTRACT_KIND, 15)
        self.assertEqual(commands[0], "gray_require_original_roster {}")
        self.assertIn(f'set created [assert -name "{target}" {{{candidate.expression}}}]', commands)
        self.assertIn(f"gray_require_tails assert {{{target}}}", commands)
        self.assertIn(f'civ::prove "{target}" {gray.CONTRACT_KIND} -time_limit 15s', commands)
        self.assertNotIn("m2_cut_host", "\n".join(commands))


if __name__ == "__main__":
    unittest.main()
