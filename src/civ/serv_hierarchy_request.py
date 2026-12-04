"""Typed request/response bridge for SERV hierarchy contract generation.

Data plumbing only; no controller, no native call, no model call.

  request   reads one serv_hierarchy job: the prepared bytes (hash-checked), the
            boundary table (re-checked against those bytes), one consumer phase
            with an exported abstract counterexample, the connected replay of
            that counterexample (which must be spurious), the waveform it came
            from (digest-checked) and optional earlier provider/consumer phases
            as feedback. It writes one fresh `contract_candidates` request in the
            `vector_interface_v1` dialect that `civ.claude_provider` /
            `civ.measured_claude_provider` read on stdin.
  response  binds one provider answer to the exact request bytes, validates it
            with `generation.validate_response`, re-admits every candidate with
            `serv_hierarchy.check_contract` (single-cycle, or hold_v1 / capture_v1 only
            when the request opted in with `--shape`), and writes a fresh native
            contracts file `{"contracts": [{name, expression, origin}]}` with the
            formulas byte for byte. Refused or unsupported candidates stay
            visible in `not_imported`; nothing is rewritten.

Q=H. When the consumer record carries a Q=H goal (serv_hierarchy_native), the request
is the same contract task over the same interface; only its target block and the
instructions' subject state the goal (a global helper, not an original target) and
the replay violation is the goal's `!(H)`. Without a goal every byte is unchanged.

M1. When the consumer record carries proved local helpers, the request states them (exact
expression, id, proof/gate run identity) in context.local_helpers and environment, and the
blocking-gate description names them. Without local helpers every byte is unchanged.

Consumer context (`request --consumer-context`, opt-in). The request also carries
context.consumer_side: the retained modules that read the cut outputs directly, found
structurally in the pinned parent file (named-port instantiations of pinned modules whose
non-output connection names a cut output's parent net), their pinned source text, and the
per-frame witness values of the variables the consumer's own exported waveform declares in
their scopes (unknown stays null; nothing is added to the export). Both parts are bounded and
truncated deterministically with a recorded note, within the provider's 1 MiB request record
limit, and context.consumer_context is true. These are observations only: the contract
interface, grammar, admission, gate and provider proof are unchanged. Without the option every
byte is unchanged.

Scope sources (`request --scope-sources`, opt-in). context.sources also holds the pinned
source file of every module instantiated in the provider proof scope other than the boundary
module itself, never the cut-away side (scope_source_files: the instance's own subtree for a
module-scope provider; the parent instance's subtree without the parent file and the cut for a
behind_cut provider), each also listed in context.source_sha256, and the instructions end with
one neutral sentence naming those files. When the scope holds no other module nothing is added.
Without the option every byte is unchanged.

Feedback inputs (divergence reports made with the native feedback-inputs phase, opt-in). When
the report lists retained inputs that are driven inside the provider proof scope by logic fed
from cut outputs, context.divergence.feedback_inputs holds each one with its driver instances
and the cut outputs in its fan-in, and the divergence text ends with one neutral sentence (those
inputs were not held fixed by the report). An empty list adds nothing; the trace shown is
unchanged. Reports made without the phase carry no such field and every byte is unchanged.

Trust boundary. Phase `record.json` files are self-declared. This bridge checks
only their mutual identity (job, case, boundary, consumer run, target, trace),
the prepared source hashes, the boundary/source table and the exported waveform
digest. It re-derives no native verdict: the caller must revalidate the consumer
and replay phases with `serv_hierarchy_native` before calling `request`. Nothing
in a request or a converted contracts file is proof; a contract counts only once
the native provider phase certifies it and the consumer imports it.
"""

import argparse
import json
from pathlib import Path
import re
import sys

from . import generation
from .generation import (
    CAPTURE_SHAPE, CONTRACT_CANDIDATES, HOLD_SHAPE, MAX_CAPTURE_ARGUMENT, MAX_CAPTURE_EXPRESSION,
    MAX_HOLD_EXPRESSION, MAX_PREV_EXPRESSION, MAX_PREV_PART, MAX_VECTOR_EXPRESSION,
    HIST_SHAPE, MAX_HIST_ARGUMENT, MAX_HIST_DEPTH, MAX_HIST_EXPRESSION, MAX_HIST_PASTS,
    MAX_VECTOR_SIGNALS, PREV_SHAPE, SINGLE_CYCLE_SHAPE, VECTOR_DIALECT, VECTOR_NAMESPACE, VECTOR_OPERATORS,
    GenerationRequest, digest, json_bytes, unique_object,
)


BRIDGE = "serv_hierarchy_request"
SCHEMA_VERSION = 1
ADAPTER = "serv_hierarchy"
MAX_CANDIDATES = 3
UNRESOLVED = "abstract_cex_unresolved"
SPURIOUS = "spurious_for_this_projection"
# The native contracts-file name rule (serv_hierarchy_native.CONTRACT_NAME).
CONTRACT_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
PHASE_NAME = re.compile(r"(consumer|replay|provider|blocking|diverge)-[0-9a-f]{12}")
# The soft side of the hard pre-proof gate (serv_hierarchy_native blocking), opt-in.
GATE_INSTRUCTION = (
    " Before any proof, each candidate is checked on its own against the supplied witness in "
    "this same abstract consumer: only a candidate that excludes that witness is proved, and "
    "it is then proved independently. So each candidate must both exclude the witness in "
    "context.trace and hold for every behaviour of the real module, as a general relation "
    "rather than a restatement of one frame. Unknown (null) witness values are unknown, not "
    "zero; a candidate that excludes the witness but is false is refuted by its proof."
)
# M1 consumer-local helpers (serv_hierarchy_native.LOCAL_KIND): at most one batch of
# serv_bc_loop's max_helpers (2). A consumer record without them builds the same bytes.
LOCAL_KIND = "local_helper"
MAX_LOCAL_HELPERS = 2
# The request-side description of each opt-in template. Generic: no design name,
# port or answer appears here; the request's own interface supplies the names.
HOLD_TEMPLATE = {
    "template": "(<E> == 1'b<V>) |=> (<P1> == $past(<P1>) && ... && <Pk> == $past(<Pk>))",
    "placeholders": "<E>: one declared one-bit interface input (kind cut_instance_input); "
                    "<V>: 0 or 1; <P1>..<Pk>: k >= 1 distinct declared interface outputs "
                    "(kind cut_instance_output), whole ports, each named on both sides",
    "meaning": "whenever <E> equals <V> in a cycle, every listed output has the same value "
               "in the next cycle as in that cycle",
    "sampling": "one clock; the condition is read at cycle t and each comparison at t+1, "
                "from cycle 0, with no reset or first-sample guard",
    "whitespace": "spaces between tokens are free; no other token may be added",
    "max_characters": MAX_HOLD_EXPRESSION,
    "proof": "proved alone in the isolated provider (free inputs, every register X); a wrong "
             "input, value or output list is refuted there and reported, never assumed",
}
CAPTURE_TEMPLATE = {
    "template": "(<E> == 1'b<V>) |=> (<P1> == $past(<G1>) && ... && <Pk> == $past(<Gk>))",
    "placeholders": "<E>: one declared one-bit interface input (kind cut_instance_input); <V>: 0 or "
                    "1; <P1>..<Pk>: k >= 1 distinct declared interface outputs (kind "
                    "cut_instance_output), whole ports; each <Gi>: one single-cycle expression under "
                    "this grammar's operators and literals that names only declared interface inputs "
                    "(at least one; <E> may appear) and no output, no $past and nothing else",
    "meaning": "whenever <E> equals <V> in a cycle, each listed output in the next cycle equals "
               "its <Gi> evaluated on the inputs of that cycle",
    "sampling": "one clock; the condition and every <Gi> are read at cycle t and each comparison "
                "at t+1, from cycle 0, with no reset or first-sample guard",
    "vectors": "whole-port values, exactly as in this grammar: a port declared [msb:lsb] has value "
               "bit 0 at declared index lsb, so inside <Gi> a right shift by k brings declared "
               "index lsb+k to bit 0 (see port_declarations); no bit or part selects",
    "sizing": "the text is evaluated with native SystemVerilog sizing over unsigned values: write "
              "each <Gi> so that its value is the intended value of <Pi> (for example a comparison "
              "for a one-bit output, or an explicit mask)",
    "constants": "an output fact that reads no input is a single_cycle contract, not this template",
    "whitespace": "spaces between tokens are free; no other token may be added",
    "max_characters": MAX_CAPTURE_EXPRESSION,
    "max_characters_per_argument": MAX_CAPTURE_ARGUMENT,
    "proof": "proved alone in the isolated provider (free inputs, every register X); a wrong "
             "input, value, output or expression is refuted there and reported, never assumed",
}
PREV_TEMPLATE = {
    "template": "(<P>) |=> (<Q>)",
    "placeholders": "<P> and <Q>: each one single-cycle expression under this grammar's operators and "
                    "literals over declared interface ports (inputs or outputs, kinds cut_instance_input "
                    "and cut_instance_output); no $past, no |=> and nothing else inside either side",
    "meaning": "whenever <P> holds in a cycle, <Q> holds in the next cycle",
    "sampling": "one clock; <P> is read at cycle t and <Q> at t+1, from cycle 0, with no reset or "
                "first-sample guard; nothing is required at cycle 0",
    "vectors": "whole-port values, exactly as in this grammar: a port declared [msb:lsb] has value "
               "bit 0 at declared index lsb, so a right shift by k brings declared index lsb+k to bit 0 "
               "(see port_declarations); no bit or part selects",
    "sizing": "each side is evaluated with native SystemVerilog sizing over unsigned values and used as "
              "a truth value",
    "whitespace": "spaces between tokens are free; no other token may be added",
    "max_characters": MAX_PREV_EXPRESSION,
    "max_characters_per_side": MAX_PREV_PART,
    "proof": "proved alone in the isolated provider (free inputs, every register X); a false relation "
             "is refuted there and reported, never assumed",
}
# hist_v1 (opt-in, only when the request lists it): the model-facing description of the grammar in
# generation.hist_v1_shape. Generic: no boundary, contract or case wording.
HIST_TEMPLATE = {
    "template": "<E>, where any operand of <E> may also be $past(<A>, <N>)",
    "placeholders": "<E>: one expression under this grammar's operators and literals over declared interface "
                    "ports (inputs or outputs, kinds cut_instance_input and cut_instance_output) that contains "
                    "at least one $past term and no |=>; <A>: one single-cycle expression under the same rules, "
                    "with no $past inside; <N>: one decimal from 1 to " + str(MAX_HIST_DEPTH),
    "meaning": "<E> holds in every cycle, where $past(<A>, <N>) is the value <A> had <N> cycles earlier",
    "sampling": "one clock; <E> is checked verbatim at every posedge from cycle 0 with no added guard; at a cycle "
                "t < <N> the value of $past(<A>, <N>) lies before cycle 0 and is unconstrained, so the proof must "
                "hold for every such value",
    "vectors": "whole-port values, exactly as in this grammar: a port declared [msb:lsb] has value bit 0 at "
               "declared index lsb, so a right shift by k brings declared index lsb+k to bit 0 (see "
               "port_declarations); no bit or part selects; $past(<A>, <N>) has the width of <A>",
    "sizing": "evaluated with native SystemVerilog sizing over unsigned values and used as a truth value",
    "whitespace": "spaces between tokens are free; no other token may be added",
    "max_characters": MAX_HIST_EXPRESSION,
    "max_characters_per_argument": MAX_HIST_ARGUMENT,
    "max_depth": MAX_HIST_DEPTH,
    "max_past_terms": MAX_HIST_PASTS,
    "proof": "proved alone in the isolated provider (free inputs, every register X); a false relation "
             "is refuted there and reported, never assumed",
}
# Opt-in provider scope "behind_cut" (boundary.provider_scope): the truthful replacements of the
# isolated-provider wording. Only a request on such a boundary uses them.
BEHIND_CUT_PROOF = ("proved alone behind the cut (this same testbench, initial state and original assumptions, "
                    "every output of {cut} free, every register behind the cut unknown at cycle 0); a false "
                    "relation is refuted there and reported, never assumed")
