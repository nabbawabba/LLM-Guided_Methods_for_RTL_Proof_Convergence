"""Offline tests for the hierarchy-only pilot. A fake launcher stands in for Jasper.

The fake reads each generated phase script and emits the event shapes the pinned
loader emits; its verdicts are scripted per test. Nothing here is native evidence.
"""

import contextlib
import hashlib
import io
import json
from pathlib import Path
import re
import tempfile
import unittest

from civ import generation
from civ import hierarchy_pilot as hp


CLOCK = "clocks clk configuration {{clk clk 1 1}} none false clock_declared true"
ORIGINALS = {
    "hier_top": [f"hier_top.{n}" for n in ("P_CORR", "P_FALSE", "P_TRUE")],
    "hier_host": [f"hier_host.dut.{n}" for n in ("P_CORR", "P_FALSE", "P_TRUE")],
    "hier_b_provider": [],
}
WIDTHS = {"clk": 1, "rst": 1, "en": 1, "first_sample": 1, "pb": 2, "pc": 2, "err": 1, "ph": 2}
LEGAL = hp.SEEDED_DIR / "c-legal.json"
WEAK = hp.SEEDED_DIR / "c-weak.json"
FALSE = hp.SEEDED_DIR / "c-false.json"
EMPTY = hp.SEEDED_DIR / "c-empty.json"

# Abstract-consumer CEX of P_TRUE: the free cut output shows 3, err latches next.
TRUE_CEX = [
    {"rst": 0, "en": 1, "first_sample": 1, "dut.pb": 3, "dut.pc": 0, "dut.err": 0},
    {"rst": 0, "en": 0, "first_sample": 0, "dut.pb": 0, "dut.pc": 1, "dut.err": 1},
]
# P_FALSE fails in the initialized frame itself.
FALSE_CEX = [{"rst": 0, "en": 1, "first_sample": 1, "dut.pb": 0, "dut.pc": 0, "dut.err": 0}]
CORR_CEX = [{"rst": 0, "en": 0, "first_sample": 1, "dut.pb": 1, "dut.pc": 0, "dut.err": 0}]
PROVIDER_CEX = [{"rst": 0, "en": 1, "ph": 0}, {"rst": 0, "en": 1, "ph": 1}, {"rst": 0, "en": 0, "ph": 2}]
TOP_FALSE_CEX = [{"rst": 0, "en": 1, "pb": 0, "pc": 0, "err": 0}]
HELPER = "pb != 2'h3 && pc != 2'h3"


def width(name):
    return WIDTHS[name.split(".")[-1]]


def make_vcd(top, names, frames):
    codes = {name: chr(ord("a") + index) for index, name in enumerate(names)}

    def var(name, leaf):
        bits = width(name)
        suffix = f" [{bits - 1}:0]" if bits > 1 else ""
        return f"$var wire {bits} {codes[name]} {leaf}{suffix} $end"

    lines = ["$timescale 1ns $end", f"$scope module {top} $end"]
    lines += [var(name, name) for name in names if "." not in name]
    nested = {}
    for name in names:
        if "." in name:
            prefix, leaf = name.split(".", 1)
            nested.setdefault(prefix, []).append(var(name, leaf))
    for prefix, rows in nested.items():
        lines += [f"$scope module {prefix} $end", *rows, "$upscope $end"]
    lines += ["$upscope $end", "$enddefinitions $end"]
    for index, frame in enumerate(frames):
        lines += [f"#{2 * index}", f"1{codes['clk']}"]
        for name in names:
            if name != "clk":
                value = frame[name]
                if isinstance(value, str):   # raw VCD bits, e.g. "1x" or a left-extended "1"
                    lines.append(f"b{value} {codes[name]}" if width(name) > 1 else f"{value}{codes[name]}")
                else:
                    lines.append(f"b{value:b} {codes[name]}" if width(name) > 1 else f"{value}{codes[name]}")
        lines += [f"#{2 * index + 1}", f"0{codes['clk']}"]
    return "\n".join(lines) + "\n"


def context(phase, asserts=(), assumes=(), covers=(), stopats=()):
    return {"event": "hier_context", "phase": phase, "clock_config": CLOCK, "task_clock": "",
            "fastest_clocks": "clk", "asserts": " ".join(sorted(asserts)),
            "assumes": " ".join(sorted(assumes)), "covers": " ".join(sorted(covers)),
            "stopats": " ".join(stopats), "stopats_user": " ".join(stopats), "env_stopats": "",
            "free_signals": " ".join(("clk", "en", "rst", *stopats))}


# Scripted cover statuses, by property name, that a correct native run would report.
COVER_DEFAULTS = {hp.ANCHOR_RESET: "covered", hp.RST_HELD_LOW: "unreachable",
                  hp.CUT_FREED: "covered", hp.CUT_RETAINED: "unreachable"}
# Mock blocking-gate statuses by query suffix: the witness is feasible and every
# candidate excludes it, unless a test queues otherwise. These are mocks, not native results.
GATE_DEFAULTS = {"BASE": "covered", "RST": "unreachable", "JOINT": "unreachable",
                 "C0": "unreachable", "H0": "unreachable", "H1": "unreachable"}
MOCK_STATE_BITS = {"hier_top": 5, "hier_host": 6, "hier_b_provider": 2}


def instance(name, module, inputs, outputs, parameters=""):
    return {"event": "hier_instance", "instance": name, "module": module, "inputs": inputs,
            "outputs": outputs, "parameters": parameters}


def signal(name, bits, equiv, port_type=""):
    return {"event": "hier_signal", "name": name, "width": str(bits), "equiv": equiv,
            "port_type": port_type}


def host_metadata():
    return [
        instance("dut", "hier_top", "clk rst en", "err"),
        instance("anchor", "hier_first_sample", "clk rst", "first_sample"),
        instance("dut.b", "hier_phase", "clk rst en", "ph", "MOD"),
        signal("dut.pb", 2, "dut.pb dut.b.ph dut.w.pb"),
        signal("dut.b.ph", 2, "dut.pb dut.b.ph dut.w.pb", "output"),
        signal("dut.b.en", 1, "en dut.en dut.b.en dut.c.en", "input"),
        signal("first_sample", 1, "first_sample anchor.first_sample", "output"),
    ]


def provider_metadata():
    return [
        instance("b", "hier_phase", "clk rst en", "ph", "MOD"),
        signal("ph", 2, "ph b.ph", "output"),
        signal("b.ph", 2, "ph b.ph", "output"),
        signal("b.en", 1, "en b.en", "input"),
    ]


def prop(name, kind, status, length=None):
    reason = {"undetermined": "time_limit"}.get(status, status)
    event = {"event": "property", "property": name, "query_kind": kind, "raw_reason": reason,
             "status": status, "validity_status": status, "target_bound": "0", "sst": "0",
             "helper": "0"}
    if status in ("cex", "covered"):
        event.update(trace_id="1", trace_length=str(length or 1))
    return event


class FakeJasper:
    """Scripted stand-in for runner.run; records every generated script."""

    def __init__(self, root, **queues):
        self.root = Path(root)
        self.queues = {key: list(value) for key, value in queues.items()}
        self.scripts = []
        self.mutate = {}

    def __call__(self, script, label, timeout, jobs, workspace_root):
        script = Path(script)
        text = script.read_text()
        purpose = script.stem.split("-", 1)[1]
        self.scripts.append((purpose, text))
        (self.root / "runs").mkdir(exist_ok=True)
        run_dir = Path(tempfile.mkdtemp(prefix=f"run-{len(self.scripts):03d}-", dir=self.root / "runs"))
        (run_dir / "manifest.json").write_text(json.dumps({
            "script": str(script.resolve()), "hostname": "fake-host", "queue_seconds": 0.0,
            "script_sha256": hashlib.sha256(script.read_bytes()).hexdigest()}))
        (run_dir / hp.REPORT).write_text(json.dumps({"version": "fake-2024.12"}))
        events = self.events(purpose, text, run_dir)
        if purpose in self.mutate:
            events = self.mutate[purpose](events)
        result = {"run_id": run_dir.name, "run_dir": str(run_dir), "outcome": "completed",
                  "returncode": 0, "error": None, "elapsed_seconds": 1.5, "events": events,
                  "sources_changed": False, "artifact_errors": [], "retained_slot": None}
        # The shared runner persists the same summary as result.json in its run directory.
        (run_dir / "result.json").write_text(json.dumps(result))
        return result

    def events(self, purpose, text, run_dir):
        # Initialized phases use hier_setup; the gate's uninitialized contexts elaborate directly.
        top = (re.search(r"^hier_setup (\S+)$", text, re.M) or re.search(r"^elaborate -top (\S+)$", text, re.M)).group(1)
        asserts = ORIGINALS[top] + re.findall(r"^assert -name (\S+)", text, re.M)
        assumes = re.findall(r"^assume -name (\S+)", text, re.M)
        covers = re.findall(r"^cover -name (\S+)", text, re.M)
        events = []
        if top == "hier_host":
            events += [context("host", ORIGINALS[top]), *host_metadata()]
        if "hier_cut dut.b" in text:
            events += [context("precut", asserts, assumes, covers),
                       context("postcut", asserts, assumes, covers, stopats=("dut.b",))]
        if "hier_context replay" in text:
            events.append(context("replay", ORIGINALS[top], covers=covers))
        if "hier_context full" in text:
            events.append(context("full", asserts, assumes, covers))
        if "hier_context provider" in text:
            events += [*provider_metadata(), context("provider", asserts, assumes, covers)]
        if "get_reset_info" in text:
            # Mock readback: every listed state bit is X (the native shape probe v2 B checks).
            for bit in range(MOCK_STATE_BITS[top]):
                events += [{"event": kind, "signal": f"s{bit}", "value": "X"} for kind in ("blk_init_x", "blk_init_all")]
        if purpose == "blocking_gate":
            # Mock gate verdicts by query suffix (BASE, C0, H0, JOINT, RST).
            statuses = dict(GATE_DEFAULTS, **(self.queues.get("gate") or [{}]).pop(0))
            for name, kind in re.findall(r"civ::prove (\S+) (\S+)", text):
                events.append(prop(name, kind, statuses[name.rsplit("_", 1)[1]]))
            return events
        if purpose in ("connected_replay", "cut_control"):
            queue = self.queues.get("replay" if purpose == "connected_replay" else purpose) or [{}]
            statuses = queue.pop(0)
            if isinstance(statuses, str):
                statuses = {"replay": statuses}
            for name, kind in re.findall(r"civ::prove (\S+) (\S+)", text):
                key = name if name in COVER_DEFAULTS else "replay"
                events.append(prop(name, kind, statuses.get(key, COVER_DEFAULTS.get(key))))
            return events
        if purpose == "sst_cti":
            # helper_flow.SST_QUERY records query_kind sst and emits one SST-tagged trace.
            spec = (self.queues.get("sst") or [{}]).pop(0)
            name = re.search(r"^set target \{(\S+)\}$", text, re.M).group(1)
            event = prop(name, "sst", spec.get("status", "cex"))
            event.update(sst=spec.get("sst", "1"), trace_id="1", trace_length="2")
            events.append(event)
            for _ in range(spec.get("traces", 1)):
                (run_dir / "cti.vcd").write_text(make_vcd(top, ["clk", "rst", "en"], [{"rst": 0, "en": 1}] * 2))
                events.append({"event": "trace", "trace_id": "1", "tag": spec.get("tag", "SST"),
                               "waveform": "cti.vcd"})
            names = re.search(r"foreach civ_sig \{(.*?)\}", text).group(1).split()
            if spec.get("signals", True):
                # Mock CTI projection: all zero, with err (where present) violated at the last frame.
                frames = spec.get("frames") or [{n: int(last and n.split(".")[-1] == "err") for n in names
                                                 if n != "clk"} for last in (False, True)]
                (run_dir / "cti-signals.vcd").write_text(make_vcd(top, names, frames))
                events.append({"event": "hier_sst_signals", "trace_id": "1", "waveform": "cti-signals.vcd",
                               "length": "2"})
            return events
        queue = "cut" if purpose.startswith("abstract_consumer") else purpose.split("_")[0]
        status, frames = self.queues[queue].pop(0)
        name, kind = re.search(r"civ::prove (\S+) (\S+)", text).groups()
        events.append(prop(name, kind, status, len(frames) if frames else None))
        export = re.search(r"hier_export (\S+) (\S+) \{(.*?)\}", text)
        if status == "cex" and export:
            stem, names = export.group(2), export.group(3).split()
            (run_dir / f"{stem}.vcd").write_text(make_vcd(top, names, frames))
            events.append({"event": "hier_trace", "property": name, "trace_id": "1", "tag": "",
                           "waveform": f"{stem}.vcd"})
        return events


def run(argv, fake):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        hp.main(argv, launcher=fake)
    return json.loads(out.getvalue())


class FlowCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def job(self, name="job"):
        return str(self.root / "jobs" / name)

    def start(self, fake, target="P_TRUE", *extra, name="job"):
        return run(["start", "--job", self.job(name), "--target", target, "--route", "natural", *extra], fake)

    def resume(self, fake, response, origin="seeded-control:test", name="job"):
        pending = json.loads((Path(self.job(name)) / hp.STATE).read_text())["pending"]
        return run(["resume", "--job", self.job(name), "--response", str(response),
                    "--request-sha256", pending["sha256"], "--response-origin", origin], fake)

    def purposes(self, fake):
        return [purpose for purpose, _ in fake.scripts]


class TestImportedTree(unittest.TestCase):
    def test_pilot_is_imported_from_this_checkout(self):
        # Guards against a stale PYTHONPATH or cwd importing another checkout's module.
        here = Path(__file__).resolve().parents[1]
        self.assertEqual(Path(hp.__file__).resolve().parents[2], here)


class TestExpressions(unittest.TestCase):
    def test_admits_reviewed_grammar(self):
        for text in ("ph != 2'h3", "en || ph != 2'h3", "(ph >> 1) == 2'h1", "~ph == 2'h0",
                     "!(en && ph == 2'b00)"):
            hp.admit(text, hp.CONTRACT_VOCABULARY)

    def test_refuses_outside_grammar_or_widths(self):
        for text in ("ph != 3", "ph == en", "ph", "pc != 2'h3", "$past(ph)", "ph != 2'h4",
                     "ph != 3'h3", "ph >> 2 == 2'h0", "ph != 2'h3;", "ph != 2'd3", "ph |-> en",
                     "(ph != 2'h3", "ph != 2'h3)", "", "b.ph != 2'h3"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                hp.admit(text, hp.CONTRACT_VOCABULARY)

    def test_evaluates_with_sv_precedence(self):
        weak = hp.admit("en || ph != 2'h3", hp.CONTRACT_VOCABULARY)
        self.assertFalse(weak.holds({"en": 0, "ph": 3}))
        self.assertTrue(weak.holds({"en": 1, "ph": 3}))
        self.assertTrue(hp.admit("~ph == 2'h0", hp.CONTRACT_VOCABULARY).holds({"en": 0, "ph": 3}))
        self.assertTrue(hp.admit("ph >> 1 == 2'h1", hp.CONTRACT_VOCABULARY).holds({"en": 0, "ph": 2}))

    def test_renames_token_by_token(self):
        expression = hp.admit("!(en && pb == 2'h0)", hp.TOP_VOCABULARY)
        self.assertEqual(expression.render(), "!(en && pb == 2'h0)")
        self.assertEqual(expression.render(hp.HOST_NAMES), "! ( dut.en && dut.pb == 2'h0 )")

    def test_targets_have_separate_identities(self):
        true, false = hp.make_target("P_TRUE"), hp.make_target("P_FALSE")
        helper = hp.make_target("H", HELPER, "seeded-control")
        self.assertEqual(true.native(hp.TOP), "hier_top.P_TRUE")
        self.assertEqual(false.native(hp.HOST), "hier_host.dut.P_FALSE")
        self.assertTrue(helper.name.startswith("HIER_H_"))
        self.assertEqual(helper.native(hp.HOST), helper.name)
        with self.assertRaises(hp.Refused):
            hp.make_target("H", HELPER, "")
        with self.assertRaises(hp.Refused):
            hp.make_target("H", "b.ph != 2'h3", "seeded-control")


class TestSources(unittest.TestCase):
    def test_pins_and_review(self):
        for name, sha in hp.SOURCE_PINS.items():
            self.assertEqual(hp.sha_file(hp.FIXTURE / name), sha, name)
        texts = {name: (hp.FIXTURE / name).read_text() for name in (hp.DESIGN, hp.WRAPPERS)}
        hp.review_sources(texts)
        changed = dict(texts, **{hp.WRAPPERS: texts[hp.WRAPPERS].replace(".MOD(3)", ".MOD(4)")})
        with self.assertRaises(hp.Refused):
            hp.review_sources(changed)

    def test_seeded_controls_are_labeled(self):
        for path in (LEGAL, WEAK, FALSE):
            record = json.loads(path.read_text())["candidates"][0]
            self.assertIn("Seeded deterministic control", record["rationale"])
            self.assertTrue(record["id"].startswith("c_seeded_"))


class TestTrace(unittest.TestCase):
    def test_reads_rising_edges_and_left_extends_vectors(self):
        text = make_vcd("hier_host", list(hp.HOST_TRACE), TRUE_CEX)
        samples = hp.read_trace(text, "hier_host", hp.HOST_TRACE, 2)
        self.assertEqual(samples[0]["dut.pb"], 3)
        self.assertEqual(samples[1]["dut.pc"], 1)
        hp.check_cut_samples(samples, hp.make_target("P_TRUE"))

    def test_refuses_malformed_traces(self):
        text = make_vcd("hier_host", list(hp.HOST_TRACE), TRUE_CEX)
        with self.assertRaises(ValueError):
            hp.read_trace(text, "hier_host", hp.HOST_TRACE, 3)
        missing = make_vcd("hier_host", [n for n in hp.HOST_TRACE if n != "dut.pc"], TRUE_CEX)
        with self.assertRaises(ValueError):
            hp.read_trace(missing, "hier_host", hp.HOST_TRACE, 2)
        with self.assertRaises(ValueError):
            hp.read_trace(text.replace("$enddefinitions $end", ""), "hier_host", hp.HOST_TRACE, 2)
        unresolved = text.replace("b11 ", "bx1 ", 1)
        samples = hp.read_trace(unresolved, "hier_host", hp.HOST_TRACE, 2)
        with self.assertRaises(ValueError):
            hp.check_cut_samples(samples, hp.make_target("P_TRUE"))

    def test_refuses_invented_anchor_or_early_violation(self):
        target = hp.make_target("P_TRUE")
        late = [dict(TRUE_CEX[0], first_sample=0), TRUE_CEX[1]]
        with self.assertRaises(ValueError):
            hp.check_cut_samples(late, target)
        early = [dict(TRUE_CEX[0], **{"dut.err": 1}), TRUE_CEX[1]]
        with self.assertRaises(ValueError):
            hp.check_cut_samples(early, target)

    def test_replay_cover_pins_cut_outputs_and_endpoint(self):
        cover = hp.replay_cover(hp.make_target("P_TRUE"), TRUE_CEX)
        self.assertEqual(cover, "(!rst && first_sample && dut.pb == 2'h3) ##1 "
                                "(!rst && !first_sample && dut.pb == 2'h0 && !(! dut.err))")
        self.assertNotIn("dut.en", cover)


class TestCoreFlow(FlowCase):
    def test_true_p_through_seeded_legal_contract(self):
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX), ("proven", None)],
                          replay=["unreachable"], provider=[("proven", None)])
        first = self.start(fake)
        self.assertEqual(first["phase"], "awaiting_contract", first)
        request = Path(first["pending_request"]["path"]).read_bytes()
        payload = json.loads(request)
        self.assertIsNotNone(generation.contract_dialect(
            generation.GenerationRequest(request, 1, generation.CONTRACT_CANDIDATES)))
        self.assertEqual(payload["context"]["connected_replay"]["anchor_controls"],
                         {hp.ANCHOR_RESET: "covered", hp.RST_HELD_LOW: "unreachable"})
        self.assertEqual(payload["context"]["cut"]["semantic_control"], hp.CUT_EXPECTED)
        final = self.resume(fake, LEGAL)
        self.assertEqual(final["outcome"], "q_proved_under_certified_contracts")
        self.assertEqual(self.purposes(fake), ["cut_control", "abstract_consumer", "connected_replay",
                                               "blocking_gate", "provider_contract",
                                               "abstract_consumer_conditional"])
        control, gate, provider, conditional = (fake.scripts[i][1] for i in (0, 3, 4, 5))
        self.assertIn("cover -name HIER_CUT_FREED {dut.pb == 2'h3}", control)
        self.assertNotIn("assume -name", control)
        # The C gate: the same initialized cut and anchors, the free cut inputs pinned per
        # frame, C at every in-window frame, the target violation at the last frame.
        self.assertIn("hier_setup hier_host", gate)
        self.assertIn("hier_cut dut.b", gate)
        self.assertNotIn("assume -name", gate)
        self.assertIn("cover -name CIV_BLK_C_BASE {(!rst && first_sample && dut.pb == 2'b11 && en == 1'b1) ##1 "
                      "(!rst && !first_sample && dut.pb == 2'b00 && en == 1'b0 && (!(! dut.err)))}", gate)
        self.assertIn("cover -name CIV_BLK_C_C0 {(!rst && first_sample && dut.pb == 2'b11 && en == 1'b1 && "
                      "(dut.pb != 2'h3)) ##1 (!rst && !first_sample && dut.pb == 2'b00 && en == 1'b0 && "
                      "(dut.pb != 2'h3) && (!(! dut.err)))}", gate)
        self.assertIn("cover -name CIV_BLK_CTL_RST {rst}", gate)
        self.assertIn("hier_setup hier_b_provider", provider)
        self.assertRegex(provider, r"assert -name HIER_C_[0-9a-f]{16} \{ph != 2'h3\}")
        self.assertIn("assume -name HIER_SUPPORT_0 {dut.pb != 2'h3}", conditional)
        self.assertIn("hier_cut dut.b", conditional)
        certificate = json.loads((Path(self.job()) / hp.CERTIFICATE).read_text())
        self.assertEqual(certificate["contracts"][0]["source_class"], "seeded_deterministic_control")
        self.assertEqual(certificate["open_assumptions"], [])
        self.assertEqual(certificate["cut_control"]["statuses"], hp.CUT_EXPECTED)
        self.assertEqual(final["accumulated_call_seconds"], 9.0)
        progress = json.loads((Path(self.job()) / hp.STATE).read_text())["accepted"][0]["progress"]
        self.assertTrue(progress["excluded"])
        self.assertEqual(final["mechanism_overhead_call_seconds"], [1.5])
        self.assertEqual(final["target_role"], "true control; expected proved")
        calls = [json.loads(line) for line in (Path(self.job()) / hp.CALLS).read_text().splitlines()]
        self.assertTrue(all(call["engine_jobs"] == 1 and call["hostname"] == "fake-host" for call in calls))
        self.assertEqual([call["role"] for call in calls][:2], ["mechanism_overhead_control", "proof_task"])

    def test_false_contract_is_rejected_not_imported(self):
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX)], replay=["unreachable"],
                          provider=[("cex", PROVIDER_CEX)])
        self.start(fake)
        report = self.resume(fake, FALSE)
        self.assertIsNone(report["outcome"])
        self.assertEqual(report["phase"], "awaiting_contract")
        self.assertEqual(report["accepted"], [])
        self.assertEqual(report["rejected"][0]["status"], "refuted_in_provider")
        second = json.loads(Path(report["pending_request"]["path"]).read_text())
        attempt = second["context"]["prior_attempts"][0]
        self.assertEqual(attempt["provider_counterexample"][-1]["ph"], 2)
        self.assertNotIn("abstract_consumer_conditional", self.purposes(fake))

    def test_weak_contract_refines_then_legal_contract_closes(self):
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX), ("cex", TRUE_CEX), ("proven", None)],
                          replay=["unreachable", "unreachable"],
                          provider=[("proven", None), ("proven", None)])
        self.start(fake)
        report = self.resume(fake, WEAK)
        self.assertEqual(report["phase"], "awaiting_contract")
        self.assertEqual(report["accepted"], ["en || ph != 2'h3"])
        final = self.resume(fake, LEGAL, origin="claude-cli:claude-opus-5-5:test-double")
        self.assertEqual(final["outcome"], "q_proved_under_certified_contracts")
        last = fake.scripts[-1][1]
        self.assertIn("assume -name HIER_SUPPORT_0 {dut.en || dut.pb != 2'h3}", last)
        self.assertIn("assume -name HIER_SUPPORT_1 {dut.pb != 2'h3}", last)

    def test_genuinely_false_target_is_refuted_by_connected_replay(self):
        fake = FakeJasper(self.root, cut=[("cex", FALSE_CEX)], replay=["covered"])
        report = self.start(fake, "P_FALSE")
        self.assertEqual(report["outcome"], "original_target_refuted")
        self.assertIsNone(report["pending_request"])
        replay = fake.scripts[2][1]
        self.assertIn("(!rst && first_sample && dut.pb == 2'h0 && !(! ( dut.en && dut.pb == 2'h0 )))",
                      replay)
        self.assertNotIn("assume -name", replay)
        self.assertNotIn("hier_cut", replay)

    def test_refuted_helper_does_not_refute_original_target(self):
        fake = FakeJasper(self.root, cut=[("cex", [dict(TRUE_CEX[0], **{"dut.pb": 0})])],
                          replay=["covered"])
        # Seeded H with no direct-H predecessor: only a forced diagnostic M2 core may run.
        report = self.start(fake, "H", "--h-expression", "pb != 2'h0", "--h-origin", "seeded-control",
                            "--arm", "M2", "--route", "forced_diagnostic")
        self.assertEqual(report["outcome"], "helper_refuted_p_unaffected")

    def test_failed_anchor_controls_leave_replay_unknown(self):
        for name, statuses in (("reset", {hp.ANCHOR_RESET: "unreachable", "replay": "unreachable"}),
                               ("rst", {hp.RST_HELD_LOW: "covered", "replay": "covered"})):
            with self.subTest(control=name):
                fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX)], replay=[statuses])
                self.assertEqual(self.start(fake, name=name)["outcome"], "unresolved_replay_unknown")

    def test_failed_cut_control_stops_before_any_q_query(self):
        for name, statuses in (("freed", {hp.CUT_FREED: "unreachable"}),
                               ("retained", {hp.CUT_RETAINED: "covered"})):
            with self.subTest(control=name):
                fake = FakeJasper(self.root, cut_control=[statuses])
                self.assertEqual(self.start(fake, name=name)["outcome"], "unresolved_cut_control_failed")
                self.assertEqual(self.purposes(fake), ["cut_control"])

    def test_fresh_absolute_job_with_missing_parents(self):
        fake = FakeJasper(self.root, cut=[("undetermined", None)])
        job = str(self.root / "missing" / "parents" / "job")
        report = run(["start", "--job", job, "--target", "P_TRUE", "--route", "natural"], fake)
        self.assertEqual(report["outcome"], "unresolved_cut_pending")

    def test_pending_cut_stays_unresolved(self):
        fake = FakeJasper(self.root, cut=[("undetermined", None)])
        self.assertEqual(self.start(fake)["outcome"], "unresolved_cut_pending")

    def test_tool_error_or_unexpected_boundary_is_never_a_verdict(self):
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX)])
        fake.mutate["abstract_consumer"] = lambda events: events + [{"event": "tool_error", "message": "x"}]
        self.assertEqual(self.start(fake)["outcome"], "unresolved_cut_pending")
        fake = FakeJasper(self.root, cut=[("proven", None)])
        fake.mutate["abstract_consumer"] = lambda events: [
            dict(e, outputs="ph extra") if e.get("instance") == "dut.b" else e for e in events]
        self.assertEqual(self.start(fake, name="other")["outcome"], "unresolved_cut_pending")

    def test_missing_trace_export_is_pending(self):
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX)])
        fake.mutate["abstract_consumer"] = lambda events: [
            e for e in events if e.get("event") != "hier_trace"]
        self.assertEqual(self.start(fake)["outcome"], "unresolved_cut_pending")

    def test_correlation_target_stays_unresolved_with_per_instance_contract(self):
        fake = FakeJasper(self.root, cut=[("cex", CORR_CEX), ("cex", CORR_CEX)],
                          replay=["unreachable", "unreachable"], provider=[("proven", None)])
        self.start(fake, "P_CORR", "--max-rounds", "1")
        self.assertEqual(self.resume(fake, LEGAL)["outcome"], "unresolved_rounds_exhausted")

    def test_empty_or_inadmissible_responses(self):
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX)], replay=["unreachable"])
        self.start(fake)
        bad = self.root / "bad.json"
        bad.write_text(json.dumps({"candidates": [{"id": "c_bad", "expression": "pc != 2'h3",
                                                   "rationale": "x", "signals": ["pc"]}]}))
        report = self.resume(fake, bad)
        self.assertEqual(report["rejected"][0]["status"], "inadmissible")
        self.assertEqual(len(fake.scripts), 3)
        self.assertEqual(self.resume(fake, EMPTY)["outcome"], "unresolved_no_candidate")

    def test_resume_refuses_unbound_or_tampered_inputs(self):
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX)], replay=["unreachable"])
        self.start(fake)
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            run(["resume", "--job", self.job(), "--response", str(LEGAL), "--request-sha256", "0" * 64,
                 "--response-origin", "seeded-control"], fake)
        (Path(self.job()) / hp.DESIGN).write_text("// edited\n")
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.resume(fake, LEGAL)
        self.assertEqual(len(fake.scripts), 3)