STOCK_PROVER_SENTENCE = ("Each is first proved alone with the module as its own top, every register unknown at "
                         "cycle 0 and every input free; a contract that fails there is discarded and does not "
                         "refute the target.")
BEHIND_CUT_PROVER_SENTENCE = (
    "Each is first proved alone in the design behind the cut: this same testbench, initial state and original "
    "assumptions, with every output of the instance {cut} cut free by stopat and nothing assumed about them, so "
    "that {inst} keeps its own connections to everything except {cut}; every register behind the cut is "
    "unknown at cycle 0. A contract that fails there is discarded and does not refute the target.")


def behind_cut_text(boundary, text):
    """`text` with the isolated-provider sentence replaced, for a behind_cut boundary only."""
    if getattr(boundary, "provider_scope", "module") != "behind_cut":
        return text
    if text.count(STOCK_PROVER_SENTENCE) != 1:
        raise Refused("The provider sentence must occur exactly once in the instructions")
    return text.replace(STOCK_PROVER_SENTENCE, BEHIND_CUT_PROVER_SENTENCE.format(
        cut=boundary.behind_cut_cut, inst=boundary.instance))


# Opt-in divergence report (`request --divergence PHASE`, serv_bc_loop init --divergence-report). Neutral text:
# where the witness leaves the real module and on which output(s); never which contract to write.
DIVERGENCE_ADMISSION_RULE = "blamed_output_required"
RELEVANCE_ADMISSION_RULE = "relevant_output_required"
DIVERGENCE_ADMISSIONS = ("all", DIVERGENCE_ADMISSION_RULE, RELEVANCE_ADMISSION_RULE)
DIVERGENCE_SCOPES = {
    "behind_cut": "the provider scope behind the cut (context.provider_scope): this same testbench, initial state "
                  "and original assumptions with every output of {cut} free",
    "module": "the provider scope: the module {module} as its own top, every register unknown at cycle 0, inputs "
              "fixed to the witness values (no reset applied)",
}
DIVERGENCE_TEXT = {
    "single": (
        " context.divergence locates where this witness first leaves the behaviour of the real module in "
        "context.divergence.scope: with the instance inputs (and reset) fixed to their witness values in every frame up "
        "to context.divergence.first_infeasible_frame, and every cut output fixed to its witness value in the "
        "frames before it, the witness value at that frame of each output in context.divergence.blamed_outputs is "
        "impossible for the real module." + "{horizons}"),
    "joint": (
        " context.divergence locates where this witness first leaves the behaviour of the real module in "
        "context.divergence.scope: with the instance inputs (and reset) fixed to their witness values in every frame up "
        "to context.divergence.first_infeasible_frame, and every cut output fixed to its witness value in the "
        "frames before it, the witness values at that frame of the outputs in context.divergence.blamed_outputs "
        "cannot occur together for the real module, although none of them is impossible alone." + "{horizons}"),
    "unlocalized": (
        " context.divergence reports the first frame (context.divergence.first_infeasible_frame) at which this "
        "witness's cut-output values are impossible for the real module in context.divergence.scope, given the "
        "inputs (and reset) and the earlier frames, but no output or set of outputs could be singled out "
        "(context.divergence.at_frame)."),
    "inputs": (
        " context.divergence reports that at context.divergence.first_infeasible_frame the witness's own instance "
        "input values (not its cut outputs) are impossible in context.divergence.scope given the earlier frames; "
        "no cut output is blamed."),
    "none": (
        " context.divergence reports that the whole witness (every frame's inputs, reset and cut-output values) is "
        "possible for the real module in context.divergence.scope. The witness is spurious only in the full "
        "design, so a relation over these ports alone may not exclude it."),
    "undetermined": (
        " context.divergence reports that the frame where this witness leaves the real module's behaviour, or the "
        "output responsible, could not be determined within its limits; it lists what was established."),
}
DIVERGENCE_HORIZON_TEXT = (
    " context.divergence.horizons gives, for each output, the first frame at which the inputs together with that "
    "one output's witness values are impossible for the real module, the other outputs left free. An output that "
    "departs early need not be one the violated property depends on; which outputs matter is for the contract "
    "author to judge from context.trace and the property.")
# Relevance variant (serv_bc_loop init --divergence-relevance): only the cut outputs in the targets' cone of influence
# in the cut design are pinned and examined. Its own text; the texts above are unchanged.
RELEVANCE_LEAD = (
    " context.divergence.relevance.relevant_outputs are the cut outputs that can influence the violated targets in "
    "the cut design (their structural cone of influence with the cut applied); the outputs in "
    "context.divergence.relevance.out_of_cone_outputs cannot influence these targets in the cut design, so a contract "
    "that constrains only them cannot remove the cause of this counterexample. Only the relevant outputs are pinned "
    "and examined in this report; the others are left free.")
RELEVANCE_UNAVAILABLE_LEAD = (
    " The cone-of-influence query was not usable, so every cut output is treated as relevant in this report "
    "(context.divergence.relevance.note).")
RELEVANCE_TEXT = {
    "diverges": (
        " context.divergence.headline gives the earliest frame at which the inputs (and reset) together with one "
        "relevant output's witness values, in every frame up to it, are impossible for the real module in "
        "context.divergence.scope, and that output; context.divergence.horizons gives this frame for each relevant "
        "output. context.divergence.first_infeasible_frame and context.divergence.blamed_outputs locate where the "
        "inputs and all relevant outputs together first become impossible."),
    "none": (
        " With only the relevant outputs pinned, the whole witness (inputs, reset and relevant-output values in every "
        "frame) is possible for the real module in context.divergence.scope."),
    "inputs": DIVERGENCE_TEXT["inputs"],
    "undetermined": DIVERGENCE_TEXT["undetermined"],
}
RELEVANCE_ADMISSION_TEXT = (
    " Only candidates that reference at least one output in context.divergence.relevance.relevant_outputs are "
    "admitted; any other candidate is reported as not imported.")
RELEVANCE_MEANING = (
    " relevance: relevant_outputs and out_of_cone_outputs of the cut design (method), per_target the relevant "
    "outputs of each original target; coupled_by_contracts: out-of-cone outputs that a contract assumed in this "
    "round's consumer references (a contract is a constraint, not a connection, so the output stays out of the "
    "cone); headline: the earliest horizon among the relevant outputs, with the output(s); complete false means "
    "some relevant output's horizon was not determined, so an earlier one is not ruled out.")
# Feedback-inputs variant (serv_bc_loop init --divergence-feedback-inputs): retained inputs driven inside the provider
# scope are not pinned by the report; one neutral sentence says so. Absent when the scope drives no retained input.
FEEDBACK_TEXT = (
    " The retained inputs in context.divergence.feedback_inputs are driven inside the scope where contracts are "
    "proved, by logic fed from the cut outputs listed with each (cut_outputs_in_fanin); in the consumer their values "
    "therefore follow free cut outputs, and this report does not hold them fixed.")
DIVERGENCE_ADMISSION_TEXT = (
    " Only candidates that reference at least one output in context.divergence.blamed_outputs are admitted; any "
    "other candidate is reported as not imported.")
DIVERGENCE_MEANING = (
    "frame k is frame k of context.trace (frame 0 is the reset cycle). first_infeasible_frame: the first frame at "
    "which no behaviour of the real module in this scope matches the witness, with inputs (and reset) fixed in every "
    "frame up to it and every cut output fixed in the frames before it; at_frame: per output, its witness value "
    "there and whether that value alone is possible; blamed_outputs: the outputs whose witness value there is "
    "impossible alone or, if none is, the outputs a joint impossibility needs; allowed_values: for a blamed "
    "output of at most 2 bits, which values the real module can show there; horizons: per output, the first frame "
    "t at which the inputs (and reset) of frames 0..t together with that one output's witness values in frames "
    "0..t are impossible, the other outputs left free (inputs_only: the inputs alone; null: possible in every "
    "frame or not determined, see state). A blamed output at the first infeasible frame need not be the output "
    "whose behaviour matters to the violated property; the horizons show when each output on its own departs "
    "from the real module. unknown means not determined, never possible or impossible.")


TRACE_FILE = re.compile(r"civ-trace-[0-9]+\.vcd")
MAX_ORIGIN = 200
TRUST = (
    "Phase record.json files are self-declared; this bridge checked only their mutual identity, "
    "the prepared source hashes, the boundary/source table and the exported waveform digest. No "
    "native verdict was re-derived here; the parent revalidates consumer and replay phases with "
    "serv_hierarchy_native first. Nothing in this file is proof."
)


class Refused(ValueError):
    """The bridge refused to build or convert."""


def _h():
    # Imported on use so this module loads before the SERV code is integrated.
    from . import serv_hierarchy
    return serv_hierarchy


def read_json(path):
    data = Path(path).read_bytes()
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=unique_object), data
    except (UnicodeDecodeError, ValueError) as exc:
        raise Refused(f"{path} is not one JSON document: {exc}") from exc


def write_new(path, data):
    path = Path(path)
    if not path.parent.is_dir():
        raise Refused(f"Output directory does not exist: {path.parent}")
    try:
        with path.open("xb") as stream:
            stream.write(data)
    except FileExistsError as exc:
        raise Refused(f"Refusing to overwrite {path}") from exc
    return path


# --- job, prepared bytes and boundary -------------------------------------------

def load_job(job):
    h = _h()
    job = Path(job).resolve(strict=True)
    record, raw = read_json(job / "job.json")
    if record.get("adapter") != ADAPTER or record.get("boundary") not in h.BOUNDARIES:
        raise Refused("job.json is not a serv_hierarchy job with a known boundary")
    boundary = h.BOUNDARIES[record["boundary"]]
    if record.get("instance") != boundary.instance or record.get("module") != boundary.module:
        raise Refused("job.json instance/module differ from the boundary table")
    prepared = job / "prepared"
    if digest((prepared / "case.json").read_bytes()) != record.get("prepared_case_sha256"):
        raise Refused("Source drift: prepared case.json is not the one this job started with")
    pins, pins_raw = read_json(prepared / "prepared.json")
    if pins.get("case_id") != record.get("case_id") or not isinstance(pins.get("sha256"), dict):
        raise Refused("prepared.json does not belong to this job's case")
    for name, expected in sorted(pins["sha256"].items()):
        path = prepared / name
        if Path(name).name != name or not path.is_file() or digest(path.read_bytes()) != expected:
            raise Refused(f"Source drift: prepared {name} no longer matches prepared.json")
    meta, meta_raw = read_json(prepared / "hierarchy-case.json")
    case = meta.get("case") if isinstance(meta, dict) else None
    if not isinstance(case, dict) or case.get("case_id") != record["case_id"]:
        raise Refused("hierarchy-case.json names another case")
    spec = f"insn_{case.get('insn')}.v"
    needed = tuple(dict.fromkeys((boundary.source_file, boundary.parent_file, "serv_top.v", "serv.init",
                                  "rvfi_insn_check.sv", spec)))
    missing = [name for name in needed if name not in pins["sha256"]]
    if missing:
        raise Refused(f"prepared.json does not pin {missing}")
    texts = {name: (prepared / name).read_text() for name in needed}
    check = h.verify_source(boundary, texts[boundary.source_file], texts[boundary.parent_file])
    if record.get("source_check") != check:
        raise Refused("The boundary/source check differs from the one recorded at job start")
    return {
        "dir": job, "record": record, "boundary": boundary, "case": case, "spec": spec,
        "texts": texts, "pins": pins["sha256"],
        "digests": {"job.json": digest(raw), "prepared.json": digest(pins_raw),
                    "hierarchy-case.json": digest(meta_raw),
                    "case.json": record["prepared_case_sha256"]},
    }


IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def table_integers(boundary):
    """{name: int} of the boundary table's parameters whose value is an integer literal."""
    h = _h()
    values = {name: h.literal_value(value) for name, value in boundary.parameters}
    return {name: value for name, value in values.items() if type(value) is int}


# A range bound of the bounded form the source check already evaluates (`h._eval_bounds`):
# a decimal literal, a table parameter or `$clog2(<literal or table parameter>)`, optionally
# followed by `+` or `-` one literal or table parameter.
BOUND_FORM = re.compile(r"(?:\$clog2\(\s*\w+\s*\)|\w+)\s*(?:[+-]\s*\w+)?")
BOUND_NAME = re.compile(r"(?<![$\w])[A-Za-z_]\w*")


def range_bound(text, boundary):
    """One declared range bound as an index, or None (unknown, never guessed).

    A plain decimal literal, or a bare identifier naming one of the boundary table's
    parameters (the values the consumer/provider readbacks verify natively) whose value is
    an integer literal (`h.literal_value`), resolves as before. Beyond that, exactly the
    bounded form the source check evaluates (`h._eval_bounds`) resolves, over those same
    table values only: `$clog2(p)`, and `p - k` / `p + k`, where p and k are each a literal
    or such a table parameter (for example `width-1` or `$clog2(depth)-1`). The module's own
    default text (for example `B = W-1`) is never evaluated; a bound naming an unknown or
    non-literal parameter, any other expression, or a negative result stays unknown.
    """
    text = text.strip()
    if text.isdigit():
        return int(text)
    parameters = dict(boundary.parameters)
    if IDENTIFIER.fullmatch(text) and text in parameters:
        value = _h().literal_value(parameters[text])
        return value if type(value) is int else None
    if not BOUND_FORM.fullmatch(text):
        return None
    h = _h()
    try:
        value, _ = h._eval_bounds(f"{text}:0", table_integers(boundary))
    except (h.Refused, ValueError):
        return None
    return value if value >= 0 else None


def range_bindings(range_text, boundary):
    """{parameter: value} of the table parameters a resolved declared range's bounds read;
    {} for a literal or unknown range. Each name is read from the bound text itself (the
    argument of `$clog2(...)` included), never from the module's default text."""
    inner = range_text.strip()[1:-1] if range_text else ""
    bounds = [b.strip() for b in inner.split(":")]
    if len(bounds) != 2 or None in (range_bound(b, boundary) for b in bounds):
        return {}
    integers = table_integers(boundary)
    names = [n for b in bounds for n in BOUND_NAME.findall(b) if n != "clog2"]
    return {n: integers[n] for n in dict.fromkeys(names) if n in integers}


def declared_ranges(text, boundary):
    """name -> (range text, msb, lsb) of each port as declared in the module source.

    The range text is kept verbatim. Its bounds resolve to indices only through
    `range_bound` (literal, table parameter, or the source check's bounded `$clog2`/`+`/`-`
    form over table values); otherwise msb/lsb stay None. A
    resolved range whose span is not the table width is refused, as a literal one is.
    """
    body = re.sub(r"//[^\n]*", " ", re.sub(r"/\*.*?\*/", " ", text, flags=re.S))
    header = re.search(rf"\bmodule\s+{boundary.module}\b(.*?)\);", body, flags=re.S)
    if header is None:
        raise Refused(f"No module {boundary.module} header in the pinned source")
    found = {}
    for port in boundary.ports:
        match = re.search(rf"\b(?:input|output|inout)\s+(?:wire\s+|reg\s+)?(?:\[([^\]]+)\]\s*)?"
                          rf"{port.name}\b", header.group(1))
        if match is None:
            raise Refused(f"Port {port.name} is not declared in the pinned {boundary.module} header")
        text_range = match.group(1)
        if text_range is None:
            found[port.name] = ("", 0, 0)
            continue
        bounds = [range_bound(b, boundary) for b in text_range.split(":")]
        if len(bounds) == 2 and None not in bounds:
            msb, lsb = bounds
            if abs(msb - lsb) + 1 != port.width:
                raise Refused(f"Declared range [{text_range}] of {port.name} is not {port.width} bits")
            found[port.name] = (f"[{text_range.strip()}]", msb, lsb)
        else:
            found[port.name] = (f"[{text_range.strip()}]", None, None)
    return found


def select_interface(boundary, names):
    """The ports the request may name: by default every non-clock port, in table order.

    An explicit subset stays possible and is recorded per port in the request; an
    interface larger than the dialect allows is refused, never silently filtered.
    """
    usable = [p for p in boundary.ports if p.name != boundary.clock]
    if not names:
        names = [p.name for p in usable]
    by_name = {p.name: p for p in usable}
    unknown = sorted(set(names) - set(by_name))
    if unknown:
        raise Refused(f"{unknown} are not non-clock {boundary.module} ports")
    if len(set(names)) != len(names) or not 1 <= len(names) <= MAX_VECTOR_SIGNALS:
        raise Refused(f"A contract interface needs 1..{MAX_VECTOR_SIGNALS} distinct ports")
    chosen = [by_name[name] for name in names]
    if not any(p.direction == "output" for p in chosen):
        raise Refused("A contract interface must include at least one cut output")
    return chosen


# --- retained-input projection from the exported waveform ---------------------------
#
# A cut may leave the instance's own input ports out of the waveform. Each retained
# input is then read from its source-verified parent connection: a plain identifier
# or a constant part select, in the instance's parent scope. Nothing is evaluated,
# nothing is guessed: any other form, an ambiguous or inconsistent declaration, or an
# unresolved bit leaves the value null with a recorded reason. These values only
# inform the request; they add no constraint to any replay or proof.

VCD_RANGE = re.compile(r"\[(\d+)(?::(\d+))?\]")
CONNECTION = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(?:\[(\d+):(\d+)\])?")


def vcd_declarations(text, paths):
    """path -> {width, range} for the wanted paths, from the VCD header only.

    A path declared more than once, declared by bit, or with a range that
    disagrees with its width maps to {"problem": reason} instead.
    """
    scope, found = [], {}
    for line in text.splitlines():
        words = line.split()
        if not words:
            continue
        if words[0] == "$scope":
            scope.append(words[2])
        elif words[0] == "$upscope":
            scope.pop()
        elif words[0] == "$enddefinitions":
            break
        elif words[0] == "$var" and len(words) >= 6:
            name = words[4]
            path = ".".join(scope + [re.sub(r"\[[^\]]*\]$", "", name)])
            if path not in paths:
                continue
            if path in found or "[" in name:
                found[path] = {"problem": "declared more than once or bit by bit in the trace"}
                continue
            width, rng = int(words[2]), None
            if words[5] != "$end":
                match = VCD_RANGE.fullmatch(words[5])
                if match is None:
                    found[path] = {"problem": f"unreadable declared range {words[5]}"}
                    continue
                msb = int(match.group(1))
                lsb = int(match.group(2)) if match.group(2) is not None else msb
                if abs(msb - lsb) + 1 != width:
                    found[path] = {"problem": f"declared range {words[5]} is not {width} bits"}
                    continue
                rng = (msb, lsb)
            found[path] = {"width": width, "range": rng}
    return found


def _fmt(rng):
    return "scalar" if rng is None else f"[{rng[0]}:{rng[1]}]"


def projection_plans(text, boundary, ranges):
    """Per retained input: which VCD path and which of its bits give the port value."""
    h = _h()
    parent_scope = f"{h.TOP}.{boundary.instance.rsplit('.', 1)[0]}"
    candidates = {}
    for port in boundary.inputs:
        if port.name == boundary.clock:
            continue
        connection = CONNECTION.fullmatch(port.parent_net)
        candidates[port.name] = (
            f"{h.TOP}.{boundary.instance}.{port.name}",
            f"{parent_scope}.{connection.group(1)}" if connection else None, connection)
    declared = vcd_declarations(text, {p for c in candidates.values() for p in c[:2] if p})
    plans = {}
    for port in boundary.inputs:
        if port.name not in candidates:
            continue
        own_path, parent_path, connection = candidates[port.name]
        text_range, msb, lsb = ranges[port.name]
        port_range = None if not text_range else (msb, lsb)
        plan = {"port_range": text_range or "scalar", "width": port.width,
                "source": None, "vcd_path": None, "vcd_declaration": None,
                "parent_connection": port.parent_net, "slice": None, "reason": None,
                "tried": []}
        plans[port.name] = plan
        if text_range and (msb is None or msb < lsb):
            plan["reason"] = f"declared port range {text_range} is not a literal descending range"
            continue
        own = declared.get(own_path)
        if own is None:
            plan["tried"].append(f"{own_path}: not in the trace")
        elif "problem" in own:
            plan["tried"].append(f"{own_path}: {own['problem']}")
        elif own["width"] == port.width and (
                own["range"] == port_range or (port_range in (None, (0, 0)) and own["range"] in (None, (0, 0)))):
            # A scalar and a one-bit [0:0] declaration name the same single bit (index 0).
            plan.update(source="instance_port", vcd_path=own_path,
                        vcd_declaration=_fmt(own["range"]), slice=None)
            continue
        else:
            plan["tried"].append(f"{own_path}: declared {own['width']} bits {_fmt(own['range'])}, "
                                 f"does not cover the port {plan['port_range']}")
        if connection is None:
            plan["reason"] = (f"parent connection {port.parent_net!r} is not a plain identifier "
                              "or constant part select")
            continue
        parent = declared.get(parent_path)
        if parent is None or "problem" in parent:
            plan["reason"] = f"{parent_path}: " + (parent or {}).get("problem", "not in the trace")
            continue
        selected = None
        if connection.group(2) is not None:
            selected = (int(connection.group(2)), int(connection.group(3)))
        span = parent["range"] or (0, 0)
        if span[0] < span[1] or (selected is not None and selected[0] < selected[1]):
            plan["reason"] = f"{parent_path}: ascending ranges are not projected"
            continue
        if selected is None:
            if parent["width"] != port.width:
                plan["reason"] = (f"{parent_path} is {parent['width']} bits but the whole-net "
                                  f"connection drives a {port.width}-bit port")
                continue
            cut = None
        else:
            if not span[1] <= selected[1] <= selected[0] <= span[0]:
                plan["reason"] = (f"{parent_path} declares {_fmt(parent['range'])}, which does not "
                                  f"contain the connected select {_fmt(selected)}")
                continue
            if selected[0] - selected[1] + 1 != port.width:
                plan["reason"] = (f"connected select {_fmt(selected)} is not the port's "
                                  f"{port.width} bits")
                continue
            cut = (span[0] - selected[0], span[0] - selected[1] + 1)
        plan.update(source="parent_connection", vcd_path=parent_path,
                    vcd_declaration=_fmt(parent["range"]),
                    slice=None if cut is None else _fmt(selected))
        plan["_cut"] = cut
    return plans


def project_inputs(samples, plans, keep_partial=False):
    """Per-frame port values (MSB first, port width) and the null reasons.

    By default (the request trace) a value with any unresolved bit is null. With
    `keep_partial` (the blocking gate) a declared-width value with x/z bits is kept
    as is, so its known bits can be pinned and its unknown bits stay free; it is
    still listed in `unresolved`, marked `partial`. Nothing is ever zero-filled.
    """
    frames, unresolved = [], []
    for index, sample in enumerate(samples):
        values = {}
        for name, plan in plans.items():
            value, reason = None, plan["reason"]
            if plan["vcd_path"]:
                raw = sample.get(plan["vcd_path"])
                cut = plan.get("_cut")
                bits = raw if raw is None or cut is None else raw[cut[0]:cut[1]]
                if bits is None:
                    reason = "no value in the trace at this frame"
                elif len(bits) != plan["width"] or not set(bits.lower()) <= {"0", "1", "x", "z"}:
                    reason = f"unresolved bits {bits!r}"
                elif not set(bits) <= {"0", "1"}:
                    reason = f"unresolved bits {bits!r}"
                    if keep_partial:
                        values[name] = bits.lower()
                        unresolved.append({"frame": index, "port": name, "reason": reason, "partial": True})
                        continue
                else:
                    value = bits
            values[name] = value
            if value is None:
                unresolved.append({"frame": index, "port": name, "reason": reason})
        frames.append(values)
    for plan in plans.values():
        plan.pop("_cut", None)
    return frames, unresolved


# --- phase records ----------------------------------------------------------------

def phase(job, path, kind):
    path = Path(path).resolve(strict=True)
    match = PHASE_NAME.fullmatch(path.name)
    if path.parent != job["dir"] / "phases" or match is None or match.group(1) != kind:
        raise Refused(f"{path} is not a {kind} phase directory of this job")
    record, raw = read_json(path / "record.json")
    if record.get("phase") != kind:
        raise Refused(f"{path}/record.json is not a {kind} record")
    if kind != "replay" and (record.get("case_id") != job["record"]["case_id"]
                             or record.get("boundary") != job["boundary"].key):
        raise Refused(f"{path} belongs to another case or boundary")
    return path, record, digest(raw)