class TestFullAndM2(FlowCase):
    def full(self, fake, target, name, *extra):
        return run(["full", "--job", self.job(name), "--target", target, "--route", "natural", *extra], fake)

    def test_b0_true_and_false_controls(self):
        fake = FakeJasper(self.root, b0=[("proven", None), ("cex", TOP_FALSE_CEX)])
        self.assertEqual(self.full(fake, "P_TRUE", "b0-true")["outcome"], "proved_full")
        self.assertEqual(self.full(fake, "P_FALSE", "b0-false")["outcome"], "original_target_refuted")
        self.assertIn("hier_setup hier_top", fake.scripts[0][1])
        self.assertNotIn("assume -name", fake.scripts[0][1])

    def test_m2_core_with_target_h_then_original_p(self):
        # H itself fails in the initialized frame once the cut output shows 3.
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX[:1]), ("proven", None)], replay=["unreachable"],
                          provider=[("proven", None)], p=[("proven", None)])
        run(["start", "--job", self.job("h"), "--target", "H", "--h-expression", HELPER, "--arm", "M2",
             "--h-origin", "seeded-control", "--route", "forced_diagnostic"], fake)
        self.assertEqual(self.resume(fake, LEGAL, name="h")["outcome"], "q_proved_under_certified_contracts")
        cut = fake.scripts[1][1]
        self.assertRegex(cut, r"assert -name HIER_H_[0-9a-f]{16} \{dut.pb != 2'h3 && dut.pc != 2'h3\}")
        final = self.full(fake, "P_TRUE", "p", "--assume-h-job", self.job("h"), "--arm", "M2")
        self.assertEqual(final["outcome"], "p_proved_under_certified_h")
        self.assertEqual(final["dependencies"][0]["job"], self.job("h"))
        self.assertIn("assume -name HIER_SUPPORT_0 {pb != 2'h3 && pc != 2'h3}", fake.scripts[-1][1])

    def test_direct_h_then_close(self):
        fake = FakeJasper(self.root, direct=[("proven", None)], p=[("proven", None)])
        self.full(fake, "H", "h", "--h-expression", HELPER, "--h-origin", "seeded-control", "--arm", "BH")
        self.assertEqual(self.full(fake, "P_TRUE", "p", "--assume-h-job", self.job("h"),
                                   "--arm", "BH")["outcome"], "p_proved_under_certified_h")

    def test_close_refuses_uncertified_or_non_helper_jobs(self):
        fake = FakeJasper(self.root, direct=[("undetermined", None)], b0=[("proven", None)])
        self.full(fake, "H", "h", "--h-expression", HELPER, "--h-origin", "seeded-control", "--arm", "M2")
        self.full(fake, "P_CORR", "corr")
        for source in ("h", "corr"):
            with self.subTest(source=source), self.assertRaises(SystemExit), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.full(fake, "P_TRUE", "p-" + source, "--assume-h-job", self.job(source), "--arm", "M2")
        self.assertEqual(len(fake.scripts), 2)


def edit_json(path, change):
    record = json.loads(Path(path).read_text())
    change(record)
    Path(path).write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")


def reseal(job):
    """Recompute the state's certificate hash, as an editor rewriting both files would."""
    data = (Path(job) / hp.CERTIFICATE).read_bytes()
    edit_json(Path(job) / hp.STATE, lambda s: s.update(certificate_sha256=hashlib.sha256(data).hexdigest()))


def refuses(test, call):
    with test.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
        call()


class TestResumeLinkage(FlowCase):
    """Persisted claims are edited while the old native results stay; imports must refuse."""

    def awaiting_round_two(self, name):
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX)] * 3, replay=["unreachable"] * 3,
                          provider=[("proven", None)] * 2)
        self.start(fake, name=name)
        self.resume(fake, WEAK, name=name)
        return fake, Path(self.job(name))

    def test_unedited_round_two_resumes(self):
        fake, _ = self.awaiting_round_two("clean")
        self.assertEqual(self.resume(fake, LEGAL, name="clean")["phase"], "awaiting_contract")

    def test_resume_refuses_edited_or_stale_claims(self):
        legal = "ph != 2'h3"

        def swap_expression(state):
            state["accepted"][0].update(text=legal, host_text="dut.pb != 2'h3",
                                        provider_target=hp.contract_name(legal))

        def retarget(state):
            state["target"] = hp.asdict(hp.make_target("P_CORR"))

        def relink_run(state):
            other = state["target_link"]
            state["accepted"][0]["provider"].update(run_id=other["run_id"], run_dir=other["run_dir"])
            state["accepted"][0]["provider_run_id"] = other["run_id"]

        def relink_script(state):
            state["accepted"][0]["provider"]["script"] = state["target_link"]["script"]

        mutations = {
            "accepted_expression": swap_expression,
            "accepted_host_text_only": lambda s: s["accepted"][0].update(host_text="dut.pb != 2'h3"),
            "target": retarget,
            "provider_run": relink_run,
            "provider_script": relink_script,
            "status": lambda s: s["accepted"][0].update(status="refuted_in_provider"),
            "time_limit": lambda s: s["settings"].update(time_limit=5.0),
        }
        for name, change in mutations.items():
            with self.subTest(mutation=name):
                fake, job = self.awaiting_round_two(name)
                before = len(fake.scripts)
                edit_json(job / hp.STATE, change)
                refuses(self, lambda: self.resume(fake, LEGAL, name=name))
                self.assertEqual(len(fake.scripts), before)

    def test_resume_refuses_changed_native_result(self):
        for name, change in (
                ("verdict", lambda r: [e.update(status="cex", validity_status="cex", raw_reason="cex",
                                                trace_id="1", trace_length="3")
                                       for e in r["events"] if e.get("event") == "property"]),
                ("cut_control", None)):
            with self.subTest(mutation=name):
                fake, job = self.awaiting_round_two(name)
                state = json.loads((job / hp.STATE).read_text())
                if change is None:
                    path = Path(state["cut_control"]["run_dir"]) / "result.json"
                    change = lambda r: [e.update(status="unreachable", validity_status="unreachable",
                                                 raw_reason="unreachable")
                                        for e in r["events"] if e.get("property") == hp.CUT_FREED]
                else:
                    path = Path(state["accepted"][0]["provider"]["run_dir"]) / "result.json"
                edit_json(path, change)
                before = len(fake.scripts)
                refuses(self, lambda: self.resume(fake, LEGAL, name=name))
                self.assertEqual(len(fake.scripts), before)

    def test_resume_refuses_incomplete_or_extra_pin_roster(self):
        mutations = {
            "omitted_design": lambda s: s["source_sha256"].pop(hp.DESIGN),
            "omitted_loader": lambda s: s["source_sha256"].pop(hp.LOADER),
            "empty": lambda s: s.update(source_sha256={}),
            "extra": lambda s: s["source_sha256"].update({"extra.sv": "0" * 64}),
        }
        for name, change in mutations.items():
            with self.subTest(mutation=name):
                fake, job = self.awaiting_round_two("pins-" + name)
                edit_json(job / hp.STATE, change)
                before = len(fake.scripts)
                refuses(self, lambda: self.resume(fake, LEGAL, name="pins-" + name))
                self.assertEqual(len(fake.scripts), before)
        for pinned in (hp.DESIGN, hp.WRAPPERS, hp.LOADER):
            with self.subTest(modified=pinned):
                name = "modified-" + pinned.replace(".", "-")
                fake, job = self.awaiting_round_two(name)
                with (job / pinned).open("a") as stream:
                    stream.write("\n")
                before = len(fake.scripts)
                refuses(self, lambda: self.resume(fake, LEGAL, name=name))
                self.assertEqual(len(fake.scripts), before)

    def test_cover_helper_flag_must_be_ordinary(self):
        def flag(names, value):
            def change(events):
                for event in events:
                    selected = (event.get("query_kind") == hp.REPLAY_KIND if names is None
                                else event.get("property") in names)
                    if event.get("event") == "property" and selected:
                        if value is None:
                            event.pop("helper", None)
                        else:
                            event["helper"] = value
                return events
            return change
        for value in (None, "1"):
            label = "missing" if value is None else value
            with self.subTest(control="cut", helper=label):
                fake = FakeJasper(self.root)
                fake.mutate["cut_control"] = flag({hp.CUT_FREED}, value)
                self.assertEqual(self.start(fake, name="cut-" + label)["outcome"],
                                 "unresolved_cut_control_failed")
            for names, what in (({hp.ANCHOR_RESET}, "anchor"), (None, "replay")):
                with self.subTest(control=what, helper=label):
                    fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX)], replay=["unreachable"])
                    fake.mutate["connected_replay"] = flag(names, value)
                    self.assertEqual(self.start(fake, name=f"{what}-{label}")["outcome"],
                                     "unresolved_replay_unknown")

    def test_resume_refuses_helper_flagged_cut_control_result(self):
        fake, job = self.awaiting_round_two("flagged")
        state = json.loads((job / hp.STATE).read_text())
        edit_json(Path(state["cut_control"]["run_dir"]) / "result.json",
                  lambda r: [e.update(helper="1") for e in r["events"] if e.get("property") == hp.CUT_RETAINED])
        before = len(fake.scripts)
        refuses(self, lambda: self.resume(fake, LEGAL, name="flagged"))
        self.assertEqual(len(fake.scripts), before)

    def proved_helper_job(self, name):
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX[:1]), ("proven", None)], replay=["unreachable"],
                          provider=[("proven", None)])
        run(["start", "--job", self.job(name), "--target", "H", "--h-expression", HELPER, "--arm", "M2",
             "--h-origin", "seeded-control", "--route", "forced_diagnostic"], fake)
        self.resume(fake, LEGAL, name=name)
        return Path(self.job(name))

    def close(self, name, helper_job):
        fake = FakeJasper(self.root, p=[("proven", None)])
        call = lambda: run(["full", "--job", self.job(name), "--target", "P_TRUE", "--route", "forced_diagnostic",
                            "--arm", "M2", "--assume-h-job", str(helper_job)], fake)
        return fake, call

    def test_close_accepts_unedited_helper(self):
        _, call = self.close("p-clean", self.proved_helper_job("h-clean"))
        self.assertEqual(call()["outcome"], "p_proved_under_certified_h")

    def test_close_refuses_edited_helper_claims(self):
        other = hp.asdict(hp.make_target("H", "pb != 2'h3", "seeded-control"))

        def both_targets(job):
            edit_json(job / hp.CERTIFICATE, lambda c: c.update(target=other))
            edit_json(job / hp.STATE, lambda s: s.update(target=other))
            reseal(job)

        def final_run(job):
            state = json.loads((job / hp.STATE).read_text())
            control = state["cut_control"]
            edit_json(job / hp.CERTIFICATE, lambda c: c["final_run"].update(
                run_id=control["run_id"], run_dir=control["run_dir"]))
            reseal(job)

        def dependency(job):
            state = json.loads((job / hp.STATE).read_text())
            link = state["target_link"]

            def change(record, key):
                for contract in record[key]:
                    contract["provider"].update(run_id=link["run_id"], run_dir=link["run_dir"])
                    contract["provider_run_id"] = link["run_id"]
            edit_json(job / hp.CERTIFICATE, lambda c: change(c, "contracts"))
            edit_json(job / hp.STATE, lambda s: change(s, "accepted"))
            reseal(job)

        def contract_text(job):
            legal = "ph != 2'h3 || en"
            update = {"text": legal, "host_text": "dut.pb != 2'h3 || dut.en",
                      "provider_target": hp.contract_name(legal)}
            edit_json(job / hp.CERTIFICATE, lambda c: c["contracts"][0].update(update))
            edit_json(job / hp.STATE, lambda s: s["accepted"][0].update(update))
            reseal(job)

        mutations = {
            "state_target_only": lambda job: edit_json(job / hp.STATE, lambda s: s.update(target=other)),
            "both_targets_resealed": both_targets,
            "final_run_resealed": final_run,
            "provider_dependency_resealed": dependency,
            "contract_text_resealed": contract_text,
            "certificate_unsealed": lambda job: edit_json(job / hp.CERTIFICATE,
                                                          lambda c: c.update(claim="edited")),
        }
        for name, mutate in mutations.items():
            with self.subTest(mutation=name):
                helper_job = self.proved_helper_job("h-" + name)
                mutate(helper_job)
                fake, call = self.close("p-" + name, helper_job)
                refuses(self, call)
                self.assertEqual(fake.scripts, [])