def witness(job, consumer_dir, replay_dir):
    """The spurious abstract counterexample, bound across consumer, replay and waveform."""
    h = _h()
    consumer_dir, consumer, consumer_sha = phase(job, consumer_dir, "consumer")
    replay_dir, replay, replay_sha = phase(job, replay_dir, "replay")
    call = consumer.get("call") or {}
    if consumer.get("cut_valid") is not True:
        raise Refused("The consumer cut is not valid")
    choice = replay.get("target")
    goal = consumer.get("goal")   # a Q=H consumer only; the caller revalidates it natively first
    if goal is None:
        if choice not in h.TARGETS:
            raise Refused(f"Replay names an unknown target {choice!r}")
        prop, violation = h.TARGETS[choice], h.VIOLATIONS[choice]
    else:
        if not isinstance(goal, dict) or goal.get("kind") != "helper" or choice != goal.get("name"):
            raise Refused(f"Replay target {choice!r} is not this consumer's Q=H goal")
        prop, violation = h.goal_names(goal), goal["violation"]
    target = (consumer.get("targets") or {}).get(choice) or {}
    trace = target.get("trace")
    if target.get("verdict") != UNRESOLVED or not isinstance(trace, dict):
        raise Refused(f"Consumer target {choice} has no exported abstract counterexample")
    if (target.get("property") != prop) if goal is None else (target.get("property") not in prop):
        raise Refused("Consumer target property differs from the original target")
    if (Path(str(replay.get("consumer_phase", ""))).resolve() != consumer_dir
            or replay.get("consumer_run_id") != call.get("run_id")
            or replay.get("trace") != trace):
        raise Refused("The replay was not planned from this consumer's counterexample")
    if replay.get("verdict") != SPURIOUS or replay.get("problems"):
        raise Refused(f"Replay verdict {replay.get('verdict')!r} is not a clean "
                      f"{SPURIOUS}; only a spurious witness may feed a contract request")
    if replay.get("violation") != violation:
        raise Refused("Replay violation differs from the original target's violation")
    waveform = replay.get("waveform") or {}
    expected = (Path(str(call.get("run_dir", ""))) / str(trace.get("waveform", ""))).resolve()
    if not TRACE_FILE.fullmatch(str(trace.get("waveform", ""))) \
            or Path(str(waveform.get("file", ""))).resolve() != expected:
        raise Refused("Replay waveform is not the consumer run's exported trace")
    raw = expected.read_bytes()
    if digest(raw) != waveform.get("sha256") or len(raw) != waveform.get("bytes"):
        raise Refused("Waveform bytes differ from the replay record")
    length = int((target.get("native") or {}).get("trace_length", -1))
    frames = replay.get("frames")
    if not isinstance(frames, list) or len(frames) != length:
        raise Refused(f"Replay pinned {len(frames or [])} frames, trace has {length}")
    boundary = job["boundary"]
    text = raw.decode("utf-8")
    plans = projection_plans(text, boundary,
                             declared_ranges(job["texts"][boundary.source_file], boundary))
    wanted = {plan["vcd_path"] for plan in plans.values() if plan["vcd_path"]}
    samples = h.vcd_samples(text, wanted, length)
    inputs, unresolved = project_inputs(samples, plans)
    return {
        "choice": choice, "goal": goal, "consumer": consumer, "replay": replay, "trace": trace,
        "frames": frames, "inputs": inputs, "length": length, "waveform_text": text,
        "projection": plans, "unresolved_inputs": unresolved,
        "digests": {"consumer_record": consumer_sha, "replay_record": replay_sha,
                    "waveform": waveform["sha256"]},
        "dirs": {"consumer": str(consumer_dir), "replay": str(replay_dir)},
    }


def feedback(job, paths):
    """Earlier provider/consumer phases of this job, reduced to what the model may learn."""
    attempts = []
    for path in paths:
        path = Path(path).resolve(strict=True)
        kind = (PHASE_NAME.fullmatch(path.name) or [None, None])[1]
        if kind not in ("provider", "consumer", "blocking"):
            raise Refused(f"{path} is not a provider, consumer or blocking phase")
        _, record, sha = phase(job, path, kind)
        entry = {"phase": kind, "run_id": (record.get("call") or {}).get("run_id"),
                 "record_sha256": sha, "usable": record.get("usable"),
                 "problems": list(record.get("problems") or [])}
        if kind == "provider":
            entry["contracts"] = [{k: c.get(k) for k in ("name", "expression", "shape", "verdict",
                                                         "reason") if k in c}
                                  for c in record.get("contracts") or []]
        elif kind == "blocking":
            entry["target"] = record.get("target")
            entry["baseline"] = record.get("baseline")
            entry["eligible"] = list(record.get("eligible") or [])
            entry["candidates"] = [{"name": name, **{k: row.get(k) for k in ("expression", "shape", "verdict",
                                                                            "candidate_id")}}
                                   for name, row in sorted((record.get("candidates") or {}).items())]
            entry["not_eligible"] = list(record.get("not_eligible") or [])
        else:
            entry["imported"] = [{k: c.get(k) for k in ("name", "expression", "shape") if k in c}
                                 for c in record.get("contracts") or []]
            entry["targets"] = {k: v.get("verdict") for k, v in (record.get("targets") or {}).items()}
        attempts.append(entry)
    return attempts


# --- consumer-side context (opt-in, --consumer-context) -----------------------------
#
# Which retained modules read the cut outputs is read from the pinned parent file only:
# every named-port instantiation of a module declared in exactly one pinned source whose
# connection to a non-output port names the parent net of a cut output. Preprocessor
# conditionals are not evaluated (a superset at worst); an instance resolves to an
# elaborated path only through the hierarchy table. Witness values are read from the
# consumer's own exported waveform, only for variables it declares directly in such an
# instance's scope; nothing is added to the export and nothing is guessed.

CONSUMER_FILE_CHARS = 32768       # one fan-out source file; a longer one is cut here, with a note
CONSUMER_SOURCE_CHARS = 131072    # all fan-out sources together; later files are left out, with a note
CONSUMER_SIGNALS = 512            # witness signal rows
CONSUMER_SIGNAL_BYTES = 262144    # the serialized witness signal rows
# model_evidence.MAX_RECORD_BYTES: the measured provider keeps request.json as a record of at most this.
REQUEST_BYTES = 1 << 20
CONSUMER_INSTRUCTION = (
    " context.consumer_side shows the retained modules that read the cut outputs directly: their "
    "source text and the values of their exported ports and registers in this same witness. These "
    "are consumer-side observations, given only to help explain why this witness is spurious, that "
    "is, which combination of cut-output values the retained logic turns into the violation. Every "
    "candidate must still be a relation over the ports in context.contract_interface only, under "
    "context.contract_grammar; consumer-side names are not contract vocabulary, and admission, the "
    "gate and the provider proof are unchanged."
)
CONSUMER_VALUES_NOTE = (
    "rows hold one value per frame of context.trace (rising-edge samples of the consumer clock), "
    "MSB first at the declared width, read from the same exported waveform as context.trace; null "
    "means unknown (x/z bits, no value, or a width mismatch), never zero. The cut outputs were free "
    "in this witness, so these rows show how the retained readers responded to them. Only variables "
    "the export already declares in each reader's scope appear; values of signals outside the checked "
    "property's cone of influence are not guaranteed meaningful by the export."
)
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")
NET_TOKEN = re.compile(r"(?<![A-Za-z0-9_$'.`])[A-Za-z_][A-Za-z0-9_$]*")
NAMED_PORT = re.compile(r"\.\s*([A-Za-z_][A-Za-z0-9_$]*)\s*\(")
DIRECTION = r"\b(input|output|inout)\b(?:\s+(?:wire|reg|logic|signed|unsigned))*\s*(?:\[[^\]]*\]\s*)*"


def strip_comments(text):
    return re.sub(r"//[^\n]*", " ", re.sub(r"/\*.*?\*/", " ", text, flags=re.S))


def group_end(text, start):
    """Index just past the parenthesis group opening at text[start], or None if it never closes."""
    depth = 0
    for index in range(start, len(text)):
        if text[index] == "(":
            depth += 1
        elif text[index] == ")":
            depth -= 1
            if depth == 0:
                return index + 1
    return None


def skip_space(text, index):
    while index < len(text) and text[index].isspace():
        index += 1
    return index


def pinned_sources(job):
    """Every pinned .v/.sv prepared file, hash-checked again against prepared.json."""
    texts = {}
    for name in sorted(job["pins"]):
        if not name.endswith((".v", ".sv")):
            continue
        data = (job["dir"] / "prepared" / name).read_bytes()
        if digest(data) != job["pins"][name]:
            raise Refused(f"Source drift: prepared {name} no longer matches prepared.json")
        texts[name] = data.decode("utf-8")
    return texts


def module_index(texts):
    """module -> the one pinned file declaring it; a module declared in two files is left out."""
    found, twice = {}, set()
    for name in sorted(texts):
        for module in re.findall(r"\bmodule\s+([A-Za-z_][A-Za-z0-9_$]*)", strip_comments(texts[name])):
            if found.setdefault(module, name) != name:
                twice.add(module)
    return {m: f for m, f in found.items() if m not in twice}


def port_direction(text, module, port):
    """input/output/inout of an ANSI-declared port of `module`, or None (unknown, never guessed)."""
    body = re.search(rf"\bmodule\s+{re.escape(module)}\b(.*?)\bendmodule\b", strip_comments(text), flags=re.S)
    match = body and re.search(DIRECTION + rf"{re.escape(port)}\b", body.group(1))
    return match.group(1) if match else None


def instantiations(text, modules):
    """(module, instance, [(port, expression)]) of each named-port instantiation of a known module."""
    body, out, index = strip_comments(text), [], 0
    while True:
        match = IDENT.search(body, index)
        if match is None:
            return out
        index = match.end()
        if match.group(0) not in modules or (match.start() and body[match.start() - 1] in ".`'$"):
            continue
        cursor = skip_space(body, index)
        if body.startswith("#", cursor):
            cursor = skip_space(body, cursor + 1)
            end = group_end(body, cursor) if body.startswith("(", cursor) else None
            if end is None:
                continue
            cursor = skip_space(body, end)
        name = IDENT.match(body, cursor)
        if name is None:
            continue
        cursor = skip_space(body, name.end())
        end = group_end(body, cursor) if body.startswith("(", cursor) else None
        if end is None:
            continue
        inner, at, connections = body[cursor + 1:end - 1], 0, []
        while True:
            port = NAMED_PORT.search(inner, at)
            close = port and group_end(inner, port.end() - 1)
            if not close:
                break
            connections.append((port.group(1), " ".join(inner[port.end():close - 1].split())))
            at = close
        out.append((match.group(0), name.group(0), connections))
        index = end


def elaborated_path(scope, instance):
    """The one hierarchy-table path of `instance` directly under `scope` (generate labels may sit
    between), or None: no such path, or more than one."""
    h = _h()
    known, found = set(h.HIERARCHY), []
    for path in h.HIERARCHY:
        if not path.startswith(scope + ".") or path.rsplit(".", 1)[1] != instance:
            continue
        parts = path[len(scope) + 1:].split(".")
        if not any(".".join([scope] + parts[:i]) in known for i in range(1, len(parts))):
            found.append(path)
    return found[0] if len(found) == 1 else None