FIXTURE_ORIGIN = "test-fixture:not-model-output"


class TestHelperFlows(FlowCase):
    """BH/M2 SST -> bound H, and M1 consumer-local H. Helper responses are test fixtures."""

    def state(self, name):
        return json.loads((Path(self.job(name)) / hp.STATE).read_text())

    def response(self, *expressions):
        path = self.root / f"helper-{len(list(self.root.glob('helper-*.json')))}.json"
        vocabulary = set(hp.TOP_VOCABULARY) | set(hp.PROVIDER_VOCABULARY)
        path.write_text(json.dumps({"candidates": [
            {"id": f"h_fixture_{i}", "expression": text, "rationale": "test fixture, not model output",
             "signals": sorted(set(re.findall(r"[a-z]+", text)) & vocabulary)}
            for i, text in enumerate(expressions)]}))
        return path

    def full(self, fake, name, target="P_TRUE", arm="BH", *extra):
        return run(["full", "--job", self.job(name), "--target", target, "--route", "natural",
                    "--arm", arm, *extra], fake)

    def cti(self, fake, name, after, *extra):
        return run(["cti", "--job", self.job(name), "--after-job", self.job(after), *extra], fake)

    def resume_helper(self, fake, name, response):
        pending = self.state(name)["pending"]
        return run(["resume-helper", "--job", self.job(name), "--response", str(response),
                    "--request-sha256", pending["sha256"], "--response-origin", FIXTURE_ORIGIN], fake)

    def bound_h(self, fake, name, cti, arm="BH", *extra):
        return self.full(fake, name, "H", arm, "--h-from", self.job(cti), "--h-id", "h_fixture_0", *extra)

    def bh_chain(self, prefix, sst=None):
        fake = FakeJasper(self.root, b0=[("proven", None)], sst=[sst or {}], direct=[("proven", None)],
                          p=[("proven", None)])
        self.full(fake, prefix + "p0")
        self.cti(fake, prefix + "cti", prefix + "p0")
        return fake

    def test_bh_diagnostic_sst_to_bound_h_to_p(self):
        fake = self.bh_chain("")
        state = self.state("cti")
        self.assertEqual((state["phase"], state["sst_role"], state["context"]),
                         ("awaiting_helper", "diagnostic_after_proved", "full"))
        sst = fake.scripts[1][1]
        self.assertIn("-force -sst 2", sst)
        self.assertIn("set target {hier_top.P_TRUE}", sst)
        self.assertNotIn("assume -name", sst)
        payload = json.loads(Path(state["pending"]["path"]).read_bytes())
        self.assertEqual(payload["task"], generation.HELPER_CANDIDATES)
        self.assertEqual(payload["max_candidates"], 2)
        self.assertEqual(payload["context"]["trace"]["tag"], "SST")
        self.assertEqual(payload["context"]["trace"]["vcd_sha256"], state["cti"]["sha256"])
        self.assertEqual(payload["context"]["route"]["sst_role"], "diagnostic_after_proved")
        report = self.resume_helper(fake, "cti", self.response(HELPER, "pb + 2'h1 == pc"))
        self.assertEqual(report["outcome"], "helper_candidates_admitted")
        self.assertEqual([c["status"] for c in report["helper_candidates"]], ["admitted", "inadmissible"])
        h = self.bound_h(fake, "h", "cti")
        self.assertEqual(h["outcome"], "proved_full")
        self.assertEqual(h["h_binding"]["sst_role"], "diagnostic_after_proved")
        self.assertEqual(h["h_binding"]["source_class"], "other_declared_origin")
        self.assertNotIn("assume -name", fake.scripts[-1][1])
        p = self.full(fake, "p1", "P_TRUE", "BH", "--assume-h-job", self.job("h"))
        self.assertEqual(p["outcome"], "p_proved_under_certified_h")
        self.assertEqual(p["dependencies"][0]["h_binding"]["cti_job"], self.job("cti"))
        self.assertIn("assume -name HIER_SUPPORT_0 {pb != 2'h3 && pc != 2'h3}", fake.scripts[-1][1])

    def test_no_cti_and_sst_gate(self):
        cases = {"none": ({"traces": 0, "status": "proven"}, "no_usable_cti"),
                 "untagged": ({"tag": ""}, "unresolved_sst_error"),
                 "unflagged": ({"sst": "0"}, "unresolved_sst_error"),
                 "two": ({"traces": 2}, "unresolved_sst_error")}
        for name, (spec, outcome) in cases.items():
            with self.subTest(case=name):
                self.bh_chain(name + "-", spec)
                state = self.state(name + "-cti")
                self.assertEqual(state["outcome"], outcome)
                self.assertFalse((Path(self.job(name + "-cti")) / "requests").exists())
        fake = FakeJasper(self.root, b0=[("proven", None)])
        fake.mutate["sst_cti"] = lambda events: events + [{"event": "tool_error", "message": "x"}]
        self.full(fake, "err-p0")
        self.assertEqual(self.cti(fake, "err-cti", "err-p0")["outcome"], "unresolved_sst_error")

    def test_sst_refused_after_refutation_baselines_or_refused_evidence(self):
        fake = FakeJasper(self.root, b0=[("cex", TOP_FALSE_CEX), ("proven", None), ("proven", None)])
        self.full(fake, "false", "P_FALSE")
        run(["full", "--job", self.job("b0"), "--target", "P_TRUE", "--route", "natural"], fake)
        fake.mutate["b0_full"] = lambda events: [e for e in events if e.get("event") != "hier_context"]
        self.full(fake, "refused")
        core = FakeJasper(self.root, cut=[("proven", None)])
        self.start(core, name="bc")
        before = len(fake.scripts)
        for after in ("false", "b0", "refused", "bc"):
            with self.subTest(after=after):
                refuses(self, lambda: self.cti(fake, "cti-" + after, after))
        self.assertEqual(len(fake.scripts), before)

    def test_helper_isolation_and_scope(self):
        fake = self.bh_chain("")
        self.resume_helper(fake, "cti", self.response(HELPER))
        self.bound_h(fake, "h", "cti")
        seeded = FakeJasper(self.root, direct=[("proven", None)])
        self.full(seeded, "h-m2", "H", "M2", "--h-expression", HELPER, "--h-origin", "seeded-control")
        before = len(fake.scripts)
        refused = {
            "b0_assumes_h": lambda: run(["full", "--job", self.job("x1"), "--target", "P_TRUE", "--route",
                                         "natural", "--assume-h-job", self.job("h")], fake),
            "b0_target_h": lambda: run(["full", "--job", self.job("x2"), "--target", "H", "--route", "natural",
                                        "--h-expression", HELPER, "--h-origin", "seeded-control"], fake),
            "bc_target_h": lambda: run(["start", "--job", self.job("x3"), "--target", "H", "--route", "natural",
                                        "--h-expression", HELPER, "--h-origin", "seeded-control"], fake),
            "cross_arm_h": lambda: self.full(fake, "x4", "P_TRUE", "BH", "--assume-h-job", self.job("h-m2")),
            "cti_as_h_job": lambda: self.full(fake, "x5", "P_TRUE", "BH", "--assume-h-job", self.job("cti")),
            "raw_h_as_model": lambda: self.full(fake, "x6", "H", "BH", "--h-expression", HELPER,
                                                "--h-origin", "claude-cli:claude-opus-5-5"),
            "bound_h_other_arm": lambda: self.bound_h(fake, "x7", "cti", "M2"),
            "prove_local_on_bh": lambda: run(["prove-local", "--job", self.job("cti")], fake),
            "m2_core_original_p": lambda: run(["start", "--job", self.job("x8"), "--target", "P_TRUE",
                                               "--route", "natural", "--arm", "M2"], fake),
        }
        for name, call in refused.items():
            with self.subTest(case=name):
                refuses(self, call)
        self.assertEqual(len(fake.scripts), before)

    def test_m2_generated_h_through_q_h_core_then_p(self):
        fake = FakeJasper(self.root, b0=[("proven", None)], sst=[{}], direct=[("undetermined", None)],
                          cut=[("cex", TRUE_CEX[:1]), ("proven", None)], replay=["unreachable"],
                          provider=[("proven", None)], p=[("proven", None)])
        self.full(fake, "p0", arm="M2")
        self.cti(fake, "cti", "p0")
        self.resume_helper(fake, "cti", self.response(HELPER))
        self.assertEqual(self.bound_h(fake, "direct", "cti", "M2")["outcome"], "unresolved_full_pending")
        run(["start", "--job", self.job("core"), "--target", "H", "--route", "forced_diagnostic", "--arm", "M2",
             "--h-from", self.job("cti"), "--h-id", "h_fixture_0"], fake)
        self.assertEqual(self.resume(fake, LEGAL, name="core")["outcome"], "q_proved_under_certified_contracts")
        certificate = json.loads((Path(self.job("core")) / hp.CERTIFICATE).read_text())
        self.assertEqual(certificate["h_binding"]["cti_job"], self.job("cti"))
        p = self.full(fake, "p1", "P_TRUE", "M2", "--assume-h-job", self.job("core"))
        self.assertEqual(p["outcome"], "p_proved_under_certified_h")
        self.assertEqual(p["dependencies"][0]["h_binding"], certificate["h_binding"])

    def test_tampered_h_origin_is_refused(self):
        def response_bytes(prefix):
            with Path(self.state(prefix + "cti")["helper_response"]["copy"]).open("a") as stream:
                stream.write(" ")

        mutations = {
            "response_bytes": response_bytes,
            "admitted_text": lambda p: edit_json(Path(self.job(p + "cti")) / hp.STATE,
                                                 lambda s: s["candidates"][0].update(text="pb != 2'h3")),
            "sst_role_label": lambda p: edit_json(Path(self.job(p + "cti")) / hp.STATE,
                                                  lambda s: s.update(sst_role="after_natural_pending")),
            "binding_text": lambda p: edit_json(Path(self.job(p + "h")) / hp.STATE,
                                                lambda s: s["h_binding"].update(text="pb != 2'h3")),
        }
        for name, mutate in mutations.items():
            with self.subTest(mutation=name):
                prefix = name + "-"
                fake = self.bh_chain(prefix)
                self.resume_helper(fake, prefix + "cti", self.response(HELPER))
                self.bound_h(fake, prefix + "h", prefix + "cti")
                mutate(prefix)
                before = len(fake.scripts)
                refuses(self, lambda: self.full(fake, prefix + "p1", "P_TRUE", "BH",
                                                "--assume-h-job", self.job(prefix + "h")))
                self.assertEqual(len(fake.scripts), before)

    def test_route_label_and_round_are_rederived(self):
        for key, value in (("sst_role", "after_natural_pending"), ("round", 2), ("sst_assumed_h", [{}])):
            with self.subTest(field=key):
                fake = self.bh_chain(key + "-")
                edit_json(Path(self.job(key + "-cti")) / hp.STATE, lambda s: s.update({key: value}))
                refuses(self, lambda: self.resume_helper(fake, key + "-cti", self.response(HELPER)))
                self.assertFalse((Path(self.job(key + "-cti")) / "responses").exists())

    def m1_core(self, name, cut, local=(), sst=None):
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX), ("proven", None), *cut], replay=["unreachable"],
                          provider=[("proven", None)], sst=sst or [{}], local=list(local))
        self.start(fake, "P_TRUE", "--arm", "M1", name=name)
        self.resume(fake, LEGAL, name=name)
        return fake

    def test_m1_local_h_under_certified_c_then_q(self):
        fake = self.m1_core("core", [("proven", None)], [("proven", None)])
        self.assertEqual(self.cti(fake, "lcti", "core")["phase"], "awaiting_helper")
        sst = fake.scripts[-1][1]
        self.assertIn("hier_cut dut.b", sst)
        self.assertIn("assume -name HIER_SUPPORT_0 {dut.pb != 2'h3}", sst)
        self.assertIn("set target {hier_host.dut.P_TRUE}", sst)
        self.assertEqual(self.state("lcti")["sst_role"], "diagnostic_after_proved")
        self.resume_helper(fake, "lcti", self.response("pc != 2'h3"))
        report = run(["prove-local", "--job", self.job("lcti")], fake)
        self.assertEqual(report["outcome"], "q_proved_under_certified_contracts_and_local_h")
        local, retry = fake.scripts[-2][1], fake.scripts[-1][1]
        self.assertRegex(local, r"assert -name HIER_LH_[0-9a-f]{16} \{dut.pc != 2'h3\}")
        self.assertEqual(re.findall(r"^assume -name (\S+)", local, re.M), ["HIER_SUPPORT_0"])
        self.assertEqual(re.findall(r"^assume -name (\S+)", retry, re.M), ["HIER_SUPPORT_0", "HIER_LOCAL_H_0"])
        self.assertNotIn("HIER_LH_", retry)
        certificate = json.loads((Path(self.job("lcti")) / hp.CERTIFICATE).read_text())
        self.assertEqual([h["text"] for h in certificate["local_helpers"]], ["pc != 2'h3"])
        self.assertIn("never exported", certificate["claim"])
        # A consumer-local H never becomes a global H, in any arm.
        for arm in ("BH", "M2"):
            with self.subTest(arm=arm):
                refuses(self, lambda: self.full(fake, "g-" + arm, "H", arm, "--h-from", self.job("lcti"),
                                                "--h-id", "h_fixture_0"))

    def test_m1_negative_routes(self):
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX)], replay=["unreachable"])
        self.start(fake, "P_TRUE", "--arm", "M1", name="open")
        refuses(self, lambda: self.cti(fake, "cti-open", "open"))
        fake = self.m1_core("none", [], [("undetermined", None)])
        self.cti(fake, "cti-none", "none")
        self.resume_helper(fake, "cti-none", self.response("pc != 2'h3"))
        self.assertEqual(run(["prove-local", "--job", self.job("cti-none")], fake)["outcome"],
                         "local_h_none_proved")
        self.assertNotIn("abstract_consumer_local_h", self.purposes(fake))
        fake = self.m1_core("cex", [("cex", TRUE_CEX)], [("proven", None)])
        self.cti(fake, "cti-cex", "cex")
        self.resume_helper(fake, "cti-cex", self.response("pc != 2'h3"))
        self.assertEqual(run(["prove-local", "--job", self.job("cti-cex")], fake)["outcome"],
                         "unresolved_cut_cex_under_local_h")
        self.assertEqual(self.purposes(fake)[-1], "abstract_consumer_local_h")

    def test_m1_refuses_changed_contract_dependency(self):
        fake = self.m1_core("dep", [], [("proven", None)])
        self.cti(fake, "cti-dep", "dep")
        self.resume_helper(fake, "cti-dep", self.response("pc != 2'h3"))
        legal = "ph != 2'h3 || en"
        edit_json(Path(self.job("dep")) / hp.STATE, lambda s: s["accepted"][0].update(
            text=legal, host_text="dut.pb != 2'h3 || dut.en", provider_target=hp.contract_name(legal)))
        before = len(fake.scripts)
        refuses(self, lambda: run(["prove-local", "--job", self.job("cti-dep")], fake))
        self.assertEqual(len(fake.scripts), before)

    def test_m1_second_round_assumes_prior_local_h_and_is_bounded(self):
        fake = self.m1_core("r", [("undetermined", None), ("undetermined", None)],
                            [("proven", None), ("proven", None)], sst=[{}, {}])
        self.cti(fake, "r1", "r")
        self.resume_helper(fake, "r1", self.response("pc != 2'h3"))
        self.assertEqual(run(["prove-local", "--job", self.job("r1")], fake)["outcome"], "q_pending_under_local_h")
        self.cti(fake, "r2", "r1")
        self.assertEqual(self.state("r2")["round"], 2)
        self.assertEqual(re.findall(r"^assume -name (\S+)", fake.scripts[-1][1], re.M),
                         ["HIER_SUPPORT_0", "HIER_LOCAL_H_0"])
        # The prompt separates the SST's assumptions from each candidate's actual proof.
        context = json.loads(Path(self.state("r2")["pending"]["path"]).read_bytes())["context"]["proof_context"]
        self.assertEqual(context["sst_assumed"], ["ph != 2'h3", "pc != 2'h3"])
        self.assertEqual(context["candidate_proof_assumed"], ["ph != 2'h3"])
        self.resume_helper(fake, "r2", self.response("err == 1'b0"))
        self.assertEqual(run(["prove-local", "--job", self.job("r2")], fake)["outcome"], "q_pending_under_local_h")
        self.assertEqual(re.findall(r"^assume -name (\S+)", fake.scripts[-2][1], re.M), ["HIER_SUPPORT_0"])
        refuses(self, lambda: self.cti(fake, "r3", "r2"))
        # An edited prior local H is refused before a second-round SST.
        edit_json(Path(self.job("r1")) / hp.STATE, lambda s: s["local_proved"][0].update(text="pc != 2'h2"))
        refuses(self, lambda: self.cti(fake, "r2b", "r1"))

    def bh_closed(self, prefix, sst=1):
        """A BH chain through P proved under one bound, independently proved H."""
        fake = FakeJasper(self.root, b0=[("proven", None)], sst=[{}] * sst, direct=[("proven", None)] * sst,
                          p=[("proven", None)])
        self.full(fake, prefix + "p0")
        self.cti(fake, prefix + "c1", prefix + "p0")
        self.resume_helper(fake, prefix + "c1", self.response(HELPER))
        self.bound_h(fake, prefix + "h", prefix + "c1")
        self.full(fake, prefix + "p1", "P_TRUE", "BH", "--assume-h-job", self.job(prefix + "h"))
        return fake

    def test_bh_round_two_prompt_separates_sst_from_proof(self):
        fake = self.bh_closed("", sst=2)
        self.cti(fake, "c2", "p1")
        self.assertIn(f"assume -name HIER_SUPPORT_0 {{{HELPER}}}", fake.scripts[-1][1])
        context = json.loads(Path(self.state("c2")["pending"]["path"]).read_bytes())["context"]["proof_context"]
        self.assertEqual((context["sst_assumed"], context["candidate_proof_assumed"]), ([HELPER], []))
        self.resume_helper(fake, "c2", self.response("err == 1'b0"))
        self.bound_h(fake, "h2", "c2")
        self.assertNotIn("assume -name", fake.scripts[-1][1])

    def test_audit_revalidates_every_certified_final_shape(self):
        fake = self.bh_closed("")
        m1 = self.m1_core("core", [("proven", None)], [("proven", None)])
        self.cti(m1, "lcti", "core")
        self.resume_helper(m1, "lcti", self.response("pc != 2'h3"))
        run(["prove-local", "--job", self.job("lcti")], m1)
        before = len(fake.scripts) + len(m1.scripts)
        for name in ("p0", "h", "p1", "core", "lcti"):
            with self.subTest(job=name):
                self.assertEqual(run(["audit", "--job", self.job(name)], fake)["audit"], "revalidated")
        self.assertEqual(len(fake.scripts) + len(m1.scripts), before)
        # Consumer-local closure is auditable but never a global helper.
        with self.assertRaises(hp.Refused):
            hp.certified_helper(self.job("lcti"), "M1")

    def test_audit_refuses_changed_dependency_closure_or_final_run(self):
        def cert(job, change):
            edit_json(Path(self.job(job)) / hp.CERTIFICATE, change)
            reseal(self.job(job))

        def moved_final(job):
            link = self.state(job)["local_attempts"][0]["link"]
            cert(job, lambda c: c.update(final_run=link))

        bh = {
            "dependency_resealed": lambda p: cert(p + "p1", lambda c: c["dependencies"][0]["h_binding"].update(
                text="pb != 2'h3")),
            "state_dependency": lambda p: edit_json(Path(self.job(p + "p1")) / hp.STATE,
                                                    lambda s: s["dependencies"][0].update(job=self.job(p + "p0"))),
            "dependency_dropped": lambda p: cert(p + "p1", lambda c: c.update(dependencies=[])),
        }
        for name, mutate in bh.items():
            with self.subTest(mutation=name):
                fake = self.bh_closed(name + "-")
                mutate(name + "-")
                refuses(self, lambda: run(["audit", "--job", self.job(name + "-p1")], fake))
        m1 = {
            "closure_resealed": lambda j: cert(j, lambda c: c["local_helpers"][0].update(text="pc != 2'h2")),
            "state_closure": lambda j: edit_json(Path(self.job(j)) / hp.STATE,
                                                 lambda s: s.update(local_closure=[])),
            "final_run_resealed": moved_final,
        }
        for name, mutate in m1.items():
            with self.subTest(mutation=name):
                fake = self.m1_core(name, [("proven", None)], [("proven", None)])
                self.cti(fake, name + "-l", name)
                self.resume_helper(fake, name + "-l", self.response("pc != 2'h3"))
                run(["prove-local", "--job", self.job(name + "-l")], fake)
                mutate(name + "-l")
                refuses(self, lambda: run(["audit", "--job", self.job(name + "-l")], fake))

    def test_helper_grammar_admits_relational_only_for_helpers(self):
        hp.admit("pb < 2'h3 && pc <= 2'h2", hp.TOP_VOCABULARY, relational=True)
        with self.assertRaises(ValueError):
            hp.admit("ph < 2'h3", hp.CONTRACT_VOCABULARY)
        with self.assertRaises(ValueError):
            hp.admit("pb + 2'h1 == pc", hp.TOP_VOCABULARY, relational=True)


def assumes(script):
    return re.findall(r"^assume -name (\S+)", script, re.M)


def steps(name, base, source, names):
    """A base class sharing only helper steps, so subclasses never re-run another class's tests."""
    return type(name, (base,), {key: source.__dict__[key] for key in names})


FlowSteps = steps("FlowSteps", FlowCase, TestHelperFlows,
                  ("state", "response", "full", "cti", "resume_helper", "bound_h", "bh_chain", "m1_core"))


class TestM1ProviderAndReturn(FlowSteps):
    """M1 provider-private H and the local-retry CEX return. Responses are test fixtures."""

    def parked(self, name, provider, cut=(), replay=1, sst=None, arm="M1"):
        """A core whose first C is natively pending in the provider (fake verdicts)."""
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX), *cut], replay=["unreachable"] * replay,
                          provider=[("undetermined", None), *provider], sst=sst or [{}])
        self.start(fake, "P_TRUE", "--arm", arm, name=name)
        return fake, self.resume(fake, LEGAL, name=name)

    def provider_job(self, fake, core, name, h="ph != 2'h3", *extra):
        self.cti(fake, name, core, *extra)
        self.resume_helper(fake, name, self.response(h))
        return run(["prove-provider", "--job", self.job(name)], fake)

    def resume_provider(self, fake, core, job=None):
        extra = ["--provider-job", self.job(job)] if job else []
        return run(["resume-provider", "--job", self.job(core), *extra], fake)

    def test_m1_parks_natural_provider_pending_then_imports_c_only(self):
        fake, report = self.parked("core", [("proven", None), ("proven", None)], cut=[("proven", None)])
        self.assertEqual((report["phase"], report["outcome"]), ("provider_pending", "provider_pending"))
        self.assertIsNone(report["pending_request"])
        self.cti(fake, "pj", "core")
        state = self.state("pj")
        self.assertEqual((state["context"], state["sst_role"]), ("provider", "after_natural_pending"))
        sst = fake.scripts[-1][1]
        self.assertIn("hier_setup hier_b_provider", sst)
        self.assertRegex(sst, r"set target \{HIER_C_[0-9a-f]{16}\}")
        self.assertEqual(assumes(sst), [])
        request = json.loads(Path(state["pending"]["path"]).read_bytes())["context"]
        self.assertEqual([v["name"] for v in request["helper_vocabulary"]], ["en", "ph"])
        self.assertEqual(request["proof_context"]["candidate_proof_assumed"], [])
        self.assertEqual(request["target"]["expression"], "ph != 2'h3")
        self.resume_helper(fake, "pj", self.response("ph != 2'h3"))
        self.assertEqual(run(["prove-provider", "--job", self.job("pj")], fake)["outcome"],
                         "provider_c_proved_under_h")
        helper, retry = fake.scripts[-2][1], fake.scripts[-1][1]
        self.assertRegex(helper, r"assert -name HIER_PH_[0-9a-f]{16} \{ph != 2'h3\}")
        self.assertEqual(assumes(helper), [])
        self.assertEqual(assumes(retry), ["HIER_PROVIDER_H_0"])
        final = self.resume_provider(fake, "core", "pj")
        self.assertEqual(final["outcome"], "q_proved_under_certified_contracts")
        self.assertEqual(assumes(fake.scripts[-1][1]), ["HIER_SUPPORT_0"])
        self.assertNotIn("HIER_PROVIDER_H", fake.scripts[-1][1])
        accepted = self.state("core")["accepted"][0]
        self.assertEqual(accepted["provider_helper_job"], self.job("pj"))
        self.assertEqual(run(["audit", "--job", self.job("core")], fake)["audit"], "revalidated")
        # BC: the same natively pending C is refined, never parked.
        bc, report = self.parked("bc", [], arm="BC")
        self.assertEqual(report["phase"], "awaiting_contract")
        self.assertEqual(report["rejected"][0]["status"], "unproved_in_provider")

    def test_provider_failure_routes_refine_and_never_refute(self):
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX)], replay=["unreachable"],
                          provider=[("cex", PROVIDER_CEX)])
        self.start(fake, "P_TRUE", "--arm", "M1", name="cex")
        self.assertEqual(self.resume(fake, FALSE, name="cex")["rejected"][0]["status"], "refuted_in_provider")
        refuses(self, lambda: self.cti(fake, "cex-pj", "cex"))
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX)], replay=["unreachable"],
                          provider=[("undetermined", None)])
        fake.mutate["provider_contract"] = lambda events: [e for e in events if e.get("event") != "hier_context"]
        self.start(fake, "P_TRUE", "--arm", "M1", name="refused")
        self.assertEqual(self.resume(fake, LEGAL, name="refused")["phase"], "awaiting_contract")
        cases = {"none": ([("undetermined", None)], "provider_h_none_proved", "unproved_in_provider"),
                 "false_c": ([("proven", None), ("cex", PROVIDER_CEX)], "provider_c_refuted_under_h",
                             "refuted_in_provider_under_h")}
        for name, (provider, outcome, status) in cases.items():
            with self.subTest(case=name):
                fake, _ = self.parked(name, provider)
                self.assertEqual(self.provider_job(fake, name, name + "-pj")["outcome"], outcome)
                report = self.resume_provider(fake, name, name + "-pj")
                self.assertEqual(report["phase"], "awaiting_contract")
                self.assertEqual(report["rejected"][-1]["status"], status)
                self.assertEqual(self.state(name)["accepted"], [])
        fake, _ = self.parked("unhelped", [])
        self.assertEqual(self.resume_provider(fake, "unhelped")["rejected"][-1]["status"], "unproved_in_provider")

    def test_provider_helpers_never_leave_the_provider(self):
        fake, _ = self.parked("core", [("proven", None), ("proven", None)], cut=[("proven", None)])
        self.provider_job(fake, "core", "pj")
        other, _ = self.parked("other", [])
        # A provider job binds to exactly its own core's parked C.
        refuses(self, lambda: self.resume_provider(other, "other", "pj"))
        self.assertEqual(self.state("other")["phase"], "provider_pending")
        refused = {
            "global_h_from": lambda: self.full(fake, "x1", "H", "BH", "--h-from", self.job("pj"),
                                               "--h-id", "h_fixture_0"),
            "assume_h_job": lambda: self.full(fake, "x2", "P_TRUE", "M2", "--assume-h-job", self.job("pj")),
            "prove_local": lambda: run(["prove-local", "--job", self.job("pj")], fake),
            "prove_provider_twice": lambda: run(["prove-provider", "--job", self.job("pj")], fake),
        }
        before = len(fake.scripts)
        for name, call in refused.items():
            with self.subTest(case=name):
                refuses(self, call)
        self.assertEqual(len(fake.scripts), before)
        with self.assertRaises(hp.Refused):
            hp.certified_helper(self.job("pj"), "M1")

    def test_diagnostic_provider_retry_never_replaces_the_proof(self):
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX), ("proven", None)], replay=["unreachable"],
                          provider=[("proven", None), ("proven", None), ("proven", None)], sst=[{}])
        self.start(fake, "P_TRUE", "--arm", "M1", name="core")
        self.resume(fake, LEGAL, name="core")
        refuses(self, lambda: self.cti(fake, "bad-id", "core", "--contract-id", "c_unknown"))
        self.provider_job(fake, "core", "dj", "ph != 2'h3", "--contract-id", "c_seeded_phase_legal")
        state = self.state("dj")
        self.assertEqual((state["sst_role"], state["outcome"]),
                         ("diagnostic_after_proved", "provider_diagnostic_c_proved_under_h"))
        before = self.state("core")["accepted"]
        refuses(self, lambda: self.resume_provider(fake, "core", "dj"))
        self.assertEqual(self.state("core")["accepted"], before)
        self.assertNotIn("provider_helper_job", before[0])
        self.assertEqual(run(["audit", "--job", self.job("core")], fake)["audit"], "revalidated")
        bc = FakeJasper(self.root, cut=[("cex", TRUE_CEX), ("proven", None)], replay=["unreachable"],
                        provider=[("proven", None)])
        self.start(bc, "P_TRUE", name="bc")
        self.resume(bc, LEGAL, name="bc")
        refuses(self, lambda: self.cti(bc, "bc-dj", "bc", "--contract-id", "c_seeded_phase_legal"))

    def test_provider_closure_tamper_and_round_bound(self):
        mutations = {
            "job_closure": lambda: edit_json(Path(self.job("t-pj")) / hp.STATE,
                                             lambda s: s["provider_closure"][0].update(text="ph != 2'h2")),
            "core_record": lambda: edit_json(Path(self.job("t")) / hp.STATE,
                                             lambda s: s["accepted"][0]["provider_helpers"][0].update(name="X")),
        }
        for name, mutate in mutations.items():
            with self.subTest(mutation=name):
                self.tmp.cleanup()
                self.tmp = tempfile.TemporaryDirectory()
                self.root = Path(self.tmp.name)
                fake, _ = self.parked("t", [("proven", None), ("proven", None)], cut=[("proven", None)])
                self.provider_job(fake, "t", "t-pj")
                self.resume_provider(fake, "t", "t-pj")
                mutate()
                refuses(self, lambda: run(["audit", "--job", self.job("t")], fake))
        fake, _ = self.parked("r", [("proven", None), ("undetermined", None), ("proven", None),
                                    ("undetermined", None)], sst=[{}, {}])
        self.assertEqual(self.provider_job(fake, "r", "r1")["outcome"], "provider_c_pending_under_h")
        self.cti(fake, "r2", "r1")
        self.assertEqual(self.state("r2")["round"], 2)
        self.assertEqual(assumes(fake.scripts[-1][1]), ["HIER_PROVIDER_H_0"])
        context = json.loads(Path(self.state("r2")["pending"]["path"]).read_bytes())["context"]["proof_context"]
        self.assertEqual((context["sst_assumed"], context["candidate_proof_assumed"]), (["ph != 2'h3"], []))
        self.resume_helper(fake, "r2", self.response("ph != 2'h3 || en"))
        self.assertEqual(run(["prove-provider", "--job", self.job("r2")], fake)["outcome"],
                         "provider_c_pending_under_h")
        self.assertEqual(assumes(fake.scripts[-2][1]), [])
        self.assertEqual(assumes(fake.scripts[-1][1]), ["HIER_PROVIDER_H_0", "HIER_PROVIDER_H_1"])
        refuses(self, lambda: self.cti(fake, "r3", "r2"))

    def pending_core_with_local_cex(self, name, replay_after="unreachable"):
        """A pending M1 core, a local H proved under C, and a retry that finds a cut CEX."""
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX), ("undetermined", None), ("cex", TRUE_CEX),
                                          ("proven", None)],
                          replay=["unreachable", replay_after], provider=[("proven", None), ("proven", None)],
                          sst=[{}], local=[("proven", None)])
        self.start(fake, "P_TRUE", "--arm", "M1", name=name)
        self.assertEqual(self.resume(fake, LEGAL, name=name)["outcome"], "unresolved_cut_pending")
        self.cti(fake, name + "-l", name)
        self.resume_helper(fake, name + "-l", self.response("pc != 2'h3"))
        self.assertEqual(run(["prove-local", "--job", self.job(name + "-l")], fake)["outcome"],
                         "unresolved_cut_cex_under_local_h")
        return fake

    def test_local_retry_cex_returns_to_the_same_core(self):
        fake = self.pending_core_with_local_cex("core")
        report = run(["resume-local", "--job", self.job("core"), "--local-job", self.job("core-l")], fake)
        self.assertEqual((report["phase"], report["round"]), ("awaiting_contract", 2))
        self.assertEqual(self.purposes(fake)[-1], "connected_replay")
        self.assertEqual(report["local_returns"][0]["local_helpers"], ["pc != 2'h3"])
        request = json.loads(Path(report["pending_request"]["path"]).read_bytes())["context"]
        self.assertEqual(request["dropped_local_helpers"]["helpers"], ["pc != 2'h3"])
        self.assertNotIn("active_local_helpers", request)
        self.assertIn("dropped on return", request["dropped_local_helpers"]["note"])
        final = self.resume(fake, WEAK, name="core")
        self.assertEqual(final["outcome"], "q_proved_under_certified_contracts")
        last = fake.scripts[-1][1]
        self.assertEqual(assumes(last), ["HIER_SUPPORT_0", "HIER_SUPPORT_1"])
        self.assertNotIn("HIER_LOCAL_H", last)
        self.assertEqual(run(["audit", "--job", self.job("core")], fake)["audit"], "revalidated")
        fake = self.pending_core_with_local_cex("sat", "covered")
        report = run(["resume-local", "--job", self.job("sat"), "--local-job", self.job("sat-l")], fake)
        self.assertEqual(report["outcome"], "original_target_refuted")

    def test_local_return_refusals(self):
        fake = self.pending_core_with_local_cex("core")
        edit_json(Path(self.job("core-l")) / hp.STATE, lambda s: s["local_closure"][0].update(text="pc != 2'h2"))
        before = len(fake.scripts)
        refuses(self, lambda: run(["resume-local", "--job", self.job("core"), "--local-job",
                                   self.job("core-l")], fake))
        self.assertEqual(len(fake.scripts), before)
        self.assertEqual(self.state("core")["outcome"], "unresolved_cut_pending")
        fake = self.pending_core_with_local_cex("twice")
        run(["resume-local", "--job", self.job("twice"), "--local-job", self.job("twice-l")], fake)
        refuses(self, lambda: run(["resume-local", "--job", self.job("twice"), "--local-job",
                                   self.job("twice-l")], fake))
        proved = self.m1_core("proved", [("proven", None)], [("proven", None)])
        refuses(self, lambda: run(["resume-local", "--job", self.job("proved"), "--local-job",
                                   self.job("twice-l")], proved))
        bc = FakeJasper(self.root, cut=[("cex", TRUE_CEX), ("undetermined", None)], replay=["unreachable"],
                        provider=[("proven", None)])
        self.start(bc, "P_TRUE", name="bc")
        self.resume(bc, LEGAL, name="bc")
        refuses(self, lambda: run(["resume-local", "--job", self.job("bc"), "--local-job",
                                   self.job("twice-l")], bc))