def consumer_fanout(boundary, texts):
    """The retained modules that directly read the cut outputs, from the pinned parent file."""
    modules = module_index(texts)
    scope, cut = boundary.instance.rsplit(".", 1)
    nets, unread = {}, []
    for port in boundary.outputs:
        connection = CONNECTION.fullmatch(port.parent_net)
        if connection is None:
            unread.append({"cut_output": port.name, "parent_net": port.parent_net,
                           "reason": "the parent connection is not a plain net or constant part select"})
        else:
            nets[port.name] = connection.group(1)
    readers, read = [], set()
    for module, instance, connections in instantiations(texts[boundary.parent_file], modules):
        if (module, instance) == (boundary.module, cut):
            continue
        source, reads = modules[module], []
        for name, expression in connections:
            tokens = set(NET_TOKEN.findall(expression))
            hits = [p for p in boundary.outputs if nets.get(p.name) in tokens]
            direction = port_direction(texts[source], module, name) if hits else None
            if not hits or direction == "output":
                continue
            for p in hits:
                reads.append({"cut_output": p.name, "parent_net": p.parent_net, "reader_port": name,
                              "reader_direction": direction or "unknown", "connection": expression})
                read.add(p.name)
        if reads:
            path = elaborated_path(scope, instance)
            readers.append({"instance": instance, "module": module, "source_file": source,
                            "elaborated_path": path, "reads": reads,
                            **({} if path else {"note": f"no unique path under {scope} in the hierarchy table "
                                                        "(for example an unelaborated generate branch): no "
                                                        "source or values are included for it"})})
    unread += [{"cut_output": p.name, "parent_net": p.parent_net,
                "reason": "no instantiated module port in the parent file reads this net"}
               for p in boundary.outputs if p.name in nets and p.name not in read]
    parents = [m for m, f in modules.items() if f == boundary.parent_file]
    parent = parents[0] if len(parents) == 1 else None
    exits = [p.name for p in boundary.outputs if parent and p.name in nets
             and port_direction(texts[boundary.parent_file], parent, nets[p.name]) in ("output", "inout")]
    return {"parent_file": boundary.parent_file, "parent_module": parent, "parent_scope": scope,
            "readers": readers, "unread_cut_outputs": unread,
            # Readers beyond the parent module are not followed.
            "cut_outputs_leaving_parent_as_port": exits}


# --- scope sources (opt-in, --scope-sources) ----------------------------------------
# The source of the rest of the design in which a contract is proved: every module instantiated in the provider
# proof scope other than the boundary module itself, never the cut-away side. Derived structurally from the pinned
# sources and the hierarchy table; nothing is evaluated and nothing is guessed. One neutral sentence names the files.
SCOPE_SOURCES_TEXT = (" context.sources also holds {files}: the source of every other module instantiated in the "
                      "scope where each contract is proved, that is, the rest of the design in which the contract "
                      "is proved.")


def module_body(text, module):
    """The comment-free body of `module` in `text`, or None."""
    match = re.search(rf"\bmodule\s+{re.escape(module)}\b(.*?)\bendmodule\b", strip_comments(text), flags=re.S)
    return match.group(1) if match else None


def scope_source_files(boundary, texts):
    """Sorted pinned file names of the modules instantiated in the provider proof scope of `boundary`, other than
    the boundary module itself and never on the cut-away side.

    Scope "module": the boundary instance's own subtree (the module alone is the provider's top). Scope
    "behind_cut": the boundary's parent instance's subtree (the boundary instance with what it is connected to),
    without the parent module's own file and without `behind_cut_cut` and everything under it. The walk follows
    named instantiations in each module's pinned body; an instance is followed only when it has exactly one
    hierarchy-table path (an unelaborated generate branch is not), and a module declared in no or two pinned files
    is left out. The boundary module's own file is never listed."""
    modules = module_index(texts)
    if getattr(boundary, "provider_scope", "module") == "behind_cut":
        scope = boundary.instance.rsplit(".", 1)[0]
        parents = [m for m, f in modules.items() if f == boundary.parent_file and
                   any(inst == boundary.instance.rsplit(".", 1)[1] and mod == boundary.module
                       for mod, inst, _ in instantiations(module_body(texts[f], m) or "", modules))]
        if len(parents) != 1:
            return []
        start, cut = [(scope, parents[0])], boundary.behind_cut_cut
    else:
        start, cut = [(boundary.instance, boundary.module)], None
    found, seen = set(), set()
    while start:
        scope, module = start.pop(0)
        if (scope, module) in seen or module not in modules:
            continue
        seen.add((scope, module))
        body = module_body(texts[modules[module]], module) or ""
        for child, instance, _ in instantiations(body, modules):
            path = elaborated_path(scope, instance)
            if path is None or (cut and (path == cut or path.startswith(cut + "."))):
                continue
            if path != boundary.instance:
                found.add(modules[child])
            start.append((path, child))
    found.discard(boundary.source_file)
    return sorted(found)


def scope_source_texts(job, shown):
    """{file: pinned text} of scope_source_files not already in `shown`, hash-checked again (pinned_sources)."""
    texts = pinned_sources(job)
    return {name: texts[name] for name in scope_source_files(job["boundary"], texts) if name not in shown}


def scope_variables(text, path):
    """[(name, width)] the VCD header declares directly in scope TOP.<path>, in order, and the
    names left out because their sampled path is not unique in the whole header."""
    h = _h()
    want, scope, ours, counts = f"{h.TOP}.{path}", [], [], {}
    for line in text.splitlines():
        words = line.split()
        if not words:
            continue
        if words[0] == "$scope":
            scope.append(words[2])
        elif words[0] == "$upscope":
            scope.pop()
        elif words[0] == "$enddefinitions":
            break
        elif words[0] == "$var" and len(words) >= 5:
            full = h._base(".".join(scope + [words[4]]))
            counts[full] = counts.get(full, 0) + 1
            if ".".join(scope) == want and words[2].isdigit():
                ours.append((h._base(words[4]), int(words[2]), full))
    kept = [(n, w) for n, w, full in ours if counts[full] == 1]
    dropped = sorted({n for n, _, full in ours if counts[full] != 1})
    return kept, dropped


def witness_rows(fanout, texts, seen):
    """One row per exported variable of each resolved reader scope, values per frame (null = unknown)."""
    h = _h()
    text, rows, notes = seen["waveform_text"], [], []
    for reader in fanout["readers"]:
        path = reader["elaborated_path"]
        if path is None:
            continue
        variables, dropped = scope_variables(text, path)
        if dropped:
            notes.append({"scope": path, "left_out": dropped,
                          "reason": "declared more than once or bit by bit in the trace"})
        if not variables:
            notes.append({"scope": path, "reason": "the exported waveform declares no variable in this scope"})
            continue
        samples = h.vcd_samples(text, {f"{h.TOP}.{path}.{n}" for n, _ in variables}, seen["length"])
        for name, width in variables:
            values = []
            for sample in samples:
                raw = sample.get(f"{h.TOP}.{path}.{name}")
                values.append(raw if raw is not None and len(raw) == width and set(raw) <= {"0", "1"} else None)
            direction = port_direction(texts[reader["source_file"]], reader["module"], name)
            rows.append({"signal": f"{path}.{name}", "width": width,
                         "declared": f"{direction} port" if direction else "not a port of the module",
                         "values": values})
    return rows, notes


def size(value):
    return len(json_bytes(value))


def consumer_side(job, seen):
    """context.consumer_side: fan-out, bounded sources and bounded witness rows, with truncation notes."""
    texts = pinned_sources(job)
    fanout = consumer_fanout(job["boundary"], texts)
    truncation, sources, used, full = [], [], 0, False
    for reader in fanout["readers"]:
        name = reader["source_file"]
        if reader["elaborated_path"] is None or any(s["file"] == name for s in sources):
            continue
        whole = texts[name]
        text = whole[:CONSUMER_FILE_CHARS]
        if full or used + len(text) > CONSUMER_SOURCE_CHARS:
            full = True
            truncation.append({"limit": "source_characters", "file": name, "left_out": True})
            continue
        if len(text) < len(whole):
            truncation.append({"limit": "file_characters", "file": name, "kept_characters": len(text),
                               "of": len(whole)})
        used += len(text)
        sources.append({"file": name, "sha256": job["pins"][name], "characters": len(whole),
                        "truncated": len(text) < len(whole), "text": text})
    rows, notes = witness_rows(fanout, texts, seen)
    kept, total = [], 0
    for row in rows:
        total += size(row)
        if len(kept) >= CONSUMER_SIGNALS or total > CONSUMER_SIGNAL_BYTES:
            break
        kept.append(row)
    if len(kept) < len(rows):
        truncation.append({"limit": "signal_rows", "kept_rows": len(kept), "of": len(rows),
                           "first_left_out": rows[len(kept)]["signal"]})
    return {
        "purpose": "consumer-side observations only, to explain why the witness in context.trace is "
                   "spurious; contract candidates still name only context.contract_interface ports",
        "discovery": "structural: each named-port instantiation in the pinned parent file of a module declared "
                     "in one pinned source, whose connection to a non-output port names the parent net of a cut "
                     "output; preprocessor conditionals are not evaluated; paths come from the hierarchy table",
        "fanout": fanout,
        "sources": sources,
        "witness_signals": {"trace_id": seen["trace"].get("trace_id"), "length": seen["length"],
                            "waveform_sha256": seen["digests"]["waveform"], "note": CONSUMER_VALUES_NOTE,
                            "scope_notes": notes, "rows": kept},
        "limits": {"file_characters": CONSUMER_FILE_CHARS, "source_characters": CONSUMER_SOURCE_CHARS,
                   "signal_rows": CONSUMER_SIGNALS, "signal_row_bytes": CONSUMER_SIGNAL_BYTES,
                   "request_bytes": REQUEST_BYTES},
        "truncation": truncation,
    }


def fit_request(side, excess):
    """Drop trailing witness rows, then trailing sources, worth at least `excess` bytes; noted."""
    rows, sources, dropped = side["witness_signals"]["rows"], side["sources"], {"rows": 0, "sources": []}
    while excess > 0 and (rows or sources):
        item = rows.pop() if rows else sources.pop()
        excess -= size(item)
        if "signal" in item:
            dropped["rows"] += 1
        else:
            dropped["sources"].append(item["file"])
    if excess > 0:
        raise Refused(f"The request exceeds {REQUEST_BYTES} bytes even without consumer-side rows and sources")
    side["truncation"].append({"limit": "request_bytes", "left_out_rows": dropped["rows"],
                               "left_out_sources": dropped["sources"]})


# --- request --------------------------------------------------------------------

def instructions(boundary, choice, count, hold=False, capture=False):
    if capture:
        return (
            f"The original target in context.target ({choice}) failed in an abstract consumer in "
            f"which every output port of the instance {boundary.instance} (module "
            f"{boundary.module}) was cut free by stopat; every other instance, wire, the checker "
            "and the original five assumptions were retained. Replaying that trace's reset and "
            "cut-output values in the unmodified connected design was unreachable, so this failure "
            f"is an artifact of the cut. Propose at most {count} unproved interface contracts over "
            "the ports in context.contract_interface, each in one shape that context.contract_shapes "
            "lists, that exclude this behaviour without excluding anything the real module can do. "
            "Each is first proved alone with the module as its own top, every register unknown at "
            "cycle 0 and every input free; a contract that fails there is discarded and does not "
            "refute the target. Use only the names, widths, operators and templates in "
            "context.contract_grammar; your text is checked and used verbatim. A relation across "
            "cycles is supported only as one of the templates in context.contract_grammar.shapes; "
            "any other history, a dependence on the environment, or a signal outside the declared "
            "interface is unsupported here: return an empty candidates array rather than inventing "
            "inputs, assumptions or other temporal syntax."
        )
    if hold:
        return (
            f"The original target in context.target ({choice}) failed in an abstract consumer in "
            f"which every output port of the instance {boundary.instance} (module "
            f"{boundary.module}) was cut free by stopat; every other instance, wire, the checker "
            "and the original five assumptions were retained. Replaying that trace's reset and "
            "cut-output values in the unmodified connected design was unreachable, so this failure "
            f"is an artifact of the cut. Propose at most {count} unproved interface contracts over "
            "the ports in context.contract_interface, each in one shape that context.contract_shapes "
            "lists, that exclude this behaviour without excluding anything the real module can do. "
            "Each is first proved alone with the module as its own top, every register unknown at "
            "cycle 0 and every input free; a contract that fails there is discarded and does not "
            "refute the target. Use only the names, widths, operators and templates in "
            "context.contract_grammar; your text is checked and used verbatim. A relation across "
            "cycles is supported only as the hold_v1 template in context.contract_grammar.shapes; "
            "any other history, a dependence on the environment, or a signal outside the declared "
            "interface is unsupported here: return an empty candidates array rather than inventing "
            "inputs, assumptions or other temporal syntax."
        )
    return (
        f"The original target in context.target ({choice}) failed in an abstract consumer in which "
        f"every output port of the instance {boundary.instance} (module {boundary.module}) was cut "
        "free by stopat; every other instance, wire, the checker and the original five assumptions "
        "were retained. Replaying that trace's reset and cut-output values in the unmodified "
        "connected design was unreachable, so this failure is an artifact of the cut. Propose at "
        f"most {count} unproved single-cycle interface contracts over the ports in "
        "context.contract_interface that exclude this behaviour without excluding anything the "
        "real module can do. Each is first proved alone with the module as its own top, every "
        "register unknown at cycle 0 and every input free; a contract that fails there is "
        "discarded and does not refute the target. Use only the names, widths and operators in "
        "context.contract_grammar; your text is checked and used verbatim. If the needed relation "
        "depends on history across cycles, on the environment, or on signals outside the declared "
        "interface, it is unsupported here: return an empty candidates array rather than inventing "
        "inputs, assumptions or temporal syntax."
    )


def goal_subject(goal):
    if goal.get("route") == "forced_development":
        return (f"The Q=H goal in context.target ({goal['name']}: a global helper entered on an explicitly "
                "forced development route whatever its direct proof outcome, not an original target)")
    if goal.get("route") == "trigger_control_short_h_budget":
        return (f"The Q=H goal in context.target ({goal['name']}: a global helper whose direct proof stayed "
                "natively pending under a shortened development time limit, not an original target)")
    return (f"The Q=H goal in context.target ({goal['name']}: a global helper whose direct proof stayed "
            "natively pending, not an original target)")


def goal_target(goal):
    """The request's target block for a Q=H consumer goal (the original-target block is unchanged)."""
    h = _h()
    return {
        "choice": goal["name"], "kind": "q_eq_h_global_helper", "property": h.goal_property(goal),
        "violation": goal["violation"], "helper_expression": goal["expression"],
        "helper_key": goal["helper_key"], "consumer_verdict": UNRESOLVED,
        "original_targets": "both original assertions are unchanged; they are not proved in this consumer "
                            "and a proved goal is never an original-target result",
        "contract_signals": "only the cut instance ports listed in context.contract_interface; the helper's "
                            "own signal names are not contract vocabulary",
        "status": "the goal is the exact global helper expression; a contract is a separate obligation proved "
                  "first in the isolated provider and never replaces or weakens the goal or an original target",
    }