ProviderSteps = steps("ProviderSteps", FlowSteps, TestM1ProviderAndReturn,
                      ("parked", "provider_job", "resume_provider"))


class TestRouteAttribution(ProviderSteps):
    """Route labels re-derive from immutable native inputs, never from mutable JSON alone."""

    def imported(self, core):
        fake, _ = self.parked(core, [("proven", None), ("proven", None)], cut=[("proven", None)])
        self.provider_job(fake, core, core + "-pj")
        self.assertEqual(self.resume_provider(fake, core, core + "-pj")["outcome"],
                         "q_proved_under_certified_contracts")
        return fake

    def both(self, core, change):
        """Edit the accepted C in state and certificate alike, then reseal: only route checks remain."""
        edit_json(Path(self.job(core)) / hp.STATE, lambda s: change(s["accepted"][0]))
        edit_json(Path(self.job(core)) / hp.CERTIFICATE, lambda c: change(c["contracts"][0]))
        reseal(self.job(core))

    def test_provider_route_rederives_from_parked_snapshot_after_core_moves(self):
        fake = self.imported("core")
        state = self.state("core")
        self.assertNotEqual(state["phase"], "provider_pending")
        accepted = state["accepted"][0]
        self.assertEqual(accepted["parked"]["status"], "pending_in_provider")
        self.assertEqual(accepted["provider_route"]["round"], 1)
        self.assertEqual(run(["audit", "--job", self.job("core")], fake)["audit"], "revalidated")

        def parked_link(c):
            c["parked"]["provider"] = dict(c["provider"])
            c["parked"]["provider_run_id"] = c["provider_run_id"]

        mutations = {
            "parked_link": lambda core: self.both(core, parked_link),
            "route_label": lambda core: self.both(core, lambda c: c["provider_route"].update(
                sst_role="diagnostic_after_proved")),
            "parked_other_c": lambda core: self.both(core, lambda c: c["parked"].update(text="ph != 2'h2")),
            "job_role": lambda core: edit_json(Path(self.job(core + "-pj")) / hp.STATE,
                                               lambda s: s.update(sst_role="diagnostic_after_proved")),
            "job_masquerade": lambda core: edit_json(Path(self.job(core + "-pj")) / hp.STATE,
                                                     lambda s: s["after"].update(contract_id="c_seeded_phase_legal")),
            "job_outcome": lambda core: edit_json(Path(self.job(core + "-pj")) / hp.STATE,
                                                  lambda s: s.update(outcome="provider_c_pending_under_h")),
        }
        for name, mutate in mutations.items():
            with self.subTest(mutation=name):
                fake = self.imported(name)
                mutate(name)
                refuses(self, lambda: run(["audit", "--job", self.job(name)], fake))

    def test_round_two_provider_route_rederives_its_round_one_predecessor(self):
        def chain(core):
            fake, _ = self.parked(core, [("proven", None), ("undetermined", None), ("proven", None),
                                         ("proven", None)], cut=[("proven", None)], sst=[{}, {}])
            self.provider_job(fake, core, core + "-1")
            self.cti(fake, core + "-2", core + "-1")
            self.resume_helper(fake, core + "-2", self.response("ph != 2'h3 || en"))
            run(["prove-provider", "--job", self.job(core + "-2")], fake)
            self.assertEqual(self.resume_provider(fake, core, core + "-2")["outcome"],
                             "q_proved_under_certified_contracts")
            return fake

        fake = chain("r")
        self.assertEqual(self.state("r")["accepted"][0]["provider_route"]["round"], 2)
        self.assertEqual(run(["audit", "--job", self.job("r")], fake)["audit"], "revalidated")
        for name, change in (("outcome", lambda s: s.update(outcome="provider_c_proved_under_h")),
                             ("proved_text", lambda s: s["provider_proved"][0].update(text="ph != 2'h2"))):
            with self.subTest(mutation=name):
                fake = chain(name)
                edit_json(Path(self.job(name + "-1")) / hp.STATE, change)
                refuses(self, lambda: run(["audit", "--job", self.job(name)], fake))

    def m2_front(self, prefix, direct, *texts):
        """M2: full P, an SST CTI, admitted fixture H, then a short direct attempt of h_fixture_0."""
        fake = FakeJasper(self.root, b0=[("proven", None)], sst=[{}], direct=direct,
                          cut=[("cex", TRUE_CEX[:1]), ("proven", None)], replay=["unreachable"],
                          provider=[("proven", None)], p=[("proven", None)])
        self.full(fake, prefix + "p0", arm="M2")
        self.cti(fake, prefix + "cti", prefix + "p0")
        self.resume_helper(fake, prefix + "cti", self.response(*(texts or (HELPER,))))
        self.bound_h(fake, prefix + "d", prefix + "cti", "M2", "--time-limit", "5")
        return fake

    def natural_core(self, fake, prefix, *extra, h_id="h_fixture_0"):
        return run(["start", "--job", self.job(prefix + "core"), "--target", "H", "--route", "natural",
                    "--arm", "M2", "--h-from", self.job(prefix + "cti"), "--h-id", h_id, *extra], fake)

    def test_natural_m2_core_needs_a_natively_pending_direct_attempt(self):
        fake = self.m2_front("", [("undetermined", None)])
        refuses(self, lambda: self.natural_core(fake, ""))
        report = self.natural_core(fake, "", "--direct-h-job", self.job("d"))
        self.assertEqual(report["phase"], "awaiting_contract")
        self.assertEqual(report["direct_h"]["job"], self.job("d"))
        self.assertEqual(report["direct_h"]["time_limit"], 5.0)
        self.assertEqual(self.resume(fake, LEGAL, name="core")["outcome"], "q_proved_under_certified_contracts")
        self.assertEqual(run(["audit", "--job", self.job("core")], fake)["audit"], "revalidated")
        p = self.full(fake, "p1", "P_TRUE", "M2", "--assume-h-job", self.job("core"))
        self.assertEqual(p["outcome"], "p_proved_under_certified_h")
        # A later edit to the direct predecessor invalidates the attribution, the audit and the close.
        edit_json(Path(self.job("d")) / hp.STATE, lambda s: s["target_link"].update(run_id="other"))
        refuses(self, lambda: run(["audit", "--job", self.job("core")], fake))
        refuses(self, lambda: self.full(fake, "p2", "P_TRUE", "M2", "--assume-h-job", self.job("core")))

    def test_direct_attempts_that_cannot_license_a_natural_core(self):
        refuted = [{"rst": 0, "en": 1, "pb": 3, "pc": 0, "err": 0}]
        cases = {"proved": [("proven", None)], "refuted": [("cex", refuted)], "refused": [("undetermined", None)]}
        for name, direct in cases.items():
            with self.subTest(direct=name):
                fake = FakeJasper(self.root)
                fake = self.m2_front(name + "-", direct) if name != "refused" else fake
                if name == "refused":
                    fake = FakeJasper(self.root, b0=[("proven", None)], sst=[{}], direct=direct)
                    fake.mutate["direct_h_full"] = lambda events: [
                        e for e in events if e.get("event") != "hier_context"]
                    self.full(fake, "refused-p0", arm="M2")
                    self.cti(fake, "refused-cti", "refused-p0")
                    self.resume_helper(fake, "refused-cti", self.response(HELPER))
                    self.bound_h(fake, "refused-d", "refused-cti", "M2")
                before = len(fake.scripts)
                refuses(self, lambda: self.natural_core(fake, name + "-", "--direct-h-job",
                                                        self.job(name + "-d")))
                self.assertEqual(len(fake.scripts), before)
        fake = self.m2_front("other-", [("undetermined", None)], HELPER, "pb != 2'h3")
        before = len(fake.scripts)
        refused = {
            "other_h": lambda: self.natural_core(fake, "other-", "--direct-h-job", self.job("other-d"),
                                                 h_id="h_fixture_1"),
            "forced_route": lambda: run(["start", "--job", self.job("x"), "--target", "H", "--route",
                                         "forced_diagnostic", "--arm", "M2", "--h-from", self.job("other-cti"),
                                         "--h-id", "h_fixture_0", "--direct-h-job", self.job("other-d")], fake),
            "cti_job": lambda: self.natural_core(fake, "other-", "--direct-h-job", self.job("other-cti")),
            "other_jobs": lambda: self.natural_core(fake, "other-", "--direct-h-job", self.job("other-d"),
                                                    "--jobs", "2"),
        }
        for name, call in refused.items():
            with self.subTest(case=name):
                refuses(self, call)
        self.assertEqual(len(fake.scripts), before)
        # A provider-private H job is never an M2 predecessor.
        provider, _ = self.parked("pcore", [("proven", None), ("proven", None)])
        self.provider_job(provider, "pcore", "pcore-pj")
        refuses(self, lambda: self.natural_core(fake, "other-", "--direct-h-job", self.job("pcore-pj")))


def gate_line(script, query):
    return re.search(rf"^cover -name {query} \{{(.*)\}}$", script, re.M).group(1)


def gate_runs(fake):
    return [text for purpose, text in fake.scripts if purpose == "blocking_gate"]


class TestBlockingGate(ProviderSteps):
    """Pre-proof blocking gates. Gate verdicts here are scripted MOCKS of native covers."""

    def test_c_that_does_not_block_is_feedback_never_proved(self):
        cases = {"not_blocked": ({"C0": "covered"}, "not_blocked_by_gate"),
                 "unknown": ({"C0": "undetermined"}, "gate_inconclusive"),
                 "no_baseline": ({"BASE": "unreachable"}, "gate_inconclusive"),
                 "rst_not_low": ({"RST": "covered"}, "gate_inconclusive"),
                 "context": ({}, "gate_inconclusive")}
        for name, (statuses, status) in cases.items():
            with self.subTest(case=name):
                fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX)], replay=["unreachable"], gate=[statuses])
                if name == "context":
                    fake.mutate["blocking_gate"] = lambda events: [
                        e for e in events if e.get("phase") != "postcut"]
                self.start(fake, name=name)
                report = self.resume(fake, LEGAL, name=name)
                self.assertEqual((report["phase"], report["rejected"][-1]["status"]), ("awaiting_contract", status))
                self.assertNotIn("provider_contract", self.purposes(fake))
                feedback = json.loads(Path(report["pending_request"]["path"]).read_bytes())["context"]
                self.assertEqual(feedback["prior_attempts"][-1]["status"], status)

    def test_false_but_blocking_c_passes_the_gate_then_fails_its_proof(self):
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX)], replay=["unreachable"], provider=[("cex", PROVIDER_CEX)])
        self.start(fake)
        report = self.resume(fake, FALSE)
        self.assertEqual(report["rejected"][-1]["status"], "refuted_in_provider")
        self.assertEqual(report["accepted"], [])
        rejected = self.state("job")["rejected"][-1]
        self.assertEqual(rejected["gate"]["verdict"], "blocked")   # eligible, never certified

    def test_c_gate_refuses_supports_other_than_the_witness_job(self):
        fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX)], replay=["unreachable"])
        self.start(fake)
        edit_json(Path(self.job()) / hp.STATE, lambda s: s["witness"].update(accepted_ids=["c_other"]))
        refuses(self, lambda: self.resume(fake, LEGAL))
        self.assertEqual(gate_runs(fake), [])

    def test_c_postproof_reuses_its_exact_gate_and_audit_rederives_it(self):
        def proved(name):
            fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX), ("proven", None)], replay=["unreachable"],
                              provider=[("proven", None)])
            self.start(fake, name=name)
            self.assertEqual(self.resume(fake, LEGAL, name=name)["outcome"], "q_proved_under_certified_contracts")
            return fake

        fake = proved("core")
        self.assertEqual(len(gate_runs(fake)), 1)   # no ceremonial rerun after the proof
        before = len(fake.scripts)
        self.assertEqual(run(["audit", "--job", self.job("core")], fake)["audit"], "revalidated")
        self.assertEqual(len(fake.scripts), before)

        def both(core, change):
            edit_json(Path(self.job(core)) / hp.STATE, lambda s: change(s["accepted"][0]))
            edit_json(Path(self.job(core)) / hp.CERTIFICATE, lambda c: change(c["contracts"][0]))
            reseal(self.job(core))

        def native_status(core):
            run_dir = Path(self.state(core)["accepted"][0]["gate"]["link"]["run_dir"])
            edit_json(run_dir / "result.json", lambda r: [e.update(status="covered", validity_status="covered",
                                                                   raw_reason="covered", trace_id="1")
                                                          for e in r["events"] if e.get("property") == "CIV_BLK_C_C0"])

        mutations = {
            "stored_verdict": lambda c: both(c, lambda r: r["gate"]["verdicts"].update(C0="not_blocked")),
            "progress": lambda c: both(c, lambda r: r["progress"].update(excluded=False)),
            "native_result": native_status,
        }
        for name, mutate in mutations.items():
            with self.subTest(mutation=name):
                fake = proved(name)
                mutate(name)
                refuses(self, lambda: run(["audit", "--job", self.job(name)], fake))

    def bh_gate(self, prefix, statuses, *texts):
        fake = FakeJasper(self.root, b0=[("proven", None)], sst=[{}], gate=[statuses], direct=[("proven", None)],
                          p=[("proven", None)])
        self.full(fake, prefix + "p0")
        self.cti(fake, prefix + "cti", prefix + "p0")
        return fake, self.resume_helper(fake, prefix + "cti", self.response(*texts))

    def test_helper_gate_is_individual_uninitialized_prefix_only_and_h_equal_p_is_ineligible(self):
        fake, report = self.bh_gate("", {"H0": "covered"}, "!err", HELPER)
        self.assertEqual(report["outcome"], "helper_candidates_admitted")
        self.assertEqual(report["helper_gate"]["verdicts"], {"H0": "not_blocked", "H1": "blocked"})
        gate, = gate_runs(fake)
        self.assertNotIn("hier_setup", gate)
        for text in ("elaborate -top hier_top", "reset -init_state", "get_reset_info"):
            self.assertIn(text, gate)
        first, last = gate_line(gate, "CIV_BLK_H_H0").split(" ##1 ")
        self.assertEqual(first, "(en == 1'b0 && err == 1'b0 && pb == 2'b00 && pc == 2'b00 && rst == 1'b0 "
                                "&& (!err) && (!err))")
        self.assertEqual(last, "(en == 1'b0 && err == 1'b1 && pb == 2'b00 && pc == 2'b00 && rst == 1'b0 "
                               "&& (!(!err)))")
        cti = self.job("cti")
        h_eq_p, helper = hp.blocking_gate(cti, "h_fixture_0"), hp.blocking_gate(cti, "h_fixture_1")
        self.assertEqual((h_eq_p["status"], h_eq_p["eligible"]), ("not_blocked", False))
        self.assertEqual((helper["status"], helper["eligible"]), ("blocked", True))
        self.assertEqual(helper["joint_note"], "informational only; eligibility is individual")
        refuses(self, lambda: self.full(fake, "h-eq-p", "H", "BH", "--h-from", cti, "--h-id", "h_fixture_0"))
        bound = self.full(fake, "h", "H", "BH", "--h-from", cti, "--h-id", "h_fixture_1")
        self.assertEqual(bound["outcome"], "proved_full")
        self.assertEqual(bound["h_binding"]["gate"]["check_key"], helper["check_key"])
        close = self.full(fake, "p1", "P_TRUE", "BH", "--assume-h-job", self.job("h"))
        self.assertEqual(close["progress"][0]["status"], "reused_exact_gate")
        _, none = self.bh_gate("none-", {"H0": "covered"}, "!err")
        self.assertEqual(none["outcome"], "no_blocking_helper")

    def test_helper_gate_evidence_mutation_missing_readback_and_missing_projection(self):
        fake, _ = self.bh_gate("", {}, HELPER)
        cti = Path(self.job("cti"))
        run_dir = Path(self.state("cti")["helper_gate"]["link"]["run_dir"])
        edit_json(run_dir / "result.json", lambda r: [e.update(status="covered", validity_status="covered",
                                                               raw_reason="covered", trace_id="1")
                                                      for e in r["events"] if e.get("property") == "CIV_BLK_H_H0"])
        with self.assertRaises(hp.Refused):
            hp.blocking_gate(str(cti), "h_fixture_0")
        refuses(self, lambda: self.bound_h(fake, "h", "cti"))
        fake, _ = self.bh_gate("s-", {}, HELPER)
        edit_json(Path(self.job("s-cti")) / hp.STATE, lambda s: s["helper_gate"]["verdicts"].update(H0="blocked "))
        with self.assertRaises(hp.Refused):
            hp.blocking_gate(self.job("s-cti"), "h_fixture_0")
        fake = FakeJasper(self.root, b0=[("proven", None)], sst=[{}])
        fake.mutate["blocking_gate"] = lambda events: [e for e in events if not e["event"].startswith("blk_init")]
        self.full(fake, "r-p0")
        self.cti(fake, "r-cti", "r-p0")
        self.assertEqual(self.resume_helper(fake, "r-cti", self.response(HELPER))["outcome"], "no_blocking_helper")
        self.assertEqual(self.state("r-cti")["helper_gate"]["verdicts"]["H0"], "inconclusive_context")
        fake = FakeJasper(self.root, b0=[("proven", None)], sst=[{"signals": False}])
        self.full(fake, "x-p0")
        self.assertEqual(self.cti(fake, "x-cti", "x-p0")["outcome"], "unresolved_sst_error")

    def test_local_and_provider_gates_keep_scope_and_feedback(self):
        fake = self.m1_core("core", [("proven", None)], [("proven", None)])
        fake.queues["gate"] = [{"H1": "covered"}]
        self.cti(fake, "lcti", "core")
        self.resume_helper(fake, "lcti", self.response("pc != 2'h3", "err == 1'b0"))
        gate = gate_runs(fake)[-1]
        for text in ("elaborate -top hier_host", "hier_cut dut.b", "assume -name HIER_SUPPORT_0 {dut.pb != 2'h3}",
                     "(dut.pc != 2'h3)"):
            self.assertIn(text, gate)
        self.assertNotIn("hier_setup", gate)
        report = run(["prove-local", "--job", self.job("lcti")], fake)
        self.assertEqual(report["outcome"], "q_proved_under_certified_contracts_and_local_h")
        self.assertEqual(self.purposes(fake).count("local_helper"), 1)
        self.assertEqual([f["id"] for f in report["gate_feedback"]], ["h_fixture_1"])
        self.assertEqual(report["progress"][0]["status"], "reused_exact_gate")
        two = self.m1_core("two", [("proven", None)], [("proven", None), ("proven", None)])
        self.cti(two, "tcti", "two")
        self.resume_helper(two, "tcti", self.response("pc != 2'h3", "err == 1'b0"))
        progress = run(["prove-local", "--job", self.job("tcti")], two)["progress"]
        # Two H of one batch, both gated and proved, imported together: each reuses its own
        # gate, since the only addition is the other independently proved H of the same cut.
        self.assertEqual([p["status"] for p in progress], ["reused_certified_superset"] * 2)
        self.assertEqual(progress[0]["added_certified"], ["err == 1'b0"])
        provider, _ = self.parked("pcore", [])
        provider.queues["gate"] = [{"H0": "covered"}]
        self.cti(provider, "pj", "pcore")
        self.assertEqual(self.resume_helper(provider, "pj", self.response("ph != 2'h3"))["outcome"],
                         "no_blocking_helper")
        gate = gate_runs(provider)[-1]
        self.assertIn("elaborate -top hier_b_provider", gate)
        first, _ = gate_line(gate, "CIV_BLK_H_H0").split(" ##1 ")
        self.assertTrue(first.endswith("&& (ph != 2'h3) && (ph != 2'h3))"))   # H equal to the C itself
        refuses(self, lambda: run(["prove-provider", "--job", self.job("pj")], provider))