def local_helpers(consumer, gate):
    """M1: the proved local helpers the witness consumer assumed, as the request states them; None without.

    The consumer record is self-declared like its contracts; the caller re-derives it
    (`serv_hierarchy_native.revalidate_consumer`) first. Here only the shape and size are checked.
    """
    from .serv_helper_request import MAX_EXPRESSION   # imported on use: that module imports this one
    h = _h()
    if "local_helpers" not in consumer:
        return None
    rows = consumer["local_helpers"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_LOCAL_HELPERS:
        raise Refused(f"A consumer's local helpers must be a list of 1..{MAX_LOCAL_HELPERS} records")
    helpers = []
    for row in rows:
        row = row if isinstance(row, dict) else {}
        cid, expression = row.get("candidate_id"), row.get("expression")
        if row.get("kind") != LOCAL_KIND or not isinstance(cid, str) or not h.HELPER_ID.fullmatch(cid) or row.get("assume") != f"civ_lh_{cid}" \
                or not isinstance(expression, str) or not expression.strip() or len(expression) > MAX_EXPRESSION:
            raise Refused(f"A consumer local helper must be a {LOCAL_KIND} record with a helper id, its civ_lh_ "
                          f"assume name and an expression of at most {MAX_EXPRESSION} characters")
        helpers.append({"candidate_id": cid, "assume": row["assume"], "expression": expression,
                        "proof_run_id": row.get("proof_run_id"),
                        "proof_script_sha256": row.get("proof_script_sha256"),
                        "gate_run_id": row.get("gate_run_id"),
                        "helper_request_sha256": row.get("request_sha256"),
                        "helper_response_sha256": row.get("response_sha256"),
                        "contracts_used": [c.get("name") for c in row.get("contracts_used") or []]})
    return {
        "helpers": helpers,
        "assumed_in": ["the abstract consumer that produced context.trace"]
                      + (["the blocking gate in context.blocking_gate"] if gate else []),
        "status": "each helper was proved in the initialized abstract consumer of this job (same cut, original "
                  "assumptions and initial state) under exactly its contracts_used, with no original target or "
                  "peer helper assumed, then assumed verbatim; it is local to this job, never exported, never a "
                  "contract and never an original-target result",
        "contract_signals": "only the cut instance ports listed in context.contract_interface; a helper's own "
                            "signal names are not contract vocabulary",
    }


def divergence_context(job, seen, path, admission):
    """context.divergence from one divergence phase of this job, bound to this request's consumer and replay.

    The phase record is self-declared here like every other record; the loop revalidates it natively first."""
    if admission not in DIVERGENCE_ADMISSIONS:
        raise Refused(f"divergence admission is one of {list(DIVERGENCE_ADMISSIONS)}")
    path, record, sha = phase(job, path, "diverge")
    if (Path(str(record.get("consumer_phase", ""))).resolve() != Path(seen["dirs"]["consumer"])
            or Path(str(record.get("replay_phase", ""))).resolve() != Path(seen["dirs"]["replay"])):
        raise Refused("The divergence report was not made from this request's consumer and replay")
    boundary = job["boundary"]
    binding = {"phase": str(path), "record_sha256": sha, "run_id": (record.get("call") or {}).get("run_id")}
    if record.get("usable") is not True or not isinstance(record.get("report"), dict):
        return {"available": False, "reason": "the divergence call did not give a usable report",
                "binding": binding}
    body = record["report"]
    if body.get("verdict") not in ("diverges", "inputs_infeasible", "no_divergence_in_scope", "undetermined"):
        raise Refused(f"Unknown divergence verdict {body.get('verdict')!r}")
    scope = body.get("scope")
    if scope not in DIVERGENCE_SCOPES:
        raise Refused(f"Unknown divergence scope {scope!r}")
    blamed = list(body.get("blamed_outputs") or [])
    if set(blamed) - {p.name for p in boundary.outputs}:
        raise Refused("A blamed output is not a cut output of this boundary")
    out = {"available": True, "scope": scope,
           "scope_meaning": DIVERGENCE_SCOPES[scope].format(cut=getattr(boundary, "behind_cut_cut", ""),
                                                           module=boundary.module),
           "verdict": body["verdict"], "frames": body.get("frames"),
           "last_feasible_frame": body.get("last_feasible_frame"),
           "first_infeasible_frame": body.get("first_infeasible_frame"),
           "blame": body.get("blame"), "blamed_outputs": blamed,
           "at_frame": body.get("at_frame") or {}, "allowed_values": body.get("allowed_values") or {},
           "horizons": body.get("horizons") or {},
           "meaning": DIVERGENCE_MEANING, "binding": binding}
    if set(out["horizons"]) - {p.name for p in boundary.outputs} - {"inputs_only"}:
        raise Refused("A divergence horizon names a port that is not a cut output of this boundary")
    if body.get("infeasible_by_frame") is not None:
        out["infeasible_by_frame"] = body["infeasible_by_frame"]
    if "feedback_inputs" in body:   # feedback-inputs variant only; present in context only when some input is fed back
        fb = body["feedback_inputs"]
        names_in, names_out = {p.name for p in boundary.inputs}, {p.name for p in boundary.outputs}
        rows = fb.get("feedback_inputs") if isinstance(fb, dict) else None
        if not isinstance(rows, list) or any(
                not isinstance(r, dict) or r.get("input") not in names_in
                or set(r.get("cut_outputs_in_fanin") or []) - names_out for r in rows):
            raise Refused("The divergence feedback inputs name a port that is not a port of this boundary")
        if rows:
            out["feedback_inputs"] = [{k: r.get(k) for k in ("input", "driven_by", "cut_outputs_in_fanin")}
                                      for r in rows]
    if admission == RELEVANCE_ADMISSION_RULE and "relevance" not in body:
        raise Refused("The relevance admission rule needs a report made with relevance")
    if "relevance" in body:   # relevance variant only; every other report is unchanged
        rel = body["relevance"]
        names = {p.name for p in boundary.outputs}
        if not isinstance(rel, dict) or set(rel.get("relevant_outputs") or []) - names \
                or set(rel.get("out_of_cone_outputs") or []) - names or set(rel.get("coupled_by_contracts") or {}) - names:
            raise Refused("The divergence relevance names a port that is not a cut output of this boundary")
        out["relevance"] = {k: rel.get(k) for k in ("available", "relevant_outputs", "out_of_cone_outputs",
                                                     "per_target", "coupled_by_contracts", "method", "note")
                            if k in rel}
        out["headline"] = body.get("headline")
        out["meaning"] = DIVERGENCE_MEANING + RELEVANCE_MEANING
        if admission == RELEVANCE_ADMISSION_RULE and rel.get("relevant_outputs") and rel.get("available"):
            out["admission"] = RELEVANCE_ADMISSION_RULE
        return out
    if admission == DIVERGENCE_ADMISSION_RULE and blamed and body["verdict"] == "diverges":
        out["admission"] = DIVERGENCE_ADMISSION_RULE
    return out


def divergence_text(context):
    """The instruction sentence(s) for one context.divergence (empty when the report is unavailable)."""
    if not context.get("available"):
        return ""
    # feedback-inputs variant only, and only when the scope drives some retained input; otherwise unchanged
    return _divergence_text(context) + (FEEDBACK_TEXT if context.get("feedback_inputs") else "")


def _divergence_text(context):
    if "relevance" in context:   # relevance variant only
        verdict = context["verdict"]
        key = {"diverges": "diverges", "no_divergence_in_scope": "none", "inputs_infeasible": "inputs"}.get(
            verdict, "undetermined")
        lead = RELEVANCE_LEAD if context["relevance"].get("available") else RELEVANCE_UNAVAILABLE_LEAD
        return lead + RELEVANCE_TEXT[key] + (RELEVANCE_ADMISSION_TEXT if context.get("admission") else "")
    verdict, blame = context["verdict"], context.get("blame")
    if verdict == "no_divergence_in_scope":
        key = "none"
    elif verdict == "inputs_infeasible":
        key = "inputs"
    elif verdict == "diverges" and blame == "single" and context["blamed_outputs"]:
        key = "single"
    elif verdict == "diverges" and blame == "joint" and context["blamed_outputs"]:
        key = "joint"
    elif verdict == "diverges" and blame == "joint_unlocalized":
        key = "unlocalized"
    else:
        key = "undetermined"
    text = DIVERGENCE_TEXT[key]
    if "{horizons}" in text:
        text = text.replace("{horizons}", DIVERGENCE_HORIZON_TEXT if context.get("horizons") else "")
    return text + (DIVERGENCE_ADMISSION_TEXT if context.get("admission") else "")


def build_request(job_dir, consumer_dir, replay_dir, signals=(), feedback_dirs=(),
                  max_candidates=MAX_CANDIDATES, shapes=(), gate=False, consumer_context=False,
                  divergence=None, divergence_admission=None, scope_sources=False):
    h = _h()
    if type(max_candidates) is not int or not 1 <= max_candidates <= MAX_CANDIDATES:
        raise Refused(f"Request 1..{MAX_CANDIDATES} candidates")
    if type(consumer_context) is not bool:
        raise Refused("consumer_context is true or false")
    if type(scope_sources) is not bool:
        raise Refused("scope_sources is true or false")
    if (divergence is None) != (divergence_admission is None):
        raise Refused("Give a divergence phase and its admission together, or neither")
    if (not all(isinstance(shape, str) for shape in shapes)
            or set(shapes) - {HOLD_SHAPE, CAPTURE_SHAPE, PREV_SHAPE, HIST_SHAPE} or len(set(shapes)) != len(shapes)):
        raise Refused(f"Only --shape {HOLD_SHAPE}, --shape {CAPTURE_SHAPE}, --shape {PREV_SHAPE} and/or "
                      f"--shape {HIST_SHAPE} may be requested, each once")
    hold, capture, prev = HOLD_SHAPE in shapes, CAPTURE_SHAPE in shapes, PREV_SHAPE in shapes
    hist = HIST_SHAPE in shapes
    job = load_job(job_dir)
    boundary = job["boundary"]
    seen = witness(job, consumer_dir, replay_dir)
    chosen = select_interface(boundary, list(signals))
    ranges = declared_ranges(job["texts"][boundary.source_file], boundary)
    interface = {
        "namespace": VECTOR_NAMESPACE, "elaborated_group_top": boundary.module,
        "cut_host_top": h.TOP,
        "signals": [{"name": p.name, "width": p.width, "signedness": "unsigned",
                     "kind": f"cut_instance_{p.direction}",
                     "cut_boundary_net": f"{boundary.instance}.{p.name}",
                     "cut_instance": boundary.instance} for p in chosen],
    }
    declarations = [{
        "name": p.name, "direction": p.direction, "width": p.width,
        "declared_range": ranges[p.name][0], "msb_index": ranges[p.name][1],
        "lsb_index": ranges[p.name][2], "parent_net": p.parent_net,
        # Only a parameter-valued range carries this (for example [B:0] with B=0); literal-range bytes are unchanged.
        **({"declared_range_parameters": range_bindings(ranges[p.name][0], boundary)}
           if ranges[p.name][1] is not None and range_bindings(ranges[p.name][0], boundary) else {}),
        "source_readers": list(p.readers), "in_contract_interface": p in chosen,
        "role": "clock" if p.name == boundary.clock else (
            "cut output: free in the consumer" if p.direction == "output"
            else "retained input: driven by its parent net in the consumer"),
    } for p in boundary.ports]
    consumer, replay = seen["consumer"], seen["replay"]
    accepted = [{"name": c.get("name"), "expression": c.get("expression"),
                 **({"shape": c["shape"]} if c.get("shape") else {}),
                 "provider_run_id": c.get("provider_run_id")} for c in consumer.get("contracts") or []]
    frames = [{"frame": f.get("frame"), "reset": f.get("reset"),
               "cut_outputs": {p.name: f.get(p.name) for p in boundary.outputs},
               "retained_inputs": inputs}
              for f, inputs in zip(seen["frames"], seen["inputs"])]
    local = local_helpers(consumer, gate)
    texts, spec = job["texts"], job["spec"]
    # opt-in only; empty (and every byte unchanged) when off or when the proof scope holds no other module
    extra = scope_source_texts(job, (boundary.source_file, spec, "rvfi_insn_check.sv")) if scope_sources else {}
    context = {
        "bridge": {"name": BRIDGE, "schema_version": SCHEMA_VERSION, "trust": TRUST},
        "case": {"case_id": job["record"]["case_id"], "insn": job["case"].get("insn"),
                 "boundary": boundary.key, "instance": boundary.instance,
                 "module": boundary.module},
        "bindings": {
            **{f"{k}_sha256": v for k, v in job["digests"].items()},
            **{f"{k}_sha256": v for k, v in seen["digests"].items()},
            "consumer_phase": seen["dirs"]["consumer"], "replay_phase": seen["dirs"]["replay"],
            "consumer_run_id": (consumer.get("call") or {}).get("run_id"),
            "replay_run_id": (replay.get("call") or {}).get("run_id"),
            "replay_sequence_sha256": replay.get("sequence_sha256"),
        },
        "sources": {
            boundary.source_file: texts[boundary.source_file],
            f"{spec} (checker spec model)": texts[spec],
            "rvfi_insn_check.sv (original assertions)": texts["rvfi_insn_check.sv"],
            **extra,
        },
        "source_sha256": {name: job["pins"][name] for name in sorted(set(texts) | set(extra))},
        "target": goal_target(seen["goal"]) if seen["goal"] is not None else {
            "choice": seen["choice"], "property": h.TARGETS[seen["choice"]],
            "violation": h.VIOLATIONS[seen["choice"]], "consumer_verdict": UNRESOLVED,
            "other_targets": {k: v.get("verdict") for k, v in (consumer.get("targets") or {}).items()
                              if k != seen["choice"]},
            "status": "unchanged original assertion; a contract is a separate obligation proved "
                      "first in the isolated provider and never replaces or weakens it",
        },
        "environment": {
            "original_assumptions": list(h.ASSUMPTIONS),
            "imported_contracts": [c["name"] for c in accepted],
            "note": "a contract constrains only the declared instance ports; it may not add "
                    "assumptions on the environment or on primary inputs",
        },
        "clock": f"consumer: posedge {h.TOP}.{h.CONSUMER_CLOCK}; provider: posedge "
                 f"{boundary.clock}, the same net as the consumer clock in the connected design",
        "reset": "consumer: reset -init_state serv.init (bytes in context.initial_state); "
                 "provider: empty init file, every register X at cycle 0, no reset applied",
        "initial_state": {"serv.init": texts["serv.init"],
                          "connected_relation": (consumer.get("checks") or {}).get("init_relation"),
                          "provider": "all state X, all inputs free, no assumption"},
        "parameters": {"table": dict(boundary.parameters),
                       "connected_readback": (consumer.get("checks") or {}).get("connected_parameters")},
        "contract_dialect": VECTOR_DIALECT,
        "contract_interface": interface,
        "port_declarations": declarations,
        "retained_wiring": f"{boundary.note}. Every output listed in port_declarations is cut; "
                           "all inputs keep their parent nets; nothing else in the design is cut.",
        "contract_grammar": {
            "shape": "one single-cycle Boolean expression; no temporal, sequence or SVA syntax",
            "operators": list(VECTOR_OPERATORS) + ["(", ")"],
            "literals": "sized binary or hex (e.g. 1'b0, 4'h0) whose width is a declared "
                        "interface width and whose value fits it; a bare shift amount from 1 to "
                        "the widest declared width minus one",
            "vectors": "whole-port values only; bit and part selects are refused. A port declared "
                       "[msb:lsb] has value bit 0 at declared index lsb, so a right shift by k "
                       "brings declared index lsb+k to bit 0 (see port_declarations)",
            "max_characters": MAX_VECTOR_EXPRESSION,
            "sampling": "checked verbatim, with no added guard, at every posedge from cycle 0: "
                        "asserted in the provider, then assumed on the instance ports in the "
                        "consumer only if proved",
            "refused": ["names outside context.contract_interface", "private or hierarchical "
                        "names", "clocks", "bit or part selects", "arithmetic and relational "
                        "operators other than == and !=", "calls and system functions",
                        "implication, sequence or temporal operators", "assignments, comments, "
                        "SVA directives and any Tcl"],
            "temporal": "unsupported in this execution: a relation that needs earlier cycles "
                        "cannot be expressed; answer with an empty candidates array",
        },
        "trace": {
            "kind": "initialized_abstract_consumer_counterexample_replayed_spurious",
            "length": seen["length"], "trace_id": seen["trace"].get("trace_id"),
            "frames": frames, "unresolved_replay_terms": replay.get("unresolved_terms"),
            "input_projection": seen["projection"],
            "unresolved_inputs": seen["unresolved_inputs"],
            "note": "cut outputs were free in this trace; reset and every resolved cut-output "
                    "value per frame, with the violation at the last frame, were replayed in the "
                    "uncut original design and found unreachable. retained_inputs are read from "
                    "the exported waveform as input_projection states: the instance port when the "
                    "trace declares it over the whole declared range, else the source-verified "
                    "parent connection, sliced to the port's declared range and written MSB first "
                    "at port width. null means unknown (reason in unresolved_inputs), never zero. "
                    "Inputs were not constrained in the replay.",
        },
        "accepted": accepted,
        "prior_attempts": feedback(job, feedback_dirs),
        "response_rules": {"candidate_id_prefix": "c_",
                           "candidates": f"zero to {max_candidates}; an empty array is a valid answer",
                           "signals": "exactly the interface names the expression references"},
    }
    if local is not None:   # M1 only; without local helpers every byte is unchanged
        context["environment"]["local_helpers"] = [x["assume"] for x in local["helpers"]]
        context["local_helpers"] = local
    if hold and not capture and not prev and not hist:   # the stable hold_v1-only request, byte for byte
        grammar = context["contract_grammar"]
        context["contract_shapes"] = [SINGLE_CYCLE_SHAPE, HOLD_SHAPE]
        grammar["shape"] = ("each candidate is either single_cycle, under the rules in this grammar, "
                            "or exactly the hold_v1 template in shapes.hold_v1")
        exceptions = {
            "implication, sequence or temporal operators":
                "implication, sequence or temporal operators, except the fixed |=> of the hold_v1 "
                "template",
            "calls and system functions":
                "calls and system functions, except the fixed $past(<P>) of the hold_v1 template",
        }
        grammar["refused"] = [exceptions.get(item, item) for item in grammar["refused"]]
        grammar["max_characters"] = {SINGLE_CYCLE_SHAPE: MAX_VECTOR_EXPRESSION,
                                     HOLD_SHAPE: MAX_HOLD_EXPRESSION}
        grammar["temporal"] = ("only the hold_v1 template; any other relation that needs earlier "
                               "cycles is unsupported: answer with an empty candidates array")
        grammar["shapes"] = {HOLD_SHAPE: dict(HOLD_TEMPLATE)}
    if capture or prev or hist:   # without prev_v1/hist_v1 this is the unchanged capture_v1 request, byte for byte
        grammar = context["contract_grammar"]
        listed = ([SINGLE_CYCLE_SHAPE] + ([HOLD_SHAPE] if hold else []) + ([CAPTURE_SHAPE] if capture else [])
                  + ([PREV_SHAPE] if prev else []) + ([HIST_SHAPE] if hist else []))
        context["contract_shapes"] = listed
        grammar["shape"] = ("each candidate is either single_cycle, under the rules in this grammar, "
                            "or exactly one of the templates in shapes: " + ", ".join(listed[1:]))
        exceptions = {
            "implication, sequence or temporal operators":
                "implication, sequence or temporal operators, except the fixed |=> of the templates "
                "in shapes",
            "calls and system functions":
                "calls and system functions, except the fixed $past(...) of the templates in shapes",
        }
        grammar["refused"] = [exceptions.get(item, item) for item in grammar["refused"]]
        grammar["max_characters"] = {SINGLE_CYCLE_SHAPE: MAX_VECTOR_EXPRESSION,
                                     **({HOLD_SHAPE: MAX_HOLD_EXPRESSION} if hold else {}),
                                     **({CAPTURE_SHAPE: MAX_CAPTURE_EXPRESSION} if capture else {}),
                                     **({PREV_SHAPE: MAX_PREV_EXPRESSION} if prev else {}),
                                     **({HIST_SHAPE: MAX_HIST_EXPRESSION} if hist else {})}
        grammar["temporal"] = ("only the templates in shapes; any other relation that needs earlier "
                               "cycles is unsupported: answer with an empty candidates array")
        grammar["shapes"] = {**({HOLD_SHAPE: dict(HOLD_TEMPLATE)} if hold else {}),
                             **({CAPTURE_SHAPE: dict(CAPTURE_TEMPLATE)} if capture else {}),
                             **({PREV_SHAPE: dict(PREV_TEMPLATE)} if prev else {}),
                             **({HIST_SHAPE: dict(HIST_TEMPLATE)} if hist else {})}
    if gate:
        context["blocking_gate"] = {
            "check": "each candidate alone must exclude the witness in context.trace, in this same "
                     "abstract consumer (cut, original assumptions, initial state and imported "
                     "contracts), before it is proved",
            "witness": "the reset and resolved cut-output values per frame, the decoder inputs as "
                       "context.trace.retained_inputs, and the target violation at the last frame; "
                       "null values are unknown and not constrained",
            "then": "only excluding candidates are proved, each independently; a false candidate "
                    "is refuted there and never assumed",
        }
        if local is not None:   # M1: the gate assumes the witness consumer's local helpers too
            context["blocking_gate"]["check"] = (
                "each candidate alone must exclude the witness in context.trace, in this same abstract "
                "consumer (cut, original assumptions, initial state, imported contracts and the local "
                "helpers in context.local_helpers), before it is proved")
    if consumer_context:   # opt-in observations only; without it every byte is unchanged
        context["consumer_context"] = True
        context["consumer_side"] = consumer_side(job, seen)
    if getattr(boundary, "provider_scope", "module") == "behind_cut":   # opt-in boundary only
        cut = boundary.behind_cut_cut
        proof = BEHIND_CUT_PROOF.format(cut=cut)
        for template in (context["contract_grammar"].get("shapes") or {}).values():
            template["proof"] = proof
        if seen["goal"] is None:
            context["target"]["status"] = ("unchanged original assertion; a contract is a separate obligation "
                                           "proved first behind the cut (context.provider_scope) and never "
                                           "replaces or weakens it")
        context["clock"] = (f"consumer and provider: posedge {h.TOP}.{h.CONSUMER_CLOCK} (the provider is this "
                            "same testbench)")
        context["reset"] = ("consumer and provider: reset -init_state serv.init (bytes in "
                            "context.initial_state)")
        context["initial_state"]["provider"] = (f"the same serv.init; every output of {cut} free; every "
                                                "register behind the cut X at cycle 0 (checked natively)")
        context["provider_scope"] = {
            "scope": "behind_cut", "cut_instance": cut,
            "proof": proof,
            "meaning": f"a contract is proved for every behaviour of the outputs of {cut}, together with "
                       f"everything that {boundary.instance} itself is connected to apart from {cut}",
        }
    if divergence is not None:   # opt-in only; without it every byte is unchanged
        context["divergence"] = divergence_context(job, seen, divergence, divergence_admission)
    context["context_sha256"] = digest(json_bytes(context))
    text = behind_cut_text(boundary, instructions(boundary, seen["choice"], max_candidates, hold,
                                                  capture or prev or hist))
    if seen["goal"] is not None:   # the same contract task, with its subject stated as the Q=H goal
        text = text.replace(f"The original target in context.target ({seen['choice']})", goal_subject(seen["goal"]), 1)
    text += (GATE_INSTRUCTION if gate else "") + (CONSUMER_INSTRUCTION if consumer_context else "")
    if divergence is not None:
        text += divergence_text(context["divergence"])
    if extra:   # opt-in only; without scope sources every byte is unchanged
        text += SCOPE_SOURCES_TEXT.format(files=", ".join(extra))
    request = GenerationRequest.create(
        instructions=text, context=context,
        max_candidates=max_candidates, task=CONTRACT_CANDIDATES,
    )
    while consumer_context and len(request.payload) > REQUEST_BYTES:
        del context["context_sha256"]
        fit_request(context["consumer_side"], len(request.payload) - REQUEST_BYTES)
        context["context_sha256"] = digest(json_bytes(context))
        request = GenerationRequest.create(instructions=text, context=context,
                                           max_candidates=max_candidates, task=CONTRACT_CANDIDATES)
    generation.contract_dialect(request)  # the shared dialect check, before anything is written
    generation.contract_shapes(request)
    return request


# --- response -------------------------------------------------------------------

def bound_request(path, request_sha256):
    payload = Path(path).read_bytes()
    if digest(payload) != request_sha256:
        raise Refused(f"Request bytes hash to {digest(payload)}, not {request_sha256}")
    record, _ = read_json(path)
    context = record.get("context") if isinstance(record, dict) else None
    if (not isinstance(context, dict) or record.get("task") != CONTRACT_CANDIDATES
            or (context.get("bridge") or {}).get("name") != BRIDGE
            or context.get("contract_dialect") != VECTOR_DIALECT):
        raise Refused(f"{path} is not a {BRIDGE} contract request")
    claimed = context.get("context_sha256")
    if digest(json_bytes({k: v for k, v in context.items() if k != "context_sha256"})) != claimed:
        raise Refused("Request context does not match its own context_sha256")
    count = record.get("max_candidates")
    if type(count) is not int or not 1 <= count <= MAX_CANDIDATES:
        raise Refused(f"Request budget must be 1..{MAX_CANDIDATES}")
    return GenerationRequest(payload, count, CONTRACT_CANDIDATES), context


def convert(request_path, response_path, origin, request_sha256, artifacts=None):
    """Return (status, contracts-file record). Formulas are copied, never edited."""
    h = _h()
    if not isinstance(origin, str) or not origin.strip() or len(origin) > MAX_ORIGIN \
            or any(c in origin for c in "\r\n\t"):
        raise Refused("A truthful one-line --origin is required")
    request, context = bound_request(request_path, request_sha256)
    response = Path(response_path).read_bytes()
    binding = "unbound_to_provider_artifacts"
    if artifacts is not None:
        artifacts = Path(artifacts)
        if (artifacts / "request.json").read_bytes() != request.payload:
            raise Refused("Provider artifacts carry different request bytes")
        if (artifacts / "normalized-response.json").read_bytes() != response:
            raise Refused("Provider artifacts carry a different normalized response")
        binding = "provider_artifacts_match"
    provenance = {
        "request_file": str(Path(request_path).resolve()), "request_sha256": request_sha256,
        "response_file": str(Path(response_path).resolve()), "response_sha256": digest(response),
        "context_sha256": context["context_sha256"], "origin": origin,
        "provider_artifacts": None if artifacts is None else str(artifacts.resolve()),
        "artifact_binding": binding, "case": context.get("case"),
        "target": (context.get("target") or {}).get("choice"),
        "consumer_run_id": context["bindings"].get("consumer_run_id"),
        "replay_run_id": context["bindings"].get("replay_run_id"), "trust": TRUST,
    }
    out = {"schema_version": SCHEMA_VERSION, "bridge": BRIDGE, "contracts": [],
           "not_imported": [], "provenance": provenance}
    try:
        metadata = generation.validate_response(request, response)
    except (ValueError, RecursionError) as exc:
        out.update(status="inadmissible", reason=str(exc))
        return out["status"], out
    for key in ("model_id", "reported_backend_id"):
        if key in metadata:
            provenance[key] = metadata[key]
    boundary = h.BOUNDARIES[context["case"]["boundary"]]
    shapes, dialect = generation.contract_shapes(request), generation.contract_dialect(request)
    rule = (context.get("divergence") or {}).get("admission") if isinstance(context.get("divergence"), dict) else None
    if rule is not None and rule not in (DIVERGENCE_ADMISSION_RULE, RELEVANCE_ADMISSION_RULE):
        raise Refused(f"Unknown divergence admission rule {rule!r}")
    blamed = None
    if rule == DIVERGENCE_ADMISSION_RULE:
        blamed = list(context["divergence"]["blamed_outputs"])
    elif rule == RELEVANCE_ADMISSION_RULE:   # relevance variant only
        blamed = list(context["divergence"]["relevance"]["relevant_outputs"])
    rule_reason = ("references no output in context.divergence.relevance.relevant_outputs (relevance admission rule)"
                   if rule == RELEVANCE_ADMISSION_RULE else
                   "references no output in context.divergence.blamed_outputs (divergence admission rule)")
    mapping = []
    for index, candidate in enumerate(metadata["candidates"], 1):
        row = {"candidate_id": candidate.id, "expression": candidate.expression,
               "signals": list(candidate.signals)}
        shape = None
        try:
            # The request's own opt-in, and the same shared matchers validation used.
            shape, _ = generation.contract_template(candidate.expression, dialect.ports(), shapes)
            ports = h.check_contract(candidate.expression, boundary, shape)
        except h.TemporalUnsupported as exc:
            out["not_imported"].append(dict(row, verdict="unsupported", reason=str(exc)))
            continue
        except ValueError as exc:
            out["not_imported"].append(dict(row, verdict="refused", reason=str(exc)))
            continue
        if set(ports) != set(candidate.signals):
            out["not_imported"].append(dict(row, verdict="refused",
                                            reason=f"referenced ports {list(ports)} differ from signals"))
            continue
        if blamed is not None and not set(ports) & set(blamed):   # opt-in divergence admission only
            out["not_imported"].append(dict(row, verdict="refused",
                                            reason=rule_reason))
            continue
        name = f"c{index}_{digest((candidate.id + chr(10) + candidate.expression).encode())[:12]}"
        if CONTRACT_NAME.fullmatch(name) is None:
            raise Refused(f"Derived contract name {name} breaks the native name rule")
        out["contracts"].append({"name": name, "expression": candidate.expression, "origin": origin,
                                 **({"shape": shape} if shape else {})})
        mapping.append({"name": name, "candidate_id": candidate.id,
                        "rationale": candidate.rationale, **({"shape": shape} if shape else {})})
    provenance["candidate_names"] = mapping
    if not metadata["candidates"]:
        status = "no_candidate"
    else:
        status = "contracts" if out["contracts"] else "none_admitted"
    out["status"] = status
    return status, out


# --- CLI ------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    req = commands.add_parser("request", help="Write one fresh contract request")
    req.add_argument("--job", type=Path, required=True)
    req.add_argument("--consumer", type=Path, required=True, help="consumer phase directory")
    req.add_argument("--replay", type=Path, required=True, help="replay phase directory")
    req.add_argument("--signal", action="append", default=[],
                     help=f"interface port, repeatable, at most {MAX_VECTOR_SIGNALS}")
    req.add_argument("--feedback", type=Path, action="append", default=[],
                     help="earlier provider or consumer phase directory, repeatable")
    req.add_argument("--max-candidates", type=int, default=MAX_CANDIDATES)
    req.add_argument("--shape", action="append", default=[], choices=[HOLD_SHAPE, CAPTURE_SHAPE, PREV_SHAPE, HIST_SHAPE],
                     help="opt into an additional contract shape, repeatable; default single-cycle only")
    req.add_argument("--blocking-gate", action="store_true",
                     help="state the pre-proof witness gate in the request (production loop)")
    req.add_argument("--consumer-context", action="store_true",
                     help="opt-in: add the cut outputs' retained readers (source and witness values) as "
                          "consumer-side observations; the contract interface and grammar are unchanged")
    req.add_argument("--divergence", type=Path,
                     help="opt-in: a divergence phase of this consumer and replay (context.divergence)")
    req.add_argument("--divergence-admission", choices=DIVERGENCE_ADMISSIONS,
                     help="with --divergence: 'all' (default) or 'blamed_output_required'")
    req.add_argument("--scope-sources", action="store_true",
                     help="opt-in: context.sources also holds the source of every other module instantiated in the "
                          "provider proof scope (never the cut-away side), with one neutral sentence")
    req.add_argument("--output", type=Path, required=True, help="fresh request file")
    res = commands.add_parser("response", help="Convert one answer to a native contracts file")
    res.add_argument("--request", type=Path, required=True)
    res.add_argument("--request-sha256", required=True)
    res.add_argument("--response", type=Path, required=True)
    res.add_argument("--origin", required=True, help="e.g. claude-cli:claude-opus-5-5")
    res.add_argument("--artifacts", type=Path, help="measured provider artifact directory")
    res.add_argument("--output", type=Path, required=True, help="fresh contracts file")
    args = parser.parse_args(argv)
    try:
        if args.output.exists():
            raise Refused(f"Refusing to overwrite {args.output}")
        if args.command == "request":
            request = build_request(args.job, args.consumer, args.replay, args.signal,
                                    args.feedback, args.max_candidates, args.shape, args.blocking_gate,
                                    consumer_context=args.consumer_context,
                                    **({"scope_sources": True} if args.scope_sources else {}),
                                    **({"divergence": args.divergence,
                                        "divergence_admission": args.divergence_admission or "all"}
                                       if args.divergence else {}))
            write_new(args.output, request.payload)
            summary = {"request": str(args.output), "sha256": digest(request.payload)}
            code = 0
        else:
            status, record = convert(args.request, args.response, args.origin,
                                     args.request_sha256, args.artifacts)
            write_new(args.output, json_bytes(record))
            summary = {"contracts": str(args.output), "status": status,
                       # Admitted by the grammar checks only; nothing is proved or imported yet.
                       "admitted_candidates": len(record["contracts"]),
                       "not_imported": len(record["not_imported"])}
            code = 1 if status == "inadmissible" else 0
    except (OSError, ValueError, KeyError) as exc:
        print(f"{BRIDGE} refused: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