class TestBlockingRound05(ProviderSteps):
    """Gate checks. Gate verdicts are scripted MOCKS of native covers."""

    def bh(self, prefix, sst=None, gate=None, direct=1, p=1, texts=(HELPER,)):
        fake = FakeJasper(self.root, b0=[("proven", None)], sst=sst or [{}], gate=gate or [{}],
                          direct=[("proven", None)] * direct, p=[("proven", None)] * p)
        self.full(fake, prefix + "p0")
        self.cti(fake, prefix + "cti", prefix + "p0")
        report = self.resume_helper(fake, prefix + "cti", self.response(*texts))
        return fake, report

    def test_raw_trace_keeps_known_bits_and_default_is_unchanged(self):
        signals = {"clk": 1, "pb": 2, "en": 1}
        text = make_vcd("hier_top", list(signals), [{"pb": "1x", "en": "x"}, {"pb": "1", "en": 1}, {"pb": "x", "en": 0}])
        raw = hp.read_trace(text, "hier_top", signals, 3, raw=True)
        self.assertEqual([s["pb"] for s in raw], ["1x", "01", "xx"])   # VCD left-extension, never zero-fill
        self.assertEqual([s["en"] for s in raw], ["x", "1", "0"])
        default = hp.read_trace(text, "hier_top", signals, 3)
        self.assertEqual([s["pb"] for s in default], [None, 1, None])
        wide = make_vcd("hier_top", list(signals), [{"pb": "101", "en": 0}])
        with self.assertRaises(ValueError):
            hp.read_trace(wide, "hier_top", signals, 1, raw=True)

    def test_gate_pins_only_the_known_bits_of_a_partial_vector(self):
        def first_frame(prefix, pb):
            frames = [{"rst": 0, "en": 0, "pb": pb, "pc": 0, "err": 0}, {"rst": 0, "en": 0, "pb": 0, "pc": 0, "err": 1}]
            fake, _ = self.bh(prefix, sst=[{"frames": frames}])
            return gate_line(gate_runs(fake)[-1], "CIV_BLK_H_BASE").split(" ##1 ")[0]

        partial, zero, unknown = first_frame("p-", "1x"), first_frame("z-", "10"), first_frame("u-", "xx")
        self.assertIn("pb[1] == 1'b1", partial)
        self.assertNotIn("pb[0]", partial)
        self.assertNotIn("pb == 2'b", partial)
        self.assertIn("pb == 2'b10", zero)
        self.assertNotIn("pb", unknown.replace("(!err)", ""))

    def test_uninitialized_gate_audits_clock_and_exact_readback(self):
        for name, change in (
                ("clock", lambda events: [dict(e, clock_config="clocks clk configuration {{clk clk 2 1}}")
                                          if e.get("phase") == "full" else e for e in events]),
                ("one_bit_short", lambda events: [e for e in events if e.get("signal") != "s0"])):
            with self.subTest(case=name):
                fake = FakeJasper(self.root, b0=[("proven", None)], sst=[{}])
                fake.mutate["blocking_gate"] = change
                self.full(fake, name + "-p0")
                self.cti(fake, name + "-cti", name + "-p0")
                report = self.resume_helper(fake, name + "-cti", self.response(HELPER))
                self.assertEqual(report["outcome"], "no_blocking_helper")
                self.assertEqual(report["helper_gate"]["verdicts"]["H0"], "inconclusive_context")
        fake = self.m1_core("core", [], [])
        self.cti(fake, "lcti", "core")
        self.resume_helper(fake, "lcti", self.response("pc != 2'h3"))
        gate = gate_runs(fake)[-1]
        self.assertLess(gate.index("get_reset_info"), gate.index("hier_cut dut.b"))   # read before the cut

    def test_progress_reuses_certified_superset_and_refuses_a_removed_support(self):
        fake, _ = self.bh("", sst=[{}, {}], gate=[{}, {}], direct=2, p=3)
        self.bound_h(fake, "h1", "cti")
        self.full(fake, "p1", "P_TRUE", "BH", "--assume-h-job", self.job("h1"))
        self.cti(fake, "c2", "p1")
        self.resume_helper(fake, "c2", self.response("err == 1'b0"))
        self.full(fake, "h2", "H", "BH", "--h-from", self.job("c2"), "--h-id", "h_fixture_0")
        only_h2 = self.full(fake, "p2", "P_TRUE", "BH", "--assume-h-job", self.job("h2"))
        self.assertEqual(only_h2["outcome"], "p_proved_under_certified_h")   # P may close; progress not claimed
        self.assertEqual((only_h2["progress"][0]["status"], only_h2["progress"][0]["delta"]),
                         ("recheck_required", [HELPER]))
        both = self.full(fake, "p3", "P_TRUE", "BH", "--assume-h-job", self.job("h1"),
                         "--assume-h-job", self.job("h2"))
        self.assertEqual([p["status"] for p in both["progress"]], ["reused_certified_superset", "reused_exact_gate"])

    def test_c_witness_rederives_from_its_retained_run_not_a_copied_trace(self):
        sibling = FakeJasper(self.root, cut=[("cex", TRUE_CEX)], replay=["unreachable"])
        self.start(sibling, name="sibling")
        other = self.state("sibling")["witness"]["cut"]["trace"]
        mutations = {
            "sibling_trace_same_bytes": lambda s: s["witness"]["cut"]["trace"].update(copy=other["copy"]),
            "claimed_run_id": lambda s: s["witness"]["cut"].update(run_id="run-elsewhere"),
            "claimed_purpose": lambda s: s["witness"]["cut"].update(purpose="abstract_consumer_conditional"),
        }
        for name, change in mutations.items():
            with self.subTest(mutation=name):
                fake = FakeJasper(self.root, cut=[("cex", TRUE_CEX)], replay=["unreachable"])
                self.start(fake, name=name)
                self.assertEqual(self.state(name)["witness"]["cut"]["trace"]["sha256"], other["sha256"])
                edit_json(Path(self.job(name)) / hp.STATE, change)
                refuses(self, lambda: self.resume(fake, LEGAL, name=name))
                self.assertEqual(gate_runs(fake), [])

    def test_blocking_gate_api_binds_the_admitted_formula(self):
        self.bh("")
        cti = self.job("cti")
        self.assertTrue(hp.blocking_gate(cti, "h_fixture_0", HELPER)["eligible"])
        with self.assertRaises(hp.Refused):
            hp.blocking_gate(cti, "h_fixture_0", "pb != 2'h3")
        with self.assertRaises(hp.Refused):
            hp.blocking_gate(cti, "h_fixture_9")


if __name__ == "__main__":
    unittest.main()
